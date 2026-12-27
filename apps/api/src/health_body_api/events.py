"""Eventos de processamento em tempo real (Fase 2, PR 6).

Quem grava um evento em `processing_events` (API ou worker) publica depois, no Redis, no canal da pessoa. A rota de
SSE assina esse canal. A mensagem só tem ids, etapa e estado (nunca o nome do arquivo). O banco continua sendo a fonte:
quem perdeu mensagens (rede caiu, Redis reiniciou) recupera pelo `Last-Event-ID`.
"""

import json
import uuid
from datetime import datetime
from typing import Any

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_log = structlog.get_logger("events")


def channel(prefix: str, user_id: uuid.UUID) -> str:
    return f"{prefix}:{user_id}"


def payload(
    event_id: int, document_id: uuid.UUID, stage: str, status: str, detail: str | None, at: datetime
) -> dict[str, Any]:
    return {
        "id": event_id,
        "document_id": str(document_id),
        "stage": stage,
        "status": status,
        "detail": detail,
        "at": at.isoformat(),
    }


async def record(
    s: AsyncSession, document_id: uuid.UUID, user_id: uuid.UUID, stage: str, status: str, detail: str | None = None
) -> dict[str, Any]:
    """Grava o evento e devolve a mensagem para publicar depois do commit."""
    row = (
        await s.execute(
            text(
                "INSERT INTO processing_events (document_id, user_id, stage, status, detail) "
                "VALUES (:d, :u, :st, :ss, :dt) RETURNING id, at"
            ),
            {"d": document_id, "u": user_id, "st": stage, "ss": status, "dt": detail},
        )
    ).one()
    return payload(row.id, document_id, stage, status, detail, row.at)


async def publish(redis: Redis | None, prefix: str, user_id: uuid.UUID, messages: list[dict[str, Any]]) -> None:
    """Falha ao publicar não é erro: o evento já está no banco e a tela recupera depois."""
    if redis is None:
        return
    try:
        for message in messages:
            await redis.publish(channel(prefix, user_id), json.dumps(message, separators=(",", ":")))
    except RedisError:
        _log.warning("event_publish_failed", user_id=str(user_id))


async def since(s: AsyncSession, last_id: int, limit: int = 500) -> list[dict[str, Any]]:
    rows = (
        await s.execute(
            text(
                "SELECT id, document_id, stage, status, detail, at FROM processing_events "
                "WHERE id > :last ORDER BY id LIMIT :n"
            ),
            {"last": last_id, "n": limit},
        )
    ).all()
    return [payload(r.id, r.document_id, r.stage, r.status, r.detail, r.at) for r in rows]
