"""Documentos parados: o worker acha os que ficaram para trás (fila fora do ar, worker reiniciado) e os reenfileira

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-27 21:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION stuck_documents(p_uploaded interval, p_scanning interval, p_limit integer)
        RETURNS TABLE (user_id uuid, document_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
            SELECT d.user_id, d.id FROM public.documents d
            WHERE (d.status = 'uploaded' AND d.uploaded_at < now() - p_uploaded)
               OR (d.status = 'scanning' AND d.updated_at < now() - p_scanning)
            ORDER BY d.updated_at
            LIMIT p_limit
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION stuck_documents(interval, interval, integer) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION stuck_documents(interval, interval, integer) TO hb_worker")
    op.execute(
        "COMMENT ON FUNCTION stuck_documents(interval, interval, integer) IS "
        "'Só ids de documentos enviados ou em verificação há tempo demais, para o worker reenfileirar'"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS stuck_documents(interval, interval, integer)")
