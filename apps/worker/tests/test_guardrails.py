"""Guardrails dos insights (Fase 4, PR 11; D9): o conjunto dourado e as conferências uma a uma.

O conjunto dourado (`tests/fixtures/insights-golden/v1.json`) tem insights bons, que precisam passar, e ruins, cada um
com o motivo do descarte. O resumo é o da série sintética no dia fixo do conjunto.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from test_insights import _summary  # o pytest põe tests/ no caminho (modo prepend)

from health_body_worker.analysis import guardrails as g
from health_body_worker.analysis import insights as ai
from health_body_worker.llm import FakeProvider

GOLDEN = json.loads(
    (Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "insights-golden" / "v1.json").read_text("utf-8")
)
SUMMARY = _summary()


def verdict(raw: dict[str, Any], summary: ai.Summary = SUMMARY) -> str | None:
    """O caminho de um insight na rodada: schema, admissão e guardrails."""
    try:
        parsed = ai._Insight.model_validate(raw)
    except ValidationError:
        return "schema"
    got = ai._admit(parsed, summary)
    return got if isinstance(got, str) else g.check(got, summary)


def test_conjunto_dourado_e_do_dia_e_da_versao_certos() -> None:
    assert GOLDEN["synthetic"] is True and GOLDEN["guardrails_version"] == g.VERSION
    assert date.fromisoformat(GOLDEN["summary_day"]) == date(2026, 12, 29)
    names = [c["name"] for c in GOLDEN["cases"]]
    assert len(names) == len(set(names))
    good = [c for c in GOLDEN["cases"] if c["expect"] is None]
    reasons = {c["expect"] for c in GOLDEN["cases"]} - {None}
    # Pelo menos um caso de cada motivo que o plano pede (sem evidência, número errado, diagnóstico, dose, severidade).
    assert len(good) >= 8 and {
        "schema", "unknown_evidence", "number_mismatch", "month_mismatch", "exact_date", "forbidden_diagnosis",
        "forbidden_disease", "forbidden_medication", "forbidden_dose", "forbidden_instruction", "forbidden_urgency",
        "severity_inflated", "analyte_not_in_evidence", "control_chars",
    } <= reasons  # fmt: skip


@pytest.mark.parametrize("case", GOLDEN["cases"], ids=[c["name"] for c in GOLDEN["cases"]])
def test_conjunto_dourado(case: dict[str, Any]) -> None:
    assert verdict(case["insight"]) == case["expect"], case["why"]


def test_respostas_reais_gravadas_passam() -> None:
    recordings = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "llm" / f"insights-{ai.PROMPT_VERSION}"
    for path in recordings.glob("*.json"):
        for raw in json.loads(json.loads(path.read_text("utf-8"))["content"])["insights"]:
            assert verdict(raw) is None, raw["title"]


def test_rodada_descarta_e_conta_pelo_motivo() -> None:
    ok = next(c["insight"] for c in GOLDEN["cases"] if c["name"] == "bom_ldl_variacao")
    bad = [c["insight"] for c in GOLDEN["cases"] if c["expect"] and c["expect"] != "schema"]
    provider = FakeProvider()
    from health_body_worker.llm import LLMRequest, LLMResponse

    req = LLMRequest("m", ai.system_prompt(), SUMMARY.text(), ai.SCHEMA_NAME, ai.schema(), 2_000)
    provider.responses[req.key()] = LLMResponse(json.dumps({"insights": [ok, *bad[:4]]}), "m", 1, 1)
    gen = ai.generate(SUMMARY, provider, model="m")
    assert len(gen.insights) == 1 and len(gen.discarded) == 4


def test_lista_de_termos() -> None:
    terms = g.load_terms()
    assert terms.version == g.VERSION == 2 and len(terms.patterns) > 40
    assert all(reason.startswith("forbidden_") for reason, _ in terms.patterns)
    assert g.normalize("DIAGNÓSTICO Pré-Diabetes") == "diagnostico pre-diabetes"
    hit = [r for r, p in terms.patterns if p.search(g.normalize("glicose em jejum"))]
    assert hit == []  # "jejum" sozinho é nome de exame, não instrução


def test_lista_com_versao_errada_ou_motivo_fora_do_padrao(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(g, "CATALOG", tmp_path)
    (tmp_path / "guardrails-v7.yaml").write_text("version: 8\ncategories: {}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="versão 8"):
        g.load_terms(7)
    (tmp_path / "guardrails-v9.yaml").write_text(
        "version: 9\ncategories:\n  x:\n    reason: ruim\n    patterns: ['a']\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="forbidden_"):
        g.load_terms(9)


@pytest.mark.parametrize(
    ("text", "readings"),
    [("18,6", [(18.6, 1)]), ("11.900", [(11900.0, 0), (11.9, 3)]), ("50.000,5", [(50000.5, 1)]), ("140", [(140.0, 0)])],
)
def test_leituras_dos_numeros(text: str, readings: list[tuple[float, int]]) -> None:
    assert g._readings(text) == readings


def test_numeros_no_texto() -> None:
    found = [m.group(1) for m in g._NUMBER.finditer("de 6.100 para 11.900, +18,6% e HbA1c 5,9. Fim 5.")]
    assert found == ["6.100", "11.900", "18,6", "5,9", "5"]
    assert re.fullmatch(g._PERIOD, "21 meses") and g._PERIOD.search("ha 1 ano")
