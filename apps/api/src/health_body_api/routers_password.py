"""Recuperação de senha por e-mail.

`forgot` responde sempre o mesmo (202), exista a conta ou não. O link vale 30 minutos e uma vez; o token vai no
fragmento da URL. Redefinir revoga todas as sessões, libera o bloqueio de login e avisa o dono por e-mail.
A senha nova passa pela mesma política do cadastro; se for recusada, o link continua valendo.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from sqlalchemy import text

from health_body_api import audit, sessions
from health_body_api.config import Settings, get_settings
from health_body_api.db import Database
from health_body_api.deps import get_database, get_limiter, get_mailer, get_passwords
from health_body_api.errors import problem, rate_limited
from health_body_api.mail import Mailer, password_changed_email, password_reset_email, send_safely
from health_body_api.models import EmailToken
from health_body_api.schemas import ForgotIn, PasswordResetDone, ResetIn, ResetRequested
from health_body_api.security.net import client_ip, ip_hash
from health_body_api.security.passwords import PasswordService, normalize_password
from health_body_api.security.ratelimit import RateLimiter
from health_body_api.security.tokens import issue_token, parse_token


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/v1/auth/password", tags=["auth"], dependencies=[Depends(_no_store)])

DatabaseDep = Annotated[Database, Depends(get_database)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
MailerDep = Annotated[Mailer, Depends(get_mailer)]
PasswordsDep = Annotated[PasswordService, Depends(get_passwords)]
LimiterDep = Annotated[RateLimiter, Depends(get_limiter)]

_INVALID_LINK = "Link inválido ou expirado."


@router.post("/forgot", status_code=202, response_model=ResetRequested)
async def forgot(
    body: ForgotIn,
    request: Request,
    background: BackgroundTasks,
    db: DatabaseDep,
    settings: SettingsDep,
    mailer: MailerDep,
    limiter: LimiterDep,
) -> ResetRequested | Response:
    quota = await limiter.hit("forgot_ip", client_ip(request, settings), limit=settings.forgot_ip_limit, window=3600)
    if not quota.allowed:
        return rate_limited(quota.retry_after)
    ip = ip_hash(request, settings)
    async with db.session() as s:
        account = (await s.execute(text("SELECT * FROM auth_lookup_user(:e)"), {"e": body.email})).first()
    if account is not None and account.status == "active":
        token = issue_token(account.id)
        expires = datetime.now(UTC) + timedelta(minutes=settings.password_reset_ttl_minutes)
        async with db.session(account.id) as s:
            # O link anterior deixa de valer: só o mais recente funciona.
            await s.execute(
                text("UPDATE email_tokens SET used_at = now() WHERE purpose = 'reset_password' AND used_at IS NULL")
            )
            s.add(EmailToken(user_id=account.id, purpose="reset_password", token_hash=token.digest, expires_at=expires))
            await audit.record(s, action="password_reset_requested", user_id=account.id, ip_hash=ip)
        if await limiter.may_send_mail(body.email):
            background.add_task(send_safely, mailer, password_reset_email(settings, body.email, token.value))
    else:
        # Conta inexistente ou bloqueada: o mesmo número de idas ao banco, e nenhum e-mail.
        issue_token(uuid.uuid4())
        async with db.session() as s:
            await s.execute(text("SELECT 1"))
            await audit.record(s, actor="anonymous", action="password_reset_unknown", ip_hash=ip)
    return ResetRequested(status="reset_sent")


@router.post("/reset", response_model=PasswordResetDone)
async def reset(
    body: ResetIn,
    request: Request,
    background: BackgroundTasks,
    db: DatabaseDep,
    settings: SettingsDep,
    mailer: MailerDep,
    passwords: PasswordsDep,
    limiter: LimiterDep,
) -> PasswordResetDone | Response:
    quota = await limiter.hit("reset_ip", client_ip(request, settings), limit=settings.reset_ip_limit, window=3600)
    if not quota.allowed:
        return rate_limited(quota.retry_after)
    parsed = parse_token(body.token)
    if parsed is None:
        return problem(400, _INVALID_LINK, code="invalid_link")
    user_id, digest = parsed

    # 1) O link ainda vale? (sem consumir: uma senha recusada não gasta o link)
    async with db.session(user_id) as s:
        row = (
            await s.execute(
                text(
                    "SELECT u.email FROM email_tokens t JOIN users u ON u.id = t.user_id "
                    "WHERE t.token_hash = :h AND t.purpose = 'reset_password' AND t.used_at IS NULL "
                    "AND t.expires_at > now() AND u.status = 'active'"
                ),
                {"h": digest},
            )
        ).first()
    if row is None:
        return problem(400, _INVALID_LINK, code="invalid_link")
    email: str = row.email

    password = normalize_password(body.password)
    if violations := passwords.policy.violations(password, email=email):
        return problem(422, "Dados inválidos", errors=[{"field": "password", "code": c} for c in violations])
    new_hash = await passwords.hash(password)

    # 2) Consome o link e troca a senha na mesma transação (dois cliques: um só vence).
    ip = ip_hash(request, settings)
    async with db.session(user_id) as s:
        used = (
            await s.execute(
                text(
                    "UPDATE email_tokens SET used_at = now() WHERE token_hash = :h AND purpose = 'reset_password' "
                    "AND used_at IS NULL AND expires_at > now() RETURNING id"
                ),
                {"h": digest},
            )
        ).first()
        if used is None:
            return problem(400, _INVALID_LINK, code="invalid_link")
        await s.execute(
            text(
                "UPDATE users SET password_hash = :h, email_verified_at = coalesce(email_verified_at, now()), "
                "password_changed_at = now(), updated_at = now() WHERE id = :u"
            ),
            {"h": new_hash, "u": user_id},
        )
        await s.execute(
            text("UPDATE email_tokens SET used_at = now() WHERE purpose = 'reset_password' AND used_at IS NULL")
        )
        revoked = await sessions.revoke_all_sessions(s, reason="password_reset")
        await audit.record(s, action="password_reset", user_id=user_id, resource=str(revoked), ip_hash=ip)
    await limiter.unlock_account(email)
    if await limiter.may_send_mail(email):
        background.add_task(send_safely, mailer, password_changed_email(settings, email))
    return PasswordResetDone(status="password_reset")
