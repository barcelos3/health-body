"""Exportação dos dados da pessoa (Fase 6, PR 2, D1)

- `exports`: um pedido por linha (pendente, montando, pronta, falhou, expirada), com o tamanho, quantos documentos
  foram, a chave do objeto cifrado e quando vence (24 horas depois de pronta). Um pedido em andamento por pessoa.
  Só `ENABLE ROW LEVEL SECURITY`: o hb_app e o hb_worker veem só as linhas da pessoa declarada; o dono (as funções da
  varredura) vê todas, para expirar e reenfileirar.
- O worker monta o `dados.json` lendo com a pessoa declarada: ganha leitura da conta (só colunas sem segredo: nunca
  `password_hash` nem o segredo do MFA), do perfil e da trilha de auditoria. As políticas existentes já limitam as
  linhas à pessoa.
- `expire_exports(limite)`: marca como expiradas as prontas vencidas e devolve as chaves dos objetos para o worker
  apagar. `stuck_exports(minutos, limite)`: encerra como `timeout` o que está em andamento há mais de um dia e devolve
  o que parou há mais de N minutos, para reenfileirar.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-31 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUSES = "('pending', 'building', 'ready', 'failed', 'expired')"
_FAIL_REASONS = "('too_large', 'timeout', 'no_key')"
_USER_COLUMNS = "id, email, display_name, email_verified_at, mfa_enabled_at, created_at"


def upgrade() -> None:
    op.create_table(
        "exports",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("fail_reason", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("documents", sa.Integer(), nullable=True),
        sa.Column("object_key", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"status IN {_STATUSES}", name="export_status_valid"),
        sa.CheckConstraint(
            f"fail_reason IS NULL OR (status = 'failed' AND fail_reason IN {_FAIL_REASONS})",
            name="export_fail_reason_valid",
        ),
        sa.CheckConstraint(
            "status <> 'ready' OR (object_key IS NOT NULL AND expires_at IS NOT NULL)", name="export_ready_complete"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_exports_user_created", "exports", ["user_id", "created_at"])
    op.create_index(
        "ux_exports_one_active",
        "exports",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'building')"),
    )
    op.execute("ALTER TABLE exports ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY own_rows ON exports "
        "USING (user_id = app_current_user_id()) WITH CHECK (user_id = app_current_user_id())"
    )
    op.execute("REVOKE ALL ON exports FROM hb_app, hb_worker")
    op.execute("GRANT SELECT, INSERT, UPDATE (downloaded_at) ON exports TO hb_app")
    op.execute(
        "GRANT SELECT, UPDATE (status, fail_reason, size_bytes, documents, object_key, started_at, ready_at, "
        "expires_at) ON exports TO hb_worker"
    )

    # Leitura para o `dados.json`, sempre com a pessoa declarada (as políticas de `users`, `profiles` e `audit_logs`).
    op.execute(f"GRANT SELECT ({_USER_COLUMNS}) ON users TO hb_worker")
    op.execute("GRANT SELECT ON profiles, audit_logs TO hb_worker")

    op.execute(
        """
        CREATE FUNCTION expire_exports(p_limit integer)
        RETURNS TABLE (user_id uuid, export_id uuid, object_key text)
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
        AS $$
            WITH due AS (
                SELECT e.id, e.user_id, e.object_key FROM public.exports e
                WHERE e.status = 'ready' AND e.expires_at <= now()
                ORDER BY e.expires_at
                LIMIT p_limit
                FOR UPDATE SKIP LOCKED
            ), done AS (
                UPDATE public.exports e SET status = 'expired', object_key = NULL FROM due WHERE e.id = due.id
            )
            SELECT due.user_id, due.id, due.object_key FROM due
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION stuck_exports(p_minutes integer, p_limit integer)
        RETURNS TABLE (user_id uuid, export_id uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
        AS $$
        BEGIN
            UPDATE public.exports e SET status = 'failed', fail_reason = 'timeout'
             WHERE e.status IN ('pending', 'building') AND e.created_at <= now() - interval '1 day';
            RETURN QUERY
                SELECT e.user_id, e.id FROM public.exports e
                WHERE e.status IN ('pending', 'building')
                  AND coalesce(e.started_at, e.created_at) <= now() - make_interval(mins => p_minutes)
                ORDER BY e.created_at
                LIMIT p_limit;
        END
        $$
        """
    )
    for fn in ("expire_exports(integer)", "stuck_exports(integer, integer)"):
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO hb_worker")
    op.execute(
        "COMMENT ON FUNCTION expire_exports(integer) IS "
        "'Marca como expiradas as exportações prontas vencidas e devolve as chaves dos objetos para apagar'"
    )
    op.execute(
        "COMMENT ON FUNCTION stuck_exports(integer, integer) IS "
        "'Encerra as exportações em andamento há mais de um dia e devolve as paradas há mais de N minutos'"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS stuck_exports(integer, integer)")
    op.execute("DROP FUNCTION IF EXISTS expire_exports(integer)")
    op.execute("REVOKE SELECT ON profiles, audit_logs FROM hb_worker")
    op.execute(f"REVOKE SELECT ({_USER_COLUMNS}) ON users FROM hb_worker")  # noqa: S608 - colunas fixas
    op.drop_index("ux_exports_one_active", table_name="exports")
    op.drop_index("ix_exports_user_created", table_name="exports")
    op.drop_table("exports")
