"""Leituras paradas: o worker acha documentos que ficaram em `extracting` (worker reiniciado, provedor fora do ar)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-28 06:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION stuck_extractions(p_older_than interval, p_limit integer)
        RETURNS TABLE (user_id uuid, document_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            SELECT d.user_id, d.id FROM public.documents d
            WHERE d.status = 'extracting' AND d.updated_at < now() - p_older_than
            ORDER BY d.updated_at
            LIMIT p_limit
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION stuck_extractions(interval, integer) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION stuck_extractions(interval, integer) TO hb_worker")
    op.execute(
        "COMMENT ON FUNCTION stuck_extractions(interval, integer) IS "
        "'Só ids de documentos parados na leitura há tempo demais, para o worker reenfileirar'"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS stuck_extractions(interval, integer)")
