"""Progresso em tempo real (SSE, Fase 2, PR 6): o que já aconteceu, o que acontece durante a conexão, retomada,
isolamento entre pessoas e fim do fluxo quando a sessão acaba. Redis, banco e armazenamento reais."""

import asyncio
import json
from collections.abc import Callable

import pytest
from conftest import Api
from test_documents_api import _pdf, _start, _upload, _user

pytestmark = pytest.mark.db


def _events(body: str) -> list[dict[str, object]]:
    out = []
    for block in body.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if lines.get("event") == "progress":
            data = json.loads(lines["data"])
            assert str(data["id"]) == lines["id"]
            out.append(data)
    return out


def _quick(doc_api: Callable[..., Api]) -> Api:
    return doc_api(events_max_seconds=2, events_heartbeat_seconds=1)


async def test_retoma_do_banco_e_traz_so_o_que_e_da_pessoa(doc_api: Callable[..., Api]) -> None:
    api = _quick(doc_api)
    a, b = await _user(api), await _user(api)
    doc = await _upload(api, a, _pdf())
    await _start(api, b, _pdf("da-outra-pessoa"))
    r = await api.http.get("/v1/documents/events", params={"after": 0}, headers=a)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-store"
    got = _events(r.text)
    assert [(e["document_id"], e["stage"], e["status"]) for e in got] == [
        (doc, "upload", "started"),
        (doc, "upload", "done"),
    ]
    assert "laudo" not in r.text  # nada do nome do arquivo
    assert r.text.startswith("retry: 3000") and 'event: end\ndata: {"reason":"timeout"}' in r.text
    # Last-Event-ID: só o que veio depois.
    resumed = await api.http.get("/v1/documents/events", headers={**a, "Last-Event-ID": str(got[0]["id"])})
    assert [e["id"] for e in _events(resumed.text)] == [got[1]["id"]]


async def test_evento_novo_chega_durante_a_conexao(doc_api: Callable[..., Api]) -> None:
    api = _quick(doc_api)
    h = await _user(api)
    other = await _user(api)

    async def later() -> str:
        await asyncio.sleep(0.4)
        await _start(api, other, _pdf("outra"))  # outra pessoa: não pode aparecer
        return str((await _start(api, h, _pdf())).json()["document"]["id"])

    stream, doc = await asyncio.gather(api.http.get("/v1/documents/events", headers=h), later())
    got = _events(stream.text)
    assert [(e["document_id"], e["status"]) for e in got] == [(doc, "started")]
    assert ": vivo" in stream.text  # sinal de vida


async def test_sem_retomada_so_eventos_novos(doc_api: Callable[..., Api]) -> None:
    api = _quick(doc_api)
    h = await _user(api)
    await _upload(api, h, _pdf())
    r = await api.http.get("/v1/documents/events", headers=h)
    assert _events(r.text) == []


async def test_sessao_encerrada_termina_o_fluxo(doc_api: Callable[..., Api]) -> None:
    api = doc_api(events_max_seconds=5, events_heartbeat_seconds=1)
    email = await api.make_user()
    h = api.bearer(await api.login_ok(email))

    async def end_session() -> None:
        await asyncio.sleep(0.3)
        assert (await api.http.post("/v1/auth/logout-all", headers=h)).status_code == 204

    stream, _ = await asyncio.gather(api.http.get("/v1/documents/events", headers=h), end_session())
    assert 'event: end\ndata: {"reason":"session_ended"}' in stream.text


async def test_sem_login_nao_conecta(doc_api: Callable[..., Api]) -> None:
    api = _quick(doc_api)
    assert (await api.http.get("/v1/documents/events")).status_code == 401
    h = await _user(api)
    assert (await api.http.get("/v1/documents/events", params={"after": -1}, headers=h)).status_code == 422


async def test_mensagens_fora_de_ordem_chegam_todas(doc_api: Callable[..., Api]) -> None:
    """API e worker publicam em paralelo: um id menor pode chegar depois de um maior e ainda é novo."""
    from health_body_api import events

    api = _quick(doc_api)
    h = await _user(api)
    doc = (await _start(api, h, _pdf())).json()["document"]["id"]
    user_id = await api.user_id((await api.http.get("/v1/me", headers=h)).json()["email"])
    base = (await api.http.get("/v1/documents/events", params={"after": 0}, headers=h)).text
    first = max(e["id"] for e in _events(base))  # type: ignore[type-var]

    async def publish_reversed() -> None:
        await asyncio.sleep(0.4)
        import uuid
        from datetime import UTC, datetime

        msgs = [
            events.payload(first + n, uuid.UUID(doc), "scan", s, None, datetime.now(UTC))
            for n, s in ((2, "started"), (1, "x"))
        ]
        await events.publish(api.app.state.redis, api.settings.events_prefix, user_id, msgs)

    stream, _ = await asyncio.gather(api.http.get("/v1/documents/events", headers=h), publish_reversed())
    assert [e["id"] for e in _events(stream.text)] == [first + 2, first + 1]


async def test_evento_de_analise_chega_sem_id(doc_api: Callable[..., Api]) -> None:
    """Fase 4: o worker avisa que a análise mudou; vai como `event: analysis`, sem id (não volta pelo banco)."""
    from health_body_api import events

    api = _quick(doc_api)
    h = await _user(api)
    user_id = await api.user_id((await api.http.get("/v1/me", headers=h)).json()["email"])

    async def publish() -> None:
        await asyncio.sleep(0.4)
        msg = {"kind": "analysis", "status": "updated", "critical": 1, "rules_version": 1}
        await events.publish(api.app.state.redis, api.settings.events_prefix, user_id, [msg])

    stream, _ = await asyncio.gather(api.http.get("/v1/documents/events", headers=h), publish())
    assert 'event: analysis\ndata: {"kind":"analysis","status":"updated","critical":1,"rules_version":1}' in stream.text
