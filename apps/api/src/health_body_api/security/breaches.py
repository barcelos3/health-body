"""Senhas vazadas (ASVS 6.2.12) pela API Pwned Passwords, com *k-anonymity*.

Só os 5 primeiros caracteres do SHA-1 da senha saem do servidor; a resposta traz todos os sufixos com esse prefixo
(com preenchimento, para o tamanho da resposta não revelar nada) e a comparação é feita aqui. Se o serviço estiver
fora ou lento, a checagem é pulada (falha aberta): a política local de força continua valendo.
"""

import hashlib
from typing import Protocol

import httpx2
import structlog

from health_body_api.config import Settings

_log = structlog.get_logger("breaches")


class BreachChecker(Protocol):
    async def is_breached(self, password: str) -> bool | None:
        """True se a senha aparece em vazamentos, False se não, None se não deu para saber."""
        ...


class PwnedPasswords:
    def __init__(self, settings: Settings, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self._base = (settings.pwned_passwords_url or "").rstrip("/")
        self._timeout = settings.pwned_passwords_timeout_seconds
        self._transport = transport

    async def is_breached(self, password: str) -> bool | None:
        digest = hashlib.sha1(password.encode(), usedforsecurity=False).hexdigest().upper()
        prefix, suffix = digest[:5], digest[5:]
        try:
            async with httpx2.AsyncClient(timeout=self._timeout, transport=self._transport) as http:
                response = await http.get(
                    f"{self._base}/range/{prefix}",
                    headers={"Add-Padding": "true", "User-Agent": "health-body-api"},
                )
            response.raise_for_status()
        except httpx2.HTTPError as exc:
            _log.warning("breach_check_unavailable", error=type(exc).__name__)
            return None
        for line in response.text.splitlines():
            candidate, _, count = line.strip().partition(":")
            # As linhas de preenchimento têm contagem 0.
            if candidate == suffix and count.strip() not in ("", "0"):
                return True
        return False
