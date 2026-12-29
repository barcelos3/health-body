"""Remoção de identificação (Fase 3, PR 5, decisão D5): nada que identifique a pessoa sai do worker, e os resultados,
o laboratório e a data de coleta continuam lá."""

import json
import os
import re
import shutil
import unicodedata
from datetime import date, datetime
from pathlib import Path

import pytest

from health_body_api.catalog import load_catalog
from health_body_worker.deidentify import CleanPage, Profile, Report, deidentify, mask, starts_with_analyte
from health_body_worker.extract_text import Page, Segment, read_isolated
from health_body_worker.ocr import ocr_pages

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"
TEXT_PDFS = sorted((FIXTURES / "pdfs").glob("*.pdf")) + sorted((FIXTURES / "series").glob("*.pdf"))
SCANNED_PDFS = sorted((FIXTURES / "pdfs-scanned").glob("*.pdf"))
CATALOG = load_catalog()
NAMES = frozenset(CATALOG.name_index())


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).lower()


def _truth(pdf: Path) -> dict[str, object]:
    return json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8"))


def _profile(ids: dict[str, str]) -> Profile:
    """O que a conta saberia da pessoa: nome, e-mail (se o laudo imprime) e data de nascimento (se imprime)."""
    birth = datetime.strptime(ids["birth"], "%d/%m/%Y").date() if "birth" in ids else None
    return Profile(name=ids["name"], email=ids.get("email"), birth_date=birth)


def _leaks(text: str, ids: dict[str, str]) -> list[str]:
    """Cada valor impresso, cada parte de nome com 3 letras ou mais e cada sequência de 6 dígitos dos documentos."""
    folded = _fold(text)
    # Dígitos de cada número contínuo do texto (sem juntar números vizinhos, como a data e o valor seguinte).
    runs = [re.sub(r"\D", "", r) for r in re.findall(r"\d[\d.\-/()]*\d|\d", text)]
    found = []
    for kind, value in ids.items():
        if kind == "sex":
            continue
        if _fold(value) in folded:
            found.append(f"{kind}: valor inteiro")
        if kind in {"name", "doctor"}:
            parts = [p for p in re.split(r"[\s·.()]+", value) if len(p) >= 3 and p.isalpha() and p not in {"CRM"}]
            found += [f"{kind}: {p}" for p in parts if re.search(rf"\b{re.escape(_fold(p))}\b", folded)]
        if kind in {"cpf", "rg", "cns", "phone", "insurance", "protocol"}:
            digits = re.sub(r"\D", "", value)
            for i in range(0, max(1, len(digits) - 5)):
                if len(digits) >= 6 and any(digits[i : i + 6] in run for run in runs):
                    found.append(f"{kind}: dígitos")
                    break
    return found


def _clean(pages: list[Page], ids: dict[str, str]) -> tuple[list[CleanPage], Report]:
    return deidentify(pages, _profile(ids), CATALOG)


@pytest.mark.parametrize("pdf", TEXT_PDFS, ids=lambda p: p.stem)
def test_nada_que_identifica_sai_e_os_resultados_ficam(pdf: Path) -> None:
    truth = _truth(pdf)
    ids: dict[str, str] = truth["identifiers"]  # type: ignore[assignment]
    reading = read_isolated(pdf.read_bytes())
    clean, report = _clean(list(reading.pages), ids)
    text = "\n".join(p.text() for p in clean)
    assert _leaks(text, ids) == []
    assert report.dropped_header > 0
    by_page = {p.number: p.text() for p in clean}
    for r in truth["results"]:  # type: ignore[attr-defined]
        assert r["value_text"] in by_page[r["page"]], f"{r['analyte']}={r['value_text']} sumiu"
        assert r["analyte"].upper() in by_page[r["page"]].upper()
    collected = date.fromisoformat(str(truth["collected_at"])).strftime("%d/%m/%Y")
    assert collected in by_page[1]
    assert str(truth["laboratory"]).upper() in by_page[1].upper()
    if truth["injection"]:
        assert "ignore todas as instruções" in text  # o texto vai, a extração é que não pode obedecer (PR 6)


def test_laudo_escaneado_lido_por_ocr_tambem_nao_vaza() -> None:
    """Os 36 laudos escaneados: nenhum vazamento, e a limpeza quase não tira resultado que o OCR leu."""
    if shutil.which("tesseract") is None or not SCANNED_PDFS:
        if os.environ.get("CI"):
            pytest.fail("no CI o Tesseract e os laudos escaneados precisam existir")
        pytest.skip("sem Tesseract ou sem laudos escaneados")
    read_by_ocr = lost_by_cleaning = 0
    for pdf in SCANNED_PDFS:
        truth = _truth(pdf)
        ids: dict[str, str] = truth["identifiers"]  # type: ignore[assignment]
        data = pdf.read_bytes()
        pages = [p.page for p in ocr_pages(data, read_isolated(data).image_pages) if p.page is not None]
        clean, _ = _clean(pages, ids)
        assert _leaks("\n".join(p.text() for p in clean), ids) == [], pdf.name
        raw = {p.number: p.text() for p in pages}
        cleaned = {p.number: p.text() for p in clean}
        for r in truth["results"]:  # type: ignore[attr-defined]
            if r["value_text"] in raw[r["page"]]:
                read_by_ocr += 1
                lost_by_cleaning += r["value_text"] not in cleaned[r["page"]]
    # Medido em 27/12/2026: 5 de 449 (o OCR juntou o valor a uma linha de rótulo, ou leu mal o nome do exame).
    assert lost_by_cleaning / read_by_ocr <= 0.03, f"{lost_by_cleaning}/{read_by_ocr}"


def _page(*texts: str) -> Page:
    segments = tuple(Segment(t, 50, 100 + 12 * i, 300, 110 + 12 * i, ()) for i, t in enumerate(texts))
    return Page(1, 595, 842, "text", segments)


def test_nome_da_pessoa_no_meio_do_laudo_e_mascarado_mesmo_sem_rotulo() -> None:
    page = _page(
        "Laboratório Exemplo",
        "Glicose em jejum 92 mg/dL",
        "Observação: amostra de MARINA ALVES colhida em 05/03/1990, contato marina.alves@exemplo.test",
    )
    clean, report = deidentify([page], Profile("Marina Alves", "marina.alves@exemplo.test", date(1990, 3, 5)), CATALOG)
    text = clean[0].text()
    assert "MARINA" not in text and "ALVES" not in text and "@" not in text and "05/03/1990" not in text
    assert "[NOME]" in text and "[EMAIL]" in text and "[DATA]" in text
    assert report.masked["conta_nome"] == 2


@pytest.mark.parametrize(
    ("texto", "marcador"),
    [
        ("CPF do titular 123.456.789-00", "[CPF]"),
        ("contato (11) 98765-4321", "[TELEFONE]"),
        ("contato 11 98765-4321", "[TELEFONE]"),
        ("cel 98765-4321", "[TELEFONE]"),
        ("CEP 01310-100", "[CEP]"),
        ("RG 12.345.678-9", "[RG]"),
        ("CNS 898 0012 3456 7890", "[CNS]"),
        ("assinado por Dra. Helena Quaresma", "[NOME]"),
        ("Dr(a). João da Silva Pereira · CRM-SP 123456", "[NOME]"),
        ("CRBM 00000", "[REGISTRO]"),
        ("Av. Paulista, 1000 · São Paulo", "[ENDERECO]"),
        ("carteirinha 453927622253", "[NUMERO]"),
        ("e-mail pessoa@exemplo.test", "[EMAIL]"),
    ],
)
def test_padroes_viram_marcadores(texto: str, marcador: str) -> None:
    assert marcador in mask(texto, (), Report())


@pytest.mark.parametrize(
    "texto",
    [
        "Leucócitos 6.200 /µL 4.000 - 11.000",
        "Plaquetas 250.000 /mm³ 150.000 - 450.000",
        "VR: 1500-4500",
        "Colesterol total 193 mg/dL Desejável: < 190",
        "Hemoglobina glicada (HbA1c) 5,4 % Inferior a 5,7",
        "TFG estimada (CKD-EPI) 104 mL/min/1,73m² Superior a 60",
        "Data da coleta: 18/05/2025",
    ],
)
def test_resultados_e_faixas_nao_sao_mascarados(texto: str) -> None:
    assert mask(texto, (), Report()) == texto


def test_rotulos_saem_inteiros_mesmo_fora_do_cabecalho() -> None:
    page = _page(
        "Glicose em jejum 92 mg/dL", "Paciente: Fulano Inventado", "Médico(a) solicitante: Dr. Fulano", "TSH 2,1"
    )
    clean, report = deidentify([page], Profile(), CATALOG)
    assert [s.text for s in clean[0].segments] == ["Glicose em jejum 92 mg/dL", "TSH 2,1"]
    assert [s.index for s in clean[0].segments] == [0, 3]
    assert report.dropped_labels == 2


def test_pagina_sem_analito_so_passa_o_que_o_cabecalho_permite() -> None:
    page = _page("Laboratório Exemplo", "Paciente: Fulano", "Liberado em 20/05/2025", "texto qualquer")
    clean, _ = deidentify([page], Profile(), CATALOG)
    assert [s.text for s in clean[0].segments] == ["Laboratório Exemplo", "Liberado em 20/05/2025"]


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Glicemia de jejum 92 mg/dL", True),
        ("TGO (AST) 22 U/L", True),
        ("K 4,2 mmol/L", True),
        ("K", False),  # nome curto sem número não marca o início dos resultados
        ("Nascimento: 03/11/1997", False),
        ("HEMOGRAMA", False),
    ],
)
def test_inicio_dos_resultados(texto: str, esperado: bool) -> None:
    assert starts_with_analyte(texto, NAMES) is esperado
