"""Fila do worker: a API só publica a tarefa; o processamento é do worker (Celery no Redis)."""

import asyncio
import uuid
from typing import Protocol

from celery import Celery

from health_body_api.config import Settings


class TaskQueue(Protocol):
    async def enqueue_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None: ...

    async def enqueue_read(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None: ...


class CeleryQueue:
    """Publica pelo nome da tarefa (`HB_DOCUMENT_TASK`), sem importar o código do worker."""

    def __init__(self, settings: Settings, broker_url: str) -> None:
        self._app = Celery("health_body_api", broker=broker_url)
        self._app.conf.update(task_serializer="json", accept_content=["json"], broker_connection_retry=False)
        self._task = settings.document_task
        self._read_task = settings.read_task

    async def enqueue_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        # Só ids na mensagem: nada de nome de arquivo nem conteúdo na fila.
        await asyncio.to_thread(self._app.send_task, self._task, args=[str(user_id), str(document_id)])

    async def enqueue_read(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        await asyncio.to_thread(self._app.send_task, self._read_task, args=[str(user_id), str(document_id)])
