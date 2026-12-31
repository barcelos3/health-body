"""Exclusão da conta (Fase 6, PR 4, decisão D2).

`POST /v1/me/delete` com a senha, o código da verificação em duas etapas (se ativa) e a palavra "EXCLUIR". Na mesma
transação, a função `delete_account` grava o recibo pseudônimo, destrói a chave da pessoa (*crypto-shredding*), apaga
a trilha de auditoria e a conta, com tudo o que depende dela em cascata, inclusive as sessões. Depois da resposta:
o worker apaga a pasta da pessoa nos buckets (se a fila não responder, a própria API apaga), os contadores dela no
Redis somem e um e-mail confirma a exclusão para o endereço lido antes de apagar. Responde `204` e apaga o cookie.
"""

import hashlib
import hmac
import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from sqlalchemy import text
from starlette.exceptions import HTTPException

from health_body_api.config import Settings, get_settings
from health_body_api.deps import (
    Authed,
    get_authed,
    get_cipher,
    get_limiter,
    get_mailer,
    get_passwords,
    get_recovery_hasher,
)
from health_body_api.errors import problem, rate_limited
from health_body_api.mail import Mailer, account_deleted_email, send_safely
from health_body_api.queue import TaskQueue
from health_body_api.routers_mfa import _account, _check_factor
from health_body_api.routers_session import _clear_refresh_cookie
from health_body_api.schemas import AccountDeleteIn, MfaFactorIn
from health_body_api.security.crypto import ColumnCipher
from health_body_api.security.passwords import PasswordService, RecoveryCodeHasher
from health_body_api.security.ratelimit import RateLimiter
from health_body_api.storage import ObjectStore

_log = structlog.get_logger("account_deletion")


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/v1/me", tags=["me"], dependencies=[Depends(_no_store)])

AuthedDep = Annotated[Authed, Depends(get_authed)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
PasswordsDep = Annotated[PasswordService, Depends(get_passwords)]
LimiterDep = Annotated[RateLimiter, Depends(get_limiter)]
MailerDep = Annotated[Mailer, Depends(get_mailer)]
CipherDep = Annotated[ColumnCipher, Depends(get_cipher)]
HasherDep = Annotated[RecoveryCodeHasher, Depends(get_recovery_hasher)]

_RECEIPT_CONTEXT = b"health-body:account-deletion:v1:"
_BUCKETS = ("quarantine", "documents", "exports")


def receipt_subject(key: str, user_id: uuid.UUID) -> bytes:
    """Identificador pseudônimo do recibo: HMAC-SHA256 do id da pessoa, com a chave do servidor e um contexto próprio
    (a mesma chave do `ip_hash` nunca produz o mesmo valor para outro uso). Sem a chave, não leva de volta à pessoa."""
    return hmac.new(key.encode(), _RECEIPT_CONTEXT + user_id.bytes, hashlib.sha256).digest()


async def _remove_objects(request: Request, user_id: uuid.UUID) -> None:
    """Põe a remoção dos objetos na fila do worker; se a fila não responder, a API apaga ela mesma. Os objetos já
    estão ilegíveis (a chave foi destruída); falhar aqui só deixa lixo cifrado, que o log registra."""
    queue: TaskQueue | None = getattr(request.app.state, "queue", None)
    if queue is not None:
        try:
            await queue.enqueue_account_objects(user_id)
            return
        except Exception:
            _log.warning("enqueue_account_objects_failed")
    store: ObjectStore | None = getattr(request.app.state, "store", None)
    if store is None:
        _log.error("account_objects_left", reason="no_queue_no_store")
        return
    try:
        for name in _BUCKETS:
            await store.delete_prefix(getattr(store, name), f"{user_id}/")
    except Exception:
        _log.exception("account_objects_left", reason="storage_error")


async def _forget(limiter: RateLimiter, user_id: uuid.UUID, email: str) -> None:
    try:
        await limiter.forget(user_id, email)
    except Exception:
        _log.warning("forget_limits_failed")


@router.post("/delete", status_code=204)
async def delete_account(
    body: AccountDeleteIn,
    auth: AuthedDep,
    settings: SettingsDep,
    passwords: PasswordsDep,
    limiter: LimiterDep,
    mailer: MailerDep,
    cipher: CipherDep,
    hasher: HasherDep,
    background: BackgroundTasks,
    request: Request,
) -> Response:
    """Exclui a conta e todos os dados, na hora. Não tem volta: por isso a senha, o segundo fator e a palavra."""
    if wait := await limiter.reauth_blocked_for(auth.user_id):
        return rate_limited(wait, code="reauth_locked")
    if wait := await limiter.mfa_blocked_for(auth.user_id):
        return rate_limited(wait, code="mfa_locked")
    account = await _account(auth.db, auth.user_id)
    if account is None:
        raise HTTPException(401, "Não autenticado", headers={"WWW-Authenticate": "Bearer"})
    if not await passwords.verify(account.password_hash, body.password):
        await limiter.register_reauth_failure(auth.user_id)
        return problem(400, "Senha incorreta.", code="invalid_current_password")
    await limiter.clear_reauth_failures(auth.user_id)

    if account.mfa_enabled_at is not None and account.mfa_secret_enc is not None:
        if body.code is None and body.recovery_code is None:
            return problem(400, "Digite o código da verificação em duas etapas.", code="mfa_required")
        factor = MfaFactorIn(code=body.code, recovery_code=body.recovery_code)
        if await _check_factor(auth.db, cipher, hasher, auth.user_id, account.mfa_secret_enc, factor) is None:
            await limiter.register_mfa_failure(auth.user_id)
            return problem(400, "Código incorreto.", code="invalid_code")
        await limiter.clear_mfa_failures(auth.user_id)

    if settings.ip_hash_key is None:
        return problem(503, "Serviço indisponível. Tente de novo em instantes.")
    subject = receipt_subject(settings.ip_hash_key.get_secret_value(), auth.user_id)
    documents = (
        await auth.db.execute(text("SELECT delete_account(:u, :s)"), {"u": auth.user_id, "s": subject})
    ).scalar_one()
    _log.info("account_deleted", documents=documents)  # sem id nem e-mail: só o recibo identifica

    email: str = account.email
    background.add_task(_remove_objects, request, auth.user_id)
    background.add_task(_forget, limiter, auth.user_id, email)
    background.add_task(send_safely, mailer, account_deleted_email(settings, email))
    response = Response(status_code=204)
    _clear_refresh_cookie(response, settings)
    return response
