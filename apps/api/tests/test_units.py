import uuid

import pytest
from pydantic import SecretStr, ValidationError

from health_body_api.config import Settings
from health_body_api.schemas import normalize_email
from health_body_api.security.passwords import PasswordPolicy, PasswordService
from health_body_api.security.tokens import hash_secret, issue_token, parse_token

POLICY = PasswordPolicy(min_length=12, max_length=128, min_score=3)


def test_token_tem_o_formato_e_so_o_hash_vai_ao_banco() -> None:
    uid = uuid.uuid4()
    token = issue_token(uid)
    user_part, secret = token.value.split(".", 1)
    assert user_part == str(uid)
    assert len(secret) >= 43  # 32 bytes em base64url
    assert token.digest == hash_secret(secret)
    assert parse_token(token.value) == (uid, token.digest)
    assert issue_token(uid).value != token.value


@pytest.mark.parametrize("bad", ["", "x", ".", "a.b", f"{uuid.uuid4()}", f"{uuid.uuid4()}.", "z" * 201])
def test_token_malformado_nao_e_aceito(bad: str) -> None:
    assert parse_token(bad) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Ana@Example.COM ", "ana@example.com"),
        ("\uff21\uff2e\uff21@example.com", "ana@example.com"),  # largura total: NFKC
    ],
)
def test_normaliza_email(raw: str, expected: str) -> None:
    assert normalize_email(raw) == expected


@pytest.mark.parametrize("bad", ["", "ana", "ana@", "ana@@x.com", "an a@x.com"])
def test_email_invalido(bad: str) -> None:
    with pytest.raises(ValueError, match="e-mail inválido"):
        normalize_email(bad)


def test_politica_de_senha() -> None:
    assert POLICY.violations("cavalo-bateria-grampo-lua", email="ana@example.com") == []
    assert "password_too_short" in POLICY.violations("Abc1!", email="ana@example.com")
    assert "password_too_weak" in POLICY.violations("111111111111", email="ana@example.com")
    assert "password_contains_email" in POLICY.violations("marina-alves-2026", email="marina@example.com")
    assert "password_too_long" in POLICY.violations("a" * 129, email="ana@example.com")
    # Frase longa passa no zxcvbn mesmo acima de 72 caracteres (só o início é avaliado).
    long_phrase = "cavalo bateria grampo lua mesa carro janela pedra rio vento nuvem sol " * 1 + "fim"
    assert POLICY.violations(long_phrase, email="ana@example.com") == []


async def test_hash_e_verificacao_argon2id() -> None:
    service = PasswordService(Settings(_env_file=None, argon2_memory_kib=8192, argon2_time_cost=1))
    hashed = await service.hash("cavalo-bateria-grampo-lua")
    assert hashed.startswith("$argon2id$")
    assert await service.verify(hashed, "cavalo-bateria-grampo-lua")
    assert not await service.verify(hashed, "outra-senha-qualquer")
    assert not await service.verify("não-é-um-hash", "x")
    # NFKC: "é" composto e "e" + acento solto são a mesma senha.
    composed = await service.hash("caf\u00e9-bateria-lua-mesa")
    assert await service.verify(composed, "cafe\u0301-bateria-lua-mesa")


async def test_hashes_da_mesma_senha_sao_diferentes() -> None:
    service = PasswordService(Settings(_env_file=None, argon2_memory_kib=8192, argon2_time_cost=1))
    assert await service.hash("cavalo-bateria-grampo-lua") != await service.hash("cavalo-bateria-grampo-lua")


def test_em_producao_os_segredos_sao_obrigatorios() -> None:
    full = {
        "ip_hash_key": SecretStr("k"),
        "jwt_secret": SecretStr("j" * 32),
        "redis_url": SecretStr("redis://r"),
        "data_encryption_key": SecretStr("k"),
        "storage_kek": SecretStr("s"),
    }
    Settings(_env_file=None, environment="production", **full)
    for missing in full:
        partial = {k: v for k, v in full.items() if k != missing}
        with pytest.raises(ValidationError, match=f"HB_{missing.upper()}"):
            Settings(_env_file=None, environment="production", **partial)
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(_env_file=None, environment="production", cookie_secure=False, **full)
    Settings(_env_file=None, environment="local", cookie_secure=False)


def test_segredo_do_jwt_curto_demais_e_recusado() -> None:
    with pytest.raises(ValidationError, match="32 caracteres"):
        Settings(_env_file=None, jwt_secret=SecretStr("curto"))


def test_rotulo_do_dispositivo_nao_guarda_o_user_agent() -> None:
    from health_body_api.security.device import device_label

    chrome = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Safari/604.1"
    assert device_label(chrome) == "Chrome no Linux"
    assert device_label(iphone) == "Safari no iPhone"
    assert (
        device_label("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Gecko/20100101 Firefox/133.0") == "Firefox no Windows"
    )
    assert device_label(None) == "Dispositivo desconhecido"
    assert device_label("curl/8.0") == "Dispositivo desconhecido"
    assert len(device_label("x" * 5000)) < 40


class _Req:
    def __init__(self, xff: str | None, host: str | None) -> None:
        self.headers = {"x-forwarded-for": xff} if xff else {}
        self.client = type("C", (), {"host": host})() if host else None


@pytest.mark.parametrize(
    ("proxies", "xff", "expected"),
    [
        (0, "6.6.6.6", "10.0.0.9"),  # sem proxy de confiança: o cabeçalho é ignorado
        (1, "6.6.6.6, 1.2.3.4", "1.2.3.4"),  # vale o que o proxy mais próximo viu
        (2, "6.6.6.6, 1.2.3.4, 10.1.1.1", "1.2.3.4"),
        (1, None, "10.0.0.9"),  # sem cabeçalho, cai no IP da conexão
        (3, "1.2.3.4", "10.0.0.9"),  # menos saltos do que proxies: cabeçalho inconsistente, ignorado
    ],
)
def test_ip_do_cliente_so_confia_em_proxies_declarados(proxies: int, xff: str | None, expected: str) -> None:
    from health_body_api.security.net import client_ip

    assert client_ip(_Req(xff, "10.0.0.9"), Settings(_env_file=None, trusted_proxy_count=proxies)) == expected  # type: ignore[arg-type]


def test_jwt_so_aceita_o_que_a_gente_emitiu() -> None:
    import time
    import uuid

    import jwt

    from health_body_api.security.jwt import TokenService

    settings = Settings(_env_file=None, jwt_secret=SecretStr("s" * 40))
    svc = TokenService(settings)
    uid, sid = uuid.uuid4(), uuid.uuid4()
    token = svc.issue_access(uid, sid)
    claims = svc.decode_access(token)
    assert claims is not None
    assert (claims.user_id, claims.session_id) == (uid, sid)
    assert svc.decode_mfa_challenge(token) is None  # tipo errado
    assert svc.decode_access(svc.issue_mfa_challenge(uid)) is None

    def forge(key: str, alg: str = "HS256", **over: object) -> str:
        now = int(time.time())
        payload = {"iss": "health-body", "iat": now, "exp": now + 60, "sub": str(uid), "sid": str(sid), "typ": "access"}
        payload.update(over)
        return jwt.encode(payload, key, algorithm=alg)

    assert svc.decode_access(forge("s" * 40)) is not None
    assert svc.decode_access(forge("outro-segredo-qualquer-com-32-bytes!!")) is None
    assert svc.decode_access(forge("s" * 40, exp=int(time.time()) - 60)) is None
    assert svc.decode_access(forge("s" * 40, iss="outro")) is None
    assert svc.decode_access(forge("s" * 40, typ="refresh")) is None
    assert svc.decode_access(forge("s" * 40, sid="nao-e-uuid")) is None
    none_alg = jwt.encode(
        {"iss": "health-body", "sub": str(uid), "sid": str(sid), "typ": "access", "exp": 9999999999, "iat": 1},
        None,
        algorithm="none",
    )
    assert svc.decode_access(none_alg) is None
    assert TokenService(Settings(_env_file=None)).decode_access(token) is None  # sem segredo configurado


def test_idade_e_aniversario_em_29_de_fevereiro() -> None:
    from datetime import date

    from health_body_api.age import age_on, birth_date_error

    assert age_on(date(2008, 2, 29), date(2026, 2, 28)) == 17
    assert age_on(date(2008, 2, 29), date(2026, 3, 1)) == 18
    assert age_on(date(2008, 12, 27), date(2026, 12, 27)) == 18
    assert age_on(date(2008, 12, 28), date(2026, 12, 27)) == 17
    assert birth_date_error(date(2008, 12, 28), date(2026, 12, 27), 18) == "underage"
    assert birth_date_error(date(2008, 12, 27), date(2026, 12, 27), 18) is None
    assert birth_date_error(date(2027, 1, 1), date(2026, 12, 27), 18) == "out_of_range"
    assert birth_date_error(date(1899, 12, 31), date(2026, 12, 27), 18) == "out_of_range"


def test_palavras_do_contexto_sao_as_mesmas_no_web() -> None:
    """A lista do ASVS 6.1.2 existe em dois lugares; este teste impede que se separem."""
    import re
    from pathlib import Path

    from health_body_api.security.passwords import CONTEXT_WORDS

    web = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "password" / "strength.ts"
    block = re.search(r"CONTEXT_WORDS = \[(.*?)\] as const", web.read_text(encoding="utf-8"), re.S)
    assert block is not None
    assert tuple(re.findall(r'"([^"]+)"', block.group(1))) == CONTEXT_WORDS


def test_palavras_do_contexto_baixam_a_nota_da_senha() -> None:
    from zxcvbn import zxcvbn

    from health_body_api.security.passwords import CONTEXT_WORDS, PasswordPolicy

    policy = PasswordPolicy(min_length=12, max_length=128, min_score=3)
    assert zxcvbn("healthbody2026")["score"] >= 3  # sem a lista, passaria
    assert "password_too_weak" in policy.violations("healthbody2026", email="x@exemplo.com")
    assert zxcvbn("saudeexames12", user_inputs=list(CONTEXT_WORDS))["score"] < zxcvbn("saudeexames12")["score"]
