"""Versões vigentes dos textos de consentimento (arquivos em catalog/consent/<tipo>/<versão>.md).

O cadastro só vale se o cliente confirmar a versão que mostrou ao usuário: mudou o texto, sobe a
versão aqui e quem ainda mostra a antiga recebe 409 e precisa recarregar.
"""

CURRENT_VERSIONS: dict[str, str] = {
    "terms": "2026-12",
    "health_data": "2026-12",
    "ai_processing": "2026-12",
}
