"""Exportação dos dados pela API (Fase 6, PR 2, D1): pedido com a senha, um por hora, link de uso único e download.

Banco, Redis e armazenamento reais (SeaweedFS); a fila do worker é falsa. A exportação "pronta" é gravada aqui como o
worker deixaria: o ZIP cifrado com a chave da pessoa no bucket das exportações.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from conftest import PASSWORD, Api

from health_body_api.config import Settings
from health_body_api.security.keys import KeyRing, encrypt_document, user_dek
from health_body_api.storage import ObjectStore, export_key

pytestmark = pytest.mark.db

ZIP = b"PK\x03\x04 zip sintetico da exportacao"


async def _user(api: Api) -> tuple[dict[str, str], uuid.UUID]:
    email = await api.make_user()
    h = api.bearer(await api.login_ok(email))
    return h, await api.user_id(email)


async def _request(api: Api, h: dict[str, str], password: str = PASSWORD) -> dict[str, object]:
    r = await api.http.post("/v1/me/exports", json={"password": password}, headers=h)
    assert r.status_code == 202, r.text
    return dict(r.json())


async def _ready(api: Api, user: uuid.UUID, export_id: str) -> None:
    """Como o worker deixa: ZIP cifrado com a chave da pessoa (o id da exportação no AAD) e a linha pronta."""
    ring: KeyRing = api.app.state.keyring
    async with api.db.session(user) as s:
        dek = await user_dek(s, ring, user, create=False)
    assert dek is not None
    store: ObjectStore = api.store  # type: ignore[attr-defined]
    key = export_key(user, export_id)
    await store.write(store.exports, key, encrypt_document(dek, uuid.UUID(export_id), ZIP))
    await api.admin_exec(
        "UPDATE exports SET status = 'ready', object_key = :k, size_bytes = :n, documents = 0, started_at = now(), "
        "ready_at = now(), expires_at = now() + interval '24 hours' WHERE id = :e",
        user,
        k=key,
        n=len(ZIP),
        e=uuid.UUID(export_id),
    )


async def _actions(api: Api, h: dict[str, str]) -> list[str]:
    return [e["action"] for e in (await api.http.get("/v1/me/audit", headers=h)).json()["items"]]


async def test_pedido_com_a_senha_entra_na_fila_e_aparece_na_lista(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h, user = await _user(api)
    created = await _request(api, h)
    assert created["status"] == "pending" and created["expires_at"] is None
    assert api.queue.exports == [(user, uuid.UUID(str(created["id"])))]  # type: ignore[attr-defined]
    # Quem nunca enviou um PDF ganha a chave agora: o ZIP é cifrado com ela.
    assert await api.admin_exec("SELECT 1 FROM user_keys WHERE user_id = :u", user, u=user)
    listed = (await api.http.get("/v1/me/exports", headers=h)).json()
    assert [e["id"] for e in listed["items"]] == [created["id"]]
    assert listed["next_allowed_at"] is not None
    assert "export_requested" in await _actions(api, h)


async def test_um_em_andamento_e_um_por_hora(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h, user = await _user(api)
    first = await _request(api, h)
    again = await api.http.post("/v1/me/exports", json={"password": PASSWORD}, headers=h)
    assert again.status_code == 409 and again.json()["code"] == "export_in_progress"
    await api.admin_exec(
        "UPDATE exports SET status = 'failed', fail_reason = 'timeout' WHERE id = :e",
        user,
        e=uuid.UUID(str(first["id"])),
    )
    soon = await api.http.post("/v1/me/exports", json={"password": PASSWORD}, headers=h)
    assert soon.status_code == 429 and soon.json()["code"] == "export_rate_limited"
    assert 3500 <= int(soon.headers["Retry-After"]) <= 3600
    # Passada a hora, pode de novo.
    await api.admin_exec("UPDATE exports SET created_at = now() - interval '61 minutes'", user)
    assert (await api.http.get("/v1/me/exports", headers=h)).json()["next_allowed_at"] is None
    await _request(api, h)


async def test_senha_errada_nao_pede_e_conta_no_limite(doc_api: Callable[..., Api]) -> None:
    api = doc_api(reauth_attempts_limit=2)
    h, _ = await _user(api)
    for _ in range(2):
        r = await api.http.post("/v1/me/exports", json={"password": "errada-errada-errada"}, headers=h)
        assert r.status_code == 400 and r.json()["code"] == "invalid_current_password"
    locked = await api.http.post("/v1/me/exports", json={"password": PASSWORD}, headers=h)
    assert locked.status_code == 429 and locked.json()["code"] == "reauth_locked"
    assert (await api.http.get("/v1/me/exports", headers=h)).json()["items"] == []
    assert api.queue.exports == []  # type: ignore[attr-defined]
    assert (await api.http.post("/v1/me/exports", json={}, headers=h)).status_code == 422
    assert (await api.http.post("/v1/me/exports", json={"password": PASSWORD})).status_code == 401


async def test_link_de_uso_unico_entrega_o_zip_decifrado_e_audita(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h, user = await _user(api)
    export_id = str((await _request(api, h))["id"])
    early = await api.http.post(f"/v1/me/exports/{export_id}/link", headers=h)
    assert early.status_code == 409 and early.json()["code"] == "export_not_ready"
    await _ready(api, user, export_id)

    link = await api.http.post(f"/v1/me/exports/{export_id}/link", headers=h)
    assert link.status_code == 200 and link.json()["expires_in"] == 60
    url = link.json()["url"]
    assert url.startswith(f"/api/v1/me/exports/{export_id}/content?t=")
    api.http.headers.pop("Authorization", None)
    r = await api.http.get(url.removeprefix("/api"))  # sem token de acesso: o link basta
    assert r.status_code == 200 and r.content == ZIP
    assert r.headers["content-type"] == "application/zip"
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    assert r.headers["content-disposition"].startswith(f'attachment; filename="health-body-dados-{today}.zip"')
    assert r.headers["cache-control"] == "no-store, private"
    assert r.headers["x-content-type-options"] == "nosniff"
    again = await api.http.get(url.removeprefix("/api"))
    assert again.status_code == 404 and again.json()["code"] == "invalid_link"

    listed = (await api.http.get("/v1/me/exports", headers=h)).json()["items"][0]
    assert listed["status"] == "ready" and listed["downloaded_at"] is not None and listed["size_bytes"] == len(ZIP)
    assert (await _actions(api, h))[0] == "export_downloaded"


async def test_vencida_aparece_expirada_e_nao_tem_link(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h, user = await _user(api)
    export_id = str((await _request(api, h))["id"])
    await _ready(api, user, export_id)
    url = (await api.http.post(f"/v1/me/exports/{export_id}/link", headers=h)).json()["url"]
    # Vence antes de a varredura passar: a lista já mostra expirada e o link pedido antes não entrega.
    await api.admin_exec("UPDATE exports SET expires_at = now() - interval '1 minute'", user)
    assert (await api.http.get("/v1/me/exports", headers=h)).json()["items"][0]["status"] == "expired"
    gone = await api.http.post(f"/v1/me/exports/{export_id}/link", headers=h)
    assert gone.status_code == 410 and gone.json()["code"] == "export_expired"
    assert (await api.http.get(url.removeprefix("/api"))).status_code == 404


async def test_outra_pessoa_nao_ve_nem_baixa_e_link_de_pdf_nao_serve(doc_api: Callable[..., Api]) -> None:
    from health_body_api.downloads import Ticket

    api = doc_api()
    a, user_a = await _user(api)
    b, _ = await _user(api)
    export_id = str((await _request(api, a))["id"])
    await _ready(api, user_a, export_id)
    assert (await api.http.get("/v1/me/exports", headers=b)).json()["items"] == []
    assert (await api.http.post(f"/v1/me/exports/{export_id}/link", headers=b)).status_code == 404
    assert (await api.http.post(f"/v1/me/exports/{uuid.uuid4()}/link", headers=a)).status_code == 404
    # Um link de documento com o mesmo id não abre a exportação (o tipo vai junto no link).
    secret = await api.app.state.tickets.issue(Ticket(user_a, uuid.UUID(export_id), "attachment"))
    r = await api.http.get(f"/v1/me/exports/{export_id}/content", params={"t": secret})
    assert r.status_code == 404 and r.json()["code"] == "invalid_link"
    secret = await api.app.state.tickets.issue(Ticket(user_a, uuid.UUID(export_id), "attachment", kind="export"))
    assert (await api.http.get(f"/v1/documents/{export_id}/content", params={"t": secret})).status_code == 404


async def test_fila_fora_do_ar_nao_desfaz_o_pedido(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    api.queue.fail = True  # type: ignore[attr-defined]
    h, _ = await _user(api)
    created = await _request(api, h)
    assert (await api.http.get("/v1/me/exports", headers=h)).json()["items"][0]["id"] == created["id"]


async def test_fila_celery_publica_so_os_ids_da_exportacao(monkeypatch: pytest.MonkeyPatch) -> None:
    from health_body_api.queue import CeleryQueue

    queue = CeleryQueue(Settings(_env_file=None), "redis://127.0.0.1:1/0")
    sent: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(queue._app, "send_task", lambda name, args, **kw: sent.append((name, args)))
    u, e = uuid.uuid4(), uuid.uuid4()
    await queue.enqueue_export(u, e)
    assert sent == [("health_body.build_export", [str(u), str(e)])]
