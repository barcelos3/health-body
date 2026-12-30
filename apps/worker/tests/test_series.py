"""Série sintética de 5 coletas (Fase 4, PR 4): o que `series.json` espera é o que as regras calculam.

Usa os gabaritos dos laudos (o que está impresso), lidos pelas mesmas funções da normalização, então também confere
que o gerador escreve os laudos do jeito que a leitura entende.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from health_body_api.analysis.status import Reference, classify
from health_body_api.analysis.trend import Point, compute
from health_body_api.catalog import load_catalog
from health_body_api.rules import load_rules
from health_body_worker.analysis.score import Result, history
from health_body_worker.normalize import parse_reference, parse_value

SERIES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "series"
CATALOG = load_catalog()
RULES = load_rules()


def _load() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    summary = json.loads((SERIES / "series.json").read_text(encoding="utf-8"))
    docs = [
        json.loads((SERIES / d["file"].replace(".pdf", ".json")).read_text(encoding="utf-8"))
        for d in summary["documents"]
    ]
    return summary, docs


def _results() -> list[Result]:
    _, docs = _load()
    out = []
    for i, doc in enumerate(docs):
        for j, r in enumerate(doc["results"]):
            analyte = CATALOG.lookup(r["analyte"])
            assert analyte is not None, r["analyte"]
            qualifier, value = parse_value(r["value_text"])
            assert value is not None
            canonical = analyte.to_canonical(value, r["unit"])
            low, high = parse_reference(r["reference_text"])
            ref_low = analyte.to_canonical(low, r["unit"]) if low is not None else None
            ref_high = analyte.to_canonical(high, r["unit"]) if high is not None else None
            out.append(
                Result(
                    f"d{i}-r{j}",
                    analyte.slug,
                    analyte.category,
                    date.fromisoformat(doc["collected_at"]),
                    canonical,
                    qualifier,
                    Reference(ref_low, ref_high, "lab"),
                    analyte.critical,
                    doc["laboratory"],
                )
            )
    return out


def test_serie_tem_5_coletas_da_mesma_pessoa_e_um_laboratorio_diferente() -> None:
    summary, docs = _load()
    assert summary["synthetic"] is True and summary["rules_version"] == RULES.version
    assert len(docs) == 5 and {d["patient"] for d in docs} == {summary["person"]["name"]}
    assert [d["collected_at"] for d in docs] == sorted(d["collected_at"] for d in docs)
    assert len({d["laboratory"] for d in docs}) == 2


@pytest.mark.parametrize("name", list(json.loads((SERIES / "series.json").read_text(encoding="utf-8"))["analytes"]))
def test_esperado_da_serie_bate_com_as_regras(name: str) -> None:
    summary, _ = _load()
    expected = summary["analytes"][name]
    slug = CATALOG.lookup(name).slug  # type: ignore[union-attr]
    results = sorted((r for r in _results() if r.analyte == slug), key=lambda r: r.day)
    assert [round(r.value or 0, 4) for r in results] == pytest.approx(expected["values"])
    last = results[-1]
    trend = compute(
        [Point(r.day, r.value or 0, r.qualifier is not None, r.lab) for r in results], last.reference, RULES.trend
    )
    assert trend is not None and trend.lab_changed
    status = classify(
        last.value, last.qualifier, last.reference, last.critical, RULES.status, approaching=trend.approaching
    )
    assert status.status == expected["last_status"]
    if "direction" in expected:
        assert trend.direction == expected["direction"]
    if "streak" in expected:
        assert trend.streak == expected["streak"] and trend.signal


def test_nota_da_serie_cai_e_cobre_varias_categorias() -> None:
    h = history(_results(), RULES)
    assert len(h) == 5
    first, last = h[0], h[-1]
    assert first.score is not None and last.score is not None and last.score < first.score
    assert last.coverage == 8  # todas as categorias menos inflamação, que a série não tem
    assert last.top_observation_ids  # o potássio crítico e os outros alterados puxam para baixo


def test_regras_v2_nao_mudam_estado_nem_nota_da_serie() -> None:
    """A v2 só acrescenta os rótulos da nota (Fase 5, D3): estado e notas iguais aos da v1 na série inteira."""
    from health_body_worker.analysis.score import classify_series

    v1, v2 = load_rules(version=1), load_rules(version=2)
    results = _results()
    assert classify_series(results, v1) == classify_series(results, v2)
    h1, h2 = history(results, v1), history(results, v2)
    assert [(s.as_of, s.score, s.coverage) for s in h1] == [(s.as_of, s.score, s.coverage) for s in h2]
    assert v2.score.label_for(h2[-1].score) is not None
