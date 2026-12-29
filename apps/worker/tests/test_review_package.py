"""O pacote do revisor clínico (Fase 4, PR 12b; D1) está em dia com as regras, o catálogo, os guardrails e o prompt."""

from pathlib import Path

from test_series import CATALOG, RULES  # o pytest põe tests/ no caminho (modo prepend)

from health_body_worker import review_package as rp


def test_pacote_em_dia_com_os_arquivos() -> None:
    expected = rp.build(CATALOG, RULES)
    assert rp.OUT.read_text(encoding="utf-8") == expected, "rode scripts/build_review_package.py"


def test_pacote_tem_todas_as_secoes_e_todos_os_exames(tmp_path: Path) -> None:
    text = rp.build(CATALOG, RULES)
    for n in range(1, 10):
        assert f"## {n}. " in text
    assert all(a.name_pt in text for a in CATALOG.analytes)
    assert "Teresa" not in text and "Vida Clara" not in text
    assert rp.write(CATALOG, RULES, tmp_path / "x" / "p.md").read_text(encoding="utf-8") == text
    assert rp._n(None) == "—" and rp._n(0.1) == "0,1"
    assert (rp._when(0), rp._when(1), rp._when(9)) == ("este mês", "há 1 mês", "há 9 meses")
    assert "(Crítico, este mês)" in text and "[Importante]" in text
