"""Tokens JWT: de acesso (10 min) e de desafio do MFA (5 min).

Regras: algoritmo fixo no servidor (nunca o do cabeçalho do token), `iss`, `exp`, `iat`, `sub` e `typ`
obrigatórios, e o `typ` precisa ser o esperado, para que um token de MFA não sirva como token de acesso.
"""

import time
import uuid
from dataclasses import dataclass

import jwt

from health_body_api.config import Settings

ALGORITHM = "HS256"


@dataclass(frozen=True)
class AccessClaims:
    user_id: uuid.UUID
    session_id: uuid.UUID


class TokenService:
    def __init__(self, settings: Settings) -> None:
        secret = settings.jwt_secret
        self._key = secret.get_secret_value() if secret else None
        self._issuer = settings.jwt_issuer
        self._access_ttl = settings.access_ttl_seconds
        self._mfa_ttl = settings.mfa_challenge_ttl_seconds

    @property
    def configured(self) -> bool:
        return self._key is not None

    @property
    def access_ttl(self) -> int:
        return self._access_ttl

    def _encode(self, typ: str, ttl: int, claims: dict[str, str]) -> str:
        assert self._key is not None  # noqa: S101 - quem chama já checou `configured`
        now = int(time.time())
        payload = {
            "iss": self._issuer,
            "iat": now,
            "exp": now + ttl,
            "jti": uuid.uuid4().hex,
            "typ": typ,
            **claims,
        }
        return jwt.encode(payload, self._key, algorithm=ALGORITHM)

    def _decode(self, token: str, typ: str) -> dict[str, str] | None:
        if self._key is None:
            return None
        try:
            claims: dict[str, str] = jwt.decode(
                token,
                self._key,
                algorithms=[ALGORITHM],
                issuer=self._issuer,
                options={"require": ["exp", "iat", "iss", "sub", "typ"]},
                leeway=5,
            )
        except jwt.InvalidTokenError:
            return None
        return claims if claims.get("typ") == typ else None

    def issue_access(self, user_id: uuid.UUID, session_id: uuid.UUID) -> str:
        return self._encode("access", self._access_ttl, {"sub": str(user_id), "sid": str(session_id)})

    def decode_access(self, token: str) -> AccessClaims | None:
        claims = self._decode(token, "access")
        if claims is None:
            return None
        try:
            return AccessClaims(uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"]))
        except (KeyError, ValueError):
            return None

    def issue_mfa_challenge(self, user_id: uuid.UUID) -> str:
        return self._encode("mfa", self._mfa_ttl, {"sub": str(user_id)})

    def decode_mfa_challenge(self, token: str) -> uuid.UUID | None:
        claims = self._decode(token, "mfa")
        if claims is None:
            return None
        try:
            return uuid.UUID(claims["sub"])
        except (KeyError, ValueError):
            return None
