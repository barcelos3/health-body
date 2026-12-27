import asyncio

import pytest
from conftest import CHROME_LINUX, PASSWORD, Api
from sqlalchemy import text

pytestmark = pytest.mark.db


def refresh_cookie(response) -> str | None:  # type: ignore[no-untyped-def]
    return response.cookies.get("hb_refresh")


async def test_login_cria_sessao_e_devolve_token_e_cookie(api: Api) -> None:
    email = await api.make_user()
    r = await api.login(email)

    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "authenticated"
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 600
    assert r.headers["cache-control"] == "no-store"

    cookie = next(h for h in r.headers.get_list("set-cookie") if h.startswith("hb_refresh="))
    lowered = cookie.lower()
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=strict" in lowered
    assert "path=/v1/auth" in lowered
    assert "max-age=1209600" in lowered
    assert body["access_token"] not in cookie  # o refresh é outro segredo, opaco

    uid = await api.user_id(email)
    async with api.db.session(uid) as s:
        sess = (await s.execute(text("SELECT device_label, ip_hash, revoked_at, expires_at FROM sessions"))).one()
        refresh = (await s.execute(text("SELECT token_hash, used_at FROM refresh_tokens"))).one()
        events = [row.action for row in (await s.execute(text("SELECT action FROM audit_logs ORDER BY id"))).all()]
    assert sess.device_label == "Chrome no Linux"  # o User-Agent inteiro não é guardado
    assert sess.ip_hash is not None
    assert sess.revoked_at is None
    assert refresh.used_at is None
    assert refresh_cookie(r) not in {bytes(refresh.token_hash).hex(), ""}  # só o hash fica no banco
    assert events[-1] == "login"


async def test_me_com_o_token_devolve_so_a_propria_conta(api: Api) -> None:
    a, b = await api.make_user(), await api.make_user()
    token_a = await api.login_ok(a)
    token_b = await api.login_ok(b)
    me_a = (await api.http.get("/v1/me", headers=api.bearer(token_a))).json()
    me_b = (await api.http.get("/v1/me", headers=api.bearer(token_b))).json()
    assert (me_a["email"], me_a["email_verified"], me_a["mfa_enabled"]) == (a, True, False)
    assert me_b["email"] == b
    assert me_a["id"] != me_b["id"]


async def test_credenciais_erradas_recebem_a_mesma_resposta_exista_a_conta_ou_nao(api: Api) -> None:
    email = await api.make_user()
    wrong_pw = await api.login(email, "senha-errada-qualquer-123")
    unknown = await api.login("ninguem@example.com", "senha-errada-qualquer-123")
    assert wrong_pw.status_code == unknown.status_code == 401
    assert wrong_pw.content == unknown.content
    assert wrong_pw.json()["code"] == "invalid_credentials"
    assert "set-cookie" not in wrong_pw.headers
    assert "set-cookie" not in unknown.headers


async def test_conta_bloqueada_recebe_a_resposta_de_senha_errada_mesmo_com_a_senha_certa(api: Api) -> None:
    email = await api.make_user()
    uid = await api.user_id(email)
    await api.admin_exec("UPDATE users SET status = 'blocked' WHERE id = :u", uid, u=uid)
    r = await api.login(email)
    assert r.status_code == 401
    assert r.json()["code"] == "invalid_credentials"


async def test_email_nao_verificado_so_e_revelado_a_quem_acertou_a_senha(api: Api) -> None:
    email = await api.make_user(verified=False)
    right = await api.login(email)
    wrong = await api.login(email, "senha-errada-qualquer-123")
    assert right.status_code == 403
    assert right.json()["code"] == "email_not_verified"
    assert "set-cookie" not in right.headers
    assert wrong.status_code == 401  # quem não sabe a senha não descobre nada sobre a conta


async def test_login_exige_o_cabecalho_anti_csrf_e_a_origem_certa(api: Api) -> None:
    email = await api.make_user()
    body = {"email": email, "password": PASSWORD}
    no_header = await api.http.post("/v1/auth/login", json=body, headers={"X-Requested-With": ""})
    bad_origin = await api.http.post("/v1/auth/login", json=body, headers={"Origin": "https://evil.example"})
    good_origin = await api.http.post("/v1/auth/login", json=body, headers={"Origin": "https://app.exemplo.test"})
    assert no_header.status_code == 403
    assert bad_origin.status_code == 403
    assert good_origin.status_code == 200


async def test_login_com_mfa_ativo_pede_o_segundo_fator_e_nao_cria_sessao(api: Api) -> None:
    email = await api.make_user()
    uid = await api.user_id(email)
    await api.admin_exec("UPDATE users SET mfa_enabled_at = now() WHERE id = :u", uid, u=uid)

    r = await api.login(email)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "mfa_required"
    assert body["access_token"] is None
    assert "set-cookie" not in r.headers
    async with api.db.session(uid) as s:
        assert (await s.execute(text("SELECT count(*) FROM sessions"))).scalar_one() == 0
    # O desafio do MFA não serve como token de acesso.
    me = await api.http.get("/v1/me", headers=api.bearer(body["mfa_token"]))
    assert me.status_code == 401


async def test_senha_com_custo_antigo_e_refeita_no_login(api: Api) -> None:
    from health_body_api.config import Settings
    from health_body_api.security.passwords import PasswordService

    email = await api.make_user()
    uid = await api.user_id(email)
    weak = await PasswordService(Settings(_env_file=None, argon2_memory_kib=8, argon2_time_cost=1)).hash(PASSWORD)
    await api.admin_exec("UPDATE users SET password_hash = :h WHERE id = :u", uid, h=weak, u=uid)

    assert (await api.login(email)).status_code == 200
    async with api.db.session() as s:
        current = (await s.execute(text("SELECT password_hash FROM auth_lookup_user(:e)"), {"e": email})).scalar_one()
    assert current != weak
    assert not api.http._transport.app.state.passwords.needs_rehash(current)  # type: ignore[attr-defined]
    assert (await api.login(email)).status_code == 200  # e a senha continua funcionando


async def test_logins_simultaneos_criam_uma_sessao_cada(api: Api) -> None:
    email = await api.make_user()
    results = await asyncio.gather(*[api.login(email) for _ in range(3)])
    assert all(r.status_code == 200 for r in results)
    uid = await api.user_id(email)
    async with api.db.session(uid) as s:
        assert (await s.execute(text("SELECT count(*) FROM sessions"))).scalar_one() == 3


async def test_o_corpo_do_login_nao_aceita_campos_extras_nem_senha_vazia(api: Api) -> None:
    for body in (
        {"email": "a@example.com", "password": ""},
        {"email": "a@example.com", "password": "x", "admin": True},
    ):
        assert (await api.http.post("/v1/auth/login", json=body)).status_code == 422


async def test_user_agent_nao_aparece_em_nenhum_lugar_do_banco(api: Api) -> None:
    email = await api.make_user()
    await api.login(email)
    uid = await api.user_id(email)
    async with api.db.session(uid) as s:
        dump = str((await s.execute(text("SELECT * FROM sessions"))).all())
    assert CHROME_LINUX not in dump
    assert "AppleWebKit" not in dump


async def test_login_sem_mfa_nao_expoe_o_e_mail_no_corpo(api: Api) -> None:
    email = await api.make_user()
    r = await api.login(email)
    assert email not in r.text
    assert PASSWORD not in r.text
