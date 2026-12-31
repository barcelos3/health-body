"""Exportação dos dados no worker (Fase 6, PR 2, D1): o ZIP com o JSON, os PDFs e o LEIA-ME.

Banco real com o papel hb_worker e a pessoa declarada, e o SeaweedFS. A série sintética de 5 coletas entra pelo banco
e passa pela análise, como em `test_analysis_run.py`; o ZIP tem de validar contra `export.schema.json`, ter todos os
documentos e resultados dela e nada de outra pessoa.
"""

import io
import json
import os
import uuid
import zipfile
from collections.abc import Callable
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pytest
from conftest import Person
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import text
from test_analysis_run import CATALOG, RULES, Events, _load_series

from health_body_api.config import Settings as ApiSettings
from health_body_api.db import Database
from health_body_api.security.crypto import ColumnCipher
from health_body_api.security.keys import KeyRing, decrypt_document, encrypt_document, user_dek
from health_body_api.storage import ObjectStore, document_key, export_key
from health_body_worker.analysis.run import AnalysisDeps, analyze
from health_body_worker.exporting import ExportDeps, build_export, safe_name, sweep_exports
from health_body_worker.pipeline import Deps

SCHEMA = json.loads(
    (Path(__file__).resolve().parents[3] / "packages" / "contracts" / "export.schema.json").read_text(encoding="utf-8")
)
PDF = b"%PDF-1.7\nlaudo sintetico da exportacao\n" * 20


class _Unused:
    async def __call__(self, *_: Any, **__: Any) -> Any:  # pragma: no cover - a exportação não usa
        raise AssertionError("não deveria ser chamado")


class Mails:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def __call__(self, message: EmailMessage) -> None:
        self.sent.append(message)


def _deps(worker_db: Database, api: ApiSettings, cipher: ColumnCipher, mails: Mails) -> ExportDeps:
    base = Deps(
        db=worker_db,
        store=ObjectStore(api),
        ring=KeyRing.from_settings(api),
        inspect=_Unused(),
        scan=_Unused(),
        api=api,
        publish=_Unused(),
    )
    return ExportDeps(base=base, cipher=cipher, send_mail=mails)


@pytest.fixture
def cipher() -> ColumnCipher:
    return ColumnCipher(os.urandom(32))


async def _dek(db: Database, ring: KeyRing, user: uuid.UUID) -> bytes:
    async with db.session(user) as s:
        dek = await user_dek(s, ring, user, create=False)
    assert dek is not None
    return dek


async def _stored_pdf(
    person: Person, db: Database, cipher: ColumnCipher, name: str, *, write: bool = True
) -> uuid.UUID:
    """Documento guardado como o worker deixa: o PDF cifrado com a chave da pessoa e o nome cifrado na coluna."""
    import hashlib

    doc = uuid.uuid4()
    key = document_key(person.id, doc)
    if write:
        dek = await _dek(db, person.ring, person.id)
        await person.store.write(person.store.documents, key, encrypt_document(dek, doc, PDF))
    await person.sql(
        "INSERT INTO documents (id, user_id, filename_enc, size_bytes, sha256, status, quarantine_key, storage_key, "
        "uploaded_at, stored_at, page_count) VALUES (:d, :u, :f, :n, :h, 'stored', :q, :k, now(), now(), 1)",
        d=doc,
        u=person.id,
        f=cipher.encrypt(name.encode(), person.id),
        n=len(PDF),
        h=hashlib.sha256(PDF + doc.bytes).digest(),
        q=f"{person.id}/{doc}",
        k=key,
    )
    return doc


async def _pending(person: Person) -> uuid.UUID:
    rows = await person.sql("INSERT INTO exports (user_id) VALUES (:u) RETURNING id", u=person.id)
    return uuid.UUID(str(rows[0].id))  # type: ignore[attr-defined]


async def _open(person: Person, db: Database, export_id: uuid.UUID) -> zipfile.ZipFile:
    blob = await person.store.read(person.store.exports, export_key(person.id, export_id), max_bytes=50_000_000)
    return zipfile.ZipFile(io.BytesIO(decrypt_document(await _dek(db, person.ring, person.id), export_id, blob)))


async def test_zip_valida_o_schema_e_tem_tudo_da_pessoa(
    worker_db: Database, api_settings: ApiSettings, cipher: ColumnCipher, make_person: Callable[..., Any]
) -> None:
    person, other = await make_person(), await make_person()
    await _load_series(person)
    await analyze(AnalysisDeps(db=worker_db, catalog=CATALOG, rules=RULES, publish=Events()), person.id, "refresh")
    doc = await _stored_pdf(person, worker_db, cipher, "../hemograma\x07 março")
    other_doc = await _stored_pdf(other, worker_db, cipher, "da outra pessoa.pdf")
    await person.sql(
        "INSERT INTO profiles (user_id, birth_date_enc, sex_at_birth, height_cm, weight_kg) "
        "VALUES (:u, :b, 'female', 165, 62.50)",
        u=person.id,
        b=cipher.encrypt(b"1990-05-20", person.id),
    )
    obs = await person.sql("SELECT id FROM observations ORDER BY id LIMIT 1")
    run = await person.sql(
        "INSERT INTO analysis_runs (user_id, trigger, rules_version, outcome) VALUES (:u, 'refresh', 0, 'insights') "
        "RETURNING id",
        u=person.id,
    )
    await person.sql(
        "INSERT INTO insights (user_id, analysis_run_id, scope, severity, title, body, evidence_observation_ids, "
        "questions_for_doctor, rules_version) VALUES (:u, :r, 'overall', 'info', 'Resumo', 'Texto sintético.', :ev, "
        ":q, 0)",
        u=person.id,
        r=run[0].id,  # type: ignore[attr-defined]
        ev=[obs[0].id],  # type: ignore[attr-defined]
        q=["Pergunta sintética?"],
    )
    await person.sql(
        "INSERT INTO audit_logs (user_id, actor, action, ip_hash) VALUES (:u, 'user', 'login', :ip)",
        u=person.id,
        ip=b"\x01" * 32,
    )
    export_id = await _pending(person)
    mails = Mails()
    deps = _deps(worker_db, api_settings, cipher, mails)

    assert await build_export(deps, person.id, export_id) == "ready"
    row = (await person.sql("SELECT * FROM exports WHERE id = :e", e=export_id))[0]
    assert row.status == "ready" and row.documents == 1 and row.size_bytes > len(PDF)  # type: ignore[attr-defined]
    assert 23.9 * 3600 < (row.expires_at - row.ready_at).total_seconds() <= 24 * 3600  # type: ignore[attr-defined]

    z = await _open(person, worker_db, export_id)
    assert sorted(z.namelist()) == ["LEIA-ME.txt", "dados.json", "pdfs/001-hemograma março.pdf"]
    assert z.read("pdfs/001-hemograma março.pdf") == PDF
    assert "dados.json" in z.read("LEIA-ME.txt").decode()
    data = json.loads(z.read("dados.json"))
    errors = sorted(Draft202012Validator(SCHEMA, format_checker=FormatChecker()).iter_errors(data), key=str)
    assert not errors, [f"{list(e.absolute_path)}: {e.message}" for e in errors[:5]]

    assert data["account"]["email"].startswith("w-") and data["profile"]["birth_date"] == "1990-05-20"
    assert data["profile"]["weight_kg"] == "62.50"  # decimal como texto, sem perder casas
    assert len(data["documents"]) == 6 and len(data["exams"]) == 5
    assert sum(len(e["results"]) for e in data["exams"]) == 5 * 18
    assert {d["pdf"] for d in data["documents"] if d["id"] == str(doc)} == {"pdfs/001-hemograma março.pdf"}
    assert len([s for s in data["scores"] if s["category"] is None]) == 5 and data["trends"]
    assert data["insights"][0]["evidence_observation_ids"] == [str(obs[0].id)]  # type: ignore[attr-defined]
    assert data["consents"][0]["type_label"] == "Dados de saúde"
    assert any(r["status_label"] == "Crítico" for e in data["exams"] for r in e["results"])
    assert data["activity"][0]["action"] == "login" and "ip_hash" not in data["activity"][0]
    raw = z.read("dados.json").decode()
    assert str(other.id) not in raw and str(other_doc) not in raw  # nada da outra pessoa
    assert "password" not in raw and "mfa_secret" not in raw

    assert [m["To"] for m in mails.sent] == [data["account"]["email"]]
    body = str(mails.sent[0].get_body(preferencelist=("plain",)).get_content())  # type: ignore[union-attr]
    assert "24 horas" in body and "hemograma" not in body and "/privacidade" in body
    # A fila entregou de novo: não monta outra.
    assert await build_export(deps, person.id, export_id) == "skipped"


async def test_grande_demais_falha_sem_guardar_nada(
    worker_db: Database, api_settings: ApiSettings, cipher: ColumnCipher, make_person: Callable[..., Any]
) -> None:
    person = await make_person()
    await _stored_pdf(person, worker_db, cipher, "laudo.pdf")
    export_id = await _pending(person)
    small = api_settings.model_copy(update={"max_export_bytes": 100})
    mails = Mails()
    assert await build_export(_deps(worker_db, small, cipher, mails), person.id, export_id) == "failed"
    row = (await person.sql("SELECT status, fail_reason, object_key FROM exports WHERE id = :e", e=export_id))[0]
    assert (row.status, row.fail_reason, row.object_key) == ("failed", "too_large", None)  # type: ignore[attr-defined]
    assert await person.store.size_of(person.store.exports, export_key(person.id, export_id)) is None
    assert mails.sent == []


async def test_pdf_que_sumiu_fica_marcado_e_o_resto_sai(
    worker_db: Database, api_settings: ApiSettings, cipher: ColumnCipher, make_person: Callable[..., Any]
) -> None:
    person = await make_person()
    kept = await _stored_pdf(person, worker_db, cipher, "fica.pdf")
    lost = await _stored_pdf(person, worker_db, cipher, "sumiu.pdf", write=False)
    export_id = await _pending(person)
    assert await build_export(_deps(worker_db, api_settings, cipher, Mails()), person.id, export_id) == "ready"
    data = json.loads((await _open(person, worker_db, export_id)).read("dados.json"))
    by_id = {d["id"]: d for d in data["documents"]}
    assert by_id[str(kept)]["pdf"] == "pdfs/001-fica.pdf" and by_id[str(kept)]["pdf_missing"] is False
    assert by_id[str(lost)]["pdf"] is None and by_id[str(lost)]["pdf_missing"] is True


async def test_pedido_apagado_no_meio_nao_deixa_o_zip(
    worker_db: Database, api_settings: ApiSettings, cipher: ColumnCipher, make_person: Callable[..., Any]
) -> None:
    person = await make_person()
    export_id = await _pending(person)
    deps = _deps(worker_db, api_settings, cipher, Mails())
    write = deps.base.store.write

    async def write_then_close(bucket: str, key: str, data: bytes) -> None:
        await write(bucket, key, data)
        await person.sql("UPDATE exports SET status = 'failed', fail_reason = 'timeout' WHERE id = :e", e=export_id)

    deps.base.store.write = write_then_close  # type: ignore[method-assign]
    assert await build_export(deps, person.id, export_id) == "gone"
    assert await person.store.size_of(person.store.exports, export_key(person.id, export_id)) is None


async def test_varredura_expira_as_vencidas_e_devolve_as_paradas(
    worker_db: Database, api_settings: ApiSettings, cipher: ColumnCipher, make_person: Callable[..., Any]
) -> None:
    person = await make_person()
    deps = _deps(worker_db, api_settings, cipher, Mails()).base
    ready = await _pending(person)
    key = export_key(person.id, ready)
    await person.store.write(person.store.exports, key, b"cifrado")
    await person.sql(
        "UPDATE exports SET status = 'ready', object_key = :k, ready_at = now() - interval '25 hours', "
        "expires_at = now() - interval '1 hour', created_at = now() - interval '25 hours' WHERE id = :e",
        k=key,
        e=ready,
    )
    stuck = await _pending(person)
    await person.sql("UPDATE exports SET created_at = now() - interval '20 minutes' WHERE id = :e", e=stuck)

    found = await sweep_exports(deps, minutes=15)
    assert (person.id, stuck) in found
    assert await person.store.size_of(person.store.exports, key) is None
    row = (await person.sql("SELECT status, object_key FROM exports WHERE id = :e", e=ready))[0]
    assert (row.status, row.object_key) == ("expired", None)  # type: ignore[attr-defined]

    # Em andamento há mais de um dia: encerrada como `timeout`, não volta para a fila.
    await person.sql("UPDATE exports SET created_at = now() - interval '2 days' WHERE id = :e", e=stuck)
    assert (person.id, stuck) not in await sweep_exports(deps, minutes=15)
    row = (await person.sql("SELECT status, fail_reason FROM exports WHERE id = :e", e=stuck))[0]
    assert (row.status, row.fail_reason) == ("failed", "timeout")  # type: ignore[attr-defined]


async def test_worker_le_so_colunas_sem_segredo_da_conta(worker_db: Database, make_person: Callable[..., Any]) -> None:
    from sqlalchemy.exc import ProgrammingError

    person = await make_person()
    async with worker_db.session(person.id) as s:
        assert (await s.execute(text("SELECT email FROM users"))).scalar_one().startswith("w-")
    with pytest.raises(ProgrammingError):
        async with worker_db.session(person.id) as s:
            await s.execute(text("SELECT password_hash FROM users"))
    with pytest.raises(ProgrammingError):
        async with worker_db.session(person.id) as s:
            await s.execute(text("SELECT mfa_secret_enc FROM users"))


@pytest.mark.parametrize(
    ("name", "index", "expected"),
    [
        ("laudo.pdf", 1, "pdfs/001-laudo.pdf"),
        ("../../etc/passwd", 2, "pdfs/002-passwd.pdf"),
        ("C:\\Users\\x\\exame.PDF", 3, "pdfs/003-exame.PDF"),
        ("\x00\x1b...", 4, "pdfs/004-laudo.pdf"),
        ("a" * 300 + ".pdf", 5, "pdfs/005-" + "a" * 120 + ".pdf"),
    ],
)
def test_nome_do_pdf_no_zip_nao_sai_da_pasta(name: str, index: int, expected: str) -> None:
    assert safe_name(name, index) == expected
