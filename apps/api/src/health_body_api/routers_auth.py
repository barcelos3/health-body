"""Cadastro e verificação de e-mail.

Cadastro e reenvio respondem sempre o mesmo (202, mesmo corpo), exista a conta ou não: quem consulta
a API não descobre quais e-mails têm conta. O que difere (e-mail de verificação para quem é novo, aviso
"já existe uma conta" para quem já tem) acontece só na caixa de entrada do dono do endereço.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException

from health_body_api import age, audit
from health_body_api.config import Settings, get_settings
from health_body_api.consent import CURRENT_VERSIONS
from health_body_api.db import Database
from health_body_api.deps import get_cipher, get_database, get_limiter, get_mailer, get_passwords
from health_body_api.errors import problem, rate_limited
from health_body_api.mail import Mailer, account_exists_email, send_safely, verification_email
from health_body_api.models import Consent, EmailToken, Profile, User
from health_body_api.schemas import Accepted, RegisterIn, ResendIn, Verified, VerifyEmailIn
from health_body_api.security.crypto import ColumnCipher
from health_body_api.security.net import client_ip, ip_hash
from health_body_api.security.passwords import PasswordService, normalize_password
from health_body_api.security.ratelimit import RateLimiter
from health_body_api.security.tokens import issue_token, parse_token


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/v1/auth", tags=["auth"], dependencies=[Depends(_no_store)])

DatabaseDep = Annotated[Database, Depends(get_database)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
MailerDep = Annotated[Mailer, Depends(get_mailer)]
PasswordsDep = Annotated[PasswordService, Depends(get_passwords)]
LimiterDep = Annotated[RateLimiter, Depends(get_limiter)]
CipherDep = Annotated[ColumnCipher, Depends(get_cipher)]


def _is_duplicate_email(exc: IntegrityError) -> bool:
    diag = getattr(exc.orig, "diag", None)
    return getattr(diag, "constraint_name", None) == "uq_users_email"


@router.post("/register", status_code=202, response_model=Accepted)
async def register(
    body: RegisterIn,
    request: Request,
    background: BackgroundTasks,
    db: DatabaseDep,
    settings: SettingsDep,
    mailer: MailerDep,
    passwords: PasswordsDep,
    limiter: LimiterDep,
    cipher: CipherDep,
) -> Accepted | Response:
    quota = await limiter.hit(
        "register_ip", client_ip(request, settings), limit=settings.register_ip_limit, window=3600
    )
    if not quota.allowed:
        return rate_limited(quota.retry_after)
    if (body.terms_version, body.health_data_version) != (
        CURRENT_VERSIONS["terms"],
        CURRENT_VERSIONS["health_data"],
    ):
        return problem(
            409,
            "O texto de consentimento mudou. Recarregue a página e leia de novo.",
            code="consent_version_outdated",
        )

    password = normalize_password(body.password)
    errors = [{"field": "password", "code": c} for c in passwords.policy.violations(password, email=body.email)]
    if code := age.birth_date_error(body.birth_date, age.today_in(settings.default_timezone), settings.min_age_years):
        errors.append({"field": "birth_date", "code": code})
    if errors:
        return problem(422, "Dados inválidos", errors=errors)

    # O hash roda sempre, antes de saber se o e-mail existe: o tempo não revela a conta.
    password_hash = await passwords.hash(password)

    user_id = uuid.uuid4()
    token = issue_token(user_id)
    ip = ip_hash(request, settings)
    expires = datetime.now(UTC) + timedelta(hours=settings.email_verify_ttl_hours)
    try:
        async with db.session(user_id) as s:
            s.add(User(id=user_id, email=body.email, display_name=body.display_name, password_hash=password_hash))
            await s.flush()
            # A data de nascimento entra no perfil, cifrada e presa ao usuário (o aceite de dados de saúde é desta
            # mesma requisição).
            s.add(
                Profile(user_id=user_id, birth_date_enc=cipher.encrypt(body.birth_date.isoformat().encode(), user_id))
            )
            for kind in ("terms", "health_data"):
                s.add(Consent(user_id=user_id, type=kind, version=CURRENT_VERSIONS[kind], ip_hash=ip))
            s.add(EmailToken(user_id=user_id, purpose="verify_email", token_hash=token.digest, expires_at=expires))
            await audit.record(s, action="register", user_id=user_id, ip_hash=ip)
    except IntegrityError as exc:
        if not _is_duplicate_email(exc):
            raise
        async with db.session() as s:
            await audit.record(s, actor="anonymous", action="register_duplicate", ip_hash=ip)
        if await limiter.may_send_mail(body.email):
            background.add_task(send_safely, mailer, account_exists_email(settings, body.email))
    else:
        if await limiter.may_send_mail(body.email):
            background.add_task(send_safely, mailer, verification_email(settings, body.email, token.value))
    return Accepted(status="verification_sent")


@router.post("/verify-email", response_model=Verified)
async def verify_email(body: VerifyEmailIn, request: Request, db: DatabaseDep, settings: SettingsDep) -> Verified:
    parsed = parse_token(body.token)
    if parsed is None:
        raise _invalid_link()
    user_id, digest = parsed
    async with db.session(user_id) as s:
        # Uma só instrução: marca como usado só se ainda for válido (sem corrida entre dois cliques).
        used = (
            await s.execute(
                text(
                    "UPDATE email_tokens SET used_at = now() WHERE token_hash = :h AND purpose = 'verify_email' "
                    "AND used_at IS NULL AND expires_at > now() RETURNING id"
                ),
                {"h": digest},
            )
        ).first()
        if used is None:
            raise _invalid_link()
        await s.execute(
            text(
                "UPDATE users SET email_verified_at = coalesce(email_verified_at, now()), "
                "updated_at = now() WHERE id = :u"
            ),
            {"u": user_id},
        )
        await audit.record(s, action="email_verified", user_id=user_id, ip_hash=ip_hash(request, settings))
    return Verified(status="verified")


def _invalid_link() -> HTTPException:
    # Mesma resposta para token malformado, desconhecido, expirado ou já usado.
    return HTTPException(400, "Link inválido ou expirado")


@router.post("/resend-verification", status_code=202, response_model=Accepted)
async def resend_verification(
    body: ResendIn,
    request: Request,
    background: BackgroundTasks,
    db: DatabaseDep,
    settings: SettingsDep,
    mailer: MailerDep,
    limiter: LimiterDep,
) -> Accepted | Response:
    quota = await limiter.hit("resend_ip", client_ip(request, settings), limit=settings.resend_ip_limit, window=3600)
    if not quota.allowed:
        return rate_limited(quota.retry_after)
    async with db.session() as s:
        account = (await s.execute(text("SELECT * FROM auth_lookup_user(:e)"), {"e": body.email})).first()
    if account is not None and account.status == "active" and account.email_verified_at is None:
        token = issue_token(account.id)
        expires = datetime.now(UTC) + timedelta(hours=settings.email_verify_ttl_hours)
        async with db.session(account.id) as s:
            # O link anterior deixa de valer: só o mais recente funciona.
            await s.execute(
                text("UPDATE email_tokens SET used_at = now() WHERE purpose = 'verify_email' AND used_at IS NULL")
            )
            s.add(EmailToken(user_id=account.id, purpose="verify_email", token_hash=token.digest, expires_at=expires))
            await audit.record(s, action="verification_resent", user_id=account.id, ip_hash=ip_hash(request, settings))
        if await limiter.may_send_mail(body.email):
            background.add_task(send_safely, mailer, verification_email(settings, body.email, token.value))
    return Accepted(status="verification_sent")
