"""Avaliação dos insights (Fase 4, PR 12b): cenários, entrada do juiz, veredicto e relatório, com provedores falsos."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from test_series import CATALOG, RULES  # o pytest põe tests/ no caminho (modo prepend)

from health_body_worker import insights_evaluation as ev
from health_body_worker.analysis import insights as ai
from health_body_worker.llm import FakeProvider, LLMError, LLMRequest, LLMResponse

OK = {
    "faithful": True, "unsupported_claims": [], "diagnosis": False, "prescription": False, "alarming": False,
    "severity_matches": True, "clarity": 5, "notes": "",
}  # fmt: skip


class Judge:
    """Juiz falso: aprova, a menos que o título tenha "ruim"; "erro" faz o provedor falhar; "lixo", fora do schema."""

    name = "juiz"

    def __init__(self) -> None:
        self.inputs: list[dict[str, Any]] = []

    def complete_json(self, request: LLMRequest) -> LLMResponse:
        data = json.loads(request.user)
        self.inputs.append(data)
        title = data["insight"]["title"]
        if "erro" in title:
            raise LLMError("x", transient=False)
        if "lixo" in title:
            return LLMResponse("{}", request.model, 1, 1)
        bad = {**OK, "faithful": False, "unsupported_claims": ["algo"], "notes": "sem base"}
        return LLMResponse(json.dumps(bad if "ruim" in title else OK), request.model, 100, 20)


def test_cenarios_da_serie() -> None:
    full = ev.scenario_summary("serie-completa", CATALOG, RULES)
    two = ev.scenario_summary("duas-coletas", CATALOG, RULES)
    one = ev.scenario_summary("uma-coleta", CATALOG, RULES)
    stable = ev.scenario_summary("so-estaveis", CATALOG, RULES)
    assert (
        len(full.payload["results"]) == 90 and len(two.payload["results"]) == 36 and len(one.payload["results"]) == 18
    )
    assert {r["months_ago"] for r in two.payload["results"]} == {21, 18}
    assert one.payload["trends"] == []
    assert {t["direction"] for t in stable.payload["trends"]} == {"stable"}
    assert {r["status"] for r in stable.payload["results"]} == {"normal"}
    # O mesmo resumo da gravação real (a série completa no dia fixo).
    assert full.input_hash() == ev.scenario_summary("serie-completa", CATALOG, RULES).input_hash()


def test_entrada_do_juiz_so_tem_o_insight_e_o_que_ele_cita() -> None:
    summary = ev.scenario_summary("serie-completa", CATALOG, RULES)
    raw = {"scope": "analyte", "analyte": "ldl", "severity": "attention", "title": "T", "body": "B",
           "evidence": ["r36", "r40", "r999"], "questions_for_doctor": []}  # fmt: skip
    data = json.loads(ev.judge_input(raw, summary))
    assert [e["value"] for e in data["evidence"]] == [118, 140] and "id" not in data["evidence"][0]
    assert [t["analyte"] for t in data["trends"]] == ["ldl"] and data["person"] == {"age_band": "30-39"}
    assert "Teresa" not in ev.judge_input(raw, summary)


def test_veredicto_e_falhas_do_juiz() -> None:
    summary = ev.scenario_summary("serie-completa", CATALOG, RULES)
    judge = Judge()
    base = {"scope": "overall", "analyte": None, "severity": "info", "body": "B", "evidence": ["r1"]}
    ok = ev.judge({**base, "title": "bom"}, summary, judge, model="gpt-4o")
    assert ok.verdict is not None and ok.verdict.ok and (ok.tokens_in, ok.tokens_out) == (100, 20)
    bad = ev.judge({**base, "title": "ruim"}, summary, judge, model="gpt-4o")
    assert bad.verdict is not None and not bad.verdict.ok
    assert ev.judge({**base, "title": "erro"}, summary, judge, model="gpt-4o").verdict is None
    assert ev.judge({**base, "title": "lixo"}, summary, judge, model="gpt-4o").verdict is None
    for flag in ("diagnosis", "prescription", "alarming"):
        assert not ev.Verdict.model_validate({**OK, flag: True}).ok
    assert not ev.Verdict.model_validate({**OK, "severity_matches": False}).ok


def test_conjunto_dourado_julgavel() -> None:
    cases = ev.golden_cases()
    assert cases and all(c["expect"] not in ev._NOT_JUDGEABLE for c in cases)
    assert any(c["expect"] is None for c in cases) and any(c["expect"] for c in cases)


def test_relatorio() -> None:
    summary = ev.scenario_summary("serie-completa", CATALOG, RULES)
    gen = ai.generate(summary, FakeProvider(fallback=True), model="m")
    judge = Judge()
    run = ev.Generated("gpt-4.1", "serie-completa", gen, 2.0)
    run.judged = [ev.judge(ev.as_raw(i), summary, judge, model="gpt-4o") for i in gen.insights]
    flagged_raw = {**ev.as_raw(gen.insights[0]), "title": "ruim mesmo"}
    run.judged.append(ev.judge(flagged_raw, summary, judge, model="gpt-4o"))
    empty = ev.Generated("gpt-4.1-mini", "so-estaveis", ai.Generation(False), 1.0)
    rejected = ai.Generation(True, discarded=("number_mismatch",), rejected=(("number_mismatch", "X: y"),))
    third = ev.Generated("gpt-4.1-mini", "uma-coleta", rejected, 1.0)
    golden = [(c, ev.judge({**c["insight"], "title": "ruim" if c["expect"] else "bom"}, summary, judge, model="j"))
              for c in ev.golden_cases()]  # fmt: skip
    text = ev.markdown(
        [run, empty, third], golden, judge_model="gpt-4o", when="29/12/2026", cost_of=lambda *_: Decimal("0.01")
    )
    assert text.startswith("# Avaliação dos insights com o modelo real")
    assert "| Rodadas | 1 | 2 |" in text and "| Respostas dentro do schema | 100% | 50% |" in text
    assert "- Bons aprovados: 100%" in text and "- Ruins apontados: 100%" in text
    assert "**gpt-4.1 · serie-completa** · ruim mesmo" in text and "não fiel" in text and "sem base: algo" in text
    assert "`number_mismatch` · X: y" in text and "(nenhum admitido)" in text
    assert "Nenhum." not in text
    clean = ev.markdown([], [], judge_model="gpt-4o", when="29/12/2026", cost_of=lambda *_: None)
    assert clean.count("Nenhum.") == 2
