from fastapi.testclient import TestClient

from health_body_api import __version__
from health_body_api.config import Settings, get_settings
from health_body_api.main import app


def test_health_responde_ok() -> None:
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "environment": "local"}


def test_health_usa_o_ambiente_configurado() -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(environment="test")
    try:
        with TestClient(app) as client:
            assert client.get("/health").json()["environment"] == "test"
    finally:
        app.dependency_overrides.clear()


def test_openapi_publica_a_rota_de_saude() -> None:
    with TestClient(app) as client:
        assert "/health" in client.get("/openapi.json").json()["paths"]
