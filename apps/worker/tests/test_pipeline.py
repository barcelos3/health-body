"""Pipeline do documento contra banco (papel hb_worker), armazenamento e chaves reais. O antivírus é falso aqui
(o real tem teste próprio em test_clamav.py, e o e2e do fecho da fase usa o real)."""

import uuid
from collections.abc import Callable
from typing import Any

import pdfs
import pytest
from conftest import Person

from health_body_api.config import Settings as ApiSettings
from health_body_api.db import Database
from health_body_api.security.keys import KeyRing, decrypt_document, user_dek
from health_body_api.storage import ObjectStore, document_key
from health_body_worker.clamav import AntivirusUnavailableError, ScanResult
from health_body_worker.inspect_pdf import Verdict, inspect_isolated
from health_body_worker.pipeline import Deps, TransientError, process, sweep

pytestmark = pytest.mark.asyncio


class FakeScanner:
    def __init__(self) -> None:
        self.infected: set[bytes] = set()
        self.down = False
        self.calls = 0

    async def __call__(self, data: bytes) -> ScanResult:
        self.calls += 1
        if self.down:
            raise AntivirusUnavailableError("clamd fora do ar")
        return ScanResult(False, "Eicar-Test-Signature") if data in self.infected else ScanResult(True)


class FakePublisher:
    def __init__(self) -> None:
        self.sent: list[tuple[uuid.UUID, dict[str, Any]]] = []

    async def __call__(self, user: uuid.UUID, messages: list[dict[str, Any]]) -> None:
        self.sent.extend((user, m) for m in messages)


@pytest.fixture
def deps(worker_db: Database, api_settings: ApiSettings) -> Deps:
    async def inspector(data: bytes) -> Verdict:
        return inspect_isolated(data, max_pages=api_settings.max_pdf_pages)

    return Deps(
        db=worker_db,
        store=ObjectStore(api_settings),
        ring=KeyRing.from_settings(api_settings),
        inspect=inspector,
        scan=FakeScanner(),
        api=api_settings,
        publish=FakePublisher(),
    )


async def _plain(deps: Deps, person: Person, doc: uuid.UUID) -> bytes:
    async with deps.db.session(person.id) as s:
        dek = await user_dek(s, deps.ring, person.id, create=False)
    assert dek is not None
    blob = await deps.store.read(deps.store.documents, document_key(person.id, doc), max_bytes=10**8)
    return decrypt_document(dek, doc, blob)


async def test_laudo_valido_e_guardado_cifrado_e_sai_da_quarentena(deps: Deps, make_person: Callable[..., Any]) -> None:
    person: Person = await make_person()
    data = pdfs.laudo()
    doc = await person.add_document(data)
    assert await process(deps, person.id, doc) == "stored"

    row: Any = await person.document(doc)
    assert row.status == "stored" and row.page_count == 1 and row.stored_at and row.reject_reason is None
    assert row.storage_key == document_key(person.id, doc)
    blob = await deps.store.read(deps.store.documents, row.storage_key, max_bytes=10**8)
    assert data[:200] not in blob  # guardado cifrado
    assert await _plain(deps, person, doc) == data
    assert await deps.store.size_of(deps.store.quarantine, row.quarantine_key) is None
    assert await person.events(doc) == [("scan", "started"), ("store", "done")]
    sent = deps.publish.sent  # type: ignore[attr-defined]
    assert [(u, m["stage"], m["status"], m["document_id"]) for u, m in sent] == [
        (person.id, "scan", "started", str(doc)),
        (person.id, "store", "done", str(doc)),
    ]
    assert sent[0][1]["id"] < sent[1][1]["id"] and "laudo" not in str(sent)
    # Rodar de novo (fila entregou duas vezes) não faz nada.
    assert await process(deps, person.id, doc) == "skipped"


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"\x89PNG foto renomeada", "not_pdf"),
        (pdfs.encrypted(), "encrypted"),
        (pdfs.with_javascript(), "active_content"),
        (pdfs.blank_pages(11), "too_many_pages"),
    ],
)
async def test_arquivo_invalido_e_recusado_e_apagado(
    deps: Deps, make_person: Callable[..., Any], data: bytes, reason: str
) -> None:
    person: Person = await make_person()
    doc = await person.add_document(data)
    assert await process(deps, person.id, doc) == "rejected"
    row: Any = await person.document(doc)
    assert (row.status, row.reject_reason, row.storage_key) == ("rejected", reason, None)
    assert await deps.store.size_of(deps.store.quarantine, row.quarantine_key) is None
    assert await deps.store.size_of(deps.store.documents, document_key(person.id, doc)) is None
    assert await person.events(doc) == [("scan", "started"), ("scan", "rejected")]
    assert [m["status"] for _, m in deps.publish.sent] == ["started", "rejected"]  # type: ignore[attr-defined]


async def test_virus_e_recusado_com_o_nome_da_assinatura(deps: Deps, make_person: Callable[..., Any]) -> None:
    person: Person = await make_person()
    data = pdfs.laudo("horizonte-blocos-2026-09-20.pdf")
    deps.scan.infected.add(data)  # type: ignore[attr-defined]
    doc = await person.add_document(data)
    assert await process(deps, person.id, doc) == "rejected"
    assert (await person.document(doc)).reject_reason == "malware"  # type: ignore[attr-defined]
    details = await person.sql(
        "SELECT detail FROM processing_events WHERE document_id = :d AND status = 'rejected'", d=doc
    )
    assert details[0].detail == "Eicar-Test-Signature"  # type: ignore[attr-defined]


async def test_conteudo_diferente_do_declarado_e_recusado(deps: Deps, make_person: Callable[..., Any]) -> None:
    person: Person = await make_person()
    doc = await person.add_document(pdfs.laudo(), declared=b"outro arquivo")
    assert await process(deps, person.id, doc) == "rejected"
    assert (await person.document(doc)).reject_reason == "hash_mismatch"  # type: ignore[attr-defined]
    assert deps.scan.calls == 0  # type: ignore[attr-defined]


async def test_antivirus_fora_do_ar_deixa_para_depois_sem_guardar(deps: Deps, make_person: Callable[..., Any]) -> None:
    person: Person = await make_person()
    doc = await person.add_document(pdfs.laudo())
    deps.scan.down = True  # type: ignore[attr-defined]
    with pytest.raises(TransientError):
        await process(deps, person.id, doc)
    row: Any = await person.document(doc)
    assert row.status == "scanning" and row.storage_key is None
    assert await deps.store.size_of(deps.store.quarantine, row.quarantine_key) is not None
    deps.scan.down = False  # type: ignore[attr-defined]
    assert await process(deps, person.id, doc) == "stored"  # a nova tentativa termina o trabalho


async def test_consentimento_revogado_para_tudo(deps: Deps, make_person: Callable[..., Any]) -> None:
    person: Person = await make_person(consent=False)
    doc = await person.add_document(pdfs.laudo())
    assert await process(deps, person.id, doc) == "consent_revoked"
    assert (await person.document(doc)).status == "uploaded"  # type: ignore[attr-defined]
    assert deps.scan.calls == 0  # type: ignore[attr-defined]


async def test_documento_excluido_ou_de_outra_pessoa_nao_e_processado(
    deps: Deps, make_person: Callable[..., Any]
) -> None:
    a: Person = await make_person()
    b: Person = await make_person()
    doc = await a.add_document(pdfs.laudo())
    assert await process(deps, b.id, doc) == "gone"  # a RLS esconde o documento de A para a pessoa B
    assert await process(deps, a.id, uuid.uuid4()) == "gone"
    pending = await a.add_document(pdfs.laudo("vida-clara-tabela-2026-03-15.pdf"), status="pending")
    assert await process(deps, a.id, pending) == "skipped"  # ainda não terminou o envio


async def test_excluido_durante_a_verificacao_nao_deixa_arquivo(deps: Deps, make_person: Callable[..., Any]) -> None:
    person: Person = await make_person()
    doc = await person.add_document(pdfs.laudo())
    original = deps.scan

    async def delete_then_scan(data: bytes) -> ScanResult:
        await person.sql("DELETE FROM documents WHERE id = :d", d=doc)
        return await original(data)

    deps.scan = delete_then_scan
    assert await process(deps, person.id, doc) == "gone"
    assert await deps.store.size_of(deps.store.documents, document_key(person.id, doc)) is None
    assert await deps.store.size_of(deps.store.quarantine, f"{person.id}/{doc}") is None


async def test_varredura_expira_envios_abertos_e_acha_os_parados(deps: Deps, make_person: Callable[..., Any]) -> None:
    person: Person = await make_person()
    abandoned = await person.add_document(pdfs.laudo(), status="pending")
    stuck = await person.add_document(pdfs.laudo("vida-clara-tabela-2026-03-15.pdf"))
    fresh = await person.add_document(pdfs.laudo("horizonte-blocos-2025-06-18.pdf"))
    await person.sql(
        "UPDATE documents SET created_at = now() - interval '2 hours', uploaded_at = now() - interval '10 minutes' "
        "WHERE id IN (:a, :s)",
        a=abandoned,
        s=stuck,
    )
    found = await sweep(deps, uploaded_minutes=5, scanning_minutes=30)
    assert (person.id, stuck) in found and (person.id, fresh) not in found
    assert (await person.document(abandoned)).status == "expired"  # type: ignore[attr-defined]
    assert await deps.store.size_of(deps.store.quarantine, f"{person.id}/{abandoned}") is None


async def test_objeto_ausente_ou_grande_demais_e_recusado(deps: Deps, make_person: Callable[..., Any]) -> None:
    person: Person = await make_person()
    gone = await person.add_document(pdfs.laudo())
    await deps.store.delete(deps.store.quarantine, f"{person.id}/{gone}")
    assert await process(deps, person.id, gone) == "rejected"
    assert (await person.document(gone)).reject_reason == "corrupted"  # type: ignore[attr-defined]

    big = await person.add_document(pdfs.laudo("vida-clara-tabela-2026-03-15.pdf"))
    deps.api = deps.api.model_copy(update={"max_upload_bytes": 100})
    assert await process(deps, person.id, big) == "rejected"
    assert (await person.document(big)).reject_reason == "too_large"  # type: ignore[attr-defined]


async def test_erro_do_armazenamento_tenta_de_novo_so_quando_e_passageiro(
    deps: Deps, make_person: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from botocore.exceptions import ClientError

    person: Person = await make_person()
    doc = await person.add_document(pdfs.laudo())

    def failing(status: int) -> Callable[..., Any]:
        async def read(*_: object, **__: object) -> bytes:
            raise ClientError({"Error": {"Code": "X"}, "ResponseMetadata": {"HTTPStatusCode": status}}, "GetObject")

        return read

    monkeypatch.setattr(deps.store, "read", failing(503))
    with pytest.raises(TransientError):
        await process(deps, person.id, doc)
    monkeypatch.setattr(deps.store, "read", failing(403))
    with pytest.raises(ClientError):
        await process(deps, person.id, doc)
