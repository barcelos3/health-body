"""Insights (Fase 4, PR 10): o resumo sem identificação, o pedido ao modelo e a admissão mínima da resposta.

Sem banco nem rede: a série sintética vem dos gabaritos (como em `test_series.py`) e o provedor é o falso.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from test_series import CATALOG, RULES, _results  # o pytest põe tests/ no caminho (modo prepend)

from health_body_worker.analysis import insights as ai
from health_body_worker.analysis.run import AnalysisDeps, _trend_map
from health_body_worker.analysis.score import Result, classify_series
from health_body_worker.analysis.status import Reference
from health_body_worker.llm import FakeProvider, LLMError, LLMRequest, LLMResponse, _insights_answer

TODAY = date(2026, 12, 29)
BIRTH = date(1987, 5, 14)
SERIES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "series"


def _summary(results: list[Result] | None = None, **kw: Any) -> ai.Summary:
    results = results if results is not None else _results()
    statuses = classify_series(results, RULES)
    trends = _trend_map(results, cast(AnalysisDeps, SimpleNamespace(rules=RULES)))
    args: dict[str, Any] = {"today": TODAY, "sex": "F", "birth": BIRTH, **kw}
    return ai.build_summary(results, statuses, trends, CATALOG, **args)


def _answer(*items: dict[str, Any]) -> str:
    base = {"severity": "info", "title": "Título", "body": "Texto.", "questions_for_doctor": []}
    return json.dumps({"insights": [base | i for i in items]}, ensure_ascii=False)


def _ref(summary: ai.Summary, slug: str) -> list[str]:
    return [ref for ref, a in summary.analyte_of.items() if a == slug]


def test_resumo_da_serie_nao_identifica_a_pessoa() -> None:
    summary = _summary()
    sent = summary.text()
    person = json.loads((SERIES / "series.json").read_text(encoding="utf-8"))
    forbidden = [
        *person["person"]["name"].split(),
        person["person"]["birth"],
        "1987",
        *(d["laboratory"] for d in person["documents"]),
        *(d["collected_at"] for d in person["documents"]),
        "Vida Clara",
        "Horizonte",
    ]
    for word in forbidden:
        assert word not in sent, word
    payload = summary.payload
    # Faixas do laudo não dependem do sexo: ele não vai. Idade em décadas.
    assert payload["person"] == {"age_band": "30-39"}
    assert len(payload["results"]) == 18 * 5 and len(payload["trends"]) == 18
    assert set(payload["results"][0]) == {
        "id", "analyte", "name", "value", "qualifier", "unit", "low", "high", "status", "side", "months_ago"
    }  # fmt: skip
    ldl = [r for r in payload["results"] if r["analyte"] == "ldl"]
    assert [r["value"] for r in ldl] == [118, 124, 129, 135, 140]
    assert [r["months_ago"] for r in ldl] == [21, 18, 15, 9, 0]
    assert ldl[-1]["status"] == "attention" and ldl[-1]["name"] == "LDL colesterol"
    trend = next(t for t in payload["trends"] if t["analyte"] == "ldl")
    assert trend == {
        "analyte": "ldl",
        "collections": 5,
        "movement": "up",
        "direction": "worsening",
        "change_pct": 18.6,
        "streak": 5,
        "signal": True,
    }
    # Ids curtos em ordem, ligados só no worker aos resultados.
    assert list(summary.ids) == [f"r{n}" for n in range(1, 91)]
    assert set(summary.ids.values()) <= {r.observation_id for r in _results()}


def test_sexo_so_vai_quando_a_faixa_do_catalogo_depende_dele() -> None:
    hb = CATALOG.get("hemoglobina")
    assert hb is not None
    catalog_ref = [
        Result("x1", "hemoglobina", hb.category, date(2026, 11, 2), 13.1, None, Reference(12.0, 16.0, "catalog"), None)
    ]
    assert _summary(catalog_ref).payload["person"] == {"age_band": "30-39", "sex": "F"}
    assert "sex" not in _summary(catalog_ref, sex=None).payload["person"]
    assert _summary(catalog_ref, birth=None).payload["person"] == {"age_band": None, "sex": "F"}


def test_janela_e_teto_ficam_com_os_piores_primeiro(monkeypatch: pytest.MonkeyPatch) -> None:
    # A coleta de março de 2025 fica 25 meses atrás e sai da janela de 24.
    old = _summary(today=date(2027, 4, 15))
    assert all(r["months_ago"] <= ai.WINDOW_MONTHS for r in old.payload["results"])
    assert len(old.payload["results"]) == 18 * 4
    monkeypatch.setattr(ai, "MAX_RESULTS", 10)
    capped = _summary()
    kept = {r["analyte"] for r in capped.payload["results"]}
    assert len(capped.payload["results"]) == 10 and len(kept) == 2
    last = {r["analyte"]: r["status"] for r in capped.payload["results"]}
    assert "critical" in last.values()  # o potássio crítico entra antes dos normais
    assert {t["analyte"] for t in capped.payload["trends"]} == kept


def test_hash_da_entrada() -> None:
    a, b = _summary(), _summary()
    assert a.input_hash() == b.input_hash() and len(a.input_hash()) == 64
    assert a.input_hash("v2") != a.input_hash()
    assert _summary(today=date(2027, 1, 3)).input_hash() != a.input_hash()  # "há N meses" muda na virada do mês


def test_resposta_valida_vira_insights_com_os_ids_dos_resultados() -> None:
    summary = _summary()
    ldl = _ref(summary, "ldl")
    provider = FakeProvider()
    request = LLMRequest("m", ai.system_prompt(), summary.text(), ai.SCHEMA_NAME, ai.schema(), 2_000)
    provider.responses[request.key()] = LLMResponse(
        _answer(
            {
                "scope": "analyte",
                "analyte": "ldl",
                "severity": "attention",
                "evidence": [ldl[0], ldl[-1], ldl[-1]],
                "questions_for_doctor": ["Pergunta? ", " "],
            },
            {"scope": "analyte", "analyte": "ldl", "evidence": ["r999"]},
            {"scope": "analyte", "analyte": "pressao", "evidence": [ldl[0]]},
            {"scope": "overall", "analyte": "ldl", "evidence": [ldl[0]]},
            {"scope": "analyte", "analyte": None, "evidence": [ldl[0]]},
        ),
        "gpt-4.1-2025-04-14",
        900,
        150,
    )
    gen = ai.generate(summary, provider, model="m")
    assert gen.ok and gen.attempts == 1 and (gen.tokens_in, gen.tokens_out) == (900, 150)
    assert gen.discarded == ("unknown_evidence", "unknown_analyte", "scope_mismatch", "unknown_analyte")
    (insight,) = gen.insights
    assert insight.evidence_refs == (ldl[0], ldl[-1])
    assert insight.evidence_observation_ids == (summary.ids[ldl[0]], summary.ids[ldl[-1]])
    assert insight.questions_for_doctor == ("Pergunta?",) and insight.severity == "attention"
    (sent,) = provider.received
    assert sent.user == summary.text() and "Teresa" not in sent.user and sent.schema_name == "health_insights"


def test_resposta_fora_do_schema_tenta_de_novo_e_usa_a_reserva() -> None:
    summary = _summary()
    answers = iter(
        ['{"insights": "nada"}', "não é JSON", _answer({"scope": "overall", "analyte": None, "evidence": ["r1"]})]
    )

    class Seq:
        name = "seq"

        def __init__(self) -> None:
            self.models: list[str] = []

        def complete_json(self, request: LLMRequest) -> LLMResponse:
            self.models.append(request.model)
            return LLMResponse(next(answers), request.model, 10, 5)

    seq = Seq()
    gen = ai.generate(summary, seq, model="principal", fallback_model="reserva")
    assert gen.ok and gen.attempts == 3 and seq.models == ["principal", "principal", "reserva"]
    assert gen.attempt_errors == ("1:principal:schema", "2:principal:schema") and gen.tokens_in == 30
    assert len(gen.insights) == 1 and gen.model == "reserva"


def test_sem_resposta_valida_e_erros_do_provedor() -> None:
    summary = _summary()

    class Broken:
        name = "broken"

        def __init__(self, transient: bool) -> None:
            self.transient = transient

        def complete_json(self, request: LLMRequest) -> LLMResponse:
            raise LLMError("x", transient=self.transient)

    gen = ai.generate(summary, Broken(False), model="m")
    assert not gen.ok and gen.attempts == 2 and gen.attempt_errors == ("1:m:provider", "2:m:provider")
    with pytest.raises(LLMError):
        ai.generate(summary, Broken(True), model="m")
    # Texto longo demais ou insights demais: fora do schema.
    long = FakeProvider()
    for m in ("m",):
        req = LLMRequest(m, ai.system_prompt(), summary.text(), ai.SCHEMA_NAME, ai.schema(), 2_000)
        long.responses[req.key()] = LLMResponse(
            _answer({"scope": "overall", "analyte": None, "evidence": ["r1"], "body": "x" * 281}), m, 1, 1
        )
    assert not ai.generate(summary, long, model="m").ok


def test_provedor_falso_dos_e2e_responde_no_formato_certo() -> None:
    summary = _summary()
    answer = _insights_answer(summary.text())
    provider = FakeProvider(fallback=True)
    gen = ai.generate(summary, provider, model="m")
    assert gen.ok and gen.discarded == () and gen.model == "fake-insights"
    assert json.loads(answer)["insights"] and len(gen.insights) == 3
    assert {i.analyte_slug for i in gen.insights} <= set(summary.analyte_of.values())
    stable = json.loads(_insights_answer(json.dumps({"results": [{"id": "r1", "analyte": "ldl"}], "trends": []})))
    assert stable["insights"][0]["scope"] == "overall"


def test_faixas_de_idade() -> None:
    assert ai.age_band(date(1987, 12, 30), TODAY) == "30-39"
    assert ai.age_band(date(1986, 12, 29), TODAY) == "40-49"
    assert ai.months_between(date(2027, 1, 1), TODAY) == 0


def test_gravacao_do_modelo_real_para_a_serie_reproduz_no_ci() -> None:
    """A resposta do gpt-4.1 gravada por `scripts/record_insights.py` (mesmo resumo, mesmo dia) passa pela admissão.
    Lida pela segunda pasta do provedor falso, como nos e2e (`HB_LLM_RECORDINGS_DIR` com ":")."""
    recordings = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "llm" / f"insights-{ai.PROMPT_VERSION}"
    summary = _summary()
    gen = ai.generate(summary, FakeProvider(None, more=(recordings,)), model="gpt-4.1")
    assert gen.ok and gen.discarded == () and gen.model == "gpt-4.1-2025-04-14"
    assert len(gen.insights) == 5
    by_analyte = {i.analyte_slug: i for i in gen.insights}
    assert {"potassio", "ldl", "triglicerides", "vitamina-d"} <= set(by_analyte)
    assert by_analyte["potassio"].severity == "important" and by_analyte["ldl"].severity == "attention"
    for i in gen.insights:
        assert all(summary.analyte_of[ref] == i.analyte_slug for ref in i.evidence_refs)
