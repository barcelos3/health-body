"""Fim da guarda dos dados de saúde depois de revogar o consentimento (Fase 6, PR 1, D7).

Quem revogou há mais de 30 dias e não aceitou de novo tem os dados de saúde apagados: documentos (e, em cascata,
exames, resultados e eventos), notas, os dados de saúde do perfil e os objetos do armazenamento. A conta e o histórico
de consentimentos ficam. Quem ainda está no prazo, ou aceitou de novo, não é tocado.
"""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from conftest import Person

from health_body_api.config import Settings as ApiSettings
from health_body_api.db import Database
from health_body_api.security.keys import KeyRing
from health_body_api.storage import ObjectStore, document_key
from health_body_worker.pipeline import Deps, TransientError, delete_account_objects, purge_due


class _Unused:
    async def __call__(self, *_: Any, **__: Any) -> Any:  # pragma: no cover - a varredura não usa
        raise AssertionError("não deveria ser chamado")


@pytest.fixture
def deps(worker_db: Database, api_settings: ApiSettings) -> Deps:
    return Deps(
        db=worker_db,
        store=ObjectStore(api_settings),
        ring=KeyRing.from_settings(api_settings),
        inspect=_Unused(),
        scan=_Unused(),
        api=api_settings,
        publish=_Unused(),
    )


async def _with_health_data(person: Person) -> tuple[uuid.UUID, str]:
    """Um documento guardado (objeto no armazenamento e na quarentena), uma nota e o perfil preenchido."""
    doc = await person.add_document(b"%PDF-1.7 sintetico", status="uploaded")
    key = document_key(person.id, doc)
    await person.store.write(person.store.documents, key, b"cifrado")
    await person.sql("UPDATE documents SET status = 'stored', storage_key = :k WHERE id = :d", k=key, d=doc)
    await person.sql(
        "INSERT INTO score_snapshots (user_id, collected_at, score, coverage, rules_version) "
        "VALUES (:u, '2026-12-12', 80, 3, 2)",
        u=person.id,
    )
    await person.sql(
        "INSERT INTO profiles (user_id, sex_at_birth, height_cm, weight_kg) VALUES (:u, 'female', 165, 62.5)",
        u=person.id,
    )
    await person.sql(
        "INSERT INTO processing_events (document_id, user_id, stage, status) VALUES (:d, :u, 'store', 'done')",
        d=doc,
        u=person.id,
    )
    return doc, key


async def _revoke(person: Person, days_ago: int) -> None:
    """Revogação há N dias, com o agendamento que a API grava (vence 30 dias depois)."""
    await person.sql(
        "UPDATE consents SET revoked_at = now() - make_interval(days => :d) WHERE type = 'health_data'", d=days_ago
    )
    await person.sql(
        "INSERT INTO health_data_purges (user_id, due_at) "
        "VALUES (:u, now() - make_interval(days => :d) + interval '30 days')",
        u=person.id,
        d=days_ago,
    )


async def _exists(store: ObjectStore, bucket: str, key: str) -> bool:
    return await store.size_of(bucket, key) is not None


async def test_apaga_os_dados_de_saude_vencidos_e_os_objetos(deps: Deps, make_person: Callable[..., Any]) -> None:
    due = await make_person()
    doc, key = await _with_health_data(due)
    quarantine = (await due.document(doc)).quarantine_key  # type: ignore[attr-defined]
    await _revoke(due, days_ago=31)

    assert await purge_due(deps) >= 1

    assert await due.document(doc) is None
    assert await due.sql("SELECT 1 FROM processing_events WHERE document_id = :d", d=doc) == []
    assert await due.sql("SELECT 1 FROM score_snapshots") == []
    profile = (await due.sql("SELECT sex_at_birth, height_cm, weight_kg, timezone FROM profiles"))[0]
    assert (profile.sex_at_birth, profile.height_cm, profile.weight_kg) == (None, None, None)  # type: ignore[attr-defined]
    assert profile.timezone == "America/Sao_Paulo"  # type: ignore[attr-defined]  # não é dado de saúde
    assert not await _exists(deps.store, deps.store.documents, key)
    assert not await _exists(deps.store, deps.store.quarantine, quarantine)
    # A conta, a chave e o histórico de consentimentos ficam; a auditoria registra.
    assert await due.sql("SELECT 1 FROM users WHERE id = :u", u=due.id) != []
    assert await due.sql("SELECT 1 FROM user_keys WHERE user_id = :u", u=due.id) != []
    assert await due.sql("SELECT 1 FROM consents WHERE type = 'health_data'") != []
    audit = await due.sql(
        "SELECT actor, action, resource FROM audit_logs WHERE action = 'health_data_purged' AND user_id = :u", u=due.id
    )
    assert [(a.actor, a.resource) for a in audit] == [("system", "1 documentos")]  # type: ignore[attr-defined]
    assert (await due.sql("SELECT purged_at FROM health_data_purges WHERE user_id = :u", u=due.id))[
        0
    ].purged_at is not None  # type: ignore[attr-defined]

    # De novo: nada a fazer, nem um segundo registro na auditoria.
    await purge_due(deps)
    assert (
        len(await due.sql("SELECT 1 FROM audit_logs WHERE action = 'health_data_purged' AND user_id = :u", u=due.id))
        == 1
    )


async def test_no_prazo_ou_aceito_de_novo_nao_apaga(deps: Deps, make_person: Callable[..., Any]) -> None:
    waiting = await make_person()
    w_doc, w_key = await _with_health_data(waiting)
    await _revoke(waiting, days_ago=10)

    back = await make_person()
    b_doc, _ = await _with_health_data(back)
    await _revoke(back, days_ago=31)
    # Aceitou de novo e o agendamento ficou (a API apaga; aqui o banco se protege sozinho).
    await back.sql("INSERT INTO consents (user_id, type, version) VALUES (:u, 'health_data', '2026-12')", u=back.id)

    await purge_due(deps)

    assert await waiting.document(w_doc) is not None
    assert await _exists(deps.store, deps.store.documents, w_key)
    assert await back.document(b_doc) is not None
    assert await back.sql("SELECT 1 FROM health_data_purges WHERE user_id = :u", u=back.id) == []
    assert (
        await back.sql("SELECT 1 FROM audit_logs WHERE action = 'health_data_purged' AND user_id = :u", u=back.id) == []
    )


async def test_a_funcao_so_apaga_quem_venceu(worker_db: Database, make_person: Callable[..., Any]) -> None:
    """O worker não consegue apagar quem não venceu, mesmo chamando a função direto com o id."""
    person = await make_person()
    doc, _ = await _with_health_data(person)
    async with worker_db.session() as s:
        from sqlalchemy import text

        assert (await s.execute(text("SELECT * FROM purge_health_data(:u)"), {"u": person.id})).all() == []
    assert await person.document(doc) is not None


async def test_conta_excluida_perde_a_pasta_nos_tres_buckets(deps: Deps) -> None:
    """Fase 6 (D2): a API já apagou a conta e a chave; o worker tira os objetos cifrados que sobraram."""
    user, other = uuid.uuid4(), uuid.uuid4()
    store = deps.store
    keys = [(store.quarantine, f"{user}/a"), (store.documents, f"{user}/b"), (store.exports, f"{user}/c.zip")]
    for bucket, key in keys:
        await store.write(bucket, key, b"cifrado")
    await store.write(store.documents, f"{other}/d", b"de outra pessoa")
    assert await delete_account_objects(deps, user) == 3
    for bucket, key in keys:
        assert not await _exists(store, bucket, key)
    assert await _exists(store, store.documents, f"{other}/d")
    assert await delete_account_objects(deps, user) == 0  # de novo: nada a fazer, sem erro
    await store.delete(store.documents, f"{other}/d")


async def test_armazenamento_fora_do_ar_tenta_de_novo(deps: Deps) -> None:
    from botocore.exceptions import EndpointConnectionError

    async def down(_bucket: str, _prefix: str) -> int:
        raise EndpointConnectionError(endpoint_url="http://armazenamento")

    deps.store.delete_prefix = down  # type: ignore[method-assign]
    with pytest.raises(TransientError):
        await delete_account_objects(deps, uuid.uuid4())
