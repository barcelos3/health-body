import base64
import os
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from health_body_api.config import Settings
from health_body_api.db import Database
from health_body_api.downloads import DownloadTickets
from health_body_api.main import create_app
from health_body_api.security.ratelimit import RateLimiter

# Lidas uma vez, antes de qualquer teste. O ambiente é limpo a cada teste (abaixo) para que
# `Settings()` nunca herde a configuração da máquina: quem precisa do banco pede as fixtures.
_APP_URL = os.environ.get("HB_DATABASE_URL")
_MIGRATOR_URL = os.environ.get("HB_MIGRATION_DATABASE_URL")
_WORKER_URL = os.environ.get("HB_WORKER_DATABASE_URL")
_REQUIRE_DB = os.environ.get("HB_REQUIRE_DB") == "1"
_REQUIRE_MAIL = os.environ.get("HB_REQUIRE_MAIL") == "1"
_MAILPIT_API = os.environ.get("HB_MAILPIT_API")
_REDIS_URL = os.environ.get("HB_REDIS_URL")
_SMTP = (os.environ.get("HB_SMTP_HOST"), os.environ.get("HB_SMTP_PORT"))
_REQUIRE_STORAGE = os.environ.get("HB_REQUIRE_STORAGE") == "1"
# Origem que o scripts/init_storage.py liberou no CORS da quarentena.
_WEB_ORIGIN = os.environ.get("HB_WEB_BASE_URL", "http://localhost:3000")
_S3 = {
    name: os.environ.get(f"HB_S3_{name.upper()}")
    for name in (
        "endpoint_url",
        "public_url",
        "access_key",
        "secret_key",
        "quarantine_bucket",
        "documents_bucket",
        "exports_bucket",
    )
}


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [n for n in os.environ if n.startswith("HB_")]:
        monkeypatch.delenv(name)


def _require_db() -> tuple[str, str]:
    app_url, migrator_url = _APP_URL, _MIGRATOR_URL
    if app_url and migrator_url:
        return app_url, migrator_url
    if _REQUIRE_DB:
        pytest.fail("HB_REQUIRE_DB=1, mas HB_DATABASE_URL e HB_MIGRATION_DATABASE_URL não estão definidas")
    pytest.skip("sem banco: rode `make up db-init migrate` e use `make test` (ou defina as URLs HB_*)")


@pytest.fixture
def app_url() -> str:
    return _require_db()[0]


@pytest.fixture
async def app_db(app_url: str) -> AsyncIterator[Database]:
    """Banco como a aplicação o vê: papel hb_app, sujeito a RLS."""
    db = Database(app_url)
    yield db
    await db.dispose()


@pytest.fixture
async def worker_db() -> AsyncIterator[Database]:
    """Banco como o worker o vê: papel hb_worker, sujeito a RLS e com privilégios mínimos."""
    _require_db()
    if not _WORKER_URL:
        if _REQUIRE_DB:
            pytest.fail("HB_REQUIRE_DB=1, mas HB_WORKER_DATABASE_URL não está definida")
        pytest.skip("sem HB_WORKER_DATABASE_URL: rode `make db-init` e confira o .env")
    db = Database(_WORKER_URL)
    yield db
    await db.dispose()


@pytest.fixture
async def migrator_engine() -> AsyncIterator[AsyncEngine]:
    """Papel hb_migrator: só para montar e desmontar estruturas de teste."""
    engine = create_async_engine(_require_db()[1])
    yield engine
    await engine.dispose()


class FakeMailer:
    """Guarda as mensagens em memória. `fail=True` simula um servidor SMTP fora do ar."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []
        self.fail = False

    async def send(self, message: EmailMessage) -> None:
        if self.fail:
            raise ConnectionError("smtp fora do ar")
        self.sent.append(message)

    def to(self, address: str) -> list[EmailMessage]:
        return [m for m in self.sent if m["To"] == address]


PASSWORD = "cavalo-bateria-grampo-lua"
ADULT_BIRTH = "1990-05-20"
CSRF = {"X-Requested-With": "health-body"}
CHROME_LINUX = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def plain_body(message: EmailMessage) -> str:
    part = message.get_body(preferencelist=("plain",))
    assert part is not None
    return str(part.get_content())


class Api:
    """Cliente HTTP assíncrono ligado direto à aplicação (sem rede), com banco e Redis reais e e-mail falso."""

    def __init__(
        self,
        http: httpx2.AsyncClient,
        mailer: FakeMailer,
        app_db: Database,
        settings: Settings,
        admin: AsyncEngine,
    ) -> None:
        self.http, self.mailer, self.db, self.settings, self.admin = http, mailer, app_db, settings, admin
        self.app: Any = None  # a aplicação FastAPI, para trocar dependências (fila, armazenamento) nos testes

    async def post(self, path: str, **json: object) -> httpx2.Response:
        return await self.http.post(path, json=json)

    async def make_user(self, *, verified: bool = True, password: str = PASSWORD) -> str:
        email = f"u-{uuid.uuid4().hex[:12]}@example.com"
        reg = await self.post(
            "/v1/auth/register",
            email=email,
            password=password,
            accept_terms=True,
            accept_health_data=True,
            terms_version="2026-12-27",
            display_name="Marina",
            birth_date=ADULT_BIRTH,
            health_data_version="2026-12",
        )
        assert reg.status_code == 202, reg.text
        if verified:
            token = plain_body(self.mailer.to(email)[0]).split("#token=", 1)[1].split()[0]
            assert (await self.post("/v1/auth/verify-email", token=token)).status_code == 200
        return email

    async def login(self, email: str, password: str = PASSWORD, **headers: str) -> httpx2.Response:
        return await self.http.post(
            "/v1/auth/login",
            json={"email": email, "password": password},
            headers={"User-Agent": CHROME_LINUX, **headers},
        )

    async def login_ok(self, email: str) -> str:
        r = await self.login(email)
        assert r.status_code == 200, r.text
        return str(r.json()["access_token"])

    async def user_id(self, email: str) -> uuid.UUID:
        async with self.db.session() as s:
            row = (await s.execute(text("SELECT id FROM auth_lookup_user(:e)"), {"e": email})).one()
        return uuid.UUID(str(row.id))

    async def admin_exec(self, sql: str, user_id: uuid.UUID | None = None, **params: object) -> list[object]:
        """Comando como dono do banco. A RLS vale até para o dono (FORCE), então declara o usuário."""
        async with self.admin.begin() as conn:
            if user_id is not None:
                await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user_id)})
            result = await conn.execute(text(sql), params)
            return list(result.all()) if result.returns_rows else []

    def bearer(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def redis_url() -> str:
    if _REDIS_URL:
        return _REDIS_URL
    if _REQUIRE_DB:
        pytest.fail("HB_REQUIRE_DB=1, mas HB_REDIS_URL não está definida")
    pytest.skip("sem Redis: rode `make up` e use `make test` (ou defina HB_REDIS_URL)")


@pytest.fixture
def test_settings(app_url: str, redis_url: str) -> Settings:
    return Settings(
        _env_file=None,
        database_url=SecretStr(app_url),
        redis_url=SecretStr(redis_url),
        rate_limit_prefix=f"hbtest:{uuid.uuid4().hex[:10]}",  # isola os contadores de cada teste
        ip_hash_key=SecretStr("chave-de-teste-nao-secreta"),
        jwt_secret=SecretStr("segredo-de-teste-com-mais-de-32-caracteres"),
        data_encryption_key=SecretStr("ZGV2LW9ubHkta2V5LWRvLW5vdC11c2UtaW4tcHJvZCE="),
        argon2_memory_kib=8192,  # leve: o custo real é calibrado em produção
        argon2_time_cost=1,
        recovery_argon2_memory_kib=8192,
        recovery_argon2_time_cost=1,
        web_base_url="https://app.exemplo.test",
        pwned_passwords_url=None,  # sem rede nos testes; tests/test_breaches.py usa um transporte falso
    )


@pytest.fixture
async def make_api(
    test_settings: Settings, app_db: Database, migrator_engine: AsyncEngine
) -> AsyncIterator[Callable[..., Api]]:
    """Fábrica de clientes. Aceita sobrescritas de configuração: `make_api(lockout_steps_seconds=[1])`."""
    started = datetime.now(UTC)
    opened: list[tuple[httpx2.AsyncClient, Redis]] = []

    def build(**overrides: object) -> Api:
        settings = test_settings.model_copy(update=overrides)
        app = create_app(settings)
        mailer = FakeMailer()
        redis = Redis.from_url(settings.redis_url.get_secret_value()) if settings.redis_url else None
        app.state.db = app_db  # o ASGITransport não executa o lifespan
        app.state.mailer = mailer
        app.state.redis = redis
        app.state.limiter = RateLimiter(redis, settings) if redis else None
        app.state.tickets = (
            DownloadTickets(redis, prefix=settings.rate_limit_prefix, ttl=settings.download_link_ttl_seconds)
            if redis
            else None
        )
        transport = httpx2.ASGITransport(app=app)
        http = httpx2.AsyncClient(transport=transport, base_url="https://testserver", headers=CSRF)
        opened.append((http, redis))  # type: ignore[arg-type]
        api = Api(http, mailer, app_db, settings, migrator_engine)
        api.app = app
        return api

    yield build

    for http, redis in opened:
        await http.aclose()
        await redis.aclose()
    cleaner = Redis.from_url(test_settings.redis_url.get_secret_value())  # type: ignore[union-attr]
    async for key in cleaner.scan_iter(match=f"{test_settings.rate_limit_prefix}:*"):
        await cleaner.delete(key)
    await cleaner.aclose()
    async with migrator_engine.begin() as conn:
        # Endereços de teste: example.com (API) e exemplo.test (teste direto de RLS).
        owned = "SELECT id FROM users WHERE email LIKE '%@example.com' OR email LIKE '%@exemplo.test'"
        await conn.execute(text(f"DELETE FROM audit_logs WHERE user_id IN ({owned})"))  # noqa: S608
        await conn.execute(
            text(
                "DELETE FROM audit_logs WHERE actor = 'anonymous' "
                "AND action IN ('register_duplicate', 'login_failed') AND at >= :t"
            ),
            {"t": started},
        )
        await conn.execute(text(f"DELETE FROM users WHERE id IN ({owned})"))  # noqa: S608


@pytest.fixture
def api(make_api: Callable[..., Api]) -> Api:
    return make_api()


@pytest.fixture
def mailpit() -> tuple[str, str, str]:
    """(api do Mailpit, host SMTP, porta SMTP). Ignora se não houver Mailpit; no CI, falha."""
    host, port = _SMTP
    if _MAILPIT_API and host and port:
        return _MAILPIT_API, host, port
    if _REQUIRE_MAIL:
        pytest.fail("HB_REQUIRE_MAIL=1, mas HB_MAILPIT_API, HB_SMTP_HOST e HB_SMTP_PORT não estão definidas")
    pytest.skip("sem Mailpit: rode `make up` e use `make test`")


@pytest.fixture
def storage_settings() -> Settings:
    """Configuração do S3 de teste (SeaweedFS do `make up`). Ignora se não houver; no CI, falha."""
    if not (_S3["endpoint_url"] and _S3["access_key"] and _S3["secret_key"]):
        if _REQUIRE_STORAGE:
            pytest.fail("HB_REQUIRE_STORAGE=1, mas HB_S3_ENDPOINT_URL, HB_S3_ACCESS_KEY e HB_S3_SECRET_KEY faltam")
        pytest.skip("sem armazenamento: rode `make up storage-init` e use `make test`")
    return Settings(
        _env_file=None,
        s3_endpoint_url=_S3["endpoint_url"],
        s3_public_url=_S3["public_url"],
        s3_access_key=SecretStr(_S3["access_key"]),
        s3_secret_key=SecretStr(_S3["secret_key"]),
        s3_quarantine_bucket=_S3["quarantine_bucket"] or "hb-quarantine",
        s3_documents_bucket=_S3["documents_bucket"] or "hb-documents",
        s3_exports_bucket=_S3["exports_bucket"] or "hb-exports",
        web_base_url=_WEB_ORIGIN,
    )


# --- documentos (Fase 2): cliente com armazenamento real, chave mestra de teste e fila falsa ---

DOC_KEK = base64.b64encode(os.urandom(32)).decode()


class FakeQueue:
    def __init__(self) -> None:
        self.sent: list[tuple[uuid.UUID, uuid.UUID]] = []
        self.reads: list[tuple[uuid.UUID, uuid.UUID]] = []
        self.analyses: list[tuple[uuid.UUID, str]] = []
        self.exports: list[tuple[uuid.UUID, uuid.UUID]] = []
        self.account_objects: list[uuid.UUID] = []
        self.fail = False

    async def enqueue_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        if self.fail:
            raise ConnectionError("redis fora do ar")
        self.sent.append((user_id, document_id))

    async def enqueue_read(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        if self.fail:
            raise ConnectionError("redis fora do ar")
        self.reads.append((user_id, document_id))

    async def enqueue_analysis(self, user_id: uuid.UUID, trigger: str) -> None:
        if self.fail:
            raise ConnectionError("redis fora do ar")
        self.analyses.append((user_id, trigger))

    async def enqueue_export(self, user_id: uuid.UUID, export_id: uuid.UUID) -> None:
        if self.fail:
            raise ConnectionError("redis fora do ar")
        self.exports.append((user_id, export_id))

    async def enqueue_account_objects(self, user_id: uuid.UUID) -> None:
        if self.fail:
            raise ConnectionError("redis fora do ar")
        self.account_objects.append(user_id)


@pytest.fixture
def doc_api(make_api: Callable[..., Api], storage_settings: Settings) -> Callable[..., Api]:
    """Cliente com armazenamento real, chave mestra de teste e fila falsa (em `api.queue`)."""

    def build(**overrides: object) -> Api:
        storage = {
            name: getattr(storage_settings, name)
            for name in (
                "s3_endpoint_url",
                "s3_public_url",
                "s3_access_key",
                "s3_secret_key",
                "s3_quarantine_bucket",
                "s3_exports_bucket",
            )
        }
        api = make_api(
            **storage,
            s3_documents_bucket=storage_settings.s3_documents_bucket,
            storage_kek=SecretStr(DOC_KEK),
            **overrides,
        )
        api.queue = FakeQueue()  # type: ignore[attr-defined]
        api.app.state.queue = api.queue  # type: ignore[attr-defined]
        api.store = api.app.state.store  # type: ignore[attr-defined]
        return api

    return build
