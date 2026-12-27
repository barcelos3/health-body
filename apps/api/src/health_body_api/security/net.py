"""Dados de rede sem guardar o endereço do usuário."""

import hashlib
import hmac

from fastapi import Request

from health_body_api.config import Settings


def client_ip(request: Request, settings: Settings) -> str | None:
    """IP do cliente.

    Com `trusted_proxy_count = N` proxies de confiança na frente, vale o N-ésimo valor contado da direita em
    X-Forwarded-For (o que o proxy mais próximo viu). Valores à esquerda são ditados pelo cliente e ignorados;
    com N = 0 o cabeçalho é ignorado por completo.
    """
    n = settings.trusted_proxy_count
    if n > 0:
        hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
        if len(hops) >= n:
            return hops[-n]
    return request.client.host if request.client else None


def ip_hash(request: Request, settings: Settings) -> bytes | None:
    """HMAC-SHA256 do IP com a chave do servidor: serve a auditoria e a prova de consentimento sem expor o IP."""
    ip, key = client_ip(request, settings), settings.ip_hash_key
    if ip is None or key is None:
        return None
    return hmac.new(key.get_secret_value().encode(), ip.encode(), hashlib.sha256).digest()
