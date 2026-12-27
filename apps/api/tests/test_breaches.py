"""Senhas vazadas (ASVS 6.2.12, decisão D2): k-anonymity, falha aberta e efeito nas três rotas que definem senha."""

import hashlib
from collections.abc import Callable

import httpx2
import pytest
from conftest import ADULT_BIRTH, PASSWORD, Api, plain_body

from health_body_api.config import Settings
from health_body_api.security.breaches import PwnedPasswords
from health_body_api.security.passwords import PasswordService

LEAKED = "frase-que-vazou-num-site-qualquer-77"
NEW_PHRASE = "outra-frase-bem-longa-e-unica-42"


def _sha1(value: str) -> str:
    return hashlib.sha1(value.encode(), usedforsecurity=False).hexdigest().upper()


class FakePwned:
    """Responde como a API: sufixos do prefixo pedido, com linhas de preenchimento (contagem 0)."""

    def __init__(self, leaked: set[str], *, status: int = 200, fail: bool = False) -> None:
        self.leaked = {_sha1(p) for p in leaked}
        self.status, self.fail = status, fail
        self.requests: list[httpx2.Request] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.fail:
            raise httpx2.ConnectTimeout("lento demais", request=request)
        prefix = request.url.path.rsplit("/", 1)[1]
        lines = [f"{h[5:]}:42" for h in self.leaked if h.startswith(prefix)]
        lines += ["0" * 35 + ":0", "F" * 35 + ":0"]
        return httpx2.Response(self.status, text="\r\n".join(lines))

    def service(self) -> PwnedPasswords:
        settings = Settings(_env_file=None, pwned_passwords_url="https://pwned.exemplo.test")
        return PwnedPasswords(settings, transport=httpx2.MockTransport(self.handler))


async def test_so_o_prefixo_do_hash_sai_do_servidor() -> None:
    fake = FakePwned({LEAKED})
    assert await fake.service().is_breached(LEAKED) is True
    request = fake.requests[0]
    assert request.url.path == f"/range/{_sha1(LEAKED)[:5]}"
    assert request.headers["add-padding"] == "true"
    assert LEAKED not in str(request.url) and _sha1(LEAKED)[5:] not in str(request.url)


async def test_senha_fora_da_lista_e_linhas_de_preenchimento_nao_contam() -> None:
    fake = FakePwned(set())
    assert await fake.service().is_breached(PASSWORD) is False
    # Um sufixo presente só como preenchimento (contagem 0) não é vazamento.
    padded = FakePwned(set())
    padded.handler = lambda r: httpx2.Response(200, text=f"{_sha1(PASSWORD)[5:]}:0")  # type: ignore[method-assign]
    assert await padded.service().is_breached(PASSWORD) is False


@pytest.mark.parametrize("fake", [FakePwned(set(), fail=True), FakePwned(set(), status=503)])
async def test_servico_fora_do_ar_nao_bloqueia_ninguem(fake: FakePwned) -> None:
    assert await fake.service().is_breached(LEAKED) is None
    settings = Settings(_env_file=None, argon2_memory_kib=8192, argon2_time_cost=1)
    passwords = PasswordService(settings, breaches=fake.service())
    assert await passwords.violations(LEAKED, email="marina@example.com") == []


async def test_politica_local_decide_antes_e_evita_a_consulta() -> None:
    fake = FakePwned({"curta"})
    passwords = PasswordService(Settings(_env_file=None), breaches=fake.service())
    assert await passwords.violations("curta", email="marina@example.com") == ["password_too_short"]
    assert fake.requests == []


def _api_with(make_api: Callable[..., Api], fake: FakePwned) -> Api:
    api = make_api()
    transport = api.http._transport
    app = transport.app  # type: ignore[attr-defined]
    app.state.passwords = PasswordService(api.settings, breaches=fake.service())
    return api


async def test_cadastro_recusa_senha_vazada(make_api: Callable[..., Api]) -> None:
    api = _api_with(make_api, FakePwned({LEAKED}))
    r = await api.post(
        "/v1/auth/register",
        email="marina-cadastro@example.com",
        password=LEAKED,
        accept_terms=True,
        accept_health_data=True,
        terms_version="2026-12-27",
        health_data_version="2026-12",
        display_name="Marina",
        birth_date=ADULT_BIRTH,
    )
    assert r.status_code == 422
    assert r.json()["errors"] == [{"field": "password", "code": "password_breached"}]
    assert LEAKED not in r.text


async def test_troca_e_redefinicao_recusam_senha_vazada(make_api: Callable[..., Api]) -> None:
    api = _api_with(make_api, FakePwned({LEAKED}))
    email = await api.make_user()
    h = api.bearer(await api.login_ok(email))
    r = await api.http.post("/v1/me/password", json={"current_password": PASSWORD, "new_password": LEAKED}, headers=h)
    assert r.status_code == 422 and r.json()["errors"] == [{"field": "new_password", "code": "password_breached"}]

    await api.post("/v1/auth/password/forgot", email=email)
    mail = [m for m in api.mailer.to(email) if "Redefina" in str(m["Subject"])][-1]
    token = plain_body(mail).split("#token=", 1)[1].split()[0]
    r = await api.post("/v1/auth/password/reset", token=token, password=LEAKED)
    assert r.status_code == 422 and r.json()["errors"] == [{"field": "password", "code": "password_breached"}]
    # O link não foi gasto: uma senha boa ainda passa.
    assert (await api.post("/v1/auth/password/reset", token=token, password=NEW_PHRASE)).status_code == 200


def test_app_liga_a_consulta_por_padrao_e_desliga_sem_url() -> None:
    from health_body_api.main import create_app

    on = create_app(Settings(_env_file=None))
    off = create_app(Settings(_env_file=None, pwned_passwords_url=""))
    assert on.state.passwords._breaches is not None
    assert off.state.passwords._breaches is None
