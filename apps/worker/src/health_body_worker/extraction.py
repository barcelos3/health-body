"""Extração estruturada com o modelo de linguagem (Fase 3, PR 6, tarefa 3.5).

Recebe só as páginas já sem identificação (`deidentify.py`), com cada linha numerada pelo índice do segmento de origem.
O modelo devolve o JSON de `packages/contracts/extraction.schema.json` seguindo o prompt versionado em
`prompts/extraction/<versão>.md`. Nada aqui decide status: o modelo transcreve, as regras decidem (ADR 0002).

Tentativas: o modelo principal duas vezes e, se ainda não houver resposta válida, o de reserva uma vez. Resposta fora
do schema, ou com caracteres de controle nos textos (o modelo às vezes quebra letras acentuadas), nunca é usada. Sem
resposta válida, o documento vai para revisão (`needs_review`). Erro passageiro do provedor (rede, limite de taxa) sobe
como `LLMError` para a tarefa tentar de novo mais tarde.

Anti-invenção (decisão D7): cada valor precisa estar no texto da linha que o modelo indicou. Se estiver noutra linha da
mesma página, a referência é corrigida; se não estiver na página, o resultado fica marcado `value_not_in_source` e vai
para revisão.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from health_body_worker.deidentify import CleanPage, CleanSegment
from health_body_worker.extract_text import LINE_TOLERANCE
from health_body_worker.llm import LLMError, LLMProvider, LLMRequest, ResponseFormat

PROMPT_VERSION = "2026-12-v1"
PROMPTS = Path(__file__).resolve().parents[2] / "prompts" / "extraction"
SCHEMA_PATH = Path(__file__).resolve().parents[4] / "packages" / "contracts" / "extraction.schema.json"
SCHEMA_NAME = "lab_report_extraction"

Reason = Literal["needs_review", "too_long", "empty"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Result(_Model):
    name: str
    value_text: str
    unit: str | None
    reference_text: str | None
    flag: Literal["high", "low", "abnormal"] | None
    page: int
    segment: int


class _Answer(_Model):
    laboratory: str | None
    collected_at: str | None
    results: list[_Result]

    def has_control_chars(self) -> bool:
        """O modelo às vezes devolve escapes quebrados no lugar de letras acentuadas ("LABORAT\\u0000RIO"), mesmo com
        temperatura 0. Resposta assim não é usada: conta como inválida e vai para a próxima tentativa."""
        texts = [self.laboratory, self.collected_at]
        for r in self.results:
            texts += [r.name, r.value_text, r.unit, r.reference_text]
        return any(_CONTROL.search(t) for t in texts if t)


@dataclass(frozen=True)
class ExtractedResult:
    name: str
    value_text: str
    unit: str | None
    reference_text: str | None
    flag: str | None
    page: int
    segment: int  # índice do segmento de origem em `Page.segments` (não o do texto limpo)
    issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class Extraction:
    ok: bool
    reason: Reason | None = None
    laboratory: str | None = None
    collected_at: date | None = None
    results: tuple[ExtractedResult, ...] = ()
    issues: tuple[str, ...] = ()
    model: str | None = None
    prompt_version: str = PROMPT_VERSION
    attempts: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    input_hash: str = ""
    attempt_errors: tuple[str, ...] = field(default_factory=tuple)


@cache
def system_prompt(version: str = PROMPT_VERSION) -> str:
    return (PROMPTS / f"{version}.md").read_text(encoding="utf-8")


@cache
def schema() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return loaded


def visual_lines(page: CleanPage) -> list[list[CleanSegment]]:
    """Segmentos agrupados pela linha da página (mesma altura), da esquerda para a direita."""
    lines: list[list[CleanSegment]] = []
    for s in sorted(page.segments, key=lambda s: ((s.top + s.bottom) / 2, s.x0)):
        mid = (s.top + s.bottom) / 2
        if lines and abs(mid - (lines[-1][0].top + lines[-1][0].bottom) / 2) <= LINE_TOLERANCE:
            lines[-1].append(s)
        else:
            lines.append([s])
    return [sorted(line, key=lambda s: s.x0) for line in lines]


def render(pages: list[CleanPage]) -> str:
    """O texto enviado ao modelo: página a página, uma linha da página por linha de texto. Os segmentos de uma mesma
    linha (colunas) vêm separados por " | ", cada um com o índice do segmento de origem entre colchetes. Sem isso, um
    laudo em duas colunas chega intercalado e o modelo pode trocar o nome de um exame pelo do vizinho."""
    blocks = []
    for page in pages:
        lines = [" | ".join(f"[{s.index}] {s.text}" for s in line) for line in visual_lines(page)]
        blocks.append(f"## Página {page.number}\n" + "\n".join(lines))
    return "\n\n".join(blocks)


_SPACES = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _compact(text: str) -> str:
    return _SPACES.sub("", text)


def _locate(result: _Result, pages: dict[int, CleanPage]) -> tuple[int, int, tuple[str, ...]]:
    """Confere o valor na linha indicada; procura na página se não estiver lá. Devolve (página, segmento, problemas)."""
    page = pages.get(result.page)
    value = _compact(result.value_text)
    if page is None or not value:
        return result.page, result.segment, ("value_not_in_source",)
    by_index = {s.index: s for s in page.segments}
    cited = by_index.get(result.segment)
    if cited is not None and value in _compact(cited.text):
        return result.page, result.segment, ()
    candidates = [s for s in page.segments if value in _compact(s.text)]
    if candidates:
        nearest = min(candidates, key=lambda s: abs(s.index - result.segment))
        return result.page, nearest.index, ()
    return result.page, result.segment, ("value_not_in_source",)


def _parse_date(text: str | None) -> tuple[date | None, tuple[str, ...]]:
    """AAAA-MM-DD, como pede o schema; aceita também DD/MM/AAAA, que o modelo às vezes copia do laudo."""
    if not text:
        return None, ("collected_at_missing",)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date(), ()
        except ValueError:
            continue
    return None, ("collected_at_invalid",)


def extract(
    pages: list[CleanPage],
    provider: LLMProvider,
    *,
    model: str,
    fallback_model: str | None = None,
    max_input_chars: int = 60_000,
    max_output_tokens: int = 8_000,
    prompt_version: str = PROMPT_VERSION,
    response_format: ResponseFormat = "json_object",
) -> Extraction:
    user = render(pages)
    input_hash = hashlib.sha256(f"{prompt_version}\n{user}".encode()).hexdigest()
    if not any(p.segments for p in pages):
        return Extraction(False, "empty", input_hash=input_hash, prompt_version=prompt_version)
    if len(user) > max_input_chars:
        return Extraction(False, "too_long", input_hash=input_hash, prompt_version=prompt_version)
    plan = [model, model] + ([fallback_model] if fallback_model else [])
    by_number = {p.number: p for p in pages}
    tokens_in = tokens_out = 0
    errors: list[str] = []
    for attempt, current in enumerate(plan, start=1):
        request = LLMRequest(
            current, system_prompt(prompt_version), user, SCHEMA_NAME, schema(), max_output_tokens, response_format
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
        if answer.has_control_chars():
            errors.append(f"{attempt}:{current}:control_chars")
            continue
        results = []
        for r in answer.results:
            page, segment, issues = _locate(r, by_number)
            results.append(
                ExtractedResult(r.name, r.value_text, r.unit, r.reference_text, r.flag, page, segment, issues)
            )
        collected, date_issues = _parse_date(answer.collected_at)
        return Extraction(
            ok=True,
            laboratory=answer.laboratory,
            collected_at=collected,
            results=tuple(results),
            issues=date_issues,
            model=response.model,
            prompt_version=prompt_version,
            attempts=attempt,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            input_hash=input_hash,
            attempt_errors=tuple(errors),
        )
    if errors and all(e.endswith(":control_chars") for e in errors):
        # Só texto corrompido, que vem em rajadas do lado do serviço: a tarefa tenta de novo mais tarde.
        raise LLMError("respostas com caracteres de controle em todas as tentativas", transient=True)
    return Extraction(
        False,
        "needs_review",
        prompt_version=prompt_version,
        attempts=len(plan),
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        input_hash=input_hash,
        attempt_errors=tuple(errors),
    )
