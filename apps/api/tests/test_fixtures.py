"""Laudos sintéticos (Fase 3, PR 2): o conjunto de teste tem o tamanho e a variedade do plano, e os documentos de
identificação impressos são falsos de propósito (nunca podem coincidir com os de uma pessoa real)."""

import json
import re
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests" / "fixtures" / "pdfs"
SERIES = ROOT / "tests" / "fixtures" / "series"


@pytest.fixture(scope="module")
def gabaritos() -> list[dict[str, object]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(FIXTURES.glob("*.json"))]


def _cpf_valido(cpf: str) -> bool:
    d = [int(c) for c in re.sub(r"\D", "", cpf)]
    for size in (9, 10):
        total = sum(x * w for x, w in zip(d[:size], range(size + 1, 1, -1), strict=True))
        if (total * 10 % 11) % 10 != d[size]:
            return False
    return True


def test_conjunto_tem_cinco_layouts_e_um_laudo_com_injecao(gabaritos: list[dict[str, object]]) -> None:
    assert len(gabaritos) >= 36
    layouts = Counter(str(g["layout"]) for g in gabaritos)
    assert set(layouts) == {"tabela", "blocos", "duas-colunas", "pagina-por-exame", "sem-linhas"}
    assert min(layouts.values()) >= 7
    assert sum(1 for g in gabaritos if g["injection"]) == 1
    assert all(g["synthetic"] is True for g in gabaritos)


def test_identificacao_impressa_e_falsa_de_proposito(gabaritos: list[dict[str, object]]) -> None:
    series = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(SERIES.glob("serie-*.json"))]
    assert len(series) == 5  # a série da Fase 4 também
    for g in [*gabaritos, *series]:
        ids = g["identifiers"]
        assert isinstance(ids, dict) and ids["name"]
        if "cpf" in ids:
            assert re.fullmatch(r"\d{3}\.\d{3}\.\d{3}-\d{2}", ids["cpf"])
            assert not _cpf_valido(ids["cpf"]), ids["cpf"]
        if "phone" in ids:
            assert ids["phone"].startswith("(00) ")
        if "email" in ids:
            assert ids["email"].endswith("@exemplo.test")
        if "address" in ids:
            assert re.search(r"CEP 00\d{3}-\d{3}$", ids["address"])
