"""Aplicação Celery. As tarefas só cuidam de fila e novas tentativas; a lógica fica em módulos puros."""

from celery import Celery

from health_body_worker.config import Settings

settings = Settings()

app = Celery("health_body_worker", broker=settings.redis_url, backend=settings.redis_url)
app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,  # se o worker cair no meio, a tarefa volta para a fila
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    result_expires=3600,
    timezone="UTC",
    include=["health_body_worker.tasks"],
)
