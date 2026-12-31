"""Tabelas de documentos (Fase 2): isolamento por RLS, privilégios mínimos da API e do worker, regras do banco.

Roda contra o PostgreSQL real com os papéis da aplicação (hb_app e hb_worker), nunca com o dono.
"""

import hashlib
import os
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from health_body_api.db import Database

pytestmark = pytest.mark.db


@pytest.fixture
async def two_users(migrator_engine: AsyncEngine) -> AsyncIterator[tuple[uuid.UUID, uuid.UUID]]:
    a, b = uuid.uuid4(), uuid.uuid4()
    async with migrator_engine.begin() as conn:
        for uid in (a, b):
            await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(uid)})
            await conn.execute(
                text("INSERT INTO users (id, email, password_hash) VALUES (:u, :e, 'x')"),
                {"u": uid, "e": f"doc-{uid.hex[:10]}@exemplo.test"},
            )
    yield a, b
    async with migrator_engine.begin() as conn:
        await conn.execute(text("DELETE FROM users WHERE id IN (:a, :b)"), {"a": a, "b": b})


def _sha(seed: str) -> bytes:
    return hashlib.sha256(seed.encode()).digest()


async def _add_doc(db: Database, user_id: uuid.UUID, *, sha: bytes | None = None, status: str = "pending") -> uuid.UUID:
    doc = uuid.uuid4()
    async with db.session(user_id) as s:
        await s.execute(
            text(
                "INSERT INTO documents (id, user_id, filename_enc, size_bytes, sha256, status, quarantine_key) "
                "VALUES (:id, :u, :f, 1000, :h, :st, :q)"
            ),
            {
                "id": doc,
                "u": user_id,
                "f": b"cifrado",
                "h": sha or os.urandom(32),
                "st": status,
                "q": f"{user_id}/{doc}",
            },
        )
    return doc


async def test_cada_pessoa_ve_e_grava_so_os_proprios_documentos(
    app_db: Database, two_users: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = two_users
    doc_a = await _add_doc(app_db, a)
    async with app_db.session(b) as s:
        assert (await s.execute(text("SELECT count(*) FROM documents WHERE id = :d"), {"d": doc_a})).scalar() == 0
        updated = await s.execute(text("UPDATE documents SET status = 'expired' WHERE id = :d"), {"d": doc_a})
        deleted = await s.execute(text("DELETE FROM documents WHERE id = :d"), {"d": doc_a})
        assert updated.rowcount == 0 and deleted.rowcount == 0  # type: ignore[attr-defined]
    with pytest.raises(DBAPIError, match="row-level security"):
        async with app_db.session(b) as s:
            await s.execute(
                text(
                    "INSERT INTO documents (user_id, filename_enc, size_bytes, sha256, quarantine_key) "
                    "VALUES (:u, 'x', 1, :h, 'k')"
                ),
                {"u": a, "h": os.urandom(32)},
            )
    async with app_db.session() as s:  # sem pessoa na transação, nada aparece
        assert (await s.execute(text("SELECT count(*) FROM documents"))).scalar() == 0


async def test_eventos_e_chaves_tambem_ficam_isolados(app_db: Database, two_users: tuple[uuid.UUID, uuid.UUID]) -> None:
    a, b = two_users
    doc_a = await _add_doc(app_db, a)
    async with app_db.session(a) as s:
        await s.execute(
            text("INSERT INTO processing_events (document_id, user_id, stage, status) VALUES (:d, :u, 'upload', 'ok')"),
            {"d": doc_a, "u": a},
        )
        await s.execute(
            text("INSERT INTO user_keys (user_id, wrapped_dek, kek_version) VALUES (:u, :w, 1)"),
            {"u": a, "w": b"embrulhada"},
        )
    async with app_db.session(b) as s:
        assert (await s.execute(text("SELECT count(*) FROM processing_events"))).scalar() == 0
        assert (await s.execute(text("SELECT count(*) FROM user_keys"))).scalar() == 0


async def test_api_nao_troca_nem_apaga_a_chave_e_nao_reescreve_eventos(
    app_db: Database, two_users: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, _ = two_users
    doc = await _add_doc(app_db, a)
    async with app_db.session(a) as s:
        await s.execute(text("INSERT INTO user_keys (user_id, wrapped_dek, kek_version) VALUES (:u, 'w', 1)"), {"u": a})
        await s.execute(
            text("INSERT INTO processing_events (document_id, user_id, stage, status) VALUES (:d, :u, 'x', 'ok')"),
            {"d": doc, "u": a},
        )
    for sql in (
        "UPDATE user_keys SET wrapped_dek = 'outra'",
        "DELETE FROM user_keys",
        "UPDATE processing_events SET status = 'falso'",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with app_db.session(a) as s:
                await s.execute(text(sql))


async def test_mesmo_arquivo_da_mesma_pessoa_so_uma_vez_salvo_recusado_ou_expirado(
    app_db: Database, two_users: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = two_users
    sha = _sha("o-mesmo-laudo")
    await _add_doc(app_db, a, sha=sha, status="expired")
    first = await _add_doc(app_db, a, sha=sha)
    with pytest.raises(IntegrityError, match="uq_documents_user_sha256"):
        await _add_doc(app_db, a, sha=sha)
    await _add_doc(app_db, b, sha=sha)  # outra pessoa, mesmo arquivo: permitido e invisível para a primeira
    async with app_db.session(a) as s:
        await s.execute(
            text("UPDATE documents SET status = 'rejected', reject_reason = 'malware' WHERE id = :d"), {"d": first}
        )
    await _add_doc(app_db, a, sha=sha)  # depois de recusado, pode tentar de novo


@pytest.mark.parametrize(
    ("status", "reason", "size", "sha_len"),
    [
        ("inventado", None, 10, 32),
        ("rejected", None, 10, 32),  # recusado precisa do motivo
        ("stored", "malware", 10, 32),  # motivo só quando recusado
        ("rejected", "motivo-inventado", 10, 32),
        ("pending", None, 0, 32),
        ("pending", None, 10, 20),
    ],
)
async def test_regras_do_banco_recusam_dados_incoerentes(
    app_db: Database, two_users: tuple[uuid.UUID, uuid.UUID], status: str, reason: str | None, size: int, sha_len: int
) -> None:
    a, _ = two_users
    with pytest.raises(IntegrityError):
        async with app_db.session(a) as s:
            await s.execute(
                text(
                    "INSERT INTO documents (user_id, filename_enc, size_bytes, sha256, status, reject_reason, "
                    "quarantine_key) VALUES (:u, 'x', :sz, :h, :st, :r, 'k')"
                ),
                {"u": a, "sz": size, "h": os.urandom(sha_len), "st": status, "r": reason},
            )


async def test_worker_le_e_atualiza_so_o_estado_do_documento_da_pessoa_declarada(
    app_db: Database, worker_db: Database, two_users: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = two_users
    doc = await _add_doc(app_db, a)
    async with worker_db.session(a) as s:
        await s.execute(
            text("UPDATE documents SET status = 'stored', storage_key = 'k', stored_at = now() WHERE id = :d"),
            {"d": doc},
        )
        await s.execute(
            text("INSERT INTO processing_events (document_id, user_id, stage, status) VALUES (:d, :u, 'scan', 'ok')"),
            {"d": doc, "u": a},
        )
        assert (await s.execute(text("SELECT status FROM documents WHERE id = :d"), {"d": doc})).scalar() == "stored"
    async with worker_db.session(b) as s:
        assert (await s.execute(text("SELECT count(*) FROM documents"))).scalar() == 0
    for sql in (
        "UPDATE documents SET filename_enc = 'outro'",
        "UPDATE documents SET user_id = gen_random_uuid()",
        "DELETE FROM documents",
        "INSERT INTO documents (user_id, filename_enc, size_bytes, sha256, quarantine_key) "
        "VALUES (app_current_user_id(), 'x', 1, decode(repeat('00', 32), 'hex'), 'k')",
        # Fase 6 (exportação): o worker lê da conta só as colunas sem segredo, e o perfil (com a pessoa declarada).
        "SELECT * FROM users",
        "SELECT password_hash FROM users",
        "SELECT mfa_secret_enc FROM users",
        "SELECT * FROM sessions",
        "UPDATE profiles SET height_cm = 170",
        "UPDATE users SET email = 'x@exemplo.test'",
        "INSERT INTO audit_logs (user_id, actor, action) VALUES (app_current_user_id(), 'system', 'x')",
        "INSERT INTO user_keys (user_id, wrapped_dek, kek_version) VALUES (app_current_user_id(), 'x', 1)",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with worker_db.session(a) as s:
                await s.execute(text(sql))


async def test_expirar_envios_parados_so_mexe_nos_pendentes_antigos(
    app_db: Database, worker_db: Database, migrator_engine: AsyncEngine, two_users: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = two_users
    old_a = await _add_doc(app_db, a)
    old_b = await _add_doc(app_db, b)
    fresh = await _add_doc(app_db, a)
    stored = await _add_doc(app_db, a, status="stored")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE documents SET created_at = now() - interval '2 hours' WHERE id IN (:x, :y, :z)"),
            {"x": old_a, "y": old_b, "z": stored},
        )
    async with worker_db.session() as s:
        rows = (await s.execute(text("SELECT * FROM expire_stale_uploads(interval '1 hour')"))).all()
    expired = {r.document_id for r in rows}
    assert {old_a, old_b} <= expired and fresh not in expired and stored not in expired
    assert {r.quarantine_key for r in rows if r.document_id == old_a} == {f"{a}/{old_a}"}
    async with app_db.session(a) as s:
        states = dict((await s.execute(text("SELECT id, status FROM documents"))).all())
    assert states[old_a] == "expired" and states[fresh] == "pending" and states[stored] == "stored"
    with pytest.raises(DBAPIError, match="permission denied"):
        async with app_db.session(a) as s:
            await s.execute(text("SELECT * FROM expire_stale_uploads(interval '1 hour')"))


async def test_apagar_o_documento_leva_os_eventos(app_db: Database, two_users: tuple[uuid.UUID, uuid.UUID]) -> None:
    a, _ = two_users
    doc = await _add_doc(app_db, a)
    async with app_db.session(a) as s:
        await s.execute(
            text("INSERT INTO processing_events (document_id, user_id, stage, status) VALUES (:d, :u, 'x', 'ok')"),
            {"d": doc, "u": a},
        )
        await s.execute(text("DELETE FROM documents WHERE id = :d"), {"d": doc})
        assert (await s.execute(text("SELECT count(*) FROM processing_events"))).scalar() == 0
