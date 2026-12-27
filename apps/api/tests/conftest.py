import os
from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from health_body_api.db import Database

# Lidas uma vez, antes de qualquer teste. O ambiente é limpo a cada teste (abaixo) para que
# `Settings()` nunca herde a configuração da máquina: quem precisa do banco pede as fixtures.
_APP_URL = os.environ.get("HB_DATABASE_URL")
_MIGRATOR_URL = os.environ.get("HB_MIGRATION_DATABASE_URL")
_REQUIRE_DB = os.environ.get("HB_REQUIRE_DB") == "1"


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
