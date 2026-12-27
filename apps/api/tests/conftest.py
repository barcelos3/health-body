import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from email.message import EmailMessage

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from health_body_api.config import Settings
from health_body_api.db import Database
from health_body_api.main import create_app

# Lidas uma vez, antes de qualquer teste. O ambiente é limpo a cada teste (abaixo) para que
# `Settings()` nunca herde a configuração da máquina: quem precisa do banco pede as fixtures.
_APP_URL = os.environ.get("HB_DATABASE_URL")
_MIGRATOR_URL = os.environ.get("HB_MIGRATION_DATABASE_URL")
_REQUIRE_DB = os.environ.get("HB_REQUIRE_DB") == "1"
_REQUIRE_MAIL = os.environ.get("HB_REQUIRE_MAIL") == "1"
_MAILPIT_API = os.environ.get("HB_MAILPIT_API")
_SMTP = (os.environ.get("HB_SMTP_HOST"), os.environ.get("HB_SMTP_PORT"))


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
async def migrator_engine() -> AsyncIterator[AsyncEngine]:
    """Papel hb_migrator: só para montar e desmontar estruturas de teste."""
    engine = create_async_engine(_require_db()[1])
    yield engine
    await engine.dispose()


# Endereços de teste (reservados): a API usa example.com; o teste direto de RLS, exemplo.test.
_TEST_EMAILS = "email LIKE '%@example.com' OR email LIKE '%@exemplo.test'"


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


class Api:
    """Cliente HTTP assíncrono ligado direto à aplicação (sem rede), com banco real e e-mail falso."""

    def __init__(self, http: httpx2.AsyncClient, mailer: FakeMailer, app_db: Database, settings: Settings) -> None:
        self.http, self.mailer, self.db, self.settings = http, mailer, app_db, settings

    async def post(self, path: str, **json: object) -> httpx2.Response:
        return await self.http.post(path, json=json)


@pytest.fixture
def test_settings(app_url: str) -> Settings:
    return Settings(
        _env_file=None,
        database_url=SecretStr(app_url),
        ip_hash_key=SecretStr("chave-de-teste-nao-secreta"),
        argon2_memory_kib=8192,  # leve: o custo real é calibrado em produção
        argon2_time_cost=1,
        web_base_url="https://app.exemplo.test",
    )


@pytest.fixture
async def api(test_settings: Settings, app_db: Database, migrator_engine: AsyncEngine) -> AsyncIterator[Api]:
    started = datetime.now(UTC)
    app = create_app(test_settings)
    mailer = FakeMailer()
    app.state.db = app_db  # o ASGITransport não executa o lifespan
    app.state.mailer = mailer
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as http:
        yield Api(http, mailer, app_db, test_settings)
    async with migrator_engine.begin() as conn:
        # Endereços de teste: example.com (API) e exemplo.test (teste direto de RLS).
        owned = "SELECT id FROM users WHERE email LIKE '%@example.com' OR email LIKE '%@exemplo.test'"
        await conn.execute(text(f"DELETE FROM audit_logs WHERE user_id IN ({owned})"))  # noqa: S608
        await conn.execute(
            text("DELETE FROM audit_logs WHERE actor = 'anonymous' AND action = 'register_duplicate' AND at >= :t"),
            {"t": started},
        )
        await conn.execute(text(f"DELETE FROM users WHERE id IN ({owned})"))  # noqa: S608


@pytest.fixture
def mailpit() -> tuple[str, str, str]:
    """(api do Mailpit, host SMTP, porta SMTP). Ignora se não houver Mailpit; no CI, falha."""
    host, port = _SMTP
    if _MAILPIT_API and host and port:
        return _MAILPIT_API, host, port
    if _REQUIRE_MAIL:
        pytest.fail("HB_REQUIRE_MAIL=1, mas HB_MAILPIT_API, HB_SMTP_HOST e HB_SMTP_PORT não estão definidas")
    pytest.skip("sem Mailpit: rode `make up` e use `make test`")
