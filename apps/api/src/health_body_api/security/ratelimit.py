"""Limites de requisição e bloqueio progressivo de conta, em Redis.

Chaves usam o SHA-256 do identificador (e-mail, IP), nunca o valor em claro. O contador e a expiração
são criados numa só instrução Lua (sem corrida entre INCR e EXPIRE). Se o Redis cair, quem chama recebe
`LimiterUnavailableError` e responde 503: sem limite funcionando, não se aceita login nem cadastro.
"""

import hashlib
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError

from health_body_api.config import Settings

_HIT = """
local c = redis.call('INCR', KEYS[1])
if c == 1 then redis.call('PEXPIRE', KEYS[1], ARGV[1]) end
local t = redis.call('PTTL', KEYS[1])
if t < 0 then redis.call('PEXPIRE', KEYS[1], ARGV[1]); t = tonumber(ARGV[1]) end
return {c, t}
"""

_LOCK = """
-- ARGV[1] = validade dos bloqueios anteriores (s); ARGV[2..] = duração de cada bloqueio sucessivo (s)
local strikes = redis.call('INCR', KEYS[2])
if strikes == 1 then redis.call('EXPIRE', KEYS[2], ARGV[1]) end
local secs = tonumber(ARGV[math.min(strikes, #ARGV - 1) + 1])
redis.call('SET', KEYS[1], '1', 'EX', secs)
redis.call('DEL', KEYS[3])
return secs
"""


class LimiterUnavailableError(Exception):
    """O Redis dos limites não respondeu."""


@dataclass(frozen=True)
class Decision:
    allowed: bool
    count: int
    retry_after: int  # segundos até a janela reabrir


def identifier(value: str | None) -> str:
    return hashlib.sha256((value or "unknown").encode()).hexdigest()[:32]


class RateLimiter:
    def __init__(self, redis: Redis, settings: Settings) -> None:
        self._r = redis
        self._s = settings
        self._p = settings.rate_limit_prefix
        self._hit = redis.register_script(_HIT)
        self._lock = redis.register_script(_LOCK)

    def _key(self, *parts: str) -> str:
        return ":".join([self._p, *parts])

    async def hit(self, bucket: str, ident: str | None, *, limit: int, window: int) -> Decision:
        """Conta uma ocorrência na janela e diz se ainda cabe."""
        try:
            count, pttl = await self._hit(keys=[self._key(bucket, identifier(ident))], args=[window * 1000])
        except RedisError as exc:
            raise LimiterUnavailableError from exc
        return Decision(allowed=int(count) <= limit, count=int(count), retry_after=max(1, int(pttl) // 1000))

    async def count(self, bucket: str, ident: str | None) -> int:
        try:
            value = await self._r.get(self._key(bucket, identifier(ident)))
        except RedisError as exc:
            raise LimiterUnavailableError from exc
        return int(value) if value else 0

    # --- login ---

    async def login_blocked_for(self, email: str, ip: str | None) -> int:
        """Segundos de bloqueio que ainda restam (0 = pode tentar). Vale para e-mail existente ou não."""
        try:
            ttl = await self._r.ttl(self._key("lock", identifier(email)))
        except RedisError as exc:
            raise LimiterUnavailableError from exc
        if ttl and ttl > 0:
            return int(ttl)
        if await self.count("login_ip_fail", ip) >= self._s.login_ip_failures_limit:
            return self._s.lockout_window_seconds
        return 0

    async def register_login_failure(self, email: str, ip: str | None) -> int:
        """Anota uma falha. Devolve os segundos de bloqueio se esta falha travou a conta, senão 0."""
        s = self._s
        await self.hit("login_ip_fail", ip, limit=s.login_ip_failures_limit, window=s.lockout_window_seconds)
        decision = await self.hit("login_fail", email, limit=s.lockout_threshold, window=s.lockout_window_seconds)
        if decision.count < s.lockout_threshold:
            return 0
        acct = identifier(email)
        try:
            secs = await self._lock(
                keys=[self._key("lock", acct), self._key("strikes", acct), self._key("login_fail", acct)],
                args=[s.lockout_strike_ttl_seconds, *s.lockout_steps_seconds],
            )
        except RedisError as exc:
            raise LimiterUnavailableError from exc
        return int(secs)

    async def clear_login_failures(self, email: str) -> None:
        try:
            await self._r.delete(self._key("login_fail", identifier(email)))
        except RedisError as exc:
            raise LimiterUnavailableError from exc

    async def unlock_account(self, email: str) -> None:
        """Libera a conta (depois de redefinir a senha pelo link do e-mail): apaga bloqueio, falhas e histórico."""
        acct = identifier(email)
        try:
            await self._r.delete(self._key("lock", acct), self._key("login_fail", acct), self._key("strikes", acct))
        except RedisError as exc:
            raise LimiterUnavailableError from exc

    # --- MFA ---

    async def mfa_blocked_for(self, user_id: object) -> int:
        """Segundos até poder tentar outro código (0 = pode). Vale para todo uso de código do usuário."""
        ident = str(user_id)
        if await self.count("mfa_fail", ident) < self._s.mfa_attempts_limit:
            return 0
        try:
            ttl_ms = await self._r.pttl(self._key("mfa_fail", identifier(ident)))
        except RedisError as exc:
            raise LimiterUnavailableError from exc
        return max(1, int(ttl_ms) // 1000)

    async def register_mfa_failure(self, user_id: object) -> None:
        s = self._s
        await self.hit("mfa_fail", str(user_id), limit=s.mfa_attempts_limit, window=s.mfa_attempts_window_seconds)

    async def clear_mfa_failures(self, user_id: object) -> None:
        try:
            await self._r.delete(self._key("mfa_fail", identifier(str(user_id))))
        except RedisError as exc:
            raise LimiterUnavailableError from exc

    # --- senha atual (troca de senha com a sessão aberta) ---

    async def reauth_blocked_for(self, user_id: object) -> int:
        ident = str(user_id)
        if await self.count("reauth_fail", ident) < self._s.reauth_attempts_limit:
            return 0
        try:
            ttl_ms = await self._r.pttl(self._key("reauth_fail", identifier(ident)))
        except RedisError as exc:
            raise LimiterUnavailableError from exc
        return max(1, int(ttl_ms) // 1000)

    async def register_reauth_failure(self, user_id: object) -> None:
        s = self._s
        await self.hit(
            "reauth_fail", str(user_id), limit=s.reauth_attempts_limit, window=s.reauth_attempts_window_seconds
        )

    async def forget(self, user_id: object, email: str) -> None:
        """Conta excluída (Fase 6, D2): apaga os contadores da pessoa, pelo id e pelo e-mail."""
        by_user = [
            self._key(b, identifier(str(user_id))) for b in ("mfa_fail", "reauth_fail", "upload_user", "extract_user")
        ]
        by_email = [self._key(b, identifier(email)) for b in ("login_fail", "lock", "strikes", "mail")]
        try:
            await self._r.delete(*by_user, *by_email)
        except RedisError as exc:
            raise LimiterUnavailableError from exc

    async def clear_reauth_failures(self, user_id: object) -> None:
        try:
            await self._r.delete(self._key("reauth_fail", identifier(str(user_id))))
        except RedisError as exc:
            raise LimiterUnavailableError from exc

    # --- e-mail ---

    async def may_send_mail(self, address: str) -> bool:
        """No máximo N e-mails de segurança por endereço por hora (evita usar a API para encher uma caixa)."""
        d = await self.hit("mail", address, limit=self._s.mail_address_limit, window=3600)
        return d.allowed
