"""Exames e resultados (Fase 3, PR 7a): isolamento por RLS, privilégios mínimos e a função `worker_person`.

Roda contra o PostgreSQL real com os papéis da aplicação (hb_app e hb_worker), nunca com o dono.
"""

import os
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from health_body_api.catalog import load_catalog
from health_body_api.db import Database

pytestmark = pytest.mark.db


@pytest.fixture
async def two_people(migrator_engine: AsyncEngine) -> AsyncIterator[tuple[uuid.UUID, uuid.UUID]]:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from load_catalog import load

    await load(migrator_engine, load_catalog())
    a, b = uuid.uuid4(), uuid.uuid4()
    async with migrator_engine.begin() as conn:
        for uid, name in ((a, "Pessoa A"), (b, "Pessoa B")):
            await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(uid)})
            await conn.execute(
                text("INSERT INTO users (id, email, password_hash, display_name) VALUES (:u, :e, 'x', :n)"),
                {"u": uid, "e": f"exam-{uid.hex[:10]}@example.com", "n": name},
            )
            await conn.execute(
                text("INSERT INTO profiles (user_id, birth_date_enc, sex_at_birth) VALUES (:u, :b, 'female')"),
                {"u": uid, "b": b"cifrado"},
            )
    yield a, b
    async with migrator_engine.begin() as conn:
        await conn.execute(text("DELETE FROM users WHERE id IN (:a, :b)"), {"a": a, "b": b})


async def _document(db: Database, user: uuid.UUID) -> uuid.UUID:
    doc = uuid.uuid4()
    async with db.session(user) as s:
        await s.execute(
            text(
                "INSERT INTO documents (id, user_id, filename_enc, size_bytes, sha256, status, quarantine_key) "
                "VALUES (:id, :u, 'x', 10, :h, 'pending', :q)"
            ),
            {"id": doc, "u": user, "h": os.urandom(32), "q": f"{user}/{doc}"},
        )
    return doc


async def _exam(db: Database, user: uuid.UUID, doc: uuid.UUID) -> uuid.UUID:
    exam = uuid.uuid4()
    async with db.session(user) as s:
        await s.execute(
            text(
                "INSERT INTO exams (id, user_id, document_id, lab_name, collected_at, status) "
                "VALUES (:e, :u, :d, 'Lab', '2026-03-15', 'ready')"
            ),
            {"e": exam, "u": user, "d": doc},
        )
        await s.execute(
            text(
                "INSERT INTO observations (user_id, exam_id, analyte_slug, name_text, value_text, value_num, unit, "
                "unit_canonical_value, confidence, source_page, source_segment) "
                "VALUES (:u, :e, 'glicose-jejum', 'Glicemia de jejum', '92', 92, 'mg/dL', 92, 1, 1, 8)"
            ),
            {"u": user, "e": exam},
        )
        await s.execute(
            text(
                "INSERT INTO extraction_runs (user_id, document_id, provider, model, prompt_version, input_hash, "
                "outcome, attempts, tokens_in, tokens_out, ocr_pages) "
                "VALUES (:u, :d, 'fake', 'm', 'v1', 'h', 'ok', 1, 10, 5, 0)"
            ),
            {"u": user, "d": doc},
        )
    return exam


async def test_worker_grava_e_cada_pessoa_ve_so_os_proprios_exames(
    app_db: Database, worker_db: Database, two_people: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = two_people
    doc = await _document(app_db, a)
    await _exam(worker_db, a, doc)
    for table in ("exams", "observations", "extraction_runs"):
        async with app_db.session(a) as s:
            assert (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar() == 1  # noqa: S608
        async with app_db.session(b) as s:
            assert (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar() == 0  # noqa: S608
        async with app_db.session() as s:
            assert (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar() == 0  # noqa: S608
    with pytest.raises(DBAPIError, match="row-level security"):
        async with worker_db.session(b) as s:  # o worker declarando B não grava para A
            await s.execute(
                text("INSERT INTO exams (user_id, document_id, status) VALUES (:a, :d, 'ready')"), {"a": a, "d": doc}
            )


async def test_api_so_le_e_excluir_o_documento_apaga_tudo(
    app_db: Database, worker_db: Database, two_people: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, _ = two_people
    doc = await _document(app_db, a)
    exam = await _exam(worker_db, a, doc)
    for stmt in (
        "UPDATE observations SET value_text = '1'",
        "DELETE FROM observations",
        "INSERT INTO exams (user_id, document_id, status) VALUES (app_current_user_id(), :d, 'ready')",
        "DELETE FROM extraction_runs",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with app_db.session(a) as s:
                await s.execute(text(stmt), {"d": doc})
    async with app_db.session(a) as s:
        await s.execute(text("DELETE FROM documents WHERE id = :d"), {"d": doc})
    async with worker_db.session(a) as s:
        assert (await s.execute(text("SELECT count(*) FROM exams WHERE id = :e"), {"e": exam})).scalar() == 0
        assert (await s.execute(text("SELECT count(*) FROM observations"))).scalar() == 0
        assert (await s.execute(text("SELECT count(*) FROM extraction_runs"))).scalar() == 0


async def test_worker_le_so_a_conta_declarada_e_a_funcao_devolve_so_a_pessoa_declarada(
    worker_db: Database, two_people: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = two_people
    # Fase 6 (exportação): o worker lê o e-mail, mas só o da pessoa declarada (RLS), e nunca a senha.
    async with worker_db.session(a) as s:
        assert (await s.execute(text("SELECT count(*) FROM users"))).scalar() == 1
        assert (await s.execute(text("SELECT id FROM users"))).scalar() == a
    async with worker_db.session() as s:
        assert (await s.execute(text("SELECT count(*) FROM users"))).scalar() == 0
    with pytest.raises(DBAPIError, match="permission denied"):
        async with worker_db.session(a) as s:
            await s.execute(text("SELECT password_hash FROM users"))
    async with worker_db.session(a) as s:
        rows = (await s.execute(text("SELECT display_name, email, sex_at_birth FROM worker_person()"))).all()
    assert [(r.display_name, r.sex_at_birth) for r in rows] == [("Pessoa A", "female")]
    async with worker_db.session() as s:
        assert (await s.execute(text("SELECT count(*) FROM worker_person()"))).scalar() == 0
    async with worker_db.session(b) as s:
        assert (await s.execute(text("SELECT display_name FROM worker_person()"))).scalar() == "Pessoa B"


async def test_estados_novos_do_documento_e_motivo_da_falha(
    app_db: Database, worker_db: Database, two_people: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, _ = two_people
    doc = await _document(app_db, a)
    async with worker_db.session(a) as s:
        for status in ("extracting", "review", "ready"):
            await s.execute(text("UPDATE documents SET status = :s WHERE id = :d"), {"s": status, "d": doc})
        await s.execute(
            text("UPDATE documents SET status = 'failed', fail_reason = 'unreadable' WHERE id = :d"), {"d": doc}
        )
    with pytest.raises(DBAPIError, match="fail_reason_valid"):
        async with worker_db.session(a) as s:
            await s.execute(text("UPDATE documents SET fail_reason = 'qualquer' WHERE id = :d"), {"d": doc})
