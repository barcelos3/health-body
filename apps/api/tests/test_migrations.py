from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from health_body_api.db import Database

pytestmark = pytest.mark.db
API_DIR = Path(__file__).resolve().parents[1]


async def test_migracoes_aplicadas_e_funcao_de_rls_existe(app_db: Database) -> None:
    async with app_db.session() as s:
        version = (await s.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
        has_fn = (await s.execute(text("SELECT to_regproc('app_current_user_id') IS NOT NULL"))).scalar_one()
    assert version >= "0002"
    assert has_fn is True


async def test_aplicacao_nao_tem_ddl(app_db: Database) -> None:
    with pytest.raises(DBAPIError):
        async with app_db.session() as s:
            await s.execute(text("CREATE TABLE intruso (id int)"))


async def test_modelos_e_banco_estao_alinhados(migrator_engine: AsyncEngine) -> None:
    """`alembic check`: falha se um modelo mudar sem migração correspondente."""
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "migrations"))

    def check(sync_connection: Connection) -> None:
        cfg.attributes["connection"] = sync_connection
        command.check(cfg)

    async with migrator_engine.connect() as conn:
        await conn.run_sync(check)
