"""Leitura da camada de texto do laudo (Fase 3, PR 3, tarefa 3.2), sempre no subprocesso isolado.

`read()` é pura e roda dentro do subprocesso (`isolation.py`): o pdfplumber devolve as palavras com a posição na
página, e este módulo as agrupa em **segmentos**. Palavras na mesma altura formam uma linha; um espaço horizontal grande
divide a linha em segmentos. Assim, um laudo em duas colunas não mistura o resultado de um exame com o do vizinho.

Uma página com menos de `MIN_USEFUL_CHARS` letras e números é marcada como imagem (`kind="image"`) e vai para o OCR
(PR 4). Também vai para o OCR a página coberta em boa parte por uma imagem e com pouco texto (um laudo escaneado com
um rodapé digital, por exemplo). O texto nunca é gravado: existe só na memória da tarefa (seção 2.1 do plano da Fase 3).

Limites (pendência A1 do checklist ASVS V5): o subprocesso tem teto de memória e de tempo, então um PDF com fluxos que
descompactam demais morre no limite e a leitura devolve `too_complex`, sem derrubar o worker. Uma página com palavras
demais também é `too_complex`.
"""

import io
import json
import sys
from dataclasses import asdict, dataclass
from typing import Any, Literal

from health_body_worker.isolation import apply_limits, run_isolated

MIN_USEFUL_CHARS = 30
MAX_WORDS_PER_PAGE = 6000
SCAN_COVERAGE = 0.5  # fração da página coberta por imagens a partir da qual o pouco texto não basta
SCAN_MAX_CHARS = 200
LINE_TOLERANCE = 3.0  # pontos: diferença máxima de altura entre palavras da mesma linha
SEGMENT_GAP = 12.0  # pontos: espaço horizontal que separa dois segmentos da mesma linha

Reason = Literal["too_complex", "unreadable", "too_many_pages"]


@dataclass(frozen=True)
class Word:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float
    conf: float | None = None  # confiança do OCR (0 a 100); vazio na camada de texto


@dataclass(frozen=True)
class Segment:
    """Trecho contínuo de uma linha, com a caixa que o envolve (em pontos, origem no canto superior esquerdo)."""

    text: str
    x0: float
    top: float
    x1: float
    bottom: float
    words: tuple[Word, ...]


@dataclass(frozen=True)
class Page:
    number: int  # a partir de 1
    width: float
    height: float
    kind: Literal["text", "image"]
    segments: tuple[Segment, ...]

    def text(self) -> str:
        """Texto da página, um segmento por linha, de cima para baixo e da esquerda para a direita."""
        return "\n".join(s.text for s in self.segments)


@dataclass(frozen=True)
class Reading:
    ok: bool
    reason: Reason | None = None
    pages: tuple[Page, ...] = ()

    @property
    def image_pages(self) -> tuple[int, ...]:
        return tuple(p.number for p in self.pages if p.kind == "image")


def out_of_memory(exc: BaseException) -> bool:
    """O pdfplumber embrulha o `MemoryError` numa exceção própria: procura na cadeia de causas e nos argumentos."""
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        e = stack.pop()
        if id(e) in seen:
            continue
        seen.add(id(e))
        if isinstance(e, MemoryError):
            return True
        stack.extend(x for x in (e.__cause__, e.__context__, *e.args) if isinstance(x, BaseException))
    return False


def _useful_chars(words: list[Word]) -> int:
    return sum(ch.isalnum() for w in words for ch in w.text)


def group_segments(words: list[Word]) -> tuple[Segment, ...]:
    """Agrupa as palavras em linhas (pela altura do meio) e divide cada linha onde houver espaço grande."""
    lines: list[list[Word]] = []
    for w in sorted(words, key=lambda w: ((w.top + w.bottom) / 2, w.x0)):
        mid = (w.top + w.bottom) / 2
        if lines and abs(mid - (lines[-1][0].top + lines[-1][0].bottom) / 2) <= LINE_TOLERANCE:
            lines[-1].append(w)
        else:
            lines.append([w])
    segments: list[Segment] = []
    for line in lines:
        line.sort(key=lambda w: w.x0)
        current: list[Word] = [line[0]]
        for w in line[1:]:
            if w.x0 - current[-1].x1 > SEGMENT_GAP:
                segments.append(_segment(current))
                current = [w]
            else:
                current.append(w)
        segments.append(_segment(current))
    return tuple(segments)


def _segment(words: list[Word]) -> Segment:
    return Segment(
        text=" ".join(w.text for w in words),
        x0=min(w.x0 for w in words),
        top=min(w.top for w in words),
        x1=max(w.x1 for w in words),
        bottom=max(w.bottom for w in words),
        words=tuple(words),
    )


def read(data: bytes, *, max_pages: int) -> Reading:
    """Lê todas as páginas. Roda dentro do subprocesso isolado (o pdfplumber interpreta conteúdo de fora)."""
    import pdfplumber  # dentro da função: só o subprocesso carrega a biblioteca

    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > max_pages:
                return Reading(False, "too_many_pages")
            pages = []
            for number, page in enumerate(pdf.pages, start=1):
                raw = page.extract_words(keep_blank_chars=False, use_text_flow=False)
                if len(raw) > MAX_WORDS_PER_PAGE:
                    return Reading(False, "too_complex")
                words = [
                    Word(
                        str(w["text"]), round(w["x0"], 1), round(w["top"], 1), round(w["x1"], 1), round(w["bottom"], 1)
                    )
                    for w in raw
                ]
                useful = _useful_chars(words)
                covered = sum(
                    max(0.0, float(i["x1"]) - float(i["x0"])) * max(0.0, float(i["bottom"]) - float(i["top"]))
                    for i in page.images
                ) / max(1.0, float(page.width) * float(page.height))
                scanned = covered >= SCAN_COVERAGE and useful < SCAN_MAX_CHARS
                kind: Literal["text", "image"] = "image" if useful < MIN_USEFUL_CHARS or scanned else "text"
                segments = group_segments(words) if kind == "text" and words else ()
                pages.append(Page(number, round(page.width, 1), round(page.height, 1), kind, segments))
    except Exception as exc:
        return Reading(False, "too_complex" if out_of_memory(exc) else "unreadable")
    return Reading(True, None, tuple(pages))


def _to_json(reading: Reading) -> dict[str, Any]:
    return asdict(reading)


def _from_json(answer: Any) -> Reading:
    pages = []
    for p in answer["pages"]:
        segments = tuple(
            Segment(s["text"], s["x0"], s["top"], s["x1"], s["bottom"], tuple(Word(**w) for w in s["words"]))
            for s in p["segments"]
        )
        pages.append(Page(p["number"], p["width"], p["height"], p["kind"], segments))
    return Reading(bool(answer["ok"]), answer["reason"], tuple(pages))


def read_isolated(
    data: bytes, *, max_pages: int = 100, memory_mb: int = 512, cpu_seconds: int = 60, timeout: float = 75.0
) -> Reading:
    """Lê o PDF no subprocesso isolado. Morreu no limite (memória, CPU ou tempo): `too_complex`."""
    args = [str(max_pages), str(memory_mb), str(cpu_seconds)]
    answer = run_isolated("health_body_worker.extract_text", args, data, timeout=timeout)
    if answer is None:
        return Reading(False, "too_complex")
    try:
        return _from_json(answer)
    except (TypeError, KeyError, ValueError):
        return Reading(False, "unreadable")


def _main() -> None:
    max_pages, memory_mb, cpu_seconds = (int(v) for v in sys.argv[1:4])
    apply_limits(memory_mb, cpu_seconds)
    reading = read(sys.stdin.buffer.read(), max_pages=max_pages)
    sys.stdout.write(json.dumps(_to_json(reading), ensure_ascii=False, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    _main()
