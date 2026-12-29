"""Consentimento dos insights (Fase 4, PR 9; decisão D2)

O tipo `ai_insights` entra na lista de consentimentos aceitos. É separado de `ai_processing` porque os insights mandam
outro conteúdo (o resumo dos resultados) para outra finalidade; depende só de `health_data`.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-29 10:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "type_valid"  # vira ck_consents_type_valid pela convenção de nomes


def upgrade() -> None:
    op.drop_constraint(_NAME, "consents", type_="check")
    op.create_check_constraint(_NAME, "consents", "type IN ('terms', 'health_data', 'ai_processing', 'ai_insights')")


def downgrade() -> None:
    # A RLS vale até para o dono da tabela (FORCE); para apagar os aceites de todos, desliga só durante a migração.
    op.execute("ALTER TABLE consents NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE consents DISABLE ROW LEVEL SECURITY")
    op.execute("DELETE FROM consents WHERE type = 'ai_insights'")
    op.execute("ALTER TABLE consents ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE consents FORCE ROW LEVEL SECURITY")
    op.drop_constraint(_NAME, "consents", type_="check")
    op.create_check_constraint(_NAME, "consents", "type IN ('terms', 'health_data', 'ai_processing')")
