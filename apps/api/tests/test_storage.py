"""Armazenamento S3 contra o servidor real (SeaweedFS): o que a URL pré-assinada aceita e recusa, CORS e acesso.

A URL de envio amarra tamanho, tipo e SHA-256 do arquivo e vale por poucos minutos; quem tem a URL não lê nada.
"""

import asyncio
import hashlib
import uuid

import httpx2
import pytest

from health_body_api.config import Settings
from health_body_api.storage import ObjectStore, StorageNotConfiguredError, document_key, quarantine_key

PDF = b"%PDF-1.7\n" + b"conteudo sintetico de teste\n" * 40


@pytest.fixture
async def store(storage_settings: Settings) -> ObjectStore:
    return ObjectStore(storage_settings)


def _key() -> str:
    return quarantine_key(uuid.uuid4(), uuid.uuid4())


async def _put(url: str, body: bytes, headers: dict[str, str]) -> httpx2.Response:
    async with httpx2.AsyncClient() as http:
        return await http.put(url, content=body, headers=headers)


async def test_envio_pela_url_pre_assinada_guarda_o_arquivo(store: ObjectStore) -> None:
    key = _key()
    up = store.presign_upload(key, size=len(PDF), sha256=hashlib.sha256(PDF).digest())
    assert up.expires_in == 300 and up.headers["Content-Type"] == "application/pdf"
    assert "X-Amz-Signature=" in up.url and up.url.startswith(store.settings.s3_public_url or "")
    assert (await _put(up.url, PDF, up.headers)).status_code == 200
    assert await store.size_of(store.quarantine, key) == len(PDF)
    assert await store.read(store.quarantine, key, max_bytes=len(PDF)) == PDF
    await store.delete(store.quarantine, key)
    assert await store.size_of(store.quarantine, key) is None


async def test_conteudo_diferente_do_sha256_declarado_e_recusado(store: ObjectStore) -> None:
    key = _key()
    up = store.presign_upload(key, size=len(PDF), sha256=hashlib.sha256(PDF).digest())
    other = PDF.replace(b"teste", b"troca")
    r = await _put(up.url, other, up.headers)
    assert r.status_code == 400 and "BadDigest" in r.text
    assert await store.size_of(store.quarantine, key) is None


@pytest.mark.parametrize(
    ("change", "body"),
    [
        ({"Content-Type": "text/html"}, PDF),  # tipo diferente do assinado
        ({}, PDF + b"extra"),  # tamanho diferente do assinado
    ],
)
async def test_tipo_ou_tamanho_diferente_do_assinado_e_recusado(
    store: ObjectStore, change: dict[str, str], body: bytes
) -> None:
    key = _key()
    up = store.presign_upload(key, size=len(PDF), sha256=hashlib.sha256(body).digest())
    r = await _put(up.url, body, {**up.headers, **change})
    assert r.status_code == 403 and "SignatureDoesNotMatch" in r.text
    assert await store.size_of(store.quarantine, key) is None


async def test_sem_o_cabecalho_do_sha256_e_recusado(store: ObjectStore) -> None:
    key = _key()
    up = store.presign_upload(key, size=len(PDF), sha256=hashlib.sha256(PDF).digest())
    r = await _put(up.url, PDF, {"Content-Type": "application/pdf"})
    assert r.status_code == 403


async def test_url_expirada_e_recusada(storage_settings: Settings) -> None:
    store = ObjectStore(storage_settings.model_copy(update={"upload_url_ttl_seconds": 1}))
    key = _key()
    up = store.presign_upload(key, size=len(PDF), sha256=hashlib.sha256(PDF).digest())
    await asyncio.sleep(2.1)
    r = await _put(up.url, PDF, up.headers)
    assert r.status_code == 403 and "expired" in r.text
    assert await store.size_of(store.quarantine, key) is None


async def test_a_url_de_envio_nao_serve_para_ler_nem_para_outra_chave(store: ObjectStore) -> None:
    key = _key()
    up = store.presign_upload(key, size=len(PDF), sha256=hashlib.sha256(PDF).digest())
    assert (await _put(up.url, PDF, up.headers)).status_code == 200
    async with httpx2.AsyncClient() as http:
        assert (await http.get(up.url)).status_code == 403
        other = up.url.replace(key, _key())
        assert (await http.put(other, content=PDF, headers=up.headers)).status_code == 403
        # Sem assinatura nada é público: nem a quarentena nem os documentos.
        base = store.settings.s3_public_url
        assert (await http.get(f"{base}/{store.quarantine}/{key}")).status_code == 403
        assert (await http.get(f"{base}/{store.documents}/")).status_code == 403
    await store.delete(store.quarantine, key)


async def test_cors_libera_so_a_origem_da_web_e_so_o_put(store: ObjectStore) -> None:
    url = f"{store.settings.s3_public_url}/{store.quarantine}/{_key()}"
    async with httpx2.AsyncClient() as http:
        ok = await http.options(
            url,
            headers={
                "Origin": store.settings.web_base_url,
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": "content-type,x-amz-checksum-sha256",
            },
        )
        assert ok.status_code == 200
        assert ok.headers["access-control-allow-origin"] == store.settings.web_base_url
        assert ok.headers["access-control-allow-methods"] == "PUT"
        other_origin = await http.options(
            url, headers={"Origin": "https://outro-site.example", "Access-Control-Request-Method": "PUT"}
        )
        assert "access-control-allow-origin" not in other_origin.headers
        docs = await http.options(
            f"{store.settings.s3_public_url}/{store.documents}/x",
            headers={"Origin": store.settings.web_base_url, "Access-Control-Request-Method": "GET"},
        )
        assert "access-control-allow-origin" not in docs.headers


async def test_leitura_recusa_objeto_maior_que_o_limite(store: ObjectStore) -> None:
    key = document_key(uuid.uuid4(), uuid.uuid4())
    await store.write(store.documents, key, b"x" * 100)
    with pytest.raises(ValueError, match="limite"):
        await store.read(store.documents, key, max_bytes=99)
    assert await store.read(store.documents, key, max_bytes=100) == b"x" * 100
    await store.delete(store.documents, key)
    await store.delete(store.documents, key)  # apagar de novo não é erro


async def test_ler_objeto_que_nao_existe_e_erro_e_tamanho_e_none(store: ObjectStore) -> None:
    from botocore.exceptions import ClientError

    assert await store.size_of(store.documents, "nao/existe") is None
    with pytest.raises(ClientError):
        await store.read(store.documents, "nao/existe", max_bytes=10)


def test_sem_configuracao_nao_cria_o_cliente() -> None:
    with pytest.raises(StorageNotConfiguredError):
        ObjectStore(Settings(_env_file=None))
    with pytest.raises(StorageNotConfiguredError):
        ObjectStore(Settings(_env_file=None, s3_endpoint_url="http://127.0.0.1:1"))


def test_as_chaves_usam_so_ids() -> None:
    u, d = uuid.uuid4(), uuid.uuid4()
    assert quarantine_key(u, d) == document_key(u, d) == f"{u}/{d}"
