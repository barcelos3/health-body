from health_body_worker import __version__
from health_body_worker.celery_app import app
from health_body_worker.tasks import build_pong, ping


def test_build_pong() -> None:
    assert build_pong() == {"status": "ok", "version": __version__}


def test_ping_roda_localmente_sem_broker() -> None:
    result = ping.apply()
    assert result.successful()
    assert result.get() == build_pong()


def test_tarefa_registrada_com_nome_estavel() -> None:
    assert "health_body.ping" in app.tasks


def test_configuracao_de_confiabilidade() -> None:
    assert app.conf.task_acks_late is True
    assert app.conf.accept_content == ["json"]
