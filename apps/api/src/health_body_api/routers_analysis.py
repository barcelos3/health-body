"""Análise (Fase 4, PRs 7 e 12a): a série de cada analito, as tendências, as notas e os insights da pessoa.

Tudo aqui é leitura do que o worker calculou e gravou (`analyte_series`, `analyte_trends`, `score_snapshots`); a API
não recalcula nada, então a tela mostra exatamente o status e a nota da última análise. Valores na unidade canônica
do analito. As regras ainda estão em revisão clínica (`clinical_review`), e a tela diz isso.

Insights: a API lê o que o worker escreveu e passou pelos guardrails (D9), com as evidências já resolvidas para a tela.
`POST /v1/insights/refresh` só pede uma rodada: o worker decide se chama o provedor (cache e intervalo, D10).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import cache
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from sqlalchemy import text
from starlette.exceptions import HTTPException

from health_body_api import consent
from health_body_api.analysis.status import Reference
from health_body_api.analysis.trend import Point, compute
from health_body_api.catalog import CATEGORIES, Analyte, Catalog
from health_body_api.config import Settings, get_settings
from health_body_api.deps import Authed, get_authed
from health_body_api.errors import problem, rate_limited
from health_body_api.queue import request_analysis
from health_body_api.reading_step import LAST_READ_EVENT, reading_step
from health_body_api.routers_exams import get_catalog
from health_body_api.rules import Rules, load_rules
from health_body_api.schemas import (
    AnalyteRef,
    AnalyteSeriesOut,
    AnalyteSummary,
    AnalyteTrendOut,
    CategoryScoreOut,
    CompareCounts,
    CompareItem,
    CompareOut,
    CompareSide,
    CriticalResult,
    DashboardExam,
    DashboardInsights,
    DashboardOut,
    DashboardResult,
    DashboardScore,
    InsightEvidence,
    InsightOut,
    InsightsOut,
    InsightsRefreshOut,
    MyAnalytesOut,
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
SettingsDep = Annotated[Settings, Depends(get_settings)]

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


# --- insights ---

_SEVERITY_ORDER = {"important": 0, "attention": 1, "info": 2}
_STATUS_WEIGHT = {"critical": 3, "abnormal": 2, "attention": 1}


async def _refresh_available_at(auth: Authed, settings: Settings) -> datetime | None:
    """Quando o worker volta a chamar o provedor para a pessoa (D10); `None` se já pode."""
    last = (
        await auth.db.execute(
            text(
                "SELECT max(created_at) FROM analysis_runs "
                "WHERE outcome IN ('insights', 'no_valid_insights', 'provider_error')"
            )
        )
    ).scalar()
    if last is None:
        return None
    at: datetime = last + timedelta(seconds=settings.insights_min_interval_seconds)
    return at if at > datetime.now(UTC) else None


@router.get("/insights", response_model=InsightsOut)
async def insights(
    auth: AuthedDep,
    catalog: CatalogDep,
    rules: RulesDep,
    settings: SettingsDep,
    analyte: Annotated[str | None, Query(max_length=64, pattern=r"^[a-z0-9-]+$")] = None,
) -> InsightsOut:
    """Os insights da pessoa (todos ou os de um analito), com as evidências resolvidas, e o que a tela Insights mostra
    em volta: se estão ligados, a base (coletas), quando foram atualizados, quando dá para atualizar e o aviso de
    valor crítico (texto fixo da tela). Insight com evidência que saiu da análise (exame voltou para revisão) some."""
    db = auth.db
    enabled = await consent.has_active(db, "ai_insights")
    rows = (
        await db.execute(
            text(
                "SELECT * FROM (SELECT i.id, i.scope, i.analyte_slug, i.severity, i.title, i.body, "
                "i.questions_for_doctor, i.evidence_observation_ids, i.stale, i.created_at, "
                "ARRAY(SELECT s.analyte_slug FROM analyte_series s "
                "WHERE s.observation_id = ANY(i.evidence_observation_ids)) AS evidence_slugs FROM insights i) x "
                "WHERE CAST(:a AS text) IS NULL OR analyte_slug = :a "
                "OR (scope <> 'analyte' AND :a = ANY(evidence_slugs)) "
                "ORDER BY created_at, id"
            ),
            {"a": analyte},
        )
    ).all()
    ids = sorted({o for r in rows for o in r.evidence_observation_ids})
    evidence = {
        e.observation_id: e
        for e in (
            await db.execute(
                text(
                    "SELECT observation_id, exam_id, analyte_slug, collected_at, value, value_qualifier, status, "
                    "status_side FROM analyte_series WHERE observation_id = ANY(:ids)"
                ),
                {"ids": ids},
            )
        ).all()
    }
    out: list[InsightOut] = []
    for r in rows:
        cited = [evidence[o] for o in r.evidence_observation_ids if o in evidence]
        refs = [(e, catalog.get(e.analyte_slug)) for e in cited]
        items = [
            InsightEvidence(
                observation_id=e.observation_id,
                exam_id=e.exam_id,
                analyte=_ref(a),
                collected_at=e.collected_at,
                value=e.value,
                value_qualifier=e.value_qualifier,
                status=e.status,
                status_side=e.status_side,
            )
            for e, a in refs
            if a is not None
        ]
        if len(items) != len(r.evidence_observation_ids):
            continue  # alguma evidência saiu da análise: o texto pode não valer mais
        subject = catalog.get(r.analyte_slug) if r.analyte_slug else None
        out.append(
            InsightOut(
                id=r.id,
                scope=r.scope,
                analyte=_ref(subject) if subject else None,
                severity=r.severity,
                title=r.title,
                body=r.body,
                questions_for_doctor=list(r.questions_for_doctor),
                evidence=sorted(items, key=lambda e: (e.collected_at, str(e.observation_id))),
                stale=r.stale,
                created_at=r.created_at,
            )
        )
    # Mais importante primeiro; na mesma severidade, o que cita o resultado em pior estado (o crítico antes).
    out.sort(
        key=lambda i: (_SEVERITY_ORDER[i.severity], -max(_STATUS_WEIGHT.get(e.status or "", 0) for e in i.evidence))
    )
    basis = (
        await db.execute(
            text(
                "SELECT count(DISTINCT collected_at) AS n, min(collected_at) AS lo, max(collected_at) AS hi "
                "FROM analyte_series"
            )
        )
    ).one()
    updated = (
        await db.execute(text("SELECT max(created_at) FROM analysis_runs WHERE outcome IN ('insights', 'cached')"))
    ).scalar()
    critical_rows = (
        await db.execute(
            text(
                "SELECT * FROM (SELECT DISTINCT ON (analyte_slug) analyte_slug, value, value_qualifier, status, "
                "status_side, collected_at FROM analyte_series ORDER BY analyte_slug, collected_at DESC, "
                "observation_id DESC) last WHERE status = 'critical'"
            )
        )
    ).all()
    critical = [
        CriticalResult(
            analyte=_ref(a),
            value=c.value,
            value_qualifier=c.value_qualifier,
            status_side=c.status_side,
            collected_at=c.collected_at,
        )
        for c in critical_rows
        if (a := catalog.get(c.analyte_slug)) is not None and (analyte is None or a.slug == analyte)
    ]
    return InsightsOut(
        enabled=enabled,
        insights=out,
        collections=basis.n,
        first_collected_at=basis.lo,
        last_collected_at=basis.hi,
        updated_at=updated,
        refresh_available_at=await _refresh_available_at(auth, settings) if enabled else None,
        critical=critical,
        clinical_review=_review(rules),
    )


@router.post(
    "/insights/refresh",
    response_model=InsightsRefreshOut,
    status_code=202,
    responses={409: {"description": "Insights desligados"}, 429: {"description": "Cedo demais"}},
)
async def refresh_insights(
    auth: AuthedDep, settings: SettingsDep, request: Request, background: BackgroundTasks
) -> InsightsRefreshOut | Response:
    """Pede uma rodada de insights. Exige o consentimento `ai_insights` (`409 consent_required`) e respeita o
    intervalo do provedor por pessoa (`429 insights_refresh_too_soon`, com `Retry-After`). Com o mesmo resumo, o
    worker não chama o provedor de novo e os insights ficam como estão."""
    if not await consent.has_active(auth.db, "ai_insights"):
        return problem(409, "Ligue os insights para atualizar.", code="consent_required", requires="ai_insights")
    available = await _refresh_available_at(auth, settings)
    if available is not None:
        wait = max(1, int((available - datetime.now(UTC)).total_seconds()) + 1)
        return rate_limited(wait, code="insights_refresh_too_soon")
    request_analysis(background, request, auth.user_id, "refresh")
    return InsightsRefreshOut(queued=True)


# --- dashboard (Fase 5, PR 3; D7 e D8) ---

_STATUS_RANK = {"critical": 4, "abnormal": 3, "attention": 2, "normal": 1}
# `stored` fica de fora: sem o consentimento de IA, o documento espera ali sem leitura nenhuma.
_READING = ("pending", "uploaded", "scanning", "extracting")


def _featured_slug(last: list[Any], trends_by: dict[str, Any]) -> str | None:
    """Exame em destaque (D8): pior estado na última coleta; empate, a sequência mais longa com sinal; depois, mais
    coletas; depois, o slug (para nunca depender da ordem do banco)."""

    def key(r: Any) -> tuple[int, int, int, str]:
        t = trends_by.get(r.analyte_slug)
        streak = t.streak if t is not None and t.signal else 0
        return (-_STATUS_RANK.get(r.status or "", 0), -streak, -int(r.n), r.analyte_slug)

    return min(last, key=key).analyte_slug if last else None


@router.get("/dashboard", response_model=DashboardOut)
async def dashboard(auth: AuthedDep, catalog: CatalogDep, rules: RulesDep, settings: SettingsDep) -> DashboardOut:
    """Tudo o que a tela Resumo mostra, numa ida só (D7): a nota com o rótulo e a diferença para a coleta anterior, o
    exame em destaque com a série (D8), os 3 primeiros insights, o último exame com o estado e a direção de cada
    resultado, o aviso crítico e quantos documentos ainda estão em leitura. Só leitura do que o worker gravou."""
    db = auth.db
    counts = (
        await db.execute(
            text(
                "SELECT (SELECT count(*) FROM exams WHERE status = 'ready') AS ready, "
                "(SELECT count(*) FROM documents WHERE status = ANY(:r)) AS reading"
            ),
            {"r": list(_READING)},
        )
    ).one()
    # Etapa do documento em leitura mais recente, para "Lendo o primeiro exame" (D12).
    latest_reading = (
        await db.execute(
            text(
                f"SELECT status, {LAST_READ_EVENT} FROM documents "  # noqa: S608
                "WHERE status = ANY(:r) ORDER BY created_at DESC LIMIT 1"
            ),
            {"r": list(_READING)},
        )
    ).first()
    sc = await scores(auth, rules)
    score = None
    if sc.current is not None:
        overall = [h.score for h in sc.history]
        previous = overall[-2] if len(overall) >= 2 else None
        now = sc.current.score
        score = DashboardScore(
            current=sc.current,
            label=rules.score.label_for(float(now)) if now is not None else None,
            previous_score=previous,
            change=(now - previous) if now is not None and previous is not None else None,
        )
    ins = await insights(auth, catalog, rules, settings, None)

    last = (
        await db.execute(
            text(
                "SELECT DISTINCT ON (analyte_slug) analyte_slug, observation_id, exam_id, collected_at, value, "
                "value_qualifier, ref_low, ref_high, status, status_side, "
                "count(*) OVER (PARTITION BY analyte_slug) AS n FROM analyte_series "
                "ORDER BY analyte_slug, collected_at DESC, observation_id DESC"
            )
        )
    ).all()
    last = [r for r in last if catalog.get(r.analyte_slug) is not None]
    trend_rows = (
        await db.execute(text("SELECT analyte_slug, movement, direction, streak, signal FROM analyte_trends"))
    ).all()
    trends_by = {t.analyte_slug: t for t in trend_rows}
    slug = _featured_slug(last, trends_by)
    featured = await analyte_series(slug, auth, catalog, rules) if slug else None

    latest = None
    exam = (
        await db.execute(
            text(
                "SELECT id, lab_name, collected_at FROM exams WHERE status = 'ready' AND collected_at IS NOT NULL "
                "ORDER BY collected_at DESC, created_at DESC LIMIT 1"
            )
        )
    ).first()
    if exam is not None:
        rows = (
            await db.execute(
                text(
                    "SELECT observation_id, analyte_slug, value, value_qualifier, ref_low, ref_high, status, "
                    "status_side FROM analyte_series WHERE exam_id = :e"
                ),
                {"e": exam.id},
            )
        ).all()
        results = []
        for r in rows:
            a = catalog.get(r.analyte_slug)
            if a is None:
                continue
            t = trends_by.get(r.analyte_slug)
            results.append(
                DashboardResult(
                    observation_id=r.observation_id,
                    analyte=_ref(a),
                    value=r.value,
                    value_qualifier=r.value_qualifier,
                    ref_low=r.ref_low,
                    ref_high=r.ref_high,
                    status=r.status,
                    status_side=r.status_side,
                    movement=t.movement if t is not None else None,
                    direction=t.direction if t is not None else None,
                )
            )
        results.sort(
            key=lambda x: (-_STATUS_RANK.get(x.status or "", 0), CATEGORIES.index(x.analyte.category), x.analyte.name)
        )
        latest = DashboardExam(id=exam.id, lab_name=exam.lab_name, collected_at=exam.collected_at, results=results)

    return DashboardOut(
        exams_ready=counts.ready,
        reading=counts.reading,
        reading_step=reading_step(latest_reading.status, latest_reading.read_event) if latest_reading else None,
        collections=ins.collections,
        last_collected_at=ins.last_collected_at,
        score=score,
        featured=featured,
        insights=DashboardInsights(enabled=ins.enabled, total=len(ins.insights), items=ins.insights[:3]),
        latest_exam=latest,
        critical=ins.critical,
        rules_version=sc.rules_version,
        clinical_review=_review(rules),
    )


# --- comparar datas e lista de analitos (Fase 5, PR 4; D4, D6, D11) ---


def _reference(low: Any, high: Any, source: Any) -> Reference | None:
    if low is None and high is None:
        return None
    return Reference(
        float(low) if low is not None else None, float(high) if high is not None else None, source or "lab"
    )


def _side(r: Any) -> CompareSide:
    return CompareSide(
        observation_id=r.observation_id,
        value=r.value,
        value_qualifier=r.value_qualifier,
        status=r.status,
        status_side=r.status_side,
    )


_DIRECTION_ORDER = {"worsening": 0, "improving": 1, "stable": 2, None: 3}


@router.get("/compare", response_model=CompareOut, responses={422: {"description": "Data sem coleta"}})
async def compare(
    auth: AuthedDep,
    catalog: CatalogDep,
    rules: RulesDep,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
) -> CompareOut | Response:
    """Cada analito com coleta nas duas datas: valores, variação e a direção pela mesma regra da tendência de duas
    coletas (`health_body_api.analysis.trend.compute`, o código do worker; D6). Sem datas, as duas últimas coletas.
    Uma data sem coleta, ou `from` igual ou depois de `to`: `422`. Com menos de duas coletas, a lista vem vazia."""
    db = auth.db
    dates = [
        r.collected_at
        for r in (await db.execute(text("SELECT DISTINCT collected_at FROM analyte_series ORDER BY 1"))).all()
    ]
    if from_ is None and to is None:
        start, end = (dates[-2], dates[-1]) if len(dates) >= 2 else (None, None)
    else:
        bad = [f for f, d in (("from", from_), ("to", to)) if d is None or d not in dates]
        if bad or (from_ is not None and to is not None and from_ >= to):
            errors = [{"field": f, "code": "no_collection"} for f in bad] or [{"field": "from", "code": "not_before"}]
            return problem(422, "Dados inválidos", errors=errors)
        start, end = from_, to
    items: list[CompareItem] = []
    if start is not None and end is not None:
        rows = (
            await db.execute(
                text(
                    "SELECT DISTINCT ON (analyte_slug, collected_at) analyte_slug, collected_at, observation_id, "
                    "value, value_qualifier, ref_low, ref_high, ref_source, status, status_side, lab_name "
                    "FROM analyte_series "
                    "WHERE collected_at IN (:a, :b) ORDER BY analyte_slug, collected_at, observation_id DESC"
                ),
                {"a": start, "b": end},
            )
        ).all()
        pairs: dict[str, dict[date, Any]] = defaultdict(dict)
        for r in rows:
            pairs[r.analyte_slug][r.collected_at] = r
        for slug, by_day in pairs.items():
            analyte = catalog.get(slug)
            if analyte is None or start not in by_day or end not in by_day:
                continue
            before, after = by_day[start], by_day[end]
            ref = _reference(after.ref_low, after.ref_high, after.ref_source)
            points = [
                Point(r.collected_at, float(r.value), r.value_qualifier is not None, r.lab_name)
                for r in (before, after)
            ]
            t = compute(points, ref, rules.trend)
            change = after.value - before.value
            items.append(
                CompareItem(
                    analyte=_ref(analyte),
                    before=_side(before),
                    after=_side(after),
                    change=change,
                    change_pct=(change / abs(before.value) * 100).quantize(Decimal("0.1")) if before.value else None,
                    movement=t.movement if t is not None else None,
                    direction=t.direction if t is not None else None,
                )
            )
    items.sort(key=lambda i: (_DIRECTION_ORDER[i.direction], CATEGORIES.index(i.analyte.category), i.analyte.name))
    counts = CompareCounts(
        improved=sum(i.direction == "improving" for i in items),
        worsened=sum(i.direction == "worsening" for i in items),
        stable=sum(i.direction == "stable" for i in items),
        other=sum(i.direction is None for i in items),
    )
    return CompareOut(
        dates=dates,
        from_=start,
        to=end,
        items=items,
        counts=counts,
        rules_version=rules.version,
        clinical_review=_review(rules),
    )


@router.get("/analytes/mine", response_model=MyAnalytesOut)
async def my_analytes(auth: AuthedDep, catalog: CatalogDep) -> MyAnalytesOut:
    """Os exames (analitos) que a pessoa tem, com nome, sinônimos, coletas e a última, para a busca (D4) e a escolha
    de "Comparar analitos" (D11). Só os que estão na análise; na ordem das categorias do catálogo. O catálogo inteiro
    (para a revisão) é `GET /v1/analytes`."""
    rows = (
        await auth.db.execute(
            text(
                "SELECT DISTINCT ON (analyte_slug) analyte_slug, collected_at, value, value_qualifier, status, "
                "count(*) OVER (PARTITION BY analyte_slug) AS n FROM analyte_series "
                "ORDER BY analyte_slug, collected_at DESC, observation_id DESC"
            )
        )
    ).all()
    out = []
    for r in rows:
        a = catalog.get(r.analyte_slug)
        if a is None:
            continue
        out.append(
            AnalyteSummary(
                analyte=_ref(a),
                synonyms=list(a.synonyms),
                collections=r.n,
                last_collected_at=r.collected_at,
                last_value=r.value,
                last_value_qualifier=r.value_qualifier,
                last_status=r.status,
            )
        )
    out.sort(key=lambda s: (CATEGORIES.index(s.analyte.category), s.analyte.name))
    return MyAnalytesOut(analytes=out)
