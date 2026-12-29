"""Reprocessamento pela versão das regras (Fase 4, PR 6; decisão D11)

- `rules_rollouts`: as versões de `catalog/rules/` que o worker já mandou aplicar a todo mundo. Sem dados de pessoas
  (só o número da versão, a data e quantas pessoas), mas com RLS e FORCE como toda tabela, e políticas explícitas:
  o worker lê, grava e atualiza a contagem; a API não enxerga. Versão nova sem linha aqui: a varredura enfileira a análise de
  todas as pessoas com documento pronto e grava a linha (uma vez só, `ON CONFLICT DO NOTHING`).
- `analysis_users(depois_de, limite)`: só os ids das pessoas com documento pronto, em páginas. `SECURITY DEFINER`
  porque o worker não lê os documentos de todo mundo; lê `documents`, que não tem FORCE (o dono enxerga).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-28 17:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rules_rollouts",
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("users", sa.Integer(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("version"),
    )
    op.execute("ALTER TABLE rules_rollouts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE rules_rollouts FORCE ROW LEVEL SECURITY")
    op.execute("CREATE POLICY worker_all ON rules_rollouts TO hb_worker USING (true) WITH CHECK (true)")
    op.execute("CREATE POLICY owner_all ON rules_rollouts TO hb_migrator USING (true) WITH CHECK (true)")
    op.execute("REVOKE ALL ON rules_rollouts FROM hb_app")
    op.execute("GRANT SELECT, INSERT ON rules_rollouts TO hb_worker")
    op.execute("GRANT UPDATE (users) ON rules_rollouts TO hb_worker")
    op.execute(
        """
        CREATE FUNCTION analysis_users(p_after uuid, p_limit integer)
        RETURNS TABLE (user_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            SELECT DISTINCT d.user_id FROM public.documents d
            WHERE d.status = 'ready' AND (p_after IS NULL OR d.user_id > p_after)
            ORDER BY d.user_id
            LIMIT p_limit
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION analysis_users(uuid, integer) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION analysis_users(uuid, integer) TO hb_worker")
    op.execute(
        "COMMENT ON FUNCTION analysis_users(uuid, integer) IS "
        "'Só ids das pessoas com documento pronto, em páginas, para reprocessar a análise com regras novas'"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS analysis_users(uuid, integer)")
    op.drop_table("rules_rollouts")
