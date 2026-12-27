import pytest
from sqlalchemy import text

from health_body_api.db import Database

pytestmark = pytest.mark.db


async def test_migracoes_aplicadas_e_funcao_de_rls_existe(app_db: Database) -> None:
    async with app_db.session() as s:
        version = (await s.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
        has_fn = (await s.execute(text("SELECT to_regproc('app_current_user_id') IS NOT NULL"))).scalar_one()
    assert version >= "0001"
    assert has_fn is True


async def test_aplicacao_nao_tem_ddl(app_db: Database) -> None:
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError):
        async with app_db.session() as s:
            await s.execute(text("CREATE TABLE intruso (id int)"))
