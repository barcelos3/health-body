"""RLS e privilégios das tabelas reais de identidade, com o papel hb_app."""

import hashlib
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from health_body_api.db import Database

pytestmark = pytest.mark.db

OWNED = ["profiles", "consents", "sessions", "refresh_tokens", "email_tokens", "mfa_recovery_codes"]
# Tabelas do esquema que ficam só com ENABLE (o dono não é barrado). Ver a migração 0002.
# health_data_purges (0015) e exports (0016): as funções SECURITY DEFINER da varredura rodam como dono.
# deletion_receipts (0017): sem política nenhuma; só a função delete_account (dono) grava.
ENABLE_ONLY = {"users", "audit_logs", "documents", "user_keys", "health_data_purges", "exports", "deletion_receipts"}
FUTURE = datetime.now(UTC) + timedelta(days=1)


def _digest(label: str) -> bytes:
    return hashlib.sha256(label.encode()).digest()


async def _create_user(db: Database, uid: uuid.UUID, email: str) -> None:
    """Cadastro como a API fará: define app.user_id com o id novo e insere a própria linha."""
    async with db.session(uid) as s:
        await s.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (:id, :email, 'argon2id$dummy')"),
            {"id": uid, "email": email},
        )


async def _seed(db: Database, uid: uuid.UUID) -> None:
    """Uma linha em cada tabela do usuário."""
    sid = uuid.uuid4()
    async with db.session(uid) as s:
        await s.execute(text("INSERT INTO profiles (user_id, height_cm) VALUES (:u, 170)"), {"u": uid})
        await s.execute(
            text("INSERT INTO consents (user_id, type, version) VALUES (:u, 'terms', '2026-12')"), {"u": uid}
        )
        await s.execute(
            text("INSERT INTO sessions (id, user_id, expires_at) VALUES (:s, :u, :exp)"),
            {"s": sid, "u": uid, "exp": FUTURE},
        )
        await s.execute(
            text("INSERT INTO refresh_tokens (session_id, user_id, token_hash, expires_at) VALUES (:s, :u, :h, :exp)"),
            {"s": sid, "u": uid, "h": _digest(f"refresh-{uid}"), "exp": FUTURE},
        )
        await s.execute(
            text(
                "INSERT INTO email_tokens (user_id, purpose, token_hash, expires_at) "
                "VALUES (:u, 'verify_email', :h, :exp)"
            ),
            {"u": uid, "h": _digest(f"email-{uid}"), "exp": FUTURE},
        )
        await s.execute(
            text("INSERT INTO mfa_recovery_codes (user_id, code_hash) VALUES (:u, :h)"),
            {"u": uid, "h": _digest(f"recovery-{uid}")},
        )
        await s.execute(
            text("INSERT INTO audit_logs (user_id, actor, action) VALUES (:u, 'user', 'login')"), {"u": uid}
        )


@pytest.fixture
async def users(app_db: Database, migrator_engine: AsyncEngine) -> AsyncIterator[tuple[uuid.UUID, uuid.UUID]]:
    a, b = uuid.uuid4(), uuid.uuid4()
    await _create_user(app_db, a, f"a-{a}@exemplo.test")
    await _create_user(app_db, b, f"b-{b}@exemplo.test")
    await _seed(app_db, a)
    await _seed(app_db, b)
    yield a, b
    async with migrator_engine.begin() as conn:
        await conn.execute(text("DELETE FROM audit_logs WHERE user_id IN (:a, :b)"), {"a": a, "b": b})
        await conn.execute(text("DELETE FROM users WHERE id IN (:a, :b)"), {"a": a, "b": b})


async def _count(db: Database, table: str, user: uuid.UUID | None) -> int:
    async with db.session(user) as s:
        return int((await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one())  # noqa: S608


async def test_rls_ativo_em_todas_as_tabelas(app_db: Database) -> None:
    async with app_db.session() as s:
        rows = (
            await s.execute(
                text(
                    "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname <> 'alembic_version' "
                    "AND c.relname <> 'rls_probe'"
                )
            )
        ).all()
    assert rows, "nenhuma tabela encontrada"
    for name, enabled, forced in rows:
        assert enabled, f"{name} sem RLS"
        if name not in ENABLE_ONLY:
            assert forced, f"{name} sem FORCE ROW LEVEL SECURITY"
    assert {r[0] for r in rows} >= set(OWNED) | ENABLE_ONLY


@pytest.mark.parametrize("table", [*OWNED, "audit_logs", "users"])
async def test_cada_usuario_ve_so_a_propria_linha(
    users: tuple[uuid.UUID, uuid.UUID], app_db: Database, table: str
) -> None:
    a, b = users
    assert await _count(app_db, table, a) == 1
    assert await _count(app_db, table, b) == 1
    assert await _count(app_db, table, None) == 0


@pytest.mark.parametrize("table", [*OWNED, "audit_logs", "users"])
async def test_outro_usuario_nao_altera_nem_apaga(
    users: tuple[uuid.UUID, uuid.UUID], app_db: Database, table: str
) -> None:
    a, b = users
    async with app_db.session(b) as s:
        # Linhas do A são invisíveis para o B: 0 afetadas mesmo em UPDATE e DELETE sem filtro.
        updatable = {
            "users": "UPDATE users SET status = 'blocked'",
            "profiles": "UPDATE profiles SET height_cm = 1",
            "consents": "UPDATE consents SET revoked_at = now()",
            "sessions": "UPDATE sessions SET revoked_reason = 'x'",
            "refresh_tokens": "UPDATE refresh_tokens SET used_at = now()",
            "email_tokens": "UPDATE email_tokens SET used_at = now()",
            "mfa_recovery_codes": "UPDATE mfa_recovery_codes SET used_at = now()",
        }
        if table in updatable:
            result = await s.execute(
                text(updatable[table] + " WHERE " + ("id" if table == "users" else "user_id") + " = :a"),
                {"a": a},
            )
            assert result.rowcount == 0
    assert await _count(app_db, table, a) == 1


@pytest.mark.parametrize("table", ["profiles", "consents", "sessions", "email_tokens", "mfa_recovery_codes"])
async def test_nao_grava_linha_em_nome_de_outro(
    users: tuple[uuid.UUID, uuid.UUID], app_db: Database, table: str
) -> None:
    a, b = users
    inserts = {
        "profiles": "INSERT INTO profiles (user_id) VALUES (:a)",
        "consents": "INSERT INTO consents (user_id, type, version) VALUES (:a, 'health_data', '1')",
        "sessions": "INSERT INTO sessions (user_id, expires_at) VALUES (:a, now() + interval '1 day')",
        "email_tokens": "INSERT INTO email_tokens (user_id, purpose, token_hash, expires_at) "
        "VALUES (:a, 'reset_password', '\\x01', now() + interval '1 hour')",
        "mfa_recovery_codes": "INSERT INTO mfa_recovery_codes (user_id, code_hash) VALUES (:a, '\\x02')",
    }
    with pytest.raises(DBAPIError):
        async with app_db.session(b) as s:
            await s.execute(text(inserts[table]), {"a": a})


async def test_nao_cria_conta_com_id_diferente_do_da_transacao(app_db: Database) -> None:
    other = uuid.uuid4()
    with pytest.raises(DBAPIError):
        async with app_db.session(uuid.uuid4()) as s:
            await s.execute(
                text("INSERT INTO users (id, email, password_hash) VALUES (:id, 'x@exemplo.test', 'h')"),
                {"id": other},
            )


async def test_auditoria_so_acrescenta(users: tuple[uuid.UUID, uuid.UUID], app_db: Database) -> None:
    a, _ = users
    for statement in (
        "UPDATE audit_logs SET action = 'apagado'",
        "DELETE FROM audit_logs",
        "TRUNCATE audit_logs",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with app_db.session(a) as s:
                await s.execute(text(statement))


async def test_auditoria_aceita_evento_sem_usuario_mas_nao_o_de_outro(
    users: tuple[uuid.UUID, uuid.UUID], app_db: Database
) -> None:
    a, b = users
    async with app_db.session() as s:  # ex.: login com e-mail inexistente
        await s.execute(text("INSERT INTO audit_logs (actor, action) VALUES ('anonymous', 'login_failed')"))
    with pytest.raises(DBAPIError):
        async with app_db.session(b) as s:
            await s.execute(
                text("INSERT INTO audit_logs (user_id, actor, action) VALUES (:a, 'user', 'login')"), {"a": a}
            )
    assert await _count(app_db, "audit_logs", a) == 1  # o evento sem usuário não aparece para ninguém


async def test_consentimento_e_historico_so_revogavel(users: tuple[uuid.UUID, uuid.UUID], app_db: Database) -> None:
    a, _ = users
    async with app_db.session(a) as s:
        await s.execute(text("UPDATE consents SET revoked_at = now() WHERE type = 'terms'"))
        # Revogado, o mesmo tipo pode ser concedido de novo (nova versão); o histórico fica.
        await s.execute(text("INSERT INTO consents (user_id, type, version) VALUES (:u, 'terms', '2027-01')"), {"u": a})
    assert await _count(app_db, "consents", a) == 2
    for statement in ("UPDATE consents SET version = 'adulterada'", "DELETE FROM consents"):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with app_db.session(a) as s:
                await s.execute(text(statement))


async def test_nao_ha_dois_consentimentos_ativos_do_mesmo_tipo(
    users: tuple[uuid.UUID, uuid.UUID], app_db: Database
) -> None:
    a, _ = users
    with pytest.raises(DBAPIError, match="uq_consents_active"):
        async with app_db.session(a) as s:
            await s.execute(
                text("INSERT INTO consents (user_id, type, version) VALUES (:u, 'terms', '2027-01')"),
                {"u": a},
            )


async def test_usuario_nao_e_apagado_pela_aplicacao(users: tuple[uuid.UUID, uuid.UUID], app_db: Database) -> None:
    a, _ = users
    with pytest.raises(DBAPIError, match="permission denied"):
        async with app_db.session(a) as s:
            await s.execute(text("DELETE FROM users WHERE id = :a"), {"a": a})


async def test_lookup_acha_a_conta_pelo_email_sem_usuario_na_transacao(
    users: tuple[uuid.UUID, uuid.UUID], app_db: Database
) -> None:
    a, _ = users
    async with app_db.session() as s:
        row = (await s.execute(text("SELECT * FROM auth_lookup_user(:e)"), {"e": f"a-{a}@exemplo.test"})).one()
        missing = (await s.execute(text("SELECT * FROM auth_lookup_user('ninguem@exemplo.test')"))).all()
    assert row.id == a
    assert row.password_hash == "argon2id$dummy"
    assert missing == []
    assert set(row._fields) == {"id", "password_hash", "status", "email_verified_at", "mfa_enabled_at"}


async def test_lookup_nao_expoe_o_segredo_do_mfa_nem_outros_usuarios(app_db: Database) -> None:
    async with app_db.session() as s:
        columns = (await s.execute(text("SELECT * FROM auth_lookup_user('qualquer@exemplo.test')"))).keys()
        everyone = (await s.execute(text("SELECT count(*) FROM users"))).scalar_one()
    assert "mfa_secret_enc" not in set(columns)
    assert everyone == 0  # sem usuário na transação, SELECT direto em users não devolve linhas


async def test_email_precisa_estar_normalizado(app_db: Database) -> None:
    uid = uuid.uuid4()
    with pytest.raises(DBAPIError, match="email_normalized"):
        async with app_db.session(uid) as s:
            await s.execute(
                text("INSERT INTO users (id, email, password_hash) VALUES (:id, 'Maiuscula@Exemplo.test', 'h')"),
                {"id": uid},
            )


async def test_email_duplicado_e_recusado(users: tuple[uuid.UUID, uuid.UUID], app_db: Database) -> None:
    a, _ = users
    other = uuid.uuid4()
    with pytest.raises(DBAPIError, match="uq_users_email"):
        async with app_db.session(other) as s:
            await s.execute(
                text("INSERT INTO users (id, email, password_hash) VALUES (:id, :e, 'h')"),
                {"id": other, "e": f"a-{a}@exemplo.test"},
            )
