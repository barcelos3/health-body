"""Pontuação de saúde de 0 a 100 (Fase 4, tarefa 4.4; decisão D8 do plano da Fase 4).

1. **Resultado:** 100 dentro da faixa; logo fora, `boundary` (70); em linha reta até `quarter` (40) a 25% de W fora e
   até `far` (20) a 100% de W fora, onde fica; crítico, `critical` (10). Sem status (sem faixa, sem número ou
   qualificador que não decide), o resultado não entra.
2. **Analito:** média das notas das coletas dos últimos `window_days`, com peso `exp(-dias / tau_days)` contado da
   data da nota: coletas recentes pesam mais.
3. **Categoria:** média das notas dos analitos, com o peso de relevância de cada um (`weights`; sem peso, 1), mais o
   ajuste pela tendência: (analitos melhorando - piorando) / analitos, vezes `trend_adjust_max`. Só com pelo menos
   `min_analytes` analitos na janela; senão, "sem dados suficientes".
4. **Geral:** média das categorias com nota, só com pelo menos `min_categories`; a cobertura diz quantas das 9.
5. **Explicação:** cada nota traz os resultados que mais a puxaram para baixo (no máximo 3), para a tela mostrar.
6. **Histórico:** a nota é calculada em cada data de coleta, só com o que existia até ela.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from health_body_api.catalog import CATEGORIES, Limits
from health_body_api.rules import Rules, ScoreRules
from health_body_worker.analysis.status import Reference, StatusResult, classify
from health_body_worker.analysis.trend import Point, compute

TOP = 3  # resultados na explicação de cada nota


def result_score(value: float | None, status: StatusResult, rules: ScoreRules) -> float | None:
    """Nota de um resultado já classificado. `None` quando não há status."""
    if status.status is None:
        return None
    if status.status == "critical":
        return rules.critical
    if status.status == "normal":
        return 100.0
    ref = status.reference
    if value is None or ref is None:  # fora da faixa sempre tem número e faixa; defesa contra uso errado
        return None
    gap = value - ref.high if status.side == "high" and ref.high is not None else (ref.low or 0) - value
    d = 1.0 if ref.width == 0 else max(gap, 0.0) / ref.width
    if d <= 0.25:
        return rules.boundary - (rules.boundary - rules.quarter) * d / 0.25
    return max(rules.far, rules.quarter - (rules.quarter - rules.far) * (d - 0.25) / 0.75)


@dataclass(frozen=True)
class Result:
    """Um resultado confirmado, com o que a pontuação precisa."""

    observation_id: str
    analyte: str
    category: str
    day: date
    value: float | None
    qualifier: str | None
    reference: Reference | None
    critical: Limits | None
    lab: str | None = None


@dataclass(frozen=True)
class CategoryScore:
    category: str
    score: float | None  # `None`: sem dados suficientes
    analytes: int  # analitos com nota na janela
    trend_adjust: float
    top_observation_ids: tuple[str, ...]


@dataclass(frozen=True)
class OverallScore:
    as_of: date
    score: float | None
    coverage: int  # categorias com nota
    total_categories: int
    categories: dict[str, CategoryScore] = field(default_factory=dict)
    top_observation_ids: tuple[str, ...] = ()


def _order(r: Result) -> tuple[date, str]:
    """Ordem das coletas; no mesmo dia, pelo id, para o resultado não depender da ordem da entrada."""
    return r.day, r.observation_id


def classify_series(results: list[Result], rules: Rules) -> dict[str, StatusResult]:
    """Status de cada resultado, com a tendência das coletas do mesmo analito até ele (para "perto do limite")."""
    ordered = sorted(results, key=_order)
    out: dict[str, StatusResult] = {}
    for r in ordered:
        points = [
            Point(o.day, o.value, o.qualifier is not None, o.lab)
            for o in ordered
            if o.analyte == r.analyte and _order(o) <= _order(r) and o.value is not None
        ]
        trend = compute(points, r.reference, rules.trend)
        approaching = trend.approaching if trend is not None else None
        out[r.observation_id] = classify(
            r.value, r.qualifier, r.reference, r.critical, rules.status, approaching=approaching
        )
    return out


def _weight(day: date, as_of: date, tau: float) -> float:
    return math.exp(-(as_of - day).days / tau)


def score_as_of(results: list[Result], as_of: date, rules: Rules) -> OverallScore:
    """Notas com as coletas até `as_of`, dentro da janela."""
    sr = rules.score
    start = as_of - timedelta(days=sr.window_days)
    window = [r for r in results if start <= r.day <= as_of]

    scored: dict[str, list[tuple[Result, float]]] = defaultdict(list)
    statuses = classify_series(window, rules)
    for r in sorted(window, key=_order):
        s = result_score(r.value, statuses[r.observation_id], sr)
        if s is not None:
            scored[r.analyte].append((r, s))

    by_category: dict[str, list[tuple[str, float, float, list[tuple[Result, float]]]]] = defaultdict(list)
    for analyte, items in sorted(scored.items()):
        weights = [_weight(r.day, as_of, sr.tau_days) for r, _ in items]
        analyte_score = sum(w * s for w, (_, s) in zip(weights, items, strict=True)) / sum(weights)
        category = items[0][0].category
        latest = max(items, key=lambda it: _order(it[0]))[0]
        points = [Point(r.day, r.value, r.qualifier is not None) for r, _ in items if r.value is not None]
        trend = compute(points, latest.reference, rules.trend)
        direction = trend.direction if trend is not None else None
        tilt = 1.0 if direction == "improving" else -1.0 if direction == "worsening" else 0.0
        by_category[category].append((analyte, analyte_score, tilt, items))

    categories: dict[str, CategoryScore] = {}
    for category in CATEGORIES:
        analytes = by_category.get(category, [])
        if len(analytes) < sr.min_analytes:
            categories[category] = CategoryScore(category, None, len(analytes), 0.0, ())
            continue
        rel = [sr.weights.get(a, 1.0) for a, *_ in analytes]
        base = sum(w * s for w, (_, s, _, _) in zip(rel, analytes, strict=True)) / sum(rel)
        adjust = sr.trend_adjust_max * sum(t for _, _, t, _ in analytes) / len(analytes)
        worst = sorted(((s, r) for *_, items in analytes for r, s in items), key=lambda x: (x[0], _order(x[1])))
        top = tuple(r.observation_id for s, r in worst if s < 100)[:TOP]
        categories[category] = CategoryScore(category, min(100.0, max(0.0, base + adjust)), len(analytes), adjust, top)

    with_score = [c for c in categories.values() if c.score is not None]
    overall = None
    top_all: tuple[str, ...] = ()
    if len(with_score) >= sr.min_categories:
        overall = sum(c.score for c in with_score if c.score is not None) / len(with_score)
        ranked = sorted(with_score, key=lambda c: c.score if c.score is not None else 100)
        top_all = tuple(i for c in ranked for i in c.top_observation_ids)[:TOP]
    return OverallScore(as_of, overall, len(with_score), len(CATEGORIES), categories, top_all)


def history(results: list[Result], rules: Rules) -> list[OverallScore]:
    """A nota em cada data de coleta, da mais antiga para a mais nova."""
    return [score_as_of(results, day, rules) for day in sorted({r.day for r in results})]
