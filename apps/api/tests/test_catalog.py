"""Catálogo de analitos (Fase 3, PR 1): validação dos YAML, nomes, unidades e conversões."""

import json
from pathlib import Path

import pytest

from health_body_api.catalog import (
    CATEGORIES,
    Analyte,
    Catalog,
    CatalogError,
    load_catalog,
    loinc_check_digit_ok,
    normalize_name,
    normalize_unit,
)

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests" / "fixtures" / "pdfs"


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog()


def _analyte(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "slug": "teste",
        "loinc": "718-7",
        "name_pt": "Teste",
        "category": "hemograma",
        "canonical_unit": "g/dL",
        "decimals": 1,
        "units": {"g/dL": 1, "g/L": 0.1},
        "reference": [{"low": 1, "high": 2}],
        "plausible": {"min": 0, "max": 10},
    }
    return {**base, **overrides}


def test_catalogo_tem_60_analitos_em_todas_as_categorias(catalog: Catalog) -> None:
    assert len(catalog) == 60
    assert {a.category for a in catalog.analytes} == set(CATEGORIES)
    assert all(a.clinical_review == "pending" for a in catalog.analytes)


def test_todo_loinc_tem_digito_verificador_valido(catalog: Catalog) -> None:
    assert all(loinc_check_digit_ok(a.loinc) for a in catalog.analytes)
    assert loinc_check_digit_ok("718-7")
    assert not loinc_check_digit_ok("718-6")


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Glicemia de Jejum", "glicemia de jejum"),
        ("TGO (AST)", "tgo ast"),
        ("Uréia", "ureia"),
        ("Ca++", "ca++"),
        ("  Hemoglobina   glicada (HbA1c) ", "hemoglobina glicada hba1c"),
    ],
)
def test_normaliza_nomes(texto: str, esperado: str) -> None:
    assert normalize_name(texto) == esperado


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("µUI/mL", "uUI/ml"),  # sinal de micro e "u"
        ("\u03bcUI/mL", "µUI/mL"),  # letra grega mi
        ("x10³/µL", "x10^3/uL"),
        ("10^3/µL", "x10^3/µL"),
        ("\u00d710\u2079/L", "x10^9/L"),  # sinal de multiplicação e 10⁹
        ("mL/min/1,73 m²", "mL/min/1,73m2"),
    ],
)
def test_normaliza_unidades(a: str, b: str) -> None:
    assert normalize_unit(a) == normalize_unit(b)


def test_nomes_dos_laudos_sinteticos_casam_e_as_unidades_convertem(catalog: Catalog) -> None:
    """Todo resultado dos gabaritos acha o analito, a unidade é conhecida e o valor fica no intervalo plausível."""
    gabaritos = sorted(FIXTURES.glob("*.json")) + sorted((FIXTURES.parent / "series").glob("serie-*.json"))
    assert len(gabaritos) == 41
    for path in gabaritos:
        for r in json.loads(path.read_text(encoding="utf-8"))["results"]:
            analyte = catalog.lookup(r["analyte"])
            assert analyte is not None, f"{path.name}: {r['analyte']} sem analito"
            value = analyte.to_canonical(r["value"], r["unit"])
            assert value is not None, f"{path.name}: unidade {r['unit']} de {analyte.slug}"
            assert analyte.plausible.contains(value), f"{path.name}: {analyte.slug}={value}"


@pytest.mark.parametrize(
    ("slug", "valor", "unidade", "esperado"),
    [
        ("glicose-jejum", 5.5, "mmol/L", 99.088),
        ("colesterol-total", 5.0, "mmol/L", 193.35),
        ("creatinina", 88.4, "µmol/L", 1.0),
        ("hba1c", 48, "mmol/mol", 6.543),
        ("leucocitos", 6.2, "x10³/µL", 6200),
        ("plaquetas", 250000, "/mm³", 250),
        ("tsh", 2.1, "mUI/L", 2.1),
        ("vitamina-d", 75, "nmol/L", 30.045),
        ("pcr", 0.8, "mg/dL", 8.0),
    ],
)
def test_converte_para_a_unidade_canonica(
    catalog: Catalog, slug: str, valor: float, unidade: str, esperado: float
) -> None:
    analyte = catalog.get(slug)
    assert analyte is not None
    result = analyte.to_canonical(valor, unidade)
    assert result == pytest.approx(esperado, rel=1e-3)


def test_unidade_desconhecida_nao_converte(catalog: Catalog) -> None:
    analyte = catalog.get("glicose-jejum")
    assert analyte is not None
    assert analyte.to_canonical(90, "g/L") is None


def test_faixa_do_sexo_da_pessoa_vem_antes_da_geral(catalog: Catalog) -> None:
    hb = catalog.get("hemoglobina")
    assert hb is not None
    f, m = hb.reference_for("F", 30), hb.reference_for("M", 30)
    assert f is not None and (f.low, f.high) == (12.0, 16.0)
    assert m is not None and (m.low, m.high) == (13.5, 17.5)
    assert hb.reference_for(None, 30) is None  # sem o sexo, não há faixa geral para a hemoglobina
    vcm = catalog.get("vcm")
    assert vcm is not None and vcm.reference_for("F", 30) is not None


def test_diferencial_aponta_para_os_leucocitos(catalog: Catalog) -> None:
    for slug in ("neutrofilos", "linfocitos", "monocitos", "eosinofilos", "basofilos"):
        analyte = catalog.get(slug)
        assert analyte is not None and analyte.percent_of == "leucocitos"


@pytest.mark.parametrize(
    ("overrides", "motivo"),
    [
        ({"loinc": "718-6"}, "dígito verificador"),
        ({"canonical_unit": "mg/dL"}, "unidade canônica"),
        ({"units": {"g/dL": 2}}, "unidade canônica"),
        ({"units": {"g/dL": 1, "G/DL": 1}}, "normalizadas"),
        ({"reference": [{"low": 2, "high": 1}]}, "low precisa"),
        ({"reference": [{}]}, "pelo menos um limite"),
        ({"reference": [{"high": 20}]}, "fora do intervalo plausível"),
        ({"reference": [{"low": 1}, {"low": 2}]}, "faixa repetida"),
        ({"critical": {"low": 50}}, "fora do intervalo plausível"),
        ({"critical": {"low": 1}}, "crítico baixo 1.0 dentro da faixa"),
        ({"critical": {"high": 1.5}}, "crítico alto 1.5 dentro da faixa"),
        ({"reference": [{"low": 1, "age_min": 10}]}, "greater than or equal to 18"),
        ({"slug": "Com Espaço"}, "pattern"),
        ({"category": "outros"}, "category"),
        ({"campo_novo": 1}, "Extra inputs"),
    ],
)
def test_validacao_recusa_analito_invalido(overrides: dict[str, object], motivo: str) -> None:
    with pytest.raises(ValueError, match=motivo):
        Analyte.model_validate(_analyte(**overrides))


def test_catalogo_recusa_nome_repetido_entre_analitos() -> None:
    a = Analyte.model_validate(_analyte(synonyms=["Hb"]))
    b = Analyte.model_validate(_analyte(slug="outro", loinc="789-8", name_pt="Outro", synonyms=["HB"]))
    with pytest.raises(CatalogError, match="serve para"):
        Catalog.build([a, b])


def test_catalogo_recusa_slug_loinc_e_percent_of_invalidos() -> None:
    a = Analyte.model_validate(_analyte())
    with pytest.raises(CatalogError, match="slug repetido"):
        Catalog.build([a, a])
    b = Analyte.model_validate(_analyte(slug="outro", name_pt="Outro"))
    with pytest.raises(CatalogError, match="LOINC"):
        Catalog.build([a, b])
    c = Analyte.model_validate(_analyte(slug="c", loinc="789-8", name_pt="C", percent_of="nao-existe"))
    with pytest.raises(CatalogError, match="não existe"):
        Catalog.build([a, c])
    d = Analyte.model_validate(
        _analyte(slug="d", loinc="789-8", name_pt="D", percent_of="teste", canonical_unit="%", units={"%": 1})
    )
    with pytest.raises(CatalogError, match="mesma unidade"):
        Catalog.build([a, d])


def test_arquivo_invalido_indica_o_arquivo(tmp_path: Path) -> None:
    with pytest.raises(CatalogError, match="nenhum arquivo"):
        load_catalog(tmp_path)
    (tmp_path / "ruim.yaml").write_text("category: hemograma\nanalytes:\n  - slug: x\n", encoding="utf-8")
    with pytest.raises(CatalogError, match=r"ruim\.yaml"):
        load_catalog(tmp_path)
    (tmp_path / "ruim.yaml").write_text("category: [", encoding="utf-8")
    with pytest.raises(CatalogError, match=r"ruim\.yaml"):
        load_catalog(tmp_path)
