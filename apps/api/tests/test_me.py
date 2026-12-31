"""Consentimentos, perfil de saúde, sessões e auditoria da própria conta."""

import uuid
from datetime import date, datetime, timedelta

import pytest
from conftest import ADULT_BIRTH, CHROME_LINUX, Api, FakeQueue
from sqlalchemy import text

from health_body_api.consent import CURRENT_VERSIONS

pytestmark = pytest.mark.db

V = CURRENT_VERSIONS["health_data"]
VAI = CURRENT_VERSIONS["ai_processing"]
VIN = CURRENT_VERSIONS["ai_insights"]
PROFILE = {
    "birth_date": "1985-03-14",
    "sex_at_birth": "female",
    "height_cm": 168,
    "weight_kg": "64.50",
    "timezone": "America/Recife",
}


async def user(api: Api) -> tuple[str, dict[str, str]]:
    email = await api.make_user()
    return email, api.bearer(await api.login_ok(email))


def state(body: dict, kind: str) -> dict:  # type: ignore[type-arg]
    return next(c for c in body["consents"] if c["type"] == kind)


async def test_rotas_exigem_autenticacao(api: Api) -> None:
    for method, path in (
        ("GET", "/v1/me/consents"),
        ("POST", "/v1/me/consents"),
        ("DELETE", "/v1/me/consents/health_data"),
        ("GET", "/v1/me/profile"),
        ("PUT", "/v1/me/profile"),
        ("GET", "/v1/me/sessions"),
        ("DELETE", f"/v1/me/sessions/{uuid.uuid4()}"),
        ("GET", "/v1/me/audit"),
    ):
        r = await api.http.request(method, path, json={})
        assert r.status_code == 401, (method, path)


# --- consentimentos ---


async def test_cadastro_deixa_termos_e_saude_ativos_e_ia_pendente(api: Api) -> None:
    _, h = await user(api)
    r = await api.http.get("/v1/me/consents", headers=h)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert state(body, "terms")["active"] and not state(body, "terms")["revocable"]
    assert state(body, "health_data") | {"granted_at": None} == {
        "type": "health_data",
        "current_version": V,
        "active": True,
        "version": V,
        "granted_at": None,
        "revoked_at": None,
        "needs_reaccept": False,
        "revocable": True,
    }
    for kind in ("ai_processing", "ai_insights"):
        ai = state(body, kind)
        assert not ai["active"] and ai["needs_reaccept"] and ai["version"] is None and ai["revocable"]
    assert len(body["history"]) == 2 and body["health_data_retained_until"] is None


async def test_aceitar_ia_e_idempotente(api: Api) -> None:
    _, h = await user(api)
    for _ in range(2):
        r = await api.http.post("/v1/me/consents", json={"type": "ai_processing", "version": VAI}, headers=h)
        assert r.status_code == 200 and state(r.json(), "ai_processing")["active"]
    assert len(r.json()["history"]) == 3  # o segundo aceite não duplicou


async def test_versao_desatualizada_ou_tipo_desconhecido(api: Api) -> None:
    _, h = await user(api)
    r = await api.http.post("/v1/me/consents", json={"type": "ai_processing", "version": "2020-01"}, headers=h)
    assert (r.status_code, r.json()["code"]) == (409, "consent_version_outdated")
    r = await api.http.post("/v1/me/consents", json={"type": "marketing", "version": V}, headers=h)
    assert r.status_code == 422
    assert (await api.http.delete("/v1/me/consents/marketing", headers=h)).status_code == 404


async def test_termos_nao_se_revogam_por_aqui(api: Api) -> None:
    _, h = await user(api)
    r = await api.http.delete("/v1/me/consents/terms", headers=h)
    assert (r.status_code, r.json()["code"]) == (409, "terms_not_revocable")
    assert state((await api.http.get("/v1/me/consents", headers=h)).json(), "terms")["active"]


async def test_revogar_saude_revoga_ia_bloqueia_o_perfil_e_mostra_a_retencao(api: Api) -> None:
    email, h = await user(api)
    await api.http.post("/v1/me/consents", json={"type": "ai_processing", "version": VAI}, headers=h)
    assert (await api.http.put("/v1/me/profile", json=PROFILE, headers=h)).status_code == 200
    r = await api.http.delete("/v1/me/consents/health_data", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert not state(body, "health_data")["active"] and not state(body, "ai_processing")["active"]
    revoked_at = datetime.fromisoformat(state(body, "health_data")["revoked_at"])
    retained = datetime.fromisoformat(body["health_data_retained_until"])
    assert retained - revoked_at == timedelta(days=30)
    assert all(rec["revoked_at"] for rec in body["history"] if rec["type"] != "terms")
    # Os dados continuam visíveis, mas não se grava mais nada novo.
    assert (await api.http.get("/v1/me/profile", headers=h)).json()["height_cm"] == 168
    blocked = await api.http.put("/v1/me/profile", json=PROFILE, headers=h)
    assert (blocked.status_code, blocked.json()["code"]) == (403, "consent_required")
    # IA exige o de saúde.
    ai = await api.http.post("/v1/me/consents", json={"type": "ai_processing", "version": VAI}, headers=h)
    assert (ai.status_code, ai.json()["code"], ai.json()["requires"]) == (409, "consent_required", "health_data")
    # A revogação fica registrada e visível na auditoria.
    audit = (await api.http.get("/v1/me/audit", headers=h)).json()["items"]
    revokes = [e["detail"] for e in audit if e["action"] == "consent_revoked"]
    assert sorted(revokes) == sorted([f"health_data@{V}", f"ai_processing@{VAI}"])
    # Revogar de novo não muda nada nem duplica a auditoria.
    await api.http.delete("/v1/me/consents/health_data", headers=h)
    again = (await api.http.get("/v1/me/audit", headers=h)).json()["items"]
    assert len([e for e in again if e["action"] == "consent_revoked"]) == 2
    uid = await api.user_id(email)
    rows = await api.admin_exec("SELECT count(*) AS n FROM profiles WHERE user_id = :u", uid, u=uid)
    assert rows[0].n == 1  # type: ignore[attr-defined]  # a revogação não apaga (D3: 30 dias)


async def _insight(api: Api, uid: uuid.UUID) -> None:
    run = await api.admin_exec(
        "INSERT INTO analysis_runs (user_id, trigger, rules_version, outcome) "
        "VALUES (:u, 'exam_confirmed', 1, 'insights') RETURNING id",
        uid,
        u=uid,
    )
    await api.admin_exec(
        "INSERT INTO insights (user_id, analysis_run_id, scope, severity, title, body, evidence_observation_ids, "
        "rules_version) VALUES (:u, :r, 'overall', 'info', 'Resultados estáveis', 'Nada mudou.', ARRAY[:o]::uuid[], 1)",
        uid,
        u=uid,
        r=run[0].id,  # type: ignore[attr-defined]
        o=uuid.uuid4(),
    )


async def _insights(api: Api, uid: uuid.UUID) -> int:
    rows = await api.admin_exec("SELECT count(*) AS n FROM insights", uid)
    return int(rows[0].n)  # type: ignore[attr-defined]


async def test_insights_sao_um_consentimento_separado_e_desligar_apaga_os_escritos(api: Api) -> None:
    email, h = await user(api)
    uid = await api.user_id(email)
    queue = FakeQueue()
    api.app.state.queue = queue
    other_email, _ = await user(api)
    other = await api.user_id(other_email)
    r = await api.http.post("/v1/me/consents", json={"type": "ai_insights", "version": VIN}, headers=h)
    body = r.json()
    assert r.status_code == 200 and state(body, "ai_insights")["active"] and not state(body, "ai_processing")["active"]
    await _insight(api, uid)
    await _insight(api, other)
    # Revogar a leitura não mexe nos insights.
    await api.http.post("/v1/me/consents", json={"type": "ai_processing", "version": VAI}, headers=h)
    await api.http.delete("/v1/me/consents/ai_processing", headers=h)
    assert await _insights(api, uid) == 1
    r = await api.http.delete("/v1/me/consents/ai_insights", headers=h)
    assert r.status_code == 200 and not state(r.json(), "ai_insights")["active"]
    assert await _insights(api, uid) == 0
    assert await _insights(api, other) == 1  # só os da própria pessoa
    audit = (await api.http.get("/v1/me/audit", headers=h)).json()["items"]
    assert f"ai_insights@{VIN}" in [e["detail"] for e in audit if e["action"] == "consent_revoked"]
    # Versão desatualizada é recusada como nos outros tipos.
    old = await api.http.post("/v1/me/consents", json={"type": "ai_insights", "version": "2020-01"}, headers=h)
    assert (old.status_code, old.json()["code"]) == (409, "consent_version_outdated")


async def test_revogar_saude_desliga_os_insights_e_apaga_os_escritos(api: Api) -> None:
    email, h = await user(api)
    uid = await api.user_id(email)
    await api.http.post("/v1/me/consents", json={"type": "ai_insights", "version": VIN}, headers=h)
    await _insight(api, uid)
    body = (await api.http.delete("/v1/me/consents/health_data", headers=h)).json()
    assert not state(body, "ai_insights")["active"] and await _insights(api, uid) == 0
    r = await api.http.post("/v1/me/consents", json={"type": "ai_insights", "version": VIN}, headers=h)
    assert (r.status_code, r.json()["requires"]) == (409, "health_data")


async def test_reaceitar_saude_depois_de_revogar(api: Api) -> None:
    email, h = await user(api)
    uid = await api.user_id(email)
    revoked = (await api.http.delete("/v1/me/consents/health_data", headers=h)).json()
    # A revogação agenda o fim da guarda na mesma data que a tela mostra (D7 da Fase 6).
    due = await api.admin_exec("SELECT due_at, purged_at FROM health_data_purges WHERE user_id = :u", uid, u=uid)
    assert len(due) == 1 and due[0].purged_at is None  # type: ignore[attr-defined]
    retained = datetime.fromisoformat(revoked["health_data_retained_until"])
    assert abs((due[0].due_at - retained).total_seconds()) < 5  # type: ignore[attr-defined]
    r = await api.http.post("/v1/me/consents", json={"type": "health_data", "version": V}, headers=h)
    body = r.json()
    assert state(body, "health_data")["active"] and body["health_data_retained_until"] is None
    assert len([x for x in body["history"] if x["type"] == "health_data"]) == 2
    # Aceitou de novo antes do prazo: o agendamento sai.
    assert await api.admin_exec("SELECT 1 FROM health_data_purges WHERE user_id = :u", uid, u=uid) == []
    # Revogar outra vez reagenda, mesmo depois de um apagamento anterior.
    await api.admin_exec(
        "INSERT INTO health_data_purges (user_id, due_at, purged_at) VALUES (:u, now(), now())", uid, u=uid
    )
    await api.http.delete("/v1/me/consents/health_data", headers=h)
    again = await api.admin_exec("SELECT purged_at FROM health_data_purges WHERE user_id = :u", uid, u=uid)
    assert again[0].purged_at is None  # type: ignore[attr-defined]


async def test_agendamento_do_fim_da_guarda_e_so_da_propria_pessoa(api: Api) -> None:
    """O papel da aplicação vê só a própria linha de `health_data_purges`."""
    email, h = await user(api)
    await api.http.delete("/v1/me/consents/health_data", headers=h)
    mine = await api.user_id(email)
    async with api.db.session(mine) as s:
        assert len((await s.execute(text("SELECT user_id FROM health_data_purges"))).all()) == 1
    async with api.db.session(uuid.uuid4()) as s:
        assert (await s.execute(text("SELECT user_id FROM health_data_purges"))).all() == []


async def test_versao_nova_pede_reaceite_e_o_reaceite_encerra_o_registro_antigo(api: Api) -> None:
    email, h = await user(api)
    uid = await api.user_id(email)
    await api.admin_exec("UPDATE consents SET version = '2025-01' WHERE type = 'health_data'", uid)
    st = state((await api.http.get("/v1/me/consents", headers=h)).json(), "health_data")
    assert st["active"] and st["needs_reaccept"] and st["version"] == "2025-01"
    body = (await api.http.post("/v1/me/consents", json={"type": "health_data", "version": V}, headers=h)).json()
    assert state(body, "health_data") | {"granted_at": None} == state(body, "health_data") | {
        "granted_at": None,
        "active": True,
        "version": V,
        "needs_reaccept": False,
    }
    old = [x for x in body["history"] if x["version"] == "2025-01"]
    assert len(old) == 1 and old[0]["revoked_at"] is not None


async def test_aceites_simultaneos_nao_duplicam(api: Api) -> None:
    import asyncio

    _, h = await user(api)
    rs = await asyncio.gather(
        *[api.http.post("/v1/me/consents", json={"type": "ai_processing", "version": VAI}, headers=h) for _ in range(5)]
    )
    assert {r.status_code for r in rs} == {200}
    body = (await api.http.get("/v1/me/consents", headers=h)).json()
    assert len([x for x in body["history"] if x["type"] == "ai_processing"]) == 1


# --- perfil ---


async def test_perfil_vazio_gravar_e_ler(api: Api) -> None:
    email, h = await user(api)
    empty = (await api.http.get("/v1/me/profile", headers=h)).json()
    assert empty == {
        "birth_date": ADULT_BIRTH,  # veio do cadastro
        "sex_at_birth": None,
        "height_cm": None,
        "weight_kg": None,
        "timezone": "America/Sao_Paulo",
    }
    r = await api.http.put("/v1/me/profile", json=PROFILE, headers=h)
    assert r.status_code == 200 and r.json() == PROFILE
    assert (await api.http.get("/v1/me/profile", headers=h)).json() == PROFILE
    # PUT substitui tudo: campo ausente fica vazio; a data de nascimento é obrigatória.
    r = await api.http.put("/v1/me/profile", json={"birth_date": ADULT_BIRTH, "height_cm": 170}, headers=h)
    assert r.json() == {**empty, "height_cm": 170}
    missing = await api.http.put("/v1/me/profile", json={"height_cm": 170}, headers=h)
    assert missing.status_code == 422 and missing.json()["errors"][0] == {"field": "birth_date", "code": "missing"}
    uid = await api.user_id(email)
    actions = [a.action for a in await api.admin_exec("SELECT action FROM audit_logs WHERE user_id = :u", uid, u=uid)]  # type: ignore[attr-defined]
    assert actions.count("profile_updated") == 2


async def test_data_de_nascimento_fica_cifrada_e_presa_ao_usuario(api: Api) -> None:
    email, h = await user(api)
    await api.http.put("/v1/me/profile", json=PROFILE, headers=h)
    uid = await api.user_id(email)
    row = (await api.admin_exec("SELECT birth_date_enc FROM profiles WHERE user_id = :u", uid, u=uid))[0]
    blob = bytes(row.birth_date_enc)  # type: ignore[attr-defined]
    assert b"1985" not in blob and b"03-14" not in blob
    # Copiada para o perfil de outra pessoa, não decifra: a API falha em vez de mostrar dado alheio.
    other_email, oh = await user(api)
    await api.http.put("/v1/me/profile", json={"birth_date": ADULT_BIRTH, "height_cm": 150}, headers=oh)
    other = await api.user_id(other_email)
    await api.admin_exec("UPDATE profiles SET birth_date_enc = :b WHERE user_id = :o", other, b=blob, o=other)
    assert (await api.http.get("/v1/me/profile", headers=oh)).status_code == 500


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("birth_date", (date.today() + timedelta(days=2)).isoformat(), "out_of_range"),
        ("birth_date", "1899-12-31", "out_of_range"),
        ("timezone", "Marte/Olympus", "invalid_timezone"),
        ("height_cm", 30, "greater_than_equal"),
        ("height_cm", 251, "less_than_equal"),
        ("weight_kg", "9.99", "greater_than_equal"),
        ("weight_kg", "60.123", "decimal_max_places"),
        ("sex_at_birth", "outro", "literal_error"),
        ("birth_date", "14/03/1985", "date_from_datetime_parsing"),
        ("birth_date", "1985-02-30", "date_from_datetime_parsing"),
    ],
)
async def test_perfil_valida_os_campos(api: Api, field: str, value: object, code: str) -> None:
    _, h = await user(api)
    r = await api.http.put("/v1/me/profile", json={**PROFILE, field: value}, headers=h)
    assert r.status_code == 422
    errors = r.json()["errors"]
    assert errors[0]["field"] == field
    assert errors[0]["code"].startswith(code.split("_")[0])
    assert f'"{value}"' not in r.text  # o valor enviado não volta


def _years_ago(years: int, days: int = 0) -> str:
    today = date.today()
    try:
        then = today.replace(year=today.year - years)
    except ValueError:  # 29/02 em ano comum
        then = today.replace(year=today.year - years, day=28)
    return (then + timedelta(days=days)).isoformat()


async def test_perfil_exige_maior_de_idade(api: Api) -> None:
    _, h = await user(api)
    tz = {"timezone": "America/Sao_Paulo"}
    young = await api.http.put(
        "/v1/me/profile", json={**PROFILE, **tz, "birth_date": _years_ago(18, days=2)}, headers=h
    )
    assert young.status_code == 422 and young.json()["errors"] == [{"field": "birth_date", "code": "underage"}]
    ok = await api.http.put("/v1/me/profile", json={**PROFILE, **tz, "birth_date": _years_ago(18, days=-2)}, headers=h)
    assert ok.status_code == 200


async def test_perfil_recusa_campos_extras(api: Api) -> None:
    _, h = await user(api)
    r = await api.http.put("/v1/me/profile", json={**PROFILE, "user_id": str(uuid.uuid4())}, headers=h)
    assert r.status_code == 422


async def test_um_usuario_nao_ve_o_perfil_do_outro(api: Api) -> None:
    _, ha = await user(api)
    _, hb = await user(api)
    await api.http.put("/v1/me/profile", json=PROFILE, headers=ha)
    assert (await api.http.get("/v1/me/profile", headers=hb)).json()["height_cm"] is None


# --- sessões ---


async def test_lista_as_sessoes_ativas_e_marca_a_atual(api: Api) -> None:
    email, h = await user(api)
    other = await api.login_ok(email)
    r = await api.http.get("/v1/me/sessions", headers=h)
    items = r.json()["sessions"]
    assert len(items) == 2 and [i["current"] for i in items].count(True) == 1
    assert all(i["device"] == "Chrome no Linux" for i in items)
    assert CHROME_LINUX not in r.text and "ip" not in r.text
    await api.http.post("/v1/auth/logout-all", headers=api.bearer(other))
    assert (await api.http.get("/v1/me/sessions", headers=h)).status_code == 401


async def test_encerrar_uma_sessao_derruba_so_ela(api: Api) -> None:
    email, h = await user(api)
    other_token = await api.login_ok(email)
    sessions = (await api.http.get("/v1/me/sessions", headers=h)).json()["sessions"]
    target = next(s for s in sessions if not s["current"])
    assert (await api.http.delete(f"/v1/me/sessions/{target['id']}", headers=h)).status_code == 204
    assert (await api.http.get("/v1/me", headers=api.bearer(other_token))).status_code == 401
    assert (await api.http.get("/v1/me", headers=h)).status_code == 200
    again = await api.http.delete(f"/v1/me/sessions/{target['id']}", headers=h)
    assert again.status_code == 404
    left = (await api.http.get("/v1/me/sessions", headers=h)).json()["sessions"]
    assert [x["id"] for x in left] == [next(s["id"] for s in sessions if s["current"])]
    audit = (await api.http.get("/v1/me/audit", headers=h)).json()["items"]
    assert any(e["action"] == "session_ended" for e in audit)


async def test_nao_encerra_sessao_de_outra_pessoa(api: Api) -> None:
    _, ha = await user(api)
    _, hb = await user(api)
    b_session = (await api.http.get("/v1/me/sessions", headers=hb)).json()["sessions"][0]["id"]
    assert (await api.http.delete(f"/v1/me/sessions/{b_session}", headers=ha)).status_code == 404
    assert (await api.http.get("/v1/me", headers=hb)).status_code == 200
    assert (await api.http.delete("/v1/me/sessions/nao-e-uuid", headers=ha)).status_code == 422


# --- auditoria ---


async def test_auditoria_pagina_do_mais_novo_ao_mais_antigo_sem_ip(api: Api) -> None:
    email, h = await user(api)
    for _ in range(3):
        await api.login_ok(email)
    first = (await api.http.get("/v1/me/audit?limit=2", headers=h)).json()
    assert len(first["items"]) == 2 and first["next_before"] == first["items"][-1]["id"]
    ids = [e["id"] for e in first["items"]]
    assert ids == sorted(ids, reverse=True)
    rest = (await api.http.get(f"/v1/me/audit?limit=100&before={first['next_before']}", headers=h)).json()
    all_actions = [e["action"] for e in first["items"] + rest["items"]]
    assert rest["next_before"] is None
    assert all_actions[-1] == "register" and all_actions.count("login") == 4
    assert "ip_hash" not in str(rest) and all(e["detail"] is None for e in rest["items"] if e["action"] == "login")
    assert (await api.http.get("/v1/me/audit?limit=0", headers=h)).status_code == 422
    assert (await api.http.get("/v1/me/audit?limit=101", headers=h)).status_code == 422


async def test_auditoria_nao_mostra_eventos_de_outro_usuario(api: Api) -> None:
    _, ha = await user(api)
    email_b, _ = await user(api)
    uid_b = await api.user_id(email_b)
    mine = (await api.http.get("/v1/me/audit?limit=100", headers=ha)).json()["items"]
    rows_b = await api.admin_exec("SELECT id FROM audit_logs WHERE user_id = :u", uid_b, u=uid_b)
    assert not {e["id"] for e in mine} & {r.id for r in rows_b}  # type: ignore[attr-defined]


async def test_eventos_de_conta_inexistente_nao_aparecem_para_ninguem(api: Api) -> None:
    _, h = await user(api)
    await api.login("ninguem-aqui@example.com")
    items = (await api.http.get("/v1/me/audit?limit=100", headers=h)).json()["items"]
    assert all(e["actor"] != "anonymous" for e in items)


async def test_me_mostra_e_muda_o_nome_de_exibicao(api: Api) -> None:
    _, h = await user(api)
    assert (await api.http.get("/v1/me", headers=h)).json()["display_name"] == "Marina"
    r = await api.http.patch("/v1/me", json={"display_name": "  Mari  "}, headers=h)
    assert r.status_code == 200 and r.json()["display_name"] == "Mari"
    assert (await api.http.patch("/v1/me", json={"display_name": ""}, headers=h)).status_code == 422
    assert (
        await api.http.patch("/v1/me", json={"email": "x@example.com", "display_name": "A"}, headers=h)
    ).status_code == 422
    assert (await api.http.patch("/v1/me", json={"display_name": "A"})).status_code == 401
    audit = (await api.http.get("/v1/me/audit", headers=h)).json()["items"]
    assert audit[0]["action"] == "display_name_changed"


# --- troca de senha com a sessão aberta ---

NEW_PHRASE = "outra-frase-bem-longa-e-unica-42"


async def test_trocar_a_senha_encerra_todas_as_sessoes_e_emite_uma_nova(api: Api) -> None:
    """ASVS 7.2.4 (decisão D8): nenhum token anterior à troca continua valendo, nem o desta sessão."""
    from conftest import PASSWORD

    email, h = await user(api)
    other = await api.login_ok(email)
    before = (await api.http.get("/v1/me", headers=h)).json()["password_changed_at"]
    api.http.cookies.clear()
    r = await api.http.post(
        "/v1/me/password", json={"current_password": PASSWORD, "new_password": NEW_PHRASE}, headers=h
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["status"], body["sessions_ended"], body["token_type"]) == ("password_changed", 1, "bearer")
    assert body["expires_in"] == api.settings.access_ttl_seconds
    cookie = r.headers["set-cookie"]
    assert api.settings.refresh_cookie_name in cookie and "HttpOnly" in cookie and "samesite=strict" in cookie.lower()

    fresh = api.bearer(body["access_token"])
    assert (await api.http.get("/v1/me", headers=h)).status_code == 401
    assert (await api.http.get("/v1/me", headers=api.bearer(other))).status_code == 401
    assert (await api.http.get("/v1/me", headers=fresh)).status_code == 200
    # O refresh novo (do cookie) renova a sessão nova.
    assert (await api.http.post("/v1/auth/refresh")).status_code == 200
    sessions = (await api.http.get("/v1/me/sessions", headers=fresh)).json()["sessions"]
    assert len(sessions) == 1 and sessions[0]["current"] is True

    assert (await api.login(email, PASSWORD)).status_code == 401
    assert (await api.login(email, NEW_PHRASE)).status_code == 200
    after = (await api.http.get("/v1/me", headers=fresh)).json()["password_changed_at"]
    assert after > before
    assert any("alterada" in str(m["Subject"]) for m in api.mailer.to(email))
    actions = [e["action"] for e in (await api.http.get("/v1/me/audit", headers=fresh)).json()["items"]]
    assert "password_changed" in actions


async def test_senha_atual_errada_e_recusada_e_trava_depois_de_5(api: Api) -> None:
    from conftest import PASSWORD

    _, h = await user(api)
    for _ in range(5):
        r = await api.http.post(
            "/v1/me/password", json={"current_password": "errada-errada", "new_password": NEW_PHRASE}, headers=h
        )
        assert (r.status_code, r.json()["code"]) == (400, "invalid_current_password")
    locked = await api.http.post(
        "/v1/me/password", json={"current_password": PASSWORD, "new_password": NEW_PHRASE}, headers=h
    )
    assert locked.status_code == 429 and locked.json()["code"] == "reauth_locked"


async def test_senha_nova_passa_pela_politica(api: Api) -> None:
    from conftest import PASSWORD

    _, h = await user(api)
    r = await api.http.post("/v1/me/password", json={"current_password": PASSWORD, "new_password": "curta"}, headers=h)
    assert r.status_code == 422 and r.json()["errors"][0] == {"field": "new_password", "code": "password_too_short"}
    assert "curta" not in r.text
    assert (await api.http.post("/v1/me/password", json={"new_password": NEW_PHRASE})).status_code == 401


async def test_redefinir_pelo_email_tambem_marca_a_data_da_troca(api: Api) -> None:
    from conftest import plain_body

    email, h = await user(api)
    before = (await api.http.get("/v1/me", headers=h)).json()["password_changed_at"]
    await api.post("/v1/auth/password/forgot", email=email)
    mail = [m for m in api.mailer.to(email) if "Redefina" in str(m["Subject"])][-1]
    token = plain_body(mail).split("#token=", 1)[1].split()[0]
    assert (await api.post("/v1/auth/password/reset", token=token, password=NEW_PHRASE)).status_code == 200
    h2 = api.bearer((await api.login(email, NEW_PHRASE)).json()["access_token"])
    assert (await api.http.get("/v1/me", headers=h2)).json()["password_changed_at"] > before


# --- sair dos outros dispositivos ---


async def test_sair_dos_outros_dispositivos_mantem_este(api: Api) -> None:
    email, h = await user(api)
    others = [await api.login_ok(email) for _ in range(2)]
    r = await api.http.delete("/v1/me/sessions", headers=h)
    assert r.status_code == 200 and r.json() == {"sessions_ended": 2}
    assert (await api.http.get("/v1/me", headers=h)).status_code == 200
    for t in others:
        assert (await api.http.get("/v1/me", headers=api.bearer(t))).status_code == 401
    assert len((await api.http.get("/v1/me/sessions", headers=h)).json()["sessions"]) == 1


# --- datas e contagem em /me ---


async def test_me_traz_datas_e_codigos_restantes(api: Api) -> None:
    from test_mfa import activate_user

    _, h = await user(api)
    me = (await api.http.get("/v1/me", headers=h)).json()
    assert me["email_verified_at"] and me["password_changed_at"]
    assert me["mfa_enabled_at"] is None and me["mfa_recovery_codes_left"] is None
    u = await activate_user(api)
    me = (await api.http.get("/v1/me", headers=api.bearer(u.token))).json()
    assert me["mfa_enabled"] and me["mfa_enabled_at"] and me["mfa_recovery_codes_left"] == 10
    assert (await u.verify(await u.start_login(), recovery_code=u.recovery[0])).status_code == 200
    me = (await api.http.get("/v1/me", headers=api.bearer(u.token))).json()
    assert me["mfa_recovery_codes_left"] == 9


async def test_auditoria_mostra_o_aparelho_nos_logins(api: Api) -> None:
    _, h = await user(api)
    items = (await api.http.get("/v1/me/audit", headers=h)).json()["items"]
    login = next(e for e in items if e["action"] == "login")
    assert login["device"] == "Chrome no Linux"
    assert all(e["device"] is None for e in items if e["action"] != "login")
