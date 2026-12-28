"""OCR das páginas só de imagem (Fase 3, PR 4): leitura dos laudos escaneados, confiança e limites."""

import io
import json
import os
import shutil
from pathlib import Path

import pytest
from reportlab.pdfgen.canvas import Canvas

from health_body_worker import ocr
from health_body_worker.extract_text import read_isolated
from health_body_worker.ocr import (
    MAX_MEGAPIXELS,
    OcrPage,
    confidence,
    ocr_page,
    ocr_page_isolated,
    ocr_pages,
    parse_tsv,
    render_scale,
)

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"
SCANNED = sorted((FIXTURES / "pdfs-scanned").glob("*.pdf"))


def _require_ocr() -> None:
    if shutil.which("tesseract") is None:
        if os.environ.get("CI"):
            pytest.fail("no CI o Tesseract (por) precisa estar instalado")
        pytest.skip("sem Tesseract: instale tesseract e o idioma por, ou rode no contêiner de desenvolvimento")
    if not SCANNED:
        if os.environ.get("CI"):
            pytest.fail("no CI os laudos escaneados precisam existir (make fixtures-scanned)")
        pytest.skip("sem laudos escaneados: rode `make fixtures-scanned`")


def test_laudos_escaneados_sao_lidos_com_confianca() -> None:
    """Amostra de um laudo por layout: a maioria dos valores do gabarito aparece no texto lido pelo OCR."""
    _require_ocr()
    by_layout: dict[str, Path] = {}
    for pdf in SCANNED:
        by_layout.setdefault(json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8"))["layout"], pdf)
    hits = total = 0
    for pdf in by_layout.values():
        data = pdf.read_bytes()
        truth = json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8"))
        reading = read_isolated(data)
        pages = {p.page.number: p for p in ocr_pages(data, reading.image_pages) if p.page is not None}
        assert len(pages) == len(reading.pages)
        for p in pages.values():
            assert p.ok and p.dpi == 300
            assert p.confidence is not None and p.confidence > 0.6
            assert p.page is not None and p.page.kind == "image"
            for s in p.page.segments:
                assert 0 <= s.x0 <= s.x1 <= p.page.width + 1 and 0 <= s.top <= s.bottom <= p.page.height + 1
                assert all(w.conf is not None for w in s.words)
        for r in truth["results"]:
            total += 1
            page = pages[r["page"]].page
            assert page is not None
            hits += r["value_text"] in page.text().replace("\n", " ")
    # Medido em 27/12/2026: cerca de 92%. O que o OCR erra vai para a revisão (decisão D7).
    assert hits / total >= 0.85, f"{hits}/{total}"


def _pdf_of_size(width: float, height: float) -> bytes:
    out = io.BytesIO()
    c = Canvas(out, pagesize=(width, height), invariant=1)
    c.drawString(20, 20, "Laudo sintético")
    c.showPage()
    c.save()
    return out.getvalue()


def test_pagina_enorme_e_recusada_sem_desenhar() -> None:
    result = ocr_page(_pdf_of_size(14400, 14400), 1, tesseract="/nao/existe")
    assert (result.ok, result.reason) == (False, "too_large")


def test_teto_de_pixels_reduz_a_escala() -> None:
    assert render_scale(595, 842) == pytest.approx(300 / 72)
    scale = render_scale(2000, 2000)
    assert 2000 * scale * 2000 * scale <= MAX_MEGAPIXELS * 1_000_000 * 1.0001


def test_sem_tesseract_a_pagina_fica_ilegivel() -> None:
    assert ocr_page(_pdf_of_size(595, 842), 1, tesseract="/nao/existe/tesseract").reason == "unreadable"


def test_pdf_ilegivel_e_resposta_estranha(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ocr_page(b"%PDF-1.7 nada", 1).reason == "unreadable"
    monkeypatch.setattr(ocr, "run_isolated", lambda *a, **k: None)
    assert ocr_page_isolated(b"%PDF-", 1).reason == "too_complex"
    monkeypatch.setattr(ocr, "run_isolated", lambda *a, **k: {"inesperado": 1})
    assert ocr_page_isolated(b"%PDF-", 1).reason == "unreadable"


def test_paginas_demais_para_o_ocr() -> None:
    assert ocr_pages(b"%PDF-", tuple(range(1, 22))) == [OcrPage(False, "too_many_pages")]


def test_tsv_vira_palavras_em_pontos() -> None:
    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "1\t1\t0\t0\t0\t0\t0\t0\t2480\t3508\t-1\t\n"
        "5\t1\t1\t1\t1\t1\t250\t500\t200\t40\t96.5\tGlicose\n"
        "5\t1\t1\t1\t1\t2\t1000\t500\t80\t40\t-1\t \n"
        "5\t1\t1\t1\t1\t3\t1000\t502\t100\t40\t71.0\t92\n"
    )
    words = parse_tsv(tsv, 300 / 72)
    assert [w.text for w in words] == ["Glicose", "92"]
    assert words[0].x0 == pytest.approx(60.0) and words[0].conf == 96.5
    assert confidence(words) == pytest.approx((96.5 * 7 + 71 * 2) / 9 / 100, abs=1e-3)
    assert confidence([]) == 0.0


def test_main_responde_uma_linha_json(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    applied: list[tuple[int, int]] = []
    monkeypatch.setattr(ocr, "apply_limits", lambda m, c: applied.append((m, c)))
    monkeypatch.setattr("sys.argv", ["x", "1", "/nao/existe", "700", "30"])

    class _Stdin:
        buffer = io.BytesIO(_pdf_of_size(595, 842))

    monkeypatch.setattr("sys.stdin", _Stdin)
    ocr._main()
    answer = json.loads(capsys.readouterr().out)
    assert applied == [(700, 30)]
    assert answer == {"ok": False, "reason": "unreadable", "page": None, "confidence": None, "dpi": None}
