"""Códigos de recuperação passam a usar argon2id com sal (ASVS 6.5.2)

Os códigos guardados com SHA-256 não podem ser convertidos (não se conhece o código em claro), então são apagados:
quem tinha MFA ativo gera códigos novos em Segurança. O MFA em si continua ativo.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-27 12:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A RLS vale até para o dono da tabela (FORCE); para apagar todas as linhas, desliga só durante a migração.
    op.execute("ALTER TABLE mfa_recovery_codes NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE mfa_recovery_codes DISABLE ROW LEVEL SECURITY")
    op.execute("DELETE FROM mfa_recovery_codes")
    op.execute("ALTER TABLE mfa_recovery_codes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE mfa_recovery_codes FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    # Hashes argon2 não voltam a SHA-256; os códigos novos continuam válidos só com o código novo.
    pass
