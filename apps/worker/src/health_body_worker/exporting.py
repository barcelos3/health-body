"""Exportação dos dados da pessoa (Fase 6, PR 2, decisão D1): o ZIP que a pessoa baixa em Privacidade.

O ZIP tem:
- `dados.json`: conta, perfil, consentimentos com o histórico, documentos, exames com os resultados, notas,
  tendências, insights com as evidências e a atividade da conta. Segue `packages/contracts/export.schema.json`
  (`schema_version`): datas em ISO 8601, números decimais como texto (sem perder casas) e os códigos com o texto em
  pt-BR ao lado.
- `pdfs/`: os laudos originais, decifrados.
- `LEIA-ME.txt`: o que é cada arquivo e cada campo.

Tudo é lido com o papel hb_worker e a pessoa declarada (RLS). O ZIP é cifrado com a chave da pessoa (ADR 0007, o id
da exportação no AAD), guardado em `HB_S3_EXPORTS_BUCKET` e vence em `HB_EXPORT_TTL_HOURS`. Os PDFs não são
interpretados aqui (só copiados), então não passam pelo subprocesso isolado da leitura; o teto é o tamanho
(`HB_MAX_EXPORT_BYTES`): acima dele o pedido falha com `too_large`. Um e-mail avisa que está pronto, sem nenhum dado.
"""

import io
import json
import re
import unicodedata
import uuid
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from email.message import EmailMessage
from typing import Any

import structlog
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from health_body_api.mail import export_ready_email
from health_body_api.security.crypto import ColumnCipher, CryptoError
from health_body_api.security.keys import decrypt_document, encrypt_document, user_dek
from health_body_api.storage import export_key
from health_body_worker.pipeline import Deps, TransientError

_log = structlog.get_logger("export")

SCHEMA_VERSION = "1"
NOTICE = "Informação educativa. Não substitui avaliação médica."
SendMail = Callable[[EmailMessage], Awaitable[None]]

CONSENT_LABELS = {
    "terms": "Termos de uso",
    "health_data": "Dados de saúde",
    "ai_processing": "Leitura dos laudos pela IA",
    "ai_insights": "Insights escritos pela IA",
}
DOCUMENT_LABELS = {
    "pending": "Envio aberto",
    "uploaded": "Enviado",
    "scanning": "Em verificação",
    "stored": "Guardado",
    "rejected": "Recusado",
    "expired": "Envio expirado",
    "extracting": "Em leitura",
    "review": "Para revisar",
    "ready": "Pronto",
    "failed": "Não foi possível ler",
}
EXAM_LABELS = {"review": "Para revisar", "ready": "Confirmado"}
RESULT_LABELS = {"normal": "Normal", "attention": "Atenção", "abnormal": "Alterado", "critical": "Crítico"}
NO_STATUS_LABELS = {
    "no_range": "Sem faixa",
    "not_numeric": "Resultado não numérico",
    "ambiguous_qualifier": "Qualificador ambíguo",
}
SEVERITY_LABELS = {"info": "Informação", "attention": "Atenção", "important": "Importante"}
DIRECTION_LABELS = {"improving": "Melhorando", "stable": "Estável", "worsening": "Piorando"}


@dataclass
class ExportDeps:
    base: Deps
    cipher: ColumnCipher
    send_mail: SendMail


def _plain(value: Any) -> Any:
    """Valor do banco para JSON: decimais como texto (sem perder casas), datas em ISO 8601, ids como texto."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (bytes, memoryview)):
        return bytes(value).hex()
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _rows(result: Any) -> list[dict[str, Any]]:
    return [{k: _plain(v) for k, v in r._mapping.items()} for r in result]


def _label(labels: dict[str, str], code: str | None) -> str | None:
    return labels.get(code) if code else None


def safe_name(filename: str, index: int) -> str:
    """Caminho do PDF dentro do ZIP: número na frente (nomes iguais não se sobrepõem), sem pastas nem controle."""
    base = re.split(r"[\\/]", filename)[-1]
    base = "".join(c for c in unicodedata.normalize("NFC", base) if not unicodedata.category(c).startswith("C"))
    base = base.strip(" .")[:120] or "laudo"
    if not base.lower().endswith(".pdf"):
        base += ".pdf"
    return f"pdfs/{index:03d}-{base}"


@dataclass
class _Collected:
    data: dict[str, Any]
    pdfs: list[tuple[str, uuid.UUID, str]]  # (caminho no ZIP, id do documento, chave do objeto)
    pdf_bytes: int
    email: str


async def _collect(s: AsyncSession, cipher: ColumnCipher, user: uuid.UUID, export_id: uuid.UUID) -> _Collected:
    account = (
        await s.execute(
            text("SELECT id, email, display_name, email_verified_at, mfa_enabled_at, created_at FROM users")
        )
    ).one()
    profile_row = (
        await s.execute(text("SELECT birth_date_enc, sex_at_birth, height_cm, weight_kg, timezone FROM profiles"))
    ).first()
    profile = None
    if profile_row is not None:
        birth = None
        if profile_row.birth_date_enc is not None:
            birth = cipher.decrypt(bytes(profile_row.birth_date_enc), user).decode()
        profile = {
            "birth_date": birth,
            "sex_at_birth": profile_row.sex_at_birth,
            "height_cm": _plain(profile_row.height_cm),
            "weight_kg": _plain(profile_row.weight_kg),
            "timezone": profile_row.timezone,
        }
    consents = _rows(
        await s.execute(text("SELECT type, version, granted_at, revoked_at FROM consents ORDER BY granted_at"))
    )
    for c in consents:
        c["type_label"] = CONSENT_LABELS.get(c["type"], c["type"])

    documents: list[dict[str, Any]] = []
    pdfs: list[tuple[str, uuid.UUID, str]] = []
    pdf_bytes = 0
    doc_rows = await s.execute(
        text(
            "SELECT id, filename_enc, status, size_bytes, sha256, page_count, created_at, uploaded_at, stored_at, "
            "storage_key FROM documents ORDER BY created_at, id"
        )
    )
    for row in doc_rows:
        try:
            filename = cipher.decrypt(bytes(row.filename_enc), user).decode()
        except CryptoError:
            filename = "laudo.pdf"
        path = None
        if row.storage_key:
            path = safe_name(filename, len(pdfs) + 1)
            pdfs.append((path, row.id, row.storage_key))
            pdf_bytes += int(row.size_bytes)
        documents.append(
            {
                "id": str(row.id),
                "filename": filename,
                "status": row.status,
                "status_label": DOCUMENT_LABELS.get(row.status, row.status),
                "size_bytes": row.size_bytes,
                "sha256": _plain(row.sha256),
                "page_count": row.page_count,
                "created_at": _plain(row.created_at),
                "uploaded_at": _plain(row.uploaded_at),
                "stored_at": _plain(row.stored_at),
                "pdf": path,
            }
        )

    exams = _rows(
        await s.execute(
            text(
                "SELECT id, document_id, lab_name, collected_at, status, review_reasons, confirmed_at "
                "FROM exams ORDER BY collected_at, id"
            )
        )
    )
    results = _rows(
        await s.execute(
            text(
                "SELECT o.id, o.exam_id, o.analyte_slug, a.name_pt AS analyte_name, a.category, o.name_text, "
                "o.value_text, o.value_num, o.value_qualifier, o.unit, o.unit_canonical_value, a.canonical_unit, "
                "o.reference_text, o.ref_low, o.ref_high, o.ref_source, o.flag, o.status, o.status_side, "
                "o.status_reason, o.source_page, o.corrected_at, o.confirmed_at "
                "FROM observations o LEFT JOIN analytes a ON a.slug = o.analyte_slug ORDER BY o.exam_id, o.id"
            )
        )
    )
    by_exam: dict[str, list[dict[str, Any]]] = {}
    for r in results:
        r["status_label"] = _label(RESULT_LABELS, r["status"])
        r["status_reason_label"] = _label(NO_STATUS_LABELS, r["status_reason"])
        by_exam.setdefault(r.pop("exam_id"), []).append(r)
    for e in exams:
        e["status_label"] = EXAM_LABELS.get(e["status"], e["status"])
        e["results"] = by_exam.get(e["id"], [])

    scores = _rows(
        await s.execute(
            text(
                "SELECT collected_at, category, score, coverage, rules_version, computed_at FROM score_snapshots "
                "ORDER BY collected_at, category NULLS FIRST"
            )
        )
    )
    trends = _rows(
        await s.execute(
            text(
                "SELECT analyte_slug, count, first_day, first_value, last_day, last_value, change, change_pct, "
                "slope_per_year, movement, direction, approaching, signal, lab_changed, rules_version, computed_at "
                "FROM analyte_trends ORDER BY analyte_slug"
            )
        )
    )
    for t in trends:
        t["direction_label"] = _label(DIRECTION_LABELS, t["direction"])
    insights = _rows(
        await s.execute(
            text(
                "SELECT id, scope, analyte_slug, severity, title, body, evidence_observation_ids, "
                "questions_for_doctor, rules_version, stale FROM insights ORDER BY id"
            )
        )
    )
    for i in insights:
        i["severity_label"] = SEVERITY_LABELS.get(i["severity"], i["severity"])
    activity = _rows(await s.execute(text("SELECT at, actor, action, resource FROM audit_logs ORDER BY at, id")))

    data = {
        "schema_version": SCHEMA_VERSION,
        "export_id": str(export_id),
        "generated_at": datetime.now(UTC).isoformat(),
        "notice": NOTICE,
        "account": {
            "id": str(account.id),
            "email": account.email,
            "display_name": account.display_name,
            "created_at": _plain(account.created_at),
            "email_verified_at": _plain(account.email_verified_at),
            "mfa_enabled": account.mfa_enabled_at is not None,
        },
        "profile": profile,
        "consents": consents,
        "documents": documents,
        "exams": exams,
        "scores": scores,
        "trends": trends,
        "insights": insights,
        "activity": activity,
    }
    return _Collected(data, pdfs, pdf_bytes, account.email)


README = f"""Health Body - exportação dos seus dados
=======================================

{NOTICE}

Arquivos
--------
dados.json   Tudo o que o Health Body guarda sobre você, em JSON (UTF-8), no formato descrito em
             https://github.com/barcelos3/health-body/blob/main/packages/contracts/export.schema.json
             (versão em "schema_version").
pdfs/        Os laudos que você enviou, como chegaram. O campo "pdf" de cada documento aponta o arquivo.
LEIA-ME.txt  Este arquivo.

Convenções
----------
- Datas e horas em ISO 8601, em UTC (por exemplo, 2026-12-31T09:00:00+00:00).
- Números decimais vêm como texto, para não perder casas ("5.40" continua "5.40").
- Cada código tem o texto em português ao lado (por exemplo, "status": "attention" e "status_label": "Atenção").
- Campos sem valor vêm como null.

Seções do dados.json
--------------------
account     Sua conta: e-mail, como quer ser chamado, quando foi criada e se a verificação em duas etapas está ativa.
            A senha e o segredo da verificação em duas etapas nunca saem.
profile     Perfil de saúde: data de nascimento, sexo ao nascer, altura (cm), peso (kg) e fuso horário.
consents    Cada consentimento aceito, com a versão do texto, quando aceitou e, se for o caso, quando revogou.
documents   Cada PDF enviado: nome, situação, tamanho, SHA-256 do arquivo, páginas e datas. "pdf_missing" indica um
            arquivo que não pôde ser incluído.
exams       Cada exame lido: laboratório, data da coleta, situação e os resultados ("results"), com o valor como
            está no laudo ("value_text"), o valor numérico, a unidade, a faixa de referência, o estado em relação à
            faixa e a página do laudo de onde veio.
scores      A nota de saúde em cada data de coleta: geral (category null) e por categoria, com a versão das regras.
trends      A tendência de cada exame com duas coletas ou mais: primeiro e último valor, variação e direção.
insights    Os textos escritos pela IA, com os resultados em que cada um se baseia ("evidence_observation_ids", os ids
            de "results") e as perguntas sugeridas para a consulta.
activity    A atividade da conta: entradas, consentimentos, documentos vistos e baixados, exportações.
            O endereço IP nunca é guardado; por isso não aparece aqui.

Este arquivo foi gerado a seu pedido e fica disponível para baixar por 24 horas. Guarde-o em lugar seguro: ele
tem os seus dados de saúde.
"""


def build_zip(data: dict[str, Any], pdfs: list[tuple[str, bytes]]) -> bytes:
    """O JSON e o LEIA-ME comprimidos; os PDFs como estão (já vêm comprimidos)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("dados.json", json.dumps(data, ensure_ascii=False, indent=2), compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("LEIA-ME.txt", README, compress_type=zipfile.ZIP_DEFLATED)
        for path, content in pdfs:
            z.writestr(path, content, compress_type=zipfile.ZIP_STORED)
    return out.getvalue()


async def _fail(deps: ExportDeps, user: uuid.UUID, export_id: uuid.UUID, reason: str) -> str:
    async with deps.base.db.session(user) as s:
        await s.execute(
            text("UPDATE exports SET status = 'failed', fail_reason = :r WHERE id = :e AND status = 'building'"),
            {"e": export_id, "r": reason},
        )
    _log.info("export_failed", export_id=str(export_id), reason=reason)
    return "failed"


async def build_export(deps: ExportDeps, user: uuid.UUID, export_id: uuid.UUID) -> str:
    """Monta, cifra e guarda a exportação. Devolve `ready`, `failed`, `gone` (pedido apagado no meio) ou `skipped`."""
    try:
        return await _build(deps, user, export_id)
    except (OperationalError, BotoCoreError) as exc:
        raise TransientError(type(exc).__name__) from exc


async def _build(deps: ExportDeps, user: uuid.UUID, export_id: uuid.UUID) -> str:
    base = deps.base
    async with base.db.session(user) as s:
        started = await s.execute(
            text(
                "UPDATE exports SET status = 'building', started_at = now() "
                "WHERE id = :e AND status IN ('pending', 'building') RETURNING id"
            ),
            {"e": export_id},
        )
        if started.first() is None:
            return "skipped"  # já pronta, expirada, falhou ou não existe: a fila entregou de novo
    async with base.db.session(user) as s:
        dek = await user_dek(s, base.ring, user, create=False)
        collected = await _collect(s, deps.cipher, user, export_id)
    if dek is None:
        return await _fail(deps, user, export_id, "no_key")
    limit = base.api.max_export_bytes
    if collected.pdf_bytes > limit:
        return await _fail(deps, user, export_id, "too_large")

    pdfs: list[tuple[str, bytes]] = []
    missing = set()
    for path, doc_id, key in collected.pdfs:
        try:
            blob = await base.store.read(base.store.documents, key, max_bytes=base.api.max_upload_bytes + 1024)
            pdfs.append((path, decrypt_document(dek, doc_id, blob)))
        except (ClientError, CryptoError, ValueError) as exc:
            # Objeto que sumiu ou não abre: o resto da exportação vale; o documento fica sem o PDF, marcado.
            _log.error("export_pdf_unavailable", document_id=str(doc_id), exc_type=type(exc).__name__)
            missing.add(path)
    for doc in collected.data["documents"]:
        doc["pdf_missing"] = doc["pdf"] in missing
        if doc["pdf"] in missing:
            doc["pdf"] = None

    archive = build_zip(collected.data, pdfs)
    if len(archive) > limit:
        return await _fail(deps, user, export_id, "too_large")
    key = export_key(user, export_id)
    await base.store.write(base.store.exports, key, encrypt_document(dek, export_id, archive))
    async with base.db.session(user) as s:
        done = await s.execute(
            text(
                "UPDATE exports SET status = 'ready', object_key = :k, size_bytes = :n, documents = :d, "
                "ready_at = now(), expires_at = now() + make_interval(hours => :h) "
                "WHERE id = :e AND status = 'building' RETURNING id"
            ),
            {"e": export_id, "k": key, "n": len(archive), "d": len(pdfs), "h": base.api.export_ttl_hours},
        )
        ready = done.first() is not None
    if not ready:  # a conta foi excluída ou o pedido encerrado no meio: nada fica guardado
        await base.store.delete(base.store.exports, key)
        return "gone"
    await deps.send_mail(export_ready_email(base.api, collected.email, base.api.export_ttl_hours))
    _log.info("export_ready", export_id=str(export_id), documents=len(pdfs), size_bytes=len(archive))
    return "ready"


async def sweep_exports(deps: Deps, *, minutes: int, limit: int = 50) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Varredura: apaga os objetos das exportações vencidas (antes do commit: se falhar, nada muda e a próxima tenta
    de novo) e devolve as paradas há mais de `minutes`, para reenfileirar."""
    async with deps.db.session() as s:
        expired = (await s.execute(text("SELECT * FROM expire_exports(:n)"), {"n": limit})).all()
        for row in expired:
            if row.object_key:
                await deps.store.delete(deps.store.exports, row.object_key)
        stuck = (await s.execute(text("SELECT * FROM stuck_exports(:m, :n)"), {"m": minutes, "n": limit})).all()
    if expired:
        _log.info("exports_expired", count=len(expired))
    return [(uuid.UUID(str(r.user_id)), uuid.UUID(str(r.export_id))) for r in stuck]
