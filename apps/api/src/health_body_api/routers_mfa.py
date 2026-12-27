"""Verificação em duas etapas (TOTP) e códigos de recuperação.

O segredo fica cifrado (AES-GCM, preso ao usuário). Cada código TOTP vale uma vez (guarda-se o último
passo aceito). Erros de código, de qualquer endpoint, contam num único limite por usuário.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from health_body_api import audit, sessions
from health_body_api.config import Settings, get_settings
from health_body_api.db import Database
from health_body_api.deps import (
    Authed,
    get_authed,
    get_cipher,
    get_database,
    get_limiter,
    get_mailer,
    get_passwords,
    get_recovery_hasher,
    get_tokens,
    require_csrf,
)
from health_body_api.errors import problem, rate_limited
from health_body_api.mail import Mailer, mfa_change_email, send_safely
from health_body_api.routers_session import _no_store, _set_refresh_cookie
from health_body_api.schemas import (
    LoginOut,
    MfaCodesOut,
    MfaConfirmIn,
    MfaDisableIn,
    MfaEnrollOut,
    MfaFactorIn,
    MfaVerifyIn,
)
from health_body_api.security import totp
from health_body_api.security.crypto import ColumnCipher, CryptoError
from health_body_api.security.device import device_label
from health_body_api.security.jwt import TokenService
from health_body_api.security.net import ip_hash
from health_body_api.security.passwords import PasswordService, RecoveryCodeHasher
from health_body_api.security.ratelimit import RateLimiter

router = APIRouter(prefix="/v1/auth/mfa", tags=["mfa"], dependencies=[Depends(_no_store), Depends(require_csrf)])

DatabaseDep = Annotated[Database, Depends(get_database)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
PasswordsDep = Annotated[PasswordService, Depends(get_passwords)]
TokensDep = Annotated[TokenService, Depends(get_tokens)]
LimiterDep = Annotated[RateLimiter, Depends(get_limiter)]
CipherDep = Annotated[ColumnCipher, Depends(get_cipher)]
AuthedDep = Annotated[Authed, Depends(get_authed)]
HasherDep = Annotated[RecoveryCodeHasher, Depends(get_recovery_hasher)]
MailerDep = Annotated[Mailer, Depends(get_mailer)]

_INVALID_CODE = "Código incorreto."


async def _account(s: AsyncSession, user_id: uuid.UUID) -> Row[Any] | None:
    return (
        await s.execute(
            text("SELECT id, email, status, password_hash, mfa_secret_enc, mfa_enabled_at FROM users WHERE id = :u"),
            {"u": user_id},
        )
    ).first()


async def _consume_totp(s: AsyncSession, user_id: uuid.UUID, secret: str, code: str) -> bool:
    """Aceita o código uma só vez: o passo só avança, e a gravação é atômica (duas requisições, uma vence)."""
    step = totp.matching_step(secret, code)
    if step is None:
        return False
    row = (
        await s.execute(
            text(
                "UPDATE users SET mfa_last_used_step = :step "
                "WHERE id = :u AND (mfa_last_used_step IS NULL OR mfa_last_used_step < :step) RETURNING id"
            ),
            {"step": step, "u": user_id},
        )
    ).first()
    return row is not None


async def _consume_recovery(s: AsyncSession, hasher: RecoveryCodeHasher, user_id: uuid.UUID, value: str) -> bool:
    """Confere o código contra os não usados (hash com sal: não dá para buscar pelo hash) e o marca usado."""
    normalized = totp.normalize_recovery_code(value)
    if normalized is None:
        return False
    rows = (await s.execute(text("SELECT id, code_hash FROM mfa_recovery_codes WHERE used_at IS NULL"))).all()
    match: uuid.UUID | None = None
    for row in rows:  # confere todos: o tempo não revela qual posição bateu
        if await hasher.verify(bytes(row.code_hash), normalized) and match is None:
            match = row.id
    if match is None:
        return False
    # Marca usado só se ainda não estiver (duas requisições com o mesmo código: uma vence).
    used = (
        await s.execute(
            text("UPDATE mfa_recovery_codes SET used_at = now() WHERE id = :id AND used_at IS NULL RETURNING id"),
            {"id": match},
        )
    ).first()
    return used is not None


async def _recovery_left(s: AsyncSession) -> int:
    return int((await s.execute(text("SELECT count(*) FROM mfa_recovery_codes WHERE used_at IS NULL"))).scalar_one())


async def _check_factor(
    s: AsyncSession,
    cipher: ColumnCipher,
    hasher: RecoveryCodeHasher,
    user_id: uuid.UUID,
    secret_enc: bytes,
    factor: MfaFactorIn,
) -> str | None:
    """Confere o segundo fator. Devolve 'totp' ou 'recovery' se valeu, None se não."""
    if factor.recovery_code is not None:
        return "recovery" if await _consume_recovery(s, hasher, user_id, factor.recovery_code) else None
    try:
        secret = cipher.decrypt(secret_enc, user_id).decode()
    except CryptoError:
        return None
    return "totp" if factor.code is not None and await _consume_totp(s, user_id, secret, factor.code) else None


async def _new_recovery_codes(s: AsyncSession, hasher: RecoveryCodeHasher, user_id: uuid.UUID) -> list[str]:
    """Substitui todos os códigos de recuperação por 10 novos. Só aqui eles aparecem em claro."""
    await s.execute(text("DELETE FROM mfa_recovery_codes WHERE user_id = :u"), {"u": user_id})
    codes: list[str] = []
    while len(codes) < totp.RECOVERY_COUNT:
        code = totp.new_recovery_code()
        if code not in codes:
            codes.append(code)
    for code in codes:
        await s.execute(
            text("INSERT INTO mfa_recovery_codes (user_id, code_hash) VALUES (:u, :h)"),
            {"u": user_id, "h": await hasher.hash(totp.normalize_recovery_code(code) or "")},
        )
    return codes


async def _reauth_failed(
    passwords: PasswordService, limiter: RateLimiter, account: Row[Any], password: str, user_id: uuid.UUID
) -> Response | None:
    """Mudar a configuração do MFA pede a senha de novo (ASVS 7.5.1). Erros contam no limite da troca de senha."""
    if wait := await limiter.reauth_blocked_for(user_id):
        return rate_limited(wait, code="reauth_locked")
    if not await passwords.verify(account.password_hash, password):
        await limiter.register_reauth_failure(user_id)
        return problem(400, "Senha incorreta.", code="invalid_current_password")
    await limiter.clear_reauth_failures(user_id)
    return None


def _notify(
    background: BackgroundTasks, mailer: Mailer, settings: Settings, limiter_ok: bool, to: str, event: str
) -> None:
    if limiter_ok:
        background.add_task(send_safely, mailer, mfa_change_email(settings, to, event))


@router.post("/enroll", response_model=MfaEnrollOut)
async def enroll(
    auth: AuthedDep, cipher: CipherDep, settings: SettingsDep, request: Request
) -> MfaEnrollOut | Response:
    """Começa a ativação: gera o segredo (ainda inativo) e o endereço `otpauth://` do QR code."""
    account = await _account(auth.db, auth.user_id)
    if account is None:
        return problem(401, "Não autenticado")
    if account.mfa_enabled_at is not None:
        return problem(409, "A verificação em duas etapas já está ativa.", code="mfa_already_enabled")
    email = (await auth.db.execute(text("SELECT email FROM users WHERE id = :u"), {"u": auth.user_id})).scalar_one()
    secret = totp.new_secret()
    await auth.db.execute(
        text("UPDATE users SET mfa_secret_enc = :s, mfa_last_used_step = NULL, updated_at = now() WHERE id = :u"),
        {"s": cipher.encrypt(secret.encode(), auth.user_id), "u": auth.user_id},
    )
    await audit.record(auth.db, action="mfa_enroll_started", user_id=auth.user_id, ip_hash=ip_hash(request, settings))
    return MfaEnrollOut(secret=secret, otpauth_uri=totp.provisioning_uri(secret, email, settings.mfa_issuer))


@router.post("/activate", response_model=MfaCodesOut)
async def activate(
    body: MfaConfirmIn,
    auth: AuthedDep,
    cipher: CipherDep,
    hasher: HasherDep,
    passwords: PasswordsDep,
    limiter: LimiterDep,
    mailer: MailerDep,
    background: BackgroundTasks,
    settings: SettingsDep,
    request: Request,
) -> MfaCodesOut | Response:
    """Confirma com a senha e um código do app, liga o MFA e devolve os códigos de recuperação (única vez)."""
    if wait := await limiter.mfa_blocked_for(auth.user_id):
        return rate_limited(wait, code="mfa_locked")
    account = await _account(auth.db, auth.user_id)
    if account is None or account.mfa_secret_enc is None:
        return problem(409, "Comece a ativação antes.", code="mfa_not_enrolled")
    if account.mfa_enabled_at is not None:
        return problem(409, "A verificação em duas etapas já está ativa.", code="mfa_already_enabled")
    if failed := await _reauth_failed(passwords, limiter, account, body.password, auth.user_id):
        return failed
    factor = MfaFactorIn(code=body.code)
    if await _check_factor(auth.db, cipher, hasher, auth.user_id, account.mfa_secret_enc, factor) != "totp":
        await limiter.register_mfa_failure(auth.user_id)
        return problem(400, _INVALID_CODE, code="invalid_code")
    await limiter.clear_mfa_failures(auth.user_id)
    await auth.db.execute(
        text("UPDATE users SET mfa_enabled_at = now(), updated_at = now() WHERE id = :u"), {"u": auth.user_id}
    )
    codes = await _new_recovery_codes(auth.db, hasher, auth.user_id)
    await audit.record(auth.db, action="mfa_enabled", user_id=auth.user_id, ip_hash=ip_hash(request, settings))
    _notify(background, mailer, settings, await limiter.may_send_mail(account.email), account.email, "enabled")
    return MfaCodesOut(recovery_codes=codes)


@router.post("/verify", response_model=LoginOut)
async def verify(
    body: MfaVerifyIn,
    request: Request,
    response: Response,
    db: DatabaseDep,
    settings: SettingsDep,
    tokens: TokensDep,
    cipher: CipherDep,
    hasher: HasherDep,
    limiter: LimiterDep,
) -> LoginOut | Response:
    """Segunda etapa do login: troca o `mfa_token` mais um código (ou código de recuperação) por uma sessão."""
    user_id = tokens.decode_mfa_challenge(body.mfa_token)
    if user_id is None:
        return problem(401, "Entre de novo.", code="invalid_challenge")
    if wait := await limiter.mfa_blocked_for(user_id):
        return rate_limited(wait, code="mfa_locked")
    ip_h = ip_hash(request, settings)
    async with db.session(user_id) as s:
        account = await _account(s, user_id)
        if (
            account is None
            or account.status != "active"
            or account.mfa_enabled_at is None
            or not account.mfa_secret_enc
        ):
            return problem(401, "Entre de novo.", code="invalid_challenge")
        used = await _check_factor(s, cipher, hasher, user_id, account.mfa_secret_enc, body)
        if used is None:
            await limiter.register_mfa_failure(user_id)
            await audit.record(s, action="mfa_failed", user_id=user_id, ip_hash=ip_h)
            return problem(401, _INVALID_CODE, code="invalid_code")
        await limiter.clear_mfa_failures(user_id)
        session_id, refresh, _ = await sessions.create_session(
            s, user_id, settings, device=device_label(request.headers.get("user-agent")), ip_hash=ip_h
        )
        await audit.record(
            s,
            action="login_mfa_recovery" if used == "recovery" else "login",
            user_id=user_id,
            resource=str(session_id),
            ip_hash=ip_h,
        )
        left = await _recovery_left(s) if used == "recovery" else None
    _set_refresh_cookie(response, settings, refresh.value)
    return LoginOut(
        status="authenticated",
        access_token=tokens.issue_access(user_id, session_id),
        token_type="bearer",  # noqa: S106
        expires_in=tokens.access_ttl,
        recovery_codes_left=left,
    )


@router.post("/recovery-codes", response_model=MfaCodesOut)
async def regenerate_recovery_codes(
    body: MfaConfirmIn,
    auth: AuthedDep,
    cipher: CipherDep,
    hasher: HasherDep,
    passwords: PasswordsDep,
    limiter: LimiterDep,
    mailer: MailerDep,
    background: BackgroundTasks,
    settings: SettingsDep,
    request: Request,
) -> MfaCodesOut | Response:
    """Gera 10 códigos novos (os antigos deixam de valer). Exige a senha e um código atual do app."""
    if wait := await limiter.mfa_blocked_for(auth.user_id):
        return rate_limited(wait, code="mfa_locked")
    account = await _account(auth.db, auth.user_id)
    if account is None or account.mfa_enabled_at is None or account.mfa_secret_enc is None:
        return problem(409, "A verificação em duas etapas não está ativa.", code="mfa_not_enabled")
    if failed := await _reauth_failed(passwords, limiter, account, body.password, auth.user_id):
        return failed
    factor = MfaFactorIn(code=body.code)
    if await _check_factor(auth.db, cipher, hasher, auth.user_id, account.mfa_secret_enc, factor) != "totp":
        await limiter.register_mfa_failure(auth.user_id)
        return problem(400, _INVALID_CODE, code="invalid_code")
    await limiter.clear_mfa_failures(auth.user_id)
    codes = await _new_recovery_codes(auth.db, hasher, auth.user_id)
    await audit.record(
        auth.db, action="mfa_recovery_regenerated", user_id=auth.user_id, ip_hash=ip_hash(request, settings)
    )
    _notify(background, mailer, settings, await limiter.may_send_mail(account.email), account.email, "codes")
    return MfaCodesOut(recovery_codes=codes)


@router.delete("", status_code=204)
async def disable(
    body: MfaDisableIn,
    auth: AuthedDep,
    cipher: CipherDep,
    hasher: HasherDep,
    passwords: PasswordsDep,
    limiter: LimiterDep,
    mailer: MailerDep,
    background: BackgroundTasks,
    settings: SettingsDep,
    request: Request,
) -> Response:
    """Desliga o MFA. Exige a senha e um segundo fator (código do app ou de recuperação)."""
    if wait := await limiter.mfa_blocked_for(auth.user_id):
        return rate_limited(wait, code="mfa_locked")
    account = await _account(auth.db, auth.user_id)
    if account is None or account.mfa_enabled_at is None or account.mfa_secret_enc is None:
        return problem(409, "A verificação em duas etapas não está ativa.", code="mfa_not_enabled")
    password_ok = await passwords.verify(account.password_hash, body.password)
    used = await _check_factor(auth.db, cipher, hasher, auth.user_id, account.mfa_secret_enc, body)
    if not password_ok or used is None:
        await limiter.register_mfa_failure(auth.user_id)
        return problem(400, "Senha ou código incorretos.", code="invalid_credentials")
    await limiter.clear_mfa_failures(auth.user_id)
    await auth.db.execute(
        text(
            "UPDATE users SET mfa_secret_enc = NULL, mfa_enabled_at = NULL, mfa_last_used_step = NULL, "
            "updated_at = now() WHERE id = :u"
        ),
        {"u": auth.user_id},
    )
    await auth.db.execute(text("DELETE FROM mfa_recovery_codes WHERE user_id = :u"), {"u": auth.user_id})
    await audit.record(auth.db, action="mfa_disabled", user_id=auth.user_id, ip_hash=ip_hash(request, settings))
    _notify(background, mailer, settings, await limiter.may_send_mail(account.email), account.email, "disabled")
    return Response(status_code=204)
