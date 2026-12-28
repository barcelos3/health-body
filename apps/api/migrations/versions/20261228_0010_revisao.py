"""Revisão pela pessoa (Fase 3, PR 8): a API corrige e confirma resultados, sem poder criar nem apagar.

O `hb_app` ganha UPDATE só nas colunas que a correção e a confirmação mudam. O que veio do laudo (`name_text`,
`value_text`, `reference_text`, página, caixa, confiança) continua só do worker: é a evidência da leitura.
`observations.corrected_at` marca o valor corrigido pela pessoa.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-28 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OBS = (
    "analyte_slug, value_num, value_qualifier, unit, unit_canonical_value, ref_low, ref_high, ref_source, "
    "review_reasons, confirmed_at, corrected_at"
)
_EXAM = "collected_at, status, review_reasons, confirmed_at"


def upgrade() -> None:
    op.add_column("observations", sa.Column("corrected_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(f"GRANT UPDATE ({_OBS}) ON observations TO hb_app")
    op.execute(f"GRANT UPDATE ({_EXAM}) ON exams TO hb_app")


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE ({_EXAM}) ON exams FROM hb_app")
    op.execute(f"REVOKE UPDATE ({_OBS}) ON observations FROM hb_app")
    op.drop_column("observations", "corrected_at")
