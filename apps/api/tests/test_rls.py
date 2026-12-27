"""Prova que o mecanismo de RLS funciona de ponta a ponta com o papel real da aplicação.

Monta uma tabela de sonda com a mesma política que as tabelas de usuário terão (PR 2 em diante).
"""

import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from health_body_api.db import Database

pytestmark = pytest.mark.db

USER_A = uuid.uuid4()
USER_B = uuid.uuid4()


@pytest.fixture
async def probe(migrator_engine: AsyncEngine) -> AsyncIterator[None]:
    async with migrator_engine.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS rls_probe"))
        await conn.execute(
            text(
                "CREATE TABLE rls_probe ("
                "id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL, note text)"
            )
        )
        await conn.execute(text("ALTER TABLE rls_probe ENABLE ROW LEVEL SECURITY"))
        await conn.execute(text("ALTER TABLE rls_probe FORCE ROW LEVEL SECURITY"))
        await conn.execute(
            text(
                "CREATE POLICY own_rows ON rls_probe "
                "USING (user_id = app_current_user_id()) WITH CHECK (user_id = app_current_user_id())"
            )
        )
    yield
    async with migrator_engine.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS rls_probe"))


async def _count(db: Database, user: uuid.UUID | None) -> int:
    async with db.session(user) as s:
        return int((await s.execute(text("SELECT count(*) FROM rls_probe"))).scalar_one())


async def test_papel_da_aplicacao_nao_ignora_rls(app_db: Database) -> None:
    async with app_db.session() as s:
        row = (
            await s.execute(
                text(
                    "SELECT rolsuper, rolbypassrls, rolcreaterole FROM pg_roles WHERE rolname = current_user"
                )
            )
        ).one()
    assert tuple(row) == (False, False, False)


@pytest.mark.usefixtures("probe")
async def test_cada_usuario_ve_so_as_proprias_linhas(app_db: Database) -> None:
    async with app_db.session(USER_A) as s:
        await s.execute(
            text("INSERT INTO rls_probe (user_id, note) VALUES (:u, 'a1'), (:u, 'a2')"), {"u": USER_A}
        )
    async with app_db.session(USER_B) as s:
        await s.execute(text("INSERT INTO rls_probe (user_id, note) VALUES (:u, 'b1')"), {"u": USER_B})

    assert await _count(app_db, USER_A) == 2
    assert await _count(app_db, USER_B) == 1


@pytest.mark.usefixtures("probe")
async def test_sem_usuario_nenhuma_linha_e_visivel(app_db: Database) -> None:
    async with app_db.session(USER_A) as s:
        await s.execute(text("INSERT INTO rls_probe (user_id) VALUES (:u)"), {"u": USER_A})
    assert await _count(app_db, None) == 0


@pytest.mark.usefixtures("probe")
async def test_usuario_nao_grava_linha_de_outro(app_db: Database) -> None:
    with pytest.raises(DBAPIError):
        async with app_db.session(USER_B) as s:
            await s.execute(text("INSERT INTO rls_probe (user_id) VALUES (:u)"), {"u": USER_A})


@pytest.mark.usefixtures("probe")
async def test_usuario_nao_altera_nem_apaga_linha_de_outro(app_db: Database) -> None:
    async with app_db.session(USER_A) as s:
        await s.execute(text("INSERT INTO rls_probe (user_id, note) VALUES (:u, 'original')"), {"u": USER_A})
    async with app_db.session(USER_B) as s:
        updated = (await s.execute(text("UPDATE rls_probe SET note = 'invadido'"))).rowcount
        deleted = (await s.execute(text("DELETE FROM rls_probe"))).rowcount
    assert (updated, deleted) == (0, 0)
    async with app_db.session(USER_A) as s:
        assert (await s.execute(text("SELECT note FROM rls_probe"))).scalar_one() == "original"


@pytest.mark.usefixtures("probe")
async def test_usuario_nao_vaza_para_a_conexao_seguinte(app_db: Database) -> None:
    """O id vale só na transação: a próxima transação da mesma conexão do pool começa sem usuário."""
    async with app_db.session(USER_A) as s:
        await s.execute(text("INSERT INTO rls_probe (user_id) VALUES (:u)"), {"u": USER_A})
    async with app_db.session() as s:
        current = (await s.execute(text("SELECT app_current_user_id()"))).scalar_one()
    assert current is None
