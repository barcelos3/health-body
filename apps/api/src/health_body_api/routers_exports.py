"""Exportação dos dados da pessoa (Fase 6, PR 2, decisão D1).

1. `POST /v1/me/exports` pede a senha de novo, aceita um pedido por hora e um em andamento, cria o pedido e põe na
   fila do worker (`HB_EXPORT_TASK`). Responde `202`.
2. O worker monta o ZIP (`dados.json`, `pdfs/` e `LEIA-ME.txt`), cifra com a chave da pessoa, guarda por 24 horas e
   avisa por e-mail, sem nenhum dado no texto.
3. `GET /v1/me/exports` mostra os pedidos; `POST /v1/me/exports/{id}/link` devolve um link de uso único (60 s), como o
   do PDF, e `GET .../content?t=` entrega o ZIP decifrado e grava na auditoria.

A RLS limita tudo à pessoa: o id de outra pessoa responde 404, igual a um id que não existe.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from health_body_api import audit
from health_body_api.config import Settings, get_settings
from health_body_api.db import Database
from health_body_api.deps import (
    Authed,
    get_authed,
    get_database,
    get_keyring,
    get_limiter,
    get_passwords,
    get_queue,
    get_store,
    get_tickets,
)
from health_body_api.downloads import DownloadTickets, Ticket
from health_body_api.errors import problem, rate_limited
from health_body_api.queue import TaskQueue
from health_body_api.routers_documents import _CONTENT_HEADERS, _content_disposition
from health_body_api.schemas import DocumentLink, ExportCreateIn, ExportOut, ExportsOut
from health_body_api.security.crypto import CryptoError
from health_body_api.security.keys import KeyRing, decrypt_document, user_dek
from health_body_api.security.net import ip_hash
from health_body_api.security.passwords import PasswordService
from health_body_api.security.ratelimit import RateLimiter
from health_body_api.storage import ObjectStore

_log = structlog.get_logger("exports")


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/v1/me/exports", tags=["me"], dependencies=[Depends(_no_store)])

AuthedDep = Annotated[Authed, Depends(get_authed)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
PasswordsDep = Annotated[PasswordService, Depends(get_passwords)]
LimiterDep = Annotated[RateLimiter, Depends(get_limiter)]
QueueDep = Annotated[TaskQueue, Depends(get_queue)]
KeyRingDep = Annotated[KeyRing, Depends(get_keyring)]
StoreDep = Annotated[ObjectStore, Depends(get_store)]
TicketsDep = Annotated[DownloadTickets, Depends(get_tickets)]
DatabaseDep = Annotated[Database, Depends(get_database)]

_COLUMNS = "id, status, fail_reason, created_at, ready_at, expires_at, downloaded_at, size_bytes, documents"


def _out(row: object) -> ExportOut:
    data = dict(row._mapping)  # type: ignore[attr-defined]
    # Pronta e vencida, antes de a varredura passar: para a pessoa já está expirada.
    if data["status"] == "ready" and data["expires_at"] is not None and data["expires_at"] <= datetime.now(UTC):
        data["status"] = "expired"
    return ExportOut(**data)


async def _next_allowed(s: AsyncSession, settings: Settings) -> datetime | None:
    last = (await s.execute(text("SELECT max(created_at) FROM exports"))).scalar()
    if last is None:
        return None
    allowed: datetime = last + timedelta(seconds=settings.export_interval_seconds)
    return allowed if allowed > datetime.now(UTC) else None


async def _enqueue(queue: TaskQueue, user_id: uuid.UUID, export_id: uuid.UUID) -> None:
    """Fila fora do ar não desfaz o pedido: a varredura do worker reenfileira o que ficou pendente."""
    try:
        await queue.enqueue_export(user_id, export_id)
    except Exception:
        _log.exception("enqueue_export_failed", export_id=str(export_id))


@router.post("", status_code=202, response_model=ExportOut)
async def create_export(
    body: ExportCreateIn,
    auth: AuthedDep,
    settings: SettingsDep,
    passwords: PasswordsDep,
    limiter: LimiterDep,
    queue: QueueDep,
    ring: KeyRingDep,
    background: BackgroundTasks,
    request: Request,
) -> ExportOut | Response:
    """Pede a exportação. Senha errada conta no mesmo limite da troca de senha (ASVS 7.5.1)."""
    if wait := await limiter.reauth_blocked_for(auth.user_id):
        return rate_limited(wait, code="reauth_locked")
    row = (await auth.db.execute(text("SELECT password_hash FROM users"))).first()
    if row is None:
        raise HTTPException(401, "Não autenticado", headers={"WWW-Authenticate": "Bearer"})
    if not await passwords.verify(row.password_hash, body.password):
        await limiter.register_reauth_failure(auth.user_id)
        return problem(400, "Senha incorreta.", code="invalid_current_password")
    await limiter.clear_reauth_failures(auth.user_id)

    if (await auth.db.execute(text("SELECT 1 FROM exports WHERE status IN ('pending', 'building')"))).first():
        return problem(409, "Já há uma exportação sendo preparada.", code="export_in_progress")
    if (allowed := await _next_allowed(auth.db, settings)) is not None:
        wait = max(1, int((allowed - datetime.now(UTC)).total_seconds()))
        return rate_limited(wait, code="export_rate_limited")

    # O ZIP é cifrado com a chave da pessoa (ADR 0007); quem nunca enviou um PDF ainda não tem uma.
    await user_dek(auth.db, ring, auth.user_id, create=True)
    try:
        async with auth.db.begin_nested():
            created = (
                await auth.db.execute(
                    text(f"INSERT INTO exports (user_id) VALUES (:u) RETURNING {_COLUMNS}"),  # noqa: S608 - colunas fixas
                    {"u": auth.user_id},
                )
            ).one()
    except IntegrityError:  # dois pedidos ao mesmo tempo: o índice único deixa passar um só
        return problem(409, "Já há uma exportação sendo preparada.", code="export_in_progress")
    await audit.record(
        auth.db,
        action="export_requested",
        user_id=auth.user_id,
        resource=str(created.id),
        ip_hash=ip_hash(request, settings),
    )
    background.add_task(_enqueue, queue, auth.user_id, created.id)
    return _out(created)


@router.get("", response_model=ExportsOut)
async def list_exports(auth: AuthedDep, settings: SettingsDep) -> ExportsOut:
    query = f"SELECT {_COLUMNS} FROM exports ORDER BY created_at DESC LIMIT 10"  # noqa: S608 - colunas fixas
    rows = (await auth.db.execute(text(query))).all()
    return ExportsOut(items=[_out(r) for r in rows], next_allowed_at=await _next_allowed(auth.db, settings))


@router.post("/{export_id}/link", response_model=DocumentLink)
async def export_link(export_id: uuid.UUID, auth: AuthedDep, tickets: TicketsDep) -> DocumentLink | Response:
    """Link de uso único (60 s) para baixar o ZIP. Só para exportações prontas e dentro do prazo."""
    query = f"SELECT {_COLUMNS} FROM exports WHERE id = :e"  # noqa: S608 - colunas fixas
    row = (await auth.db.execute(text(query), {"e": export_id})).first()
    if row is None:
        return problem(404, "Exportação não encontrada", code="not_found")
    status = _out(row).status
    if status == "expired":
        return problem(410, "Esta exportação expirou. Peça outra.", code="export_expired")
    if status != "ready":
        return problem(409, "Esta exportação ainda não está pronta.", code="export_not_ready")
    secret = await tickets.issue(Ticket(auth.user_id, export_id, "attachment", kind="export"))
    return DocumentLink(url=f"/api/v1/me/exports/{export_id}/content?t={secret}", expires_in=tickets.ttl)


@router.get("/{export_id}/content", include_in_schema=True)
async def export_content(
    export_id: uuid.UUID,
    t: Annotated[str, Query(min_length=1, max_length=200)],
    db: DatabaseDep,
    settings: SettingsDep,
    store: StoreDep,
    ring: KeyRingDep,
    tickets: TicketsDep,
    request: Request,
) -> Response:
    """Devolve o ZIP decifrado. Não usa o token de acesso: vale o link de uso único de `POST .../link`."""
    ticket = await tickets.redeem(t)
    if ticket is None or ticket.kind != "export" or ticket.document_id != export_id:
        return problem(404, "Link inválido ou expirado. Peça o download de novo.", code="invalid_link")
    async with db.session(ticket.user_id) as s:
        row = (
            await s.execute(
                text("SELECT status, object_key, expires_at, ready_at FROM exports WHERE id = :e"), {"e": export_id}
            )
        ).first()
        if row is None or row.status != "ready" or row.object_key is None or row.expires_at <= datetime.now(UTC):
            return problem(404, "Exportação não encontrada", code="not_found")
        dek = await user_dek(s, ring, ticket.user_id, create=False)
        await s.execute(text("UPDATE exports SET downloaded_at = now() WHERE id = :e"), {"e": export_id})
        await audit.record(
            s,
            action="export_downloaded",
            user_id=ticket.user_id,
            resource=str(export_id),
            ip_hash=ip_hash(request, settings),
        )
    if dek is None:
        raise HTTPException(500, "Chave da exportação indisponível")
    blob = await store.read(store.exports, row.object_key, max_bytes=settings.max_export_bytes + 1024)
    try:
        data = decrypt_document(dek, export_id, blob)
    except CryptoError as exc:
        _log.error("export_decrypt_failed", export_id=str(export_id))
        raise HTTPException(500, "Não foi possível abrir a exportação") from exc
    filename = f"health-body-dados-{row.ready_at.astimezone(UTC):%Y-%m-%d}.zip"
    return Response(
        content=data,
        media_type="application/zip",
        headers={**_CONTENT_HEADERS, "Content-Disposition": _content_disposition("attachment", filename)},
    )
