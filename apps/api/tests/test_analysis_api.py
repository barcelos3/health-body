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


# --- insights (PR 12a) ---


async def _insight(api: Api, user: uuid.UUID, run: uuid.UUID, evidence: list[uuid.UUID], **kw: object) -> uuid.UUID:
    values = {"scope": "analyte", "a": "glicose-jejum", "sev": "attention", "t": "Glicose acima", "stale": False} | kw
    rows = await api.admin_exec(
        "INSERT INTO insights (user_id, analysis_run_id, scope, analyte_slug, severity, title, body, "
        "evidence_observation_ids, questions_for_doctor, rules_version, stale) VALUES (:u, :r, :scope, :a, :sev, :t, "
        "'Texto.', :ev, ARRAY['Pergunta?'], 1, :stale) RETURNING id",
        user,
        u=user,
        r=run,
        ev=evidence,
        **values,
    )
    return rows[0].id  # type: ignore[attr-defined,no-any-return]


async def _run(api: Api, user: uuid.UUID, outcome: str, minutes_ago: int = 0) -> uuid.UUID:
    rows = await api.admin_exec(
        "INSERT INTO analysis_runs (user_id, trigger, rules_version, outcome, created_at) "
        "VALUES (:u, 'consent', 1, :o, now() - make_interval(mins => :m)) RETURNING id",
        user,
        u=user,
        o=outcome,
        m=minutes_ago,
    )
    return rows[0].id  # type: ignore[attr-defined,no-any-return]


async def _consent(api: Api, h: dict[str, str]) -> None:
    from health_body_api.consent import CURRENT_VERSIONS

    r = await api.http.post(
        "/v1/me/consents", json={"type": "ai_insights", "version": CURRENT_VERSIONS["ai_insights"]}, headers=h
    )
    assert r.status_code == 200


async def test_insights_com_evidencias_ordem_e_aviso_critico(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    user = await _me(api, h)
    exam, ids = await _analyzed(api, h)
    await _consent(api, h)
    run = await _run(api, user, "insights", minutes_ago=3)
    info = await _insight(api, user, run, [ids["leucocitos"]], a="leucocitos", sev="info", t="Leucócitos")
    attention = await _insight(api, user, run, [ids["glicose"]])
    overall = await _insight(api, user, run, [ids["glicose"], ids["leucocitos"]], scope="overall", a=None, sev="info")
    stale = await _insight(api, user, run, [ids["glicose"]], t="Antigo", stale=True, sev="info")
    # Mesma severidade: o que cita o crítico (leucócitos) vem antes.
    plain = await _insight(api, user, run, [ids["glicose"]], sev="important", t="Glicose importante")
    worst = await _insight(
        api, user, run, [ids["leucocitos"]], a="leucocitos", sev="important", t="Leucócitos críticos"
    )
    # Evidência que saiu da análise (resultado sem analito): o insight não aparece.
    await _insight(api, user, run, [ids["solto"]], scope="overall", a=None, t="Sem base")

    r = await api.http.get("/v1/insights", headers=h)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["enabled"] is True and body["clinical_review"] == "pending"
    order = [i["id"] for i in body["insights"]]
    assert order[:3] == [str(worst), str(plain), str(attention)]  # important (crítico antes), depois attention
    assert set(order) == {str(x) for x in (info, attention, overall, stale, plain, worst)}
    first = body["insights"][2]
    assert first["analyte"]["slug"] == "glicose-jejum" and first["questions_for_doctor"] == ["Pergunta?"]
    (ev,) = first["evidence"]
    assert ev["observation_id"] == str(ids["glicose"]) and ev["exam_id"] == str(exam)
    assert ev["analyte"]["canonical_unit"] == "mg/dL" and ev["status"] == "attention"
    assert next(i for i in body["insights"] if i["id"] == str(stale))["stale"] is True
    assert (body["collections"], body["first_collected_at"]) == (1, body["last_collected_at"])
    assert body["updated_at"] is not None
    # Chamada ao provedor há 3 minutos: atualizar só daqui a 7.
    assert body["refresh_available_at"] is not None
    (crit,) = body["critical"]
    assert crit["analyte"]["slug"] == "leucocitos" and crit["status_side"] == "high"

    # Por analito: os do próprio analito e os gerais que o citam.
    only = (await api.http.get("/v1/insights?analyte=glicose-jejum", headers=h)).json()
    assert {i["id"] for i in only["insights"]} == {str(attention), str(overall), str(stale), str(plain)}
    assert only["critical"] == []
    assert (await api.http.get("/v1/insights?analyte=Nao Vale", headers=h)).status_code == 422


async def test_atualizar_insights_exige_consentimento_e_respeita_o_intervalo(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    user = await _me(api, h)
    r = await api.http.post("/v1/insights/refresh", headers=h)
    assert (r.status_code, r.json()["code"], r.json()["requires"]) == (409, "consent_required", "ai_insights")
    assert (await api.http.get("/v1/insights", headers=h)).json() | {"clinical_review": None} == {
        "enabled": False,
        "insights": [],
        "collections": 0,
        "first_collected_at": None,
        "last_collected_at": None,
        "updated_at": None,
        "refresh_available_at": None,
        "critical": [],
        "clinical_review": None,
    }
    await _consent(api, h)
    api.queue.analyses.clear()  # type: ignore[attr-defined]  # o aceite já pediu uma (gatilho consent)
    await _run(api, user, "provider_error", minutes_ago=2)
    soon = await api.http.post("/v1/insights/refresh", headers=h)
    assert (soon.status_code, soon.json()["code"]) == (429, "insights_refresh_too_soon")
    assert 470 <= int(soon.headers["Retry-After"]) <= 481
    await api.admin_exec("UPDATE analysis_runs SET created_at = now() - interval '11 minutes'", user)
    ok = await api.http.post("/v1/insights/refresh", headers=h)
    assert (ok.status_code, ok.json()) == (202, {"queued": True})
    assert api.queue.analyses == [(user, "refresh")]  # type: ignore[attr-defined]
    assert (await api.http.get("/v1/insights", headers=h)).json()["refresh_available_at"] is None


async def test_insights_de_outra_pessoa_nao_aparecem(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    a, b = await _user(api), await _user(api)
    user = await _me(api, a)
    _, ids = await _analyzed(api, a)
    run = await _run(api, user, "insights")
    await _insight(api, user, run, [ids["glicose"]])
    await _consent(api, b)
    assert (await api.http.get("/v1/insights", headers=b)).json()["insights"] == []
    for method, path in (("GET", "/v1/insights"), ("POST", "/v1/insights/refresh")):
        assert (await api.http.request(method, path)).status_code == 401


# --- dashboard (Fase 5, PR 3) ---


async def test_dashboard_junta_nota_destaque_insights_e_ultimo_exame(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    user = await _me(api, h)
    exam, ids = await _analyzed(api, h)
    await _consent(api, h)
    run = await _run(api, user, "insights")
    for n in range(4):
        await _insight(api, user, run, [ids["glicose"]], t=f"Glicose {n}")
    r = await api.http.get("/v1/dashboard", headers=h)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    b = r.json()
    assert (b["exams_ready"], b["reading"], b["collections"], b["last_collected_at"]) == (1, 0, 1, "2026-03-15")
    s = b["score"]
    assert s["current"]["score"] == "71.50" and s["label"] == "Bom"  # regras v2
    assert s["previous_score"] is None and s["change"] is None  # a coleta anterior não teve nota geral
    # Destaque (D8): o pior estado, leucócitos crítico, com a série.
    assert b["featured"]["analyte"]["slug"] == "leucocitos" and len(b["featured"]["points"]) == 1
    assert b["insights"]["enabled"] and b["insights"]["total"] == 4 and len(b["insights"]["items"]) == 3
    latest = b["latest_exam"]
    assert latest["id"] == str(exam) and latest["lab_name"] == "Laboratório Fictício"
    assert [x["analyte"]["slug"] for x in latest["results"]] == ["leucocitos", "glicose-jejum"]  # pior primeiro
    glic = latest["results"][1]
    assert (glic["status"], glic["movement"], glic["direction"]) == ("attention", "down", "worsening")
    assert latest["results"][0]["movement"] is None  # sem tendência
    assert [c["analyte"]["slug"] for c in b["critical"]] == ["leucocitos"]
    assert b["rules_version"] == 1 and b["clinical_review"] == "pending"


async def test_dashboard_diferenca_para_a_coleta_anterior(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    user = await _me(api, h)
    await _analyzed(api, h)
    await api.admin_exec(
        "UPDATE score_snapshots SET score = 80 WHERE category IS NULL AND collected_at = '2025-03-15'", user
    )
    s = (await api.http.get("/v1/dashboard", headers=h)).json()["score"]
    assert (s["previous_score"], s["change"]) == ("80.00", "-8.50")


async def test_dashboard_vazio_lendo_e_isolado(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    a, b = await _user(api), await _user(api)
    await _analyzed(api, a)
    user_b = await _me(api, b)
    empty = (await api.http.get("/v1/dashboard", headers=b)).json()
    assert empty == {
        "exams_ready": 0,
        "reading": 0,
        "collections": 0,
        "last_collected_at": None,
        "score": None,
        "featured": None,
        "insights": {"enabled": False, "total": 0, "items": []},
        "latest_exam": None,
        "critical": [],
        "rules_version": None,
        "clinical_review": "pending",
    }
    # Um documento em leitura: a tela mostra "lendo o primeiro exame".
    await _exam(api, b)
    await api.admin_exec("UPDATE documents SET status = 'extracting'", user_b)
    assert (await api.http.get("/v1/dashboard", headers=b)).json()["reading"] == 1
    assert user_b is not None
    assert (await api.http.get("/v1/dashboard")).status_code == 401


def test_destaque_desempata_pela_sequencia_e_pelas_coletas() -> None:
    from types import SimpleNamespace as N

    from health_body_api.routers_analysis import _featured_slug

    rows = [N(analyte_slug="a", status="attention", n=2), N(analyte_slug="b", status="attention", n=5),
            N(analyte_slug="c", status="attention", n=2), N(analyte_slug="d", status="normal", n=9)]  # fmt: skip
    trends = {"a": N(streak=4, signal=True), "b": N(streak=2, signal=False), "c": N(streak=4, signal=True)}
    assert _featured_slug(rows, trends) == "a"  # sequência longa com sinal; empate em tudo: o slug
    assert _featured_slug(rows, {}) == "b"  # sem tendência: mais coletas
    assert _featured_slug([N(analyte_slug="z", status=None, n=1), rows[3]], {}) == "d"  # sem estado fica atrás
    assert _featured_slug([], {}) is None
