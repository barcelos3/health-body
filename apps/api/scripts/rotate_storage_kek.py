"""Reembrulha as chaves de dados (DEK) de todas as pessoas com a chave mestra atual (ADR 0007).

Os arquivos não mudam: só a linha de `user_keys`. Roda como dono das tabelas (`HB_MIGRATION_DATABASE_URL`), porque
atravessa pessoas; a política de RLS de `user_keys` vale para a API e o worker, não para o dono.

Passos para trocar a KEK:
1. Gere uma chave nova: `openssl rand -base64 32`.
2. Ponha a atual em `HB_STORAGE_KEK_PREVIOUS` (`<versão>:<chave>`), a nova em `HB_STORAGE_KEK` e suba
   `HB_STORAGE_KEK_VERSION`. Reinicie a API e o worker (eles já leem com qualquer das duas).
3. Rode `uv run python scripts/rotate_storage_kek.py`. Ele mostra quantas chaves reembrulhou.
4. Quando o script mostrar 0, retire a chave antiga de `HB_STORAGE_KEK_PREVIOUS`.
"""

import asyncio
import sys
import uuid
from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from health_body_api.config import Settings
from health_body_api.security.keys import KeyRing


async def rotate(
    engine: AsyncEngine, ring: KeyRing, *, batch: int = 500, only: Sequence[uuid.UUID] | None = None
) -> int:
    """Reembrulha em lotes e devolve quantas chaves mudaram. `only` limita a algumas pessoas (testes)."""
    done = 0
    while True:
        async with engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT user_id, wrapped_dek, kek_version FROM user_keys WHERE kek_version <> :v "
                        "AND (CAST(:only AS uuid[]) IS NULL OR user_id = ANY(CAST(:only AS uuid[]))) "
                        "ORDER BY user_id LIMIT :n FOR UPDATE SKIP LOCKED"
                    ),
                    {"v": ring.current_version, "n": batch, "only": None if only is None else list(only)},
                )
            ).all()
            for row in rows:
                user_id = uuid.UUID(str(row.user_id))
                dek = ring.unwrap(row.wrapped_dek, row.kek_version, user_id)
                await conn.execute(
                    text(
                        "UPDATE user_keys SET wrapped_dek = :w, kek_version = :v, rotated_at = now() "
                        "WHERE user_id = :u AND kek_version = :old"
                    ),
                    {"w": ring.wrap(dek, user_id), "v": ring.current_version, "u": user_id, "old": row.kek_version},
                )
        done += len(rows)
        if len(rows) < batch:
            return done


async def main() -> int:
    settings = Settings()
    if settings.migration_database_url is None:
        print("HB_MIGRATION_DATABASE_URL é obrigatória", file=sys.stderr)
        return 2
    engine = create_async_engine(settings.migration_database_url.get_secret_value())
    try:
        count = await rotate(engine, KeyRing.from_settings(settings))
    finally:
        await engine.dispose()
    print(f"{count} chave(s) reembrulhada(s) com a KEK versão {settings.storage_kek_version}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
