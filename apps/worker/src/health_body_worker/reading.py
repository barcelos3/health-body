"""Leitura de um documento guardado (Fase 3, PR 7b): do PDF cifrado aos resultados gravados.

Estados: `stored` → `extracting` → `ready` (tudo conferido), `review` (algum resultado ou a data precisa da pessoa) ou
`failed` (com `fail_reason`). Sem o consentimento de IA, o documento continua `stored` (decisão D6) e o evento
`awaiting_ai_consent` avisa a tela. Sem provedor configurado (`HB_LLM_PROVIDER=none`), também continua `stored`.

Passos: decifra o PDF na memória; lê a camada de texto e faz OCR das páginas só de imagem, ambos no subprocesso
isolado; tira a identificação com os dados da própria pessoa; extrai com o modelo; normaliza; grava exame, resultados e
a execução numa transação. O texto do laudo nunca é gravado.

A tarefa pode rodar de novo sem estragar nada: só documentos `stored` ou `extracting` são lidos, os resultados
anteriores do documento são trocados, e uma execução `ok` já gravada para a mesma entrada e o mesmo documento não chama
o provedor de novo (`cached`). Erro passageiro (banco, armazenamento, provedor) sobe como `TransientError`; a varredura
reenfileira o que ficar parado em `extracting`.
"""

import asyncio
import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from health_body_api import events
from health_body_api.catalog import Catalog
from health_body_api.security.crypto import ColumnCipher, CryptoError
from health_body_api.security.keys import decrypt_document, user_dek
from health_body_worker.deidentify import Profile, deidentify
from health_body_worker.extract_text import Page, Reading
from health_body_worker.extraction import PROMPT_VERSION, Extraction, extract, render
from health_body_worker.llm import LLMError, LLMProvider
from health_body_worker.normalize import NormalizedExam, Person, normalize
from health_body_worker.ocr import OcrPage
from health_body_worker.pipeline import Deps, TransientError
from health_body_worker.pricing import cost

_log = structlog.get_logger("reading")

TextReader = Callable[[bytes], Reading]
OcrReader = Callable[[bytes, tuple[int, ...]], list[OcrPage]]


@dataclass
class ReadDeps:
    base: Deps
    catalog: Catalog
    provider: LLMProvider | None
    read_text: TextReader
    ocr: OcrReader
    model: str | None
    fallback_model: str | None = None
    cipher: ColumnCipher | None = None
    max_input_chars: int = 60_000
    max_output_tokens: int = 8_000
    response_format: str = "json_object"


_FAIL = {"too_complex": "too_complex", "unreadable": "unreadable", "too_many_pages": "too_many_pages"}


async def _event(deps: ReadDeps, user: uuid.UUID, doc: uuid.UUID, status: str, detail: str | None = None) -> None:
    async with deps.base.db.session(user) as s:
        message = await events.record(s, doc, user, "read", status, detail)
    await deps.base.publish(user, [message])


async def _set_status(
    s: AsyncSession, doc: uuid.UUID, status: str, *, fail_reason: str | None = None, only_from: str = "extracting"
) -> bool:
    result = await s.execute(
        text(
            "UPDATE documents SET status = :st, fail_reason = :f, updated_at = now() WHERE id = :d AND status = :from"
        ),
        {"st": status, "f": fail_reason, "d": doc, "from": only_from},
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]


async def _fail(deps: ReadDeps, user: uuid.UUID, doc: uuid.UUID, reason: str) -> str:
    async with deps.base.db.session(user) as s:
        changed = await _set_status(s, doc, "failed", fail_reason=reason)
        message = await events.record(s, doc, user, "read", "failed", reason) if changed else None
    if message is not None:
        await deps.base.publish(user, [message])
    _log.info("document_read_failed", document_id=str(doc), reason=reason)
    return "failed"


async def _person(deps: ReadDeps, s: AsyncSession, user: uuid.UUID) -> tuple[Profile, Person]:
    row = (
        await s.execute(text("SELECT display_name, email, birth_date_enc, sex_at_birth FROM worker_person()"))
    ).first()
    if row is None:
        return Profile(), Person()
    birth: date | None = None
    if row.birth_date_enc is not None and deps.cipher is not None:
        try:
            birth = date.fromisoformat(deps.cipher.decrypt(bytes(row.birth_date_enc), user).decode())
        except (CryptoError, ValueError):
            birth = None
    sex = {"female": "F", "male": "M"}.get(row.sex_at_birth or "")
    return Profile(row.display_name, row.email, birth), Person(sex, birth)


async def read(deps: ReadDeps, user: uuid.UUID, doc: uuid.UUID) -> str:
    """Lê um documento. Devolve `ready`, `review`, `failed`, `awaiting_consent`, `ai_disabled`, `gone` ou `skipped`."""
    try:
        return await _read(deps, user, doc)
    except LLMError as exc:
        if exc.transient:
            raise TransientError(str(exc)) from exc
        raise


async def _read(deps: ReadDeps, user: uuid.UUID, doc: uuid.UUID) -> str:
    base = deps.base
    async with base.db.session(user) as s:
        row = (
            await s.execute(text("SELECT status, storage_key FROM documents WHERE id = :d FOR UPDATE"), {"d": doc})
        ).first()
        if row is None:
            return "gone"
        if row.status not in ("stored", "extracting"):
            return "skipped"
        ai = await s.execute(text("SELECT 1 FROM consents WHERE type = 'ai_processing' AND revoked_at IS NULL"))
        if ai.first() is None:
            blocked: str | None = "awaiting_ai_consent"
        elif deps.provider is None or deps.model is None:
            blocked = "ai_disabled"
        else:
            blocked = None
        if blocked is not None:
            await _set_status(s, doc, "stored")  # volta, se tinha parado em extracting
            message = await events.record(s, doc, user, "read", blocked)
        else:
            await s.execute(
                text("UPDATE documents SET status = 'extracting', updated_at = now() WHERE id = :d"), {"d": doc}
            )
            message = await events.record(s, doc, user, "read", "started")
            profile, person = await _person(deps, s, user)
            dek = await user_dek(s, base.ring, user, create=False)
    await base.publish(user, [message])
    if blocked is not None:
        return "awaiting_consent" if blocked == "awaiting_ai_consent" else "ai_disabled"
    if dek is None or row.storage_key is None:
        raise RuntimeError("documento guardado sem chave ou sem objeto")

    blob = await base.store.read(base.store.documents, row.storage_key, max_bytes=base.api.max_upload_bytes + 1024)
    data = await asyncio.to_thread(decrypt_document, dek, doc, blob)

    reading = await asyncio.to_thread(deps.read_text, data)
    if not reading.ok:
        return await _fail(deps, user, doc, _FAIL.get(reading.reason or "", "unreadable"))
    pages: dict[int, Page] = {p.number: p for p in reading.pages}
    exam_reasons: list[str] = []
    ocr_pages = 0
    if reading.image_pages:
        await _event(deps, user, doc, "ocr", str(len(reading.image_pages)))
        for result in await asyncio.to_thread(deps.ocr, data, reading.image_pages):
            if result.ok and result.page is not None:
                pages[result.page.number] = result.page
                ocr_pages += 1
            else:
                exam_reasons.append(f"ocr_{result.reason or 'failed'}")
    ordered = [pages[n] for n in sorted(pages)]

    clean, report = deidentify(ordered, profile, deps.catalog)
    input_hash = _input_hash(render(clean))
    if await _cached(deps, user, doc, input_hash):
        async with base.db.session(user) as s:
            status = (await s.execute(text("SELECT status FROM exams WHERE document_id = :d"), {"d": doc})).scalar()
            await _set_status(s, doc, status or "review")
            reused = await events.record(s, doc, user, "read", "done", "cached")
        await base.publish(user, [reused])
        return str(status or "review")

    await _event(deps, user, doc, "extracting")  # etapa 3 de 5 na tela (D12 da Fase 5)
    extraction: Extraction = await asyncio.to_thread(
        extract,
        clean,
        deps.provider,  # type: ignore[arg-type]
        model=deps.model,  # type: ignore[arg-type]
        fallback_model=deps.fallback_model,
        max_input_chars=deps.max_input_chars,
        max_output_tokens=deps.max_output_tokens,
        response_format=deps.response_format,  # type: ignore[arg-type]
    )
    if not extraction.ok:
        outcome = extraction.reason or "needs_review"
        await _record_run(deps, user, doc, extraction, outcome, ocr_pages)
        return await _fail(
            deps, user, doc, {"empty": "no_results", "too_long": "too_large"}.get(outcome, "needs_review")
        )
    if not extraction.results:
        await _record_run(deps, user, doc, extraction, "empty", ocr_pages)
        return await _fail(deps, user, doc, "no_results")

    await _event(deps, user, doc, "analyzing")  # etapa 4 de 5
    exam = normalize(extraction, ordered, deps.catalog, person)
    if exam_reasons:
        exam = NormalizedExam(exam.lab_name, exam.collected_at, exam.results, (*exam.reasons, *exam_reasons))
    status = "review" if exam.needs_review else "ready"
    async with base.db.session(user) as s:
        await s.execute(text("DELETE FROM exams WHERE document_id = :d"), {"d": doc})  # nova leitura troca a anterior
        await _write_exam(s, user, doc, exam, status)
        await _insert_run(s, user, doc, extraction, "ok", ocr_pages)
        changed = await _set_status(s, doc, status)
        done = await events.record(s, doc, user, "read", "done", status) if changed else None
    if done is not None:
        await base.publish(user, [done])
    _log.info(
        "document_read",
        document_id=str(doc),
        status=status,
        results=len(exam.results),
        to_review=sum(1 for r in exam.results if r.reasons),
        ocr_pages=ocr_pages,
        masked=sum(report.masked.values()),
        tokens_in=extraction.tokens_in,
        tokens_out=extraction.tokens_out,
    )
    return status if changed else "gone"


def _input_hash(rendered: str) -> str:
    return hashlib.sha256(f"{PROMPT_VERSION}\n{rendered}".encode()).hexdigest()


async def _cached(deps: ReadDeps, user: uuid.UUID, doc: uuid.UUID, input_hash: str) -> bool:
    """Já houve uma leitura `ok` desta mesma entrada para este documento, e o exame está gravado (D9)."""
    async with deps.base.db.session(user) as s:
        row = (
            await s.execute(
                text(
                    "SELECT 1 FROM extraction_runs r JOIN exams e ON e.document_id = r.document_id "
                    "WHERE r.document_id = :d AND r.input_hash = :h AND r.outcome = 'ok' LIMIT 1"
                ),
                {"d": doc, "h": input_hash},
            )
        ).first()
    return row is not None


async def _insert_run(
    s: AsyncSession, user: uuid.UUID, doc: uuid.UUID, extraction: Extraction, outcome: str, ocr_pages: int
) -> None:
    await s.execute(
        text(
            "INSERT INTO extraction_runs (user_id, document_id, provider, model, prompt_version, input_hash, outcome, "
            "attempts, tokens_in, tokens_out, ocr_pages, cost_estimate) "
            "VALUES (:u, :d, :p, :m, :v, :h, :o, :a, :ti, :to, :ocr, :c)"
        ),
        {
            "u": user,
            "d": doc,
            "p": "llm",
            "m": extraction.model,
            "v": extraction.prompt_version,
            "h": extraction.input_hash,
            "o": outcome,
            "a": extraction.attempts,
            "ti": extraction.tokens_in,
            "to": extraction.tokens_out,
            "ocr": ocr_pages,
            # Estimado com o modelo que respondeu por último: quando o de reserva entra, as tentativas anteriores
            # contam no preço dele (uma aproximação; o de reserva costuma ser o mais caro).
            "c": cost(extraction.model, extraction.tokens_in, extraction.tokens_out),
        },
    )


async def _record_run(
    deps: ReadDeps, user: uuid.UUID, doc: uuid.UUID, extraction: Extraction, outcome: str, ocr_pages: int
) -> None:
    async with deps.base.db.session(user) as s:
        await _insert_run(s, user, doc, extraction, outcome, ocr_pages)


async def _write_exam(s: AsyncSession, user: uuid.UUID, doc: uuid.UUID, exam: NormalizedExam, status: str) -> None:
    exam_id = (
        await s.execute(
            text(
                "INSERT INTO exams (user_id, document_id, lab_name, collected_at, status, review_reasons) "
                "VALUES (:u, :d, :lab, :c, :st, :r) RETURNING id"
            ),
            {"u": user, "d": doc, "lab": exam.lab_name, "c": exam.collected_at, "st": status, "r": list(exam.reasons)},
        )
    ).scalar_one()
    rows: list[dict[str, Any]] = [
        {
            "u": user,
            "e": exam_id,
            "a": r.analyte_slug,
            "n": r.name_text,
            "vt": r.value_text,
            "vn": r.value_num,
            "q": r.value_qualifier,
            "un": r.unit,
            "cv": r.canonical_value,
            "rt": r.reference_text,
            "lo": r.ref_low,
            "hi": r.ref_high,
            "rs": r.ref_source,
            "f": r.flag,
            "c": r.confidence,
            "p": r.page,
            "sg": r.segment,
            "bb": json.dumps(r.bbox) if r.bbox else None,
            "rr": list(r.reasons),
        }
        for r in exam.results
    ]
    if rows:
        await s.execute(
            text(
                "INSERT INTO observations (user_id, exam_id, analyte_slug, name_text, value_text, value_num, "
                "value_qualifier, unit, unit_canonical_value, reference_text, ref_low, ref_high, ref_source, flag, "
                "confidence, source_page, source_segment, source_bbox, review_reasons) "
                "VALUES (:u, :e, :a, :n, :vt, :vn, :q, :un, :cv, :rt, :lo, :hi, :rs, :f, :c, :p, :sg, "
                "CAST(:bb AS jsonb), :rr)"
            ),
            rows,
        )
