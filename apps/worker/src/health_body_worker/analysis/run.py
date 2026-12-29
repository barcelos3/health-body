"""Análise de uma pessoa no banco (Fase 4, PR 6; decisões D10, D11 e D12 do plano da Fase 4).

`analyze` lê a série (`analyte_series`), calcula o status de cada resultado, as notas em cada data de coleta e grava
tudo numa transação: status, lado e motivo em `observations`, as notas em `score_snapshots` e a tendência de cada
analito em `analyte_trends` (as duas trocadas inteiras) e a rodada em `analysis_runs`. Os insights da IA entram no
PR 10; aqui eles só ficam marcados como "de uma versão anterior" quando as regras mudam.

- **Uma rodada de cada vez por pessoa:** bloqueio do PostgreSQL na transação (`pg_advisory_xact_lock`).
- **Mudanças seguidas, uma rodada (D10):** o pedido leva a hora; se já houve uma análise depois dela, pula.
- **Aviso de valor crítico (D12):** o status `critical` gravado é o aviso; a tela mostra o texto fixo. O evento
  `analysis` conta quantos há, para a tela atualizar.
- **Regras novas (D11):** `rollout` registra a versão em `rules_rollouts` e devolve quem precisa de análise.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from health_body_api.catalog import Catalog
from health_body_api.db import Database
from health_body_api.rules import Rules
from health_body_api.security.crypto import ColumnCipher, CryptoError
from health_body_worker.analysis.score import Result, classify_series, history
from health_body_worker.analysis.status import reference_for
from health_body_worker.analysis.trend import Point, compute
from health_body_worker.normalize import Person
from health_body_worker.pipeline import Publisher, _no_publish

_log = structlog.get_logger("analysis")

Trigger = Literal["exam_confirmed", "correction", "exam_deleted", "rules_changed", "consent", "refresh"]
_LOCK = "health_body.analysis"


@dataclass
class AnalysisDeps:
    db: Database
    catalog: Catalog
    rules: Rules
    cipher: ColumnCipher | None = None
    publish: Publisher = field(default=_no_publish)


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


def _trends(results: list[Result], deps: AnalysisDeps) -> list[dict[str, Any]]:
    """A tendência de cada analito com 2 coletas ou mais, com a faixa da coleta mais recente."""
    by_analyte: dict[str, list[Result]] = {}
    for r in sorted(results, key=lambda r: (r.day, r.observation_id)):
        by_analyte.setdefault(r.analyte, []).append(r)
    out = []
    for slug, items in sorted(by_analyte.items()):
        points = [Point(r.day, r.value, r.qualifier is not None, r.lab) for r in items if r.value is not None]
        t = compute(points, items[-1].reference, deps.rules.trend)
        if t is None:
            continue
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
        trends = _trends(results, deps)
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
        await s.execute(
            text(
                "INSERT INTO analysis_runs (user_id, trigger, rules_version, outcome) VALUES (:u, :t, :v, 'rules_only')"
            ),
            {"u": user, "t": trigger, "v": version},
        )
    critical = sum(1 for st in statuses.values() if st.status == "critical")
    summary = {
        "outcome": "rules_only",
        "results": len(results),
        "critical": critical,
        "snapshots": len(rows),
        "trends": len(trends),
    }
    await deps.publish(
        user, [{"kind": "analysis", "status": "updated", "critical": critical, "rules_version": version}]
    )
    _log.info("analysis_done", user_id=str(user), trigger=trigger, **summary)
    return summary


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
