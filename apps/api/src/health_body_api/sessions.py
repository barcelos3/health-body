"""Sessões e refresh tokens (todas as funções recebem uma sessão de banco já com o usuário definido)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from health_body_api import audit
from health_body_api.config import Settings
from health_body_api.security.tokens import IssuedToken, issue_token


class RefreshOutcome(Enum):
    OK = "ok"
    INVALID = "invalid"  # desconhecido, expirado, sessão revogada ou reuso dentro da tolerância
    REUSED = "reused"  # reuso fora da tolerância: a sessão inteira foi revogada


@dataclass(frozen=True)
class Rotation:
    outcome: RefreshOutcome
    session_id: uuid.UUID | None = None
    refresh: IssuedToken | None = None
    expires_at: datetime | None = None


async def create_session(
    s: AsyncSession, user_id: uuid.UUID, settings: Settings, *, device: str, ip_hash: bytes | None
) -> tuple[uuid.UUID, IssuedToken, datetime]:
    now = datetime.now(UTC)
    session_id = uuid.uuid4()
    absolute = now + timedelta(days=settings.session_max_days)
    await s.execute(
        text("INSERT INTO sessions (id, user_id, expires_at, device_label, ip_hash) VALUES (:id, :u, :exp, :dev, :ip)"),
        {"id": session_id, "u": user_id, "exp": absolute, "dev": device, "ip": ip_hash},
    )
    token, expires = await _add_refresh(s, user_id, session_id, settings, absolute)
    return session_id, token, expires


async def _add_refresh(
    s: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID, settings: Settings, absolute: datetime
) -> tuple[IssuedToken, datetime]:
    token = issue_token(user_id)
    expires = min(datetime.now(UTC) + timedelta(days=settings.refresh_ttl_days), absolute)
    await s.execute(
        text("INSERT INTO refresh_tokens (session_id, user_id, token_hash, expires_at) VALUES (:sid, :u, :h, :exp)"),
        {"sid": session_id, "u": user_id, "h": token.digest, "exp": expires},
    )
    return token, expires


async def rotate_refresh(
    s: AsyncSession, user_id: uuid.UUID, digest: bytes, settings: Settings, *, ip_hash: bytes | None
) -> Rotation:
    """Troca o refresh por um novo. Cada refresh vale uma vez; reutilizar um já usado indica roubo."""
    # Uma só instrução: marca como usado só se ainda for válido (sem corrida entre duas requisições).
    used = (
        await s.execute(
            text(
                "UPDATE refresh_tokens SET used_at = now() WHERE token_hash = :h AND used_at IS NULL "
                "AND expires_at > now() RETURNING session_id"
            ),
            {"h": digest},
        )
    ).first()
    if used is None:
        return await _classify_failed_refresh(s, user_id, digest, settings, ip_hash)

    session_id: uuid.UUID = used.session_id
    row = (
        await s.execute(
            text(
                "SELECT s.expires_at, s.revoked_at, u.status FROM sessions s JOIN users u ON u.id = s.user_id "
                "WHERE s.id = :sid"
            ),
            {"sid": session_id},
        )
    ).first()
    if row is None or row.revoked_at is not None or row.expires_at <= datetime.now(UTC):
        return Rotation(RefreshOutcome.INVALID)
    if row.status != "active":
        await revoke_session(s, session_id, reason="account_blocked")
        return Rotation(RefreshOutcome.INVALID)

    token, expires = await _add_refresh(s, user_id, session_id, settings, row.expires_at)
    await s.execute(text("UPDATE sessions SET last_used_at = now() WHERE id = :sid"), {"sid": session_id})
    return Rotation(RefreshOutcome.OK, session_id, token, expires)


async def _classify_failed_refresh(
    s: AsyncSession, user_id: uuid.UUID, digest: bytes, settings: Settings, ip_hash: bytes | None
) -> Rotation:
    row = (
        await s.execute(
            text(
                "SELECT session_id, used_at, used_at > now() - make_interval(secs => :grace) AS recent "
                "FROM refresh_tokens WHERE token_hash = :h"
            ),
            {"h": digest, "grace": settings.refresh_reuse_grace_seconds},
        )
    ).first()
    if row is None or row.used_at is None or row.recent:
        # Desconhecido, expirado, ou refresh simultâneo (duas abas): recusa sem derrubar a sessão.
        return Rotation(RefreshOutcome.INVALID)
    await revoke_session(s, row.session_id, reason="refresh_reuse")
    await audit.record(
        s, action="refresh_reuse_detected", user_id=user_id, resource=str(row.session_id), ip_hash=ip_hash
    )
    return Rotation(RefreshOutcome.REUSED, row.session_id)


async def revoke_session(s: AsyncSession, session_id: uuid.UUID, *, reason: str) -> None:
    await s.execute(
        text("UPDATE sessions SET revoked_at = now(), revoked_reason = :r WHERE id = :sid AND revoked_at IS NULL"),
        {"sid": session_id, "r": reason},
    )


async def revoke_all_sessions(s: AsyncSession, *, reason: str, except_session: uuid.UUID | None = None) -> int:
    result = await s.execute(
        text(
            "UPDATE sessions SET revoked_at = now(), revoked_reason = :r WHERE revoked_at IS NULL "
            "AND (CAST(:keep AS uuid) IS NULL OR id <> CAST(:keep AS uuid))"
        ),
        {"r": reason, "keep": except_session},
    )
    return int(result.rowcount)  # type: ignore[attr-defined]


async def is_active(s: AsyncSession, session_id: uuid.UUID) -> bool:
    """Sessão válida: não revogada, dentro do prazo e de uma conta ativa (conta bloqueada perde todas na hora)."""
    row = (
        await s.execute(
            text(
                "SELECT 1 FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.id = :sid "
                "AND s.revoked_at IS NULL AND s.expires_at > now() AND u.status = 'active'"
            ),
            {"sid": session_id},
        )
    ).first()
    return row is not None
