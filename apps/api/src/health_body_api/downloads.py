"""Links de uso único para ver ou baixar um PDF (Fase 2, PR 5).

O token de acesso fica só na memória da página, então uma aba nova não tem como mandá-lo. A página pede um link
(`POST /v1/documents/{id}/link`, autenticado) e abre a URL devolvida: ela vale `HB_DOWNLOAD_LINK_TTL_SECONDS` (60 s)
e uma única vez, e só para aquele documento, aquela pessoa e aquele modo (ver ou baixar). No Redis fica só o
SHA-256 do segredo; o segredo vai na URL e nunca é registrado (os logs guardam só o molde da rota).
"""

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from typing import Literal

from redis.asyncio import Redis
from redis.exceptions import RedisError

from health_body_api.security.ratelimit import LimiterUnavailableError

Disposition = Literal["inline", "attachment"]
# Fase 6 (D1): o mesmo mecanismo serve o ZIP da exportação; o tipo vai junto, e um link nunca vale para o outro tipo.
Kind = Literal["document", "export"]


@dataclass(frozen=True)
class Ticket:
    user_id: uuid.UUID
    document_id: uuid.UUID  # ou o id da exportação, quando `kind` é "export"
    disposition: Disposition
    kind: Kind = "document"


class DownloadTickets:
    def __init__(self, redis: Redis, *, prefix: str, ttl: int) -> None:
        self._r, self._prefix, self.ttl = redis, prefix, ttl

    def _key(self, secret: str) -> str:
        return f"{self._prefix}:dl:{hashlib.sha256(secret.encode()).hexdigest()}"

    async def issue(self, ticket: Ticket) -> str:
        secret = secrets.token_urlsafe(32)
        value = json.dumps(
            {"u": str(ticket.user_id), "d": str(ticket.document_id), "m": ticket.disposition, "k": ticket.kind},
            separators=(",", ":"),
        )
        try:
            await self._r.set(self._key(secret), value, ex=self.ttl)
        except RedisError as exc:
            raise LimiterUnavailableError from exc
        return secret

    async def redeem(self, secret: str) -> Ticket | None:
        """Consome o link (uma vez só). Desconhecido, expirado ou já usado: None."""
        if not 20 <= len(secret) <= 100:
            return None
        try:
            raw = await self._r.getdel(self._key(secret))
        except RedisError as exc:
            raise LimiterUnavailableError from exc
        if raw is None:
            return None
        data = json.loads(raw)
        return Ticket(uuid.UUID(data["u"]), uuid.UUID(data["d"]), data["m"], data.get("k", "document"))
