"""Provedor de modelo de linguagem (Fase 3, PR 6, decisão D2; ADR 0008).

A extração só conhece a interface `LLMProvider`. Implementações:
- `AzureOpenAIProvider`: Azure OpenAI pelo SDK `openai`, com resposta em JSON (modo JSON por padrão; o schema é
  conferido no código, ver `LLMRequest.response_format`), sem ferramentas, temperatura 0 e tempo limite. Em produção,
  o deployment é do tipo Data Zone EUA (a inferência fica nos EUA); nos testes locais, é o recurso indicado pelo
  Diego, sempre com laudos sintéticos.
- `FakeProvider`: devolve respostas gravadas (chave = hash do que seria enviado) e guarda tudo o que recebeu, para o
  teste de que nada que identifica a pessoa chega ao provedor. É o que o CI usa: sem chave e sem rede.

A chave nunca é registrada em log; os erros guardam só o tipo e o código.
"""

import hashlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

ResponseFormat = Literal["json_object", "json_schema"]


class LLMError(Exception):
    """Falha ao falar com o provedor. `transient`: vale tentar de novo mais tarde (rede, limite de taxa, 5xx)."""

    def __init__(self, message: str, *, transient: bool) -> None:
        super().__init__(message)
        self.transient = transient


@dataclass(frozen=True)
class LLMRequest:
    model: str
    system: str
    user: str
    schema_name: str
    schema: Mapping[str, Any]
    max_output_tokens: int
    # "json_object": o modelo devolve JSON e o código confere o schema. "json_schema": modo estrito do provedor. No
    # gpt-4.1 de testes, o modo estrito troca letras acentuadas por escapes quebrados ("Leuc\\u0000f3citos") em 6 de 8
    # respostas; o modo JSON, com um exemplo no prompt, em nenhuma de 12 (medido em 28/12/2026).
    response_format: ResponseFormat = "json_object"

    def key(self) -> str:
        """Identifica o pedido sem o modelo: a mesma entrada com outro modelo reaproveita a gravação nos testes."""
        payload = json.dumps(
            {"system": self.system, "user": self.user, "schema": self.schema, "format": self.response_format},
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode()).hexdigest()


@dataclass(frozen=True)
class LLMResponse:
    content: str
    model: str
    tokens_in: int
    tokens_out: int


class LLMProvider(Protocol):
    name: str

    def complete_json(self, request: LLMRequest) -> LLMResponse: ...


def strict_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Tira as chaves de documentação da raiz, que o modo estrito não aceita."""
    return {k: v for k, v in schema.items() if k not in {"$schema", "$id", "title"}}


ReasoningEffort = Literal["minimal", "low", "medium", "high"]


def _response_format(request: LLMRequest) -> dict[str, Any]:
    if request.response_format == "json_schema":
        return {
            "type": "json_schema",
            "json_schema": {"name": request.schema_name, "strict": True, "schema": strict_schema(request.schema)},
        }
    return {"type": "json_object"}


class AzureOpenAIProvider:
    name = "azure-openai"

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        api_version: str,
        timeout: float = 60.0,
        max_retries: int = 2,
        http_client: Any = None,
        reasoning_effort: ReasoningEffort = "low",
    ) -> None:
        from openai import AzureOpenAI  # importado só quando o provedor real é usado

        self._client = AzureOpenAI(
            azure_endpoint=endpoint,
            api_key=api_key,
            api_version=api_version,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
        )
        # Modelos de raciocínio (família GPT-5) recusam `temperature=0`: descobertos no primeiro erro 400 e
        # chamados sem temperatura e com pouco raciocínio, para o custo não subir.
        self._reasoning_effort = reasoning_effort
        self._reasoning: set[str] = set()

    def complete_json(self, request: LLMRequest) -> LLMResponse:
        import openai

        try:
            params: dict[str, Any] = {
                "model": request.model,  # no Azure, o nome do deployment
                "messages": [
                    {"role": "system", "content": request.system},
                    {"role": "user", "content": request.user},
                ],
                "response_format": _response_format(request),
                "max_completion_tokens": request.max_output_tokens,
            }
            completion = self._create(request.model, params)
        except (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError) as exc:
            raise LLMError(type(exc).__name__, transient=True) from exc
        except openai.APIStatusError as exc:
            raise LLMError(f"{type(exc).__name__} {exc.status_code}", transient=False) from exc
        choice = completion.choices[0]
        usage = completion.usage
        return LLMResponse(
            content=choice.message.content or "",
            model=completion.model,
            tokens_in=usage.prompt_tokens if usage else 0,
            tokens_out=usage.completion_tokens if usage else 0,
        )

    def _create(self, model: str, params: dict[str, Any]) -> Any:
        import openai

        if model in self._reasoning:
            return self._client.chat.completions.create(**params, reasoning_effort=self._reasoning_effort)
        try:
            return self._client.chat.completions.create(**params, temperature=0)
        except openai.BadRequestError as exc:
            if not _is_temperature_error(exc):
                raise
            self._reasoning.add(model)
            return self._client.chat.completions.create(**params, reasoning_effort=self._reasoning_effort)


@dataclass
class FakeProvider:
    """Respostas gravadas em `<dir>/<chave>.json` (`directory` e, depois, `more`); pedido sem gravação levanta erro
    claro. Uma pasta por versão de prompt: `tests/fixtures/llm/2026-12-v1` (leitura) e `insights-v1`."""

    directory: Path | None = None
    responses: dict[str, LLMResponse] = field(default_factory=dict)
    received: list[LLMRequest] = field(default_factory=list)
    name: str = "fake"
    # Só para os e2e (HB_LLM_FAKE_FALLBACK): sem gravação, responde lendo as colunas do próprio texto. O texto de OCR
    # muda com a versão do Tesseract, então um laudo escaneado nunca tem gravação. Não é leitura de verdade.
    fallback: bool = False
    more: tuple[Path, ...] = ()

    def complete_json(self, request: LLMRequest) -> LLMResponse:
        self.received.append(request)
        key = request.key()
        if key in self.responses:
            return self.responses[key]
        for directory in (self.directory, *self.more):
            path = directory / f"{key}.json" if directory is not None else None
            if path is not None and path.exists():
                saved = json.loads(path.read_text(encoding="utf-8"))
                return LLMResponse(saved["content"], saved["model"], saved["tokens_in"], saved["tokens_out"])
        if self.fallback:
            if request.schema_name == "health_insights":
                return LLMResponse(_insights_answer(request.user), "fake-insights", 0, 0)
            return LLMResponse(_columns_answer(request.user), "fake-columns", 0, 0)
        raise LLMError(f"sem resposta gravada para {key[:12]}: rode scripts/record_llm.py", transient=False)


_CELL = re.compile(r"\[(\d+)\] ([^|]*)")
_VALUE = re.compile(r"^[<>]?=?\s*\d[\d.,]*")
_DATE = re.compile(r"coleta[^0-9]*(\d{2})/(\d{2})/(\d{4})", re.IGNORECASE)
# Primeira linha que parece nome de laboratório (os fictícios do conjunto sintético: "Laboratório", "Diagnósticos",
# "LabSaúde", "Instituto", "Análises Clínicas"). Só o provedor falso dos e2e usa.
_LAB = re.compile(r"LAB|DIAGN[OÓ]STICOS|INSTITUTO|AN[AÁ]LISES", re.IGNORECASE)


def _columns_answer(user: str) -> str:
    """Resposta montada das linhas "nome | valor | unidade | faixa" do texto enviado (provedor falso dos e2e)."""
    page, results, laboratory, collected = 1, [], None, None
    for line in user.splitlines():
        if line.startswith("## Página "):
            page = int(line.split()[-1])
            continue
        cells = [(int(i), text.strip()) for i, text in _CELL.findall(line)]
        if not cells:
            continue
        if laboratory is None and _LAB.search(cells[0][1]):
            laboratory = cells[0][1]
        if collected is None and (d := _DATE.search(line)):
            collected = f"{d.group(3)}-{d.group(2)}-{d.group(1)}"
        if len(cells) < 2 or not (m := _VALUE.match(cells[1][1])):
            continue
        results.append(
            {
                "name": cells[0][1],
                "value_text": m.group(0).strip(),
                "unit": cells[2][1] if len(cells) > 2 else None,
                "reference_text": cells[3][1] if len(cells) > 3 else None,
                "flag": None,
                "page": page,
                "segment": cells[1][0],
            }
        )
    return json.dumps({"laboratory": laboratory, "collected_at": collected, "results": results}, ensure_ascii=False)


_SEVERITY = {"normal": "info", "attention": "attention", "abnormal": "important", "critical": "important"}


def _insights_answer(user: str) -> str:
    """Insights montados do próprio resumo (provedor falso dos e2e): um por analito com sequência longa, com os números
    da entrada; sem nenhum, um geral. Não é texto de verdade, só a forma certa para a pipeline e as telas."""
    summary = json.loads(user)
    by_analyte: dict[str, list[dict[str, Any]]] = {}
    for r in summary["results"]:
        by_analyte.setdefault(r["analyte"], []).append(r)
    out: list[dict[str, Any]] = []
    for t in summary["trends"]:
        items = by_analyte.get(t["analyte"], [])
        if not (t["signal"] and items) or len(out) == 3:
            continue
        first, last = items[0], items[-1]
        out.append(
            {
                "scope": "analyte",
                "analyte": t["analyte"],
                "severity": _SEVERITY.get(last["status"], "info"),
                "title": f"{last['name']} em sequência de {t['streak']} coletas"[:80],
                "body": f"{last['name']} foi de {first['value']} para {last['value']} {last['unit']}."[:280],
                "evidence": [r["id"] for r in items],
                "questions_for_doctor": [],
            }
        )
    if not out and summary["results"]:
        first = summary["results"][0]
        out.append(
            {
                "scope": "overall",
                "analyte": None,
                "severity": "info",
                "title": "Resultados estáveis",
                "body": "Os resultados não mostram sequências longas.",
                "evidence": [first["id"]],
                "questions_for_doctor": [],
            }
        )
    return json.dumps({"insights": out}, ensure_ascii=False)


def save_recording(directory: Path, request: LLMRequest, response: LLMResponse) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{request.key()}.json"
    data = {
        "model": response.model,
        "tokens_in": response.tokens_in,
        "tokens_out": response.tokens_out,
        "content": response.content,
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _is_temperature_error(exc: Exception) -> bool:
    return "temperature" in str(getattr(exc, "message", exc)).lower()


def provider_from_settings(settings: Any) -> LLMProvider | None:
    """O provedor configurado (`HB_LLM_*`), ou `None` se a extração está desligada."""
    if settings.llm_provider == "none":
        return None
    if settings.llm_provider == "fake":
        # Várias pastas separadas por ":" (uma por versão de prompt).
        dirs = [Path(d) for d in (settings.llm_recordings_dir or "").split(os.pathsep) if d]
        return FakeProvider(dirs[0] if dirs else None, fallback=settings.llm_fake_fallback, more=tuple(dirs[1:]))
    if not (settings.llm_endpoint and settings.llm_api_key and settings.llm_deployment):
        raise ValueError(
            "HB_LLM_ENDPOINT, HB_LLM_API_KEY e HB_LLM_DEPLOYMENT são obrigatórias com HB_LLM_PROVIDER=azure"
        )
    return AzureOpenAIProvider(
        endpoint=settings.llm_endpoint,
        api_key=settings.llm_api_key.get_secret_value(),
        api_version=settings.llm_api_version,
        timeout=settings.llm_timeout_seconds,
        reasoning_effort=settings.llm_reasoning_effort,
    )
