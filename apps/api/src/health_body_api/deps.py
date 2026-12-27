"""Dependências compartilhadas das rotas."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from health_body_api.db import Database
from health_body_api.mail import Mailer
from health_body_api.security.passwords import PasswordService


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


async def get_anonymous_session(
    db: Annotated[Database, Depends(get_database)],
) -> AsyncIterator[AsyncSession]:
    """Sessão sem usuário: serve ao cadastro e ao login, antes de existir sessão autenticada."""
    async with db.session() as session:
        yield session


AnonymousSession = Annotated[AsyncSession, Depends(get_anonymous_session)]
