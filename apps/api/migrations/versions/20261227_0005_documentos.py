"""Documentos: arquivos enviados, eventos de processamento e chaves por pessoa, com RLS e o papel hb_worker

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-27 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from health_body_api.models import DOCUMENT_STATUSES, REJECT_REASONS

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_POLICY = "USING (user_id = app_current_user_id()) WITH CHECK (user_id = app_current_user_id())"


def upgrade() -> None:
    op.create_table(
        "user_keys",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("wrapped_dek", sa.LargeBinary(), nullable=False),
        sa.Column("kek_version", sa.SmallInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("filename_enc", sa.LargeBinary(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("reject_reason", sa.Text(), nullable=True),
        sa.Column("page_count", sa.SmallInteger(), nullable=True),
        sa.Column("quarantine_key", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stored_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(f"status IN {DOCUMENT_STATUSES}", name="status_valid"),
        sa.CheckConstraint(f"reject_reason IS NULL OR reject_reason IN {REJECT_REASONS}", name="reject_reason_valid"),
        sa.CheckConstraint(
            "(status = 'rejected') = (reject_reason IS NOT NULL)", name="reject_reason_only_if_rejected"
        ),
        sa.CheckConstraint("size_bytes > 0", name="size_positive"),
        sa.CheckConstraint("octet_length(sha256) = 32", name="sha256_length"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_documents_user_sha256",
        "documents",
        ["user_id", "sha256"],
        unique=True,
        postgresql_where=sa.text("status NOT IN ('rejected', 'expired')"),
    )
    op.create_index("ix_documents_user_created", "documents", ["user_id", "created_at"])
    op.create_table(
        "processing_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_processing_events_document_id", "processing_events", ["document_id"])
    op.create_index("ix_processing_events_user_id", "processing_events", ["user_id", "id"])
    _secure()


def _secure() -> None:
    """RLS por pessoa nas três tabelas e privilégios mínimos para a API (hb_app) e o worker (hb_worker).

    `processing_events` usa FORCE (nem o dono escapa). `documents` e `user_keys` só ENABLE: o dono (hb_migrator) precisa
    de duas tarefas de manutenção que atravessam pessoas, sempre por caminho estreito e revisado: expirar envios que
    nunca terminaram (`expire_stale_uploads`, abaixo) e reembrulhar as chaves ao trocar a chave mestra
    (`scripts/rotate_storage_kek.py`). Os papéis da aplicação continuam sujeitos às políticas.
    """
    for table in ("user_keys", "documents", "processing_events"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY own_rows ON {table} {_POLICY}")
    op.execute("ALTER TABLE processing_events FORCE ROW LEVEL SECURITY")

    # API: cria a chave no primeiro envio, mas não a troca nem a apaga (rotação e exclusão da conta são outros fluxos).
    op.execute("REVOKE UPDATE, DELETE ON user_keys FROM hb_app")
    # API: o histórico de eventos só cresce; some com o documento (ON DELETE CASCADE).
    op.execute("REVOKE UPDATE ON processing_events FROM hb_app")

    # Worker: lê a chave, lê e atualiza só o estado do documento, acrescenta eventos. Nada de usuários nem sessões.
    op.execute("GRANT SELECT ON user_keys TO hb_worker")
    op.execute("GRANT SELECT ON documents TO hb_worker")
    op.execute(
        "GRANT UPDATE (status, reject_reason, page_count, storage_key, stored_at, updated_at) ON documents TO hb_worker"
    )
    op.execute("GRANT SELECT, INSERT ON processing_events TO hb_worker")
    # O worker confere o consentimento de dados de saúde antes de processar.
    op.execute("GRANT SELECT ON consents TO hb_worker")
    op.execute("GRANT EXECUTE ON FUNCTION app_current_user_id() TO hb_worker")

    op.execute(
        """
        CREATE FUNCTION expire_stale_uploads(p_older_than interval)
        RETURNS TABLE (user_id uuid, document_id uuid, quarantine_key text)
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            UPDATE public.documents d SET status = 'expired', updated_at = now()
            WHERE d.status = 'pending' AND d.created_at < now() - p_older_than
            RETURNING d.user_id, d.id, d.quarantine_key
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION expire_stale_uploads(interval) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION expire_stale_uploads(interval) TO hb_worker")
    op.execute(
        "COMMENT ON FUNCTION expire_stale_uploads(interval) IS "
        "'Marca como expirados os envios que nunca completaram; devolve as chaves da quarentena para apagar'"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS expire_stale_uploads(interval)")
    op.execute("REVOKE ALL ON consents FROM hb_worker")
    op.drop_table("processing_events")
    op.drop_table("documents")
    op.drop_table("user_keys")
