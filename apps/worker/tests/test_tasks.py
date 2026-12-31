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
    assert {
        "health_body.ping",
        "health_body.process_document",
        "health_body.read_document",
        "health_body.analyze_person",
        "health_body.sweep_documents",
        "health_body.build_export",
        "health_body.delete_account_objects",
    } <= set(app.tasks)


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
    asked: list[dict[str, object]] = []
    monkeypatch.setattr(tasks.analyze_person, "apply_async", lambda **kw: asked.append(kw))
    u, d = uuid.uuid4(), uuid.uuid4()
    assert tasks.read_document.apply(args=[str(u), str(d)]).get() == "ready"
    assert seen == [(u, d)]
    assert TransientError in app.tasks["health_body.read_document"].autoretry_for
    # Fase 4: exame pronto sem revisão vai para a análise, com a hora do pedido e o atraso curto.
    assert len(asked) == 1 and asked[0]["countdown"] == tasks.settings.analysis_delay_seconds
    user, trigger, requested = asked[0]["args"]  # type: ignore[misc]
    assert (user, trigger) == (str(u), "exam_confirmed") and "T" in requested


def test_leitura_em_revisao_nao_pede_analise(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
        return "review"

    asked: list[object] = []
    monkeypatch.setattr(tasks, "_run_read", fake)
    monkeypatch.setattr(tasks.analyze_person, "apply_async", lambda **kw: asked.append(kw))
    assert tasks.read_document.apply(args=[str(uuid.uuid4()), str(uuid.uuid4())]).get() == "review"
    assert asked == []  # só depois de a pessoa confirmar (a API pede)


def test_analisar_pessoa_recebe_ids_gatilho_e_hora(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import UTC, datetime

    seen: list[tuple[uuid.UUID, str, object]] = []

    async def fake(user_id: uuid.UUID, trigger: str, requested_at: object) -> dict[str, object]:
        seen.append((user_id, trigger, requested_at))
        return {"outcome": "rules_only"}

    monkeypatch.setattr(tasks, "_run_analysis", fake)
    u = uuid.uuid4()
    when = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    assert tasks.analyze_person.apply(args=[str(u), "correction", when.isoformat()]).get() == {"outcome": "rules_only"}
    assert tasks.analyze_person.apply(args=[str(u), "refresh"]).get() == {"outcome": "rules_only"}
    assert seen == [(u, "correction", when), (u, "refresh", None)]
    task = app.tasks["health_body.analyze_person"]
    assert TransientError in task.autoretry_for and task.max_retries == 8


def test_insights_adiados_pedem_uma_rodada_nova_depois_do_intervalo(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(user_id: uuid.UUID, trigger: str, requested_at: object) -> dict[str, object]:
        return {"outcome": "rules_only", "insights_retry_in": 42}

    asked: list[dict[str, object]] = []
    monkeypatch.setattr(tasks, "_run_analysis", fake)
    monkeypatch.setattr(tasks.analyze_person, "apply_async", lambda **kw: asked.append(kw))
    u = str(uuid.uuid4())
    tasks.analyze_person.run(u, "consent", None)
    assert asked == [{"args": [u, "refresh", None], "countdown": 43}]


def test_configuracao_dos_insights(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tasks.settings, "llm_provider", "none")
    assert tasks._insights_config() is None
    monkeypatch.setattr(tasks.settings, "llm_provider", "fake")
    monkeypatch.setattr(tasks.settings, "llm_deployment", "gpt-4.1")
    monkeypatch.setattr(tasks.settings, "llm_fallback_deployment", "gpt-4.1-maior")
    monkeypatch.setattr(tasks.settings, "insights_min_interval_seconds", 120)
    cfg = tasks._insights_config()
    assert cfg is not None and (cfg.model, cfg.fallback_model, cfg.min_interval_seconds) == (
        "gpt-4.1",
        "gpt-4.1-maior",
        120,
    )
    monkeypatch.setattr(tasks.settings, "insights_deployment", "gpt-4.1-insights")
    assert tasks._insights_config().model == "gpt-4.1-insights"  # type: ignore[union-attr]
    monkeypatch.setattr(tasks.settings, "insights_enabled", False)
    assert tasks._insights_config() is None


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
            return type("D", (), {"db": object()})()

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
    purged: list[object] = []

    async def fake_purge_due(deps: object, **_: object) -> int:
        purged.append(deps)
        return 0

    monkeypatch.setattr(tasks, "purge_due", fake_purge_due)
    export = (uuid.uuid4(), uuid.uuid4())
    exports: list[tuple[str, str]] = []

    async def fake_sweep_exports(_deps: object, **_: object) -> list[tuple[uuid.UUID, uuid.UUID]]:
        return [export]

    monkeypatch.setattr(tasks, "sweep_exports", fake_sweep_exports)
    monkeypatch.setattr(tasks.export_data, "delay", lambda u, e: exports.append((u, e)))
    everyone = [uuid.uuid4()]
    versions: list[int] = []

    async def fake_rollout(_db: object, version: int) -> list[uuid.UUID]:
        versions.append(version)
        return everyone

    analyses: list[tuple[str, str]] = []
    monkeypatch.setattr(tasks, "rollout", fake_rollout)
    monkeypatch.setattr(tasks, "request_analysis", lambda u, t: analyses.append((u, t)))
    monkeypatch.setattr(tasks.process_document, "delay", lambda u, d: queued.append((u, d)))
    monkeypatch.setattr(tasks.read_document, "delay", lambda u, d: reads.append((u, d)))
    assert tasks.sweep_documents.apply().get() == 3
    assert queued == [(str(u), str(d)) for u, d in stuck]
    assert reads == [(str(u), str(d)) for u, d in reading]
    # Fase 6 (D7): a varredura também roda o fim da guarda.
    assert len(purged) == 1
    # Fase 6 (D1): e devolve à fila a exportação parada.
    assert exports == [(str(export[0]), str(export[1]))]
    # Fase 4 (D11): a versão atual das regras reanalisa quem tem documento pronto, uma vez.
    assert versions == [tasks.load_rules().version]
    assert analyses == [(str(everyone[0]), "rules_changed")]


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


async def test_analise_com_dependencias_reais(monkeypatch: pytest.MonkeyPatch) -> None:
    import base64
    import os

    from conftest import _ENV, _need

    _need("HB_WORKER_DATABASE_URL", "HB_S3_ENDPOINT_URL", "HB_S3_ACCESS_KEY", "HB_S3_SECRET_KEY")
    for name, value in _ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HB_STORAGE_KEK", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("HB_DATA_ENCRYPTION_KEY", base64.b64encode(os.urandom(32)).decode())
    from health_body_worker.config import Settings

    monkeypatch.setattr(tasks.settings, "worker_database_url", Settings().worker_database_url)
    # Pessoa que não existe mais (conta excluída depois do pedido): termina sem gravar nada e sem erro.
    assert await tasks._run_analysis(uuid.uuid4(), "refresh", None) == {"outcome": "gone"}


def test_exportar_recebe_so_ids_e_tenta_de_novo(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def fake(user_id: uuid.UUID, export_id: uuid.UUID) -> str:
        seen.append((user_id, export_id))
        return "ready"

    monkeypatch.setattr(tasks, "_run_export", fake)
    u, e = uuid.uuid4(), uuid.uuid4()
    assert tasks.export_data.apply(args=[str(u), str(e)]).get() == "ready"
    assert seen == [(u, e)]
    task = app.tasks["health_body.build_export"]
    assert TransientError in task.autoretry_for and task.max_retries == 5


async def test_exportar_com_dependencias_reais(monkeypatch: pytest.MonkeyPatch) -> None:
    import base64
    import os

    from conftest import _ENV, _need

    _need("HB_WORKER_DATABASE_URL", "HB_S3_ENDPOINT_URL", "HB_S3_ACCESS_KEY", "HB_S3_SECRET_KEY")
    for name, value in _ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HB_STORAGE_KEK", base64.b64encode(os.urandom(32)).decode())
    from health_body_worker.config import Settings

    monkeypatch.setattr(tasks.settings, "worker_database_url", Settings().worker_database_url)
    monkeypatch.delenv("HB_DATA_ENCRYPTION_KEY", raising=False)
    with pytest.raises(RuntimeError, match="HB_DATA_ENCRYPTION_KEY"):
        await tasks._run_export(uuid.uuid4(), uuid.uuid4())
    monkeypatch.setenv("HB_DATA_ENCRYPTION_KEY", base64.b64encode(os.urandom(32)).decode())
    # Pedido que não existe (conta excluída depois do pedido): termina sem gravar nada e sem erro.
    assert await tasks._run_export(uuid.uuid4(), uuid.uuid4()) == "skipped"


def test_apagar_objetos_da_conta_recebe_so_o_id(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[uuid.UUID] = []

    async def fake(user_id: uuid.UUID) -> int:
        seen.append(user_id)
        return 3

    monkeypatch.setattr(tasks, "_run_account_objects", fake)
    u = uuid.uuid4()
    assert tasks.account_objects.apply(args=[str(u)]).get() == 3
    assert seen == [u]
    task = app.tasks["health_body.delete_account_objects"]
    assert TransientError in task.autoretry_for and task.max_retries == 12


async def test_apagar_objetos_com_dependencias_reais(monkeypatch: pytest.MonkeyPatch) -> None:
    import base64
    import os

    from conftest import _ENV, _need

    _need("HB_WORKER_DATABASE_URL", "HB_S3_ENDPOINT_URL", "HB_S3_ACCESS_KEY", "HB_S3_SECRET_KEY")
    for name, value in _ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HB_STORAGE_KEK", base64.b64encode(os.urandom(32)).decode())
    from health_body_worker.config import Settings

    monkeypatch.setattr(tasks.settings, "worker_database_url", Settings().worker_database_url)
    assert await tasks._run_account_objects(uuid.uuid4()) == 0
