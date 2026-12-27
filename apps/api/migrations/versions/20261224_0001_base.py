"""Base: função usada pelas políticas de RLS

Revision ID: 0001
Revises:
Create Date: 2026-12-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Id do usuário da transação atual, ou NULL se a API não o definiu (nesse caso as políticas
    # não deixam passar nenhuma linha). `current_setting(..., true)` não falha quando ausente.
    op.execute(
        """
        CREATE FUNCTION app_current_user_id() RETURNS uuid
        LANGUAGE sql STABLE PARALLEL SAFE
        AS $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$
        """
    )
    comment = "Usuário da transação (app.user_id), base das políticas de RLS"
    op.execute(f"COMMENT ON FUNCTION app_current_user_id() IS '{comment}'")


def downgrade() -> None:
    op.execute("DROP FUNCTION app_current_user_id()")
