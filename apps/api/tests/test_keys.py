"""Chaves por pessoa (ADR 0007): envelope DEK/KEK, cifra dos PDFs, criação única e rotação da chave mestra."""

import asyncio
import base64
import os
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from health_body_api.config import Settings
from health_body_api.db import Database
from health_body_api.security.crypto import CryptoError
from health_body_api.security.keys import (
    KeyRing,
    KeyRingNotConfiguredError,
    decrypt_document,
    encrypt_document,
    parse_previous,
    user_dek,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from rotate_storage_kek import rotate

K1, K2 = os.urandom(32), os.urandom(32)
PDF = b"%PDF-1.7\n" + os.urandom(2048)


def test_embrulho_preso_a_pessoa_e_a_versao() -> None:
    ring = KeyRing(1, K1)
    a, b = uuid.uuid4(), uuid.uuid4()
    dek = os.urandom(32)
    wrapped = ring.wrap(dek, a)
    assert ring.unwrap(wrapped, 1, a) == dek and dek not in wrapped
    with pytest.raises(CryptoError):
        ring.unwrap(wrapped, 1, b)  # linha copiada para outra pessoa
    with pytest.raises(CryptoError):
        ring.unwrap(wrapped, 2, a)  # versão desconhecida
    with pytest.raises(CryptoError):
        KeyRing(1, K2).unwrap(wrapped, 1, a)  # outra KEK
    with pytest.raises(CryptoError):
        ring.unwrap(wrapped[:-1] + bytes([wrapped[-1] ^ 1]), 1, a)  # adulterado


def test_pdf_cifrado_preso_ao_documento() -> None:
    dek = os.urandom(32)
    doc, other = uuid.uuid4(), uuid.uuid4()
    blob = encrypt_document(dek, doc, PDF)
    assert PDF[:64] not in blob and len(blob) == len(PDF) + 1 + 12 + 16
    assert decrypt_document(dek, doc, blob) == PDF
    with pytest.raises(CryptoError):
        decrypt_document(dek, other, blob)  # arquivo trocado entre documentos
    with pytest.raises(CryptoError):
        decrypt_document(os.urandom(32), doc, blob)  # chave de outra pessoa
    with pytest.raises(CryptoError):
        decrypt_document(dek, doc, b"\x02" + blob[1:])  # versão de formato desconhecida
    with pytest.raises(CryptoError):
        decrypt_document(dek, doc, b"curto")


def test_configuracao_da_kek() -> None:
    with pytest.raises(KeyRingNotConfiguredError):
        KeyRing.from_settings(Settings(_env_file=None))
    k1, k2 = base64.b64encode(K1).decode(), base64.b64encode(K2).decode()
    ring = KeyRing.from_settings(
        Settings(
            _env_file=None,
            storage_kek=SecretStr(k2),
            storage_kek_version=2,
            storage_kek_previous=SecretStr(f"1:{k1}"),
        )
    )
    a = uuid.uuid4()
    assert ring.current_version == 2
    assert ring.unwrap(KeyRing(1, K1).wrap(b"d" * 32, a), 1, a) == b"d" * 32
    assert parse_previous(f" 1:{k1}, 3:{k2} ,") == {1: K1, 3: K2}
    for bad in ("1", "x:abc", f"1:{k1[:-4]}"):
        with pytest.raises(ValueError):
            parse_previous(bad)
    with pytest.raises(ValueError, match="anteriores"):
        KeyRing(1, K1, {1: K2})
    with pytest.raises(ValidationError, match="diferente"):
        Settings(_env_file=None, storage_kek=SecretStr(k1), data_encryption_key=SecretStr(k1))
    with pytest.raises(ValidationError, match="HB_STORAGE_KEK"):
        Settings(
            _env_file=None,
            environment="production",
            ip_hash_key=SecretStr("x"),
            jwt_secret=SecretStr("y" * 40),
            redis_url=SecretStr("redis://r"),
            data_encryption_key=SecretStr(k1),
        )


@pytest.fixture
async def person(migrator_engine: AsyncEngine) -> AsyncIterator[uuid.UUID]:
    uid = uuid.uuid4()
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(uid)})
        await conn.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (:u, :e, 'x')"),
            {"u": uid, "e": f"key-{uid.hex[:10]}@exemplo.test"},
        )
    yield uid
    async with migrator_engine.begin() as conn:
        await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})


@pytest.mark.db
async def test_dek_criada_uma_vez_mesmo_com_envios_simultaneos(app_db: Database, person: uuid.UUID) -> None:
    ring = KeyRing(1, K1)
    async with app_db.session(person) as s:
        assert await user_dek(s, ring, person, create=False) is None

    async def create() -> bytes | None:
        async with app_db.session(person) as s:
            return await user_dek(s, ring, person, create=True)

    keys = await asyncio.gather(*(create() for _ in range(5)))
    assert len(set(keys)) == 1 and keys[0] is not None and len(keys[0]) == 32
    async with app_db.session(person) as s:
        assert await user_dek(s, ring, person, create=False) == keys[0]
        count = (await s.execute(text("SELECT count(*) FROM user_keys"))).scalar()
    assert count == 1


@pytest.mark.db
async def test_rotacao_reembrulha_sem_mexer_nos_arquivos(
    app_db: Database, migrator_engine: AsyncEngine, person: uuid.UUID
) -> None:
    old = KeyRing(1, K1)
    async with app_db.session(person) as s:
        dek = await user_dek(s, old, person, create=True)
    assert dek is not None
    doc = uuid.uuid4()
    blob = encrypt_document(dek, doc, PDF)

    new = KeyRing(2, K2, {1: K1})
    assert await rotate(migrator_engine, new, batch=1, only=[person]) == 1
    assert await rotate(migrator_engine, new, only=[person]) == 0  # nada mais a fazer
    async with app_db.session(person) as s:
        row = (await s.execute(text("SELECT kek_version, rotated_at FROM user_keys"))).one()
        assert row.kek_version == 2 and row.rotated_at is not None
        # Só com a KEK nova (a antiga já pode sair do ambiente), o mesmo arquivo continua legível.
        again = await user_dek(s, KeyRing(2, K2), person, create=False)
    assert again == dek and decrypt_document(again, doc, blob) == PDF
