"""Análise de uma pessoa no banco (Fase 4, PR 6; decisões D10, D11 e D12 do plano da Fase 4).

`analyze` lê a série (`analyte_series`), calcula o status de cada resultado, as notas em cada data de coleta e grava
tudo numa transação: status, lado e motivo em `observations`, as notas em `score_snapshots` e a tendência de cada
analito em `analyte_trends` (as duas trocadas inteiras) e a rodada em `analysis_runs`. Insights de uma versão
anterior das regras ficam marcados (`stale`).

- **Uma rodada de cada vez por pessoa:** bloqueio do PostgreSQL na transação (`pg_advisory_xact_lock`).
- **Mudanças seguidas, uma rodada (D10):** o pedido leva a hora; se já houve uma análise depois dela, pula.
- **Aviso de valor crítico (D12):** o status `critical` gravado é o aviso; a tela mostra o texto fixo. O evento
  `analysis` conta quantos há, para a tela atualizar.
- **Regras novas (D11):** `rollout` registra a versão em `rules_rollouts` e devolve quem precisa de análise.
- **Insights (PR 10; D2, D3, D10):** só com o consentimento `ai_insights` ativo e o provedor configurado. Mesmo
  resumo (`input_hash`) que uma rodada depois do último aceite: `cached`, sem chamar o provedor. Senão, no máximo uma
  chamada a cada `min_interval_seconds` por pessoa; dentro do intervalo, a rodada fica `rules_only` e devolve
  `insights_retry_in` para a tarefa pedir de novo depois. Com pelo menos um insight admitido, os da pessoa são
  trocados; sem nenhum (`no_valid_insights`) ou com erro do provedor (`provider_error`), ficam os anteriores. Tudo na
  mesma transação das regras: um erro do provedor não desfaz o status. A rodada guarda provedor, modelo, versão do
  prompt, hash da entrada, tokens, custo e os descartes (tarefa 4.8).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from health_body_api.catalog import Catalog
from health_body_api.db import Database
from health_body_api.rules import Rules
from health_body_api.security.crypto import ColumnCipher, CryptoError
from health_body_worker.analysis import guardrails
from health_body_worker.analysis import insights as ai
from health_body_worker.analysis.score import Result, classify_series, history
from health_body_worker.analysis.status import StatusResult, reference_for
from health_body_worker.analysis.trend import Point, Trend, compute
from health_body_worker.llm import LLMError, LLMProvider, ResponseFormat
from health_body_worker.normalize import Person
from health_body_worker.pipeline import Publisher, _no_publish
from health_body_worker.pricing import cost

_log = structlog.get_logger("analysis")

Trigger = Literal["exam_confirmed", "correction", "exam_deleted", "rules_changed", "consent", "refresh"]
_LOCK = "health_body.analysis"


@dataclass(frozen=True)
class InsightsConfig:
    provider: LLMProvider
    model: str
    fallback_model: str | None = None
    min_interval_seconds: int = 600  # D10: uma chamada a cada 10 minutos por pessoa
    max_output_tokens: int = 2_000
    response_format: ResponseFormat = "json_object"
    prompt_version: str = ai.PROMPT_VERSION
    today: date | None = None  # só nos testes: o resumo diz "há N meses" a partir deste dia


@dataclass
class AnalysisDeps:
    db: Database
    catalog: Catalog
    rules: Rules
    cipher: ColumnCipher | None = None
    publish: Publisher = field(default=_no_publish)
    insights: InsightsConfig | None = None


async def _person(deps: AnalysisDeps, s: AsyncSession, user: uuid.UUID) -> Person | None:
    """Sexo e nascimento para a faixa do catálogo. `None`: a pessoa não existe mais (conta excluída)."""
    row = (await s.execute(text("SELECT birth_date_enc, sex_at_birth FROM worker_person()"))).first()
    if row is None:
        return None
    birth: date | None = None
    if row.birth_date_enc is not None and deps.cipher is not None:
        try:
            birth = date.fromisoformat(deps.cipher.decrypt(bytes(row.birth_date_enc), user).decode())
        except (CryptoError, ValueError):
            birth = None
    return Person({"female": "F", "male": "M"}.get(row.sex_at_birth or ""), birth)


async def _series(deps: AnalysisDeps, s: AsyncSession, person: Person) -> list[Result]:
    rows = (
        await s.execute(
            text(
                "SELECT observation_id, analyte_slug, category, collected_at, value, value_qualifier, ref_low, "
                "ref_high, ref_source, lab_name FROM analyte_series"
            )
        )
    ).all()
    out = []
    for r in rows:
        analyte = deps.catalog.get(r.analyte_slug)
        if analyte is None:  # analito que saiu do catálogo: fica fora até uma migração revisada decidir
            continue
        low = float(r.ref_low) if r.ref_low is not None else None
        high = float(r.ref_high) if r.ref_high is not None else None
        ref = reference_for(analyte, low, high, r.ref_source, person.sex, person.age_on(r.collected_at))
        out.append(
            Result(
                str(r.observation_id),
                r.analyte_slug,
                r.category,
                r.collected_at,
                float(r.value),
                r.value_qualifier,
                ref,
                analyte.critical,
                r.lab_name,
            )
        )
    return out


def _trend_map(results: list[Result], deps: AnalysisDeps) -> dict[str, Trend]:
    """A tendência de cada analito com 2 coletas ou mais, com a faixa da coleta mais recente."""
    by_analyte: dict[str, list[Result]] = {}
    for r in sorted(results, key=lambda r: (r.day, r.observation_id)):
        by_analyte.setdefault(r.analyte, []).append(r)
    out: dict[str, Trend] = {}
    for slug, items in sorted(by_analyte.items()):
        points = [Point(r.day, r.value, r.qualifier is not None, r.lab) for r in items if r.value is not None]
        t = compute(points, items[-1].reference, deps.rules.trend)
        if t is not None:
            out[slug] = t
    return out


def _trends(trend_map: dict[str, Trend]) -> list[dict[str, Any]]:
    out = []
    for slug, t in trend_map.items():
        out.append(
            {
                "a": slug,
                "n": t.count,
                "fd": t.first.day,
                "fv": t.first.value,
                "ld": t.last.day,
                "lv": t.last.value,
                "ch": t.change,
                "pct": t.change_pct,
                "prev": t.previous_change,
                "slope": t.slope_per_year,
                "mv": t.movement,
                "dir": t.direction,
                "ap": t.approaching,
                "st": t.streak,
                "sm": t.streak_movement,
                "sig": t.signal,
                "lab": t.lab_changed,
            }
        )
    return out


async def analyze(
    deps: AnalysisDeps, user: uuid.UUID, trigger: Trigger, requested_at: datetime | None = None
) -> dict[str, Any]:
    """Analisa a pessoa. Devolve o resumo (`outcome`, quantos resultados, quantos críticos, notas gravadas).

    `outcome`: `rules_only` (analisou), `coalesced` (uma análise depois do pedido já atendeu) ou `gone` (a pessoa não
    existe mais; nada é gravado)."""
    version = deps.rules.version
    async with deps.db.session(user) as s:
        await s.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k || app_current_user_id()::text))"), {"k": _LOCK})
        if requested_at is not None:
            last = (await s.execute(text("SELECT max(created_at) FROM analysis_runs"))).scalar()
            if last is not None and last >= requested_at:
                return {"outcome": "coalesced"}
        person = await _person(deps, s, user)
        if person is None:
            return {"outcome": "gone"}
        results = await _series(deps, s, person)
        statuses = classify_series(results, deps.rules)

        if results:
            await s.execute(
                text(
                    "UPDATE observations o SET status = v.status, status_side = v.side, status_reason = v.reason, "
                    "rules_version = :ver FROM (SELECT unnest(CAST(:ids AS uuid[])) AS id, unnest(CAST(:st AS text[])) "
                    "AS status, unnest(CAST(:sd AS text[])) AS side, unnest(CAST(:rs AS text[])) AS reason) v "
                    "WHERE o.id = v.id"
                ),
                {
                    "ids": [r.observation_id for r in results],
                    "st": [statuses[r.observation_id].status for r in results],
                    "sd": [statuses[r.observation_id].side for r in results],
                    "rs": [statuses[r.observation_id].reason for r in results],
                    "ver": version,
                },
            )
        # Resultado que saiu da série (corrigido para "Não consigo ler", exame voltou para revisão): sem status.
        await s.execute(
            text(
                "UPDATE observations SET status = NULL, status_side = NULL, status_reason = NULL, rules_version = NULL "
                "WHERE (status IS NOT NULL OR rules_version IS NOT NULL) AND NOT (id = ANY(CAST(:ids AS uuid[])))"
            ),
            {"ids": [r.observation_id for r in results]},
        )

        snapshots = history(results, deps.rules)
        await s.execute(text("DELETE FROM score_snapshots"))
        rows: list[dict[str, Any]] = []
        for snap in snapshots:
            rows.append(
                {
                    "u": user,
                    "d": snap.as_of,
                    "c": None,
                    "sc": snap.score,
                    "cov": snap.coverage,
                    "adj": None,
                    "top": [uuid.UUID(i) for i in snap.top_observation_ids],
                    "v": version,
                }
            )
            for cat in snap.categories.values():
                if cat.analytes == 0:
                    continue
                rows.append(
                    {
                        "u": user,
                        "d": snap.as_of,
                        "c": cat.category,
                        "sc": cat.score,
                        "cov": cat.analytes,
                        "adj": cat.trend_adjust,
                        "top": [uuid.UUID(i) for i in cat.top_observation_ids],
                        "v": version,
                    }
                )
        if rows:
            await s.execute(
                text(
                    "INSERT INTO score_snapshots (user_id, collected_at, category, score, coverage, trend_adjust, "
                    "top_observation_ids, rules_version) VALUES (:u, :d, :c, :sc, :cov, :adj, :top, :v)"
                ),
                rows,
            )
        trend_map = _trend_map(results, deps)
        trends = _trends(trend_map)
        await s.execute(text("DELETE FROM analyte_trends"))
        if trends:
            await s.execute(
                text(
                    "INSERT INTO analyte_trends (user_id, analyte_slug, count, first_day, first_value, last_day, "
                    "last_value, change, change_pct, previous_change, slope_per_year, movement, direction, "
                    "approaching, streak, streak_movement, signal, lab_changed, rules_version) VALUES (:u, :a, :n, "
                    ":fd, :fv, :ld, :lv, :ch, :pct, :prev, :slope, :mv, :dir, :ap, :st, :sm, :sig, :lab, :v)"
                ),
                [{**t, "u": user, "v": version} for t in trends],
            )
        await s.execute(
            text("UPDATE insights SET stale = true WHERE rules_version <> :v AND NOT stale"), {"v": version}
        )
        step = await _insights(deps, s, user, person, results, statuses, trend_map)
        run_id = (
            await s.execute(
                text(
                    "INSERT INTO analysis_runs (user_id, trigger, rules_version, outcome, provider, model, "
                    "prompt_version, input_hash, tokens_in, tokens_out, cost_estimate, discarded, discard_reasons) "
                    "VALUES (:u, :t, :v, :o, :p, :m, :pv, :h, :ti, :to, :c, :d, :dr) RETURNING id"
                ),
                {"u": user, "t": trigger, "v": version, **step.run_columns()},
            )
        ).scalar_one()
        if step.replace:
            await s.execute(text("DELETE FROM insights"))
            await s.execute(
                text(
                    "INSERT INTO insights (user_id, analysis_run_id, scope, analyte_slug, severity, title, body, "
                    "evidence_observation_ids, questions_for_doctor, rules_version) VALUES (:u, :r, :sc, :a, :sev, "
                    ":t, :b, :ev, :q, :v)"
                ),
                [
                    {
                        "u": user,
                        "r": run_id,
                        "sc": i.scope,
                        "a": i.analyte_slug,
                        "sev": i.severity,
                        "t": i.title,
                        "b": i.body,
                        "ev": [uuid.UUID(o) for o in i.evidence_observation_ids],
                        "q": list(i.questions_for_doctor),
                        "v": version,
                    }
                    for i in step.insights
                ],
            )
    critical = sum(1 for st in statuses.values() if st.status == "critical")
    summary: dict[str, Any] = {
        "outcome": step.outcome,
        "results": len(results),
        "critical": critical,
        "snapshots": len(rows),
        "trends": len(trends),
        "insights": len(step.insights) if step.replace else None,
    }
    if step.retry_in is not None:
        summary["insights_retry_in"] = step.retry_in
    await deps.publish(
        user,
        [
            {
                "kind": "analysis",
                "status": "updated",
                "critical": critical,
                "rules_version": version,
                "insights": step.outcome in ("insights", "cached"),
            }
        ],
    )
    _log.info("analysis_done", user_id=str(user), trigger=trigger, **summary)
    return summary


Outcome = Literal["rules_only", "insights", "cached", "no_valid_insights", "provider_error"]


@dataclass
class _Step:
    """O que a etapa dos insights decidiu: as colunas da rodada e, se for o caso, os insights novos."""

    outcome: Outcome = "rules_only"
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    input_hash: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    discarded: tuple[str, ...] = ()
    insights: tuple[ai.Insight, ...] = ()
    retry_in: int | None = None

    @property
    def replace(self) -> bool:
        return self.outcome == "insights"

    def run_columns(self) -> dict[str, Any]:
        return {
            "o": self.outcome,
            "p": self.provider,
            "m": self.model,
            "pv": self.prompt_version,
            "h": self.input_hash,
            "ti": self.tokens_in,
            "to": self.tokens_out,
            "c": cost(self.model, self.tokens_in, self.tokens_out) if self.model else None,
            "d": len(self.discarded),
            "dr": list(self.discarded),
        }


async def _insights(
    deps: AnalysisDeps,
    s: AsyncSession,
    user: uuid.UUID,
    person: Person,
    results: list[Result],
    statuses: dict[str, StatusResult],
    trends: dict[str, Trend],
) -> _Step:
    cfg = deps.insights
    if cfg is None or not results:
        return _Step()
    granted = (
        await s.execute(text("SELECT max(granted_at) FROM consents WHERE type = 'ai_insights' AND revoked_at IS NULL"))
    ).scalar()
    if granted is None:
        return _Step()
    today = cfg.today or datetime.now(UTC).date()
    summary = ai.build_summary(
        results, statuses, trends, deps.catalog, today=today, sex=person.sex, birth=person.birth_date
    )
    if not summary.ids:
        return _Step()
    # O que a rodada grava e o cache compara: o prompt e a lista dos guardrails (mudou um dos dois, chama de novo).
    recorded = f"{cfg.prompt_version}+g{guardrails.VERSION}"
    digest = summary.input_hash(recorded)
    hit = (
        await s.execute(
            text(
                "SELECT 1 FROM analysis_runs WHERE input_hash = :h AND prompt_version = :pv AND created_at >= :g "
                "AND outcome IN ('insights', 'cached', 'no_valid_insights') LIMIT 1"
            ),
            {"h": digest, "pv": recorded, "g": granted},
        )
    ).first()
    if hit is not None:
        return _Step("cached", prompt_version=recorded, input_hash=digest)
    last_call = (
        await s.execute(
            text(
                "SELECT max(created_at) FROM analysis_runs "
                "WHERE outcome IN ('insights', 'no_valid_insights', 'provider_error')"
            )
        )
    ).scalar()
    if last_call is not None:
        now = (await s.execute(text("SELECT now()"))).scalar_one()
        wait = cfg.min_interval_seconds - int((now - last_call).total_seconds())
        if wait > 0:
            return _Step(retry_in=wait)
    provider = cfg.provider.name
    try:
        gen = ai.generate(
            summary,
            cfg.provider,
            model=cfg.model,
            fallback_model=cfg.fallback_model,
            max_output_tokens=cfg.max_output_tokens,
            prompt_version=cfg.prompt_version,
            response_format=cfg.response_format,
        )
    except LLMError as exc:
        # Passageiro (rede, limite de taxa): os insights anteriores ficam e a tarefa pede de novo depois do intervalo.
        _log.warning("insights_provider_error", user_id=str(user), error=str(exc), transient=exc.transient)
        retry = cfg.min_interval_seconds if exc.transient else None
        return _Step(
            "provider_error",
            provider=provider,
            model=cfg.model,
            retry_in=retry,
            prompt_version=recorded,
            input_hash=digest,
        )
    if not gen.ok:
        # Nenhuma resposta dentro do schema. Só erros do provedor: `provider_error`; senão, nada aproveitável.
        only_provider = all(e.endswith(":provider") for e in gen.attempt_errors)
        return _Step(
            "provider_error" if only_provider else "no_valid_insights",
            provider=provider,
            model=cfg.model,
            tokens_in=gen.tokens_in,
            tokens_out=gen.tokens_out,
            discarded=("schema",) if not only_provider else (),
            prompt_version=recorded,
            input_hash=digest,
        )
    return _Step(
        "insights" if gen.insights else "no_valid_insights",
        provider=provider,
        model=gen.model,
        tokens_in=gen.tokens_in,
        tokens_out=gen.tokens_out,
        discarded=gen.discarded,
        insights=gen.insights,
        prompt_version=recorded,
        input_hash=digest,
    )


async def rollout(db: Database, version: int, page: int = 500) -> list[uuid.UUID]:
    """Primeira vez que a versão aparece: registra e devolve todas as pessoas com documento pronto. Depois, nada."""
    async with db.session() as s:
        inserted = (
            await s.execute(
                text("INSERT INTO rules_rollouts (version) VALUES (:v) ON CONFLICT DO NOTHING RETURNING version"),
                {"v": version},
            )
        ).first()
        if inserted is None:
            return []
        users: list[uuid.UUID] = []
        after: uuid.UUID | None = None
        while True:
            batch = (
                (await s.execute(text("SELECT user_id FROM analysis_users(:a, :n)"), {"a": after, "n": page}))
                .scalars()
                .all()
            )
            users += [uuid.UUID(str(u)) for u in batch]
            if len(batch) < page:
                break
            after = users[-1]
        await s.execute(
            text("UPDATE rules_rollouts SET users = :n WHERE version = :v"), {"n": len(users), "v": version}
        )
    _log.info("rules_rollout", version=version, users=len(users))
    return users
