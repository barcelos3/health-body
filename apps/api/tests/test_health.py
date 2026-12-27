from fastapi.testclient import TestClient

from health_body_api import __version__
from health_body_api.config import Settings
from health_body_api.main import create_app


def test_health_responde_ok() -> None:
    with TestClient(create_app(Settings(_env_file=None))) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "environment": "local"}


def test_health_usa_o_ambiente_configurado() -> None:
    with TestClient(create_app(Settings(_env_file=None, environment="test"))) as client:
        assert client.get("/health").json()["environment"] == "test"


def test_openapi_publica_as_rotas_de_infra() -> None:
    with TestClient(create_app(Settings(_env_file=None))) as client:
        paths = client.get("/openapi.json").json()["paths"]
    assert {"/health", "/ready"} <= set(paths)


def test_ready_sem_banco_configurado_devolve_503() -> None:
    with TestClient(create_app(Settings(_env_file=None))) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/problem+json")
