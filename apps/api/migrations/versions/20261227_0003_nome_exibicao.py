"""Nome de exibição do usuário (como quer ser chamado)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-27 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Opcional no banco (contas anteriores não têm); a API o exige no cadastro.
    op.add_column("users", sa.Column("display_name", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_users_display_name_length"), "users", "char_length(display_name) BETWEEN 1 AND 60"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_display_name_length"), "users", type_="check")
    op.drop_column("users", "display_name")
