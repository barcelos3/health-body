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
        "reading_step": None,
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
    await api.admin_exec("UPDATE documents SET status = 'extracting' WHERE user_id = :u", user_b, u=user_b)
    lendo = (await api.http.get("/v1/dashboard", headers=b)).json()
    assert (lendo["reading"], lendo["reading_step"]) == (1, "reading_text")  # ainda sem evento: lendo o texto
    # O worker grava a etapa (D12): o Resumo e Documentos mostram a mesma.
    await api.admin_exec(
        "INSERT INTO processing_events (document_id, user_id, stage, status) "
        "SELECT id, user_id, 'read', 'started' FROM documents WHERE user_id = :u UNION ALL "
        "SELECT id, user_id, 'read', 'extracting' FROM documents WHERE user_id = :u",
        user_b,
        u=user_b,
    )
    assert (await api.http.get("/v1/dashboard", headers=b)).json()["reading_step"] == "extracting"
    docs = (await api.http.get("/v1/documents", headers=b)).json()["documents"]
    assert [d["step"] for d in docs] == ["extracting"]
    # A outra pessoa não vê a etapa de ninguém.
    assert (await api.http.get("/v1/dashboard", headers=a)).json()["reading_step"] is None
    assert user_b is not None
    assert (await api.http.get("/v1/dashboard")).status_code == 401


def test_etapa_da_leitura_pelo_estado_e_pelo_ultimo_evento() -> None:
    from health_body_api.reading_step import reading_step

    assert reading_step("uploaded", None) == "checking"
    assert reading_step("scanning", None) == "checking"
    assert reading_step("extracting", None) == "reading_text"
    assert reading_step("extracting", "started") == "reading_text"
    assert reading_step("extracting", "ocr") == "reading_scans"
    assert reading_step("extracting", "extracting") == "extracting"
    assert reading_step("extracting", "analyzing") == "analyzing"
    assert reading_step("extracting", "algo_novo") == "reading_text"
    for status in ("pending", "stored", "review", "ready", "failed", "rejected"):
        assert reading_step(status, "analyzing") is None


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


# --- comparar datas, analitos da pessoa e filtros de exames (Fase 5, PR 4) ---


async def _two_collections(api: Api, h: dict[str, str]) -> tuple[uuid.UUID, dict[str, uuid.UUID], dict[str, uuid.UUID]]:
    """A coleta de 2026-03-15 de `_analyzed` e uma anterior, de 2025-03-15, com a glicose em 80 (dentro da faixa)."""
    user = await _me(api, h)
    _, ids = await _analyzed(api, h)
    _, old_exam, old = await _exam(api, h, status="ready", collected_at="2025-03-15")
    await api.admin_exec(
        "UPDATE observations SET unit_canonical_value = 80, value_num = 80, status = 'normal' WHERE id = :o",
        user,
        o=old["glicose"],
    )
    await api.admin_exec("UPDATE observations SET status = 'normal' WHERE id = :o", user, o=old["leucocitos"])
    return old_exam, old, ids


async def test_comparar_as_duas_ultimas_coletas_e_datas_escolhidas(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    _, old, ids = await _two_collections(api, h)
    r = await api.http.get("/v1/compare", headers=h)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    b = r.json()
    assert (b["dates"], b["from"], b["to"]) == (["2025-03-15", "2026-03-15"], "2025-03-15", "2026-03-15")
    glic, leuc = b["items"]  # piorou antes; sem direção (sem faixa) por último
    assert glic["analyte"]["slug"] == "glicose-jejum" and glic["before"]["observation_id"] == str(old["glicose"])
    assert (glic["before"]["value"], glic["after"]["value"]) == ("80", "9.2")
    assert (glic["change"], glic["change_pct"], glic["movement"], glic["direction"]) == (
        "-70.8",
        "-88.5",
        "down",
        "worsening",
    )
    assert (glic["before"]["status"], glic["after"]["status"]) == ("normal", "attention")
    assert leuc["analyte"]["slug"] == "leucocitos" and leuc["after"]["observation_id"] == str(ids["leucocitos"])
    assert (leuc["movement"], leuc["direction"], leuc["change"]) == ("flat", None, "0")
    assert b["counts"] == {"improved": 0, "worsened": 1, "stable": 0, "other": 1}
    assert b["rules_version"] >= 2
    chosen = (await api.http.get("/v1/compare?from=2025-03-15&to=2026-03-15", headers=h)).json()
    assert chosen["items"] == b["items"]


async def test_comparar_datas_invalidas_ou_com_uma_coleta(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    await _analyzed(api, h)
    one = (await api.http.get("/v1/compare", headers=h)).json()
    assert (one["dates"], one["from"], one["to"], one["items"]) == (["2026-03-15"], None, None, [])
    for q, err in (
        ("from=2024-01-01&to=2026-03-15", [{"field": "from", "code": "no_collection"}]),
        ("from=2026-03-15&to=2026-03-15", [{"field": "from", "code": "not_before"}]),
        ("to=2026-03-15", [{"field": "from", "code": "no_collection"}]),
    ):
        r = await api.http.get(f"/v1/compare?{q}", headers=h)
        assert (r.status_code, r.json()["errors"]) == (422, err), q


async def test_analitos_da_pessoa_para_a_busca(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    a, other = await _user(api), await _user(api)
    await _two_collections(api, a)
    b = (await api.http.get("/v1/analytes/mine", headers=a)).json()["analytes"]
    assert [x["analyte"]["slug"] for x in b] == ["leucocitos", "glicose-jejum"]  # ordem das categorias
    glic = b[1]
    assert (glic["collections"], glic["last_collected_at"], glic["last_value"], glic["last_status"]) == (
        2, "2026-03-15", "9.2", "attention"
    )  # fmt: skip
    assert isinstance(glic["synonyms"], list) and all(isinstance(x, str) for x in glic["synonyms"])
    assert (await api.http.get("/v1/analytes/mine", headers=other)).json()["analytes"] == []
    # O catálogo inteiro (revisão) continua em /v1/analytes.
    assert len((await api.http.get("/v1/analytes", headers=a)).json()["analytes"]) >= 60
    for path in ("/v1/compare", "/v1/analytes/mine"):
        assert (await api.http.get(path)).status_code == 401


async def test_filtros_da_lista_de_exames(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    user = await _me(api, h)
    old_exam, _, _ = await _two_collections(api, h)
    await api.admin_exec("UPDATE exams SET lab_name = 'Diagnósticos 50%_Norte' WHERE id = :e", user, e=old_exam)

    async def ids(q: str = "") -> list[str]:
        r = await api.http.get(f"/v1/exams?{q}", headers=h)
        assert r.status_code == 200, r.text
        return [e["collected_at"] for e in r.json()["exams"]]

    assert sorted(await ids()) == ["2025-03-15", "2026-03-15"]
    assert await ids("from=2026-01-01") == ["2026-03-15"]
    assert await ids("to=2025-12-31") == ["2025-03-15"]
    assert await ids("lab=fict") == ["2026-03-15"]
    assert await ids("lab=50%25_") == ["2025-03-15"]  # % e _ do texto são literais
    assert await ids("lab=5%25%25") == []
    assert await ids("out_of_range=true") == ["2026-03-15"]  # a coleta antiga só tem resultados normais
    r = await api.http.get("/v1/exams?from=2026-03-16&to=2026-03-15", headers=h)
    assert (r.status_code, r.json()["errors"][0]["code"]) == (422, "after_to")
