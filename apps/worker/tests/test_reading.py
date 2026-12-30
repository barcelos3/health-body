"""Leitura de um documento guardado (Fase 3, PR 7b): do PDF cifrado aos resultados no banco.

Banco e armazenamento reais; o provedor é o falso, com as respostas gravadas do modelo real (`tests/fixtures/llm`).
"""

import json
import os
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from health_body_api.catalog import load_catalog
from health_body_api.config import Settings as ApiSettings
from health_body_api.db import Database
from health_body_api.security.crypto import ColumnCipher
from health_body_api.security.keys import KeyRing
from health_body_worker.clamav import ScanResult
from health_body_worker.extract_text import Page, Reading, Segment, Word, read_isolated
from health_body_worker.inspect_pdf import Verdict
from health_body_worker.llm import FakeProvider, LLMError, LLMRequest, LLMResponse
from health_body_worker.ocr import OcrPage
from health_body_worker.pipeline import Deps, TransientError, process, stuck_reads
from health_body_worker.reading import ReadDeps, read

ROOT = Path(__file__).resolve().parents[3]
PDFS = ROOT / "tests" / "fixtures" / "pdfs"
RECORDINGS = ROOT / "tests" / "fixtures" / "llm" / "2026-12-v1"
LAUDO = "vida-clara-tabela-2026-12-12"
CIPHER = ColumnCipher(os.urandom(32))


class Events:
    def __init__(self) -> None:
        self.published: list[dict[str, Any]] = []

    async def __call__(self, _user: uuid.UUID, messages: list[dict[str, Any]]) -> None:
        self.published.extend(messages)


@pytest.fixture
def base(worker_db: Database, api_settings: ApiSettings) -> Deps:
    async def inspector(data: bytes) -> Verdict:
        return Verdict(True, None, 1)

    async def scanner(data: bytes) -> ScanResult:
        return ScanResult(True)

    from health_body_api.storage import ObjectStore

    return Deps(
        worker_db,
        ObjectStore(api_settings),
        KeyRing.from_settings(api_settings),
        inspector,
        scanner,
        api_settings,
        Events(),
    )


def _deps(base: Deps, provider: Any = None, **kw: Any) -> ReadDeps:
    return ReadDeps(
        base=base,
        catalog=load_catalog(),
        provider=provider if provider is not None else FakeProvider(RECORDINGS),
        read_text=lambda data: read_isolated(data),
        ocr=kw.pop("ocr", lambda data, numbers: []),
        model="gpt-4.1",
        cipher=CIPHER,
        **kw,
    )


async def _stored(
    base: Deps, make_person: Callable[..., Any], name: str = LAUDO, *, ai: bool = True
) -> tuple[Any, uuid.UUID]:
    """Pessoa com perfil e consentimentos e um documento já guardado (pelo processamento da Fase 2)."""
    truth = json.loads((PDFS / f"{name}.json").read_text(encoding="utf-8"))
    person = await make_person()
    await person.sql("UPDATE users SET display_name = :n WHERE id = :u", n=truth["identifiers"]["name"], u=person.id)
    await person.sql(
        "INSERT INTO profiles (user_id, birth_date_enc, sex_at_birth) VALUES (:u, :b, 'female')",
        u=person.id,
        b=CIPHER.encrypt(b"1988-03-14", person.id),
    )
    if ai:
        await person.sql(
            "INSERT INTO consents (user_id, type, version) VALUES (:u, 'ai_processing', '2026-12')", u=person.id
        )
    doc = await person.add_document((PDFS / f"{name}.pdf").read_bytes())
    assert await process(base, person.id, doc) == "stored"
    return person, doc


async def test_laudo_guardado_vira_exame_com_resultados(base: Deps, make_person: Callable[..., Any]) -> None:
    person, doc = await _stored(base, make_person)
    truth = json.loads((PDFS / f"{LAUDO}.json").read_text(encoding="utf-8"))
    assert await read(_deps(base), person.id, doc) == "ready"

    document = await person.document(doc)
    assert (document.status, document.fail_reason) == ("ready", None)
    exams = await person.sql(
        "SELECT lab_name, collected_at, status, review_reasons FROM exams WHERE document_id = :d", d=doc
    )
    assert len(exams) == 1 and exams[0].status == "ready" and str(exams[0].collected_at) == truth["collected_at"]
    rows = await person.sql(
        "SELECT o.analyte_slug, o.value_text, o.unit_canonical_value, o.review_reasons, o.source_bbox "
        "FROM observations o JOIN exams e ON e.id = o.exam_id WHERE e.document_id = :d",
        d=doc,
    )
    assert len(rows) == len(truth["results"])
    assert all(r.analyte_slug and r.review_reasons == [] and r.source_bbox for r in rows)
    assert {r.value_text for r in rows} == {t["value_text"] for t in truth["results"]}
    runs = await person.sql("SELECT outcome, model, tokens_in FROM extraction_runs WHERE document_id = :d", d=doc)
    assert [(r.outcome, r.model) for r in runs] == [("ok", "gpt-4.1-2025-04-14")] and runs[0].tokens_in > 0
    # As etapas na ordem em que a tela mostra (D12 da Fase 5): ler o texto, extrair, analisar, pronto.
    read_events = [st for stage, st in await person.events(doc) if stage == "read"]
    assert read_events == ["started", "extracting", "analyzing", "done"]


async def test_nova_leitura_nao_chama_o_provedor_de_novo(base: Deps, make_person: Callable[..., Any]) -> None:
    person, doc = await _stored(base, make_person)
    assert await read(_deps(base), person.id, doc) == "ready"
    assert await read(_deps(base), person.id, doc) == "skipped"  # já lido
    await person.sql("UPDATE documents SET status = 'extracting' WHERE id = :d", d=doc)  # a tarefa caiu e voltou
    provider = FakeProvider(RECORDINGS)
    assert await read(_deps(base, provider), person.id, doc) == "ready"
    assert provider.received == []
    assert len(await person.sql("SELECT 1 FROM exams WHERE document_id = :d", d=doc)) == 1


async def test_sem_consentimento_de_ia_o_documento_fica_guardado(base: Deps, make_person: Callable[..., Any]) -> None:
    person, doc = await _stored(base, make_person, ai=False)
    provider = FakeProvider(RECORDINGS)
    assert await read(_deps(base, provider), person.id, doc) == "awaiting_consent"
    assert (await person.document(doc)).status == "stored"
    assert ("read", "awaiting_ai_consent") in await person.events(doc)
    assert provider.received == []


async def test_sem_provedor_configurado_o_documento_fica_guardado(base: Deps, make_person: Callable[..., Any]) -> None:
    person, doc = await _stored(base, make_person)
    deps = _deps(base)
    deps.provider = None
    assert await read(deps, person.id, doc) == "ai_disabled"
    assert (await person.document(doc)).status == "stored"


class Scripted:
    name = "scripted"

    def __init__(self, *answers: str | LLMError) -> None:
        self.answers = list(answers)

    def complete_json(self, request: LLMRequest) -> LLMResponse:
        answer = self.answers.pop(0)
        if isinstance(answer, LLMError):
            raise answer
        return LLMResponse(answer, request.model, 10, 5)


async def test_sem_resposta_valida_ou_sem_resultados_o_documento_falha(
    base: Deps, make_person: Callable[..., Any]
) -> None:
    person, doc = await _stored(base, make_person)
    assert await read(_deps(base, Scripted("x", "y")), person.id, doc) == "failed"
    document = await person.document(doc)
    assert (document.status, document.fail_reason) == ("failed", "needs_review")
    assert [
        r.outcome for r in await person.sql("SELECT outcome FROM extraction_runs WHERE document_id = :d", d=doc)
    ] == ["needs_review"]
    person2, doc2 = await _stored(base, make_person)
    empty = json.dumps({"laboratory": None, "collected_at": None, "results": []})
    assert await read(_deps(base, Scripted(empty)), person2.id, doc2) == "failed"
    assert (await person2.document(doc2)).fail_reason == "no_results"


async def test_provedor_fora_do_ar_deixa_para_depois_e_a_varredura_acha(
    base: Deps, make_person: Callable[..., Any]
) -> None:
    person, doc = await _stored(base, make_person)
    with pytest.raises(TransientError):
        await read(_deps(base, Scripted(LLMError("RateLimitError", transient=True))), person.id, doc)
    assert (await person.document(doc)).status == "extracting"
    await person.sql("UPDATE documents SET updated_at = now() - interval '2 hours' WHERE id = :d", d=doc)
    assert (person.id, doc) in await stuck_reads(base, minutes=30)


async def test_pagina_de_imagem_passa_pelo_ocr_e_vai_para_revisao(base: Deps, make_person: Callable[..., Any]) -> None:
    person, doc = await _stored(base, make_person)
    words = (
        Word("Glicose", 50, 100, 90, 110, 96.0),
        Word("92", 200, 100, 212, 110, 95.0),
        Word("mg/dL", 215, 100, 245, 110, 97.0),
    )
    ocr_page = Page(
        1,
        595,
        842,
        "image",
        (Segment("Glicose", 50, 100, 90, 110, words[:1]), Segment("92 mg/dL", 200, 100, 245, 110, words[1:])),
    )
    deps = _deps(
        base,
        Scripted(
            json.dumps(
                {
                    "laboratory": None,
                    "collected_at": "2026-03-15",
                    "results": [
                        {
                            "name": "Glicose",
                            "value_text": "92",
                            "unit": "mg/dL",
                            "reference_text": "70 a 99",
                            "flag": None,
                            "page": 1,
                            "segment": 1,
                        }
                    ],
                }
            )
        ),
        ocr=lambda data, numbers: [OcrPage(True, None, ocr_page, 0.96, 300.0)],
    )
    deps.read_text = lambda data: Reading(True, None, (Page(1, 595, 842, "image", ()),))
    assert await read(deps, person.id, doc) == "review"
    rows = await person.sql(
        "SELECT o.review_reasons, o.confidence FROM observations o JOIN exams e ON e.id = o.exam_id "
        "WHERE e.document_id = :d",
        d=doc,
    )
    assert [(r.review_reasons, float(r.confidence)) for r in rows] == [(["ocr"], 0.95)]
    assert ("read", "ocr") in await person.events(doc)


async def test_pdf_ilegivel_falha_sem_chamar_o_provedor(base: Deps, make_person: Callable[..., Any]) -> None:
    person, doc = await _stored(base, make_person)
    provider = FakeProvider(RECORDINGS)
    deps = _deps(base, provider)
    deps.read_text = lambda data: Reading(False, "too_complex")
    assert await read(deps, person.id, doc) == "failed"
    assert (await person.document(doc)).fail_reason == "too_complex"
    assert provider.received == []


async def test_documento_excluido_ou_em_outro_estado(base: Deps, make_person: Callable[..., Any]) -> None:
    person, doc = await _stored(base, make_person)
    assert await read(_deps(base), person.id, uuid.uuid4()) == "gone"
    await person.sql("UPDATE documents SET status = 'rejected', reject_reason = 'malware' WHERE id = :d", d=doc)
    assert await read(_deps(base), person.id, doc) == "skipped"
