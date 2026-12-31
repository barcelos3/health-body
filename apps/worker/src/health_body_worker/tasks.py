"""Tarefas do worker. As tarefas só cuidam de fila e novas tentativas; a lógica fica em `pipeline.py`."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

from redis.asyncio import Redis

from health_body_api import events
from health_body_api.catalog import load_catalog
from health_body_api.config import Settings as ApiSettings
from health_body_api.db import Database
from health_body_api.mail import SmtpMailer, send_safely
from health_body_api.rules import load_rules
from health_body_api.security.crypto import ColumnCipher, parse_key
from health_body_api.security.keys import KeyRing
from health_body_api.storage import ObjectStore
from health_body_worker import __version__
from health_body_worker.analysis.run import AnalysisDeps, InsightsConfig, Trigger, analyze, rollout
from health_body_worker.celery_app import app, settings
from health_body_worker.clamav import ScanResult, scan
from health_body_worker.exporting import ExportDeps, build_export, sweep_exports
from health_body_worker.extract_text import Reading, read_isolated
from health_body_worker.inspect_pdf import Verdict, inspect_isolated
from health_body_worker.llm import provider_from_settings
from health_body_worker.ocr import OcrPage, ocr_pages
from health_body_worker.pipeline import (
    Deps,
    TransientError,
    delete_account_objects,
    process,
    purge_due,
    stuck_reads,
    sweep,
)
from health_body_worker.reading import ReadDeps, read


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

    # Progresso em tempo real (Fase 2, PR 6): cada evento gravado vai para o canal Redis da pessoa depois do commit, e
    # a tela atualiza na hora. Sem Redis configurado, o evento fica só no banco (a tela recupera pelo Last-Event-ID).
    redis = Redis.from_url(api.redis_url.get_secret_value()) if api.redis_url else None

    async def publish(user_id: uuid.UUID, messages: list[dict[str, Any]]) -> None:
        await events.publish(redis, api.events_prefix, user_id, messages)

    try:
        yield Deps(
            db=db,
            store=ObjectStore(api),
            ring=KeyRing.from_settings(api),
            inspect=inspector,
            scan=scanner,
            api=api,
            publish=publish,
        )
    finally:
        await db.dispose()
        if redis is not None:
            await redis.aclose()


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
    result = asyncio.run(_run_process(uuid.UUID(user_id), uuid.UUID(document_id)))
    if result == "stored":
        read_document.delay(user_id, document_id)  # Fase 3: a leitura segue logo depois de guardar
    return result


async def _run_read(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
    async with _deps() as base:
        api = base.api

        def read_text(data: bytes) -> Reading:
            return read_isolated(data, max_pages=api.max_pdf_pages)

        def ocr(data: bytes, numbers: tuple[int, ...]) -> list[OcrPage]:
            return ocr_pages(data, numbers)

        cipher = (
            ColumnCipher(parse_key(api.data_encryption_key.get_secret_value())) if api.data_encryption_key else None
        )
        deps = ReadDeps(
            base=base,
            catalog=load_catalog(),
            provider=provider_from_settings(settings),
            read_text=read_text,
            ocr=ocr,
            model=settings.llm_deployment,
            fallback_model=settings.llm_fallback_deployment,
            cipher=cipher,
            max_input_chars=settings.llm_max_input_chars,
            max_output_tokens=settings.llm_max_output_tokens,
            response_format=settings.llm_response_format,
        )
        return await read(deps, user_id, document_id)


@app.task(  # type: ignore[untyped-decorator]
    name="health_body.read_document",
    autoretry_for=(TransientError,),
    retry_backoff=30,
    retry_backoff_max=1800,
    retry_jitter=True,
    max_retries=8,
)
def read_document(user_id: str, document_id: str) -> str:
    """Fase 3: lê os resultados de um documento guardado (texto, OCR, IA, normalização)."""
    result = asyncio.run(_run_read(uuid.UUID(user_id), uuid.UUID(document_id)))
    if result == "ready":  # Fase 4: exame pronto sem revisão entra na análise
        request_analysis(user_id, "exam_confirmed")
    return result


def request_analysis(user_id: str, trigger: Trigger) -> None:
    """Pede a análise com a hora do pedido e um atraso curto, como a API (`HB_ANALYSIS_DELAY_SECONDS`)."""
    requested = datetime.now(UTC).isoformat()
    analyze_person.apply_async(args=[user_id, trigger, requested], countdown=settings.analysis_delay_seconds)


async def _run_analysis(user_id: uuid.UUID, trigger: Trigger, requested_at: datetime | None) -> dict[str, Any]:
    async with _deps() as base:
        api = base.api
        cipher = (
            ColumnCipher(parse_key(api.data_encryption_key.get_secret_value())) if api.data_encryption_key else None
        )
        deps = AnalysisDeps(
            db=base.db,
            catalog=load_catalog(),
            rules=load_rules(),
            cipher=cipher,
            publish=base.publish,
            insights=_insights_config(),
        )
        return await analyze(deps, user_id, trigger, requested_at)


def _insights_config() -> InsightsConfig | None:
    """Provedor e limites dos insights; `None` quando a IA está desligada (sem provedor ou `HB_INSIGHTS_ENABLED`)."""
    provider = provider_from_settings(settings)
    model = settings.insights_deployment or settings.llm_deployment
    if provider is None or not model or not settings.insights_enabled:
        return None
    return InsightsConfig(
        provider=provider,
        model=model,
        fallback_model=settings.llm_fallback_deployment,
        min_interval_seconds=settings.insights_min_interval_seconds,
        max_output_tokens=settings.insights_max_output_tokens,
        response_format=settings.llm_response_format,
    )


@app.task(  # type: ignore[untyped-decorator]
    name="health_body.analyze_person",
    autoretry_for=(TransientError, OSError),
    retry_backoff=10,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=8,
)
def analyze_person(user_id: str, trigger: Trigger, requested_at: str | None = None) -> dict[str, Any]:
    """Fase 4: status, tendência e notas da pessoa. Só ids e o gatilho chegam pela fila."""
    when = datetime.fromisoformat(requested_at) if requested_at else None
    summary = asyncio.run(_run_analysis(uuid.UUID(user_id), trigger, when))
    if (retry := summary.get("insights_retry_in")) is not None:
        # Dentro do intervalo dos insights (ou erro passageiro do provedor): uma rodada nova depois dele, sem a hora do
        # pedido (não pula). Se o resumo não mudar até lá, ela sai `cached` e para.
        analyze_person.apply_async(args=[user_id, "refresh", None], countdown=int(retry) + 1)
    return summary


async def _run_export(user_id: uuid.UUID, export_id: uuid.UUID) -> str:
    async with _deps() as base:
        api = base.api
        if api.data_encryption_key is None:
            raise RuntimeError("HB_DATA_ENCRYPTION_KEY é obrigatória para exportar")
        mailer = SmtpMailer(api)

        async def send_mail(message: EmailMessage) -> None:
            await send_safely(mailer, message)  # falha de e-mail não desfaz a exportação

        deps = ExportDeps(
            base=base, cipher=ColumnCipher(parse_key(api.data_encryption_key.get_secret_value())), send_mail=send_mail
        )
        return await build_export(deps, user_id, export_id)


@app.task(  # type: ignore[untyped-decorator]
    name="health_body.build_export",
    autoretry_for=(TransientError,),
    retry_backoff=30,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=5,
)
def export_data(user_id: str, export_id: str) -> str:
    """Fase 6 (D1): monta a exportação da pessoa. Só os ids chegam pela fila."""
    return asyncio.run(_run_export(uuid.UUID(user_id), uuid.UUID(export_id)))


async def _run_account_objects(user_id: uuid.UUID) -> int:
    async with _deps() as deps:
        return await delete_account_objects(deps, user_id)


@app.task(  # type: ignore[untyped-decorator]
    name="health_body.delete_account_objects",
    autoretry_for=(TransientError,),
    retry_backoff=30,
    retry_backoff_max=3600,
    retry_jitter=True,
    max_retries=12,
)
def account_objects(user_id: str) -> int:
    """Fase 6 (D2): apaga os objetos de uma conta já excluída. Só o id chega pela fila."""
    return asyncio.run(_run_account_objects(uuid.UUID(user_id)))


async def _run_sweep() -> int:
    async with _deps() as deps:
        stuck = await sweep(
            deps,
            uploaded_minutes=settings.stuck_uploaded_minutes,
            scanning_minutes=settings.stuck_scanning_minutes,
        )
        reads = await stuck_reads(deps, minutes=settings.stuck_extracting_minutes)
        # Fase 6 (D7): fim da guarda dos dados de saúde de quem revogou o consentimento.
        await purge_due(deps)
        # Fase 6 (D1): apaga as exportações vencidas e reenfileira as paradas.
        exports = await sweep_exports(deps, minutes=settings.stuck_export_minutes)
        # Fase 4 (D11): versão nova das regras, uma vez só, reanalisa todo mundo com documento pronto.
        everyone = await rollout(deps.db, load_rules().version)
    for user_id in everyone:
        request_analysis(str(user_id), "rules_changed")
    for user_id, document_id in stuck:
        process_document.delay(str(user_id), str(document_id))
    for user_id, document_id in reads:
        read_document.delay(str(user_id), str(document_id))
    for user_id, export_id in exports:
        export_data.delay(str(user_id), str(export_id))
    return len(stuck) + len(reads)


@app.task(name="health_body.sweep_documents")  # type: ignore[untyped-decorator]
def sweep_documents() -> int:
    return asyncio.run(_run_sweep())


@app.on_after_configure.connect  # type: ignore[untyped-decorator]
def _schedule(sender: Any, **_: Any) -> None:
    # Celery beat: `celery -A health_body_worker.celery_app beat` (ou `worker -B` no desenvolvimento).
    sender.add_periodic_task(float(settings.sweep_every_seconds), sweep_documents.s(), name="varredura de documentos")
