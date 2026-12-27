"""TOTP (RFC 6238): 6 dígitos, 30 s, janela de ±1 passo, e códigos de recuperação.

Cada código TOTP vale uma vez: quem chama grava o passo aceito e recusa passos menores ou iguais.
"""

import hashlib
import hmac
import secrets
import time

import pyotp

PERIOD = 30
DIGITS = 6
WINDOW = 1
RECOVERY_COUNT = 10
# Sem 0/O/1/I/L/U: o código é digitado a partir de um papel.
_ALPHABET = "23456789abcdefghjkmnpqrstvwxyz"
_RECOVERY_GROUPS = 3
_RECOVERY_GROUP_LEN = 4


def new_secret() -> str:
    return pyotp.random_base32()  # 160 bits


def provisioning_uri(secret: str, email: str, issuer: str) -> str:
    return pyotp.TOTP(secret, digits=DIGITS, interval=PERIOD).provisioning_uri(name=email, issuer_name=issuer)


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // PERIOD)


def matching_step(secret: str, code: str, now: float | None = None) -> int | None:
    """Passo do TOTP a que o código corresponde (dentro da janela), ou None."""
    code = code.strip().replace(" ", "")
    if len(code) != DIGITS or not code.isascii() or not code.isdigit():
        return None
    totp = pyotp.TOTP(secret, digits=DIGITS, interval=PERIOD)
    step = current_step(now)
    found: int | None = None
    for candidate in range(step - WINDOW, step + WINDOW + 1):  # percorre todos: tempo não depende do acerto
        if hmac.compare_digest(totp.at(candidate * PERIOD), code):
            found = candidate
    return found


def new_recovery_code() -> str:
    groups = ("".join(secrets.choice(_ALPHABET) for _ in range(_RECOVERY_GROUP_LEN)) for _ in range(_RECOVERY_GROUPS))
    return "-".join(groups)  # 12 caracteres, cerca de 58 bits


def normalize_recovery_code(value: str) -> str | None:
    cleaned = value.strip().lower().replace("-", "").replace(" ", "")
    if len(cleaned) != _RECOVERY_GROUPS * _RECOVERY_GROUP_LEN or any(c not in _ALPHABET for c in cleaned):
        return None
    return cleaned


def hash_recovery_code(value: str) -> bytes:
    """SHA-256 do código normalizado (aleatório e de uso único, não precisa de hash lento)."""
    return hashlib.sha256(value.encode()).digest()
