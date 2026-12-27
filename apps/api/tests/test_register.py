import hashlib
import re
import uuid

import pytest
from conftest import Api
from sqlalchemy import text

pytestmark = pytest.mark.db

PASSWORD = "cavalo-bateria-grampo-lua"
TOKEN_RE = re.compile(r"#token=([\w.\-]+)")


def new_email() -> str:
    return f"cad-{uuid.uuid4().hex[:12]}@example.com"


def register_body(email: str, **over: object) -> dict[str, object]:
    return {
        "email": email,
        "password": PASSWORD,
        "accept_terms": True,
        "accept_health_data": True,
        "terms_version": "2026-12-27",
        "birth_date": "1990-05-20",
        "display_name": "Marina",
        "health_data_version": "2026-12",
        **over,
    }


async def register(api: Api, email: str, **over: object):  # type: ignore[no-untyped-def]
    return await api.post("/v1/auth/register", **register_body(email, **over))


def token_from(api: Api, email: str) -> str:
    (message,) = api.mailer.to(email)
    body = message.get_body(preferencelist=("plain",)).get_content()  # type: ignore[union-attr]
    match = TOKEN_RE.search(body)
    assert match, body
    return match.group(1)


async def row(api: Api, sql: str, **params: object):  # type: ignore[no-untyped-def]
    async with api.db.session() as s:
        return (await s.execute(text(sql), params)).all()


async def test_cadastro_grava_conta_consentimentos_token_e_envia_o_link(api: Api) -> None:
    email = new_email()
    response = await register(api, email)

    assert response.status_code == 202
    assert response.json() == {"status": "verification_sent"}
    assert response.headers["cache-control"] == "no-store"

    (message,) = api.mailer.to(email)
    assert message["Subject"] == "Confirme seu e-mail no Health Body"
    plain = message.get_body(preferencelist=("plain",)).get_content()  # type: ignore[union-attr]
    assert "https://app.exemplo.test/verificar-email#token=" in plain  # fragmento: não vai a logs nem ao Referer
    assert PASSWORD not in message.as_string()

    uid, secret = token_from(api, email).split(".", 1)
    async with api.db.session(uuid.UUID(uid)) as s:
        user = (await s.execute(text("SELECT * FROM users"))).one()
        consents = (await s.execute(text("SELECT type, version, ip_hash FROM consents ORDER BY type"))).all()
        tokens = (
            await s.execute(text("SELECT purpose, token_hash, expires_at - created_at AS ttl FROM email_tokens"))
        ).all()
        audit = (await s.execute(text("SELECT actor, action FROM audit_logs"))).all()
    assert user.email == email
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    assert user.email_verified_at is None
    assert user.status == "active"
    assert [(c.type, c.version) for c in consents] == [("health_data", "2026-12"), ("terms", "2026-12-27")]
    assert all(c.ip_hash is not None and len(c.ip_hash) == 32 for c in consents)
    assert [(t.purpose, bytes(t.token_hash)) for t in tokens] == [
        ("verify_email", hashlib.sha256(secret.encode()).digest())
    ]
    assert abs(tokens[0].ttl.total_seconds() - 24 * 3600) < 5
    assert [(a.actor, a.action) for a in audit] == [("user", "register")]


async def test_email_e_normalizado_e_nao_duplica_com_outra_caixa(api: Api) -> None:
    email = new_email()
    await register(api, f"  {email.upper()} ")
    assert [
        r.email
        for r in await row(
            api, "SELECT email FROM auth_lookup_user(:e) JOIN LATERAL (SELECT :e AS email) x ON true", e=email
        )
    ] == [email]

    again = await register(api, email.upper())
    assert again.status_code == 202
    assert len(api.mailer.to(email)) == 2  # verificação e aviso de conta existente, ambos ao mesmo endereço


async def test_cadastro_repetido_responde_igual_e_avisa_o_dono_do_email(api: Api) -> None:
    email = new_email()
    first = await register(api, email)
    second = await register(api, email)

    assert (second.status_code, second.content, second.headers["content-type"], second.headers["cache-control"]) == (
        first.status_code,
        first.content,
        first.headers["content-type"],
        first.headers["cache-control"],
    )
    subjects = [m["Subject"] for m in api.mailer.to(email)]
    assert subjects == ["Confirme seu e-mail no Health Body", "Tentativa de cadastro com seu e-mail"]
    notice = api.mailer.to(email)[1].get_body(preferencelist=("plain",)).get_content()  # type: ignore[union-attr]
    assert "#token=" not in notice  # o aviso não dá acesso a nada

    users = await row(api, "SELECT count(*) AS n FROM auth_lookup_user(:e)", e=email)
    assert users[0].n == 1
    dup = await row(
        api, "SELECT count(*) AS n FROM audit_logs WHERE actor = 'anonymous' AND action = 'register_duplicate'"
    )
    assert dup[0].n == 0  # sem usuário na transação a aplicação não lê o registro anônimo, e ele não leva o e-mail


async def test_o_hash_da_senha_roda_com_conta_nova_e_com_conta_existente(api: Api) -> None:
    from health_body_api.security.passwords import PasswordService

    calls: list[str] = []
    service: PasswordService = api.http._transport.app.state.passwords  # type: ignore[attr-defined]
    original = service.hash

    async def spy(password: str) -> str:
        calls.append(password)
        return await original(password)

    service.hash = spy  # type: ignore[method-assign]
    email = new_email()
    await register(api, email)
    await register(api, email)
    assert len(calls) == 2  # o tempo de resposta não separa conta nova de conta existente


@pytest.mark.parametrize(
    ("password", "code"),
    [
        ("curta1!", "password_too_short"),
        ("123456789012", "password_too_weak"),
        ("passwordpassword", "password_too_weak"),
        ("x" * 129, "password_too_long"),
    ],
)
async def test_senha_fraca_e_recusada_com_codigo(api: Api, password: str, code: str) -> None:
    response = await register(api, new_email(), password=password)
    assert response.status_code == 422
    assert {"field": "password", "code": code} in response.json()["errors"]
    assert password not in response.text


async def test_senha_com_o_proprio_email_e_recusada(api: Api) -> None:
    email = f"marinaalves{uuid.uuid4().hex[:6]}@example.com"
    local = email.split("@")[0]
    response = await register(api, email, password=f"{local}-2026-xyz")
    assert response.status_code == 422
    assert {"field": "password", "code": "password_contains_email"} in response.json()["errors"]


@pytest.mark.parametrize("field", ["accept_terms", "accept_health_data"])
async def test_sem_os_dois_consentimentos_nao_ha_cadastro(api: Api, field: str) -> None:
    email = new_email()
    response = await register(api, email, **{field: False})
    assert response.status_code == 422
    assert api.mailer.sent == []
    assert (await row(api, "SELECT count(*) AS n FROM auth_lookup_user(:e)", e=email))[0].n == 0


async def test_texto_de_consentimento_desatualizado_devolve_409(api: Api) -> None:
    response = await register(api, new_email(), terms_version="2020-01")
    assert response.status_code == 409
    assert response.json()["code"] == "consent_version_outdated"
    assert api.mailer.sent == []


async def test_campo_extra_e_recusado(api: Api) -> None:
    response = await register(api, new_email(), status="blocked", email_verified_at="2026-01-01")
    assert response.status_code == 422


async def test_email_invalido_e_recusado(api: Api) -> None:
    for bad in ["sem-arroba", "a@", "@b.com", "a b@c.com", "x" * 250 + "@example.com"]:
        assert (await register(api, bad)).status_code == 422


async def test_falha_no_envio_nao_muda_a_resposta_nem_a_conta(api: Api) -> None:
    api.mailer.fail = True
    email = new_email()
    response = await register(api, email)
    assert response.status_code == 202
    assert (await row(api, "SELECT count(*) AS n FROM auth_lookup_user(:e)", e=email))[0].n == 1


async def test_verificar_email_ativa_a_conta_uma_unica_vez(api: Api) -> None:
    email = new_email()
    await register(api, email)
    token = token_from(api, email)

    ok = await api.post("/v1/auth/verify-email", token=token)
    assert ok.status_code == 200
    assert ok.json() == {"status": "verified"}
    assert (await row(api, "SELECT email_verified_at FROM auth_lookup_user(:e)", e=email))[
        0
    ].email_verified_at is not None

    again = await api.post("/v1/auth/verify-email", token=token)
    assert again.status_code == 400
    assert again.json()["title"] == "Bad Request"


async def test_token_invalido_recebe_sempre_a_mesma_resposta(api: Api) -> None:
    email = new_email()
    await register(api, email)
    uid = token_from(api, email).split(".")[0]
    answers = set()
    for bad in [
        "x",
        "nao-e-uuid.abc",
        f"{uid}.segredo-errado",
        f"{uuid.uuid4()}.qualquer",
        f"{uid}.",
        ".abc",
        "a" * 300,
    ]:
        r = await api.post("/v1/auth/verify-email", token=bad)
        answers.add((r.status_code, r.content))
    assert len(answers) == 1
    assert answers.pop()[0] == 400
    assert (await row(api, "SELECT email_verified_at FROM auth_lookup_user(:e)", e=email))[0].email_verified_at is None


async def test_token_de_um_usuario_nao_serve_para_outro(api: Api) -> None:
    a, b = new_email(), new_email()
    await register(api, a)
    await register(api, b)
    uid_b = token_from(api, b).split(".")[0]
    secret_a = token_from(api, a).split(".", 1)[1]
    response = await api.post("/v1/auth/verify-email", token=f"{uid_b}.{secret_a}")
    assert response.status_code == 400
    for email in (a, b):
        assert (await row(api, "SELECT email_verified_at FROM auth_lookup_user(:e)", e=email))[
            0
        ].email_verified_at is None


async def test_token_expirado_e_recusado(api: Api, migrator_engine) -> None:  # type: ignore[no-untyped-def]
    email = new_email()
    await register(api, email)
    token = token_from(api, email)
    async with migrator_engine.begin() as conn:
        # FORCE ROW LEVEL SECURITY vale até para o dono: o teste também precisa declarar o usuário.
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": token.split(".")[0]})
        await conn.execute(text("UPDATE email_tokens SET expires_at = now() - interval '1 second'"))
    assert (await api.post("/v1/auth/verify-email", token=token)).status_code == 400


async def test_dois_cliques_simultaneos_no_link_so_um_vence(api: Api) -> None:
    import asyncio

    email = new_email()
    await register(api, email)
    token = token_from(api, email)
    results = await asyncio.gather(*[api.post("/v1/auth/verify-email", token=token) for _ in range(5)])
    assert sorted(r.status_code for r in results) == [200, 400, 400, 400, 400]


async def test_reenvio_para_conta_nao_verificada_troca_o_link(api: Api) -> None:
    email = new_email()
    await register(api, email)
    old = token_from(api, email)
    again = await api.post("/v1/auth/resend-verification", email=email)
    assert again.status_code == 202
    first, second = api.mailer.to(email)
    new = TOKEN_RE.search(second.get_body(preferencelist=("plain",)).get_content()).group(1)  # type: ignore[union-attr]
    assert new != old
    assert first["Subject"] == second["Subject"]

    assert (await api.post("/v1/auth/verify-email", token=old)).status_code == 400  # o antigo foi invalidado
    assert (await api.post("/v1/auth/verify-email", token=new)).status_code == 200


async def test_reenvio_nao_revela_se_a_conta_existe_nem_se_esta_verificada(api: Api) -> None:
    verified, pending, unknown = new_email(), new_email(), new_email()
    await register(api, verified)
    await api.post("/v1/auth/verify-email", token=token_from(api, verified))
    await register(api, pending)
    api.mailer.sent.clear()

    answers = []
    for email in (verified, pending, unknown):
        r = await api.post("/v1/auth/resend-verification", email=email)
        answers.append((r.status_code, r.content, r.headers["cache-control"]))
    assert len(set(answers)) == 1
    assert [len(api.mailer.to(e)) for e in (verified, pending, unknown)] == [0, 1, 0]


def _years_ago(years: int, days: int = 0) -> str:
    from datetime import date, timedelta

    today = date.today()
    try:
        then = today.replace(year=today.year - years)
    except ValueError:  # 29/02 em ano comum
        then = today.replace(year=today.year - years, day=28)
    return (then + timedelta(days=days)).isoformat()


@pytest.mark.parametrize(
    ("birth", "code"),
    [
        (_years_ago(18, days=2), "underage"),
        (_years_ago(10), "underage"),
        ("2999-01-01", "out_of_range"),
        ("1899-12-31", "out_of_range"),
    ],
)
async def test_cadastro_exige_18_anos_e_nao_cria_conta(api: Api, birth: str, code: str) -> None:
    email = new_email()
    r = await register(api, email, birth_date=birth)
    assert r.status_code == 422
    assert {"field": "birth_date", "code": code} in r.json()["errors"]
    assert birth not in r.text
    assert api.mailer.sent == []
    async with api.db.session() as s:
        assert (await s.execute(text("SELECT * FROM auth_lookup_user(:e)"), {"e": email})).first() is None


async def test_cadastro_sem_data_de_nascimento_e_recusado(api: Api) -> None:
    body = register_body(new_email())
    del body["birth_date"]
    r = await api.post("/v1/auth/register", **body)
    assert r.status_code == 422 and {"field": "birth_date", "code": "missing"} in r.json()["errors"]


async def test_quem_faz_18_anos_hoje_ou_antes_pode_se_cadastrar(api: Api) -> None:
    for birth in (_years_ago(18, days=-1), _years_ago(40)):
        assert (await register(api, new_email(), birth_date=birth)).status_code == 202


async def test_menor_de_idade_com_email_existente_recebe_o_mesmo_erro(api: Api) -> None:
    """A checagem da idade vem antes de saber se o e-mail existe: o erro não revela a conta."""
    email = new_email()
    assert (await register(api, email)).status_code == 202
    again = await register(api, email, birth_date=_years_ago(10))
    fresh = await register(api, new_email(), birth_date=_years_ago(10))
    assert (again.status_code, again.json()) == (fresh.status_code, fresh.json())


async def test_data_de_nascimento_do_cadastro_vai_cifrada_para_o_perfil(api: Api) -> None:
    email = new_email()
    await register(api, email, birth_date="1990-05-20")
    async with api.db.session() as s:
        uid = (await s.execute(text("SELECT id FROM auth_lookup_user(:e)"), {"e": email})).scalar_one()
    rows = await api.admin_exec("SELECT birth_date_enc FROM profiles WHERE user_id = :u", uid, u=uid)
    assert len(rows) == 1 and b"1990" not in bytes(rows[0].birth_date_enc)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("raw", "stored"),
    [("  Marina   Alves ", "Marina Alves"), ("Jo\u0303ao", "J\u00f5ao"), ("李", "李")],
)
async def test_nome_de_exibicao_e_normalizado(api: Api, raw: str, stored: str) -> None:
    email = new_email()
    assert (await register(api, email, display_name=raw)).status_code == 202
    async with api.db.session() as s:
        uid = (await s.execute(text("SELECT id FROM auth_lookup_user(:e)"), {"e": email})).scalar_one()
    rows = await api.admin_exec("SELECT display_name FROM users WHERE id = :u", uid, u=uid)
    assert rows[0].display_name == stored  # type: ignore[attr-defined]


@pytest.mark.parametrize("bad", ["", "   ", "x" * 61, "Mari\u0000na", "Mari\u202ena"])
async def test_nome_de_exibicao_invalido(api: Api, bad: str) -> None:
    r = await register(api, new_email(), display_name=bad)
    assert r.status_code == 422
    assert any(e["field"] == "display_name" for e in r.json()["errors"])
