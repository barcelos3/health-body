"""Rotas da análise (Fase 4, PR 7): série do analito, tendências, notas e status no exame.

O worker é simulado gravando direto no banco (como dono, com a pessoa declarada) o que a análise deixaria.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date

import pytest
from conftest import Api
from test_exams_api import _catalog as _catalog_fixture  # carrega o catálogo no banco
from test_exams_api import _exam, _me, _user

pytestmark = pytest.mark.db
_catalog = _catalog_fixture


async def _analyzed(api: Api, h: dict[str, str]) -> tuple[uuid.UUID, dict[str, uuid.UUID]]:
    """Exame pronto analisado: glicose em atenção (alto), leucócitos crítico, o solto sem status, notas e tendência."""
    user = await _me(api, h)
    _, exam, ids = await _exam(api, h, status="ready")
    await api.admin_exec(
        "UPDATE observations SET status = 'attention', status_side = 'high', rules_version = 1 WHERE id = :o",
        user,
        o=ids["glicose"],
    )
    await api.admin_exec(
        "UPDATE observations SET status = 'critical', status_side = 'high', rules_version = 1 WHERE id = :o",
        user,
        o=ids["leucocitos"],
    )
    for day, cat, score, cov in (
        (date(2025, 3, 15), None, None, 1),
        (date(2025, 3, 15), "glicose", None, 1),
        (date(2026, 3, 15), None, 71.5, 3),
        (date(2026, 3, 15), "glicose", 64.25, 2),
        (date(2026, 3, 15), "hemograma", 88.0, 4),
    ):
        await api.admin_exec(
            "INSERT INTO score_snapshots (user_id, collected_at, category, score, coverage, trend_adjust, "
            "top_observation_ids, rules_version) VALUES (:u, :d, :c, :s, :cov, :adj, :top, 1)",
            user,
            u=user,
            d=day,
            c=cat,
            s=score,
            cov=cov,
            adj=-5 if cat else None,
            top=[ids["glicose"]] if score is not None else [],
        )
    await api.admin_exec(
        "INSERT INTO analyte_trends (user_id, analyte_slug, count, first_day, first_value, last_day, last_value, "
        "change, change_pct, previous_change, slope_per_year, movement, direction, approaching, streak, "
        "streak_movement, signal, lab_changed, rules_version) VALUES (:u, 'glicose-jejum', 3, '2025-03-15', 80, "
        "'2026-03-15', 9.2, -70.8, -88.5, -1.8, -50, 'down', 'worsening', 'low', 3, 'down', true, false, 1)",
        user,
        u=user,
    )
    return exam, ids


async def test_exame_traz_status_e_contagem_de_criticos(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    exam, ids = await _analyzed(api, h)
    body = (await api.http.get(f"/v1/exams/{exam}", headers=h)).json()
    assert body["critical"] == 1
    obs = {o["id"]: o for o in body["observations"]}
    assert (obs[str(ids["glicose"])]["status"], obs[str(ids["glicose"])]["status_side"]) == ("attention", "high")
    assert obs[str(ids["leucocitos"])]["status"] == "critical"
    assert (obs[str(ids["solto"])]["status"], obs[str(ids["solto"])]["status_reason"]) == (None, None)
    listed = (await api.http.get("/v1/exams", headers=h)).json()["exams"]
    assert [e["critical"] for e in listed] == [1]


async def test_serie_do_analito_com_tendencia(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    _, ids = await _analyzed(api, h)
    r = await api.http.get("/v1/analytes/glicose-jejum/series", headers=h)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["analyte"] == {
        "slug": "glicose-jejum",
        "name": "Glicose em jejum",
        "category": "glicose",
        "canonical_unit": "mg/dL",
        "decimals": 0,
        "critical_low": 50.0,
        "critical_high": 400.0,
    }
    assert [(p["observation_id"], p["status"], p["collected_at"]) for p in body["points"]] == [
        (str(ids["glicose"]), "attention", "2026-03-15")
    ]
    t = body["trend"]
    assert (t["count"], t["direction"], t["streak"], t["signal"], t["lab_changed"]) == (3, "worsening", 3, True, False)
    assert body["rules_version"] == 1 and body["clinical_review"] == "pending"

    empty = (await api.http.get("/v1/analytes/tsh/series", headers=h)).json()
    assert empty["points"] == [] and empty["trend"] is None and empty["rules_version"] is None
    assert (await api.http.get("/v1/analytes/nao-existe/series", headers=h)).status_code == 404


async def test_tendencias_com_o_status_da_ultima_coleta(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    await _analyzed(api, h)
    body = (await api.http.get("/v1/trends", headers=h)).json()
    assert [(t["analyte"]["slug"], t["last_status"], t["movement"]) for t in body["trends"]] == [
        ("glicose-jejum", "attention", "down")
    ]
    assert body["rules_version"] == 1


async def test_notas_atual_e_historico(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    _, ids = await _analyzed(api, h)
    body = (await api.http.get("/v1/scores", headers=h)).json()
    cur = body["current"]
    assert (cur["collected_at"], cur["score"], cur["coverage"], cur["total_categories"]) == (
        "2026-03-15",
        "71.50",
        3,
        9,
    )
    assert cur["top_observation_ids"] == [str(ids["glicose"])]
    assert [(c["category"], c["score"], c["analytes"]) for c in cur["categories"]] == [
        ("hemograma", "88.00", 4),  # na ordem do catálogo
        ("glicose", "64.25", 2),
    ]
    assert body["history"] == [
        {"collected_at": "2025-03-15", "score": None, "categories": {"glicose": None}},
        {"collected_at": "2026-03-15", "score": "71.50", "categories": {"glicose": "64.25", "hemograma": "88.00"}},
    ]


async def test_sem_analise_tudo_vazio_e_outra_pessoa_nao_ve(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    a, b = await _user(api), await _user(api)
    await _analyzed(api, a)
    assert (await api.http.get("/v1/scores", headers=b)).json() == {
        "current": None,
        "history": [],
        "rules_version": None,
        "clinical_review": "pending",
    }
    assert (await api.http.get("/v1/trends", headers=b)).json()["trends"] == []
    assert (await api.http.get("/v1/analytes/glicose-jejum/series", headers=b)).json()["points"] == []
    for path in ("/v1/scores", "/v1/trends", "/v1/analytes/glicose-jejum/series"):
        assert (await api.http.get(path)).status_code == 401
