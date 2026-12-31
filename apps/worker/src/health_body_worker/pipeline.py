"""Processamento de um documento enviado (Fase 2): validação, antivírus, cifra e guarda.

Estados: `uploaded` → `scanning` → `stored` ou `rejected`. Cada passo grava um evento em `processing_events`.
A tarefa pode rodar de novo sem estragar nada (o worker caiu, a fila entregou duas vezes): só documentos `uploaded`
ou `scanning` são processados, e a gravação final só vale se o documento ainda existir e estiver em `scanning`.
O documento pode ser excluído pela pessoa no meio do caminho; nesse caso o objeto recém-gravado é apagado.
"""

import asyncio
import hashlib
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import structlog
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from health_body_api import events
from health_body_api.config import Settings as ApiSettings
from health_body_api.db import Database
from health_body_api.security.keys import KeyRing, encrypt_document, user_dek
from health_body_api.storage import ObjectStore, document_key
from health_body_worker.clamav import AntivirusUnavailableError, ScanResult
from health_body_worker.inspect_pdf import Verdict

_log = structlog.get_logger("pipeline")


class TransientError(RuntimeError):
    """Falha passageira (banco, armazenamento ou antivírus fora do ar): a tarefa tenta de novo mais tarde."""


Inspector = Callable[[bytes], Awaitable[Verdict]]
Scanner = Callable[[bytes], Awaitable[ScanResult]]
# Publica eventos (já gravados no banco) para o progresso em tempo real; falhar não interrompe nada.
Publisher = Callable[[uuid.UUID, list[dict[str, Any]]], Awaitable[None]]


async def _no_publish(_user: uuid.UUID, _messages: list[dict[str, Any]]) -> None:
    return None


@dataclass
class Deps:
    db: Database
    store: ObjectStore
    ring: KeyRing
    inspect: Inspector
    scan: Scanner
    api: ApiSettings
    publish: Publisher = field(default=_no_publish)


async def _reject(deps: Deps, user: uuid.UUID, doc: uuid.UUID, key: str, reason: str, detail: str | None = None) -> str:
    async with deps.db.session(user) as s:
        result = await s.execute(
            text(
                "UPDATE documents SET status = 'rejected', reject_reason = :r, updated_at = now() "
                "WHERE id = :d AND status = 'scanning'"
            ),
            {"d": doc, "r": reason},
        )
        published = []
        if result.rowcount:  # type: ignore[attr-defined]
            published.append(await events.record(s, doc, user, "scan", "rejected", detail or reason))
    await deps.publish(user, published)
    await deps.store.delete(deps.store.quarantine, key)
    _log.info("document_rejected", document_id=str(doc), reason=reason)
    return "rejected"


async def process(deps: Deps, user: uuid.UUID, doc: uuid.UUID) -> str:
    """Processa um documento e devolve o resultado (`stored`, `rejected`, `gone`, `skipped`, `consent_revoked`)."""
    try:
        return await _process(deps, user, doc)
    except (OperationalError, BotoCoreError, AntivirusUnavailableError) as exc:
        raise TransientError(type(exc).__name__) from exc
    except ClientError as exc:
        status = int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))
        if status >= 500 or status == 0:
            raise TransientError("storage") from exc
        raise


async def _process(deps: Deps, user: uuid.UUID, doc: uuid.UUID) -> str:
    async with deps.db.session(user) as s:
        row = (
            await s.execute(
                text("SELECT status, size_bytes, sha256, quarantine_key FROM documents WHERE id = :d FOR UPDATE"),
                {"d": doc},
            )
        ).first()
        if row is None:
            return "gone"
        if row.status not in ("uploaded", "scanning"):
            return "skipped"
        consent = await s.execute(text("SELECT 1 FROM consents WHERE type = 'health_data' AND revoked_at IS NULL"))
        if consent.first() is None:
            # Consentimento revogado depois do envio: nada é lido nem guardado; o envio fica parado como está.
            return "consent_revoked"
        await s.execute(text("UPDATE documents SET status = 'scanning', updated_at = now() WHERE id = :d"), {"d": doc})
        started = await events.record(s, doc, user, "scan", "started")
    await deps.publish(user, [started])
    key: str = row.quarantine_key
    expected_sha: bytes = row.sha256

    try:
        data = await deps.store.read(deps.store.quarantine, key, max_bytes=deps.api.max_upload_bytes)
    except ValueError:
        return await _reject(deps, user, doc, key, "too_large")
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            return await _reject(deps, user, doc, key, "corrupted", "arquivo não encontrado na quarentena")
        raise
    if len(data) != row.size_bytes or hashlib.sha256(data).digest() != expected_sha:
        return await _reject(deps, user, doc, key, "hash_mismatch")

    verdict = await deps.inspect(data)
    if not verdict.ok:
        return await _reject(deps, user, doc, key, verdict.reason or "corrupted")
    result = await deps.scan(data)
    if not result.clean:
        return await _reject(deps, user, doc, key, "malware", result.signature)

    async with deps.db.session(user) as s:
        dek = await user_dek(s, deps.ring, user, create=False)
    if dek is None:
        raise RuntimeError("documento sem a chave da pessoa")  # a API cria a chave antes de assinar o envio
    blob = await asyncio.to_thread(encrypt_document, dek, doc, data)
    stored_key = document_key(user, doc)
    await deps.store.write(deps.store.documents, stored_key, blob)

    async with deps.db.session(user) as s:
        result_row = await s.execute(
            text(
                "UPDATE documents SET status = 'stored', storage_key = :k, page_count = :p, stored_at = now(), "
                "updated_at = now() WHERE id = :d AND status = 'scanning'"
            ),
            {"d": doc, "k": stored_key, "p": verdict.pages},
        )
        updated = bool(result_row.rowcount)  # type: ignore[attr-defined]
        stored = await events.record(s, doc, user, "store", "done") if updated else None
    if stored is not None:
        await deps.publish(user, [stored])
    if not updated:
        # Excluído (ou já guardado por outra execução) enquanto verificávamos.
        still = await _exists(deps, user, doc)
        if not still:
            await deps.store.delete(deps.store.documents, stored_key)
        await deps.store.delete(deps.store.quarantine, key)
        return "gone" if not still else "skipped"
    await deps.store.delete(deps.store.quarantine, key)
    _log.info("document_stored", document_id=str(doc), pages=verdict.pages)
    return "stored"


async def _exists(deps: Deps, user: uuid.UUID, doc: uuid.UUID) -> bool:
    async with deps.db.session(user) as s:
        return (await s.execute(text("SELECT 1 FROM documents WHERE id = :d"), {"d": doc})).first() is not None


async def stuck_reads(deps: Deps, *, minutes: int, limit: int = 200) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Documentos parados em `extracting` (Fase 3) para reenfileirar a leitura."""
    async with deps.db.session() as s:
        rows = (
            await s.execute(
                text("SELECT * FROM stuck_extractions(make_interval(mins => :m), :n)"), {"m": minutes, "n": limit}
            )
        ).all()
    return [(uuid.UUID(str(r.user_id)), uuid.UUID(str(r.document_id))) for r in rows]


async def sweep(
    deps: Deps, *, uploaded_minutes: int, scanning_minutes: int, limit: int = 200
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Expira envios abertos esquecidos (apaga a quarentena) e devolve os documentos parados para reenfileirar."""
    async with deps.db.session() as s:
        expired = (
            await s.execute(
                text("SELECT * FROM expire_stale_uploads(make_interval(mins => :m))"),
                {"m": deps.api.pending_upload_minutes},
            )
        ).all()
        stuck = (
            await s.execute(
                text("SELECT * FROM stuck_documents(make_interval(mins => :u), make_interval(mins => :sc), :n)"),
                {"u": uploaded_minutes, "sc": scanning_minutes, "n": limit},
            )
        ).all()
    for row in expired:
        await deps.store.delete(deps.store.quarantine, row.quarantine_key)
    if expired:
        _log.info("uploads_expired", count=len(expired))
    return [(uuid.UUID(str(r.user_id)), uuid.UUID(str(r.document_id))) for r in stuck]


async def delete_account_objects(deps: Deps, user: uuid.UUID) -> int:
    """Conta excluída (Fase 6, D2): apaga a pasta da pessoa (`<user_id>/`) na quarentena, nos documentos e nas
    exportações. A conta e a chave já foram apagadas pela API, então os objetos já estão ilegíveis; isto tira o lixo
    cifrado. Pode rodar de novo sem problema (pasta vazia não é erro)."""
    try:
        removed = 0
        for bucket in (deps.store.quarantine, deps.store.documents, deps.store.exports):
            removed += await deps.store.delete_prefix(bucket, f"{user}/")
    except (BotoCoreError, ClientError) as exc:
        raise TransientError(type(exc).__name__) from exc
    _log.info("account_objects_deleted", objects=removed)
    return removed


async def purge_due(deps: Deps, *, limit: int = 50) -> int:
    """Fim da guarda (Fase 6, D7): apaga os dados de saúde de quem revogou o consentimento há mais de 30 dias e não
    aceitou de novo. O banco decide quem venceu e apaga (`purge_health_data`, que confere de novo); aqui só saem os
    objetos do armazenamento, antes do commit: se a remoção falhar, nada é apagado e a próxima varredura tenta de
    novo (apagar objeto que já não existe não é erro)."""
    async with deps.db.session() as s:
        due = [r.user_id for r in (await s.execute(text("SELECT user_id FROM health_purges_due(:n)"), {"n": limit}))]
    purged = 0
    for user in due:
        async with deps.db.session() as s:
            keys = (await s.execute(text("SELECT * FROM purge_health_data(:u)"), {"u": user})).all()
            for k in keys:
                if k.storage_key:
                    await deps.store.delete(deps.store.documents, k.storage_key)
                if k.quarantine_key:
                    await deps.store.delete(deps.store.quarantine, k.quarantine_key)
        purged += 1
        _log.info("health_data_purged", documents=len(keys))
    return purged
