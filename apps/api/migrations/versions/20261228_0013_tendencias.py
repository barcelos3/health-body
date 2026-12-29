"""Tendência de cada analito (Fase 4, PR 7): o worker calcula e grava, a API lê

`analyte_trends`: uma linha por pessoa e analito com o que as telas mostram (variação, inclinação, direção, sequência
de coletas na mesma direção, laboratório diferente). O worker troca as linhas da pessoa a cada análise, na mesma
transação do status, então status e tendência nunca discordam. RLS com FORCE; a API só lê.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-28 19:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_POLICY = "USING (user_id = app_current_user_id()) WITH CHECK (user_id = app_current_user_id())"
_MOVEMENT = "('up', 'down', 'flat')"


def upgrade() -> None:
    op.create_table(
        "analyte_trends",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("analyte_slug", sa.Text(), nullable=False),
        sa.Column("count", sa.SmallInteger(), nullable=False),
        sa.Column("first_day", sa.Date(), nullable=False),
        sa.Column("first_value", sa.Numeric(), nullable=False),
        sa.Column("last_day", sa.Date(), nullable=False),
        sa.Column("last_value", sa.Numeric(), nullable=False),
        sa.Column("change", sa.Numeric(), nullable=False),
        sa.Column("change_pct", sa.Numeric(), nullable=True),
        sa.Column("previous_change", sa.Numeric(), nullable=True),
        sa.Column("slope_per_year", sa.Numeric(), nullable=True),
        sa.Column("movement", sa.Text(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=True),
        sa.Column("approaching", sa.Text(), nullable=True),
        sa.Column("streak", sa.SmallInteger(), nullable=False),
        sa.Column("streak_movement", sa.Text(), nullable=False),
        sa.Column("signal", sa.Boolean(), nullable=False),
        sa.Column("lab_changed", sa.Boolean(), nullable=False),
        sa.Column("rules_version", sa.SmallInteger(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(f"movement IN {_MOVEMENT}", name="trend_movement_valid"),
        sa.CheckConstraint(f"streak_movement IN {_MOVEMENT}", name="trend_streak_movement_valid"),
        sa.CheckConstraint(
            "direction IS NULL OR direction IN ('improving', 'stable', 'worsening')", name="trend_direction_valid"
        ),
        sa.CheckConstraint("approaching IS NULL OR approaching IN ('low', 'high')", name="trend_approaching_valid"),
        sa.CheckConstraint("count >= 2 AND streak BETWEEN 1 AND count", name="trend_counts_valid"),
        sa.ForeignKeyConstraint(["analyte_slug"], ["analytes.slug"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "analyte_slug"),
    )
    op.execute("ALTER TABLE analyte_trends ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE analyte_trends FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY own_rows ON analyte_trends {_POLICY}")
    op.execute("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON analyte_trends FROM hb_app")
    op.execute("GRANT SELECT ON analyte_trends TO hb_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON analyte_trends TO hb_worker")


def downgrade() -> None:
    op.drop_table("analyte_trends")
