import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from health_body_api.config import Settings
from health_body_api.main import create_app


class Login(BaseModel):
    email: str
    password: str


def _app() -> FastAPI:
    app = create_app(Settings(_env_file=None))

    @app.post("/_probe/login")
    def login(body: Login) -> dict[str, str]:
        return {"email": body.email}

    @app.get("/_probe/boom")
    def boom() -> None:
        raise RuntimeError("segredo-interno-123")

    return app


def test_erro_de_validacao_nao_devolve_o_valor_enviado() -> None:
    with TestClient(_app()) as client:
        response = client.post("/_probe/login", json={"email": "a@b.c", "password": 12345678})
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["errors"] == [{"field": "password", "code": "string_type"}]
    assert "12345678" not in response.text
    assert "input" not in response.text


def test_rota_inexistente_e_problem_json() -> None:
    with TestClient(_app()) as client:
        response = client.get("/nao-existe")
    assert response.status_code == 404
    assert response.json() == {"type": "about:blank", "title": "Not Found", "status": 404}


def test_excecao_nao_tratada_vira_500_generico() -> None:
    with TestClient(_app(), raise_server_exceptions=False) as client:
        response = client.get("/_probe/boom")
    assert response.status_code == 500
    assert "segredo-interno-123" not in response.text
    assert response.json()["title"] == "Erro interno"


def test_request_id_e_devolvido_e_valido() -> None:
    with TestClient(_app()) as client:
        gerado = client.get("/health").headers["x-request-id"]
        recebido = client.get("/health", headers={"X-Request-ID": "x" * 5}).headers["x-request-id"]
        aceito = client.get("/health", headers={"X-Request-ID": gerado}).headers["x-request-id"]
    assert len(gerado) == 36
    assert recebido != "x" * 5  # id malformado é descartado (evita injeção em log)
    assert aceito == gerado


def test_log_de_acesso_nao_traz_query_nem_corpo(capfd: pytest.CaptureFixture[str]) -> None:
    with TestClient(_app()) as client:
        client.post(
            "/_probe/login?token=abc123",
            json={"email": "pessoa@exemplo.com", "password": "Senha-Super-Secreta"},
        )
    out = capfd.readouterr().out
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    access = [line for line in lines if line.get("event") == "request"]
    assert access, out
    entry = access[-1]
    assert entry["method"] == "POST"
    assert entry["route"] == "/_probe/login"
    assert entry["status"] == 200
    # Só as linhas da API: o httpx do TestClient também loga a URL do lado do cliente.
    api_logs = "\n".join(line for line in out.splitlines() if line.startswith("{"))
    for forbidden in ("abc123", "pessoa@exemplo.com", "Senha-Super-Secreta"):
        assert forbidden not in api_logs
