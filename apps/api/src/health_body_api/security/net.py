"""Dados de rede sem guardar o endereço do usuário."""

import hashlib
import hmac

from fastapi import Request

from health_body_api.config import Settings


def client_ip(request: Request) -> str | None:
    """IP da conexão. Cabeçalhos de proxy (X-Forwarded-For) só serão lidos de proxies confiáveis (PR 4)."""
    return request.client.host if request.client else None


def ip_hash(request: Request, settings: Settings) -> bytes | None:
    """HMAC-SHA256 do IP com a chave do servidor: serve a auditoria e a prova de consentimento sem expor o IP."""
    ip, key = client_ip(request), settings.ip_hash_key
    if ip is None or key is None:
        return None
    return hmac.new(key.get_secret_value().encode(), ip.encode(), hashlib.sha256).digest()
