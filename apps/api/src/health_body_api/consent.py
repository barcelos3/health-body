"""Versões vigentes dos textos de consentimento (arquivos em catalog/consent/<tipo>/<versão>.md).

O cadastro só vale se o cliente confirmar a versão que mostrou ao usuário: mudou o texto, sobe a
versão aqui e quem ainda mostra a antiga recebe 409 e precisa recarregar.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

CURRENT_VERSIONS: dict[str, str] = {
    "terms": "2026-12-27",  # 2026-12-27: idade mínima de 18 anos
    "health_data": "2026-12",
    "ai_processing": "2026-12-28",  # 2026-12-28: processamento nos EUA, guarda de 30 dias, leitura automática
    "ai_insights": "2026-12-28",  # Fase 4: insights escritos pela IA a partir de um resumo sem identificação
}

# Tipos que o próprio usuário pode revogar pela API. Deixar de aceitar os termos é encerrar a conta (Fase 6).
REVOCABLE = ("health_data", "ai_processing", "ai_insights")
# Revogar um tipo revoga também os que dependem dele; aceitar um tipo exige os de que ele depende.
DEPENDS_ON: dict[str, str] = {"ai_processing": "health_data", "ai_insights": "health_data"}


async def has_active(s: AsyncSession, kind: str) -> bool:
    """Se o usuário da transação tem o consentimento ativo (qualquer versão)."""
    row = (await s.execute(text("SELECT 1 FROM consents WHERE type = :t AND revoked_at IS NULL"), {"t": kind})).first()
    return row is not None
