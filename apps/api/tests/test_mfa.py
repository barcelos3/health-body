"""MFA TOTP: ativação, login em duas etapas, anti-reuso, códigos de recuperação, limites e desativação."""

import time
import uuid

import pyotp
import pytest
from conftest import PASSWORD, Api

from health_body_api.security import totp
from health_body_api.security.crypto import ColumnCipher, CryptoError, parse_key

pytestmark = pytest.mark.db

ENROLL, ACTIVATE, VERIFY, CODES = (
    "/v1/auth/mfa/enroll",
    "/v1/auth/mfa/activate",
    "/v1/auth/mfa/verify",
    "/v1/auth/mfa/recovery-codes",
)


class _Clock:
    """Relógio do TOTP controlado pelo teste: cada código novo avança 30 s, sem esperar."""

    def __init__(self) -> None:
        self.now = time.time()

    def time(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(totp, "time", fake)
    return fake


def code_at(secret: str, step: int) -> str:
    return pyotp.TOTP(secret).at(step * totp.PERIOD)


def now_step() -> int:
    return totp.current_step()


class Mfa:
    """Usuário com MFA ativo: guarda o segredo e os códigos de recuperação."""

    def __init__(self, api: Api, email: str, token: str, secret: str, recovery: list[str], step: int) -> None:
        self.api, self.email, self.token, self.secret, self.recovery, self.last_step = (
            api,
            email,
            token,
            secret,
            recovery,
            step,
        )

    def next_code(self) -> str:
        """Código de um passo ainda não usado: avança o relógio do teste em um passo."""
        clock = totp.time
        clock.now += totp.PERIOD  # type: ignore[attr-defined]
        self.last_step = now_step()
        return code_at(self.secret, self.last_step)

    async def start_login(self) -> str:
        r = await self.api.login(self.email)
        assert r.status_code == 200 and r.json()["status"] == "mfa_required", r.text
        return str(r.json()["mfa_token"])

    async def verify(self, mfa_token: str, **factor: str):  # type: ignore[no-untyped-def]
        self.api.http.cookies.clear()
        return await self.api.post(VERIFY, mfa_token=mfa_token, **factor)


async def enroll(api: Api, token: str):  # type: ignore[no-untyped-def]
    return await api.http.post(ENROLL, headers=api.bearer(token))


async def activate_user(api: Api) -> Mfa:
    email = await api.make_user()
    token = await api.login_ok(email)
    r = await enroll(api, token)
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    step = now_step()
    a = await api.http.post(
        ACTIVATE, json={"code": code_at(secret, step), "password": PASSWORD}, headers=api.bearer(token)
    )
    assert a.status_code == 200, a.text
    return Mfa(api, email, token, secret, a.json()["recovery_codes"], step)


async def test_ativacao_devolve_segredo_uri_e_dez_codigos_de_recuperacao(api: Api) -> None:
    email = await api.make_user()
    token = await api.login_ok(email)
    r = await enroll(api, token)
    assert r.status_code == 200
    body = r.json()
    assert body["otpauth_uri"].startswith("otpauth://totp/")
    assert body["secret"] in body["otpauth_uri"]
    assert "issuer=Health+Body" in body["otpauth_uri"] or "issuer=Health%20Body" in body["otpauth_uri"]
    assert r.headers["cache-control"] == "no-store"
    # Ainda não está ativo: o login continua direto.
    assert (await api.login(email)).json()["status"] == "authenticated"
    a = await api.http.post(
        ACTIVATE, json={"code": code_at(body["secret"], now_step()), "password": PASSWORD}, headers=api.bearer(token)
    )
    assert a.status_code == 200
    codes = a.json()["recovery_codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    assert (await api.login(email)).json()["status"] == "mfa_required"
    me = await api.http.get("/v1/me", headers=api.bearer(token))
    assert me.json()["mfa_enabled"] is True


async def test_segredo_e_codigos_nao_ficam_em_claro_no_banco(api: Api) -> None:
    u = await activate_user(api)
    uid = await api.user_id(u.email)
    row = (await api.admin_exec("SELECT mfa_secret_enc FROM users WHERE id = :u", uid, u=uid))[0]
    blob = bytes(row.mfa_secret_enc)  # type: ignore[attr-defined]
    assert u.secret.encode() not in blob
    cipher = ColumnCipher(parse_key(api.settings.data_encryption_key.get_secret_value()))  # type: ignore[union-attr]
    assert cipher.decrypt(blob, uid).decode() == u.secret
    with pytest.raises(CryptoError):  # copiado para a linha de outro usuário, não decifra
        cipher.decrypt(blob, uuid.uuid4())
    hashes = await api.admin_exec("SELECT code_hash FROM mfa_recovery_codes WHERE user_id = :u", uid, u=uid)
    assert len(hashes) == 10
    for code in u.recovery:
        assert all(code.replace("-", "").encode() not in bytes(h.code_hash) for h in hashes)  # type: ignore[attr-defined]


async def test_rotas_exigem_autenticacao(api: Api) -> None:
    assert (await api.http.post(ENROLL)).status_code == 401
    assert (await api.post(ACTIVATE, code="123456", password="x")).status_code == 401
    assert (await api.post(CODES, code="123456", password="x")).status_code == 401
    assert (await api.http.request("DELETE", "/v1/auth/mfa", json={"password": "x", "code": "1"})).status_code == 401


async def test_ativar_sem_iniciar_e_codigo_errado(api: Api) -> None:
    email = await api.make_user()
    token = await api.login_ok(email)
    r = await api.http.post(ACTIVATE, json={"code": "123456", "password": PASSWORD}, headers=api.bearer(token))
    assert (r.status_code, r.json()["code"]) == (409, "mfa_not_enrolled")
    secret = (await enroll(api, token)).json()["secret"]
    bad = code_at(secret, now_step() + 5)
    r = await api.http.post(ACTIVATE, json={"code": bad, "password": PASSWORD}, headers=api.bearer(token))
    assert (r.status_code, r.json()["code"]) == (400, "invalid_code")
    assert (await api.login(email)).json()["status"] == "authenticated"


async def test_nao_inicia_de_novo_com_mfa_ativo(api: Api) -> None:
    u = await activate_user(api)
    r = await enroll(api, u.token)
    assert (r.status_code, r.json()["code"]) == (409, "mfa_already_enabled")


async def test_login_em_duas_etapas_cria_a_sessao_so_depois_do_codigo(api: Api) -> None:
    u = await activate_user(api)
    r = await api.login(u.email)
    assert "hb_refresh" not in r.cookies and r.json()["access_token"] is None
    ok = await u.verify(r.json()["mfa_token"], code=u.next_code())
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "authenticated" and ok.json()["recovery_codes_left"] is None
    assert "hb_refresh" in ok.cookies
    me = await api.http.get("/v1/me", headers=api.bearer(ok.json()["access_token"]))
    assert me.status_code == 200
    assert (await api.http.post("/v1/auth/refresh")).status_code == 200  # o refresh funciona como no login simples


async def test_codigo_usado_uma_vez_nao_vale_de_novo(api: Api) -> None:
    u = await activate_user(api)
    # O código usado na ativação (passo atual) já foi consumido.
    first = await u.verify(await u.start_login(), code=code_at(u.secret, u.last_step))
    assert (first.status_code, first.json()["code"]) == (401, "invalid_code")
    code = u.next_code()
    assert (await u.verify(await u.start_login(), code=code)).status_code == 200
    again = await u.verify(await u.start_login(), code=code)
    assert again.status_code == 401
    # Um passo mais antigo que o último aceito também é recusado.
    older = await u.verify(await u.start_login(), code=code_at(u.secret, u.last_step - 1))
    assert older.status_code == 401


async def test_codigo_fora_da_janela_e_malformado_sao_recusados(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(mfa_attempts_limit=100)  # aqui o foco é o formato, não o limite
    u = await activate_user(api)
    step = now_step()
    for bad in (code_at(u.secret, step + 3), code_at(u.secret, step - 4), "12345", "1234567", "abcdef", "١٢٣٤٥٦", ""):
        r = await u.verify(await u.start_login(), code=bad)
        assert r.status_code == 401, bad
        assert r.json()["code"] == "invalid_code"


async def test_mfa_token_invalido_ou_de_outro_tipo(api: Api) -> None:
    u = await activate_user(api)
    code = u.next_code()
    for bad in ("", "lixo", u.token):  # o token de acesso não serve como desafio
        r = await u.verify(bad, code=code)
        assert (r.status_code, r.json()["code"]) == (401, "invalid_challenge")
    # E o desafio não serve como token de acesso.
    challenge = await u.start_login()
    assert (await api.http.get("/v1/me", headers=api.bearer(challenge))).status_code == 401


async def test_exige_exatamente_um_fator(api: Api) -> None:
    u = await activate_user(api)
    challenge = await u.start_login()
    assert (await api.post(VERIFY, mfa_token=challenge)).status_code == 422
    both = await api.post(VERIFY, mfa_token=challenge, code="123456", recovery_code="aaaa-aaaa-aaaa")
    assert both.status_code == 422
    assert "123456" not in both.text  # o valor enviado não volta na resposta


async def test_codigo_de_recuperacao_vale_uma_vez(api: Api) -> None:
    u = await activate_user(api)
    recovery = u.recovery[0]
    ok = await u.verify(await u.start_login(), recovery_code=recovery.upper())  # maiúsculas são aceitas
    assert ok.status_code == 200 and ok.json()["recovery_codes_left"] == 9
    again = await u.verify(await u.start_login(), recovery_code=recovery)
    assert (again.status_code, again.json()["code"]) == (401, "invalid_code")
    other = await u.verify(await u.start_login(), recovery_code=u.recovery[1].replace("-", " "))
    assert other.status_code == 200 and other.json()["recovery_codes_left"] == 8
    uid = await api.user_id(u.email)
    actions = await api.admin_exec("SELECT action FROM audit_logs WHERE user_id = :u", uid, u=uid)
    assert [a.action for a in actions].count("login_mfa_recovery") == 2  # type: ignore[attr-defined]


async def test_codigo_de_recuperacao_de_outro_usuario_nao_serve(api: Api) -> None:
    a, b = await activate_user(api), await activate_user(api)
    r = await b.verify(await b.start_login(), recovery_code=a.recovery[0])
    assert r.status_code == 401


async def test_erros_de_codigo_travam_o_usuario_e_o_acerto_zera(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api()
    u = await activate_user(api)
    for _ in range(4):
        assert (await u.verify(await u.start_login(), code="000000")).status_code == 401
    ok = await u.verify(await u.start_login(), code=u.next_code())  # acertar zera a contagem
    assert ok.status_code == 200
    for _ in range(5):
        assert (await u.verify(await u.start_login(), code="000000")).status_code == 401
    locked = await u.verify(await u.start_login(), code=u.next_code())  # o código certo também espera
    assert locked.status_code == 429 and locked.json()["code"] == "mfa_locked"
    assert int(locked.headers["retry-after"]) > 0
    # O limite vale também para os outros usos de código.
    d = await api.http.post(CODES, json={"code": u.next_code(), "password": PASSWORD}, headers=api.bearer(u.token))
    assert d.status_code == 429


async def test_o_travamento_de_um_usuario_nao_afeta_outro(api: Api) -> None:
    a, b = await activate_user(api), await activate_user(api)
    for _ in range(5):
        await a.verify(await a.start_login(), code="000000")
    assert (await b.verify(await b.start_login(), code=b.next_code())).status_code == 200


async def test_novos_codigos_de_recuperacao_invalidam_os_antigos(api: Api) -> None:
    u = await activate_user(api)
    bad = await api.http.post(CODES, json={"code": "000000", "password": PASSWORD}, headers=api.bearer(u.token))
    assert bad.status_code == 400
    r = await api.http.post(CODES, json={"code": u.next_code(), "password": PASSWORD}, headers=api.bearer(u.token))
    assert r.status_code == 200
    fresh = r.json()["recovery_codes"]
    assert len(fresh) == 10 and not set(fresh) & set(u.recovery)
    assert (await u.verify(await u.start_login(), recovery_code=u.recovery[0])).status_code == 401
    assert (await u.verify(await u.start_login(), recovery_code=fresh[0])).status_code == 200


async def test_desativar_exige_senha_e_segundo_fator(api: Api) -> None:
    u = await activate_user(api)
    h = api.bearer(u.token)
    wrong_pw = await api.http.request(
        "DELETE", "/v1/auth/mfa", json={"password": "errada-errada-1", "code": u.next_code()}, headers=h
    )
    assert wrong_pw.status_code == 400
    wrong_code = await api.http.request(
        "DELETE", "/v1/auth/mfa", json={"password": PASSWORD, "code": "000000"}, headers=h
    )
    assert wrong_code.status_code == 400
    assert (await api.login(u.email)).json()["status"] == "mfa_required"  # nada mudou
    ok = await api.http.request("DELETE", "/v1/auth/mfa", json={"password": PASSWORD, "code": u.next_code()}, headers=h)
    assert ok.status_code == 204
    assert (await api.login(u.email)).json()["status"] == "authenticated"
    uid = await api.user_id(u.email)
    left = await api.admin_exec("SELECT count(*) AS n FROM mfa_recovery_codes WHERE user_id = :u", uid, u=uid)
    row = (await api.admin_exec("SELECT mfa_secret_enc, mfa_last_used_step FROM users WHERE id = :u", uid, u=uid))[0]
    assert left[0].n == 0 and row.mfa_secret_enc is None and row.mfa_last_used_step is None  # type: ignore[attr-defined]
    # Pode ativar de novo, com segredo novo.
    again = await enroll(api, u.token)
    assert again.status_code == 200 and again.json()["secret"] != u.secret


async def test_desativar_com_codigo_de_recuperacao(api: Api) -> None:
    u = await activate_user(api)
    r = await api.http.request(
        "DELETE",
        "/v1/auth/mfa",
        json={"password": PASSWORD, "recovery_code": u.recovery[3]},
        headers=api.bearer(u.token),
    )
    assert r.status_code == 204


async def test_desativar_sem_mfa_ativo(api: Api) -> None:
    email = await api.make_user()
    token = await api.login_ok(email)
    r = await api.http.request(
        "DELETE", "/v1/auth/mfa", json={"password": PASSWORD, "code": "123456"}, headers=api.bearer(token)
    )
    assert (r.status_code, r.json()["code"]) == (409, "mfa_not_enabled")


async def test_desafio_de_quem_desativou_o_mfa_nao_serve(api: Api) -> None:
    u = await activate_user(api)
    challenge = await u.start_login()
    d = await api.http.request(
        "DELETE", "/v1/auth/mfa", json={"password": PASSWORD, "code": u.next_code()}, headers=api.bearer(u.token)
    )
    assert d.status_code == 204
    r = await u.verify(challenge, code=u.next_code())
    assert (r.status_code, r.json()["code"]) == (401, "invalid_challenge")


async def test_conta_bloqueada_nao_conclui_o_login(api: Api) -> None:
    u = await activate_user(api)
    challenge = await u.start_login()
    uid = await api.user_id(u.email)
    await api.admin_exec("UPDATE users SET status = 'blocked' WHERE id = :u", uid, u=uid)
    r = await u.verify(challenge, code=u.next_code())
    assert r.status_code == 401


async def test_ativacao_concorrente_com_o_mesmo_codigo_so_uma_vence(api: Api) -> None:
    import asyncio

    u = await activate_user(api)
    code = u.next_code()
    results = await asyncio.gather(*[u.verify(await u.start_login(), code=code) for _ in range(5)])
    assert sorted(r.status_code for r in results).count(200) == 1


async def test_erros_do_mfa_sao_auditados_sem_o_codigo(api: Api) -> None:
    u = await activate_user(api)
    await u.verify(await u.start_login(), code="654321")
    uid = await api.user_id(u.email)
    rows = await api.admin_exec("SELECT action, resource FROM audit_logs WHERE user_id = :u", uid, u=uid)
    actions = [r.action for r in rows]  # type: ignore[attr-defined]
    assert {"mfa_enroll_started", "mfa_enabled", "mfa_failed"} <= set(actions)
    assert not any("654321" in str(r.resource) for r in rows)  # type: ignore[attr-defined]


def test_crypto_adulteracao_e_formato() -> None:
    cipher = ColumnCipher(parse_key("ZGV2LW9ubHkta2V5LWRvLW5vdC11c2UtaW4tcHJvZCE="))
    uid = uuid.uuid4()
    blob = cipher.encrypt(b"segredo", uid)
    assert cipher.decrypt(blob, uid) == b"segredo"
    assert cipher.encrypt(b"segredo", uid) != blob  # nonce novo a cada vez
    flipped = blob[:-1] + bytes([blob[-1] ^ 1])
    for bad in (flipped, blob[:5], b"", b"\x02" + blob[1:]):
        with pytest.raises(CryptoError):
            cipher.decrypt(bad, uid)
    for bad_key in ("nao-e-base64!!", "YWJj"):
        with pytest.raises(ValueError, match="chave"):
            parse_key(bad_key)


def test_totp_janela_e_codigos_de_recuperacao() -> None:
    secret = totp.new_secret()
    now = time.time()
    step = totp.current_step(now)
    assert totp.matching_step(secret, code_at(secret, step), now) == step
    assert totp.matching_step(secret, code_at(secret, step - 1), now) == step - 1
    assert totp.matching_step(secret, code_at(secret, step + 1), now) == step + 1
    assert totp.matching_step(secret, code_at(secret, step + 2), now) is None
    assert totp.matching_step(secret, " " + code_at(secret, step)[:3] + " " + code_at(secret, step)[3:], now) == step
    code = totp.new_recovery_code()
    assert totp.normalize_recovery_code(code) == code.replace("-", "")
    assert totp.normalize_recovery_code("0000-0000-0000") is None  # 0 não existe no alfabeto
    assert totp.normalize_recovery_code("abc") is None


async def test_codigos_de_recuperacao_usam_argon2id_com_sal(api: Api) -> None:
    u = await activate_user(api)
    uid = await api.user_id(u.email)
    rows = await api.admin_exec("SELECT code_hash FROM mfa_recovery_codes WHERE user_id = :u", uid, u=uid)
    hashes = [bytes(r.code_hash) for r in rows]  # type: ignore[attr-defined]
    assert all(h.startswith(b"$argon2id$") for h in hashes)
    assert len(set(hashes)) == 10


async def test_codigo_de_recuperacao_simultaneo_so_um_vence(api: Api) -> None:
    import asyncio

    u = await activate_user(api)
    challenges = [await u.start_login() for _ in range(4)]
    results = await asyncio.gather(*[u.verify(c, recovery_code=u.recovery[0]) for c in challenges])
    assert sorted(r.status_code for r in results).count(200) == 1


async def test_ativar_e_gerar_codigos_exigem_a_senha(api: Api) -> None:
    email = await api.make_user()
    token = await api.login_ok(email)
    secret = (await enroll(api, token)).json()["secret"]
    wrong = await api.http.post(
        ACTIVATE, json={"code": code_at(secret, now_step()), "password": "errada-errada"}, headers=api.bearer(token)
    )
    assert (wrong.status_code, wrong.json()["code"]) == (400, "invalid_current_password")
    missing = await api.http.post(ACTIVATE, json={"code": code_at(secret, now_step())}, headers=api.bearer(token))
    assert missing.status_code == 422
    # A senha errada não gastou o código TOTP: ele ainda ativa.
    ok = await api.http.post(
        ACTIVATE, json={"code": code_at(secret, now_step()), "password": PASSWORD}, headers=api.bearer(token)
    )
    assert ok.status_code == 200
    u = Mfa(api, email, token, secret, ok.json()["recovery_codes"], now_step())
    bad = await api.http.post(CODES, json={"code": u.next_code(), "password": "errada"}, headers=api.bearer(token))
    assert (bad.status_code, bad.json()["code"]) == (400, "invalid_current_password")


async def test_senha_errada_na_ativacao_trava_depois_de_5(api: Api) -> None:
    email = await api.make_user()
    token = await api.login_ok(email)
    secret = (await enroll(api, token)).json()["secret"]
    for _ in range(5):
        await api.http.post(ACTIVATE, json={"code": "000000", "password": "errada"}, headers=api.bearer(token))
    r = await api.http.post(
        ACTIVATE, json={"code": code_at(secret, now_step()), "password": PASSWORD}, headers=api.bearer(token)
    )
    assert (r.status_code, r.json()["code"]) == (429, "reauth_locked")


async def test_mudancas_no_mfa_avisam_por_email(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(mail_address_limit=10)  # cadastro + 3 avisos passam do limite padrão de 3 por hora
    u = await activate_user(api)
    assert any("ativada" in str(m["Subject"]) for m in api.mailer.to(u.email))
    await api.http.post(CODES, json={"code": u.next_code(), "password": PASSWORD}, headers=api.bearer(u.token))
    assert any("Novos códigos" in str(m["Subject"]) for m in api.mailer.to(u.email))
    await api.http.request(
        "DELETE", "/v1/auth/mfa", json={"password": PASSWORD, "code": u.next_code()}, headers=api.bearer(u.token)
    )
    subjects = [str(m["Subject"]) for m in api.mailer.to(u.email)]
    assert any("desativada" in s for s in subjects)
    assert all(code not in str(m) for m in api.mailer.to(u.email) for code in u.recovery)
