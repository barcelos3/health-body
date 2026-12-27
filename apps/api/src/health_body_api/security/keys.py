"""Chaves por pessoa para os PDFs (ADR 0007): envelope com AES-256-GCM.

- Cada pessoa tem uma chave de dados (DEK) de 32 bytes, criada no primeiro envio.
- A DEK é guardada em `user_keys` embrulhada pela chave mestra (KEK) da versão `kek_version`, com o id da pessoa como
  dado associado: copiar a linha para outra pessoa não funciona.
- Cada PDF é cifrado com a DEK e o id do documento como dado associado: trocar arquivos entre documentos não decifra.
- A KEK vem de `HB_STORAGE_KEK` agora e do cofre na Fase 7. Trocar a KEK reembrulha as DEKs sem tocar nos arquivos
  (`scripts/rotate_storage_kek.py`); as versões antigas ficam em `HB_STORAGE_KEK_PREVIOUS` até a rotação terminar.
- Apagar a linha de `user_keys` torna todos os arquivos da pessoa ilegíveis (*crypto-shredding*, Fase 6).
"""

import os
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from health_body_api.config import Settings
from health_body_api.security.crypto import CryptoError, parse_key

_VERSION = b"\x01"
_NONCE = 12
_DEK_AAD = b"hb-dek\x00"
_FILE_AAD = b"hb-doc\x00"


class KeyRingNotConfiguredError(RuntimeError):
    pass


def _seal(key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(_NONCE)
    return _VERSION + nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def _open(key: bytes, blob: bytes, aad: bytes) -> bytes:
    if len(blob) < 1 + _NONCE + 16 or blob[:1] != _VERSION:
        raise CryptoError
    try:
        return AESGCM(key).decrypt(blob[1 : 1 + _NONCE], blob[1 + _NONCE :], aad)
    except InvalidTag as exc:
        raise CryptoError from exc


def parse_previous(value: str) -> dict[int, bytes]:
    """`"1:<base64>,2:<base64>"` em {versão: chave}."""
    keys: dict[int, bytes] = {}
    for item in filter(None, (part.strip() for part in value.split(","))):
        version, _, encoded = item.partition(":")
        if not version.isdigit() or not encoded:
            raise ValueError("HB_STORAGE_KEK_PREVIOUS usa o formato versão:chave, separados por vírgula")
        keys[int(version)] = parse_key(encoded)
    return keys


class KeyRing:
    def __init__(self, current_version: int, current: bytes, previous: dict[int, bytes] | None = None) -> None:
        if current_version in (previous or {}):
            raise ValueError("a versão atual da KEK não pode estar também entre as anteriores")
        self.current_version = current_version
        self._keys = {**(previous or {}), current_version: current}

    @classmethod
    def from_settings(cls, settings: Settings) -> "KeyRing":
        if settings.storage_kek is None:
            raise KeyRingNotConfiguredError("HB_STORAGE_KEK é obrigatória para guardar documentos")
        previous = (
            parse_previous(settings.storage_kek_previous.get_secret_value()) if settings.storage_kek_previous else {}
        )
        return cls(settings.storage_kek_version, parse_key(settings.storage_kek.get_secret_value()), previous)

    def wrap(self, dek: bytes, user_id: uuid.UUID) -> bytes:
        return _seal(self._keys[self.current_version], dek, _DEK_AAD + user_id.bytes)

    def unwrap(self, wrapped: bytes, version: int, user_id: uuid.UUID) -> bytes:
        key = self._keys.get(version)
        if key is None:
            raise CryptoError
        return _open(key, wrapped, _DEK_AAD + user_id.bytes)


async def user_dek(s: AsyncSession, ring: KeyRing, user_id: uuid.UUID, *, create: bool) -> bytes | None:
    """DEK da pessoa (a sessão já tem o usuário definido). Com `create`, cria na primeira vez.

    Dois envios ao mesmo tempo podem tentar criar: `ON CONFLICT DO NOTHING` deixa só um vencer e os dois leem o mesmo
    valor depois.
    """
    row = (
        await s.execute(text("SELECT wrapped_dek, kek_version FROM user_keys WHERE user_id = :u"), {"u": user_id})
    ).first()
    if row is None:
        if not create:
            return None
        dek = os.urandom(32)
        await s.execute(
            text(
                "INSERT INTO user_keys (user_id, wrapped_dek, kek_version) VALUES (:u, :w, :v) "
                "ON CONFLICT (user_id) DO NOTHING"
            ),
            {"u": user_id, "w": ring.wrap(dek, user_id), "v": ring.current_version},
        )
        row = (
            await s.execute(text("SELECT wrapped_dek, kek_version FROM user_keys WHERE user_id = :u"), {"u": user_id})
        ).one()
    return ring.unwrap(row.wrapped_dek, row.kek_version, user_id)


def encrypt_document(dek: bytes, document_id: uuid.UUID, data: bytes) -> bytes:
    return _seal(dek, data, _FILE_AAD + document_id.bytes)


def decrypt_document(dek: bytes, document_id: uuid.UUID, blob: bytes) -> bytes:
    return _open(dek, blob, _FILE_AAD + document_id.bytes)
