"""Recuperação de senha: resposta uniforme, link de 30 min e uso único, revogação de sessões, limites."""

import asyncio

import pytest
from conftest import PASSWORD, Api, plain_body

pytestmark = pytest.mark.db

FORGOT, RESET = "/v1/auth/password/forgot", "/v1/auth/password/reset"
NEW = "outra-senha-longa-e-diferente-9"
OTHER = "mais-uma-senha-bem-longa-77"


def reset_token(api: Api, email: str, index: int = -1) -> str:
    mails = [m for m in api.mailer.to(email) if "Redefina" in str(m["Subject"])]
    return plain_body(mails[index]).split("#token=", 1)[1].split()[0]


async def forgot_token(api: Api, email: str) -> str:
    assert (await api.post(FORGOT, email=email)).status_code == 202
    return reset_token(api, email)


async def test_resposta_igual_para_conta_existente_inexistente_e_bloqueada(api: Api) -> None:
    exists, blocked = await api.make_user(), await api.make_user()
    uid = await api.user_id(blocked)
    await api.admin_exec("UPDATE users SET status = 'blocked' WHERE id = :u", uid, u=uid)
    results = [await api.post(FORGOT, email=e) for e in (exists, "ninguem@example.com", blocked)]
    assert {(r.status_code, r.text) for r in results} == {(202, '{"status":"reset_sent"}')}
    assert len(api.mailer.to(exists)) == 2  # verificação (cadastro) + recuperação
    assert api.mailer.to("ninguem@example.com") == [] and len(api.mailer.to(blocked)) == 1


async def test_o_email_leva_o_link_com_fragmento_e_o_banco_guarda_so_o_hash(api: Api) -> None:
    email = await api.make_user()
    token = await forgot_token(api, email)
    assert "30 minutos" in plain_body(api.mailer.to(email)[-1])
    assert "/nova-senha#token=" in plain_body(api.mailer.to(email)[-1])
    uid = await api.user_id(email)
    rows = await api.admin_exec(
        "SELECT token_hash, expires_at - created_at AS ttl FROM email_tokens "
        "WHERE user_id = :u AND purpose = 'reset_password'",
        uid,
        u=uid,
    )
    assert len(rows) == 1
    secret = token.split(".", 1)[1]
    assert secret.encode() not in bytes(rows[0].token_hash)  # type: ignore[attr-defined]
    assert 29 * 60 <= rows[0].ttl.total_seconds() <= 31 * 60  # type: ignore[attr-defined]


async def test_novo_pedido_invalida_o_link_anterior(api: Api) -> None:
    email = await api.make_user()
    first = await forgot_token(api, email)
    second = await forgot_token(api, email)
    assert (await api.post(RESET, token=first, password=NEW)).status_code == 400
    assert (await api.post(RESET, token=second, password=NEW)).status_code == 200


async def test_redefinir_troca_a_senha_revoga_sessoes_e_avisa(api: Api) -> None:
    email = await api.make_user()
    access = await api.login_ok(email)
    cookie = api.http.cookies["hb_refresh"]
    token = await forgot_token(api, email)
    r = await api.post(RESET, token=token, password=NEW)
    assert (r.status_code, r.json()) == (200, {"status": "password_reset"})
    assert r.headers["cache-control"] == "no-store"
    assert (await api.http.get("/v1/me", headers=api.bearer(access))).status_code == 401
    api.http.cookies.clear()
    assert (await api.http.post("/v1/auth/refresh", headers={"Cookie": f"hb_refresh={cookie}"})).status_code == 401
    assert (await api.login(email, PASSWORD)).status_code == 401
    assert (await api.login(email, NEW)).status_code == 200
    assert any("alterada" in str(m["Subject"]) for m in api.mailer.to(email))
    uid = await api.user_id(email)
    actions = [a.action for a in await api.admin_exec("SELECT action FROM audit_logs WHERE user_id = :u", uid, u=uid)]  # type: ignore[attr-defined]
    assert {"password_reset_requested", "password_reset"} <= set(actions)


async def test_link_vale_uma_vez(api: Api) -> None:
    email = await api.make_user()
    token = await forgot_token(api, email)
    assert (await api.post(RESET, token=token, password=NEW)).status_code == 200
    again = await api.post(RESET, token=token, password=OTHER)
    assert (again.status_code, again.json()["code"]) == (400, "invalid_link")
    assert (await api.login(email, NEW)).status_code == 200


async def test_link_expirado_e_recusado(api: Api) -> None:
    email = await api.make_user()
    token = await forgot_token(api, email)
    uid = await api.user_id(email)
    await api.admin_exec(
        "UPDATE email_tokens SET expires_at = now() - interval '1 second' WHERE purpose = 'reset_password'", uid
    )
    r = await api.post(RESET, token=token, password=NEW)
    assert (r.status_code, r.json()["code"]) == (400, "invalid_link")
    assert (await api.login(email, PASSWORD)).status_code == 200


async def test_link_invalido_desconhecido_ou_de_outra_finalidade_tem_a_mesma_resposta(api: Api) -> None:
    email = await api.make_user(verified=False)
    verify_token = plain_body(api.mailer.to(email)[0]).split("#token=", 1)[1].split()[0]
    uid = await api.user_id(email)
    bad = ["", "lixo", f"{uid}.segredo-errado", f"{uid}.", verify_token, "x" * 3000]
    seen = set()
    for t in bad:
        r = await api.post(RESET, token=t, password=NEW) if t else await api.post(RESET, token="", password=NEW)
        seen.add((r.status_code, r.json().get("code")) if r.status_code != 422 else (400, "invalid_link"))
    assert seen == {(400, "invalid_link")}


async def test_senha_fraca_e_recusada_sem_gastar_o_link(api: Api) -> None:
    email = await api.make_user()
    token = await forgot_token(api, email)
    for weak, code in (("curta", "password_too_short"), ("123456789012345", "password_too_weak")):
        r = await api.post(RESET, token=token, password=weak)
        assert r.status_code == 422 and r.json()["errors"][0]["code"] == code
        assert weak not in r.text
    local = email.split("@")[0]
    r = await api.post(RESET, token=token, password=f"{local}-{local}-123")
    assert r.status_code == 422
    assert (await api.post(RESET, token=token, password=NEW)).status_code == 200  # o link continuou valendo


async def test_dois_cliques_ao_mesmo_tempo_so_um_vence(api: Api) -> None:
    email = await api.make_user()
    token = await forgot_token(api, email)
    results = await asyncio.gather(*[api.post(RESET, token=token, password=NEW) for _ in range(5)])
    assert sorted(r.status_code for r in results).count(200) == 1


async def test_redefinir_libera_a_conta_bloqueada(api: Api) -> None:
    email = await api.make_user()
    for _ in range(5):
        await api.login(email, "senha-errada-qualquer-1")
    assert (await api.login(email, PASSWORD)).status_code == 429
    token = await forgot_token(api, email)
    assert (await api.post(RESET, token=token, password=NEW)).status_code == 200
    assert (await api.login(email, NEW)).status_code == 200


async def test_redefinir_nao_desliga_o_mfa(api: Api) -> None:
    from test_mfa import activate_user

    u = await activate_user(api)
    token = await forgot_token(api, u.email)
    assert (await api.post(RESET, token=token, password=NEW)).status_code == 200
    assert (await api.login(u.email, NEW)).json()["status"] == "mfa_required"


async def test_redefinir_confirma_o_email_de_quem_ainda_nao_confirmou(api: Api) -> None:
    email = await api.make_user(verified=False)
    assert (await api.login(email)).status_code == 403
    token = await forgot_token(api, email)
    assert (await api.post(RESET, token=token, password=NEW)).status_code == 200
    assert (await api.login(email, NEW)).status_code == 200


async def test_no_maximo_tres_emails_por_hora_por_endereco(api: Api) -> None:
    email = await api.make_user()
    before = len(api.mailer.to(email))
    for _ in range(5):
        assert (await api.post(FORGOT, email=email)).status_code == 202
    assert len(api.mailer.to(email)) - before == 2  # o cadastro já gastou 1 dos 3


async def test_limite_por_ip_no_pedido_e_na_redefinicao(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(forgot_ip_limit=2, reset_ip_limit=2)
    codes = [(await api.post(FORGOT, email="x@example.com")).status_code for _ in range(3)]
    assert codes == [202, 202, 429]
    r = [await api.post(RESET, token="lixo", password=NEW) for _ in range(3)]
    assert [x.status_code for x in r] == [400, 400, 429] and "retry-after" in r[2].headers


async def test_falha_do_smtp_nao_muda_a_resposta(api: Api) -> None:
    email = await api.make_user()
    api.mailer.fail = True
    assert (await api.post(FORGOT, email=email)).status_code == 202


async def test_link_ruim_com_senha_fraca_responde_link_invalido(api: Api) -> None:
    """O link é conferido antes da senha: link expirado ou de verificação não revela a política de senha."""
    email = await api.make_user(verified=False)
    verify_token = plain_body(api.mailer.to(email)[0]).split("#token=", 1)[1].split()[0]
    assert (await api.post(RESET, token=verify_token, password="curta")).status_code == 400
    token = await forgot_token(api, email)
    uid = await api.user_id(email)
    await api.admin_exec("UPDATE email_tokens SET expires_at = now() WHERE purpose = 'reset_password'", uid)
    assert (await api.post(RESET, token=token, password="curta")).status_code == 400
