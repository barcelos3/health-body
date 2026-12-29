"""Status por regra (Fase 4, PR 1): casos de borda e propriedades."""

from __future__ import annotations

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from health_body_api.catalog import Limits, load_catalog
from health_body_api.rules import StatusRules, load_rules
from health_body_worker.analysis.status import SEVERITY, Reference, StatusResult, classify, reference_for

RULES = load_rules().status
CATALOG = load_catalog()


def _status(
    value: float | None, ref: Reference | None, *, q: str | None = None, crit: Limits | None = None
) -> StatusResult:
    return classify(value, q, ref, crit, RULES)


TWO = Reference(70, 99, "lab")  # glicose de jejum: W = 29, 10% = 2,9
HIGH = Reference(None, 130, "lab")  # LDL "abaixo de 130": W = 130, 10% = 13
LOW = Reference(40, None, "catalog")  # HDL "acima de 40": W = 40, 10% = 4


@pytest.mark.parametrize(
    ("value", "ref", "status", "side"),
    [
        (85, TWO, "normal", None),
        (70, TWO, "normal", None),  # os limites contam como dentro
        (99, TWO, "normal", None),
        (101.9, TWO, "attention", "high"),  # 2,9 acima: ainda até 10% de W
        (102, TWO, "abnormal", "high"),
        (67.1, TWO, "attention", "low"),
        (67, TWO, "abnormal", "low"),
        (140, HIGH, "attention", "high"),  # o exemplo do Penpot: 10 acima de 130, até 13
        (143, HIGH, "attention", "high"),
        (143.5, HIGH, "abnormal", "high"),
        (5, HIGH, "normal", None),  # faixa de um lado só: não há limite de baixo
        (36, LOW, "attention", "low"),
        (35.9, LOW, "abnormal", "low"),
        (300, LOW, "normal", None),
    ],
)
def test_fora_da_faixa_por_ate_10_por_cento_e_atencao(
    value: float, ref: Reference, status: str, side: str | None
) -> None:
    r = _status(value, ref)
    assert (r.status, r.side, r.reason) == (status, side, None)
    assert r.reference == ref


def test_critico_vem_do_catalogo_e_o_limite_conta() -> None:
    k = CATALOG.get("potassio")
    assert k is not None and k.critical is not None
    ref = Reference(3.5, 5.1, "lab")
    assert _status(6.8, ref, crit=k.critical) == StatusResult("critical", "high", reference=ref)
    assert _status(6.2, ref, crit=k.critical).status == "critical"
    assert _status(6.1, ref, crit=k.critical).status == "abnormal"
    assert _status(2.8, ref, crit=k.critical) == StatusResult("critical", "low", reference=ref)
    # Crítico mesmo sem faixa: o aviso não pode depender de o laudo ter a faixa.
    assert _status(7.0, None, crit=k.critical).status == "critical"


def test_sem_faixa_ou_sem_numero_fica_sem_status() -> None:
    assert _status(5, None) == StatusResult(None, reason="no_range")
    assert _status(None, TWO) == StatusResult(None, reason="not_numeric", reference=TWO)
    assert _status(math.nan, TWO).reason == "not_numeric"


@pytest.mark.parametrize(
    ("q", "value", "ref", "status", "reason"),
    [
        ("<", 0.5, Reference(None, 5, "lab"), "normal", None),  # PCR "< 0,5" com faixa até 5
        ("<=", 5, Reference(None, 5, "lab"), "normal", None),
        (">", 1000, Reference(None, 100, "lab"), "abnormal", None),  # tudo acima, bem longe
        (">", 132, HIGH, "attention", None),  # o caso menos grave decide: 132 está até 13 acima
        ("<", 66, TWO, "abnormal", None),
        ("<", 80, TWO, None, "ambiguous_qualifier"),  # pode ser normal ou baixo
        (">", 95, TWO, None, "ambiguous_qualifier"),
        (">=", 30, LOW, None, "ambiguous_qualifier"),
    ],
)
def test_qualificador_so_da_status_quando_todos_os_valores_concordam(
    q: str, value: float, ref: Reference, status: str | None, reason: str | None
) -> None:
    r = _status(value, ref, q=q)
    assert (r.status, r.reason) == (status, reason)


def test_qualificador_critico_so_quando_todo_o_intervalo_e_critico() -> None:
    crit = Limits(low=2.8, high=6.2)
    ref = Reference(3.5, 5.1, "lab")
    assert _status(2.5, ref, q="<", crit=crit).status == "critical"
    assert _status(3.0, ref, q="<", crit=crit).status == "abnormal"  # pode não ser crítico; é pelo menos alterado
    assert _status(6.5, ref, q=">", crit=crit).status == "critical"


def test_perto_do_limite_com_piora_vira_atencao() -> None:
    rules = StatusRules(abnormal_margin=0.1, near_limit_margin=0.1)
    assert classify(97, None, TWO, None, rules, approaching="high") == StatusResult("attention", "high", reference=TWO)
    assert classify(72, None, TWO, None, rules, approaching="low").side == "low"
    assert classify(97, None, TWO, None, rules).status == "normal"  # sem tendência, normal
    assert classify(97, None, TWO, None, rules, approaching="low").status == "normal"  # indo para o outro lado
    assert classify(85, None, TWO, None, rules, approaching="high").status == "normal"  # longe dos limites
    assert classify(125, None, HIGH, None, rules, approaching="high").side == "high"
    assert classify(10, None, HIGH, None, rules, approaching="low").status == "normal"  # não há limite de baixo
    # Com qualificador, "perto" não tem sentido: fica normal.
    assert classify(98, "<", Reference(None, 99, "lab"), None, rules, approaching="high").status == "normal"


def test_faixa_de_um_lado_no_zero_nao_tem_margem() -> None:
    zero = Reference(None, 0, "lab")
    assert zero.width == 0
    assert _status(0.01, zero).status == "abnormal"
    assert _status(0, zero).status == "normal"


def test_faixa_invalida_e_recusada() -> None:
    with pytest.raises(ValueError, match="pelo menos um limite"):
        Reference(None, None, "lab")
    with pytest.raises(ValueError, match="low maior"):
        Reference(5, 1, "lab")


def test_faixa_gravada_antes_da_do_catalogo() -> None:
    hb = CATALOG.get("hemoglobina")
    assert reference_for(hb, 12.5, 15.5, "lab", "F", 40) == Reference(12.5, 15.5, "lab")
    assert reference_for(hb, None, None, None, "M", 40) == Reference(13.5, 17.5, "catalog")
    assert reference_for(hb, None, None, None, None, 40) is None  # sem sexo no perfil e faixa por sexo
    assert reference_for(None, None, None, None, "F", 40) is None
    # Faixa com fonte desconhecida não vale: volta para o catálogo.
    assert reference_for(hb, 1, 2, "outra", "F", 40) == Reference(12.0, 16.0, "catalog")


def test_todos_os_analitos_do_catalogo_tem_status_no_meio_da_faixa() -> None:
    for a in CATALOG.analytes:
        for r in a.reference:
            ref = Reference(r.low, r.high, "catalog")
            low = r.low if r.low is not None else (r.high or 0) / 2
            high = r.high if r.high is not None else low * 2
            middle = (low + high) / 2
            assert _status(middle, ref, crit=a.critical).status == "normal", a.slug


# Propriedades: valem para qualquer faixa e valor.

_finite = st.floats(min_value=-1e6, max_value=1e6, allow_nan=False)


@st.composite
def _ranges(draw: st.DrawFn) -> Reference:
    low = draw(st.one_of(st.none(), _finite))
    high = draw(st.one_of(st.none(), _finite))
    if low is None and high is None:
        high = draw(_finite)
    if low is not None and high is not None and low > high:
        low, high = high, low
    return Reference(low, high, "lab")


@given(_ranges(), _finite, st.floats(min_value=0, max_value=1e6, allow_nan=False))
def test_afastar_da_faixa_nunca_melhora_o_status(ref: Reference, value: float, step: float) -> None:
    base = _status(value, ref)
    assert base.status is not None
    for further in (value + step, value - step):
        r = _status(further, ref)
        assert r.status is not None
        moved_away = (ref.high is not None and further > value >= ref.high) or (
            ref.low is not None and further < value <= ref.low
        )
        if moved_away:
            assert SEVERITY[r.status] >= SEVERITY[base.status]


@given(_ranges(), _finite)
def test_valor_dentro_da_faixa_e_normal_e_fora_nunca_e(ref: Reference, value: float) -> None:
    r = _status(value, ref)
    inside = (ref.low is None or value >= ref.low) and (ref.high is None or value <= ref.high)
    assert (r.status == "normal") == inside
    assert (r.side is None) == inside


@given(_ranges(), _finite, st.sampled_from(["<", "<=", ">", ">=", None]))
def test_mesma_entrada_mesmo_status(ref: Reference, value: float, q: str | None) -> None:
    assert _status(value, ref, q=q) == _status(value, ref, q=q)


@given(_ranges(), _finite, st.sampled_from(["<", ">"]))
def test_qualificador_da_o_status_do_numero_ou_nenhum(ref: Reference, value: float, q: str) -> None:
    # O valor do laudo é o ponto do intervalo mais perto da faixa: o status, quando sai, é o dele.
    exact, qualified = _status(value, ref), _status(value, ref, q=q)
    assert qualified.status in (None, exact.status)
