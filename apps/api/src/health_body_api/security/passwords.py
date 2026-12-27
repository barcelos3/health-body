"""Senhas: política de força e hash argon2id.

O hash roda em thread (a função de custo libera o GIL) e com concorrência limitada: cada hash
usa dezenas de MiB, então um surto de cadastros não pode esgotar a memória do processo.
"""

import asyncio
import unicodedata
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from zxcvbn import zxcvbn

from health_body_api.config import Settings
from health_body_api.security.breaches import BreachChecker

# Palavras do contexto do app que não ajudam uma senha (ASVS 6.1.2 e 6.2.11). O mesmo conjunto vai ao medidor do web
# (apps/web/src/lib/password/strength.ts); o início do e-mail da pessoa entra junto em cada checagem.
CONTEXT_WORDS = (
    "healthbody",
    "health",
    "body",
    "saude",
    "saúde",
    "exame",
    "exames",
    "laudo",
    "laboratorio",
    "laboratório",
    "senha",
)

# O zxcvbn recusa entradas acima de 72 caracteres; o início de uma senha longa já basta para avaliar.
_ZXCVBN_MAX = 72


def normalize_password(password: str) -> str:
    """NFKC: o mesmo texto digitado em teclados ou sistemas diferentes gera o mesmo hash."""
    return unicodedata.normalize("NFKC", password)


@dataclass(frozen=True)
class PasswordPolicy:
    min_length: int
    max_length: int
    min_score: int

    def violations(self, password: str, *, email: str) -> list[str]:
        """Códigos das regras quebradas (vazio se a senha é aceitável)."""
        problems: list[str] = []
        local_part = email.split("@", 1)[0]
        if len(password) < self.min_length:
            problems.append("password_too_short")
        if len(password) > self.max_length:
            problems.append("password_too_long")
        if len(local_part) >= 4 and local_part.lower() in password.lower():
            problems.append("password_contains_email")
        if not problems:
            score = zxcvbn(password[:_ZXCVBN_MAX], user_inputs=[local_part, *CONTEXT_WORDS])["score"]
            if score < self.min_score:
                problems.append("password_too_weak")
        return problems


class PasswordService:
    def __init__(self, settings: Settings, breaches: BreachChecker | None = None) -> None:
        self._hasher = PasswordHasher(
            time_cost=settings.argon2_time_cost,
            memory_cost=settings.argon2_memory_kib,
            parallelism=settings.argon2_parallelism,
        )
        self._slots = asyncio.Semaphore(settings.argon2_max_concurrency)
        self.policy = PasswordPolicy(
            min_length=settings.password_min_length,
            max_length=settings.password_max_length,
            min_score=settings.password_min_zxcvbn_score,
        )
        self._dummy: str | None = None
        self._breaches = breaches

    async def violations(self, password: str, *, email: str) -> list[str]:
        """Regras locais e, se passarem, a consulta a vazamentos. Recebe a senha já normalizada."""
        problems = self.policy.violations(password, email=email)
        if not problems and self._breaches is not None and await self._breaches.is_breached(password):
            problems.append("password_breached")
        return problems

    async def hash(self, password: str) -> str:
        async with self._slots:
            return await asyncio.to_thread(self._hasher.hash, normalize_password(password))

    async def verify(self, password_hash: str, password: str) -> bool:
        async with self._slots:
            return await asyncio.to_thread(self._verify, password_hash, normalize_password(password))

    def _verify(self, password_hash: str, password: str) -> bool:
        try:
            return self._hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError, UnicodeError):
            return False

    def needs_rehash(self, password_hash: str) -> bool:
        return self._hasher.check_needs_rehash(password_hash)

    async def burn(self, password: str) -> None:
        """Gasta o mesmo tempo de uma verificação quando a conta não existe (login, PR 4)."""
        if self._dummy is None:
            self._dummy = await self.hash("senha-descartavel-so-para-igualar-o-tempo")
        await self.verify(self._dummy, password)


class RecoveryCodeHasher:
    """argon2id com sal para os códigos de recuperação (ASVS 6.5.2: segredo com menos de 112 bits).

    Custo menor que o da senha (mínimo recomendado pela OWASP: 19 MiB, 2 passadas): o código é aleatório, então o
    custo só precisa tornar inviável testar os ~2^58 valores possíveis fora do servidor.
    """

    def __init__(self, settings: Settings) -> None:
        self._hasher = PasswordHasher(
            time_cost=settings.recovery_argon2_time_cost,
            memory_cost=settings.recovery_argon2_memory_kib,
            parallelism=1,
        )
        self._slots = asyncio.Semaphore(settings.argon2_max_concurrency)

    async def hash(self, code: str) -> bytes:
        async with self._slots:
            return (await asyncio.to_thread(self._hasher.hash, code)).encode()

    async def verify(self, stored: bytes, code: str) -> bool:
        async with self._slots:
            return await asyncio.to_thread(self._verify, stored, code)

    def _verify(self, stored: bytes, code: str) -> bool:
        try:
            return self._hasher.verify(stored.decode(), code)
        except (VerificationError, InvalidHashError, UnicodeError):
            return False
