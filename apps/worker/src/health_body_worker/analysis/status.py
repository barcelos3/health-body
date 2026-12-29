"""Status de um resultado por regra (Fase 4, tarefa 4.1; decisões D5, D6 e D12 do plano da Fase 4).

Entrada: o valor em unidade canônica (com o qualificador do laudo, como "< 0,5"), a faixa de referência e os limites
críticos do catálogo. Saída: `normal`, `attention`, `abnormal`, `critical` ou nenhum status, com o motivo.

1. **Faixa (D5):** a gravada no resultado (a do laudo, `lab`, ou a do catálogo, `catalog`); sem ela, a do catálogo
   para o sexo e a idade da pessoa; sem nenhuma, **sem status** (`no_range`), nunca "normal".
2. **Largura `W` (D6):** alto - baixo; numa faixa de um lado só, o próprio limite (LDL "abaixo de 130": W = 130).
3. **Crítico:** valor nos limites críticos do catálogo ou além deles (o limite conta como crítico). Sempre do
   catálogo, nunca do laudo.
4. **Fora da faixa:** até `abnormal_margin` vezes W fora, `attention`; mais que isso, `abnormal`. Os limites da faixa
   contam como dentro.
5. **Perto do limite:** dentro da faixa, a menos de `near_limit_margin` vezes W de um limite e com piora na direção
   dele (vem da tendência), `attention`. Sem piora informada, `normal`.
6. **Qualificador:** "< x" quer dizer qualquer valor até x; "> x", qualquer valor a partir de x. O status só sai se
   for o mesmo para todos os valores possíveis do lado de fora (usando o valor mais perto da faixa, o caso menos
   grave) ou se todos estiverem dentro. Se uma parte cair dentro e outra fora, fica sem status
   (`ambiguous_qualifier`): "< 5" numa faixa de 3 a 10 pode ser normal ou baixo.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from health_body_api.catalog import Analyte, Limits
from health_body_api.rules import StatusRules

Status = Literal["normal", "attention", "abnormal", "critical"]
Side = Literal["low", "high"]
NoStatus = Literal["no_range", "not_numeric", "ambiguous_qualifier"]
RefSource = Literal["lab", "catalog"]

SEVERITY: dict[Status, int] = {"normal": 0, "attention": 1, "abnormal": 2, "critical": 3}

_BELOW = ("<", "<=")
_EPS = 1e-9  # tolerância das comparações: 101,9 - 99 dá 2,9000000000000057 em ponto flutuante
_ABOVE = (">", ">=")


@dataclass(frozen=True)
class Reference:
    low: float | None
    high: float | None
    source: RefSource

    def __post_init__(self) -> None:
        if self.low is None and self.high is None:
            raise ValueError("a faixa precisa de pelo menos um limite")
        if self.low is not None and self.high is not None and self.low > self.high:
            raise ValueError("low maior que high")

    @property
    def width(self) -> float:
        """W da decisão D6. Uma faixa de um lado só no zero não tem escala: qualquer valor fora já é `abnormal`."""
        if self.low is not None and self.high is not None:
            return self.high - self.low
        bound = self.low if self.low is not None else self.high
        return abs(bound) if bound is not None else 0.0


@dataclass(frozen=True)
class StatusResult:
    status: Status | None
    side: Side | None = None  # de que lado da faixa (ou do limite crítico) o valor está
    reason: NoStatus | None = None  # por que não há status
    reference: Reference | None = None


def reference_for(
    analyte: Analyte | None,
    low: float | None,
    high: float | None,
    source: str | None,
    sex: str | None,
    age: int,
) -> Reference | None:
    """A faixa gravada no resultado; sem ela, a do catálogo para o sexo e a idade; sem nenhuma, `None`."""
    if (low is not None or high is not None) and source in ("lab", "catalog"):
        return Reference(low, high, source)  # type: ignore[arg-type]
    if analyte is None:
        return None
    catalog_range = analyte.reference_for(sex, age)
    return None if catalog_range is None else Reference(catalog_range.low, catalog_range.high, "catalog")


def _within(distance: float, limit: float) -> bool:
    return distance <= limit + _EPS * max(1.0, abs(limit))


def _interval(value: float, qualifier: str | None) -> tuple[float, float]:
    if qualifier in _BELOW:
        return -math.inf, value
    if qualifier in _ABOVE:
        return value, math.inf
    return value, value


def classify(
    value: float | None,
    qualifier: str | None,
    reference: Reference | None,
    critical: Limits | None,
    rules: StatusRules,
    *,
    worsening: bool = False,
) -> StatusResult:
    """Status do resultado. `worsening`: a tendência mostra o valor indo na direção do limite mais perto."""
    if value is None or not math.isfinite(value):
        return StatusResult(None, reason="not_numeric", reference=reference)
    lo, hi = _interval(value, qualifier)

    if critical is not None:
        if critical.low is not None and hi <= critical.low:
            return StatusResult("critical", "low", reference=reference)
        if critical.high is not None and lo >= critical.high:
            return StatusResult("critical", "high", reference=reference)

    if reference is None:
        return StatusResult(None, reason="no_range")
    low = reference.low if reference.low is not None else -math.inf
    high = reference.high if reference.high is not None else math.inf
    margin = rules.abnormal_margin * reference.width

    if lo > high:
        return StatusResult("attention" if _within(lo - high, margin) else "abnormal", "high", reference=reference)
    if hi < low:
        return StatusResult("attention" if _within(low - hi, margin) else "abnormal", "low", reference=reference)
    if lo < low or hi > high:
        return StatusResult(None, reason="ambiguous_qualifier", reference=reference)

    if worsening and lo == hi:
        near = rules.near_limit_margin * reference.width
        to_high, to_low = high - value, value - low
        if _within(to_high, near) and to_high <= to_low:
            return StatusResult("attention", "high", reference=reference)
        if _within(to_low, near):
            return StatusResult("attention", "low", reference=reference)
    return StatusResult("normal", reference=reference)
