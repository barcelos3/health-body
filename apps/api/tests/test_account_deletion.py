"""Exclusão da conta (Fase 6, PR 4, D2): confirmação forte, nada da pessoa em nenhuma tabela, recibo pseudônimo.

Banco, Redis e armazenamento reais; a fila do worker é falsa (a remoção dos objetos pelo worker tem teste próprio).
"""

import uuid
from collections.abc import Callable

import pytest
from conftest import PASSWORD, Api, plain_body
from sqlalchemy import text
from test_documents_api import _pdf, _stored
from test_mfa import activate_user, clock  # noqa: F401 - `clock` é a fixture do relógio do TOTP

from health_body_api.routers_delete import receipt_subject
from health_body_api.storage import ObjectStore, document_key

pytestmark = pytest.mark.db

DELETE = "/v1/me/delete"


async def _user(api: Api) -> tuple[str, dict[str, str], uuid.UUID]:
    email = await api.make_user()
    return email, api.bearer(await api.login_ok(email)), await api.user_id(email)


async def _left(api: Api, user: uuid.UUID) -> dict[str, int]:
    """Linhas da pessoa em cada tabela com `user_id` (e a própria conta), lidas como dono do banco."""
    found: dict[str, int] = {}
    async with api.admin.begin() as conn:
        tables = (
            await conn.execute(
                text(
                    "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' "
                    "AND column_name = 'user_id' AND table_name IN (SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public')"
                )
            )
        ).scalars()
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user)})
        for table in list(tables):
            n = (await conn.execute(text(f'SELECT count(*) FROM "{table}" WHERE user_id = :u'), {"u": user})).scalar()  # noqa: S608
            if n:
                found[table] = int(n or 0)
        if (await conn.execute(text("SELECT count(*) FROM users WHERE id = :u"), {"u": user})).scalar():
            found["users"] = 1
    return found


async def _receipt(api: Api, user: uuid.UUID) -> object:
    subject = receipt_subject(api.settings.ip_hash_key.get_secret_value(), user)  # type: ignore[union-attr]
    async with api.admin.begin() as conn:
        row = (await conn.execute(text("SELECT * FROM deletion_receipts WHERE subject = :s"), {"s": subject})).first()
        await conn.execute(text("DELETE FROM deletion_receipts WHERE subject = :s"), {"s": subject})
    return row


async def test_exclui_tudo_deixa_so_o_recibo_e_confirma_por_email(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    email, h, user = await _user(api)
    await _stored(api, h, _pdf())
    await api.http.put("/v1/me/profile", json={"height_cm": 170}, headers=h)
    assert (await api.http.post("/v1/me/exports", json={"password": PASSWORD}, headers=h)).status_code == 202
    assert await _left(api, user)  # antes, a pessoa está em várias tabelas

    r = await api.http.post(DELETE, json={"password": PASSWORD, "confirmation": "EXCLUIR"}, headers=h)
    assert r.status_code == 204, r.text
    assert "hb_refresh=" in r.headers["set-cookie"] and "Max-Age=0" in r.headers["set-cookie"]
    assert await _left(api, user) == {}  # nenhuma linha, inclusive a trilha de auditoria
    receipt = await _receipt(api, user)
    assert receipt is not None and receipt.documents == 1  # type: ignore[attr-defined]
    assert set(receipt._mapping) == {"id", "subject", "documents", "deleted_at"}  # type: ignore[attr-defined]
    assert api.queue.account_objects == [user]  # type: ignore[attr-defined]

    # A sessão acabou junto com a conta, e não dá mais para entrar.
    assert (await api.http.get("/v1/me", headers=h)).status_code == 401
    assert (await api.login(email)).status_code == 401
    mail = api.mailer.to(email)[-1]
    assert mail["Subject"] == "Sua conta no Health Body foi excluída"
    assert "foram excluídos" in plain_body(mail) and "http" not in plain_body(mail)


async def test_sem_fila_a_api_apaga_os_objetos(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    api.queue.fail = True  # type: ignore[attr-defined]
    _, h, user = await _user(api)
    doc = await _stored(api, h, _pdf())
    store: ObjectStore = api.store  # type: ignore[attr-defined]
    assert await store.size_of(store.documents, document_key(user, doc)) is not None
    r = await api.http.post(DELETE, json={"password": PASSWORD, "confirmation": "EXCLUIR"}, headers=h)
    assert r.status_code == 204
    assert await store.size_of(store.documents, document_key(user, doc)) is None
    await _receipt(api, user)


async def test_senha_errada_e_palavra_errada_nao_excluem(api: Api) -> None:
    _, h, user = await _user(api)
    wrong = await api.http.post(DELETE, json={"password": "outra-senha-qualquer", "confirmation": "EXCLUIR"}, headers=h)
    assert wrong.status_code == 400 and wrong.json()["code"] == "invalid_current_password"
    for word in ("excluir", "EXCLUIR ", "", None):
        r = await api.http.post(DELETE, json={"password": PASSWORD, "confirmation": word}, headers=h)
        assert r.status_code == 422, word
    assert (await api.http.post(DELETE, json={"password": PASSWORD}, headers=h)).status_code == 422
    assert (await api.http.post(DELETE, json={"password": PASSWORD, "confirmation": "EXCLUIR"})).status_code == 401
    assert (await api.http.get("/v1/me", headers=h)).status_code == 200
    assert "users" in await _left(api, user)


async def test_erros_de_senha_travam_como_na_troca_de_senha(make_api: Callable[..., Api]) -> None:
    api = make_api(reauth_attempts_limit=2)
    _, h, _ = await _user(api)
    for _ in range(2):
        await api.http.post(DELETE, json={"password": "errada-errada", "confirmation": "EXCLUIR"}, headers=h)
    r = await api.http.post(DELETE, json={"password": PASSWORD, "confirmation": "EXCLUIR"}, headers=h)
    assert r.status_code == 429 and r.json()["code"] == "reauth_locked"


async def test_com_verificacao_em_duas_etapas_exige_o_codigo(api: Api) -> None:
    mfa = await activate_user(api)
    h = api.bearer(mfa.token)
    user = await api.user_id(mfa.email)
    body = {"password": PASSWORD, "confirmation": "EXCLUIR"}
    missing = await api.http.post(DELETE, json=body, headers=h)
    assert missing.status_code == 400 and missing.json()["code"] == "mfa_required"
    bad = await api.http.post(DELETE, json={**body, "code": "000000"}, headers=h)
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_code"
    both = await api.http.post(
        DELETE, json={**body, "code": mfa.next_code(), "recovery_code": mfa.recovery[0]}, headers=h
    )
    assert both.status_code == 422
    ok = await api.http.post(DELETE, json={**body, "recovery_code": mfa.recovery[0]}, headers=h)
    assert ok.status_code == 204, ok.text
    assert await _left(api, user) == {}
    await _receipt(api, user)


async def test_recibo_nao_leva_a_pessoa_sem_a_chave() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    assert receipt_subject("chave", a) == receipt_subject("chave", a)
    assert receipt_subject("chave", a) != receipt_subject("chave", b)
    assert receipt_subject("chave", a) != receipt_subject("outra", a)
    assert a.bytes not in receipt_subject("chave", a) and len(receipt_subject("chave", a)) == 32


async def test_funcao_so_exclui_a_propria_pessoa(api: Api) -> None:
    from sqlalchemy.exc import DBAPIError

    _, _, a = await _user(api)
    _, _, b = await _user(api)
    with pytest.raises(DBAPIError, match="só a própria pessoa"):
        async with api.db.session(a) as s:
            await s.execute(text("SELECT delete_account(:u, :s)"), {"u": b, "s": b"x" * 32})
    with pytest.raises(DBAPIError, match="permission denied"):
        async with api.db.session(a) as s:
            await s.execute(text("SELECT * FROM deletion_receipts"))
    assert "users" in await _left(api, b)


async def test_limites_da_pessoa_somem_do_redis(api: Api) -> None:
    email, _, user = await _user(api)
    limiter = api.app.state.limiter
    await limiter.register_reauth_failure(user)
    await limiter.register_mfa_failure(user)
    await limiter.forget(user, email)
    assert await limiter.reauth_blocked_for(user) == 0 and await limiter.count("reauth_fail", str(user)) == 0
    assert await limiter.count("mfa_fail", str(user)) == 0


async def test_fila_celery_publica_so_o_id_da_pessoa(monkeypatch: pytest.MonkeyPatch) -> None:
    from health_body_api.config import Settings
    from health_body_api.queue import CeleryQueue

    queue = CeleryQueue(Settings(_env_file=None), "redis://127.0.0.1:1/0")
    sent: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(queue._app, "send_task", lambda name, args, **kw: sent.append((name, args)))
    u = uuid.uuid4()
    await queue.enqueue_account_objects(u)
    assert sent == [("health_body.delete_account_objects", [str(u)])]
