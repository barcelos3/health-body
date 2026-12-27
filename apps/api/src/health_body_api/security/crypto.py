"""Criptografia de colunas com AES-256-GCM.

O texto cifrado leva um byte de versão e o nonce (12 bytes). O id do usuário entra como dado associado
(AAD): um valor copiado para a linha de outro usuário não decifra. Em produção a chave vem do cofre
(fase 7); em desenvolvimento, do ambiente (`HB_DATA_ENCRYPTION_KEY`, 32 bytes em base64).
"""

import base64
import binascii
import os
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_VERSION = b"\x01"
_NONCE = 12


class CryptoError(Exception):
    """Valor adulterado, de outro usuário, ou chave errada."""


def parse_key(value: str) -> bytes:
    try:
        key = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("a chave de criptografia precisa estar em base64") from exc
    if len(key) != 32:
        raise ValueError("a chave de criptografia precisa ter 32 bytes (AES-256)")
    return key


class ColumnCipher:
    def __init__(self, key: bytes) -> None:
        self._aes = AESGCM(key)

    def encrypt(self, plaintext: bytes, user_id: uuid.UUID) -> bytes:
        nonce = os.urandom(_NONCE)
        return _VERSION + nonce + self._aes.encrypt(nonce, plaintext, user_id.bytes)

    def decrypt(self, blob: bytes, user_id: uuid.UUID) -> bytes:
        if len(blob) < 1 + _NONCE + 16 or blob[:1] != _VERSION:
            raise CryptoError
        try:
            return self._aes.decrypt(blob[1 : 1 + _NONCE], blob[1 + _NONCE :], user_id.bytes)
        except InvalidTag as exc:
            raise CryptoError from exc
