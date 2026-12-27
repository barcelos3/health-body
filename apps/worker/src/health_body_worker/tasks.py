"""Tarefas do worker. As tarefas só cuidam de fila e novas tentativas; a lógica fica em `pipeline.py`."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from health_body_api.config import Settings as ApiSettings
from health_body_api.db import Database
from health_body_api.security.keys import KeyRing
from health_body_api.storage import ObjectStore
from health_body_worker import __version__
from health_body_worker.celery_app import app, settings
from health_body_worker.clamav import ScanResult, scan
from health_body_worker.inspect_pdf import Verdict, inspect_isolated
from health_body_worker.pipeline import Deps, TransientError, process, sweep


def build_pong() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.task(name="health_body.ping")  # type: ignore[untyped-decorator]
def ping() -> dict[str, str]:
    return build_pong()


@asynccontextmanager
async def _deps() -> AsyncIterator[Deps]:
    """Recursos de uma execução. Cada tarefa roda o próprio laço assíncrono, então o banco é aberto e fechado aqui."""
    api = ApiSettings()
    if settings.worker_database_url is None:
        raise RuntimeError("HB_WORKER_DATABASE_URL é obrigatória")
    db = Database(settings.worker_database_url.get_secret_value())

    async def inspector(data: bytes) -> Verdict:
        return await asyncio.to_thread(
            inspect_isolated,
            data,
            max_pages=api.max_pdf_pages,
            max_objects=settings.inspect_max_objects,
            memory_mb=settings.inspect_memory_mb,
            cpu_seconds=settings.inspect_cpu_seconds,
            timeout=settings.inspect_timeout_seconds,
        )

    async def scanner(data: bytes) -> ScanResult:
        return await asyncio.to_thread(
            scan,
            data,
            host=settings.clamav_host,
            port=settings.clamav_port,
            timeout=settings.clamav_timeout_seconds,
        )

    try:
        yield Deps(
            db=db,
            store=ObjectStore(api),
            ring=KeyRing.from_settings(api),
            inspect=inspector,
            scan=scanner,
            api=api,
        )
    finally:
        await db.dispose()


async def _run_process(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
    async with _deps() as deps:
        return await process(deps, user_id, document_id)


@app.task(  # type: ignore[untyped-decorator]
    name="health_body.process_document",
    autoretry_for=(TransientError,),
    retry_backoff=10,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=10,
)
def process_document(user_id: str, document_id: str) -> str:
    """Só ids chegam pela fila; o resto é lido do banco com o papel do worker e a pessoa declarada."""
    return asyncio.run(_run_process(uuid.UUID(user_id), uuid.UUID(document_id)))


async def _run_sweep() -> int:
    async with _deps() as deps:
        stuck = await sweep(
            deps,
            uploaded_minutes=settings.stuck_uploaded_minutes,
            scanning_minutes=settings.stuck_scanning_minutes,
        )
    for user_id, document_id in stuck:
        process_document.delay(str(user_id), str(document_id))
    return len(stuck)


@app.task(name="health_body.sweep_documents")  # type: ignore[untyped-decorator]
def sweep_documents() -> int:
    return asyncio.run(_run_sweep())


@app.on_after_configure.connect  # type: ignore[untyped-decorator]
def _schedule(sender: Any, **_: Any) -> None:
    # Celery beat: `celery -A health_body_worker.celery_app beat` (ou `worker -B` no desenvolvimento).
    sender.add_periodic_task(float(settings.sweep_every_seconds), sweep_documents.s(), name="varredura de documentos")
