"""Login, renovação e encerramento de sessão.

Sessão = token de acesso curto (JWT, na memória do navegador) + refresh opaco e rotativo (cookie HttpOnly).
Todas as falhas de credencial recebem a mesma resposta; a conta bloqueia depois de poucas falhas.
"""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from sqlalchemy import text

from health_body_api import audit, sessions
from health_body_api.config import Settings, get_settings
from health_body_api.db import Database
from health_body_api.deps import (
    Authed,
    get_authed,
    get_database,
    get_limiter,
    get_mailer,
    get_passwords,
    get_tokens,
    require_csrf,
)
from health_body_api.errors import problem, rate_limited
from health_body_api.mail import Mailer, lockout_email, send_safely
from health_body_api.schemas import LoginIn, LoginOut, TokenOut
from health_body_api.security.device import device_label
from health_body_api.security.jwt import TokenService
from health_body_api.security.net import client_ip, ip_hash
from health_body_api.security.passwords import PasswordService
from health_body_api.security.ratelimit import RateLimiter
from health_body_api.security.tokens import parse_token


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/v1/auth", tags=["auth"], dependencies=[Depends(_no_store), Depends(require_csrf)])

DatabaseDep = Annotated[Database, Depends(get_database)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
MailerDep = Annotated[Mailer, Depends(get_mailer)]
PasswordsDep = Annotated[PasswordService, Depends(get_passwords)]
TokensDep = Annotated[TokenService, Depends(get_tokens)]
LimiterDep = Annotated[RateLimiter, Depends(get_limiter)]
AuthedDep = Annotated[Authed, Depends(get_authed)]


def _set_refresh_cookie(response: Response, settings: Settings, value: str) -> None:
    response.set_cookie(
        settings.refresh_cookie_name,
        value,
        max_age=settings.refresh_ttl_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=settings.refresh_cookie_path,
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        settings.refresh_cookie_name,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=settings.refresh_cookie_path,
    )


_BAD_CREDENTIALS = "E-mail ou senha incorretos."


@router.post("/login", response_model=LoginOut)
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    db: DatabaseDep,
    settings: SettingsDep,
    mailer: MailerDep,
    passwords: PasswordsDep,
    tokens: TokensDep,
    limiter: LimiterDep,
) -> LoginOut | Response:
    ip = client_ip(request, settings)
    ip_h = ip_hash(request, settings)

    # Bloqueio vale para e-mail existente ou não: quem tenta adivinhar não aprende nada pelo bloqueio.
    if wait := await limiter.login_blocked_for(body.email, ip):
        return rate_limited(wait, code="login_locked")

    async with db.session() as s:
        account = (await s.execute(text("SELECT * FROM auth_lookup_user(:e)"), {"e": body.email})).first()

    # Conta inexistente também gasta o tempo de uma verificação de senha.
    if account is None:
        await passwords.burn(body.password)
        valid = False
    else:
        valid = await passwords.verify(account.password_hash, body.password)

    if not valid or account is None or account.status != "active":
        locked_for = await limiter.register_login_failure(body.email, ip)
        async with db.session(account.id if account else None) as s:
            await audit.record(
                s,
                action="login_failed",
                actor="user" if account else "anonymous",
                user_id=account.id if account else None,
                ip_hash=ip_h,
            )
        if locked_for and account is not None and await limiter.may_send_mail(body.email):
            background.add_task(send_safely, mailer, lockout_email(settings, body.email, max(1, locked_for // 60)))
        return problem(401, _BAD_CREDENTIALS, code="invalid_credentials")

    if account.email_verified_at is None:
        # Só chega aqui quem acertou a senha; por isso pode saber que falta confirmar o e-mail.
        return problem(403, "Confirme seu e-mail para entrar.", code="email_not_verified")

    await limiter.clear_login_failures(body.email)

    if passwords.needs_rehash(account.password_hash):
        new_hash = await passwords.hash(body.password)
        async with db.session(account.id) as s:
            await s.execute(
                text("UPDATE users SET password_hash = :h, updated_at = now() WHERE id = :u"),
                {"h": new_hash, "u": account.id},
            )

    if account.mfa_enabled_at is not None:
        # Senha certa, falta o segundo fator: ainda não existe sessão. O código é conferido em /mfa/verify.
        return LoginOut(status="mfa_required", mfa_token=tokens.issue_mfa_challenge(account.id))

    async with db.session(account.id) as s:
        session_id, refresh, _ = await sessions.create_session(
            s, account.id, settings, device=device_label(request.headers.get("user-agent")), ip_hash=ip_h
        )
        await audit.record(s, action="login", user_id=account.id, resource=str(session_id), ip_hash=ip_h)
    _set_refresh_cookie(response, settings, refresh.value)
    return LoginOut(
        status="authenticated",
        access_token=tokens.issue_access(account.id, session_id),
        token_type="bearer",  # noqa: S106
        expires_in=tokens.access_ttl,
    )


@router.post("/refresh", response_model=TokenOut)
async def refresh(
    request: Request,
    response: Response,
    db: DatabaseDep,
    settings: SettingsDep,
    tokens: TokensDep,
) -> TokenOut | Response:
    parsed = parse_token(request.cookies.get(settings.refresh_cookie_name, ""))
    if parsed is None:
        return _refresh_denied(settings)
    user_id, digest = parsed
    async with db.session(user_id) as s:
        rotation = await sessions.rotate_refresh(s, user_id, digest, settings, ip_hash=ip_hash(request, settings))
    if rotation.outcome is not sessions.RefreshOutcome.OK or rotation.refresh is None or rotation.session_id is None:
        return _refresh_denied(settings)
    _set_refresh_cookie(response, settings, rotation.refresh.value)
    return TokenOut(access_token=tokens.issue_access(user_id, rotation.session_id), expires_in=tokens.access_ttl)


def _refresh_denied(settings: Settings) -> Response:
    denied = problem(401, "Sessão expirada. Entre de novo.", code="session_expired")
    _clear_refresh_cookie(denied, settings)
    denied.headers["Cache-Control"] = "no-store"
    return denied


@router.post("/logout", status_code=204)
async def logout(request: Request, db: DatabaseDep, settings: SettingsDep) -> Response:
    """Encerra a sessão do cookie. Sempre 204: sair não deve falhar nem revelar nada."""
    done = Response(status_code=204)
    _clear_refresh_cookie(done, settings)
    parsed = parse_token(request.cookies.get(settings.refresh_cookie_name, ""))
    if parsed is not None:
        user_id, digest = parsed
        async with db.session(user_id) as s:
            row = (
                await s.execute(text("SELECT session_id FROM refresh_tokens WHERE token_hash = :h"), {"h": digest})
            ).first()
            if row is not None:
                await sessions.revoke_session(s, row.session_id, reason="logout")
                await audit.record(
                    s,
                    action="logout",
                    user_id=user_id,
                    resource=str(row.session_id),
                    ip_hash=ip_hash(request, settings),
                )
    return done


@router.post("/logout-all", status_code=204)
async def logout_all(request: Request, auth: AuthedDep, settings: SettingsDep) -> Response:
    """Encerra todas as sessões do usuário, inclusive esta."""
    count = await sessions.revoke_all_sessions(auth.db, reason="logout_all")
    await audit.record(
        auth.db, action="logout_all", user_id=auth.user_id, resource=str(count), ip_hash=ip_hash(request, settings)
    )
    done = Response(status_code=204)
    _clear_refresh_cookie(done, settings)
    return done
