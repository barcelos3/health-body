"""Fim da guarda dos dados de saúde depois de revogar o consentimento (Fase 6, PR 1, D7)

O termo diz que, revogado o consentimento de dados de saúde, os dados ficam guardados por 30 dias e depois são
excluídos, a menos que a pessoa aceite de novo. Até aqui nada excluía. Esta migração cria:

- `health_data_purges`: um agendamento por pessoa (vence em, apagado em). A API grava na revogação e apaga se a
  pessoa aceitar de novo antes do prazo. Só `ENABLE ROW LEVEL SECURITY`: o hb_app vê e grava só a própria linha;
  o dono (as funções abaixo) vê todas, porque `consents` força a RLS e não daria para listar quem revogou.
- `health_purges_due(limite)`: só os ids de quem venceu e ainda não foi apagado, para o worker.
- `purge_health_data(pessoa)`: confere de novo que venceu e que não há consentimento ativo, declara a pessoa
  (`app.user_id`, para as políticas das tabelas com FORCE valerem), apaga documentos (e, em cascata, exames,
  resultados, leituras e eventos), notas, tendências, insights e rodadas de análise, limpa os dados de saúde do
  perfil, grava `health_data_purged` na auditoria e devolve as chaves dos objetos para o worker remover. A conta, a
  chave da pessoa e o histórico de consentimentos ficam.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-30 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "health_data_purges",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_index(
        "ix_health_data_purges_due", "health_data_purges", ["due_at"], postgresql_where=sa.text("purged_at IS NULL")
    )
    op.execute("ALTER TABLE health_data_purges ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY own_row ON health_data_purges "
        "USING (user_id = app_current_user_id()) WITH CHECK (user_id = app_current_user_id())"
    )
    op.execute("REVOKE ALL ON health_data_purges FROM hb_app, hb_worker")
    op.execute("GRANT SELECT, INSERT, UPDATE (due_at, purged_at), DELETE ON health_data_purges TO hb_app")

    # Quem já revogou entra na fila com a mesma conta da tela (revogado em + 30 dias, `HB_HEALTH_DATA_RETENTION_DAYS`).
    # `consents` força a RLS até para o dono; desliga só aqui.
    op.execute("ALTER TABLE consents NO FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        INSERT INTO health_data_purges (user_id, due_at)
        SELECT c.user_id, max(c.revoked_at) + interval '30 days'
        FROM consents c
        WHERE c.type = 'health_data'
          AND NOT EXISTS (
            SELECT 1 FROM consents a WHERE a.user_id = c.user_id AND a.type = 'health_data' AND a.revoked_at IS NULL
          )
        GROUP BY c.user_id
        """
    )
    op.execute("ALTER TABLE consents FORCE ROW LEVEL SECURITY")

    op.execute(
        """
        CREATE FUNCTION health_purges_due(p_limit integer)
        RETURNS TABLE (user_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
        AS $$
            SELECT p.user_id FROM public.health_data_purges p
            WHERE p.purged_at IS NULL AND p.due_at <= now()
            ORDER BY p.due_at
            LIMIT p_limit
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION purge_health_data(p_user uuid)
        RETURNS TABLE (storage_key text, quarantine_key text)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
        AS $$
        DECLARE
            v_docs integer;
        BEGIN
            -- As políticas das tabelas com FORCE passam a valer para esta pessoa, e só para ela.
            PERFORM set_config('app.user_id', p_user::text, true);
            IF NOT EXISTS (
                SELECT 1 FROM public.health_data_purges p
                WHERE p.user_id = p_user AND p.purged_at IS NULL AND p.due_at <= now()
            ) THEN
                RETURN;
            END IF;
            IF EXISTS (SELECT 1 FROM public.consents c WHERE c.type = 'health_data' AND c.revoked_at IS NULL) THEN
                -- Aceitou de novo e a API não cancelou (não deveria acontecer): não apaga e tira da fila.
                DELETE FROM public.health_data_purges WHERE user_id = p_user;
                RETURN;
            END IF;

            SELECT count(*) INTO v_docs FROM public.documents d WHERE d.user_id = p_user;
            DELETE FROM public.insights WHERE user_id = p_user;
            DELETE FROM public.analysis_runs WHERE user_id = p_user;
            DELETE FROM public.score_snapshots WHERE user_id = p_user;
            DELETE FROM public.analyte_trends WHERE user_id = p_user;
            UPDATE public.profiles
               SET birth_date_enc = NULL, sex_at_birth = NULL, height_cm = NULL, weight_kg = NULL, updated_at = now()
             WHERE user_id = p_user;
            INSERT INTO public.audit_logs (user_id, actor, action, resource)
            VALUES (p_user, 'system', 'health_data_purged', v_docs || ' documentos');
            UPDATE public.health_data_purges SET purged_at = now() WHERE user_id = p_user;
            -- Documentos por último: em cascata somem exames, resultados, leituras e eventos de processamento.
            RETURN QUERY
                WITH gone AS (
                    DELETE FROM public.documents d WHERE d.user_id = p_user
                    RETURNING d.storage_key, d.quarantine_key
                )
                SELECT g.storage_key, g.quarantine_key FROM gone g;
        END
        $$
        """
    )
    for fn in ("health_purges_due(integer)", "purge_health_data(uuid)"):
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO hb_worker")
    op.execute(
        "COMMENT ON FUNCTION health_purges_due(integer) IS "
        "'Só ids de quem revogou os dados de saúde há mais de 30 dias e ainda não teve os dados apagados'"
    )
    op.execute(
        "COMMENT ON FUNCTION purge_health_data(uuid) IS "
        "'Apaga os dados de saúde de uma pessoa cujo prazo venceu (confere de novo) e devolve as chaves dos objetos'"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS purge_health_data(uuid)")
    op.execute("DROP FUNCTION IF EXISTS health_purges_due(integer)")
    op.drop_index("ix_health_data_purges_due", table_name="health_data_purges")
    op.drop_table("health_data_purges")
