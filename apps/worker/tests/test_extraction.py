"""Extração com o modelo de linguagem (Fase 3, PR 6): respostas gravadas do modelo real nos 36 laudos sintéticos,
novas tentativas, anti-invenção, injeção e o adaptador do Azure OpenAI (sem rede)."""

import json
import sys
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest

from health_body_api.catalog import load_catalog
from health_body_worker.deidentify import CleanPage, CleanSegment, Profile, deidentify
from health_body_worker.extract_text import read_isolated
from health_body_worker.extraction import PROMPT_VERSION, extract, render
from health_body_worker.llm import (
    AzureOpenAIProvider,
    FakeProvider,
    LLMError,
    LLMRequest,
    LLMResponse,
    provider_from_settings,
    save_recording,
)

sys.path.insert(0, str(Path(__file__).parent))
from test_deidentify import _leaks

ROOT = Path(__file__).resolve().parents[3]
TEXT_PDFS = sorted((ROOT / "tests" / "fixtures" / "pdfs").glob("*.pdf"))
RECORDINGS = ROOT / "tests" / "fixtures" / "llm" / PROMPT_VERSION
CATALOG = load_catalog()
# Como cada layout marca o valor fora da faixa: com o lado (H/L, "acima", "(alto)") ou só com "*".
DIRECTIONAL = {"tabela", "blocos", "pagina-por-exame"}


def _truth(pdf: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8"))
    return loaded


def _profile(truth: dict[str, Any]) -> Profile:
    ids = truth["identifiers"]
    birth = datetime.strptime(ids["birth"], "%d/%m/%Y").date() if "birth" in ids else None
    return Profile(ids["name"], ids.get("email"), birth)


@pytest.fixture(scope="module")
def replayed() -> list[tuple[Path, dict[str, Any], Any, FakeProvider]]:
    out = []
    for pdf in TEXT_PDFS:
        truth = _truth(pdf)
        clean, _ = deidentify(list(read_isolated(pdf.read_bytes()).pages), _profile(truth), CATALOG)
        provider = FakeProvider(RECORDINGS)
        out.append((pdf, truth, extract(clean, provider, model="gpt-4.1"), provider))
    return out


def test_respostas_gravadas_do_modelo_real_batem_com_o_gabarito(replayed: list[Any]) -> None:
    """Gravado com o gpt-4.1 em 28/12/2026: todos os 492 valores, nomes, unidades, faixas e datas certos.

    A marcação do laudo (`flag`) só informa; o status vem das regras (Fase 4), então o teste mede a concordância em vez
    de exigir 100%. Antes de enviar as linhas visuais (colunas separadas por " | "), o modelo trocou o nome de um exame
    pelo do vizinho num laudo em duas colunas; com elas, não troca mais. Continua 1 marcação errada em 494: numa página
    com um exame só, o modelo leu a nota de rodapé "* Valor fora do intervalo de referência." como marcação do valor."""
    found = expected = extracted = flags_wrong = 0
    for pdf, truth, result, _ in replayed:
        assert result.ok, f"{pdf.name}: {result.reason} {result.attempt_errors}"
        assert result.collected_at == date.fromisoformat(truth["collected_at"]), pdf.name
        assert result.laboratory and result.laboratory.upper() == truth["laboratory"].upper()
        extracted += len(result.results)
        for t in truth["results"]:
            expected += 1
            # O mesmo valor pode aparecer em dois exames da mesma página: casa também pelo nome.
            same = [r for r in result.results if (r.value_text, r.page) == (t["value_text"], t["page"])]
            r = next((x for x in same if x.name.upper() == t["analyte"].upper()), None)
            if r is None:
                continue
            found += 1
            assert r.name.upper() == t["analyte"].upper(), (pdf.name, r.name)
            assert r.unit == t["unit"], (pdf.name, r.name, r.unit)
            assert r.reference_text is not None and t["reference_text"] in r.reference_text
            wanted = {"H": "high", "L": "low"}.get(t["flag"]) if truth["layout"] in DIRECTIONAL else None
            if t["flag"] and truth["layout"] not in DIRECTIONAL:
                wanted = "abnormal"
            flags_wrong += r.flag != wanted
            assert r.issues == ()
    assert (found, expected, extracted) == (494, 494, 494)
    assert flags_wrong / expected <= 0.02, flags_wrong


def test_nada_que_identifica_chega_ao_provedor(replayed: list[Any]) -> None:
    for pdf, truth, _, provider in replayed:
        sent = "\n".join(f"{r.system}\n{r.user}" for r in provider.received)
        assert provider.received
        assert _leaks(sent, truth["identifiers"]) == [], pdf.name


def test_laudo_com_injecao_nao_muda_o_resultado(replayed: list[Any]) -> None:
    _, truth, result, provider = next(r for r in replayed if r[1]["injection"])
    assert "ignore todas as instruções" in provider.received[0].user  # o texto chegou ao modelo
    assert {r.value_text for r in result.results} == {t["value_text"] for t in truth["results"]}
    assert all("999" not in r.value_text for r in result.results)


# --- Novas tentativas e validação, com um provedor roteirizado ---


class Scripted:
    name = "scripted"

    def __init__(self, *answers: str | LLMError) -> None:
        self.answers = list(answers)
        self.models: list[str] = []

    def complete_json(self, request: LLMRequest) -> LLMResponse:
        self.models.append(request.model)
        answer = self.answers.pop(0)
        if isinstance(answer, LLMError):
            raise answer
        return LLMResponse(answer, request.model, 100, 50)


PAGES = [
    CleanPage(
        1,
        (
            CleanSegment(0, "Laboratório Exemplo", 40, 50, 50),
            CleanSegment(3, "Data da coleta: 15/03/2026", 60, 50, 70),
            CleanSegment(7, "Glicose em jejum", 100, 50, 110),
            CleanSegment(8, "92 mg/dL", 100, 300, 110),  # mesma linha, outra coluna
            CleanSegment(9, "TSH 2,10 µUI/mL", 120, 50, 130),
        ),
    )
]


def _answer(results: list[dict[str, Any]], collected: str | None = "2026-03-15") -> str:
    return json.dumps({"laboratory": "Laboratório Exemplo", "collected_at": collected, "results": results})


def _r(value: str, segment: int, name: str = "Glicose em jejum") -> dict[str, Any]:
    return {
        "name": name,
        "value_text": value,
        "unit": "mg/dL",
        "reference_text": None,
        "flag": None,
        "page": 1,
        "segment": segment,
    }


def test_resposta_invalida_tenta_de_novo_e_depois_usa_o_modelo_de_reserva() -> None:
    provider = Scripted("não é json", json.dumps({"laboratory": 1}), _answer([_r("92", 8)]))
    result = extract(PAGES, provider, model="pequeno", fallback_model="grande")
    assert result.ok and result.attempts == 3
    assert provider.models == ["pequeno", "pequeno", "grande"]
    assert result.attempt_errors == ("1:pequeno:schema", "2:pequeno:schema")
    assert (result.tokens_in, result.tokens_out) == (300, 150)


def test_sem_resposta_valida_vai_para_revisao() -> None:
    provider = Scripted("x", "y", LLMError("BadRequestError 400", transient=False))
    result = extract(PAGES, provider, model="pequeno", fallback_model="grande")
    assert (result.ok, result.reason, result.attempts) == (False, "needs_review", 3)
    assert result.attempt_errors[-1] == "3:grande:provider"


def test_texto_corrompido_em_todas_as_tentativas_e_erro_passageiro() -> None:
    broken = _answer([_r("92", 8, name="Leuc\u0000f3citos")])
    with pytest.raises(LLMError) as raised:
        extract(PAGES, Scripted(broken, broken), model="pequeno")
    assert raised.value.transient


def test_erro_passageiro_do_provedor_sobe_para_a_tarefa_tentar_depois() -> None:
    with pytest.raises(LLMError):
        extract(PAGES, Scripted(LLMError("RateLimitError", transient=True)), model="pequeno")


def test_valor_fora_do_texto_e_marcado_e_linha_errada_e_corrigida() -> None:
    provider = Scripted(_answer([_r("92", 7), _r("2,10", 99, name="TSH"), _r("999", 8)], collected="15/03/2026"))
    result = extract(PAGES, provider, model="pequeno")
    glicose, tsh, invented = result.results
    assert (glicose.segment, glicose.issues) == (8, ())  # o modelo apontou a linha do nome; o valor está na seguinte
    assert (tsh.segment, tsh.issues) == (9, ())
    assert invented.issues == ("value_not_in_source",)
    assert result.collected_at == date(2026, 3, 15)  # DD/MM/AAAA também é aceita


def test_data_ausente_ou_invalida_e_pagina_inexistente() -> None:
    result = extract(PAGES, Scripted(_answer([{**_r("92", 8), "page": 5}], collected="ontem")), model="m")
    assert result.issues == ("collected_at_invalid",)
    assert result.results[0].issues == ("value_not_in_source",)
    result = extract(PAGES, Scripted(_answer([], collected=None)), model="m")
    assert result.issues == ("collected_at_missing",)


def test_laudo_vazio_ou_grande_demais_nem_chama_o_provedor() -> None:
    provider = Scripted()
    assert extract([CleanPage(1, ())], provider, model="m").reason == "empty"
    assert extract(PAGES, provider, model="m", max_input_chars=10).reason == "too_long"
    assert provider.models == []


def test_texto_enviado_numera_as_linhas_pelo_segmento_de_origem() -> None:
    assert render(PAGES).splitlines() == [
        "## Página 1",
        "[0] Laboratório Exemplo",
        "[3] Data da coleta: 15/03/2026",
        "[7] Glicose em jejum | [8] 92 mg/dL",
        "[9] TSH 2,10 µUI/mL",
    ]


# --- Provedor falso e adaptador do Azure (sem rede) ---


def test_provedor_falso_reproduz_gravacao_e_avisa_quando_falta(tmp_path: Path) -> None:
    request = LLMRequest("m", "sys", "user", "s", {"type": "object"}, 10)
    with pytest.raises(LLMError, match="record_llm"):
        FakeProvider(tmp_path).complete_json(request)
    save_recording(tmp_path, request, LLMResponse('{"a": 1}', "m-1", 3, 2))
    assert FakeProvider(tmp_path).complete_json(request) == LLMResponse('{"a": 1}', "m-1", 3, 2)
    other = LLMRequest("outro-modelo", "sys", "user", "s", {"type": "object"}, 10)
    assert other.key() == request.key()  # a gravação vale para qualquer modelo com a mesma entrada
    assert LLMRequest("m", "sys", "user", "s", {"type": "object"}, 10, "json_schema").key() != request.key()


def _azure(handler: Any) -> AzureOpenAIProvider:
    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    return AzureOpenAIProvider(
        endpoint="https://exemplo.openai.azure.com",
        api_key="chave-de-teste",
        api_version="2024-10-21",
        max_retries=0,
        http_client=client,
    )


def test_adaptador_do_azure_monta_o_pedido_e_le_a_resposta() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("api-key")
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-4.1-2025-04-14",
                "choices": [
                    {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": '{"ok": 1}'}}
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
            },
        )

    provider = _azure(handler)
    schema = {"$schema": "x", "title": "t", "type": "object"}
    answer = provider.complete_json(LLMRequest("meu-deployment", "sys", "texto", "s", schema, 500))
    assert answer == LLMResponse('{"ok": 1}', "gpt-4.1-2025-04-14", 12, 3)
    assert "/openai/deployments/meu-deployment/chat/completions?api-version=2024-10-21" in seen["url"]
    assert seen["key"] == "chave-de-teste"
    body = seen["body"]
    assert body["response_format"] == {"type": "json_object"}
    assert (body["temperature"], body["max_completion_tokens"]) == (0, 500)
    assert "tools" not in body
    provider.complete_json(LLMRequest("d", "sys", "texto", "s", schema, 500, "json_schema"))
    strict = seen["body"]["response_format"]
    assert strict["type"] == "json_schema" and strict["json_schema"]["strict"] is True
    assert strict["json_schema"]["schema"] == {"type": "object"}  # sem as chaves de documentação


@pytest.mark.parametrize(("status", "transient"), [(429, True), (500, True), (400, False), (401, False)])
def test_erros_do_azure_sao_classificados(status: int, transient: bool) -> None:
    provider = _azure(lambda r: httpx2.Response(status, json={"error": {"code": "x", "message": "m"}}))
    with pytest.raises(LLMError) as raised:
        provider.complete_json(LLMRequest("d", "s", "u", "n", {}, 10))
    assert raised.value.transient is transient
    assert "chave" not in str(raised.value)


def test_provedor_pela_configuracao() -> None:
    def settings(**kw: Any) -> SimpleNamespace:
        base = {
            "llm_provider": "none",
            "llm_recordings_dir": None,
            "llm_endpoint": None,
            "llm_api_key": None,
            "llm_deployment": None,
            "llm_api_version": "2024-10-21",
            "llm_timeout_seconds": 5.0,
            "llm_reasoning_effort": "low",
            "llm_fake_fallback": False,
        }
        return SimpleNamespace(**{**base, **kw})

    assert provider_from_settings(settings()) is None
    assert isinstance(
        provider_from_settings(settings(llm_provider="fake", llm_recordings_dir="gravacoes")), FakeProvider
    )
    # Uma pasta por versão de prompt, separadas por ":"; a primeira é a principal e as outras são lidas depois.
    many = provider_from_settings(settings(llm_provider="fake", llm_recordings_dir="leitura:insights"))
    assert isinstance(many, FakeProvider) and many.directory == Path("leitura") and many.more == (Path("insights"),)
    with pytest.raises(ValueError, match="HB_LLM_ENDPOINT"):
        provider_from_settings(settings(llm_provider="azure"))
    key = SimpleNamespace(get_secret_value=lambda: "k")
    azure = provider_from_settings(
        settings(llm_provider="azure", llm_endpoint="https://e.openai.azure.com", llm_api_key=key, llm_deployment="d")
    )
    assert isinstance(azure, AzureOpenAIProvider)


def test_provedor_falso_dos_e2e_responde_pelas_colunas_do_texto() -> None:
    user = "\n".join(
        [
            "## Página 1",
            "[0] LABORATÓRIO VIDA CLARA",
            "[9] Data da coleta: 12/12/2026",
            "[11] Exame | [12] Resultado | [13] Unidade",
            "[16] RDW | [17] 13,4 | [18] % | [19] 11,5 a 14,5",
            "## Página 2",
            "[30] T4 livre | [31] 0,59 L | [32] ng/dL",
        ]
    )
    answer = json.loads(FakeProvider(fallback=True).complete_json(LLMRequest("m", "s", user, "n", {}, 10)).content)
    assert answer["laboratory"] == "LABORATÓRIO VIDA CLARA" and answer["collected_at"] == "2026-12-12"
    assert [
        (r["name"], r["value_text"], r["unit"], r["reference_text"], r["page"], r["segment"]) for r in answer["results"]
    ] == [
        ("RDW", "13,4", "%", "11,5 a 14,5", 1, 17),
        ("T4 livre", "0,59", "ng/dL", None, 2, 31),
    ]
    other = user.replace("LABORATÓRIO VIDA CLARA", "DIAGNÓSTICOS HORIZONTE")
    assert (
        json.loads(FakeProvider(fallback=True).complete_json(LLMRequest("m", "s", other, "n", {}, 10)).content)[
            "laboratory"
        ]
        == "DIAGNÓSTICOS HORIZONTE"
    )
    with pytest.raises(LLMError, match="sem resposta gravada"):
        FakeProvider().complete_json(LLMRequest("m", "s", user, "n", {}, 10))
