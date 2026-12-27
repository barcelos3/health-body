"""Catálogo de analitos: analitos e sinônimos, sem dado pessoal, só leitura para a API e o worker

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-27 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analytes",
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("loinc", sa.Text(), nullable=False),
        sa.Column("name_pt", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("canonical_unit", sa.Text(), nullable=False),
        sa.Column("decimals", sa.SmallInteger(), nullable=False),
        sa.Column("units", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("percent_of", sa.Text(), nullable=True),
        sa.Column("reference", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("critical_low", sa.Numeric(), nullable=True),
        sa.Column("critical_high", sa.Numeric(), nullable=True),
        sa.Column("plausible_min", sa.Numeric(), nullable=False),
        sa.Column("plausible_max", sa.Numeric(), nullable=False),
        sa.Column("clinical_review", sa.Text(), server_default="pending", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("decimals BETWEEN 0 AND 4", name="decimals_range"),
        sa.CheckConstraint("plausible_min < plausible_max", name="plausible_order"),
        sa.CheckConstraint("clinical_review IN ('pending', 'reviewed')", name="clinical_review_valid"),
        sa.PrimaryKeyConstraint("slug"),
        sa.UniqueConstraint("loinc"),
    )
    op.create_table(
        "analyte_synonyms",
        sa.Column("text_norm", sa.Text(), nullable=False),
        sa.Column("analyte_slug", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["analyte_slug"], ["analytes.slug"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("text_norm"),
    )
    op.create_index("ix_analyte_synonyms_analyte_slug", "analyte_synonyms", ["analyte_slug"])

    # Catálogo público: todos leem, só o dono (o script de carga, como hb_migrator) escreve. RLS com FORCE como nas
    # outras tabelas, para nenhuma tabela ficar fora da regra.
    for table in ("analytes", "analyte_synonyms"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY read_all ON {table} FOR SELECT USING (true)")
        op.execute(f"CREATE POLICY owner_writes ON {table} TO hb_migrator USING (true) WITH CHECK (true)")
        op.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {table} FROM hb_app")
        op.execute(f"GRANT SELECT ON {table} TO hb_app")
        op.execute(f"GRANT SELECT ON {table} TO hb_worker")


def downgrade() -> None:
    op.drop_table("analyte_synonyms")
    op.drop_table("analytes")
