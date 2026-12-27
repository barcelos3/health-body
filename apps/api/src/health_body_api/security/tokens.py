"""Tokens de uso único (e-mail e, depois, refresh).

Formato: `<user_id>.<segredo>`. O id do usuário permite à API fixar o usuário na transação e deixar a
RLS filtrar; o segredo (32 bytes aleatórios) nunca é gravado, só o SHA-256 dele.
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class IssuedToken:
    value: str  # vai ao usuário (e-mail); não é gravado
    digest: bytes  # vai ao banco


def issue_token(user_id: uuid.UUID) -> IssuedToken:
    secret = secrets.token_urlsafe(32)
    return IssuedToken(value=f"{user_id}.{secret}", digest=hash_secret(secret))


def hash_secret(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def parse_token(value: str) -> tuple[uuid.UUID, bytes] | None:
    """Devolve (id do usuário, SHA-256 do segredo), ou None se o formato for inválido."""
    user_part, sep, secret = value.partition(".")
    if not sep or not secret or len(value) > 200:
        return None
    try:
        user_id = uuid.UUID(user_part)
    except ValueError:
        return None
    return user_id, hash_secret(secret)
