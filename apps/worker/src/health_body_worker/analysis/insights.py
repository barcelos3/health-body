"""Insights escritos pela IA (Fase 4, PR 10; decisões D3, D9 e D10 do plano da Fase 4; tarefas 4.6 e 4.8).

Puro: sem banco nem rede além do provedor recebido. `analysis/run.py` chama, grava e decide quando chamar.

1. **Resumo sem identificação (D3):** `build_summary` monta o que vai ao provedor a partir do que as regras já
   calcularam: nome do analito (do catálogo), valor na unidade canônica, faixa, status e tendência. Datas viram "há N
   meses" (`months_ago`) e a idade vira a década ("40-49"). O sexo só vai quando alguma faixa usada veio do catálogo e
   depende dele. Nada de nome, documento, laboratório, PDF ou texto do laudo: nenhum texto livre da pessoa chega ao
   modelo, só nomes do catálogo e números. Cada resultado vai com um id curto (`r1`, `r2`) que só o worker liga ao
   `observation_id`.
2. **Hash da entrada:** `input_hash` cobre a versão do prompt e o resumo; o mesmo hash dá a mesma resposta (cache,
   D10). Como o resumo diz "há N meses", o hash muda na virada do mês.
3. **Pedido:** o prompt versionado em `prompts/insights/<versão>.md` e o schema
   `packages/contracts/insights.schema.json`, em modo JSON conferido no código, como a extração. Duas tentativas com o
   modelo principal e uma com o de reserva.
4. **Admissão:** o schema e os ids (evidência desconhecida, analito fora do resumo ou escopo inconsistente) e depois
   os guardrails de `guardrails.py` (D9: números, meses, termos proibidos, severidade). O que falha é descartado e
   contado pelo motivo.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from health_body_api.catalog import Catalog
from health_body_worker.analysis.score import Result
from health_body_worker.analysis.status import SEVERITY, StatusResult
from health_body_worker.analysis.trend import Trend
from health_body_worker.llm import LLMError, LLMProvider, LLMRequest, ResponseFormat

PROMPT_VERSION = "v2"  # v2: de 1 a 6 evidências por insight (com a v1, o modelo citava 14 num insight geral)
PROMPTS = Path(__file__).resolve().parents[3] / "prompts" / "insights"
SCHEMA_PATH = Path(__file__).resolve().parents[5] / "packages" / "contracts" / "insights.schema.json"
SCHEMA_NAME = "health_insights"

WINDOW_MONTHS = 24  # a mesma janela da nota por analito (D8)
PER_ANALYTE = 6  # as coletas mais recentes de cada analito (a série sintética tem 5)
MAX_RESULTS = 120  # teto do resumo: o custo por rodada fica previsível

Scope = Literal["analyte", "overall"]
Severity = Literal["info", "attention", "important"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Insight(_Model):
    scope: Scope
    analyte: str | None
    severity: Severity
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=280)
    evidence: list[str] = Field(min_length=1, max_length=12)
    questions_for_doctor: list[str] = Field(default_factory=list, max_length=3)


class _Answer(_Model):
    insights: list[_Insight] = Field(max_length=5)


@dataclass(frozen=True)
class Summary:
    """O que vai ao provedor (`payload`) e o mapa dos ids curtos para os resultados (`ids`, só no worker)."""

    payload: dict[str, Any]
    ids: Mapping[str, str]  # "r1" -> observation_id
    analyte_of: Mapping[str, str]  # "r1" -> slug do analito

    def text(self) -> str:
        return json.dumps(self.payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def input_hash(self, prompt_version: str = PROMPT_VERSION) -> str:
        return hashlib.sha256(f"{prompt_version}\n{self.text()}".encode()).hexdigest()


@dataclass(frozen=True)
class Insight:
    scope: Scope
    analyte_slug: str | None
    severity: Severity
    title: str
    body: str
    evidence_observation_ids: tuple[str, ...]
    evidence_refs: tuple[str, ...]  # os ids curtos, para a conferência do PR 11
    questions_for_doctor: tuple[str, ...]


@dataclass(frozen=True)
class Generation:
    ok: bool  # houve resposta dentro do schema (mesmo que todos os insights tenham sido descartados)
    insights: tuple[Insight, ...] = ()
    discarded: tuple[str, ...] = ()  # um motivo por insight descartado
    model: str | None = None
    attempts: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    attempt_errors: tuple[str, ...] = field(default_factory=tuple)
    rejected: tuple[tuple[str, str], ...] = ()  # (motivo, título e texto), para a avaliação; nunca vai para o banco


@cache
def system_prompt(version: str = PROMPT_VERSION) -> str:
    return (PROMPTS / f"{version}.md").read_text(encoding="utf-8")


@cache
def schema() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return loaded


def months_between(day: date, today: date) -> int:
    return max(0, (today.year - day.year) * 12 + today.month - day.month)


def age_band(birth: date | None, today: date) -> str | None:
    if birth is None:
        return None
    age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    decade = age // 10 * 10
    return f"{decade}-{decade + 9}"


def _number(value: float | None, decimals: int) -> float | int | None:
    if value is None:
        return None
    rounded = round(value, decimals)
    return int(rounded) if decimals == 0 else rounded


def build_summary(
    results: list[Result],
    statuses: Mapping[str, StatusResult],
    trends: Mapping[str, Trend],
    catalog: Catalog,
    *,
    today: date,
    sex: str | None,
    birth: date | None,
) -> Summary:
    """O resumo da pessoa. Resultados sem número ficam de fora; os de cada analito vão do mais antigo ao mais novo."""
    recent = [
        r
        for r in results
        if r.value is not None and months_between(r.day, today) <= WINDOW_MONTHS and catalog.get(r.analyte)
    ]
    by_analyte: dict[str, list[Result]] = {}
    for r in sorted(recent, key=lambda r: (r.analyte, r.day, r.observation_id)):
        by_analyte.setdefault(r.analyte, []).append(r)

    # Acima do teto, ficam os analitos cujo último resultado está pior (depois, a ordem do slug); um analito entra
    # inteiro ou não entra.
    def worst_first(slug: str) -> tuple[int, str]:
        st = statuses.get(by_analyte[slug][-1].observation_id)
        return -SEVERITY.get(st.status, -1) if st and st.status else 1, slug

    kept: list[str] = []
    total = 0
    for slug in sorted(by_analyte, key=worst_first):
        size = min(len(by_analyte[slug]), PER_ANALYTE)
        if total + size > MAX_RESULTS:
            continue
        kept.append(slug)
        total += size
    chosen: list[Result] = []
    for slug in sorted(kept):
        chosen += by_analyte[slug][-PER_ANALYTE:]

    ids: dict[str, str] = {}
    analyte_of: dict[str, str] = {}
    items: list[dict[str, Any]] = []
    sex_matters = False
    for n, r in enumerate(chosen, start=1):
        analyte = catalog.get(r.analyte)
        if analyte is None:  # não acontece: `recent` só tem analitos do catálogo
            continue
        ref = r.reference
        st = statuses.get(r.observation_id)
        if ref is not None and ref.source == "catalog" and any(rg.sex is not None for rg in analyte.reference):
            sex_matters = True
        short = f"r{n}"
        ids[short] = r.observation_id
        analyte_of[short] = r.analyte
        items.append(
            {
                "id": short,
                "analyte": r.analyte,
                "name": analyte.name_pt,
                "value": _number(r.value, analyte.decimals),
                "qualifier": r.qualifier,
                "unit": analyte.canonical_unit,
                "low": _number(ref.low, analyte.decimals) if ref else None,
                "high": _number(ref.high, analyte.decimals) if ref else None,
                "status": (st.status if st and st.status else (st.reason if st else None)) or "no_range",
                "side": st.side if st else None,
                "months_ago": months_between(r.day, today),
            }
        )
    trend_items = []
    for slug in sorted(kept):
        t = trends.get(slug)
        if t is None:
            continue
        trend_items.append(
            {
                "analyte": slug,
                "collections": t.count,
                "movement": t.movement,
                "direction": t.direction,
                "change_pct": round(t.change_pct, 1) if t.change_pct is not None else None,
                "streak": t.streak,
                "signal": t.signal,
            }
        )
    person: dict[str, Any] = {"age_band": age_band(birth, today)}
    if sex_matters and sex is not None:
        person["sex"] = sex
    payload = {"person": person, "results": items, "trends": trend_items}
    return Summary(payload, ids, analyte_of)


def _admit(raw: _Insight, summary: Summary) -> Insight | str:
    """Insight pronto para gravar, ou o motivo do descarte."""
    if any(ref not in summary.ids for ref in raw.evidence):
        return "unknown_evidence"
    if raw.scope == "analyte":
        if raw.analyte is None or raw.analyte not in summary.analyte_of.values():
            return "unknown_analyte"
    elif raw.analyte is not None:
        return "scope_mismatch"
    refs = tuple(dict.fromkeys(raw.evidence))  # sem repetidos, na ordem do modelo
    return Insight(
        raw.scope,
        raw.analyte,
        raw.severity,
        raw.title.strip(),
        raw.body.strip(),
        tuple(summary.ids[ref] for ref in refs),
        refs,
        tuple(q.strip() for q in raw.questions_for_doctor if q.strip()),
    )


def generate(
    summary: Summary,
    provider: LLMProvider,
    *,
    model: str,
    fallback_model: str | None = None,
    max_output_tokens: int = 2_000,
    prompt_version: str = PROMPT_VERSION,
    response_format: ResponseFormat = "json_object",
) -> Generation:
    """Pede os insights. Erro passageiro do provedor sobe como `LLMError` (quem chama decide o que fazer)."""
    plan = [model, model] + ([fallback_model] if fallback_model else [])
    tokens_in = tokens_out = 0
    errors: list[str] = []
    for attempt, current in enumerate(plan, start=1):
        request = LLMRequest(
            current,
            system_prompt(prompt_version),
            summary.text(),
            SCHEMA_NAME,
            schema(),
            max_output_tokens,
            response_format,
        )
        try:
            response = provider.complete_json(request)
        except LLMError as exc:
            if exc.transient:
                raise
            errors.append(f"{attempt}:{current}:provider")
            continue
        tokens_in += response.tokens_in
        tokens_out += response.tokens_out
        try:
            answer = _Answer.model_validate_json(response.content)
        except ValidationError:
            errors.append(f"{attempt}:{current}:schema")
            continue
        admitted: list[Insight] = []
        discarded: list[str] = []
        rejected: list[tuple[str, str]] = []
        from health_body_worker.analysis.guardrails import check  # o módulo dos guardrails importa este

        for raw in answer.insights:
            got = _admit(raw, summary)
            reason = got if isinstance(got, str) else check(got, summary)
            if reason is not None:
                discarded.append(reason)
                questions = "".join(f" · Pergunta: {q}" for q in raw.questions_for_doctor)
                rejected.append((reason, f"{raw.title}: {raw.body}{questions}"))
            elif not isinstance(got, str):
                admitted.append(got)
        return Generation(
            True,
            tuple(admitted),
            tuple(discarded),
            response.model,
            attempt,
            tokens_in,
            tokens_out,
            tuple(errors),
            tuple(rejected),
        )
    return Generation(
        False, attempts=len(plan), tokens_in=tokens_in, tokens_out=tokens_out, attempt_errors=tuple(errors)
    )
