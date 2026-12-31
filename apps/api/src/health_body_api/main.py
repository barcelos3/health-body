"""Ponto de entrada da API."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from redis.asyncio import Redis
from starlette.exceptions import HTTPException

from health_body_api import __version__
from health_body_api.config import Settings, get_settings
from health_body_api.db import Database
from health_body_api.deps import get_database
from health_body_api.downloads import DownloadTickets
from health_body_api.errors import install_error_handlers
from health_body_api.logging import configure_logging, request_context
from health_body_api.mail import SmtpMailer
from health_body_api.queue import CeleryQueue
from health_body_api.routers_analysis import router as analysis_router
from health_body_api.routers_auth import router as auth_router
from health_body_api.routers_delete import router as delete_router
from health_body_api.routers_documents import router as documents_router
from health_body_api.routers_exams import router as exams_router
from health_body_api.routers_exports import router as exports_router
from health_body_api.routers_me import router as me_router
from health_body_api.routers_mfa import router as mfa_router
from health_body_api.routers_password import router as password_router
from health_body_api.routers_session import router as session_router
from health_body_api.security.breaches import PwnedPasswords
from health_body_api.security.crypto import ColumnCipher, parse_key
from health_body_api.security.jwt import TokenService
from health_body_api.security.keys import KeyRing
from health_body_api.security.passwords import PasswordService, RecoveryCodeHasher
from health_body_api.security.ratelimit import RateLimiter
from health_body_api.storage import ObjectStore


class Health(BaseModel):
    status: Literal["ok"]
    version: str
    environment: str


class Ready(BaseModel):
    status: Literal["ready"]


def create_app(settings: Settings | None = None) -> FastAPI:
    """Monta a aplicação. Sem argumento, lê a configuração do ambiente."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        url = settings.database_url
        app.state.db = Database(url.get_secret_value()) if url else None
        redis_url = settings.redis_url
        redis: Redis | None = Redis.from_url(redis_url.get_secret_value()) if redis_url else None
        app.state.redis = redis
        app.state.limiter = RateLimiter(redis, settings) if redis else None
        app.state.tickets = (
            DownloadTickets(redis, prefix=settings.rate_limit_prefix, ttl=settings.download_link_ttl_seconds)
            if redis
            else None
        )
        try:
            yield
        finally:
            if app.state.db is not None:
                await app.state.db.dispose()
            if redis is not None:
                await redis.aclose()

    app = FastAPI(title="Health Body API", version=__version__, lifespan=lifespan)
    app.state.db = None
    app.state.mailer = SmtpMailer(settings)
    app.state.passwords = PasswordService(
        settings, breaches=PwnedPasswords(settings) if settings.pwned_passwords_url else None
    )
    app.state.recovery_hasher = RecoveryCodeHasher(settings)
    app.state.tokens = TokenService(settings)
    app.state.limiter = None
    app.state.tickets = None
    key = settings.data_encryption_key
    app.state.cipher = ColumnCipher(parse_key(key.get_secret_value())) if key else None
    app.state.store = ObjectStore(settings) if settings.s3_endpoint_url else None
    app.state.keyring = KeyRing.from_settings(settings) if settings.storage_kek else None
    broker = settings.broker_url or settings.redis_url
    app.state.queue = CeleryQueue(settings, broker.get_secret_value()) if broker else None
    app.dependency_overrides[get_settings] = lambda: settings
    app.middleware("http")(request_context)
    install_error_handlers(app)
    app.include_router(auth_router)
    app.include_router(session_router)
    app.include_router(mfa_router)
    app.include_router(password_router)
    app.include_router(me_router)
    app.include_router(exports_router)
    app.include_router(delete_router)
    app.include_router(documents_router)
    app.include_router(exams_router)
    app.include_router(analysis_router)

    @app.get("/health", tags=["infra"])
    def health(settings: Annotated[Settings, Depends(get_settings)]) -> Health:
        """Responde se o processo está de pé. Não consulta banco nem filas."""
        return Health(status="ok", version=__version__, environment=settings.environment)

    @app.get("/ready", tags=["infra"])
    async def ready(db: Annotated[Database, Depends(get_database)]) -> Ready:
        """Responde se a API consegue falar com o banco."""
        try:
            await db.ping()
        except Exception as exc:
            raise HTTPException(503, "Banco de dados indisponível") from exc
        return Ready(status="ready")

    return app


app = create_app()
