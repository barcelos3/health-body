"""Análise (Fase 4, PR 7): a série de cada analito, as tendências e as notas da pessoa.

Tudo aqui é leitura do que o worker calculou e gravou (`analyte_series`, `analyte_trends`, `score_snapshots`); a API
não recalcula nada, então a tela mostra exatamente o status e a nota da última análise. Valores na unidade canônica
do analito. As regras ainda estão em revisão clínica (`clinical_review`), e a tela diz isso.
"""

from __future__ import annotations

from collections import defaultdict
from functools import cache
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from starlette.exceptions import HTTPException

from health_body_api.catalog import CATEGORIES, Analyte, Catalog
from health_body_api.deps import Authed, get_authed
from health_body_api.routers_exams import get_catalog
from health_body_api.rules import Rules, load_rules
from health_body_api.schemas import (
    AnalyteRef,
    AnalyteSeriesOut,
    AnalyteTrendOut,
    CategoryScoreOut,
    ScoreHistoryPoint,
    ScoreOut,
    ScoresOut,
    SeriesPoint,
    TrendOut,
    TrendsOut,
)


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@cache
def get_rules() -> Rules:
    return load_rules()


router = APIRouter(prefix="/v1", tags=["analysis"], dependencies=[Depends(_no_store)])
AuthedDep = Annotated[Authed, Depends(get_authed, scope="function")]
CatalogDep = Annotated[Catalog, Depends(get_catalog)]
RulesDep = Annotated[Rules, Depends(get_rules)]

_TREND_COLS = (
    "count, first_day, first_value, last_day, last_value, change, change_pct, previous_change, slope_per_year, "
    "movement, direction, approaching, streak, streak_movement, signal, lab_changed, rules_version"
)


def _ref(a: Analyte) -> AnalyteRef:
    return AnalyteRef(
        slug=a.slug,
        name=a.name_pt,
        category=a.category,
        canonical_unit=a.canonical_unit,
        decimals=a.decimals,
        critical_low=a.critical.low if a.critical else None,
        critical_high=a.critical.high if a.critical else None,
    )


def _review(rules: Rules) -> Literal["pending", "reviewed"]:
    return rules.clinical_review


@router.get("/analytes/{slug}/series", response_model=AnalyteSeriesOut)
async def analyte_series(slug: str, auth: AuthedDep, catalog: CatalogDep, rules: RulesDep) -> AnalyteSeriesOut:
    """As coletas de um analito da pessoa, em ordem de data, com a faixa e o status de cada uma e a tendência.

    Entram só resultados de exames prontos, com data e número (visão `analyte_series`). Analito fora do catálogo:
    `404`. Sem coletas: lista vazia (a tela mostra "sem dados suficientes").
    """
    analyte = catalog.get(slug)
    if analyte is None:
        raise HTTPException(404, "Exame não encontrado")
    rows = (
        await auth.db.execute(
            text(
                "SELECT observation_id, exam_id, collected_at, value, value_qualifier, ref_low, ref_high, ref_source, "
                "status, status_side, lab_name FROM analyte_series WHERE analyte_slug = :a "
                "ORDER BY collected_at, observation_id"
            ),
            {"a": slug},
        )
    ).all()
    trend = (
        await auth.db.execute(text(f"SELECT {_TREND_COLS} FROM analyte_trends WHERE analyte_slug = :a"), {"a": slug})  # noqa: S608
    ).first()
    return AnalyteSeriesOut(
        analyte=_ref(analyte),
        points=[SeriesPoint.model_validate(r, from_attributes=True) for r in rows],
        trend=TrendOut.model_validate(trend, from_attributes=True) if trend is not None else None,
        rules_version=trend.rules_version if trend is not None else None,
        clinical_review=_review(rules),
    )


@router.get("/trends", response_model=TrendsOut)
async def trends(auth: AuthedDep, catalog: CatalogDep, rules: RulesDep) -> TrendsOut:
    """A tendência de cada analito com 2 coletas ou mais, com o status da última coleta (para a tela Tendências)."""
    rows = (
        await auth.db.execute(
            text(
                f"SELECT t.analyte_slug, {', '.join('t.' + c.strip() for c in _TREND_COLS.split(','))}, "  # noqa: S608
                "(SELECT s.status FROM analyte_series s WHERE s.analyte_slug = t.analyte_slug "
                "ORDER BY s.collected_at DESC, s.observation_id DESC LIMIT 1) AS last_status "
                "FROM analyte_trends t"
            )
        )
    ).all()
    out = []
    for r in rows:
        analyte = catalog.get(r.analyte_slug)
        if analyte is None:
            continue
        out.append(
            AnalyteTrendOut(
                **TrendOut.model_validate(r, from_attributes=True).model_dump(),
                analyte=_ref(analyte),
                last_status=r.last_status,
            )
        )
    out.sort(key=lambda t: (CATEGORIES.index(t.analyte.category), t.analyte.name))
    version = rows[0].rules_version if rows else None
    return TrendsOut(trends=out, rules_version=version, clinical_review=_review(rules))


@router.get("/scores", response_model=ScoresOut)
async def scores(auth: AuthedDep, rules: RulesDep) -> ScoresOut:
    """A nota geral e por categoria na coleta mais recente, com a cobertura e os resultados que mais pesaram, e o
    histórico por data de coleta (para o gráfico)."""
    rows = (
        await auth.db.execute(
            text(
                "SELECT collected_at, category, score, coverage, trend_adjust, top_observation_ids, rules_version "
                "FROM score_snapshots ORDER BY collected_at, category NULLS FIRST"
            )
        )
    ).all()
    by_day: dict[Any, list[Any]] = defaultdict(list)
    for r in rows:
        by_day[r.collected_at].append(r)
    history = []
    for day, items in by_day.items():
        overall = next((r for r in items if r.category is None), None)
        history.append(
            ScoreHistoryPoint(
                collected_at=day,
                score=overall.score if overall else None,
                categories={r.category: r.score for r in items if r.category is not None},
            )
        )
    current = None
    if by_day:
        day = max(by_day)
        items = by_day[day]
        overall = next((r for r in items if r.category is None), None)
        cats = sorted((r for r in items if r.category is not None), key=lambda r: CATEGORIES.index(r.category))
        current = ScoreOut(
            collected_at=day,
            score=overall.score if overall else None,
            coverage=overall.coverage if overall else 0,
            total_categories=len(CATEGORIES),
            top_observation_ids=list(overall.top_observation_ids) if overall else [],
            categories=[
                CategoryScoreOut(
                    category=r.category,
                    score=r.score,
                    analytes=r.coverage,
                    trend_adjust=r.trend_adjust,
                    top_observation_ids=list(r.top_observation_ids),
                )
                for r in cats
            ],
        )
    return ScoresOut(
        current=current,
        history=history,
        rules_version=rows[0].rules_version if rows else None,
        clinical_review=_review(rules),
    )
