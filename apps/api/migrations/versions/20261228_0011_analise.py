"""Análise (Fase 4, PR 5): status nos resultados, notas por data, rodadas de análise e insights, série por analito

- `observations` ganha o lado da faixa (`status_side`), o motivo de não ter status (`status_reason`) e a versão das
  regras com que o status foi calculado (`rules_version`). O worker grava essas colunas e o `status`.
- `score_snapshots`: a nota geral (categoria nula) e a de cada categoria em cada data de coleta, com a cobertura e os
  resultados que mais pesaram. O worker troca todas as notas da pessoa a cada análise.
- `analysis_runs`: cada análise de uma pessoa (o que a disparou, a versão das regras e, quando houve insights, o
  modelo, o prompt, o hash da entrada, os tokens, o custo e o que foi descartado pelos guardrails).
- `insights`: o texto aprovado pelos guardrails, sempre com pelo menos uma evidência e com o texto curto (D9). A API
  só lê e apaga (desligar os insights apaga os já escritos, decisão D2).
- Apagar um resultado (exame excluído, nova leitura) apaga na hora os insights que o citavam, por gatilho; o worker
  recalcula as notas na análise seguinte.
- `analyte_series`: os resultados que entram na análise (exame pronto, com data, analito e número), em ordem de
  coleta. Visão com `security_invoker`, então a RLS das tabelas vale para quem consulta.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-28 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CATEGORIES = (
    "('hemograma', 'glicose', 'lipidios', 'figado', 'rins', 'tireoide', 'vitaminas-minerais', 'inflamacao', "
    "'eletrolitos')"
)
_POLICY = "USING (user_id = app_current_user_id()) WITH CHECK (user_id = app_current_user_id())"
_OBS_ANALYSIS = "status, status_side, status_reason, rules_version"


def upgrade() -> None:
    op.add_column("observations", sa.Column("status_side", sa.Text(), nullable=True))
    op.add_column("observations", sa.Column("status_reason", sa.Text(), nullable=True))
    op.add_column("observations", sa.Column("rules_version", sa.SmallInteger(), nullable=True))
    op.create_check_constraint(
        "status_side_valid", "observations", "status_side IS NULL OR status_side IN ('low', 'high')"
    )
    op.create_check_constraint(
        "status_reason_valid",
        "observations",
        "status_reason IS NULL OR status_reason IN ('no_range', 'not_numeric', 'ambiguous_qualifier')",
    )

    op.create_table(
        "score_snapshots",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("collected_at", sa.Date(), nullable=False),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("score", sa.Numeric(5, 2), nullable=True),
        sa.Column("coverage", sa.SmallInteger(), nullable=False),
        sa.Column("trend_adjust", sa.Numeric(5, 2), nullable=True),
        sa.Column("top_observation_ids", postgresql.ARRAY(sa.Uuid()), server_default="{}", nullable=False),
        sa.Column("rules_version", sa.SmallInteger(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(f"category IS NULL OR category IN {CATEGORIES}", name="snapshot_category_valid"),
        sa.CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="snapshot_score_range"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_score_snapshots_day ON score_snapshots (user_id, collected_at, category) "
        "NULLS NOT DISTINCT"
    )

    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("rules_version", sa.SmallInteger(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=True),
        sa.Column("input_hash", sa.Text(), nullable=True),
        sa.Column("tokens_in", sa.Integer(), server_default="0", nullable=False),
        sa.Column("tokens_out", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cost_estimate", sa.Numeric(10, 6), nullable=True),
        sa.Column("discarded", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("discard_reasons", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "trigger IN ('exam_confirmed', 'correction', 'exam_deleted', 'rules_changed', 'consent', 'refresh')",
            name="analysis_trigger_valid",
        ),
        sa.CheckConstraint(
            "outcome IN ('rules_only', 'insights', 'cached', 'no_valid_insights', 'provider_error')",
            name="analysis_outcome_valid",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_analysis_runs_user_created", "analysis_runs", ["user_id", "created_at"])
    op.create_index("ix_analysis_runs_user_hash", "analysis_runs", ["user_id", "input_hash"])

    op.create_table(
        "insights",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("analysis_run_id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("analyte_slug", sa.Text(), nullable=True),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("evidence_observation_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("questions_for_doctor", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("rules_version", sa.SmallInteger(), nullable=False),
        sa.Column("stale", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("scope IN ('analyte', 'exam', 'overall')", name="insight_scope_valid"),
        sa.CheckConstraint("severity IN ('info', 'attention', 'important')", name="insight_severity_valid"),
        sa.CheckConstraint("(scope = 'analyte') = (analyte_slug IS NOT NULL)", name="insight_analyte_scope"),
        sa.CheckConstraint("cardinality(evidence_observation_ids) >= 1", name="insight_has_evidence"),
        sa.CheckConstraint("char_length(title) BETWEEN 1 AND 80", name="insight_title_length"),
        sa.CheckConstraint("char_length(body) BETWEEN 1 AND 280", name="insight_body_length"),
        sa.CheckConstraint("cardinality(questions_for_doctor) <= 3", name="insight_questions_max"),
        sa.ForeignKeyConstraint(["analysis_run_id"], ["analysis_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["analyte_slug"], ["analytes.slug"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_insights_user", "insights", ["user_id", "created_at"])
    op.execute("CREATE INDEX ix_insights_evidence ON insights USING gin (evidence_observation_ids)")
    _secure()
    _trigger()
    _view()


def _secure() -> None:
    """RLS por pessoa com FORCE e privilégios mínimos. O worker calcula e grava; a API lê (e apaga insights)."""
    for table in ("score_snapshots", "analysis_runs", "insights"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY own_rows ON {table} {_POLICY}")
        op.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {table} FROM hb_app")
        op.execute(f"GRANT SELECT ON {table} TO hb_app")
    op.execute("GRANT DELETE ON insights TO hb_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON score_snapshots, insights TO hb_worker")
    op.execute("GRANT UPDATE (stale) ON insights TO hb_worker")
    op.execute("GRANT SELECT, INSERT ON analysis_runs TO hb_worker")
    op.execute(f"GRANT UPDATE ({_OBS_ANALYSIS}) ON observations TO hb_worker")


def _trigger() -> None:
    """Resultado apagado leva junto os insights que o citavam, antes de qualquer tela os mostrar sem a evidência.

    Roda como dono (SECURITY DEFINER) porque a exclusão pode vir em cascata de quem não apaga insights (a API ao
    excluir um documento); a RLS com FORCE continua valendo, e o filtro por `user_id` fica explícito.
    """
    op.execute(
        """
        CREATE FUNCTION drop_insights_without_evidence() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
        AS $$
        BEGIN
            DELETE FROM public.insights i
            USING (SELECT user_id, array_agg(id) AS ids FROM gone GROUP BY user_id) g
            WHERE i.user_id = g.user_id AND i.evidence_observation_ids && g.ids;
            RETURN NULL;
        END
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION drop_insights_without_evidence() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER observations_drop_insights AFTER DELETE ON observations "
        "REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION drop_insights_without_evidence()"
    )


def _view() -> None:
    op.execute(
        """
        CREATE VIEW analyte_series WITH (security_invoker = true) AS
        SELECT o.user_id, o.analyte_slug, a.category, e.collected_at, o.id AS observation_id, o.exam_id,
               o.unit_canonical_value AS value, o.value_qualifier, o.ref_low, o.ref_high, o.ref_source,
               o.status, o.status_side, e.lab_name
        FROM observations o
        JOIN exams e ON e.id = o.exam_id
        JOIN analytes a ON a.slug = o.analyte_slug
        WHERE e.status = 'ready' AND e.collected_at IS NOT NULL AND o.unit_canonical_value IS NOT NULL
        """
    )
    op.execute(
        "COMMENT ON VIEW analyte_series IS "
        "'Resultados que entram na análise da Fase 4: exame pronto, com data, analito e número'"
    )
    op.execute("GRANT SELECT ON analyte_series TO hb_app, hb_worker")


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS analyte_series")
    op.execute("DROP TRIGGER IF EXISTS observations_drop_insights ON observations")
    op.execute("DROP FUNCTION IF EXISTS drop_insights_without_evidence()")
    op.execute(f"REVOKE UPDATE ({_OBS_ANALYSIS}) ON observations FROM hb_worker")
    op.drop_table("insights")
    op.drop_table("analysis_runs")
    op.drop_table("score_snapshots")
    op.drop_constraint("status_reason_valid", "observations", type_="check")
    op.drop_constraint("status_side_valid", "observations", type_="check")
    op.drop_column("observations", "rules_version")
    op.drop_column("observations", "status_reason")
    op.drop_column("observations", "status_side")
