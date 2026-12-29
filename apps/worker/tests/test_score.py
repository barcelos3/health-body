"""Pontuação (Fase 4, PR 3): bordas, regras de cobertura e propriedades."""

from __future__ import annotations

import random
from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from health_body_api.catalog import Limits
from health_body_api.rules import load_rules
from health_body_worker.analysis.score import Result, history, result_score, score_as_of
from health_body_worker.analysis.status import Reference, StatusResult, classify

RULES = load_rules()
SR = RULES.score
TODAY = date(2026, 12, 12)
TWO = Reference(70, 99, "lab")  # W = 29
LDL = Reference(None, 130, "lab")  # W = 130


def _rs(value: float, ref: Reference | None, crit: Limits | None = None, q: str | None = None) -> float | None:
    return result_score(value, classify(value, q, ref, crit, RULES.status), SR)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (85, 100),
        (99, 100),  # o limite conta como dentro
        (99.0001, 70),  # logo fora
        (99 + 29 * 0.125, 55),  # metade do caminho até 25% de W
        (99 + 29 * 0.25, 40),
        (99 + 29 * 0.625, 30),
        (99 + 29, 20),
        (500, 20),  # bem longe fica no piso
        (70 - 29 * 0.25, 40),  # do lado de baixo, igual
    ],
)
def test_nota_do_resultado(value: float, expected: float) -> None:
    assert _rs(value, TWO) == pytest.approx(expected, abs=0.01)


def test_ldl_do_penpot_e_critico_e_sem_status() -> None:
    assert _rs(140, LDL) == pytest.approx(70 - 30 * (10 / 130) / 0.25, abs=0.01)  # 10 acima, W = 130
    assert _rs(6.8, Reference(3.5, 5.1, "lab"), Limits(low=2.8, high=6.2)) == 10
    assert _rs(5, None) is None
    assert _rs(80, TWO, q="<") is None  # qualificador que não decide fica fora
    zero = Reference(None, 0, "lab")
    assert _rs(1, zero) == 20  # sem escala: fora já é longe


def test_resultado_sem_status_nao_entra_na_nota() -> None:
    no_range = Result("x", "a", "rins", TODAY, 5, None, None, None)
    c = score_as_of([no_range, _r(2, "b", "rins", 85)], TODAY, RULES).categories["rins"]
    assert c.score is None and c.analytes == 1  # o sem faixa não conta como analito com nota
    # Uso errado (status fora da faixa sem número): sem nota, em vez de quebrar.
    assert result_score(None, StatusResult("abnormal", "high", reference=TWO), SR) is None


def _r(i: int, analyte: str, category: str, value: float, *, days_ago: int = 0, ref: Reference = TWO) -> Result:
    return Result(f"o{i}", analyte, category, TODAY - timedelta(days=days_ago), value, None, ref, None)


def _normal_panel(category: str, n: int, start: int = 0) -> list[Result]:
    return [_r(start + i, f"{category}-{i}", category, 85) for i in range(n)]


def test_categoria_precisa_de_dois_analitos_e_geral_de_tres_categorias() -> None:
    one = score_as_of([_r(1, "glicose", "glicose", 85)], TODAY, RULES)
    assert one.categories["glicose"].score is None and one.categories["glicose"].analytes == 1
    assert one.score is None and one.coverage == 0 and one.total_categories == 9

    two = _normal_panel("hemograma", 2) + _normal_panel("lipidios", 2, 10)
    assert score_as_of(two, TODAY, RULES).score is None  # 2 categorias: falsa precisão
    three = two + _normal_panel("rins", 2, 20)
    s = score_as_of(three, TODAY, RULES)
    assert s.score == 100 and s.coverage == 3
    assert s.top_observation_ids == ()  # nada puxou para baixo


def test_coletas_recentes_pesam_mais_e_fora_da_janela_nao_entram() -> None:
    recent_bad = [_r(1, "a", "rins", 85, days_ago=360), _r(2, "a", "rins", 150), _r(3, "b", "rins", 85)]
    old_bad = [_r(1, "a", "rins", 150, days_ago=360), _r(2, "a", "rins", 85), _r(3, "b", "rins", 85)]
    r = score_as_of(recent_bad, TODAY, RULES).categories["rins"].score
    o = score_as_of(old_bad, TODAY, RULES).categories["rins"].score
    assert r is not None and o is not None and o > r

    ancient = [_r(1, "a", "rins", 150, days_ago=SR.window_days + 1), _r(2, "a", "rins", 85), _r(3, "b", "rins", 85)]
    assert score_as_of(ancient, TODAY, RULES).categories["rins"].score == 100


def test_tendencia_ajusta_a_categoria_e_a_nota_fica_entre_0_e_100() -> None:
    # Dois analitos dentro da faixa, ambos indo para longe do centro: -10. Os dois últimos valores de cada um estão
    # perto do limite e piorando, então já são Atenção (70) pelo status; a nota junta as duas coisas.
    worsening = [
        _r(1, "a", "rins", 75, days_ago=200),
        _r(2, "a", "rins", 72, days_ago=100),
        _r(3, "a", "rins", 71),
        _r(4, "b", "rins", 85, days_ago=200),
        _r(5, "b", "rins", 92, days_ago=100),
        _r(6, "b", "rins", 98),
    ]
    c = score_as_of(worsening, TODAY, RULES).categories["rins"]
    assert c.trend_adjust == -10 and c.score == pytest.approx(69.71, abs=0.01)

    improving = [_r(1, "a", "rins", 99, days_ago=200), _r(2, "a", "rins", 85), _r(3, "b", "rins", 85)]
    up = score_as_of(improving, TODAY, RULES).categories["rins"]
    assert up.trend_adjust == 5 and up.score == 100  # não passa de 100


def test_peso_por_relevancia() -> None:
    results = [_r(1, "a", "rins", 150), _r(2, "b", "rins", 85)]
    plain = score_as_of(results, TODAY, RULES).categories["rins"].score
    heavy_rules = RULES.model_copy(update={"score": SR.model_copy(update={"weights": {"a": 3.0}})})
    heavy = score_as_of(results, TODAY, heavy_rules).categories["rins"].score
    assert plain == pytest.approx(60) and heavy == pytest.approx(40)


def test_explicacao_traz_os_resultados_que_mais_puxaram_para_baixo() -> None:
    results = [
        _r(1, "a", "rins", 150),  # 20
        _r(2, "b", "rins", 101),  # perto de 70
        _r(3, "c", "rins", 85),  # 100: fica fora da explicação
        _r(4, "d", "rins", 120),  # entre os dois
        _r(5, "e", "rins", 60),
    ]
    top = score_as_of(results, TODAY, RULES).categories["rins"].top_observation_ids
    assert top[0] == "o1" and len(top) == 3 and "o3" not in top


def test_valor_perto_do_limite_e_subindo_perde_pontos() -> None:
    # LDL 125 dentro da faixa, mas subindo há 3 coletas: Atenção pelo status, e a nota sai de 100.
    rising = [
        _r(i, "ldl", "lipidios", v, days_ago=d, ref=LDL) for i, (v, d) in enumerate([(110, 300), (118, 150), (125, 0)])
    ]
    s = score_as_of([*rising, _r(9, "hdl", "lipidios", 85)], TODAY, RULES).categories["lipidios"]
    assert s.score is not None and s.score < 100


def test_historico_por_data_de_coleta_so_com_o_passado() -> None:
    results = _normal_panel("hemograma", 2) + _normal_panel("lipidios", 2, 10) + _normal_panel("rins", 2, 20)
    results = [
        Result(r.observation_id, r.analyte, r.category, TODAY - timedelta(days=200), r.value, None, r.reference, None)
        for r in results
    ]
    results.append(_r(99, "rins-0", "rins", 150))
    h = history(results, RULES)
    assert [x.as_of for x in h] == [TODAY - timedelta(days=200), TODAY]
    assert h[0].score == 100
    assert h[1].score is not None and h[1].score < 100
    assert h[1].categories["rins"].top_observation_ids[0] == "o99"


# Propriedades.

_outside = st.floats(min_value=0, max_value=1e4, allow_nan=False)


@given(_outside, _outside)
def test_mais_longe_da_faixa_nunca_tem_nota_maior(a: float, b: float) -> None:
    near, far = sorted((a, b))
    sn, sf = _rs(99 + near, TWO), _rs(99 + far, TWO)
    assert sn is not None and sf is not None and sf <= sn
    assert SR.far <= sf <= 100


CATS = ["hemograma", "rins", "lipidios", "figado"]  # cada analito numa categoria só, como no catálogo

_results = st.lists(
    st.builds(
        lambda i, a, v, d: Result(f"o{i}", f"a{a}", CATS[a % 4], TODAY - timedelta(days=d), v, None, TWO, None),
        st.integers(0, 10_000),
        st.integers(0, 7),
        st.floats(min_value=1, max_value=300, allow_nan=False),
        st.integers(0, 900),
    ),
    max_size=30,
    unique_by=lambda r: r.observation_id,  # no banco, o id é um UUID: nunca repete
)


@given(_results)
def test_nota_entre_0_e_100_e_a_ordem_da_entrada_nao_importa(results: list[Result]) -> None:
    a = score_as_of(results, TODAY, RULES)
    shuffled = results[:]
    random.Random(7).shuffle(shuffled)  # noqa: S311 (embaralhar teste, não segredo)
    b = score_as_of(shuffled, TODAY, RULES)
    assert a.score == b.score and a.coverage == b.coverage
    for c in a.categories.values():
        assert c.score is None or 0 <= c.score <= 100
        assert c.score == b.categories[c.category].score
    assert a.score is None or 0 <= a.score <= 100
    assert len(a.top_observation_ids) <= 3


def test_coletas_no_mesmo_dia_nao_dependem_da_ordem_da_entrada() -> None:
    from health_body_worker.analysis.score import classify_series

    day = TODAY - timedelta(days=100)
    rising = [
        Result("o1", "ldl", "lipidios", day - timedelta(days=200), 110, None, LDL, None),
        Result("o2", "ldl", "lipidios", day, 118, None, LDL, None),
        Result("o3", "ldl", "lipidios", day, 125, None, LDL, None),  # mesmo dia, outro laboratório
    ]
    a = classify_series(rising, RULES)
    b = classify_series(list(reversed(rising)), RULES)
    assert a == b
    assert a["o3"].status == "attention"  # 110 → 118 → 125 subindo, perto de 130
