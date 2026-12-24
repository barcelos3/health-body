"""Tarefas do worker. Na Fase 0 só existe a verificação de vida."""

from health_body_worker import __version__
from health_body_worker.celery_app import app


def build_pong() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.task(name="health_body.ping")  # type: ignore[untyped-decorator]
def ping() -> dict[str, str]:
    return build_pong()
