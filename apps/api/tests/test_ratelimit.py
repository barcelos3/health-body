"""Limites de requisição e bloqueio progressivo (Redis real, janelas curtas nos testes)."""

import asyncio

import pytest
from conftest import PASSWORD, Api
from pydantic import SecretStr
from redis.asyncio import Redis

pytestmark = pytest.mark.db

WRONG = "senha-errada-qualquer-123"


async def fail_n(api: Api, email: str, n: int, **headers: str) -> list[int]:
    return [(await api.login(email, WRONG, **headers)).status_code for _ in range(n)]


async def test_cinco_falhas_travam_a_conta_e_a_senha_certa_nao_destrava(api: Api) -> None:
    email = await api.make_user()
    assert await fail_n(api, email, 5) == [401, 401, 401, 401, 401]  # a 5.ª já trava, mas ainda responde 401

    locked = await api.login(email, WRONG)
    assert locked.status_code == 429
    assert locked.json()["code"] == "login_locked"
    assert 55 <= int(locked.headers["retry-after"]) <= 60
    right = await api.login(email)  # nem a senha certa entra durante o bloqueio
    assert right.status_code == 429
    assert "set-cookie" not in right.headers


async def test_e_mail_inexistente_trava_igual_e_ninguem_descobre_quem_tem_conta(api: Api) -> None:
    real = await api.make_user()
    ghost = "fantasma@example.com"
    await fail_n(api, real, 5)
    await fail_n(api, ghost, 5)
    a, b = await api.login(real, WRONG), await api.login(ghost, WRONG)
    assert (a.status_code, b.status_code) == (429, 429)
    assert a.json() == b.json()
    assert abs(int(a.headers["retry-after"]) - int(b.headers["retry-after"])) <= 1


async def test_dono_da_conta_e_avisado_por_email_do_bloqueio_uma_vez(api: Api) -> None:
    real = await api.make_user()
    await fail_n(api, real, 6)
    await fail_n(api, "fantasma@example.com", 6)
    notices = [m for m in api.mailer.to(real) if m["Subject"] == "Tentativas de acesso à sua conta"]
    assert len(notices) == 1
    body = notices[0].get_body(preferencelist=("plain",)).get_content()  # type: ignore[union-attr]
    assert "https://app.exemplo.test/esqueci-senha" in body
    assert WRONG not in body
    assert api.mailer.to("fantasma@example.com") == []


async def test_bloqueio_acaba_e_o_seguinte_e_mais_longo(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(lockout_threshold=2, lockout_steps_seconds=[1, 3])
    email = await api.make_user()
    await fail_n(api, email, 2)
    first = await api.login(email)
    assert (first.status_code, first.headers["retry-after"]) == (429, "1")

    await asyncio.sleep(1.2)
    assert (await api.login(email, WRONG)).status_code == 401  # voltou a poder tentar
    await api.login(email, WRONG)  # 2.ª falha: trava de novo, agora pelo 2.º degrau
    second = await api.login(email)
    assert (second.status_code, second.headers["retry-after"]) == (429, "3")

    await asyncio.sleep(3.2)
    assert (await api.login(email)).status_code == 200


async def test_login_certo_zera_as_falhas(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(lockout_threshold=3)
    email = await api.make_user()
    await fail_n(api, email, 2)
    assert (await api.login(email)).status_code == 200
    assert await fail_n(api, email, 2) == [401, 401]
    assert (await api.login(email)).status_code == 200  # 2 + 2 falhas separadas por um acerto não travam


async def test_muitas_falhas_do_mesmo_ip_travam_ate_contas_diferentes(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(login_ip_failures_limit=3)
    victim = await api.make_user()
    for i in range(3):
        assert (await api.login(f"alvo{i}@example.com", WRONG)).status_code == 401
    other = await api.login(victim)  # outra conta, senha certa, mesmo IP
    assert other.status_code == 429
    assert other.json()["code"] == "login_locked"


async def test_x_forwarded_for_sem_proxy_de_confianca_nao_permite_fugir_do_limite(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(login_ip_failures_limit=3, trusted_proxy_count=0)
    for i in range(3):
        await api.login(f"alvo{i}@example.com", WRONG, **{"X-Forwarded-For": f"1.1.1.{i}"})
    spoofed = await api.login("novo@example.com", WRONG, **{"X-Forwarded-For": "9.9.9.9"})
    assert spoofed.status_code == 429


async def test_com_proxy_de_confianca_cada_ip_real_tem_o_seu_limite(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(login_ip_failures_limit=3, trusted_proxy_count=1)
    for i in range(3):
        await api.login(f"alvo{i}@example.com", WRONG, **{"X-Forwarded-For": "6.6.6.6, 1.1.1.1"})
    blocked = await api.login("novo@example.com", WRONG, **{"X-Forwarded-For": "6.6.6.7, 1.1.1.1"})
    free = await api.login("novo@example.com", WRONG, **{"X-Forwarded-For": "6.6.6.6, 2.2.2.2"})
    assert (blocked.status_code, free.status_code) == (429, 401)  # só o último valor (do proxy) conta


async def test_sem_redis_nao_ha_login_nem_cadastro(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(redis_url=SecretStr("redis://127.0.0.1:1/0"))
    login = await api.login("a@example.com", WRONG)
    register = await api.post(
        "/v1/auth/register",
        email="a@example.com",
        password=PASSWORD,
        accept_terms=True,
        accept_health_data=True,
        terms_version="2026-12-27",
        display_name="Marina",
        birth_date="1990-05-20",
        health_data_version="2026-12",
    )
    assert (login.status_code, register.status_code) == (503, 503)
    assert "127.0.0.1" not in login.text + register.text


async def test_cadastros_por_ip_tem_teto_por_hora(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(register_ip_limit=2)
    for _ in range(2):
        await api.make_user(verified=False)
    r = await api.post(
        "/v1/auth/register",
        email="terceiro@example.com",
        password=PASSWORD,
        accept_terms=True,
        accept_health_data=True,
        terms_version="2026-12-27",
        display_name="Marina",
        birth_date="1990-05-20",
        health_data_version="2026-12",
    )
    assert r.status_code == 429
    assert r.json()["code"] == "rate_limited"
    assert int(r.headers["retry-after"]) > 0
    assert api.mailer.to("terceiro@example.com") == []


async def test_reenvios_por_ip_tem_teto(make_api) -> None:  # type: ignore[no-untyped-def]
    api: Api = make_api(resend_ip_limit=2)
    email = await api.make_user(verified=False)
    codes = [(await api.post("/v1/auth/resend-verification", email=email)).status_code for _ in range(3)]
    assert codes == [202, 202, 429]


async def test_no_maximo_tres_emails_de_seguranca_por_endereco_por_hora_sem_mudar_a_resposta(api: Api) -> None:
    email = await api.make_user(verified=False)  # 1.º e-mail (verificação)
    answers = {(await api.post("/v1/auth/resend-verification", email=email)).content for _ in range(4)}
    assert len(answers) == 1  # a resposta é a mesma, chegue o e-mail ou não
    assert len(api.mailer.to(email)) == 3  # o 4.º e o 5.º pedidos não geram mensagem


async def test_aviso_de_conta_existente_tambem_respeita_o_teto(api: Api) -> None:
    email = await api.make_user(verified=False)
    for _ in range(5):
        await api.post(
            "/v1/auth/register",
            email=email,
            password=PASSWORD,
            accept_terms=True,
            accept_health_data=True,
            terms_version="2026-12-27",
            display_name="Marina",
            birth_date="1990-05-20",
            health_data_version="2026-12",
        )
    assert len(api.mailer.to(email)) == 3  # 1 verificação + 2 avisos; o resto é descartado


async def test_chaves_do_redis_nao_guardam_email_nem_ip_em_claro(api: Api, redis_url: str) -> None:
    email = await api.make_user()
    await fail_n(api, email, 6)
    redis = Redis.from_url(redis_url)
    try:
        keys = [k.decode() async for k in redis.scan_iter(match=f"{api.settings.rate_limit_prefix}:*")]
    finally:
        await redis.aclose()
    assert keys
    joined = " ".join(keys)
    assert email not in joined
    assert "127.0.0.1" not in joined
    assert "example.com" not in joined
