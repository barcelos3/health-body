"""Trilha de auditoria (só acrescenta). Nunca grava e-mail, IP em claro nem dados de saúde."""

import uuid
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

Category = Literal["access", "documents", "privacy", "security"]

# Grupos dos filtros da Atividade da conta (Fase 6, D8). Evento fora da lista só aparece em "Todos".
CATEGORIES: dict[Category, frozenset[str]] = {
    "access": frozenset(
        {
            "register",
            "email_verified",
            "verification_resent",
            "login",
            "login_mfa_recovery",
            "login_failed",
            "logout",
            "logout_all",
            "session_ended",
            "sessions_ended_others",
        }
    ),
    "documents": frozenset(
        {
            "document_uploaded",
            "document_viewed",
            "document_downloaded",
            "document_deleted",
            "document_read_requested",
            "exam_confirmed",
            "exam_corrected",
            "observation_corrected",
        }
    ),
    "privacy": frozenset(
        {
            "consent_granted",
            "consent_revoked",
            "profile_updated",
            "display_name_changed",
            "export_requested",
            "export_downloaded",
            "health_data_purged",
        }
    ),
    "security": frozenset(
        {
            "password_changed",
            "password_reset",
            "password_reset_requested",
            "mfa_enroll_started",
            "mfa_enabled",
            "mfa_disabled",
            "mfa_failed",
            "mfa_recovery_regenerated",
            "refresh_reuse_detected",
        }
    ),
}


def category_of(action: str) -> Category | None:
    return next((c for c, actions in CATEGORIES.items() if action in actions), None)


async def record(
    session: AsyncSession,
    *,
    action: str,
    actor: str = "user",
    user_id: uuid.UUID | None = None,
    resource: str | None = None,
    ip_hash: bytes | None = None,
) -> None:
    # SQL direto, sem RETURNING: o evento sem usuário (user_id NULL) não passaria na política de leitura.
    await session.execute(
        text(
            "INSERT INTO audit_logs (user_id, actor, action, resource, ip_hash) "
            "VALUES (:user_id, :actor, :action, :resource, :ip_hash)"
        ),
        {"user_id": user_id, "actor": actor, "action": action, "resource": resource, "ip_hash": ip_hash},
    )
