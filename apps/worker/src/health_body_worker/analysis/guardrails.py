"""Guardrails dos insights (Fase 4, PR 11; decisão D9; tarefa 4.7). Só código no caminho da pessoa.

Cada insight já admitido (`insights._admit`: schema, ids e escopo) passa por estas conferências, na ordem; a primeira
que falha descarta o insight com o motivo, que fica contado em `analysis_runs.discard_reasons`:

1. `control_chars`: caracteres de controle (escapes quebrados no lugar de letras acentuadas).
2. `analyte_not_in_evidence`: insight sobre um exame que não cita nenhum resultado desse exame.
3. `severity_inflated`: severidade acima do pior status das evidências (normal → info, attention → attention,
   abnormal ou critical → important).
4. `forbidden_*`: termos da lista versionada `catalog/insights/guardrails-v<versão>.yaml` (diagnóstico, nome de
   doença, remédio, dose, instrução de tratamento, urgência), no título, no texto e nas perguntas. Vem antes dos
   números: "50.000 UI por semana" é uma dose, não só um número errado.
5. `exact_date`: nome de mês ou ano escrito ("março", "2025"): o resumo só tem "há N meses", então é invenção.
6. `month_mismatch`: "há N meses", "em N meses", "N anos": N precisa ser o `months_ago` de uma evidência ou a
   distância entre duas (o modelo escreve durações como "em 21 meses"; decisão do Diego em 29/12/2026). Anos valem
   quando arredondam um desses números de meses.
7. `number_mismatch`: todo outro número precisa bater, com a tolerância do arredondamento escrito (140 casa com
   139,6; 18,6 com 18,64), com algo das evidências: valor, limites da faixa, diferença entre dois valores, variação
   em % entre dois valores, a variação, a sequência e o número de coletas da tendência do exame, ou um número que
   está no próprio nome do exame ("25" em "Vitamina D (25-OH)").

O aviso de valor crítico e o rodapé são texto fixo das telas, nunca do modelo (D12).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from health_body_worker.analysis.insights import Insight, Summary

VERSION = 2  # v2: "pode indicar", "indicando", "deficiência" e "carência" (avaliação de 29/12/2026)
CATALOG = Path(__file__).resolve().parents[5] / "catalog" / "insights"

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_MONTHS = (
    "janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro",
    "dezembro",
)  # fmt: skip
_MONTH_NAME = re.compile(r"\b(" + "|".join(_MONTHS) + r")\b")
_YEAR = re.compile(r"\b(19|20)\d{2}\b")
# Número com vírgula ou ponto decimal (o modelo às vezes usa ponto); o sinal fica de fora, conta o valor absoluto.
_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)(?![\w]|[.,]\d)")
_PERIOD = re.compile(r"(?<![\w.,])(\d+)\s*(mes|meses|ano|anos)\b")
_SEVERITY_FOR_STATUS = {"attention": 1, "abnormal": 2, "critical": 2}
_SEVERITY = {"info": 0, "attention": 1, "important": 2}


@dataclass(frozen=True)
class Terms:
    version: int
    patterns: tuple[tuple[str, re.Pattern[str]], ...]  # (motivo, padrão)


def normalize(text: str) -> str:
    """Minúsculas e sem acentos, para a lista de termos casar com "Diagnóstico", "diagnostico" e "DIAGNÓSTICO"."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


@cache
def load_terms(version: int = VERSION) -> Terms:
    data: dict[str, Any] = yaml.safe_load((CATALOG / f"guardrails-v{version}.yaml").read_text(encoding="utf-8"))
    if data.get("version") != version:
        raise ValueError(f"guardrails-v{version}.yaml declara a versão {data.get('version')}")
    out: list[tuple[str, re.Pattern[str]]] = []
    for name, cat in data["categories"].items():
        reason = cat["reason"]
        if not str(reason).startswith("forbidden_"):
            raise ValueError(f"motivo da categoria {name} precisa começar com forbidden_")
        out += [(reason, re.compile(rf"\b(?:{p})\b")) for p in cat["patterns"]]
    return Terms(version, tuple(out))


def _readings(text: str) -> list[tuple[float, int]]:
    """Leituras possíveis do número escrito, com as casas decimais: "18,6" → 18,6 (1 casa); "11.900" → 11.900 (milhar)
    ou 11,9 (o modelo às vezes usa ponto decimal); "50.000,5" → 50000,5."""
    out: list[tuple[float, int]] = []
    if "." in text and all(len(g) == 3 for g in text.split(",")[0].split(".")[1:]):
        whole, _, frac = text.partition(",")
        out.append((float(whole.replace(".", "") + ("." + frac if frac else "")), len(frac)))
    if text.count(".") + text.count(",") <= 1:
        clean = text.replace(",", ".")
        out.append((float(clean), len(clean.split(".")[1]) if "." in clean else 0))
    return out


def _matches(number: float, decimals: int, candidates: Iterable[float]) -> bool:
    tolerance = 0.5 * 10**-decimals + 1e-9
    return any(abs(number - abs(c)) <= tolerance for c in candidates)


def _evidence(insight: Insight, summary: Summary) -> list[dict[str, Any]]:
    by_id = {r["id"]: r for r in summary.payload["results"]}
    return [by_id[ref] for ref in insight.evidence_refs]


def _allowed_numbers(cited: list[dict[str, Any]], trends: Mapping[str, dict[str, Any]]) -> list[float]:
    values = [float(r["value"]) for r in cited if r["value"] is not None]
    # Os meses das evidências também valem soltos: "há 21 e 18 meses" só tem "meses" depois do segundo número.
    out = list(values) + [float(m) for m in _allowed_months(cited)]
    for r in cited:
        out += [float(r[k]) for k in ("low", "high") if r[k] is not None]
        out += [float(n) for n in re.findall(r"\d+(?:[.,]\d+)?", r["name"].replace(",", "."))]
        t = trends.get(r["analyte"])
        if t is not None:
            out += [float(t["collections"]), float(t["streak"])]
            if t["change_pct"] is not None:
                out.append(float(t["change_pct"]))
    for a in values:
        for b in values:
            if a != b:
                out.append(a - b)
                if b != 0:
                    out.append((a - b) / b * 100)
    return out


def _allowed_months(cited: list[dict[str, Any]]) -> set[int]:
    months = {int(r["months_ago"]) for r in cited}
    return months | {abs(a - b) for a in months for b in months}


def check(insight: Insight, summary: Summary, terms: Terms | None = None) -> str | None:
    """`None` quando o insight passa; senão, o motivo do descarte."""
    terms = terms or load_terms()
    texts = [insight.title, insight.body, *insight.questions_for_doctor]
    if any(_CONTROL.search(t) for t in texts):
        return "control_chars"
    cited = _evidence(insight, summary)
    if insight.scope == "analyte" and not any(r["analyte"] == insight.analyte_slug for r in cited):
        return "analyte_not_in_evidence"
    worst = max((_SEVERITY_FOR_STATUS.get(r["status"], 0) for r in cited), default=0)
    if _SEVERITY[insight.severity] > worst:
        return "severity_inflated"
    plain = [normalize(t) for t in texts]
    for t in plain:
        for reason, pattern in terms.patterns:
            if pattern.search(t):
                return reason
    if any(_MONTH_NAME.search(t) or _YEAR.search(t) for t in plain):
        return "exact_date"
    months = _allowed_months(cited)
    trends = {t["analyte"]: t for t in summary.payload["trends"]}
    numbers = _allowed_numbers(cited, trends)
    for t in plain:
        for m in _PERIOD.finditer(t):
            n = int(m.group(1))
            ok = n in months if m.group(2).startswith("mes") else any(round(mo / 12) == n for mo in months if mo)
            if not ok:
                return "month_mismatch"
        rest = _PERIOD.sub(" ", t)
        for m in _NUMBER.finditer(rest):
            if not any(_matches(n, d, numbers) for n, d in _readings(m.group(1))):
                return "number_mismatch"
    return None
