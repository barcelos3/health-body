"""Trilha de auditoria (só acrescenta). Nunca grava e-mail, IP em claro nem dados de saúde."""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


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
