"""Fila do worker: a API só publica a tarefa; o processamento é do worker (Celery no Redis)."""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Literal, Protocol

import structlog
from celery import Celery
from fastapi import BackgroundTasks, Request

from health_body_api.config import Settings

_log = structlog.get_logger("queue")

AnalysisTrigger = Literal["exam_confirmed", "correction", "exam_deleted", "consent", "refresh"]


class TaskQueue(Protocol):
    async def enqueue_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None: ...

    async def enqueue_read(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None: ...

    async def enqueue_analysis(self, user_id: uuid.UUID, trigger: AnalysisTrigger) -> None: ...

    async def enqueue_export(self, user_id: uuid.UUID, export_id: uuid.UUID) -> None: ...

    async def enqueue_account_objects(self, user_id: uuid.UUID) -> None: ...


class CeleryQueue:
    """Publica pelo nome da tarefa (`HB_DOCUMENT_TASK`), sem importar o código do worker."""

    def __init__(self, settings: Settings, broker_url: str) -> None:
        self._app = Celery("health_body_api", broker=broker_url)
        self._app.conf.update(task_serializer="json", accept_content=["json"], broker_connection_retry=False)
        self._task = settings.document_task
        self._read_task = settings.read_task
        self._analysis_task = settings.analysis_task
        self._analysis_delay = settings.analysis_delay_seconds
        self._export_task = settings.export_task
        self._account_objects_task = settings.account_objects_task

    async def enqueue_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        # Só ids na mensagem: nada de nome de arquivo nem conteúdo na fila.
        await asyncio.to_thread(self._app.send_task, self._task, args=[str(user_id), str(document_id)])

    async def enqueue_read(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        await asyncio.to_thread(self._app.send_task, self._read_task, args=[str(user_id), str(document_id)])

    async def enqueue_export(self, user_id: uuid.UUID, export_id: uuid.UUID) -> None:
        await asyncio.to_thread(self._app.send_task, self._export_task, args=[str(user_id), str(export_id)])

    async def enqueue_account_objects(self, user_id: uuid.UUID) -> None:
        await asyncio.to_thread(self._app.send_task, self._account_objects_task, args=[str(user_id)])

    async def enqueue_analysis(self, user_id: uuid.UUID, trigger: AnalysisTrigger) -> None:
        # A hora do pedido vai junto: se outra análise rodar depois dela, esta pula (mudanças seguidas, uma rodada).
        requested = datetime.now(UTC).isoformat()
        await asyncio.to_thread(
            self._app.send_task,
            self._analysis_task,
            args=[str(user_id), trigger, requested],
            countdown=self._analysis_delay,
        )


def request_analysis(
    background: BackgroundTasks, request: Request, user_id: uuid.UUID, trigger: AnalysisTrigger
) -> None:
    """Pede a análise da pessoa depois da resposta. Sem fila configurada, ou com a fila fora do ar, não falha: a
    varredura do worker reprocessa quem ficou para trás quando as regras mudam, e a próxima mudança pede de novo."""
    queue: TaskQueue | None = getattr(request.app.state, "queue", None)
    if queue is not None:
        background.add_task(_enqueue_analysis, queue, user_id, trigger)


async def _enqueue_analysis(queue: TaskQueue, user_id: uuid.UUID, trigger: AnalysisTrigger) -> None:
    try:
        await queue.enqueue_analysis(user_id, trigger)
    except Exception:
        _log.exception("enqueue_analysis_failed", user_id=str(user_id), trigger=trigger)
