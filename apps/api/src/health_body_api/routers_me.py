"""Dados da própria conta: conta, consentimentos, perfil de saúde, sessões e trilha de auditoria.

Todas as rotas exigem `Authorization: Bearer` (sem cookie, então sem risco de CSRF) e respondem `no-store`.
A RLS garante que cada consulta só enxerga as linhas do usuário autenticado.
"""

import uuid
from datetime import date, timedelta
from typing import Annotated
from zoneinfo import available_timezones

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from health_body_api import age, audit, consent, sessions
from health_body_api.config import Settings, get_settings
from health_body_api.deps import Authed, get_authed, get_cipher, get_limiter, get_mailer, get_passwords, get_tokens
from health_body_api.errors import problem, rate_limited
from health_body_api.mail import Mailer, password_changed_email, send_safely
from health_body_api.queue import request_analysis
from health_body_api.routers_session import _set_refresh_cookie
from health_body_api.schemas import (
    AuditEntry,
    AuditOut,
    ConsentIn,
    ConsentRecord,
    ConsentsOut,
    ConsentState,
    MeOut,
    MeUpdateIn,
    PasswordChanged,
    PasswordChangeIn,
    ProfileIn,
    ProfileOut,
    SessionOut,
    SessionsEnded,
    SessionsOut,
)
from health_body_api.security.crypto import ColumnCipher, CryptoError
from health_body_api.security.device import device_label
from health_body_api.security.jwt import TokenService
from health_body_api.security.net import ip_hash
from health_body_api.security.passwords import PasswordService, normalize_password
from health_body_api.security.ratelimit import RateLimiter


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/v1/me", tags=["me"], dependencies=[Depends(_no_store)])

AuthedDep = Annotated[Authed, Depends(get_authed)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
CipherDep = Annotated[ColumnCipher, Depends(get_cipher)]
PasswordsDep = Annotated[PasswordService, Depends(get_passwords)]
LimiterDep = Annotated[RateLimiter, Depends(get_limiter)]
MailerDep = Annotated[Mailer, Depends(get_mailer)]
TokensDep = Annotated[TokenService, Depends(get_tokens)]

_TIMEZONES = frozenset(available_timezones())


async def _me(s: AsyncSession) -> MeOut:
    row = (
        await s.execute(
            text(
                "SELECT u.id, u.email, u.display_name, u.email_verified_at, u.mfa_enabled_at, u.password_changed_at, "
                "(SELECT count(*) FROM mfa_recovery_codes c WHERE c.used_at IS NULL) AS codes_left FROM users u"
            )
        )
    ).first()  # a RLS deixa só a linha do próprio usuário (e só os códigos dele)
    if row is None:
        raise HTTPException(401, "Não autenticado", headers={"WWW-Authenticate": "Bearer"})
    mfa = row.mfa_enabled_at is not None
    return MeOut(
        id=row.id,
        email=row.email,
        display_name=row.display_name,
        email_verified=row.email_verified_at is not None,
        email_verified_at=row.email_verified_at,
        mfa_enabled=mfa,
        mfa_enabled_at=row.mfa_enabled_at,
        mfa_recovery_codes_left=int(row.codes_left) if mfa else None,
        password_changed_at=row.password_changed_at,
    )


@router.get("", response_model=MeOut)
async def me(auth: AuthedDep) -> MeOut:
    return await _me(auth.db)


@router.patch("", response_model=MeOut)
async def update_me(body: MeUpdateIn, auth: AuthedDep, settings: SettingsDep, request: Request) -> MeOut:
    """Muda o nome de exibição. E-mail e senha têm fluxos próprios."""
    await auth.db.execute(
        text("UPDATE users SET display_name = :n, updated_at = now() WHERE id = :u"),
        {"n": body.display_name, "u": auth.user_id},
    )
    await audit.record(auth.db, action="display_name_changed", user_id=auth.user_id, ip_hash=ip_hash(request, settings))
    return await _me(auth.db)


@router.post("/password", response_model=PasswordChanged)
async def change_password(
    body: PasswordChangeIn,
    auth: AuthedDep,
    settings: SettingsDep,
    passwords: PasswordsDep,
    limiter: LimiterDep,
    mailer: MailerDep,
    tokens: TokensDep,
    background: BackgroundTasks,
    request: Request,
    response: Response,
) -> PasswordChanged | Response:
    """Troca a senha com a sessão aberta. Pede a senha atual.

    Todas as sessões são encerradas, inclusive a atual, e uma sessão nova é emitida para quem trocou (ASVS 7.2.4,
    decisão D8): um token de sessão obtido antes da troca deixa de valer.
    """
    if wait := await limiter.reauth_blocked_for(auth.user_id):
        return rate_limited(wait, code="reauth_locked")
    row = (await auth.db.execute(text("SELECT email, password_hash FROM users"))).first()
    if row is None:
        raise HTTPException(401, "Não autenticado", headers={"WWW-Authenticate": "Bearer"})
    if not await passwords.verify(row.password_hash, body.current_password):
        await limiter.register_reauth_failure(auth.user_id)
        return problem(400, "Senha atual incorreta.", code="invalid_current_password")
    await limiter.clear_reauth_failures(auth.user_id)
    new_password = normalize_password(body.new_password)
    if violations := await passwords.violations(new_password, email=row.email):
        return problem(422, "Dados inválidos", errors=[{"field": "new_password", "code": c} for c in violations])
    new_hash = await passwords.hash(new_password)
    await auth.db.execute(
        text("UPDATE users SET password_hash = :h, password_changed_at = now(), updated_at = now() WHERE id = :u"),
        {"h": new_hash, "u": auth.user_id},
    )
    ended = await sessions.revoke_all_sessions(auth.db, reason="password_changed")
    others = max(0, ended - 1)  # a sessão atual também foi encerrada; conta só as outras
    ip = ip_hash(request, settings)
    session_id, refresh, _ = await sessions.create_session(
        auth.db, auth.user_id, settings, device=device_label(request.headers.get("user-agent")), ip_hash=ip
    )
    await audit.record(auth.db, action="password_changed", user_id=auth.user_id, resource=str(others), ip_hash=ip)
    if await limiter.may_send_mail(row.email):
        background.add_task(send_safely, mailer, password_changed_email(settings, row.email))
    _set_refresh_cookie(response, settings, refresh.value)
    return PasswordChanged(
        status="password_changed",
        sessions_ended=others,
        access_token=tokens.issue_access(auth.user_id, session_id),
        expires_in=tokens.access_ttl,
    )


# --- consentimentos ---


async def _consents(s: AsyncSession, settings: Settings) -> ConsentsOut:
    rows = (
        await s.execute(text("SELECT type, version, granted_at, revoked_at FROM consents ORDER BY granted_at, id"))
    ).all()
    history = [
        ConsentRecord(type=r.type, version=r.version, granted_at=r.granted_at, revoked_at=r.revoked_at) for r in rows
    ]
    states: list[ConsentState] = []
    for kind, current in consent.CURRENT_VERSIONS.items():
        mine = [r for r in history if r.type == kind]
        active = next((r for r in mine if r.revoked_at is None), None)
        latest = active or (mine[-1] if mine else None)
        states.append(
            ConsentState(
                type=kind,  # type: ignore[arg-type]
                current_version=current,
                active=active is not None,
                version=latest.version if latest else None,
                granted_at=latest.granted_at if latest else None,
                revoked_at=latest.revoked_at if latest else None,
                needs_reaccept=active is None or active.version != current,
                revocable=kind in consent.REVOCABLE,
            )
        )
    health = next(st for st in states if st.type == "health_data")
    retained = (
        health.revoked_at + timedelta(days=settings.health_data_retention_days)
        if not health.active and health.revoked_at is not None
        else None
    )
    return ConsentsOut(consents=states, history=history, health_data_retained_until=retained)


@router.get("/consents", response_model=ConsentsOut)
async def list_consents(auth: AuthedDep, settings: SettingsDep) -> ConsentsOut:
    return await _consents(auth.db, settings)


@router.post("/consents", response_model=ConsentsOut)
async def grant_consent(
    body: ConsentIn, auth: AuthedDep, settings: SettingsDep, request: Request, background: BackgroundTasks
) -> ConsentsOut | Response:
    """Aceita (ou reaceita numa versão nova) um consentimento. Repetir o aceite da versão vigente não muda nada."""
    if body.version != consent.CURRENT_VERSIONS[body.type]:
        return problem(
            409, "O texto de consentimento mudou. Recarregue a página e leia de novo.", code="consent_version_outdated"
        )
    if (required := consent.DEPENDS_ON.get(body.type)) and not await consent.has_active(auth.db, required):
        return problem(409, "Aceite antes o uso dos dados de saúde.", code="consent_required", requires=required)
    s = auth.db
    # Ativo numa versão antiga: encerra aquele registro e grava o da versão nova (o histórico fica).
    await s.execute(
        text("UPDATE consents SET revoked_at = now() WHERE type = :t AND revoked_at IS NULL AND version <> :v"),
        {"t": body.type, "v": body.version},
    )
    inserted = (
        await s.execute(
            text(
                "INSERT INTO consents (user_id, type, version, ip_hash) VALUES (:u, :t, :v, :ip) "
                "ON CONFLICT (user_id, type) WHERE revoked_at IS NULL DO NOTHING RETURNING id"
            ),
            {"u": auth.user_id, "t": body.type, "v": body.version, "ip": ip_hash(request, settings)},
        )
    ).first()
    if inserted is not None:
        await audit.record(
            s,
            action="consent_granted",
            user_id=auth.user_id,
            resource=f"{body.type}@{body.version}",
            ip_hash=ip_hash(request, settings),
        )
        if body.type == "health_data":
            # Aceitou de novo antes do prazo: os dados não são mais apagados (D7 da Fase 6).
            await s.execute(text("DELETE FROM health_data_purges WHERE purged_at IS NULL"))
        if body.type == "ai_insights":
            # Ligou os insights: uma análise já escreve os primeiros, sem esperar o próximo exame.
            request_analysis(background, request, auth.user_id, "consent")
    return await _consents(s, settings)


@router.delete("/consents/{kind}", response_model=ConsentsOut)
async def revoke_consent(kind: str, auth: AuthedDep, settings: SettingsDep, request: Request) -> ConsentsOut | Response:
    """Revoga um consentimento (e os que dependem dele). Revogar de novo não muda nada. Desligar os insights apaga os
    já escritos."""
    if kind == "terms":
        return problem(409, "Para deixar de aceitar os termos, exclua a conta.", code="terms_not_revocable")
    if kind not in consent.REVOCABLE:
        return problem(404, "Consentimento desconhecido.")
    kinds = [kind, *(k for k, dep in consent.DEPENDS_ON.items() if dep == kind)]
    revoked = (
        await auth.db.execute(
            text(
                "UPDATE consents SET revoked_at = now() WHERE type = ANY(:k) AND revoked_at IS NULL "
                "RETURNING type, version"
            ),
            {"k": kinds},
        )
    ).all()
    for row in revoked:
        await audit.record(
            auth.db,
            action="consent_revoked",
            user_id=auth.user_id,
            resource=f"{row.type}@{row.version}",
            ip_hash=ip_hash(request, settings),
        )
    if any(row.type == "health_data" for row in revoked):
        # O fim da guarda (D7 da Fase 6): o worker apaga os dados de saúde quando vencer, a menos que a pessoa aceite
        # de novo. A data é a mesma que a tela mostra em "guardados até".
        await auth.db.execute(
            text(
                "INSERT INTO health_data_purges (user_id, due_at) VALUES (:u, now() + make_interval(days => :d)) "
                "ON CONFLICT (user_id) DO UPDATE SET due_at = EXCLUDED.due_at, purged_at = NULL"
            ),
            {"u": auth.user_id, "d": settings.health_data_retention_days},
        )
    if "ai_insights" in kinds:
        # Desligar os insights apaga os já escritos (D2), na mesma transação da revogação. Também quando a revogação
        # vem em cascata da de dados de saúde. A RLS limita o DELETE à própria pessoa.
        await auth.db.execute(text("DELETE FROM insights"))
    return await _consents(auth.db, settings)


# --- perfil de saúde ---


async def _profile(s: AsyncSession, cipher: ColumnCipher, user_id: uuid.UUID) -> ProfileOut:
    row = (
        await s.execute(text("SELECT birth_date_enc, sex_at_birth, height_cm, weight_kg, timezone FROM profiles"))
    ).first()
    if row is None:
        return ProfileOut(
            birth_date=None, sex_at_birth=None, height_cm=None, weight_kg=None, timezone="America/Sao_Paulo"
        )
    birth: date | None = None
    if row.birth_date_enc is not None:
        try:
            birth = date.fromisoformat(cipher.decrypt(bytes(row.birth_date_enc), user_id).decode())
        except (CryptoError, ValueError):
            raise HTTPException(500, "Erro interno") from None
    return ProfileOut(
        birth_date=birth,
        sex_at_birth=row.sex_at_birth,
        height_cm=row.height_cm,
        weight_kg=row.weight_kg,
        timezone=row.timezone,
    )


@router.get("/profile", response_model=ProfileOut)
async def get_profile(auth: AuthedDep, cipher: CipherDep) -> ProfileOut:
    """Sempre disponível, inclusive com o consentimento revogado (o titular pode ver os próprios dados)."""
    return await _profile(auth.db, cipher, auth.user_id)


@router.put("/profile", response_model=ProfileOut)
async def put_profile(
    body: ProfileIn, auth: AuthedDep, cipher: CipherDep, settings: SettingsDep, request: Request
) -> ProfileOut | Response:
    """Grava o perfil inteiro. Exige o consentimento de dados de saúde ativo. A data de nascimento vai cifrada."""
    if not await consent.has_active(auth.db, "health_data"):
        return problem(403, "Aceite o uso dos dados de saúde para preencher o perfil.", code="consent_required")
    errors = []
    valid_tz = body.timezone in _TIMEZONES
    if not valid_tz:
        errors.append({"field": "timezone", "code": "invalid_timezone"})
    # "Hoje" no fuso da pessoa: quem está à frente do UTC pode nascer "amanhã" para o servidor.
    today = age.today_in(body.timezone if valid_tz else None)
    if code := age.birth_date_error(body.birth_date, today, settings.min_age_years):
        errors.append({"field": "birth_date", "code": code})
    if errors:
        return problem(422, "Dados inválidos", errors=errors)
    birth_enc = cipher.encrypt(body.birth_date.isoformat().encode(), auth.user_id)
    await auth.db.execute(
        text(
            "INSERT INTO profiles (user_id, birth_date_enc, sex_at_birth, height_cm, weight_kg, timezone) "
            "VALUES (:u, :b, :s, :h, :w, :tz) ON CONFLICT (user_id) DO UPDATE SET "
            "birth_date_enc = EXCLUDED.birth_date_enc, sex_at_birth = EXCLUDED.sex_at_birth, "
            "height_cm = EXCLUDED.height_cm, weight_kg = EXCLUDED.weight_kg, timezone = EXCLUDED.timezone, "
            "updated_at = now()"
        ),
        {
            "u": auth.user_id,
            "b": birth_enc,
            "s": body.sex_at_birth,
            "h": body.height_cm,
            "w": body.weight_kg,
            "tz": body.timezone,
        },
    )
    await audit.record(auth.db, action="profile_updated", user_id=auth.user_id, ip_hash=ip_hash(request, settings))
    return await _profile(auth.db, cipher, auth.user_id)


# --- sessões ---


@router.get("/sessions", response_model=SessionsOut)
async def list_sessions(auth: AuthedDep) -> SessionsOut:
    rows = (
        await auth.db.execute(
            text(
                "SELECT id, device_label, created_at, last_used_at FROM sessions "
                "WHERE revoked_at IS NULL AND expires_at > now() ORDER BY last_used_at DESC, id"
            )
        )
    ).all()
    return SessionsOut(
        sessions=[
            SessionOut(
                id=r.id,
                device=r.device_label,
                created_at=r.created_at,
                last_used_at=r.last_used_at,
                current=r.id == auth.session_id,
            )
            for r in rows
        ]
    )


@router.delete("/sessions", response_model=SessionsEnded)
async def end_other_sessions(auth: AuthedDep, settings: SettingsDep, request: Request) -> SessionsEnded:
    """Encerra todas as sessões menos a atual ("Sair de todos os outros dispositivos")."""
    ended = await sessions.revoke_all_sessions(auth.db, reason="ended_others", except_session=auth.session_id)
    await audit.record(
        auth.db,
        action="sessions_ended_others",
        user_id=auth.user_id,
        resource=str(ended),
        ip_hash=ip_hash(request, settings),
    )
    return SessionsEnded(sessions_ended=ended)


@router.delete("/sessions/{session_id}", status_code=204)
async def end_session(session_id: uuid.UUID, auth: AuthedDep, settings: SettingsDep, request: Request) -> Response:
    """Encerra uma sessão (por exemplo, a de um aparelho perdido). A de outra pessoa não existe para a RLS: 404."""
    if not await sessions.is_active(auth.db, session_id):
        return problem(404, "Sessão não encontrada.")
    await sessions.revoke_session(auth.db, session_id, reason="ended_by_user")
    await audit.record(
        auth.db,
        action="session_ended",
        user_id=auth.user_id,
        resource=str(session_id),
        ip_hash=ip_hash(request, settings),
    )
    return Response(status_code=204)


# --- auditoria ---


_AUDIT_QUERY = text(
    # Nos logins, o recurso é a sessão; dela vem o rótulo do aparelho ("Chrome no Linux"). Nos eventos de documento,
    # exame e resultado, o recurso leva ao documento, e dele vem o nome do PDF (Fase 6, D8). A RLS de cada tabela já
    # limita os JOINs às linhas da pessoa; o que foi excluído simplesmente não tem nome.
    "SELECT a.id, a.action, a.actor, a.at, a.resource, s.device_label, "
    "coalesce(d.filename_enc, de.filename_enc, dob.filename_enc) AS filename_enc, "
    "coalesce(d.id, de.id, dob.id) AS document_id FROM audit_logs a "
    "LEFT JOIN sessions s ON a.action IN ('login', 'login_mfa_recovery') AND s.id::text = a.resource "
    "LEFT JOIN documents d ON a.action LIKE 'document\\_%' AND d.id::text = a.resource "
    "LEFT JOIN exams e ON a.action LIKE 'exam\\_%' AND e.id::text = a.resource "
    "LEFT JOIN documents de ON de.id = e.document_id "
    "LEFT JOIN observations o ON a.action = 'observation_corrected' AND o.id::text = a.resource "
    "LEFT JOIN exams eo ON eo.id = o.exam_id "
    "LEFT JOIN documents dob ON dob.id = eo.document_id "
    "WHERE (CAST(:before AS bigint) IS NULL OR a.id < CAST(:before AS bigint)) "
    "AND (CAST(:actions AS text[]) IS NULL OR a.action = ANY(CAST(:actions AS text[]))) "
    "AND (CAST(:days AS integer) IS NULL OR a.at >= now() - make_interval(days => CAST(:days AS integer))) "
    "ORDER BY a.id DESC LIMIT :n"
)


def _document_name(cipher: ColumnCipher, user_id: uuid.UUID, enc: bytes | None) -> str | None:
    if enc is None:
        return None
    try:
        return cipher.decrypt(bytes(enc), user_id).decode()
    except CryptoError:
        return None


@router.get("/audit", response_model=AuditOut)
async def list_audit(
    auth: AuthedDep,
    cipher: CipherDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: Annotated[int | None, Query(ge=1)] = None,
    category: Annotated[audit.Category | None, Query()] = None,
    days: Annotated[int | None, Query(ge=1, le=3650)] = None,
) -> AuditOut:
    """Eventos da conta, do mais recente para o mais antigo. Sem IP nem detalhes internos. Filtros (Fase 6, D8):
    `category` (acessos, documentos, privacidade, segurança) e `days` (os últimos N dias)."""
    actions = sorted(audit.CATEGORIES[category]) if category else None
    params = {"before": before, "n": limit + 1, "actions": actions, "days": days}
    rows = (await auth.db.execute(_AUDIT_QUERY, params)).all()
    items = [
        AuditEntry(
            id=r.id,
            action=r.action,
            actor=r.actor,
            at=r.at,
            detail=r.resource if r.action.startswith("consent_") else None,
            device=r.device_label,
            category=audit.category_of(r.action),
            document=_document_name(cipher, auth.user_id, r.filename_enc),
        )
        for r in rows[:limit]
    ]
    return AuditOut(items=items, next_before=items[-1].id if len(rows) > limit else None)
