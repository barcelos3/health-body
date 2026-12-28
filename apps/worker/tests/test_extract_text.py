"""Leitura do texto do laudo (Fase 3, PR 3): segmentos com posição, páginas só de imagem e limites do subprocesso."""

import io
import json
import os
import time
import zlib
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from health_body_worker import extract_text
from health_body_worker.extract_text import Word, group_segments, out_of_memory, read, read_isolated

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"
TEXT_PDFS = sorted((FIXTURES / "pdfs").glob("*.pdf"))
SCANNED_PDFS = sorted((FIXTURES / "pdfs-scanned").glob("*.pdf"))


def _truth(pdf: Path) -> dict[str, object]:
    return json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("pdf", TEXT_PDFS, ids=lambda p: p.stem)
def test_laudo_com_texto_vira_segmentos_e_todo_valor_aparece_na_pagina_certa(pdf: Path) -> None:
    reading = read_isolated(pdf.read_bytes())
    assert reading.ok, reading.reason
    assert reading.image_pages == ()
    truth = _truth(pdf)
    for r in truth["results"]:  # type: ignore[attr-defined]
        page = reading.pages[r["page"] - 1]
        text = page.text()
        assert r["value_text"] in text, f"{r['analyte']}={r['value_text']} fora da página {r['page']}"
        assert r["analyte"].upper() in text.upper()  # o layout em blocos imprime o nome em maiúsculas
    for segment in (s for p in reading.pages for s in p.segments):
        assert 0 <= segment.x0 <= segment.x1 and 0 <= segment.top <= segment.bottom
        assert segment.text == " ".join(w.text for w in segment.words)


def test_duas_colunas_nao_misturam_resultados_no_mesmo_segmento() -> None:
    pdf = next(p for p in TEXT_PDFS if "duas-colunas" in p.name)
    reading = read_isolated(pdf.read_bytes())
    shown = [f"{r['value_text']} {r['unit']}" for r in _truth(pdf)["results"]]  # type: ignore[attr-defined]
    for segment in (s for p in reading.pages for s in p.segments):
        assert sum(v in segment.text for v in shown) <= 1, segment.text


def test_laudo_escaneado_e_marcado_para_ocr() -> None:
    if not SCANNED_PDFS:
        if os.environ.get("CI"):
            pytest.fail("no CI os laudos escaneados precisam existir (make fixtures-scanned)")
        pytest.skip("sem laudos escaneados: rode `make fixtures-scanned`")
    for pdf in SCANNED_PDFS[:6]:
        reading = read_isolated(pdf.read_bytes())
        assert reading.ok
        assert reading.image_pages == tuple(p.number for p in reading.pages)
        assert all(p.segments == () for p in reading.pages)


def _scan_with_footer(footer: str) -> bytes:
    """Página coberta por uma imagem, com um rodapé digital: o OCR precisa ler, mesmo havendo algum texto."""
    from PIL import Image

    image = io.BytesIO()
    Image.new("L", (400, 560), 230).save(image, "PNG")
    image.seek(0)
    out = io.BytesIO()
    c = Canvas(out, pagesize=A4, invariant=1)
    c.drawImage(ImageReader(image), 0, 40, width=A4[0], height=A4[1] - 40)
    c.setFont("Helvetica", 8)
    c.drawString(40, 20, footer)
    c.showPage()
    c.save()
    return out.getvalue()


def test_imagem_de_pagina_inteira_com_rodape_curto_vai_para_o_ocr() -> None:
    reading = read_isolated(_scan_with_footer("Documento digitalizado pela recepção · conferir com o original"))
    assert reading.ok
    assert reading.image_pages == (1,)


def test_imagem_com_muito_texto_continua_sendo_texto() -> None:
    reading = read(_scan_with_footer("Resultado " * 40), max_pages=10)
    assert reading.image_pages == ()


def _bomb(megabytes: int) -> bytes:
    """PDF pequeno com um fluxo que descompacta para `megabytes` MB de espaços."""
    comp = zlib.compressobj(6)
    block = b" " * (1 << 20)
    stream = b"".join(comp.compress(block) for _ in range(megabytes)) + comp.flush()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>",
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.7\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return out.getvalue()


def test_pdf_que_descompacta_demais_morre_no_limite_sem_derrubar_o_worker() -> None:
    data = _bomb(700)
    assert len(data) < 2 * 1024 * 1024
    started = time.monotonic()
    reading = read_isolated(data, memory_mb=256, cpu_seconds=20, timeout=30)
    assert (reading.ok, reading.reason) == (False, "too_complex")
    assert time.monotonic() - started < 30


def test_arquivo_ilegivel_e_paginas_demais() -> None:
    assert read_isolated(b"%PDF-1.7 isto nao e um pdf").reason == "unreadable"
    two_pages = next(p for p in TEXT_PDFS if max(r["page"] for r in _truth(p)["results"]) > 1).read_bytes()  # type: ignore[attr-defined]
    assert read_isolated(two_pages, max_pages=1).reason == "too_many_pages"


def test_pagina_com_palavras_demais(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extract_text, "MAX_WORDS_PER_PAGE", 10)
    assert read(TEXT_PDFS[0].read_bytes(), max_pages=10).reason == "too_complex"


def test_resposta_estranha_do_subprocesso_e_ilegivel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extract_text, "run_isolated", lambda *a, **k: {"inesperado": True})
    assert read_isolated(b"%PDF-").reason == "unreadable"


def test_segmentos_separam_colunas_e_juntam_a_mesma_linha() -> None:
    words = [
        Word("Glicose", 50, 100, 90, 110),
        Word("92", 200, 101, 212, 111),  # mesma linha, espaço grande: outro segmento
        Word("mg/dL", 215, 100.5, 245, 110.5),  # colado no anterior
        Word("TSH", 50, 120, 70, 130),
    ]
    segments = group_segments(words)
    assert [s.text for s in segments] == ["Glicose", "92 mg/dL", "TSH"]
    assert (segments[1].x0, segments[1].x1) == (200, 245)


def test_main_le_a_entrada_e_responde_uma_linha_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    applied: list[tuple[int, int]] = []
    monkeypatch.setattr(extract_text, "apply_limits", lambda m, c: applied.append((m, c)))
    monkeypatch.setattr("sys.argv", ["x", "100", "300", "20"])

    class _Stdin:
        buffer = io.BytesIO(TEXT_PDFS[0].read_bytes())

    monkeypatch.setattr("sys.stdin", _Stdin)
    extract_text._main()
    answer = json.loads(capsys.readouterr().out)
    assert applied == [(300, 20)]
    assert answer["ok"] is True and answer["pages"][0]["kind"] == "text"


def test_falta_de_memoria_embrulhada_e_reconhecida() -> None:
    class WrappedError(Exception):
        pass

    assert out_of_memory(WrappedError(MemoryError("buffer")))
    try:
        try:
            raise MemoryError
        except MemoryError as inner:
            raise ValueError("outra") from inner
    except ValueError as outer:
        assert out_of_memory(outer)
    assert not out_of_memory(ValueError("comum"))
