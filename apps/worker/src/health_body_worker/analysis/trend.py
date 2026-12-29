"""Tendência de um analito ao longo das coletas (Fase 4, tarefa 4.3; decisão D7 do plano da Fase 4).

Entrada: as coletas do mesmo analito, em unidade canônica, e a faixa da coleta mais recente. Saída: o que as telas
Exame / LDL e Tendências mostram.

1. **Série:** coletas em ordem de data. Valores com qualificador ("< 0,5") ficam fora da conta, porque não são um
   número exato; continuam no histórico.
2. **Variação:** da primeira para a última coleta (absoluta e em %) e da penúltima para a última ("+5 vs. exame
   anterior").
3. **Inclinação:** com 3 coletas ou mais, Theil-Sen (mediana das inclinações entre todos os pares), por ano. Um
   valor fora do padrão não muda a direção. Com 2, a reta entre elas.
4. **Estável:** a variação no período pela reta (inclinação vezes a duração) menor que `stable_margin` vezes W, a
   largura da faixa (sem faixa, a média dos valores).
5. **Direção em relação à faixa:** faixa de dois lados, chegar mais perto do centro é melhorar; só limite de cima
   ("abaixo de 130"), subir é piorar; só limite de baixo ("acima de 40"), descer é piorar. Sem faixa, sem direção.
6. **Aproximando:** o limite para onde a reta vai (`high` subindo, `low` descendo), se a faixa tiver esse limite. O
   status usa isso para "perto do limite e piorando".
7. **Sequência:** quantas coletas seguidas, até a última, foram na mesma direção. Passos menores que
   `step_flat_margin` vezes W não contam como subida nem descida e quebram a sequência. A partir de `streak_min`,
   o board Tendências mostra "Subindo há N coletas".
8. **Laboratórios:** se a série mistura laboratórios, `lab_changed` avisa ("Novo laboratório"); os valores não são
   ajustados.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from statistics import median
from typing import Literal

from health_body_api.rules import TrendRules
from health_body_worker.analysis.status import Reference, Side

Movement = Literal["up", "down", "flat"]
Direction = Literal["improving", "stable", "worsening"]

DAYS_PER_YEAR = 365.25


@dataclass(frozen=True)
class Point:
    day: date
    value: float
    qualified: bool = False  # o laudo trouxe "<" ou ">": fora da conta
    lab: str | None = None


@dataclass(frozen=True)
class Trend:
    count: int  # coletas usadas na conta
    first: Point
    last: Point
    change: float  # última menos primeira
    change_pct: float | None  # em % da primeira; sem número quando a primeira é zero
    previous_change: float | None  # última menos penúltima
    slope_per_year: float | None  # Theil-Sen, com 3 coletas ou mais
    movement: Movement
    direction: Direction | None  # em relação à faixa; sem faixa, `None`
    approaching: Side | None
    streak: int  # coletas seguidas na mesma direção até a última (1 quando o último passo não conta)
    streak_movement: Movement
    signal: bool  # sequência de `streak_min` coletas ou mais
    lab_changed: bool


def theil_sen(xs: list[float], ys: list[float]) -> tuple[float, float] | None:
    """Inclinação e intercepto de Theil-Sen. Pares com o mesmo x ficam de fora; sem nenhum par, `None`."""
    slopes = [
        (ys[j] - ys[i]) / (xs[j] - xs[i]) for i in range(len(xs)) for j in range(i + 1, len(xs)) if xs[j] != xs[i]
    ]
    if not slopes:
        return None
    slope = median(slopes)
    return slope, median(y - slope * x for x, y in zip(xs, ys, strict=True))


def _distance_to_target(value: float, reference: Reference) -> float:
    """Quanto o valor está longe de onde deveria estar (quanto menor, melhor)."""
    if reference.low is not None and reference.high is not None:
        return abs(value - (reference.low + reference.high) / 2)
    if reference.high is not None:
        return value  # só limite de cima: quanto mais baixo, melhor
    return -value  # só limite de baixo: quanto mais alto, melhor


def compute(points: list[Point], reference: Reference | None, rules: TrendRules) -> Trend | None:
    """Tendência das coletas, ou `None` com menos de 2 coletas com número exato."""
    series = sorted((p for p in points if not p.qualified), key=lambda p: p.day)
    if len(series) < 2:
        return None
    first, last = series[0], series[-1]
    values = [p.value for p in series]
    scale = reference.width if reference is not None and reference.width > 0 else abs(sum(values) / len(values))
    stable = rules.stable_margin * scale
    flat = rules.step_flat_margin * scale

    xs = [float((p.day - first.day).days) for p in series]
    fit = theil_sen(xs, values) if len(series) >= 3 else None
    if fit is not None:
        slope, intercept = fit
        start, end = intercept, intercept + slope * xs[-1]
    else:
        slope = None
        start, end = first.value, last.value
    span = end - start
    movement: Movement = "flat" if abs(span) <= stable else ("up" if span > 0 else "down")

    direction: Direction | None = None
    approaching: Side | None = None
    if reference is not None:
        if movement == "flat":
            direction = "stable"
        else:
            closer = _distance_to_target(end, reference) < _distance_to_target(start, reference)
            direction = "improving" if closer else "worsening"
            if movement == "up" and reference.high is not None:
                approaching = "high"
            elif movement == "down" and reference.low is not None:
                approaching = "low"

    streak: int = 1
    streak_movement: Movement = "flat"
    for prev, cur in zip(reversed(values[:-1]), reversed(values[1:]), strict=True):
        step = cur - prev
        step_movement: Movement = "flat" if abs(step) <= flat else ("up" if step > 0 else "down")
        if step_movement == "flat" or (streak > 1 and step_movement != streak_movement):
            break
        streak, streak_movement = streak + 1, step_movement

    labs = {p.lab for p in series if p.lab}
    return Trend(
        count=len(series),
        first=first,
        last=last,
        change=last.value - first.value,
        change_pct=None if first.value == 0 else (last.value - first.value) / abs(first.value) * 100,
        previous_change=last.value - series[-2].value,
        slope_per_year=None if slope is None else slope * DAYS_PER_YEAR,
        movement=movement,
        direction=direction,
        approaching=approaching,
        streak=streak,
        streak_movement=streak_movement,
        signal=streak >= rules.streak_min,
        lab_changed=len(labs) > 1,
    )
