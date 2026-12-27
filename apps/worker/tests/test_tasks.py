import uuid

import pytest

from health_body_worker import __version__, tasks
from health_body_worker.celery_app import app
from health_body_worker.pipeline import TransientError
from health_body_worker.tasks import build_pong, ping


def test_build_pong() -> None:
    assert build_pong() == {"status": "ok", "version": __version__}


def test_ping_roda_localmente_sem_broker() -> None:
    result = ping.apply()
    assert result.successful()
    assert result.get() == build_pong()


def test_tarefas_registradas_com_nomes_estaveis() -> None:
    # O nome é o contrato com a API (HB_DOCUMENT_TASK): mudar quebra a fila.
    assert {"health_body.ping", "health_body.process_document", "health_body.sweep_documents"} <= set(app.tasks)


def test_configuracao_de_confiabilidade() -> None:
    assert app.conf.task_acks_late is True
    assert app.conf.accept_content == ["json"]
    task = app.tasks["health_body.process_document"]
    assert TransientError in task.autoretry_for and task.max_retries == 10


def test_processar_documento_recebe_so_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def fake(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
        seen.append((user_id, document_id))
        return "stored"

    monkeypatch.setattr(tasks, "_run_process", fake)
    u, d = uuid.uuid4(), uuid.uuid4()
    assert tasks.process_document.apply(args=[str(u), str(d)]).get() == "stored"
    assert seen == [(u, d)]


def test_varredura_reenfileira_os_parados(monkeypatch: pytest.MonkeyPatch) -> None:
    stuck = [(uuid.uuid4(), uuid.uuid4()) for _ in range(2)]
    queued: list[tuple[str, str]] = []

    class FakeDeps:
        async def __aenter__(self) -> object:
            return object()

        async def __aexit__(self, *_: object) -> None:
            return None

    async def fake_sweep(_deps: object, **_: object) -> list[tuple[uuid.UUID, uuid.UUID]]:
        return stuck

    monkeypatch.setattr(tasks, "_deps", FakeDeps)
    monkeypatch.setattr(tasks, "sweep", fake_sweep)
    monkeypatch.setattr(tasks.process_document, "delay", lambda u, d: queued.append((u, d)))
    assert tasks.sweep_documents.apply().get() == 2
    assert queued == [(str(u), str(d)) for u, d in stuck]


def test_varredura_agendada() -> None:
    app.loader.import_default_modules()
    schedule = app.conf.beat_schedule
    assert any(entry["task"] == "health_body.sweep_documents" for entry in schedule.values())


def test_sem_banco_do_worker_nao_comeca(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    monkeypatch.setattr(tasks.settings, "worker_database_url", None)

    with pytest.raises(RuntimeError, match="HB_WORKER_DATABASE_URL"):
        asyncio.run(tasks._run_process(uuid.uuid4(), uuid.uuid4()))


async def test_dependencias_reais_abrem_e_fecham(monkeypatch: pytest.MonkeyPatch) -> None:
    import base64
    import os

    from conftest import _ENV, _need

    _need("HB_WORKER_DATABASE_URL", "HB_S3_ENDPOINT_URL", "HB_S3_ACCESS_KEY", "HB_S3_SECRET_KEY")
    for name, value in _ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HB_STORAGE_KEK", base64.b64encode(os.urandom(32)).decode())
    from health_body_worker.config import Settings

    monkeypatch.setattr(tasks.settings, "worker_database_url", Settings().worker_database_url)
    async with tasks._deps() as deps:
        verdict = await deps.inspect(b"nao e pdf")
        assert verdict.reason == "not_pdf"
        assert deps.store.documents and deps.ring.current_version == 1
