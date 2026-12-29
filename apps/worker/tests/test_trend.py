"""Tendência (Fase 4, PR 2): casos do Penpot, bordas e propriedades."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from health_body_api.rules import load_rules
from health_body_worker.analysis.status import Reference, classify
from health_body_worker.analysis.trend import Point, Trend, compute, theil_sen

RULES = load_rules()
LDL = Reference(None, 130, "lab")
HDL = Reference(40, None, "lab")
VIT_D = Reference(30, 100, "lab")
GLICOSE = Reference(70, 99, "lab")

DAYS = [date(2025, 3, 10), date(2025, 6, 12), date(2025, 9, 10), date(2026, 3, 15), date(2026, 12, 12)]


def _series(values: list[float], *, labs: list[str] | None = None) -> list[Point]:
    return [Point(d, v, lab=(labs[i] if labs else None)) for i, (d, v) in enumerate(zip(DAYS, values, strict=False))]


def _trend(values: list[float], ref: Reference | None, **kw: object) -> Trend:
    t = compute(_series(values, **kw), ref, RULES.trend)  # type: ignore[arg-type]
    assert t is not None
    return t


def test_ldl_do_penpot_subindo_ha_5_coletas() -> None:
    # Exame / LDL: 118 em mar/25 até 140 em dez/26, +22 (+18,6%), +5 vs. o anterior.
    t = _trend([118, 124, 129, 135, 140], LDL)
    assert t.count == 5 and t.change == 22 and t.previous_change == 5
    assert t.change_pct == pytest.approx(18.64, abs=0.01)
    assert t.slope_per_year is not None and t.slope_per_year > 0
    assert (t.movement, t.direction, t.approaching) == ("up", "worsening", "high")
    assert (t.streak, t.streak_movement, t.signal) == (5, "up", True)


def test_vitamina_d_caindo_e_glicose_melhorando() -> None:
    vd = _trend([26, 24, 22, 20, 18], VIT_D)
    assert (vd.movement, vd.direction, vd.approaching, vd.streak) == ("down", "worsening", "low", 5)
    gl = _trend([104, 91], GLICOSE)  # Tendências: 104 → 91, melhorou (mais perto do centro)
    assert (gl.movement, gl.direction, gl.slope_per_year) == ("down", "improving", None)
    hdl = _trend([38, 45, 52], HDL)  # só limite de baixo: subir é melhorar
    assert (hdl.direction, hdl.approaching) == ("improving", None)


def test_variacao_pequena_e_estavel() -> None:
    # Glicose: 5% de W (29) é 1,45; de 85 para 86 é estável.
    t = _trend([85, 86, 85.5], GLICOSE)
    assert (t.movement, t.direction, t.approaching) == ("flat", "stable", None)
    assert t.signal is False


def test_um_valor_fora_do_padrao_nao_muda_a_direcao() -> None:
    t = _trend([118, 124, 60, 135, 140], LDL)  # erro de digitação no meio
    assert (t.movement, t.direction) == ("up", "worsening")
    assert t.streak == 3  # a sequência conta só os passos do fim: 60 → 135 → 140


def test_sequencia_quebra_com_passo_pequeno_ou_mudanca_de_direcao() -> None:
    assert _trend([100, 110, 120, 120.5, 130], LDL).streak == 2  # 120 → 120,5 é menos de 1% de 130
    t = _trend([140, 130, 120, 125, 135], LDL)
    assert (t.streak, t.streak_movement, t.signal) == (3, "up", True)
    assert _trend([120, 120], LDL).streak == 1


def test_sem_faixa_sem_direcao_e_a_escala_e_a_media() -> None:
    t = _trend([100, 104, 108], None)
    assert (t.movement, t.direction, t.approaching) == ("up", None, None)
    flat = _trend([100, 102, 104], None)  # 4 em 102 de média: menos de 5%
    assert flat.movement == "flat"


def test_qualificados_ficam_fora_e_menos_de_duas_coletas_nao_tem_tendencia() -> None:
    pts = [Point(DAYS[0], 0.5, qualified=True), Point(DAYS[1], 2.0), Point(DAYS[2], 3.0)]
    t = compute(pts, Reference(None, 5, "lab"), RULES.trend)
    assert t is not None and t.count == 2 and t.first.value == 2.0
    assert compute(pts[:2], None, RULES.trend) is None
    assert compute([], None, RULES.trend) is None


def test_ordem_das_coletas_vem_da_data_e_laboratorio_novo_e_avisado() -> None:
    pts = list(reversed(_series([118, 124, 129], labs=["Vida Clara", "Vida Clara", "Horizonte"])))
    t = compute(pts, LDL, RULES.trend)
    assert t is not None and t.first.value == 118 and t.last.value == 129 and t.lab_changed
    assert _trend([118, 124], LDL, labs=["Vida Clara", "Vida Clara"]).lab_changed is False


def test_primeira_coleta_zero_nao_tem_percentual() -> None:
    assert _trend([0, 5, 10], Reference(0, 50, "lab")).change_pct is None


def test_coletas_no_mesmo_dia() -> None:
    same = [Point(DAYS[0], 10), Point(DAYS[0], 12), Point(DAYS[0], 11)]
    t = compute(same, Reference(0, 50, "lab"), RULES.trend)
    assert t is not None and t.slope_per_year is None  # sem par com datas diferentes
    assert theil_sen([1, 1], [2, 3]) is None


def test_tendencia_leva_o_valor_perto_do_limite_para_atencao() -> None:
    # 125 está a 5 de 130 (menos de 10% de 130) e subindo há 3 coletas: Atenção, não Normal.
    t = _trend([110, 118, 125], LDL)
    assert classify(125, None, LDL, None, RULES.status, approaching=t.approaching).status == "attention"
    down = _trend([135, 130, 125], LDL)
    assert classify(125, None, LDL, None, RULES.status, approaching=down.approaching).status == "normal"


# Propriedades.

_values = st.lists(st.floats(min_value=1, max_value=1e4, allow_nan=False), min_size=2, max_size=8)


def _points(values: list[float]) -> list[Point]:
    return [Point(date(2024, 1, 1) + timedelta(days=60 * i), v) for i, v in enumerate(values)]


@given(_values, st.floats(min_value=-500, max_value=500, allow_nan=False))
def test_somar_uma_constante_nao_muda_a_inclinacao(values: list[float], shift: float) -> None:
    assume(min(values) + shift > 0)
    a = compute(_points(values), None, RULES.trend)
    b = compute(_points([v + shift for v in values]), Reference(0, 1, "lab"), RULES.trend)
    assert a is not None and b is not None
    if a.slope_per_year is not None and b.slope_per_year is not None:
        assert b.slope_per_year == pytest.approx(a.slope_per_year, rel=1e-6, abs=1e-6)
    assert b.change == pytest.approx(a.change, abs=1e-6)


@given(_values)
def test_espelhar_os_valores_inverte_o_movimento(values: list[float]) -> None:
    top = max(values) + 1
    ref = Reference(0, 2 * top, "lab")
    a = compute(_points(values), ref, RULES.trend)
    b = compute(_points([2 * top - v for v in values]), ref, RULES.trend)
    assert a is not None and b is not None
    flip = {"up": "down", "down": "up", "flat": "flat"}
    assert b.movement == flip[a.movement]
    assert b.streak == a.streak


@given(_values)
def test_mesma_entrada_mesma_tendencia_e_sequencia_cabe_na_serie(values: list[float]) -> None:
    a = compute(_points(values), LDL, RULES.trend)
    assert a == compute(_points(values), LDL, RULES.trend)
    assert a is not None and 1 <= a.streak <= a.count
    assert a.signal == (a.streak >= RULES.trend.streak_min)
    assert (a.direction == "stable") == (a.movement == "flat")
