"""Ponto de entrada da API. Na Fase 0 só expõe a verificação de saúde."""

from typing import Annotated, Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel

from health_body_api import __version__
from health_body_api.config import Settings, get_settings


class Health(BaseModel):
    status: Literal["ok"]
    version: str
    environment: str


app = FastAPI(title="Health Body API", version=__version__)


@app.get("/health", tags=["infra"])
def health(settings: Annotated[Settings, Depends(get_settings)]) -> Health:
    """Responde se o processo está de pé. Não consulta banco nem filas."""
    return Health(status="ok", version=__version__, environment=settings.environment)
