"""OCR das páginas só de imagem (Fase 3, PR 4, tarefa 3.3), no subprocesso isolado.

Para cada página marcada como imagem pela leitura do texto (`extract_text.py`), o subprocesso:
1. desenha a página com o pypdfium2 a 300 dpi, em tons de cinza, com teto de pixels (pendência A1 do ASVS V5);
2. passa a imagem ao Tesseract 5 (`por`) pela entrada padrão e lê o resultado em TSV pela saída padrão, sem arquivo
   temporário (o subprocesso não pode gravar em disco);
3. devolve as palavras com a posição convertida para pontos do PDF, a confiança de cada uma (0 a 100) e os mesmos
   segmentos da leitura do texto.

Por que não o OCRmyPDF nem o pytesseract: o primeiro gera um PDF novo, que não usamos, e o caminho padrão dele usa o
Ghostscript (AGPL); o segundo grava a imagem e o resultado em arquivos temporários. Ver a decisão D1 do plano da Fase 3.

Uma página por subprocesso, para o teto de CPU e de tempo valer por página. O texto lido nunca é gravado.
"""

import io
import json
import math
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from typing import Any, Literal

from health_body_worker.extract_text import Page, Segment, Word, group_segments, out_of_memory
from health_body_worker.isolation import apply_limits, run_isolated

DPI = 300
MIN_DPI = 150  # abaixo disso o Tesseract erra demais: a página é grande demais para ler automaticamente
MAX_MEGAPIXELS = 40
MAX_OCR_PAGES = 20
MIN_WORD_CONFIDENCE = 0  # o Tesseract usa -1 para caixas sem palavra
TESSERACT = "tesseract"

Reason = Literal["too_large", "too_complex", "unreadable", "too_many_pages"]


@dataclass(frozen=True)
class OcrPage:
    ok: bool
    reason: Reason | None = None
    page: Page | None = None
    confidence: float | None = None  # média das palavras, ponderada pelo número de caracteres (0 a 1)
    dpi: float | None = None


def render_scale(width_pt: float, height_pt: float, *, dpi: int = DPI, max_megapixels: int = MAX_MEGAPIXELS) -> float:
    """Escala (pixels por ponto) para desenhar a página: `dpi`, ou menos se passar do teto de pixels."""
    scale = dpi / 72
    pixels = width_pt * scale * height_pt * scale
    if pixels > max_megapixels * 1_000_000:
        scale *= math.sqrt(max_megapixels * 1_000_000 / pixels)
    return scale


def parse_tsv(tsv: str, scale: float) -> list[Word]:
    """Palavras do TSV do Tesseract (nível 5), com a caixa convertida de pixels para pontos."""
    words = []
    for line in tsv.splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) != 12 or cols[0] != "5":
            continue
        text = cols[11].strip()
        conf = float(cols[10])
        if not text or conf < MIN_WORD_CONFIDENCE:
            continue
        left, top, width, height = (int(v) / scale for v in cols[6:10])
        words.append(
            Word(text, round(left, 1), round(top, 1), round(left + width, 1), round(top + height, 1), round(conf, 1))
        )
    return words


def confidence(words: list[Word]) -> float:
    total = sum(len(w.text) for w in words)
    if total == 0:
        return 0.0
    return round(sum((w.conf or 0) * len(w.text) for w in words) / total / 100, 3)


def ocr_page(
    data: bytes, number: int, *, tesseract: str = TESSERACT, dpi: int = DPI, max_megapixels: int = MAX_MEGAPIXELS
) -> OcrPage:
    """Desenha e lê uma página (a partir de 1). Roda dentro do subprocesso isolado."""
    import pypdfium2 as pdfium  # dentro da função: só o subprocesso carrega a biblioteca

    try:
        pdf = pdfium.PdfDocument(data)
        try:
            page = pdf[number - 1]
            width, height = page.get_size()
            scale = render_scale(width, height, dpi=dpi, max_megapixels=max_megapixels)
            if scale * 72 < MIN_DPI:
                return OcrPage(False, "too_large")
            image = page.render(scale=scale, grayscale=True).to_pil()
        finally:
            pdf.close()
        png = io.BytesIO()
        image.save(png, "PNG")
    except Exception as exc:
        return OcrPage(False, "too_complex" if out_of_memory(exc) else "unreadable")
    try:
        done = subprocess.run(  # noqa: S603 - comando fixo, sem shell; a imagem vai pela entrada padrão
            [tesseract, "stdin", "stdout", "-l", "por", "--psm", "3", "tsv"],
            input=png.getvalue(),
            capture_output=True,
            check=False,
            # O mesmo ambiente vazio do subprocesso, com uma thread só (o teto de CPU vale por processo).
            env={"PATH": os.defpath, "LANG": "C.UTF-8", "OMP_THREAD_LIMIT": "1"},
        )
    except OSError:
        return OcrPage(False, "unreadable")
    if done.returncode != 0:
        return OcrPage(False, "unreadable")
    words = parse_tsv(done.stdout.decode("utf-8", errors="replace"), scale)
    result = Page(number, round(width, 1), round(height, 1), "image", group_segments(words) if words else ())
    return OcrPage(True, None, result, confidence(words), round(scale * 72, 1))


def _page_from_json(p: dict[str, Any]) -> Page:
    segments = tuple(
        Segment(s["text"], s["x0"], s["top"], s["x1"], s["bottom"], tuple(Word(**w) for w in s["words"]))
        for s in p["segments"]
    )
    return Page(p["number"], p["width"], p["height"], p["kind"], segments)


def ocr_page_isolated(
    data: bytes,
    number: int,
    *,
    tesseract: str = TESSERACT,
    memory_mb: int = 1024,
    cpu_seconds: int = 60,
    timeout: float = 90.0,
) -> OcrPage:
    """OCR de uma página no subprocesso isolado. Morreu no limite (memória, CPU ou tempo): `too_complex`."""
    args = [str(number), tesseract, str(memory_mb), str(cpu_seconds)]
    answer = run_isolated("health_body_worker.ocr", args, data, timeout=timeout)
    if answer is None:
        return OcrPage(False, "too_complex")
    try:
        page = _page_from_json(answer["page"]) if answer["page"] else None
        return OcrPage(bool(answer["ok"]), answer["reason"], page, answer["confidence"], answer["dpi"])
    except (TypeError, KeyError, ValueError):
        return OcrPage(False, "unreadable")


def ocr_pages(data: bytes, numbers: tuple[int, ...], **kwargs: Any) -> list[OcrPage]:
    """OCR das páginas indicadas, uma por subprocesso. Mais de `MAX_OCR_PAGES`: nenhuma é lida (vai para revisão)."""
    if len(numbers) > MAX_OCR_PAGES:
        return [OcrPage(False, "too_many_pages")]
    return [ocr_page_isolated(data, n, **kwargs) for n in numbers]


def _main() -> None:
    number, tesseract, memory_mb, cpu_seconds = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    apply_limits(memory_mb, cpu_seconds)
    result = ocr_page(sys.stdin.buffer.read(), int(number), tesseract=tesseract)
    sys.stdout.write(json.dumps(asdict(result), ensure_ascii=False, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    _main()
