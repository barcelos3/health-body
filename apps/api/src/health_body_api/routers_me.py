"""Dados da própria conta (o restante do perfil entra no PR 7)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from starlette.exceptions import HTTPException

from health_body_api.deps import Authed, get_authed
from health_body_api.schemas import MeOut

router = APIRouter(prefix="/v1", tags=["me"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@router.get("/me", response_model=MeOut, dependencies=[Depends(_no_store)])
async def me(auth: Annotated[Authed, Depends(get_authed)]) -> MeOut:
    row = (
        await auth.db.execute(text("SELECT id, email, email_verified_at, mfa_enabled_at FROM users"))
    ).first()  # a RLS deixa só a linha do próprio usuário
    if row is None:
        raise HTTPException(401, "Não autenticado", headers={"WWW-Authenticate": "Bearer"})
    return MeOut(
        id=row.id,
        email=row.email,
        email_verified=row.email_verified_at is not None,
        mfa_enabled=row.mfa_enabled_at is not None,
    )
