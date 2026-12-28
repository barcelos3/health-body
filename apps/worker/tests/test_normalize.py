"""Normalização (Fase 3, PR 7a): catálogo, números brasileiros, unidades, faixas e motivos de revisão (D7)."""

import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from health_body_worker.deidentify import deidentify
from health_body_worker.extract_text import Page, Segment, Word, read_isolated
from health_body_worker.extraction import ExtractedResult, Extraction, extract
from health_body_worker.llm import FakeProvider
from health_body_worker.normalize import Person, match_analyte, normalize, parse_reference, parse_value

sys.path.insert(0, str(Path(__file__).parent))
from test_extraction import CATALOG, RECORDINGS, TEXT_PDFS, _profile, _truth


@pytest.fixture(scope="module")
def normalized() -> list[tuple[Path, dict[str, Any], Any]]:
    out = []
    for pdf in TEXT_PDFS:
        truth = _truth(pdf)
        pages = list(read_isolated(pdf.read_bytes()).pages)
        clean, _ = deidentify(pages, _profile(truth), CATALOG)
        extraction = extract(clean, FakeProvider(RECORDINGS), model="gpt-4.1")
        out.append((pdf, truth, normalize(extraction, pages, CATALOG, Person("F", date(1988, 3, 14)))))
    return out


def test_todos_os_resultados_dos_laudos_casam_com_o_catalogo_e_convertem(normalized: list[Any]) -> None:
    """Os 494 resultados das respostas gravadas: analito certo, valor e faixa convertidos, nada para revisar."""
    total = 0
    for pdf, truth, exam in normalized:
        assert exam.reasons == (), pdf.name
        assert exam.collected_at == date.fromisoformat(truth["collected_at"])
        for t in truth["results"]:
            total += 1
            r = next(
                r
                for r in exam.results
                if (r.value_text, r.page) == (t["value_text"], t["page"])
                and r.name_text.upper() == t["analyte"].upper()
            )
            analyte = CATALOG.lookup(t["analyte"])
            assert analyte is not None and r.analyte_slug == analyte.slug, (pdf.name, r.name_text)
            assert r.canonical_value == pytest.approx(analyte.to_canonical(t["value"], t["unit"])), (
                pdf.name,
                r.name_text,
            )
            assert r.reasons == (), (pdf.name, r.name_text, r.reasons)
            assert r.confidence == 1.0 and r.bbox is not None
            low, high = parse_reference(t["reference_text"])
            assert r.ref_source == "lab"
            assert r.ref_low == (pytest.approx(analyte.to_canonical(low, t["unit"])) if low is not None else None)
            assert r.ref_high == (pytest.approx(analyte.to_canonical(high, t["unit"])) if high is not None else None)
    assert total == 494


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("5.828", (None, 5828.0)),
        ("4,62", (None, 4.62)),
        ("1.234,5", (None, 1234.5)),
        ("<0,5", ("<", 0.5)),
        ("> 90", (">", 90.0)),
        ("Inferior a 5,7", ("<", 5.7)),
        ("3, 2", (None, 3.2)),  # espaço do OCR
        ("5.4", (None, 5.4)),  # ponto decimal
        ("250.000", (None, 250000.0)),
        ("Não reagente", (None, None)),
    ],
)
def test_valores_no_formato_brasileiro(texto: str, esperado: tuple[str | None, float | None]) -> None:
    assert parse_value(texto) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("70 a 99", (70.0, 99.0)),
        ("4.000 a 11.000", (4000.0, 11000.0)),
        ("VR: 4,00 - 11,00", (4.0, 11.0)),
        ("Desejável: < 190", (None, 190.0)),
        ("Até 32", (None, 32.0)),
        ("Inferior a 5,7", (None, 5.7)),
        ("Superior a 60", (60.0, None)),
        ("Ref.: Desejável: > 40", (40.0, None)),
        ("ver laudo anterior", (None, None)),
        (None, (None, None)),
    ],
)
def test_faixas_escritas_de_varias_formas(texto: str | None, esperado: tuple[float | None, float | None]) -> None:
    assert parse_reference(texto) == esperado


def test_nome_parecido_vai_para_revisao_e_nome_desconhecido_fica_sem_analito() -> None:
    analyte, issue = match_analyte("Glicemia em jejun", CATALOG)
    assert analyte is not None and analyte.slug == "glicose-jejum" and issue == "fuzzy_match"
    assert match_analyte("Exame inventado XYZ", CATALOG) == (None, "unmatched")
    assert match_analyte("TSH ultrassensível", CATALOG)[1] is None


def _page(kind: str, *segments: tuple[str, float | None]) -> Page:
    segs = tuple(
        Segment(text, 50, 100 + 12 * i, 300, 110 + 12 * i, (Word(text, 50, 100 + 12 * i, 300, 110 + 12 * i, conf),))
        for i, (text, conf) in enumerate(segments)
    )
    return Page(1, 595, 842, kind, segs)  # type: ignore[arg-type]


def _result(
    name: str, value: str, unit: str | None, segment: int, ref: str | None = None, **kw: Any
) -> ExtractedResult:
    return ExtractedResult(name, value, unit, ref, None, 1, segment, **kw)


def test_motivos_de_revisao() -> None:
    page = _page("text", ("Leucócitos 6.000 /µL", None), ("Neutrófilos 60 %", None), ("Hemoglobina 45 g/dL", None))
    extraction = Extraction(
        ok=True,
        laboratory="Lab",
        collected_at=date(2026, 3, 15),
        results=(
            _result("Leucócitos", "6.000", "/µL", 0),
            _result("Neutrófilos", "60", "%", 1),  # % do diferencial vira valor absoluto
            _result("Hemoglobina", "45", "g/dL", 2),  # impossível
            _result("Glicose em jejum", "92", "mmol/kg", 0),  # unidade sem conversão
            _result("Exame novo", "3", "U/L", 0),  # sem analito
            _result("TSH", "inconclusivo", None, 0),  # sem número
            _result("Ferritina", "999", "ng/mL", 0, issues=("value_not_in_source",)),
        ),
    )
    exam = normalize(extraction, [page], CATALOG, Person("M", date(1990, 1, 1)), today=date(2026, 12, 1))
    leuco, neutro, hb, glic, novo, tsh, ferritina = exam.results
    assert leuco.reasons == () and leuco.canonical_value == 6000 and leuco.ref_source == "catalog"
    assert neutro.canonical_value == pytest.approx(3600) and neutro.reasons == ()
    assert hb.reasons == ("implausible",)
    assert (hb.ref_low, hb.ref_high) == (13.5, 17.5)  # faixa do catálogo para o sexo da pessoa
    assert glic.reasons == ("unit_unknown",)
    assert novo.analyte_slug is None and novo.reasons == ("unmatched",)
    assert tsh.reasons == ("not_numeric",)
    assert ferritina.reasons == ("value_not_in_source",)
    assert exam.needs_review


def test_pagina_de_ocr_e_confianca_baixa_vao_para_revisao() -> None:
    page = _page("image", ("Glicose 92 mg/dL", 97.0), ("TSH 2,1 µUI/mL", 61.0))
    extraction = Extraction(
        ok=True,
        collected_at=date(2026, 3, 15),
        results=(_result("Glicose", "92", "mg/dL", 0), _result("TSH", "2,1", "µUI/mL", 1)),
    )
    glicose, tsh = normalize(extraction, [page], CATALOG, Person(), today=date(2026, 12, 1)).results
    assert glicose.reasons == ("ocr",) and glicose.confidence == 0.97
    assert tsh.reasons == ("ocr", "low_confidence") and tsh.confidence == 0.61


def test_data_futura_ou_ausente_no_exame() -> None:
    future = normalize(
        Extraction(ok=True, collected_at=date(2027, 1, 2)), [], CATALOG, Person(), today=date(2026, 12, 1)
    )
    assert future.reasons == ("collected_at_future",) and future.needs_review
    missing = normalize(Extraction(ok=True, issues=("collected_at_missing",)), [], CATALOG, Person())
    assert missing.reasons == ("collected_at_missing",)


def test_idade_da_pessoa_na_data_da_coleta() -> None:
    person = Person("F", date(1990, 6, 15))
    assert person.age_on(date(2026, 6, 14)) == 35
    assert person.age_on(date(2026, 6, 15)) == 36
    assert Person().age_on(None) == 30
