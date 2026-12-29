from pathlib import Path

import pytest

from health_body_api.rules import RulesError, load_rules


def test_regras_do_repositorio_carregam_e_estao_a_revisar() -> None:
    rules = load_rules()
    assert rules.version == 1
    assert rules.clinical_review == "pending"  # decisão D1: revisão clínica antes do beta
    assert rules.status.abnormal_margin == 0.10 and rules.status.near_limit_margin == 0.10
    assert rules.trend.stable_margin == 0.05 and rules.trend.streak_min == 3
    assert (rules.score.boundary, rules.score.tau_days, rules.score.weights) == (70, 180, {})


def _write(directory: Path, name: str, text: str) -> None:
    (directory / name).write_text(text, encoding="utf-8")


VALID = (
    "version: {v}\nclinical_review: pending\nstatus: {{abnormal_margin: 0.1, near_limit_margin: 0.1}}\n"
    "trend: {{stable_margin: 0.05, step_flat_margin: 0.01, streak_min: 3}}\n"
    "score: {{boundary: 70, quarter: 40, far: 20, critical: 10, tau_days: 180, window_days: 730, min_analytes: 2,"
    " min_categories: 3, trend_adjust_max: 10, weights: {{}}}}\n"
)


def test_sem_versao_pedida_vale_a_mais_nova(tmp_path: Path) -> None:
    _write(tmp_path, "v1.yaml", VALID.format(v=1))
    _write(tmp_path, "v2.yaml", VALID.format(v=2))
    _write(tmp_path, "rascunho.yaml", "qualquer: coisa\n")  # fora do padrão v<N>.yaml: ignorado
    assert load_rules(tmp_path).version == 2
    assert load_rules(tmp_path, version=1).version == 1


@pytest.mark.parametrize(
    ("files", "version", "motivo"),
    [
        ({}, None, "nenhum arquivo"),
        ({"v1.yaml": VALID.format(v=1)}, 3, "versão 3"),
        ({"v2.yaml": VALID.format(v=1)}, None, "o arquivo diz version 1"),
        (
            {"v1.yaml": VALID.format(v=1).replace("abnormal_margin: 0.1", "abnormal_margin: 2")},
            None,
            "less than or equal",
        ),
        ({"v1.yaml": VALID.format(v=1) + "extra: 1\n"}, None, "Extra inputs"),
        ({"v1.yaml": VALID.format(v=1).replace("far: 20", "far: 50")}, None, "as notas precisam cair"),
        ({"v1.yaml": "version: [\n"}, None, "v1.yaml"),
    ],
)
def test_regras_invalidas_sao_recusadas(
    tmp_path: Path, files: dict[str, str], version: int | None, motivo: str
) -> None:
    for name, text in files.items():
        _write(tmp_path, name, text)
    with pytest.raises(RulesError, match=motivo):
        load_rules(tmp_path, version=version)


def test_pesos_so_de_analitos_do_catalogo() -> None:
    from health_body_api.catalog import load_catalog

    catalog = load_catalog()
    unknown = [slug for slug in load_rules().score.weights if catalog.get(slug) is None]
    assert unknown == []
