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


def test_em_producao_a_chave_do_hash_de_ip_e_obrigatoria() -> None:
    with pytest.raises(ValidationError, match="HB_IP_HASH_KEY"):
        Settings(_env_file=None, environment="production")
    Settings(_env_file=None, environment="production", ip_hash_key=SecretStr("k"))
    Settings(_env_file=None, environment="local")
