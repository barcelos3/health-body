"""Exames e resultados extraídos dos laudos (Fase 3, PR 7a): exams, observations, extraction_runs, estados novos

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-28 05:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = "('pending', 'uploaded', 'scanning', 'stored', 'rejected', 'expired')"
NEW_STATUSES = (
    "('pending', 'uploaded', 'scanning', 'stored', 'rejected', 'expired', 'extracting', 'review', 'ready', 'failed')"
)
FAIL_REASONS = "('unreadable', 'too_complex', 'too_large', 'too_many_pages', 'no_results', 'needs_review')"
_POLICY = "USING (user_id = app_current_user_id()) WITH CHECK (user_id = app_current_user_id())"


def upgrade() -> None:
    op.drop_constraint("status_valid", "documents", type_="check")
    op.create_check_constraint("status_valid", "documents", f"status IN {NEW_STATUSES}")
    op.add_column("documents", sa.Column("fail_reason", sa.Text(), nullable=True))
    op.create_check_constraint(
        "fail_reason_valid", "documents", f"fail_reason IS NULL OR fail_reason IN {FAIL_REASONS}"
    )

    op.create_table(
        "exams",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("lab_name", sa.Text(), nullable=True),
        sa.Column("collected_at", sa.Date(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("review_reasons", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('review', 'ready')", name="exam_status_valid"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", name="uq_exams_document"),
    )
    op.create_index("ix_exams_user_collected", "exams", ["user_id", "collected_at"])
    op.create_table(
        "observations",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("exam_id", sa.Uuid(), nullable=False),
        sa.Column("analyte_slug", sa.Text(), nullable=True),
        sa.Column("name_text", sa.Text(), nullable=False),
        sa.Column("value_text", sa.Text(), nullable=False),
        sa.Column("value_num", sa.Numeric(), nullable=True),
        sa.Column("value_qualifier", sa.Text(), nullable=True),
        sa.Column("unit", sa.Text(), nullable=True),
        sa.Column("unit_canonical_value", sa.Numeric(), nullable=True),
        sa.Column("reference_text", sa.Text(), nullable=True),
        sa.Column("ref_low", sa.Numeric(), nullable=True),
        sa.Column("ref_high", sa.Numeric(), nullable=True),
        sa.Column("ref_source", sa.Text(), nullable=True),
        sa.Column("flag", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=False),
        sa.Column("source_page", sa.SmallInteger(), nullable=False),
        sa.Column("source_segment", sa.Integer(), nullable=False),
        sa.Column("source_bbox", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("review_reasons", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "value_qualifier IS NULL OR value_qualifier IN ('<', '<=', '>', '>=')", name="qualifier_valid"
        ),
        sa.CheckConstraint("ref_source IS NULL OR ref_source IN ('lab', 'catalog')", name="ref_source_valid"),
        sa.CheckConstraint("flag IS NULL OR flag IN ('high', 'low', 'abnormal')", name="flag_valid"),
        sa.CheckConstraint(
            "status IS NULL OR status IN ('normal', 'attention', 'abnormal', 'critical')", name="obs_status_valid"
        ),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence_range"),
        sa.ForeignKeyConstraint(["analyte_slug"], ["analytes.slug"]),
        sa.ForeignKeyConstraint(["exam_id"], ["exams.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_observations_exam", "observations", ["exam_id"])
    op.create_index("ix_observations_user_analyte", "observations", ["user_id", "analyte_slug"])
    op.create_table(
        "extraction_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("input_hash", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("attempts", sa.SmallInteger(), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False),
        sa.Column("ocr_pages", sa.SmallInteger(), nullable=False),
        sa.Column("cost_estimate", sa.Numeric(10, 6), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('ok', 'needs_review', 'empty', 'too_long', 'cached')", name="extraction_outcome_valid"
        ),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_extraction_runs_user_hash", "extraction_runs", ["user_id", "input_hash"])
    op.create_index("ix_extraction_runs_document", "extraction_runs", ["document_id"])
    _secure()


def _secure() -> None:
    """RLS por pessoa com FORCE nas três tabelas, e privilégios mínimos.

    A API (hb_app) só lê; a correção de resultados pela pessoa entra com a sua própria migração (PR 8). O worker
    grava exames, resultados e execuções, e troca os de um documento numa nova extração. A exclusão do documento
    apaga tudo em cascata.
    """
    for table in ("exams", "observations", "extraction_runs"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY own_rows ON {table} {_POLICY}")
        op.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {table} FROM hb_app")
        op.execute(f"GRANT SELECT ON {table} TO hb_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON exams, observations TO hb_worker")
    op.execute("GRANT SELECT, INSERT ON extraction_runs TO hb_worker")
    op.execute("GRANT UPDATE (fail_reason) ON documents TO hb_worker")

    # O worker não lê `users` nem `profiles`: esta função devolve só o necessário para tirar a identificação do
    # laudo e escolher a faixa de referência, e só da pessoa declarada na transação (app.user_id).
    op.execute(
        """
        CREATE FUNCTION worker_person()
        RETURNS TABLE (display_name text, email text, birth_date_enc bytea, sex_at_birth text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            SELECT u.display_name, u.email, p.birth_date_enc, p.sex_at_birth
            FROM public.users u LEFT JOIN public.profiles p ON p.user_id = u.id
            WHERE u.id = public.app_current_user_id()
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION worker_person() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION worker_person() TO hb_worker")
    op.execute(
        "COMMENT ON FUNCTION worker_person() IS "
        "'Nome, e-mail, nascimento cifrado e sexo da pessoa declarada, para o worker tirar a identificação do laudo'"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS worker_person()")
    op.execute("REVOKE UPDATE (fail_reason) ON documents FROM hb_worker")
    op.drop_table("extraction_runs")
    op.drop_table("observations")
    op.drop_table("exams")
    op.drop_constraint("fail_reason_valid", "documents", type_="check")
    op.drop_column("documents", "fail_reason")
    op.drop_constraint("status_valid", "documents", type_="check")
    op.create_check_constraint("status_valid", "documents", f"status IN {OLD_STATUSES}")
