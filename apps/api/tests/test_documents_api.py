"""Envio de PDFs pela API (Fase 2, PR 3): registro, URL pré-assinada, conclusão, limites, duplicidade e exclusão.

Banco, Redis e armazenamento reais (SeaweedFS); só a fila do worker é falsa, para conferir o que foi publicado.
"""

import hashlib
import os
import uuid
from collections.abc import Callable
from datetime import datetime

import httpx2
import pytest
from conftest import Api

from health_body_api.config import Settings
from health_body_api.storage import ObjectStore

pytestmark = pytest.mark.db


def _pdf(seed: str = "") -> bytes:
    return b"%PDF-1.7\n" + f"laudo sintetico {seed} {uuid.uuid4()}\n".encode() * 30


async def _start(api: Api, h: dict[str, str], data: bytes, name: str = "laudo.pdf") -> httpx2.Response:
    return await api.http.post(
        "/v1/documents",
        json={"filename": name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
        headers=h,
    )


async def _put(created: dict[str, object], data: bytes) -> int:
    upload = created["upload"]
    assert isinstance(upload, dict)
    async with httpx2.AsyncClient() as http:
        return (await http.put(upload["url"], content=data, headers=upload["headers"])).status_code


async def _user(api: Api) -> dict[str, str]:
    return api.bearer(await api.login_ok(await api.make_user()))


async def _upload(api: Api, h: dict[str, str], data: bytes, name: str = "laudo.pdf") -> str:
    r = await _start(api, h, data, name)
    assert r.status_code == 201, r.text
    assert await _put(r.json(), data) == 200
    doc_id = str(r.json()["document"]["id"])
    done = await api.http.post(f"/v1/documents/{doc_id}/complete", headers=h)
    assert done.status_code == 200, done.text
    return doc_id


async def test_envio_completo_vai_direto_ao_armazenamento_e_entra_na_fila(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    data = _pdf()
    r = await _start(api, h, data, name="C:\\Users\\marina\\Exames\\hemograma março.pdf")
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    doc = body["document"]
    assert doc["status"] == "pending" and doc["filename"] == "hemograma março.pdf" and doc["size_bytes"] == len(data)
    up = body["upload"]
    assert up["method"] == "PUT" and up["expires_in"] == 300 and up["headers"]["Content-Type"] == "application/pdf"
    assert "hemograma" not in up["url"]  # a chave do objeto só tem ids
    assert await _put(body, data) == 200

    done = await api.http.post(f"/v1/documents/{doc['id']}/complete", headers=h)
    assert done.status_code == 200 and done.json()["status"] == "uploaded" and done.json()["uploaded_at"]
    user_id = await api.user_id((await api.http.get("/v1/me", headers=h)).json()["email"])
    assert api.queue.sent == [(user_id, uuid.UUID(doc["id"]))]  # type: ignore[attr-defined]
    # Repetir não enfileira de novo.
    again = await api.http.post(f"/v1/documents/{doc['id']}/complete", headers=h)
    assert again.status_code == 200 and len(api.queue.sent) == 1  # type: ignore[attr-defined]

    # O nome fica cifrado no banco; a chave da pessoa nasceu no primeiro envio; os eventos contam a história.
    rows = await api.admin_exec(
        "SELECT filename_enc, sha256 FROM documents WHERE id = :d", user_id, d=uuid.UUID(doc["id"])
    )
    assert b"hemograma" not in rows[0][0] and rows[0][1] == hashlib.sha256(data).digest()  # type: ignore[index]
    assert await api.admin_exec("SELECT count(*) FROM user_keys WHERE user_id = :u", user_id, u=user_id) == [(1,)]
    events = await api.admin_exec(
        "SELECT stage, status FROM processing_events WHERE document_id = :d ORDER BY id",
        user_id,
        d=uuid.UUID(doc["id"]),
    )
    assert [tuple(e) for e in events] == [("upload", "started"), ("upload", "done")]  # type: ignore[arg-type]


async def test_concluir_sem_o_arquivo_e_recusado_e_o_envio_continua_aberto(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    data = _pdf()
    r = await _start(api, h, data)
    doc_id = r.json()["document"]["id"]
    missing = await api.http.post(f"/v1/documents/{doc_id}/complete", headers=h)
    assert missing.status_code == 409 and missing.json()["code"] == "upload_missing"
    assert api.queue.sent == []  # type: ignore[attr-defined]
    assert await _put(r.json(), data) == 200
    assert (await api.http.post(f"/v1/documents/{doc_id}/complete", headers=h)).json()["status"] == "uploaded"


async def test_fila_fora_do_ar_nao_derruba_o_envio(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    api.queue.fail = True  # type: ignore[attr-defined]
    h = await _user(api)
    doc_id = await _upload(api, h, _pdf())
    assert (await api.http.get(f"/v1/documents/{doc_id}", headers=h)).json()["status"] == "uploaded"


async def test_sem_consentimento_de_dados_de_saude_nao_envia(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    assert (await api.http.delete("/v1/me/consents/health_data", headers=h)).status_code == 200
    r = await _start(api, h, _pdf())
    assert r.status_code == 403 and r.json()["code"] == "consent_required"


async def test_arquivo_grande_demais_e_recusado_antes_de_assinar(doc_api: Callable[..., Api]) -> None:
    api = doc_api(max_upload_bytes=1000)
    h = await _user(api)
    r = await api.http.post(
        "/v1/documents", json={"filename": "grande.pdf", "size_bytes": 1001, "sha256": "ab" * 32}, headers=h
    )
    assert r.status_code == 422 and r.json()["errors"] == [{"field": "size_bytes", "code": "too_large"}]
    assert r.json()["max_bytes"] == 1000


@pytest.mark.parametrize(
    "body",
    [
        {"filename": "a.pdf", "size_bytes": 10, "sha256": "xyz"},
        {"filename": "a.pdf", "size_bytes": 0, "sha256": "ab" * 32},
        {"filename": "", "size_bytes": 10, "sha256": "ab" * 32},
        {"filename": "nome\u0000com-controle.pdf", "size_bytes": 10, "sha256": "ab" * 32},
        {"filename": "a.pdf", "size_bytes": 10, "sha256": "ab" * 32, "extra": 1},
    ],
)
async def test_pedido_mal_formado_e_recusado(doc_api: Callable[..., Api], body: dict[str, object]) -> None:
    api = doc_api()
    h = await _user(api)
    r = await api.http.post("/v1/documents", json=body, headers=h)
    assert r.status_code == 422
    assert "com-controle" not in r.text  # erros nunca ecoam o valor enviado


async def test_mesmo_arquivo_duas_vezes_aponta_o_documento_existente(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    data = _pdf()
    doc_id = await _upload(api, h, data)
    dup = await _start(api, h, data, name="outro-nome.pdf")
    assert dup.status_code == 409 and dup.json()["code"] == "duplicate"
    assert dup.json()["document_id"] == doc_id and dup.json()["created_at"]
    # Outra pessoa com o mesmo arquivo: permitido (nunca se compara entre pessoas).
    other = await _user(api)
    assert (await _start(api, other, data)).status_code == 201
    # Depois de excluir, pode enviar de novo.
    assert (await api.http.delete(f"/v1/documents/{doc_id}", headers=h)).status_code == 204
    assert (await _start(api, h, data)).status_code == 201


async def test_limite_de_envios_abertos_de_documentos_e_de_espaco(doc_api: Callable[..., Api]) -> None:
    api = doc_api(max_pending_uploads=2)
    h = await _user(api)
    assert (await _start(api, h, _pdf("1"))).status_code == 201
    assert (await _start(api, h, _pdf("2"))).status_code == 201
    r = await _start(api, h, _pdf("3"))
    assert r.status_code == 409 and r.json()["code"] == "too_many_pending"

    api = doc_api(max_documents=1)
    h = await _user(api)
    await _upload(api, h, _pdf("a"))
    r = await _start(api, h, _pdf("b"))
    assert r.status_code == 409 and r.json()["code"] == "quota_exceeded"

    data = _pdf("c")
    api = doc_api(max_storage_bytes=len(data) * 2 - 1)
    h = await _user(api)
    await _upload(api, h, data)
    r = await _start(api, h, _pdf("d"))
    assert r.status_code == 409 and r.json()["code"] == "quota_exceeded"


async def test_limite_de_envios_por_hora(doc_api: Callable[..., Api]) -> None:
    api = doc_api(uploads_per_hour=2)
    h = await _user(api)
    for i in range(2):
        assert (await _start(api, h, _pdf(str(i)))).status_code == 201
    r = await _start(api, h, _pdf("x"))
    assert r.status_code == 429 and r.json()["code"] == "upload_rate_limited" and int(r.headers["retry-after"]) > 0


async def test_outra_pessoa_nao_ve_nem_mexe_no_documento(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    a, b = await _user(api), await _user(api)
    doc_id = await _upload(api, a, _pdf())
    for method, path in (
        ("GET", f"/v1/documents/{doc_id}"),
        ("POST", f"/v1/documents/{doc_id}/complete"),
        ("DELETE", f"/v1/documents/{doc_id}"),
    ):
        r = await api.http.request(method, path, headers=b)
        assert r.status_code == 404, (method, r.text)
    assert (await api.http.get("/v1/documents", headers=b)).json()["documents"] == []
    assert (await api.http.get(f"/v1/documents/{doc_id}", headers=a)).status_code == 200
    assert (await api.http.get(f"/v1/documents/{uuid.uuid4()}", headers=a)).status_code == 404


async def test_lista_do_mais_novo_ao_mais_antigo_em_paginas(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    ids = [(await _start(api, h, _pdf(str(i)), name=f"laudo-{i}.pdf")).json()["document"]["id"] for i in range(3)]
    first = (await api.http.get("/v1/documents?limit=2", headers=h)).json()
    assert [d["id"] for d in first["documents"]] == [ids[2], ids[1]] and first["next_before"]
    rest = (await api.http.get("/v1/documents", params={"limit": 2, "before": first["next_before"]}, headers=h)).json()
    assert [d["id"] for d in rest["documents"]] == [ids[0]] and rest["next_before"] is None
    assert [d["filename"] for d in rest["documents"]] == ["laudo-0.pdf"]


async def test_excluir_apaga_objetos_linhas_e_registra_sem_o_nome(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    store: ObjectStore = api.store  # type: ignore[attr-defined]
    h = await _user(api)
    email = (await api.http.get("/v1/me", headers=h)).json()["email"]
    user_id = await api.user_id(email)
    doc_id = await _upload(api, h, _pdf(), name="segredo-medico.pdf")
    doc = uuid.UUID(doc_id)
    # Simula o worker já ter guardado o arquivo cifrado.
    stored_key = f"{user_id}/{doc}"
    await store.write(store.documents, stored_key, b"cifrado")
    await api.admin_exec(
        "UPDATE documents SET status = 'stored', storage_key = :k, stored_at = now() WHERE id = :d",
        user_id,
        k=stored_key,
        d=doc,
    )
    assert (await api.http.delete(f"/v1/documents/{doc_id}", headers=h)).status_code == 204
    assert await store.size_of(store.quarantine, stored_key) is None
    assert await store.size_of(store.documents, stored_key) is None
    assert await api.admin_exec("SELECT count(*) FROM documents WHERE id = :d", user_id, d=doc) == [(0,)]
    assert await api.admin_exec("SELECT count(*) FROM processing_events WHERE document_id = :d", user_id, d=doc) == [
        (0,)
    ]
    audit = (await api.http.get("/v1/me/audit", headers=h)).json()["items"]
    assert audit[0]["action"] == "document_deleted" and "segredo" not in str(audit)
    assert (await api.http.delete(f"/v1/documents/{doc_id}", headers=h)).status_code == 404


async def test_sem_login_nada_funciona(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    assert (await api.http.get("/v1/documents")).status_code == 401
    assert (await api.http.post("/v1/documents", json={})).status_code == 401


async def test_sem_armazenamento_ou_chave_responde_503(make_api: Callable[..., Api]) -> None:
    api = make_api()
    h = await _user(api)
    r = await api.http.post(
        "/v1/documents", json={"filename": "a.pdf", "size_bytes": 10, "sha256": "ab" * 32}, headers=h
    )
    assert r.status_code == 503


async def test_dois_envios_simultaneos_do_mesmo_arquivo_criam_um_so(doc_api: Callable[..., Api]) -> None:
    import asyncio

    api = doc_api()
    h = await _user(api)
    data = _pdf()
    results = await asyncio.gather(*(_start(api, h, data) for _ in range(4)))
    codes = sorted(r.status_code for r in results)
    assert codes.count(201) == 1 and codes.count(409) == 3
    assert {r.json()["code"] for r in results if r.status_code == 409} == {"duplicate"}


async def test_fila_celery_publica_so_os_ids_pelo_nome_da_tarefa(monkeypatch: pytest.MonkeyPatch) -> None:
    from health_body_api.queue import CeleryQueue

    queue = CeleryQueue(Settings(_env_file=None), "redis://127.0.0.1:1/0")
    sent: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(queue._app, "send_task", lambda name, args, **kw: sent.append((name, args, kw)))
    u, d = uuid.uuid4(), uuid.uuid4()
    await queue.enqueue_document(u, d)
    await queue.enqueue_read(u, d)
    await queue.enqueue_analysis(u, "correction")
    assert sent[:2] == [
        ("health_body.process_document", [str(u), str(d)], {}),
        ("health_body.read_document", [str(u), str(d)], {}),
    ]
    name, args, kw = sent[2]
    # Fase 4: só o id, o gatilho e a hora do pedido; com o atraso que junta mudanças seguidas.
    assert (name, args[:2], kw) == ("health_body.analyze_person", [str(u), "correction"], {"countdown": 10})
    assert datetime.fromisoformat(args[2]).tzinfo is not None


# --- ver, baixar e uso do espaço (PR 5) ---


async def _stored(api: Api, h: dict[str, str], data: bytes, name: str = "hemograma março.pdf") -> uuid.UUID:
    """Documento enviado e já guardado cifrado, como o worker deixaria."""
    from health_body_api.security.keys import KeyRing, encrypt_document, user_dek
    from health_body_api.storage import document_key

    doc = uuid.UUID(await _upload(api, h, data, name))
    user_id = await api.user_id((await api.http.get("/v1/me", headers=h)).json()["email"])
    ring: KeyRing = api.app.state.keyring
    async with api.db.session(user_id) as s:
        dek = await user_dek(s, ring, user_id, create=False)
    assert dek is not None
    store: ObjectStore = api.store  # type: ignore[attr-defined]
    key = document_key(user_id, doc)
    await store.write(store.documents, key, encrypt_document(dek, doc, data))
    await api.admin_exec(
        "UPDATE documents SET status = 'stored', storage_key = :k, stored_at = now(), page_count = 1 WHERE id = :d",
        user_id,
        k=key,
        d=doc,
    )
    return doc


async def test_link_de_uso_unico_abre_o_pdf_decifrado(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    data = _pdf()
    doc = await _stored(api, h, data)
    link = await api.http.post(f"/v1/documents/{doc}/link", json={}, headers=h)
    assert link.status_code == 200 and link.json()["expires_in"] == 60
    url = link.json()["url"]
    assert url.startswith(f"/api/v1/documents/{doc}/content?t=")
    path = url.removeprefix("/api")

    api.http.headers.pop("Authorization", None)
    r = await api.http.get(path)  # sem token de acesso: o link basta
    assert r.status_code == 200 and r.content == data
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith('inline; filename="hemograma mar_o.pdf"')
    assert "filename*=UTF-8''hemograma%20mar%C3%A7o.pdf" in r.headers["content-disposition"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store, private"
    assert r.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert "sandbox" not in r.headers["content-security-policy"]  # bloquearia o visualizador do Chrome

    again = await api.http.get(path)  # uma vez só
    assert again.status_code == 404 and again.json()["code"] == "invalid_link"
    actions = [e["action"] for e in (await api.http.get("/v1/me/audit", headers=h)).json()["items"]]
    assert "document_viewed" in actions


async def test_link_para_baixar_e_auditado_como_download(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    doc = await _stored(api, h, _pdf(), name="laudo.pdf")
    url = (await api.http.post(f"/v1/documents/{doc}/link", json={"disposition": "attachment"}, headers=h)).json()[
        "url"
    ]
    r = await api.http.get(url.removeprefix("/api"))
    assert r.headers["content-disposition"].startswith('attachment; filename="laudo.pdf"')
    actions = [e["action"] for e in (await api.http.get("/v1/me/audit", headers=h)).json()["items"]]
    assert actions[0] == "document_downloaded"


async def test_link_nao_serve_para_outro_documento_nem_depois_de_expirar(doc_api: Callable[..., Api]) -> None:
    import asyncio

    api = doc_api(download_link_ttl_seconds=1)
    api.app.state.tickets.ttl = 1
    h = await _user(api)
    doc = await _stored(api, h, _pdf("a"))
    other = await _stored(api, h, _pdf("b"), name="outro.pdf")
    url = (await api.http.post(f"/v1/documents/{doc}/link", json={}, headers=h)).json()["url"]
    secret = url.split("?t=", 1)[1]
    assert (await api.http.get(f"/v1/documents/{other}/content", params={"t": secret})).status_code == 404
    # O link foi gasto na tentativa errada; um novo expira em 1 s.
    url = (await api.http.post(f"/v1/documents/{doc}/link", json={}, headers=h)).json()["url"]
    await asyncio.sleep(1.5)
    assert (await api.http.get(url.removeprefix("/api"))).status_code == 404
    for bad in ("curto", "x" * 150):
        assert (await api.http.get(f"/v1/documents/{doc}/content", params={"t": bad})).status_code in (404, 422)


async def test_link_so_para_documento_guardado_e_do_dono(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    a, b = await _user(api), await _user(api)
    pending = (await _start(api, a, _pdf())).json()["document"]["id"]
    r = await api.http.post(f"/v1/documents/{pending}/link", json={}, headers=a)
    assert r.status_code == 409 and r.json()["code"] == "not_stored"
    doc = await _stored(api, a, _pdf("guardado"))
    assert (await api.http.post(f"/v1/documents/{doc}/link", json={}, headers=b)).status_code == 404
    assert (await api.http.post(f"/v1/documents/{doc}/link", json={"disposition": "x"}, headers=a)).status_code == 422
    assert (await api.http.post(f"/v1/documents/{doc}/link", json={})).status_code == 401


async def test_arquivo_adulterado_nao_e_entregue(doc_api: Callable[..., Api]) -> None:
    from health_body_api.storage import document_key

    api = doc_api()
    h = await _user(api)
    doc = await _stored(api, h, _pdf())
    user_id = await api.user_id((await api.http.get("/v1/me", headers=h)).json()["email"])
    store: ObjectStore = api.store  # type: ignore[attr-defined]
    await store.write(store.documents, document_key(user_id, doc), b"\x01" + os.urandom(64))
    url = (await api.http.post(f"/v1/documents/{doc}/link", json={}, headers=h)).json()["url"]
    r = await api.http.get(url.removeprefix("/api"))
    assert r.status_code == 500 and "%PDF" not in r.text


async def test_uso_do_espaco(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    empty = (await api.http.get("/v1/documents/usage", headers=h)).json()
    assert empty == {
        "documents": 0,
        "bytes": 0,
        "pending": 0,
        "max_documents": 500,
        "max_bytes": 2 * 1024**3,
        "max_pending": 20,
        "max_upload_bytes": 20 * 1024 * 1024,
        "max_pages": 100,
    }
    data = _pdf()
    await _upload(api, h, data)
    await _start(api, h, _pdf("aberto"))
    usage = (await api.http.get("/v1/documents/usage", headers=h)).json()
    assert usage["pending"] == 1 and usage["documents"] == 2 and usage["bytes"] >= len(data)


@pytest.mark.parametrize(
    ("name", "ascii_part", "utf8_part"),
    [
        ('laudo "x";.pdf', 'filename="laudo _x__.pdf"', "filename*=UTF-8''laudo%20%22x%22%3B.pdf"),
        (
            "março\r\nSet-Cookie: a=b.pdf",
            'filename="mar_o__Set-Cookie: a=b.pdf"',
            "filename*=UTF-8''mar%C3%A7o%0D%0ASet-Cookie%3A%20a%3Db.pdf",
        ),
        ("..\\..\\etc\\passwd", 'filename=".._.._etc_passwd"', "filename*=UTF-8''..%5C..%5Cetc%5Cpasswd"),
    ],
)
def test_nome_no_content_disposition_nao_injeta_nada(name: str, ascii_part: str, utf8_part: str) -> None:
    """ASVS 5.4.2: aspas, barra invertida, ponto e vírgula e quebras de linha não escapam do cabeçalho."""
    from health_body_api.routers_documents import _content_disposition

    value = _content_disposition("attachment", name)
    assert value.startswith("attachment; ") and ascii_part in value and utf8_part in value
    assert "\r" not in value and "\n" not in value
