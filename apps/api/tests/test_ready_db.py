import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from health_body_api.config import Settings
from health_body_api.main import create_app

pytestmark = pytest.mark.db


def test_ready_com_banco_devolve_200(app_url: str) -> None:
    app = create_app(Settings(_env_file=None, database_url=SecretStr(app_url)))
    with TestClient(app) as client:
        response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_ready_com_banco_inalcancavel_devolve_503_sem_detalhes() -> None:
    url = "postgresql+psycopg://hb_app:senha-qualquer@127.0.0.1:1/nada"
    app = create_app(Settings(_env_file=None, database_url=SecretStr(url)))
    with TestClient(app) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    body = response.text
    assert "senha-qualquer" not in body
    assert "127.0.0.1" not in body
