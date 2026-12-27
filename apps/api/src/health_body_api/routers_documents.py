"""Envio de PDFs (Fase 2): a API registra o documento e assina a URL; o arquivo vai direto ao armazenamento.

1. `POST /v1/documents` confere consentimento, limites e duplicidade e devolve a URL de envio (PUT, 5 min).
2. O navegador envia o arquivo à quarentena e chama `POST /v1/documents/{id}/complete`.
3. A API confere que o objeto chegou com o tamanho declarado e põe na fila do worker (validação, antivírus, cifra).

Todas as rotas exigem `Authorization: Bearer` e respondem `no-store`. A RLS limita tudo ao dono: o id de um documento
de outra pessoa responde 404, igual a um id que não existe.
"""

import uuid
from datetime import datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from health_body_api import audit, consent
from health_body_api.config import Settings, get_settings
from health_body_api.deps import Authed, get_authed, get_cipher, get_keyring, get_limiter, get_queue, get_store
from health_body_api.errors import problem, rate_limited
from health_body_api.queue import TaskQueue
from health_body_api.schemas import DocumentCreated, DocumentCreateIn, DocumentOut, DocumentsOut, UploadTarget
from health_body_api.security.crypto import ColumnCipher
from health_body_api.security.keys import KeyRing, user_dek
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

_COLUMNS = (
    "id, filename_enc, size_bytes, status, reject_reason, page_count, created_at, uploaded_at, stored_at, "
    "quarantine_key, storage_key"
)
# Documentos que ocupam espaço e contam no limite: recusados e expirados não contam.
_LIVE = "status NOT IN ('rejected', 'expired')"


def _out(row: object, cipher: ColumnCipher, user_id: uuid.UUID) -> DocumentOut:
    r = row  # linha do SQLAlchemy com as colunas de _COLUMNS
    return DocumentOut(
        id=r.id,  # type: ignore[attr-defined]
        filename=cipher.decrypt(r.filename_enc, user_id).decode(),  # type: ignore[attr-defined]
        size_bytes=r.size_bytes,  # type: ignore[attr-defined]
        status=r.status,  # type: ignore[attr-defined]
        reject_reason=r.reject_reason,  # type: ignore[attr-defined]
        page_count=r.page_count,  # type: ignore[attr-defined]
        created_at=r.created_at,  # type: ignore[attr-defined]
        uploaded_at=r.uploaded_at,  # type: ignore[attr-defined]
        stored_at=r.stored_at,  # type: ignore[attr-defined]
    )


async def _get(s: AsyncSession, document_id: uuid.UUID, *, lock: bool = False) -> object:
    sql = f"SELECT {_COLUMNS} FROM documents WHERE id = :d" + (" FOR UPDATE" if lock else "")  # noqa: S608
    row = (await s.execute(text(sql), {"d": document_id})).first()
    if row is None:
        raise HTTPException(404, "Documento não encontrado")
    return row


async def _event(s: AsyncSession, document_id: uuid.UUID, user_id: uuid.UUID, stage: str, status: str) -> None:
    await s.execute(
        text("INSERT INTO processing_events (document_id, user_id, stage, status) VALUES (:d, :u, :st, :ss)"),
        {"d": document_id, "u": user_id, "st": stage, "ss": status},
    )


@router.post("", status_code=201, response_model=DocumentCreated)
async def create_document(
    body: DocumentCreateIn,
    auth: AuthedDep,
    settings: SettingsDep,
    cipher: CipherDep,
    store: StoreDep,
    ring: KeyRingDep,
    limiter: LimiterDep,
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
    await _event(auth.db, document_id, auth.user_id, "upload", "started")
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
    background: BackgroundTasks,
) -> DocumentOut | Response:
    """O navegador terminou o PUT. Confere o objeto e põe na fila. Repetir não enfileira de novo."""
    row = await _get(auth.db, document_id, lock=True)
    status: str = row.status  # type: ignore[attr-defined]
    if status in ("uploaded", "scanning", "stored"):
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
    await _event(auth.db, document_id, auth.user_id, "upload", "done")
    background.add_task(_enqueue, queue, auth.user_id, document_id)
    return _out(await _get(auth.db, document_id), cipher, auth.user_id)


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
    return DocumentsOut(
        documents=[_out(r, cipher, auth.user_id) for r in page],
        next_before=page[-1].created_at if len(rows) > limit else None,
    )


@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(document_id: uuid.UUID, auth: AuthedDep, cipher: CipherDep) -> DocumentOut:
    return _out(await _get(auth.db, document_id), cipher, auth.user_id)


@router.delete("/{document_id}", status_code=204)
async def delete_document(
    document_id: uuid.UUID,
    auth: AuthedDep,
    settings: SettingsDep,
    store: StoreDep,
    request: Request,
) -> Response:
    """Cancela um envio ou exclui um documento: apaga os objetos (quarentena e guardado), a linha e os eventos."""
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
    return Response(status_code=204)
