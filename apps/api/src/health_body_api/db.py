"""Acesso ao PostgreSQL.

Toda tabela com dados de usuário tem RLS por `app.user_id` (ver docs/03-modelo-de-dados.md).
A API abre uma transação por requisição e, quando há usuário autenticado, grava o id dele
na transação com `set_config('app.user_id', ..., true)` (equivale a `SET LOCAL`: some no
commit ou rollback e nunca vaza para outra requisição do pool).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

# Nomes de restrições previsíveis: migrações revisáveis e `alembic autogenerate` estável.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Database:
    """Engine e fábrica de sessões da aplicação."""

    def __init__(self, url: str) -> None:
        self.engine: AsyncEngine = create_async_engine(url, pool_pre_ping=True)
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self, user_id: UUID | None = None) -> AsyncIterator[AsyncSession]:
        """Sessão dentro de uma transação. Confirma ao sair sem erro; desfaz se houver exceção.

        Sem `user_id` (operações anteriores à autenticação), as políticas de RLS não enxergam
        nenhuma linha de usuário.
        """
        async with self._sessions() as session, session.begin():
            if user_id is not None:
                await session.execute(
                    text("SELECT set_config('app.user_id', :uid, true)"),
                    {"uid": str(user_id)},
                )
            yield session

    async def ping(self) -> None:
        async with self.session() as session:
            await session.execute(text("SELECT 1"))

    async def dispose(self) -> None:
        await self.engine.dispose()
