"""Exclusão da conta (Fase 6, PR 4, D2)

- `deletion_receipts`: o único rastro de uma conta excluída. Um identificador pseudônimo (HMAC do id da pessoa com uma
  chave do servidor), a data e quantos documentos havia. Sem e-mail, nome nem chave estrangeira. Serve para provar que
  o pedido foi atendido e para apagar de novo quem voltar num backup restaurado (runbook do PR 9). RLS ligada e
  nenhuma política: o hb_app e o hb_worker não leem nem gravam direto.
- `delete_account(pessoa, recibo)`: só para a própria pessoa declarada (`app.user_id`). Na mesma transação grava o
  recibo, apaga a chave da pessoa (`user_keys`, *crypto-shredding*: os PDFs ficam ilegíveis em qualquer cópia), a
  trilha de auditoria (que não tem chave estrangeira) e a conta, com tudo o que depende dela em cascata (sessões,
  consentimentos, perfil, documentos, exames, resultados, notas, insights, exportações). Devolve quantos documentos
  havia. Os objetos do armazenamento são apagados depois pelo worker (`health_body.delete_account_objects`).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-31 14:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "deletion_receipts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("subject", sa.LargeBinary(), nullable=False),
        sa.Column("documents", sa.Integer(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("octet_length(subject) = 32", name="receipt_subject_length"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("subject", name="uq_deletion_receipts_subject"),
    )
    op.execute("ALTER TABLE deletion_receipts ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON deletion_receipts FROM hb_app, hb_worker")

    op.execute(
        """
        CREATE FUNCTION delete_account(p_user uuid, p_subject bytea)
        RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
        AS $$
        DECLARE
            v_docs integer;
        BEGIN
            IF p_user IS NULL OR public.app_current_user_id() IS DISTINCT FROM p_user THEN
                RAISE EXCEPTION 'delete_account: só a própria pessoa' USING ERRCODE = '42501';
            END IF;
            SELECT count(*) INTO v_docs FROM public.documents d WHERE d.user_id = p_user;
            INSERT INTO public.deletion_receipts (subject, documents) VALUES (p_subject, v_docs)
                ON CONFLICT (subject) DO NOTHING;
            DELETE FROM public.user_keys WHERE user_id = p_user;
            DELETE FROM public.audit_logs WHERE user_id = p_user;
            DELETE FROM public.users WHERE id = p_user;
            RETURN v_docs;
        END
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION delete_account(uuid, bytea) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION delete_account(uuid, bytea) TO hb_app")
    op.execute(
        "COMMENT ON FUNCTION delete_account(uuid, bytea) IS "
        "'Exclui a conta da pessoa declarada: recibo pseudônimo, chave, auditoria e a conta em cascata'"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS delete_account(uuid, bytea)")
    op.drop_table("deletion_receipts")
