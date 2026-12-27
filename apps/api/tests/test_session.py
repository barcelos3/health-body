"""Renovação (refresh rotativo com detecção de reuso), logout e validação do token de acesso."""

import asyncio
import time
import uuid

import jwt
import pytest
from conftest import CSRF, Api
from sqlalchemy import text

pytestmark = pytest.mark.db


async def login(api: Api) -> tuple[str, str, str]:
    """(e-mail, token de acesso, cookie de refresh) de uma sessão nova."""
    email = await api.make_user()
    r = await api.login(email)
    assert r.status_code == 200
    return email, r.json()["access_token"], r.cookies["hb_refresh"]


async def refresh_with(api: Api, cookie: str | None, **headers: str):  # type: ignore[no-untyped-def]
    """Refresh com um cookie escolhido (sem usar o jar do cliente)."""
    api.http.cookies.clear()
    h = {"Cookie": f"hb_refresh={cookie}"} if cookie is not None else {}
    return await api.http.post("/v1/auth/refresh", headers={**h, **headers})


async def me_status(api: Api, token: str) -> int:
    return (await api.http.get("/v1/me", headers=api.bearer(token))).status_code


async def test_refresh_troca_o_cookie_e_o_antigo_deixa_de_valer(api: Api) -> None:
    _, token, old = await login(api)
    r = await refresh_with(api, old)
    assert r.status_code == 200
    new_cookie = r.cookies["hb_refresh"]
    assert new_cookie != old
    assert r.json()["token_type"] == "bearer"
    assert r.json()["access_token"] != token
    assert await me_status(api, r.json()["access_token"]) == 200
    assert r.headers["cache-control"] == "no-store"


async def test_reusar_um_refresh_ja_usado_derruba_a_sessao_inteira(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(refresh_reuse_grace_seconds=0)
    email, token, old = await login(api)
    newer = (await refresh_with(api, old)).cookies["hb_refresh"]

    replay = await refresh_with(api, old)  # quem roubou o cookie antigo tenta usá-lo
    assert replay.status_code == 401
    assert replay.json()["code"] == "session_expired"
    assert 'hb_refresh=""' in replay.headers["set-cookie"] or "max-age=0" in replay.headers["set-cookie"].lower()

    # A sessão toda foi revogada: o refresh novo e o token de acesso param de funcionar na hora.
    assert (await refresh_with(api, newer)).status_code == 401
    assert await me_status(api, token) == 401
    uid = await api.user_id(email)
    async with api.db.session(uid) as s:
        row = (await s.execute(text("SELECT revoked_reason FROM sessions"))).one()
        events = [r.action for r in (await s.execute(text("SELECT action FROM audit_logs"))).all()]
    assert row.revoked_reason == "refresh_reuse"
    assert "refresh_reuse_detected" in events


async def test_refresh_simultaneo_de_duas_abas_nao_e_tratado_como_roubo(api: Api) -> None:
    _, _, cookie = await login(api)
    a, b = await asyncio.gather(refresh_with(api, cookie), refresh_with(api, cookie))
    assert sorted([a.status_code, b.status_code]) == [200, 401]
    winner = a if a.status_code == 200 else b
    # Dentro da tolerância o perdedor só é recusado: o cookie novo do vencedor continua valendo.
    assert (await refresh_with(api, winner.cookies["hb_refresh"])).status_code == 200


@pytest.mark.parametrize("bad", [None, "", "x", "nao-e-uuid.segredo", f"{uuid.uuid4()}.segredo-qualquer", "a" * 500])
async def test_refresh_sem_cookie_valido_recebe_sempre_a_mesma_resposta(api: Api, bad: str | None) -> None:
    baseline = await refresh_with(api, None)
    r = await refresh_with(api, bad)
    assert r.status_code == 401
    assert r.content == baseline.content


async def test_refresh_do_cookie_de_outro_usuario_com_o_id_trocado_falha(api: Api) -> None:
    _, _, cookie_a = await login(api)
    _, _, cookie_b = await login(api)
    forged = f"{cookie_b.split('.')[0]}.{cookie_a.split('.', 1)[1]}"
    assert (await refresh_with(api, forged)).status_code == 401
    assert (await refresh_with(api, cookie_a)).status_code == 200  # o legítimo segue funcionando


async def test_refresh_expirado_e_sessao_vencida_sao_recusados(api: Api) -> None:
    email, _, cookie = await login(api)
    uid = await api.user_id(email)
    await api.admin_exec("UPDATE refresh_tokens SET expires_at = now() - interval '1 second'", uid)
    assert (await refresh_with(api, cookie)).status_code == 401

    email2, _, cookie2 = await login(api)
    uid2 = await api.user_id(email2)
    await api.admin_exec("UPDATE sessions SET expires_at = now() - interval '1 second'", uid2)
    assert (await refresh_with(api, cookie2)).status_code == 401  # teto absoluto da sessão


async def test_o_refresh_novo_nunca_passa_do_teto_da_sessao(api: Api) -> None:
    email, _, cookie = await login(api)
    uid = await api.user_id(email)
    await api.admin_exec("UPDATE sessions SET expires_at = now() + interval '2 days'", uid)
    assert (await refresh_with(api, cookie)).status_code == 200
    rows = await api.admin_exec(
        "SELECT r.expires_at <= s.expires_at AS ok FROM refresh_tokens r JOIN sessions s ON s.id = r.session_id "
        "WHERE r.used_at IS NULL",
        uid,
    )
    assert [r.ok for r in rows] == [True]  # type: ignore[attr-defined]


async def test_conta_bloqueada_perde_a_sessao_no_proximo_refresh(api: Api) -> None:
    email, token, cookie = await login(api)
    uid = await api.user_id(email)
    await api.admin_exec("UPDATE users SET status = 'blocked' WHERE id = :u", uid, u=uid)
    assert (await refresh_with(api, cookie)).status_code == 401
    assert await me_status(api, token) == 401


async def test_refresh_e_logout_exigem_o_cabecalho_anti_csrf(api: Api) -> None:
    _, _, cookie = await login(api)
    no_header = {"X-Requested-With": ""}
    assert (await refresh_with(api, cookie, **no_header)).status_code == 403
    assert (await refresh_with(api, cookie, Origin="https://evil.example")).status_code == 403
    api.http.cookies.clear()
    r = await api.http.post("/v1/auth/logout", headers={"Cookie": f"hb_refresh={cookie}", **no_header})
    assert r.status_code == 403
    assert (await refresh_with(api, cookie)).status_code == 200  # nada disso gastou ou revogou o cookie


async def test_logout_revoga_a_sessao_na_hora_e_apaga_o_cookie(api: Api) -> None:
    _, token, cookie = await login(api)
    assert await me_status(api, token) == 200
    api.http.cookies.clear()
    r = await api.http.post("/v1/auth/logout", headers={"Cookie": f"hb_refresh={cookie}"})
    assert r.status_code == 204
    assert "hb_refresh" in r.headers["set-cookie"]
    assert await me_status(api, token) == 401  # o token de acesso não espera expirar
    assert (await refresh_with(api, cookie)).status_code == 401


async def test_logout_e_idempotente_e_nao_revela_nada(api: Api) -> None:
    for cookie in (None, "lixo", f"{uuid.uuid4()}.segredo"):
        api.http.cookies.clear()
        h = {"Cookie": f"hb_refresh={cookie}"} if cookie else {}
        assert (await api.http.post("/v1/auth/logout", headers=h)).status_code == 204


async def test_logout_so_encerra_a_propria_sessao(api: Api) -> None:
    email = await api.make_user()
    first = await api.login(email)
    second = await api.login(email)
    api.http.cookies.clear()
    await api.http.post("/v1/auth/logout", headers={"Cookie": f"hb_refresh={first.cookies['hb_refresh']}"})
    assert await me_status(api, first.json()["access_token"]) == 401
    assert await me_status(api, second.json()["access_token"]) == 200


async def test_logout_all_encerra_todas_as_sessoes_do_usuario_e_so_dele(api: Api) -> None:
    email = await api.make_user()
    other = await api.make_user()
    a = await api.login(email)
    b = await api.login(email)
    o = await api.login(other)
    r = await api.http.post("/v1/auth/logout-all", headers=api.bearer(a.json()["access_token"]))
    assert r.status_code == 204
    assert await me_status(api, a.json()["access_token"]) == 401
    assert await me_status(api, b.json()["access_token"]) == 401
    assert (await refresh_with(api, b.cookies["hb_refresh"])).status_code == 401
    assert await me_status(api, o.json()["access_token"]) == 200  # a conta de outra pessoa não é tocada


async def test_logout_all_exige_login(api: Api) -> None:
    assert (await api.http.post("/v1/auth/logout-all")).status_code == 401


async def test_me_sem_token_ou_com_token_ruim_e_401_com_www_authenticate(api: Api) -> None:
    email = await api.make_user()
    good = await api.login_ok(email)
    for header in (None, "Bearer", "Bearer x.y.z", "Basic abc", f"Bearer {good}x", f"Token {good}"):
        r = await api.http.get("/v1/me", headers={"Authorization": header} if header else {})
        assert r.status_code == 401, header
        assert r.headers["www-authenticate"] == "Bearer"
    assert await me_status(api, good) == 200


async def _forge(api: Api, email: str, **over: object) -> str:
    uid = await api.user_id(email)
    async with api.db.session(uid) as s:
        sid = (await s.execute(text("SELECT id FROM sessions LIMIT 1"))).scalar_one()
    now = int(time.time())
    payload: dict[str, object] = {
        "iss": "health-body", "iat": now, "exp": now + 300, "sub": str(uid), "sid": str(sid), "typ": "access",
    }  # fmt: skip
    payload.update(over)
    key = api.settings.jwt_secret.get_secret_value()  # type: ignore[union-attr]
    return jwt.encode(payload, key, algorithm="HS256")


async def test_token_de_acesso_forjado_ou_vencido_e_recusado(api: Api) -> None:
    email = await api.make_user()
    await api.login_ok(email)
    assert await me_status(api, await _forge(api, email)) == 200  # o molde está certo
    assert await me_status(api, await _forge(api, email, exp=int(time.time()) - 60)) == 401
    assert await me_status(api, await _forge(api, email, iss="outro")) == 401
    assert await me_status(api, await _forge(api, email, typ="mfa")) == 401
    assert await me_status(api, await _forge(api, email, sid=str(uuid.uuid4()))) == 401
    assert await me_status(api, await _forge(api, email, sub=str(uuid.uuid4()))) == 401
    wrong_key = jwt.encode(
        {
            "iss": "health-body",
            "iat": 1,
            "exp": 9999999999,
            "sub": str(uuid.uuid4()),
            "sid": str(uuid.uuid4()),
            "typ": "access",
        },
        "uma-chave-que-nao-e-a-do-servidor-0123456789",
        algorithm="HS256",
    )
    assert await me_status(api, wrong_key) == 401


async def test_token_com_sessao_de_outro_usuario_nao_abre_nada(api: Api) -> None:
    a, b = await api.make_user(), await api.make_user()
    await api.login_ok(a)
    await api.login_ok(b)
    uid_b = await api.user_id(b)
    async with api.db.session(uid_b) as s:
        sid_b = (await s.execute(text("SELECT id FROM sessions LIMIT 1"))).scalar_one()
    # Token do A apontando para a sessão do B: a RLS esconde a sessão do B, então a checagem falha.
    assert await me_status(api, await _forge(api, a, sid=str(sid_b))) == 401


async def test_cabecalhos_anti_csrf_padrao_do_cliente_de_teste_estao_presentes(api: Api) -> None:
    assert api.http.headers["x-requested-with"] == CSRF["X-Requested-With"]


async def test_conta_bloqueada_perde_as_sessoes_abertas_na_hora(api: Api) -> None:
    email, token, _ = await login(api)
    assert await me_status(api, token) == 200
    uid = await api.user_id(email)
    await api.admin_exec("UPDATE users SET status = 'blocked' WHERE id = :u", uid, u=uid)
    assert await me_status(api, token) == 401
