"""Dependências compartilhadas das rotas."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, Header, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from health_body_api import sessions
from health_body_api.config import Settings, get_settings
from health_body_api.db import Database
from health_body_api.downloads import DownloadTickets
from health_body_api.mail import Mailer
from health_body_api.queue import TaskQueue
from health_body_api.security.crypto import ColumnCipher
from health_body_api.security.jwt import TokenService
from health_body_api.security.keys import KeyRing
from health_body_api.security.passwords import PasswordService, RecoveryCodeHasher
from health_body_api.security.ratelimit import RateLimiter
from health_body_api.storage import ObjectStore

CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "health-body"


def get_database(request: Request) -> Database:
    db: Database | None = request.app.state.db
    if db is None:
        raise HTTPException(503, "Banco de dados não configurado")
    return db


def get_mailer(request: Request) -> Mailer:
    mailer: Mailer = request.app.state.mailer
    return mailer


def get_passwords(request: Request) -> PasswordService:
    passwords: PasswordService = request.app.state.passwords
    return passwords


def get_recovery_hasher(request: Request) -> RecoveryCodeHasher:
    hasher: RecoveryCodeHasher = request.app.state.recovery_hasher
    return hasher


def get_tokens(request: Request) -> TokenService:
    tokens: TokenService = request.app.state.tokens
    if not tokens.configured:
        raise HTTPException(503, "Autenticação não configurada")
    return tokens


def get_cipher(request: Request) -> ColumnCipher:
    cipher: ColumnCipher | None = request.app.state.cipher
    if cipher is None:
        raise HTTPException(503, "Criptografia não configurada")
    return cipher


def get_store(request: Request) -> ObjectStore:
    store: ObjectStore | None = request.app.state.store
    if store is None:
        raise HTTPException(503, "Armazenamento não configurado")
    return store


def get_keyring(request: Request) -> KeyRing:
    ring: KeyRing | None = request.app.state.keyring
    if ring is None:
        raise HTTPException(503, "Chave dos documentos não configurada")
    return ring


def get_queue(request: Request) -> TaskQueue:
    queue: TaskQueue | None = request.app.state.queue
    if queue is None:
        raise HTTPException(503, "Fila de processamento não configurada")
    return queue


def get_tickets(request: Request) -> DownloadTickets:
    tickets: DownloadTickets | None = request.app.state.tickets
    if tickets is None:
        raise HTTPException(503, "Links de download não configurados")
    return tickets


def get_redis(request: Request) -> Redis:
    redis: Redis | None = request.app.state.redis
    if redis is None:
        raise HTTPException(503, "Redis não configurado")
    return redis


def get_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter | None = request.app.state.limiter
    if limiter is None:
        raise HTTPException(503, "Limites de requisição não configurados")
    return limiter


async def get_anonymous_session(db: Annotated[Database, Depends(get_database)]) -> AsyncIterator[AsyncSession]:
    """Sessão sem usuário: serve ao cadastro e ao login, antes de existir sessão autenticada."""
    async with db.session() as session:
        yield session


AnonymousSession = Annotated[AsyncSession, Depends(get_anonymous_session)]


def require_csrf(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> None:
    """Endpoints que usam cookie exigem um cabeçalho que só o nosso JavaScript envia (o navegador não o
    manda sozinho entre sites) e, se houver `Origin`, que seja o da web."""
    if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(403, "Requisição recusada")
    origin = request.headers.get("origin")
    if origin is not None:
        allowed = urlsplit(settings.web_base_url)
        if origin != f"{allowed.scheme}://{allowed.netloc}":
            raise HTTPException(403, "Requisição recusada")


@dataclass
class Authed:
    """Usuário autenticado, com uma sessão de banco já limitada a ele (RLS)."""

    user_id: uuid.UUID
    session_id: uuid.UUID
    db: AsyncSession


async def get_authed(
    db: Annotated[Database, Depends(get_database)],
    tokens: Annotated[TokenService, Depends(get_tokens)],
    authorization: Annotated[str | None, Header()] = None,
) -> AsyncIterator[Authed]:
    scheme, _, value = (authorization or "").partition(" ")
    claims = tokens.decode_access(value.strip()) if scheme.lower() == "bearer" else None
    if claims is None:
        raise HTTPException(401, "Não autenticado", headers={"WWW-Authenticate": "Bearer"})
    async with db.session(claims.user_id) as s:
        # Revogar a sessão vale na hora, sem esperar o token de acesso expirar.
        if not await sessions.is_active(s, claims.session_id):
            raise HTTPException(401, "Não autenticado", headers={"WWW-Authenticate": "Bearer"})
        yield Authed(claims.user_id, claims.session_id, s)
