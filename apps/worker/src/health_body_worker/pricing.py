"""Preço por token dos modelos, para o custo estimado de cada leitura (`extraction_runs.cost_estimate`, decisão D9).

Preços em USD por 1 milhão de tokens no deployment **Data Zone** (o de produção, ADR 0008), contexto curto, sem cache.
Fonte: API de preços do Azure (https://prices.azure.com/api/retail/prices, serviço "Foundry Models", eastus2),
consultada em 28/12/2026. Preço muda: atualize a tabela e a data junto. O nome que a API devolve vem com a data da
versão ("gpt-4.1-2025-04-14"), então vale o prefixo mais longo que casar. Modelo fora da tabela fica sem custo.
"""

from decimal import Decimal

PRICES_CHECKED = "2026-12-28"

# modelo: (entrada, saída) em USD por 1M de tokens
PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "gpt-4.1-mini": (Decimal("0.44"), Decimal("1.76")),
    "gpt-4.1": (Decimal("2.20"), Decimal("8.80")),
    "gpt-4o": (Decimal("2.75"), Decimal("11.00")),
    "gpt-5.4-mini": (Decimal("0.825"), Decimal("4.95")),
    "gpt-5.4": (Decimal("2.75"), Decimal("16.50")),
    "gpt-5.6-sol": (Decimal("4.40"), Decimal("22.00")),
}

_MILLION = Decimal(1_000_000)


def price_of(model: str | None) -> tuple[Decimal, Decimal] | None:
    if not model:
        return None
    name = model.lower()
    matches = [key for key in PRICES if name == key or name.startswith(f"{key}-")]
    return PRICES[max(matches, key=len)] if matches else None


def cost(model: str | None, tokens_in: int, tokens_out: int) -> Decimal | None:
    """Custo estimado em USD, com 6 casas; `None` para modelo sem preço na tabela."""
    price = price_of(model)
    if price is None:
        return None
    total = Decimal(tokens_in) * price[0] / _MILLION + Decimal(tokens_out) * price[1] / _MILLION
    return total.quantize(Decimal("0.000001"))
