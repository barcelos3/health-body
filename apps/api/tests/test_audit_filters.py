"""Atividade da conta com filtros (Fase 6, PR 6, D8): grupos, período e o nome do PDF nos eventos de documento."""

import re
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import PASSWORD, Api
from test_documents_api import _pdf, _stored, _upload

from health_body_api import audit

pytestmark = pytest.mark.db

SRC = Path(__file__).resolve().parents[1] / "src" / "health_body_api"
# Eventos sem pessoa (e-mail que não existe): nunca aparecem para ninguém, então não têm grupo.
ANONYMOUS = {"register_duplicate", "password_reset_unknown"}


async def _audit(api: Api, h: dict[str, str], **query: object) -> list[dict[str, object]]:
    r = await api.http.get("/v1/me/audit", params={"limit": 100, **query}, headers=h)
    assert r.status_code == 200, r.text
    return list(r.json()["items"])


async def test_filtra_por_grupo_e_mostra_o_nome_do_pdf(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = api.bearer(await api.login_ok(await api.make_user()))
    doc = await _stored(api, h, _pdf(), name="perfil-lipidico.pdf")
    link = (await api.http.post(f"/v1/documents/{doc}/link", json={}, headers=h)).json()["url"]
    assert (await api.http.get(link.removeprefix("/api"))).status_code == 200
    assert (await api.http.post("/v1/me/exports", json={"password": PASSWORD}, headers=h)).status_code == 202

    documents = await _audit(api, h, category="documents")
    assert [e["action"] for e in documents] == ["document_viewed", "document_uploaded"]
    assert {e["document"] for e in documents} == {"perfil-lipidico.pdf"}
    assert {e["category"] for e in documents} == {"documents"}
    privacy = [e["action"] for e in await _audit(api, h, category="privacy")]
    assert "export_requested" in privacy and "document_viewed" not in privacy
    access = await _audit(api, h, category="access")
    assert {e["action"] for e in access} >= {"login", "register", "email_verified"}
    everything = await _audit(api, h)
    assert len(everything) == len(documents) + len(privacy) + len(access) + len(
        await _audit(api, h, category="security")
    )
    assert (await api.http.get("/v1/me/audit", params={"category": "outra"}, headers=h)).status_code == 422


async def test_periodo_e_documento_excluido(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    email = await api.make_user()
    h = api.bearer(await api.login_ok(email))
    user = await api.user_id(email)
    doc = uuid.UUID(await _upload(api, h, _pdf(), "sai.pdf"))
    await api.admin_exec("UPDATE audit_logs SET at = now() - interval '40 days' WHERE action = 'register'", user)
    recent = [e["action"] for e in await _audit(api, h, days=30)]
    assert "register" not in recent and "document_uploaded" in recent
    assert "register" in [e["action"] for e in await _audit(api, h, days=90)]
    for bad in (0, 4000):
        assert (await api.http.get("/v1/me/audit", params={"days": bad}, headers=h)).status_code == 422

    assert (await api.http.delete(f"/v1/documents/{doc}", headers=h)).status_code == 204
    items = await _audit(api, h, category="documents")
    assert [e["action"] for e in items] == ["document_deleted", "document_uploaded"]
    assert {e["document"] for e in items} == {None}  # o documento sumiu; o nome some junto


async def test_outra_pessoa_nao_ve_o_nome_do_pdf(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    a = api.bearer(await api.login_ok(await api.make_user()))
    b = api.bearer(await api.login_ok(await api.make_user()))
    await _stored(api, a, _pdf(), name="so-da-a.pdf")
    assert [e for e in await _audit(api, b, category="documents")] == []


def test_todo_evento_gravado_tem_grupo() -> None:
    """Um evento novo sem grupo só apareceria em "Todos": este teste obriga a escolher o grupo dele."""
    recorded = set()
    for path in SRC.rglob("*.py"):
        recorded |= set(re.findall(r'action="([a-z_]+)"', path.read_text(encoding="utf-8")))
        recorded |= set(re.findall(r'action=\(?\s*"([a-z_]+)"', path.read_text(encoding="utf-8")))
    recorded |= {"health_data_purged"}  # gravado pela função do banco (migração 0015)
    grouped = set().union(*audit.CATEGORIES.values())
    assert recorded - ANONYMOUS - grouped == set()
    assert audit.category_of("login") == "access" and audit.category_of("qualquer") is None
