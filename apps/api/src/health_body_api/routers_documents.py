"""Envio de PDFs (Fase 2): a API registra o documento e assina a URL; o arquivo vai direto ao armazenamento.

1. `POST /v1/documents` confere consentimento, limites e duplicidade e devolve a URL de envio (PUT, 5 min).
2. O navegador envia o arquivo à quarentena e chama `POST /v1/documents/{id}/complete`.
3. A API confere que o objeto chegou com o tamanho declarado e põe na fila do worker (validação, antivírus, cifra).

Todas as rotas exigem `Authorization: Bearer` e respondem `no-store`. A RLS limita tudo ao dono: o id de um documento
de outra pessoa responde 404, igual a um id que não existe.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any
from urllib.parse import quote

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from health_body_api import audit, consent, events, sessions
from health_body_api.config import Settings, get_settings
from health_body_api.db import Database
from health_body_api.deps import (
    Authed,
    get_authed,
    get_cipher,
    get_database,
    get_keyring,
    get_limiter,
    get_queue,
    get_redis,
    get_store,
    get_tickets,
)
from health_body_api.downloads import DownloadTickets, Ticket
from health_body_api.errors import problem, rate_limited
from health_body_api.queue import TaskQueue, request_analysis
from health_body_api.reading_step import LAST_READ_EVENT, reading_step
from health_body_api.schemas import (
    DocumentCreated,
    DocumentCreateIn,
    DocumentExam,
    DocumentLink,
    DocumentLinkIn,
    DocumentOut,
    DocumentsOut,
    StorageUsage,
    UploadTarget,
)
from health_body_api.security.crypto import ColumnCipher, CryptoError
from health_body_api.security.keys import KeyRing, decrypt_document, user_dek
from health_body_api.security.net import ip_hash
from health_body_api.security.ratelimit import RateLimiter
from health_body_api.storage import ObjectStore, document_key, quarantine_key

_log = structlog.get_logger("documents")


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/v1/documents", tags=["documents"], dependencies=[Depends(_no_store)])

# `scope="function"`: a transação é confirmada antes de a resposta sair (o padrão, desde o FastAPI 0.118, é depois).
# Assim o worker, que recebe a tarefa em segundo plano, sempre encontra o documento já gravado.
AuthedDep = Annotated[Authed, Depends(get_authed, scope="function")]
SettingsDep = Annotated[Settings, Depends(get_settings)]
CipherDep = Annotated[ColumnCipher, Depends(get_cipher)]
StoreDep = Annotated[ObjectStore, Depends(get_store)]
KeyRingDep = Annotated[KeyRing, Depends(get_keyring)]
QueueDep = Annotated[TaskQueue, Depends(get_queue)]
LimiterDep = Annotated[RateLimiter, Depends(get_limiter)]
TicketsDep = Annotated[DownloadTickets, Depends(get_tickets)]
DatabaseDep = Annotated[Database, Depends(get_database)]
RedisDep = Annotated[Redis, Depends(get_redis)]

_COLUMNS = (
    "id, filename_enc, size_bytes, status, reject_reason, fail_reason, page_count, created_at, uploaded_at, stored_at, "
    f"quarantine_key, storage_key, {LAST_READ_EVENT}"
)
# Documentos que ocupam espaço e contam no limite: recusados e expirados não contam.
_LIVE = "status NOT IN ('rejected', 'expired')"
# Já guardados (cifrados no armazenamento): dá para ver e baixar, em qualquer etapa da leitura (Fase 3).
_STORED = ("stored", "extracting", "review", "ready", "failed")


def _out(row: object, cipher: ColumnCipher, user_id: uuid.UUID, exam: DocumentExam | None = None) -> DocumentOut:
    r = row  # linha do SQLAlchemy com as colunas de _COLUMNS
    return DocumentOut(
        id=r.id,  # type: ignore[attr-defined]
        filename=cipher.decrypt(r.filename_enc, user_id).decode(),  # type: ignore[attr-defined]
        size_bytes=r.size_bytes,  # type: ignore[attr-defined]
        status=r.status,  # type: ignore[attr-defined]
        reject_reason=r.reject_reason,  # type: ignore[attr-defined]
        fail_reason=r.fail_reason,  # type: ignore[attr-defined]
        page_count=r.page_count,  # type: ignore[attr-defined]
        created_at=r.created_at,  # type: ignore[attr-defined]
        uploaded_at=r.uploaded_at,  # type: ignore[attr-defined]
        stored_at=r.stored_at,  # type: ignore[attr-defined]
        exam=exam,
        step=reading_step(r.status, getattr(r, "read_event", None)),  # type: ignore[attr-defined]
    )


async def _exams(s: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, DocumentExam]:
    """Resumo dos exames lidos dos documentos da página (Fase 3)."""
    if not ids:
        return {}
    rows = (
        await s.execute(
            text(
                "SELECT e.document_id, e.id, e.lab_name, e.collected_at, count(o.id) AS results, "
                "count(o.id) FILTER (WHERE cardinality(o.review_reasons) > 0) AS to_review "
                "FROM exams e LEFT JOIN observations o ON o.exam_id = e.id "
                "WHERE e.document_id = ANY(:ids) GROUP BY e.id"
            ),
            {"ids": ids},
        )
    ).all()
    return {r.document_id: DocumentExam.model_validate(r, from_attributes=True) for r in rows}


async def _get(s: AsyncSession, document_id: uuid.UUID, *, lock: bool = False) -> object:
    sql = f"SELECT {_COLUMNS} FROM documents WHERE id = :d" + (" FOR UPDATE" if lock else "")  # noqa: S608
    row = (await s.execute(text(sql), {"d": document_id})).first()
    if row is None:
        raise HTTPException(404, "Documento não encontrado")
    return row


def _publish_later(
    background: BackgroundTasks, request: Request, settings: Settings, user_id: uuid.UUID, msgs: list[dict[str, Any]]
) -> None:
    """Publica no Redis depois do commit (as rotas confirmam a transação antes da resposta; ver AuthedDep)."""
    background.add_task(events.publish, request.app.state.redis, settings.events_prefix, user_id, msgs)


@router.post("", status_code=201, response_model=DocumentCreated)
async def create_document(
    body: DocumentCreateIn,
    auth: AuthedDep,
    settings: SettingsDep,
    cipher: CipherDep,
    store: StoreDep,
    ring: KeyRingDep,
    limiter: LimiterDep,
    background: BackgroundTasks,
    request: Request,
) -> DocumentCreated | Response:
    """Registra um envio e devolve a URL pré-assinada. Nada é guardado até o `complete` e o worker."""
    if not await consent.has_active(auth.db, "health_data"):
        return problem(403, "Aceite o uso dos dados de saúde para enviar exames.", code="consent_required")
    if body.size_bytes > settings.max_upload_bytes:
        return problem(
            422,
            "Dados inválidos",
            errors=[{"field": "size_bytes", "code": "too_large"}],
            max_bytes=settings.max_upload_bytes,
        )
    quota = await limiter.hit("upload_user", str(auth.user_id), limit=settings.uploads_per_hour, window=3600)
    if not quota.allowed:
        return rate_limited(quota.retry_after, code="upload_rate_limited")

    sha = bytes.fromhex(body.sha256)
    if (dup := await _duplicate(auth.db, sha)) is not None:
        return dup
    usage = (
        await auth.db.execute(
            text(
                f"SELECT count(*) FILTER (WHERE {_LIVE}) AS docs, "  # noqa: S608
                f"coalesce(sum(size_bytes) FILTER (WHERE {_LIVE}), 0) AS bytes, "
                "count(*) FILTER (WHERE status = 'pending') AS pending FROM documents"
            )
        )
    ).one()
    if usage.pending >= settings.max_pending_uploads:
        return problem(409, "Termine os envios em andamento antes de começar outros.", code="too_many_pending")
    if usage.docs >= settings.max_documents or usage.bytes + body.size_bytes > settings.max_storage_bytes:
        return problem(
            409, "Seu espaço está cheio. Exclua documentos antigos para enviar novos.", code="quota_exceeded"
        )

    # A chave da pessoa nasce no primeiro envio; o worker só a lê.
    await user_dek(auth.db, ring, auth.user_id, create=True)
    document_id = uuid.uuid4()
    key = quarantine_key(auth.user_id, document_id)
    try:
        async with auth.db.begin_nested():
            await auth.db.execute(
                text(
                    "INSERT INTO documents (id, user_id, filename_enc, size_bytes, sha256, quarantine_key) "
                    "VALUES (:id, :u, :f, :sz, :h, :q)"
                ),
                {
                    "id": document_id,
                    "u": auth.user_id,
                    "f": cipher.encrypt(body.filename.encode(), auth.user_id),
                    "sz": body.size_bytes,
                    "h": sha,
                    "q": key,
                },
            )
    except IntegrityError:
        # Dois envios do mesmo arquivo ao mesmo tempo: o índice único deixa um passar.
        dup = await _duplicate(auth.db, sha)
        if dup is None:
            raise
        return dup
    _publish_later(
        background,
        request,
        settings,
        auth.user_id,
        [await events.record(auth.db, document_id, auth.user_id, "upload", "started")],
    )
    upload = store.presign_upload(key, size=body.size_bytes, sha256=sha)
    row = await _get(auth.db, document_id)
    return DocumentCreated(
        document=_out(row, cipher, auth.user_id),
        upload=UploadTarget(url=upload.url, headers=upload.headers, expires_in=upload.expires_in),
    )


async def _duplicate(s: AsyncSession, sha: bytes) -> Response | None:
    row = (
        await s.execute(
            text(f"SELECT id, created_at FROM documents WHERE sha256 = :h AND {_LIVE}"),  # noqa: S608
            {"h": sha},
        )
    ).first()
    if row is None:
        return None
    return problem(
        409,
        "Você já enviou este arquivo.",
        code="duplicate",
        document_id=str(row.id),
        created_at=row.created_at.isoformat(),
    )


@router.post("/{document_id}/complete", response_model=DocumentOut)
async def complete_upload(
    document_id: uuid.UUID,
    auth: AuthedDep,
    cipher: CipherDep,
    store: StoreDep,
    queue: QueueDep,
    settings: SettingsDep,
    background: BackgroundTasks,
    request: Request,
) -> DocumentOut | Response:
    """O navegador terminou o PUT. Confere o objeto e põe na fila. Repetir não enfileira de novo."""
    row = await _get(auth.db, document_id, lock=True)
    status: str = row.status  # type: ignore[attr-defined]
    if status in ("uploaded", "scanning", *_STORED):
        return _out(row, cipher, auth.user_id)
    if status != "pending":
        return problem(409, "Este envio não pode mais ser concluído. Envie o arquivo de novo.", code="invalid_state")
    size = await store.size_of(store.quarantine, row.quarantine_key)  # type: ignore[attr-defined]
    if size is None:
        return problem(409, "O arquivo ainda não chegou. Envie de novo.", code="upload_missing")
    if size != row.size_bytes:  # type: ignore[attr-defined]
        return problem(409, "O arquivo chegou incompleto. Envie de novo.", code="upload_incomplete")
    await auth.db.execute(
        text("UPDATE documents SET status = 'uploaded', uploaded_at = now(), updated_at = now() WHERE id = :d"),
        {"d": document_id},
    )
    done = await events.record(auth.db, document_id, auth.user_id, "upload", "done")
    # Fase 6 (D8): o envio entra na atividade da conta (o nome do PDF vem do documento, nunca da trilha).
    await audit.record(
        auth.db,
        action="document_uploaded",
        user_id=auth.user_id,
        resource=str(document_id),
        ip_hash=ip_hash(request, settings),
    )
    _publish_later(background, request, settings, auth.user_id, [done])
    background.add_task(_enqueue, queue, auth.user_id, document_id)
    return _out(await _get(auth.db, document_id), cipher, auth.user_id)


@router.post("/{document_id}/extract", status_code=202, response_model=DocumentOut)
async def extract_document(
    document_id: uuid.UUID,
    auth: AuthedDep,
    cipher: CipherDep,
    queue: QueueDep,
    limiter: LimiterDep,
    settings: SettingsDep,
    background: BackgroundTasks,
    request: Request,
) -> DocumentOut | Response:
    """Fase 3: começa a leitura depois do consentimento de IA, ou tenta de novo depois de uma falha.

    Só para documentos guardados e ainda não lidos (`stored`) ou que falharam (`failed`). Um exame já lido não é lido
    de novo por aqui: a nova leitura apagaria as correções da pessoa. Em `extracting`, devolve o documento sem
    enfileirar outra vez.
    """
    row = await _get(auth.db, document_id, lock=True)
    status: str = row.status  # type: ignore[attr-defined]
    if not await consent.has_active(auth.db, "ai_processing"):
        return problem(
            403, "Autorize a leitura por IA para extrair os resultados deste exame.", code="ai_consent_required"
        )
    if status == "extracting":
        return _out(row, cipher, auth.user_id)
    if status not in ("stored", "failed"):
        return problem(409, "Este documento não pode ser lido agora.", code="invalid_state", document_status=status)
    quota = await limiter.hit("extract_user", str(auth.user_id), limit=settings.extract_per_hour, window=3600)
    if not quota.allowed:
        return rate_limited(quota.retry_after, code="extract_rate_limited")
    if status == "failed":
        await auth.db.execute(
            text("UPDATE documents SET status = 'stored', fail_reason = NULL, updated_at = now() WHERE id = :d"),
            {"d": document_id},
        )
    queued = await events.record(auth.db, document_id, auth.user_id, "read", "queued")
    await audit.record(
        auth.db,
        action="document_read_requested",
        user_id=auth.user_id,
        resource=str(document_id),
        ip_hash=ip_hash(request, settings),
    )
    _publish_later(background, request, settings, auth.user_id, [queued])
    background.add_task(_enqueue_read, queue, auth.user_id, document_id)
    return _out(await _get(auth.db, document_id), cipher, auth.user_id)


async def _enqueue_read(queue: TaskQueue, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
    try:
        await queue.enqueue_read(user_id, document_id)
    except Exception:
        # Fica `stored`; a pessoa pode pedir de novo. O pedido em si foi registrado.
        _log.exception("enqueue_read_failed", document_id=str(document_id))


async def _enqueue(queue: TaskQueue, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
    try:
        await queue.enqueue_document(user_id, document_id)
    except Exception:
        # Fica `uploaded`; o worker reenfileira os parados (PR 4). O envio em si deu certo.
        _log.exception("enqueue_failed", document_id=str(document_id))


@router.get("", response_model=DocumentsOut)
async def list_documents(
    auth: AuthedDep,
    cipher: CipherDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: datetime | None = None,
) -> DocumentsOut:
    """Do mais novo ao mais antigo. `before` (o `next_before` da página anterior) pega a página seguinte."""
    rows = (
        await auth.db.execute(
            text(
                f"SELECT {_COLUMNS} FROM documents "  # noqa: S608
                "WHERE (CAST(:b AS timestamptz) IS NULL OR created_at < CAST(:b AS timestamptz)) "
                "ORDER BY created_at DESC, id DESC LIMIT :n"
            ),
            {"b": before, "n": limit + 1},
        )
    ).all()
    page = rows[:limit]
    exams = await _exams(auth.db, [r.id for r in page])
    return DocumentsOut(
        documents=[_out(r, cipher, auth.user_id, exams.get(r.id)) for r in page],
        next_before=page[-1].created_at if len(rows) > limit else None,
    )


@router.get("/usage", response_model=StorageUsage)
async def storage_usage(auth: AuthedDep, settings: SettingsDep) -> StorageUsage:
    """Quanto do espaço está em uso e os limites, para a tela mostrar "12 de 500 documentos · 48 MB de 2 GB"."""
    row = (
        await auth.db.execute(
            text(
                f"SELECT count(*) FILTER (WHERE {_LIVE}) AS docs, "  # noqa: S608
                f"coalesce(sum(size_bytes) FILTER (WHERE {_LIVE}), 0) AS bytes, "
                "count(*) FILTER (WHERE status = 'pending') AS pending FROM documents"
            )
        )
    ).one()
    return StorageUsage(
        documents=row.docs,
        bytes=row.bytes,
        pending=row.pending,
        max_documents=settings.max_documents,
        max_bytes=settings.max_storage_bytes,
        max_pending=settings.max_pending_uploads,
        max_upload_bytes=settings.max_upload_bytes,
        max_pages=settings.max_pdf_pages,
    )


def _sse(message: dict[str, Any]) -> str:
    data = json.dumps(message, separators=(",", ":"))
    if message.get("kind") == "analysis":
        # Fase 4: a análise da pessoa mudou (status, notas). Sem id: não fica no banco nem volta pelo Last-Event-ID;
        # quem perdeu a mensagem vê o resultado novo na próxima leitura da tela.
        return f"event: analysis\ndata: {data}\n\n"
    return f"id: {message['id']}\nevent: progress\ndata: {data}\n\n"


@router.get(
    "/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Fluxo de eventos (SSE)"}},
)
async def document_events(
    auth: AuthedDep,
    db: DatabaseDep,
    settings: SettingsDep,
    redis: RedisDep,
    last_event_id: Annotated[str | None, Header()] = None,
    after: Annotated[int | None, Query(ge=0)] = None,
) -> StreamingResponse:
    """Progresso dos documentos da pessoa em *Server-Sent Events*.

    Sem `Last-Event-ID` (ou `after`), só eventos novos. Com ele, primeiro o que faltou, do banco. Sinal de vida a cada
    `HB_EVENTS_HEARTBEAT_SECONDS`, quando a sessão também é conferida (encerrada, o fluxo termina); a conexão fecha
    em `HB_EVENTS_MAX_SECONDS` com `event: end`, e a tela reconecta. Lido pela página com `fetch`, porque o
    `EventSource` não manda o cabeçalho `Authorization`.
    """
    user_id, session_id = auth.user_id, auth.session_id
    start = after
    if last_event_id is not None and last_event_id.strip().isdigit():
        start = int(last_event_id.strip())
    if start is None:
        start = int((await auth.db.execute(text("SELECT coalesce(max(id), 0) FROM processing_events"))).scalar_one())
    # Assina antes de ler o banco: nada se perde entre a leitura e a assinatura.
    pubsub = redis.pubsub()
    await pubsub.subscribe(events.channel(settings.events_prefix, user_id))

    async def stream() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        # API e worker publicam em paralelo: as mensagens podem chegar fora de ordem. Lembra o que já foi enviado em
        # vez de exigir ordem (um id menor que o último ainda pode ser novo).
        sent: set[int] = set()
        try:
            yield "retry: 3000\n\n"
            async with db.session(user_id) as s:
                backlog = await events.since(s, start)
            for message in backlog:
                sent.add(message["id"])
                yield _sse(message)
            deadline = loop.time() + settings.events_max_seconds
            next_beat = loop.time() + settings.events_heartbeat_seconds
            while loop.time() < deadline:
                wait = max(0.0, min(1.0, next_beat - loop.time()))
                raw = await pubsub.get_message(ignore_subscribe_messages=True, timeout=wait)
                if raw is not None:
                    message = json.loads(raw["data"])
                    if message.get("kind") == "analysis":
                        yield _sse(message)
                    elif message["id"] > start and message["id"] not in sent:
                        sent.add(message["id"])
                        yield _sse(message)
                if loop.time() >= next_beat:
                    async with db.session(user_id) as s:
                        if not await sessions.is_active(s, session_id):
                            yield 'event: end\ndata: {"reason":"session_ended"}\n\n'
                            return
                    yield ": vivo\n\n"
                    next_beat = loop.time() + settings.events_heartbeat_seconds
            yield 'event: end\ndata: {"reason":"timeout"}\n\n'
        finally:
            await pubsub.unsubscribe()
            await pubsub.aclose()

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    )


@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(document_id: uuid.UUID, auth: AuthedDep, cipher: CipherDep) -> DocumentOut:
    exams = await _exams(auth.db, [document_id])
    return _out(await _get(auth.db, document_id), cipher, auth.user_id, exams.get(document_id))


@router.delete("/{document_id}", status_code=204)
async def delete_document(
    document_id: uuid.UUID,
    auth: AuthedDep,
    settings: SettingsDep,
    store: StoreDep,
    background: BackgroundTasks,
    request: Request,
) -> Response:
    """Cancela um envio ou exclui um documento: apaga os objetos (quarentena e guardado), a linha e os eventos. Um
    documento pronto entra na análise: excluí-lo pede a análise de novo (as notas mudam)."""
    row = await _get(auth.db, document_id, lock=True)
    await store.delete(store.quarantine, row.quarantine_key)  # type: ignore[attr-defined]
    if row.storage_key:  # type: ignore[attr-defined]
        await store.delete(store.documents, row.storage_key)  # type: ignore[attr-defined]
    else:
        # O worker pode estar gravando agora: apaga também onde o objeto final iria ficar.
        await store.delete(store.documents, document_key(auth.user_id, document_id))
    await auth.db.execute(text("DELETE FROM documents WHERE id = :d"), {"d": document_id})
    await audit.record(
        auth.db,
        action="document_deleted",
        user_id=auth.user_id,
        resource=str(document_id),
        ip_hash=ip_hash(request, settings),
    )
    if row.status == "ready":  # type: ignore[attr-defined]
        request_analysis(background, request, auth.user_id, "exam_deleted")
    return Response(status_code=204)


@router.post("/{document_id}/link", response_model=DocumentLink)
async def document_link(
    document_id: uuid.UUID, body: DocumentLinkIn, auth: AuthedDep, tickets: TicketsDep
) -> DocumentLink | Response:
    """Link de uso único (60 s) para abrir o PDF numa aba ou baixar. Só para documentos já guardados."""
    row = await _get(auth.db, document_id)
    if row.status not in _STORED:  # type: ignore[attr-defined]
        return problem(409, "Este documento ainda não está disponível.", code="not_stored")
    secret = await tickets.issue(Ticket(auth.user_id, document_id, body.disposition))
    return DocumentLink(url=f"/api/v1/documents/{document_id}/content?t={secret}", expires_in=tickets.ttl)


def _content_disposition(disposition: str, filename: str) -> str:
    """Nome em ASCII para navegadores antigos e em UTF-8 (RFC 6266/5987) para os outros."""
    ascii_name = "".join(c if c.isascii() and c.isprintable() and c not in '"\\;' else "_" for c in filename)
    return f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


# O visualizador de PDF do Chrome não abre com CSP `sandbox` (ERR_BLOCKED_BY_CLIENT), então a defesa é a CSP sem
# nenhuma fonte, o `nosniff` e o tipo fixo: o arquivo só é tratado como PDF, nunca como página.
_CONTENT_HEADERS = {
    "Cache-Control": "no-store, private",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
}


@router.get("/{document_id}/content", include_in_schema=True)
async def document_content(
    document_id: uuid.UUID,
    t: Annotated[str, Query(min_length=1, max_length=200)],
    db: DatabaseDep,
    settings: SettingsDep,
    cipher: CipherDep,
    store: StoreDep,
    ring: KeyRingDep,
    tickets: TicketsDep,
    request: Request,
) -> Response:
    """Devolve o PDF decifrado. Não usa o token de acesso: vale o link de uso único de `POST .../link`."""
    ticket = await tickets.redeem(t)
    if ticket is None or ticket.kind != "document" or ticket.document_id != document_id:
        return problem(404, "Link inválido ou expirado. Abra o documento de novo.", code="invalid_link")
    async with db.session(ticket.user_id) as s:
        row = (
            await s.execute(
                text("SELECT filename_enc, status, storage_key FROM documents WHERE id = :d"), {"d": document_id}
            )
        ).first()
        if row is None or row.status not in _STORED or not row.storage_key:
            return problem(404, "Documento não encontrado", code="not_found")
        dek = await user_dek(s, ring, ticket.user_id, create=False)
        filename = cipher.decrypt(row.filename_enc, ticket.user_id).decode()
        await audit.record(
            s,
            action="document_viewed" if ticket.disposition == "inline" else "document_downloaded",
            user_id=ticket.user_id,
            resource=str(document_id),
            ip_hash=ip_hash(request, settings),
        )
    if dek is None:
        raise HTTPException(500, "Chave do documento indisponível")
    blob = await store.read(store.documents, row.storage_key, max_bytes=settings.max_upload_bytes + 1024)
    try:
        data = decrypt_document(dek, document_id, blob)
    except CryptoError as exc:
        _log.error("document_decrypt_failed", document_id=str(document_id))
        raise HTTPException(500, "Não foi possível abrir o documento") from exc
    return Response(
        content=data,
        media_type="application/pdf",
        headers={**_CONTENT_HEADERS, "Content-Disposition": _content_disposition(ticket.disposition, filename)},
    )
