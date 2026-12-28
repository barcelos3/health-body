import asyncio
import uuid

import pytest
from pydantic import SecretStr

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

    reads: list[tuple[str, str]] = []
    monkeypatch.setattr(tasks, "_run_process", fake)
    monkeypatch.setattr(tasks.read_document, "delay", lambda u, d: reads.append((u, d)))
    u, d = uuid.uuid4(), uuid.uuid4()
    assert tasks.process_document.apply(args=[str(u), str(d)]).get() == "stored"
    assert seen == [(u, d)]
    assert reads == [(str(u), str(d))]  # guardado: a leitura (Fase 3) vai para a fila


def test_ler_documento_recebe_so_ids_e_tenta_de_novo(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def fake(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
        seen.append((user_id, document_id))
        return "ready"

    monkeypatch.setattr(tasks, "_run_read", fake)
    u, d = uuid.uuid4(), uuid.uuid4()
    assert tasks.read_document.apply(args=[str(u), str(d)]).get() == "ready"
    assert seen == [(u, d)]
    assert TransientError in app.tasks["health_body.read_document"].autoretry_for


def test_documento_recusado_nao_vai_para_a_leitura(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
        return "rejected"

    reads: list[object] = []
    monkeypatch.setattr(tasks, "_run_process", fake)
    monkeypatch.setattr(tasks.read_document, "delay", lambda *a: reads.append(a))
    assert tasks.process_document.apply(args=[str(uuid.uuid4()), str(uuid.uuid4())]).get() == "rejected"
    assert reads == []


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

    reading = [(uuid.uuid4(), uuid.uuid4())]
    reads: list[tuple[str, str]] = []

    async def fake_stuck_reads(_deps: object, **_: object) -> list[tuple[uuid.UUID, uuid.UUID]]:
        return reading

    monkeypatch.setattr(tasks, "_deps", FakeDeps)
    monkeypatch.setattr(tasks, "sweep", fake_sweep)
    monkeypatch.setattr(tasks, "stuck_reads", fake_stuck_reads)
    monkeypatch.setattr(tasks.process_document, "delay", lambda u, d: queued.append((u, d)))
    monkeypatch.setattr(tasks.read_document, "delay", lambda u, d: reads.append((u, d)))
    assert tasks.sweep_documents.apply().get() == 3
    assert queued == [(str(u), str(d)) for u, d in stuck]
    assert reads == [(str(u), str(d)) for u, d in reading]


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


def test_eventos_do_worker_vao_para_o_canal_da_pessoa(monkeypatch: pytest.MonkeyPatch) -> None:
    """O worker publica no Redis o que grava em processing_events (a tela da Fase 2 dependia da consulta a cada 5 s)."""
    import json
    import uuid

    sent: list[tuple[str, str]] = []

    class FakeRedis:
        closed = False

        async def publish(self, channel: str, data: str) -> None:
            sent.append((channel, data))

        async def aclose(self) -> None:
            FakeRedis.closed = True

    monkeypatch.setenv("HB_REDIS_URL", "redis://exemplo:6379/0")
    monkeypatch.setattr(tasks.Redis, "from_url", staticmethod(lambda url: FakeRedis()))
    monkeypatch.setattr(tasks.settings, "worker_database_url", SecretStr("postgresql+psycopg://u:p@localhost:1/x"))
    monkeypatch.setattr(tasks, "ObjectStore", lambda api: object())
    monkeypatch.setattr(tasks.KeyRing, "from_settings", staticmethod(lambda api: object()))
    user = uuid.uuid4()

    async def run() -> None:
        async with tasks._deps() as deps:
            await deps.publish(user, [{"id": 7, "stage": "read", "status": "done"}])

    asyncio.run(run())
    assert sent == [(f"hb:ev:{user}", json.dumps({"id": 7, "stage": "read", "status": "done"}, separators=(",", ":")))]
    assert FakeRedis.closed
