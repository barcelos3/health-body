"""Fixtures do worker. Os testes de integração usam o PostgreSQL (papel hb_worker), o SeaweedFS e, se houver, o
ClamAV do `make up-av`; sem eles são ignorados, e no CI (`HB_REQUIRE_DB=1`, `HB_REQUIRE_CLAMAV=1`) falham."""

import base64
import os
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from health_body_api.config import Settings as ApiSettings
from health_body_api.db import Database
from health_body_api.security.crypto import ColumnCipher
from health_body_api.security.keys import KeyRing
from health_body_api.storage import ObjectStore, quarantine_key

_ENV = {k: v for k, v in os.environ.items() if k.startswith("HB_")}
_REQUIRE_DB = _ENV.get("HB_REQUIRE_DB") == "1"
REQUIRE_CLAMAV = _ENV.get("HB_REQUIRE_CLAMAV") == "1"
CLAMAV = (_ENV.get("HB_CLAMAV_HOST", "127.0.0.1"), int(_ENV.get("HB_CLAMAV_PORT", "3311")))
KEK = os.urandom(32)


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [n for n in os.environ if n.startswith("HB_")]:
        monkeypatch.delenv(name)


def _need(*names: str) -> dict[str, str]:
    missing = [n for n in names if not _ENV.get(n)]
    if missing:
        if _REQUIRE_DB:
            pytest.fail(f"HB_REQUIRE_DB=1, mas faltam {', '.join(missing)}")
        pytest.skip(f"sem {', '.join(missing)}: rode `make up db-init migrate` e use `make test`")
    return {n: _ENV[n] for n in names}


@pytest.fixture
def api_settings() -> ApiSettings:
    env = _need("HB_S3_ENDPOINT_URL", "HB_S3_ACCESS_KEY", "HB_S3_SECRET_KEY")
    return ApiSettings(
        _env_file=None,
        s3_endpoint_url=env["HB_S3_ENDPOINT_URL"],
        s3_public_url=_ENV.get("HB_S3_PUBLIC_URL"),
        s3_access_key=SecretStr(env["HB_S3_ACCESS_KEY"]),
        s3_secret_key=SecretStr(env["HB_S3_SECRET_KEY"]),
        s3_quarantine_bucket=_ENV.get("HB_S3_QUARANTINE_BUCKET", "hb-quarantine"),
        s3_documents_bucket=_ENV.get("HB_S3_DOCUMENTS_BUCKET", "hb-documents"),
        storage_kek=SecretStr(base64.b64encode(KEK).decode()),
        max_pdf_pages=10,
    )


@pytest.fixture
async def worker_db() -> AsyncIterator[Database]:
    db = Database(_need("HB_WORKER_DATABASE_URL")["HB_WORKER_DATABASE_URL"])
    yield db
    await db.dispose()


@pytest.fixture
async def migrator() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(_need("HB_MIGRATION_DATABASE_URL")["HB_MIGRATION_DATABASE_URL"])
    yield engine
    await engine.dispose()


@dataclass
class Person:
    """Pessoa de teste criada direto no banco (como dono), com consentimento e chave, como a API deixaria."""

    id: uuid.UUID
    engine: AsyncEngine
    store: ObjectStore
    ring: KeyRing

    async def sql(self, query: str, **params: object) -> list[object]:
        async with self.engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(self.id)})
            result = await conn.execute(text(query), params)
            return list(result.all()) if result.returns_rows else []

    async def add_document(self, data: bytes, *, declared: bytes | None = None, status: str = "uploaded") -> uuid.UUID:
        """Documento como depois do `complete`: objeto na quarentena e linha `uploaded`."""
        import hashlib

        doc = uuid.uuid4()
        key = quarantine_key(self.id, doc)
        await self.store.write(self.store.quarantine, key, data)
        cipher = ColumnCipher(os.urandom(32))
        await self.sql(
            "INSERT INTO documents (id, user_id, filename_enc, size_bytes, sha256, status, quarantine_key, "
            "uploaded_at) VALUES (:d, :u, :f, :sz, :h, :st, :q, now())",
            d=doc,
            u=self.id,
            f=cipher.encrypt(b"laudo.pdf", self.id),
            sz=len(data),
            h=hashlib.sha256(declared if declared is not None else data).digest(),
            st=status,
            q=key,
        )
        return doc

    async def document(self, doc: uuid.UUID) -> object:
        rows = await self.sql("SELECT * FROM documents WHERE id = :d", d=doc)
        return rows[0] if rows else None

    async def events(self, doc: uuid.UUID) -> list[tuple[str, str]]:
        rows = await self.sql("SELECT stage, status FROM processing_events WHERE document_id = :d ORDER BY id", d=doc)
        return [(r.stage, r.status) for r in rows]  # type: ignore[attr-defined]


@pytest.fixture
async def make_person(migrator: AsyncEngine, api_settings: ApiSettings) -> AsyncIterator[Callable[..., object]]:
    created: list[uuid.UUID] = []
    store = ObjectStore(api_settings)
    ring = KeyRing.from_settings(api_settings)

    async def make(*, consent: bool = True) -> Person:
        uid = uuid.uuid4()
        created.append(uid)
        person = Person(uid, migrator, store, ring)
        await person.sql(
            "INSERT INTO users (id, email, password_hash) VALUES (:u, :e, 'x')",
            u=uid,
            e=f"w-{uid.hex[:10]}@exemplo.test",
        )
        if consent:
            await person.sql(
                "INSERT INTO consents (user_id, type, version) VALUES (:u, 'health_data', '2026-12')", u=uid
            )
        await person.sql(
            "INSERT INTO user_keys (user_id, wrapped_dek, kek_version) VALUES (:u, :w, 1)",
            u=uid,
            w=ring.wrap(os.urandom(32), uid),
        )
        return person

    yield make
    async with migrator.begin() as conn:
        for uid in created:
            await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(uid)})
            await conn.execute(text("DELETE FROM audit_logs WHERE user_id = :u"), {"u": uid})
            await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})
