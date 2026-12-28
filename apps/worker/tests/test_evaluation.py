"""Avaliação da leitura (Fase 3, PR 11; decisão D8): F1 por campo no CI com as respostas gravadas, custo e preços.

A meta de F1 ≥ 98% nos valores vale para a execução real (`scripts/evaluate_llm.py`); aqui, com as respostas gravadas
do mesmo modelo, o CI garante que leitura, remoção de identificação, extração e normalização não pioram.
"""

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest

from health_body_worker.deidentify import deidentify
from health_body_worker.evaluation import FIELDS, Report, markdown, score
from health_body_worker.extract_text import read_isolated
from health_body_worker.extraction import extract
from health_body_worker.llm import AzureOpenAIProvider, FakeProvider, LLMRequest
from health_body_worker.normalize import NormalizedExam, NormalizedResult, Person, normalize
from health_body_worker.pricing import PRICES, cost, price_of

sys.path.insert(0, str(Path(__file__).parent))
from test_extraction import CATALOG, RECORDINGS, TEXT_PDFS, _profile, _truth


@pytest.fixture(scope="module")
def report() -> Report:
    out = Report()
    for pdf in TEXT_PDFS:
        truth = _truth(pdf)
        pages = list(read_isolated(pdf.read_bytes()).pages)
        clean, _ = deidentify(pages, _profile(truth), CATALOG)
        extraction = extract(clean, FakeProvider(RECORDINGS), model="gpt-4.1")
        exam = normalize(extraction, pages, CATALOG, Person("F", date(1988, 3, 14)))
        out.documents.append(score(exam, truth, CATALOG, pdf.stem))
        out.tokens_in += extraction.tokens_in
        out.tokens_out += extraction.tokens_out
        out.cost += cost(extraction.model, extraction.tokens_in, extraction.tokens_out) or Decimal(0)
    return out


def test_f1_por_campo_com_as_respostas_gravadas(report: Report) -> None:
    assert len(report.documents) == 36
    f1 = {f: report.field(f).f1 for f in FIELDS}
    print("\n" + markdown({"gpt-4.1 (gravado)": report}, title="Leitura com as respostas gravadas"))
    assert f1["value"] >= 0.98 and f1["analyte"] >= 0.98 and f1["unit"] >= 0.98
    assert f1["reference"] >= 0.98 and f1["flag"] >= 0.98  # uma marcação errada conhecida (Ferro sérico)
    assert report.collected_at_rate == 1.0 and report.lab_rate == 1.0
    assert report.field("value").expected == 494


def test_custo_dos_laudos_gravados_tem_preco(report: Report) -> None:
    assert report.tokens_in > 0 and report.cost > 0
    per_doc = report.cost / len(report.documents)
    assert Decimal("0.001") < per_doc < Decimal("0.05")  # cerca de 1,5 mil tokens de entrada e 900 de saída por laudo


def _r(slug: str | None, value: float | None, page: int = 1, **over: Any) -> NormalizedResult:
    base: dict[str, Any] = dict(
        analyte_slug=slug, name_text=slug or "?", value_text=str(value), value_num=value, value_qualifier=None,
        unit="mg/dL", canonical_value=value, reference_text="70 a 99", ref_low=70.0, ref_high=99.0, ref_source="lab",
        flag=None, confidence=1.0, page=page, segment=1, bbox=None, reasons=(),
    )  # fmt: skip
    return NormalizedResult(**{**base, **over})


def test_pontuacao_conta_erros_lidos_a_mais_e_faltando() -> None:
    truth = {
        "collected_at": "2026-12-12",
        "laboratory": "Laboratório Vida Clara",
        "results": [
            {
                "analyte": "Glicose em jejum",
                "value": 92.0,
                "unit": "mg/dL",
                "reference_text": "70 a 99",
                "flag": "",
                "page": 1,
            },
            {
                "analyte": "Creatinina",
                "value": 1.01,
                "unit": "mg/dL",
                "reference_text": "0,50 a 1,10",
                "flag": "H",
                "page": 1,
            },
            {
                "analyte": "Potássio",
                "value": 4.6,
                "unit": "mmol/L",
                "reference_text": "3,5 a 5,1",
                "flag": "",
                "page": 2,
            },
        ],
    }
    exam = NormalizedExam(
        "LABORATÓRIO VIDA CLARA · Unidade Centro",
        date(2026, 12, 12),
        (
            _r("glicose-jejum", 92.0),  # tudo certo
            _r("creatinina", 1.1, reference_text="(VR: 0,50 a 1,10 mg/dL)", flag="high"),  # valor errado
            _r(None, 3.0),  # lido a mais, sem analito
        ),
    )
    s = score(exam, truth, CATALOG, "x")
    assert (s.fields["analyte"].correct, s.fields["analyte"].predicted, s.fields["analyte"].expected) == (2, 3, 3)
    assert s.fields["value"].correct == 1 and s.fields["flag"].correct == 2 and s.fields["unit"].correct == 2
    assert s.fields["reference"].correct == 2
    assert s.collected_at_ok and s.lab_ok
    assert "não lido: Potássio (pág. 2)" in s.misses and any(
        m.startswith("valor errado em Creatinina: lido") for m in s.misses
    )
    report = Report(documents=[s])
    assert report.field("value").precision == pytest.approx(1 / 3) and report.field("value").recall == pytest.approx(
        1 / 3
    )
    assert "F1 · Valor | 33.3%" in markdown({"m": report}, title="t")
    two = Report(documents=[s, score(exam, truth, CATALOG, "aurora-sem-linhas-2025-05-18-escaneado")])
    s.name = "vida-clara-tabela-2026-12-12"
    assert "| aurora-sem-linhas | 33.3% |" in markdown({"m": two}, title="t")


def test_precos_por_prefixo_e_custo() -> None:
    assert price_of("gpt-4.1-2025-04-14") == PRICES["gpt-4.1"]
    assert price_of("gpt-4.1-mini-2025-04-14") == PRICES["gpt-4.1-mini"]  # o prefixo mais longo vence
    assert price_of("gpt-5.6-sol-2026-07-09") == PRICES["gpt-5.6-sol"]
    assert price_of("gpt-4.1x") is None and price_of(None) is None
    assert cost("gpt-4.1", 1_000_000, 1_000_000) == Decimal("11.000000")
    assert cost("gpt-4.1-mini", 1450, 920) == Decimal("0.002257")
    assert cost("desconhecido", 10, 10) is None


def test_modelo_de_raciocinio_e_chamado_sem_temperatura() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        import json

        body = json.loads(request.content)
        bodies.append(body)
        if "temperature" in body:
            return httpx2.Response(
                400,
                json={
                    "error": {
                        "code": "unsupported_value",
                        "message": "Unsupported value: 'temperature' does not support 0",
                    }
                },
            )
        return httpx2.Response(
            200,
            json={
                "id": "x", "object": "chat.completion", "created": 0, "model": "gpt-5.6-sol-2026-07-09",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "{}"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14},
            },
        )  # fmt: skip

    provider = AzureOpenAIProvider(
        endpoint="https://exemplo.openai.azure.com",
        api_key="chave-de-teste",
        api_version="2024-10-21",
        max_retries=0,
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        reasoning_effort="minimal",
    )
    request = LLMRequest("raciocinio", "s", "u", "n", {}, 100)
    assert provider.complete_json(request).tokens_out == 4
    assert provider.complete_json(request).tokens_in == 10  # a segunda já vai sem temperatura
    assert [("temperature" in b, b.get("reasoning_effort")) for b in bodies] == [
        (True, None),
        (False, "minimal"),
        (False, "minimal"),
    ]
