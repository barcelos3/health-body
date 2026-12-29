"""Análise (Fase 4, PR 5): RLS, privilégios mínimos, restrições dos insights, gatilho e a visão `analyte_series`.

Roda contra o PostgreSQL real com os papéis da aplicação (hb_app e hb_worker), nunca com o dono.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine
from test_exams_rls import _document, _exam  # o pytest põe tests/ no caminho (modo prepend)
from test_exams_rls import two_people as _two_people

from health_body_api.db import Database

pytestmark = pytest.mark.db
two_people = _two_people


async def _observation(db: Database, user: uuid.UUID) -> uuid.UUID:
    async with db.session(user) as s:
        return uuid.UUID(str((await s.execute(text("SELECT id FROM observations LIMIT 1"))).scalar_one()))


async def _run(db: Database, user: uuid.UUID) -> uuid.UUID:
    async with db.session(user) as s:
        row = await s.execute(
            text(
                "INSERT INTO analysis_runs (user_id, trigger, rules_version, outcome) "
                "VALUES (:u, 'exam_confirmed', 1, 'insights') RETURNING id"
            ),
            {"u": user},
        )
        return uuid.UUID(str(row.scalar_one()))


async def _insight(db: Database, user: uuid.UUID, run: uuid.UUID, evidence: list[uuid.UUID], **over: object) -> None:
    values = {
        "u": user,
        "r": run,
        "scope": "analyte",
        "a": "glicose-jejum",
        "sev": "info",
        "t": "Glicose estável",
        "b": "A glicose ficou dentro da faixa.",
        "ev": evidence,
        **over,
    }
    async with db.session(user) as s:
        await s.execute(
            text(
                "INSERT INTO insights (user_id, analysis_run_id, scope, analyte_slug, severity, title, body, "
                "evidence_observation_ids, rules_version) VALUES (:u, :r, :scope, :a, :sev, :t, :b, :ev, 1)"
            ),
            values,
        )


async def _setup(app_db: Database, worker_db: Database, user: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    doc = await _document(app_db, user)
    exam = await _exam(worker_db, user, doc)
    return doc, exam, await _observation(worker_db, user)


async def test_worker_grava_a_analise_e_cada_pessoa_ve_so_a_sua(
    app_db: Database, worker_db: Database, two_people: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = two_people
    _, _, obs = await _setup(app_db, worker_db, a)
    async with worker_db.session(a) as s:
        await s.execute(
            text(
                "UPDATE observations SET status = 'normal', status_side = NULL, status_reason = NULL, "
                "rules_version = 1 WHERE id = :o"
            ),
            {"o": obs},
        )
        for category in (None, "glicose"):
            await s.execute(
                text(
                    "INSERT INTO score_snapshots (user_id, collected_at, category, score, coverage, rules_version, "
                    "top_observation_ids) VALUES (:u, '2026-03-15', :c, 100, 1, 1, :top)"
                ),
                {"u": a, "c": category, "top": [obs]},
            )
    await _insight(worker_db, a, await _run(worker_db, a), [obs])
    for table in ("score_snapshots", "analysis_runs", "insights"):
        async with app_db.session(a) as s:
            assert (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar() >= 1  # noqa: S608
        async with app_db.session(b) as s:
            assert (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar() == 0  # noqa: S608
        async with worker_db.session() as s:
            assert (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar() == 0  # noqa: S608
    with pytest.raises(DBAPIError, match="row-level security"):
        async with worker_db.session(b) as s:  # o worker declarando B não grava nota para A
            await s.execute(
                text(
                    "INSERT INTO score_snapshots (user_id, collected_at, coverage, rules_version) "
                    "VALUES (:a, '2026-03-15', 0, 1)"
                ),
                {"a": a},
            )
    with pytest.raises(DBAPIError, match="uq_score_snapshots_day"):
        async with worker_db.session(a) as s:  # uma nota geral por data (a categoria nula também conta)
            await s.execute(
                text(
                    "INSERT INTO score_snapshots (user_id, collected_at, coverage, rules_version) "
                    "VALUES (:a, '2026-03-15', 0, 1)"
                ),
                {"a": a},
            )


async def test_api_so_le_a_analise_e_apaga_insights(
    app_db: Database, worker_db: Database, two_people: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = two_people
    _, _, obs = await _setup(app_db, worker_db, a)
    await _insight(worker_db, a, await _run(worker_db, a), [obs])
    for stmt in (
        "UPDATE observations SET status = 'critical'",
        "INSERT INTO score_snapshots (user_id, collected_at, coverage, rules_version) "
        "VALUES (app_current_user_id(), '2026-01-01', 0, 1)",
        "INSERT INTO analysis_runs (user_id, trigger, rules_version, outcome) "
        "VALUES (app_current_user_id(), 'refresh', 1, 'rules_only')",
        "UPDATE insights SET body = 'outro'",
        "DELETE FROM score_snapshots",
        "DELETE FROM analysis_runs",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with app_db.session(a) as s:
                await s.execute(text(stmt))
    async with app_db.session(b) as s:  # B não apaga os de A
        await s.execute(text("DELETE FROM insights"))
    async with app_db.session(a) as s:
        assert (await s.execute(text("SELECT count(*) FROM insights"))).scalar() == 1
        await s.execute(text("DELETE FROM insights"))  # desligar os insights apaga os já escritos (D2)
        assert (await s.execute(text("SELECT count(*) FROM insights"))).scalar() == 0
    with pytest.raises(DBAPIError, match="permission denied"):
        async with worker_db.session(a) as s:  # o worker não muda o que a pessoa leu no laudo
            await s.execute(text("UPDATE observations SET value_text = '1'"))


@pytest.mark.parametrize(
    ("over", "constraint"),
    [
        ({"ev": []}, "insight_has_evidence"),
        ({"b": "x" * 281}, "insight_body_length"),
        ({"t": ""}, "insight_title_length"),
        ({"sev": "critical"}, "insight_severity_valid"),  # o aviso crítico é texto fixo, nunca insight
        ({"scope": "overall"}, "insight_analyte_scope"),  # geral não aponta um analito
        ({"a": None}, "insight_analyte_scope"),
    ],
)
async def test_insight_sem_evidencia_ou_fora_do_formato_e_recusado(
    app_db: Database,
    worker_db: Database,
    two_people: tuple[uuid.UUID, uuid.UUID],
    over: dict[str, object],
    constraint: str,
) -> None:
    a, _ = two_people
    _, _, obs = await _setup(app_db, worker_db, a)
    run = await _run(worker_db, a)
    with pytest.raises(DBAPIError, match=constraint):
        await _insight(worker_db, a, run, [obs], **over)


async def test_resultado_apagado_leva_os_insights_que_o_citavam(
    app_db: Database, worker_db: Database, two_people: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = two_people
    doc, _, obs = await _setup(app_db, worker_db, a)
    other_doc, _, other_obs = await _setup(app_db, worker_db, b)
    run_a, run_b = await _run(worker_db, a), await _run(worker_db, b)
    await _insight(worker_db, a, run_a, [obs])
    await _insight(worker_db, a, run_a, [uuid.uuid4()], t="Sem relação")
    await _insight(worker_db, b, run_b, [other_obs])
    async with app_db.session(a) as s:  # a API exclui o documento: a cascada apaga exame e resultados
        await s.execute(text("DELETE FROM documents WHERE id = :d"), {"d": doc})
    async with worker_db.session(a) as s:
        titles = (await s.execute(text("SELECT title FROM insights"))).scalars().all()
    assert titles == ["Sem relação"]
    async with worker_db.session(b) as s:  # os de B ficam
        assert (await s.execute(text("SELECT count(*) FROM insights"))).scalar() == 1
    assert other_doc


async def test_serie_so_com_exame_pronto_com_data_e_numero(
    app_db: Database, worker_db: Database, migrator_engine: AsyncEngine, two_people: tuple[uuid.UUID, uuid.UUID]
) -> None:
    a, b = two_people
    _, exam, obs = await _setup(app_db, worker_db, a)
    async with app_db.session(a) as s:
        rows = (await s.execute(text("SELECT observation_id, category, value, lab_name FROM analyte_series"))).all()
    assert [(r.observation_id, r.category, float(r.value), r.lab_name) for r in rows] == [(obs, "glicose", 92.0, "Lab")]
    async with app_db.session(b) as s:  # a visão respeita a RLS de quem consulta
        assert (await s.execute(text("SELECT count(*) FROM analyte_series"))).scalar() == 0
    async with migrator_engine.begin() as conn:  # exame em revisão sai da série; sem número também
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(a)})
        await conn.execute(text("UPDATE exams SET status = 'review' WHERE id = :e"), {"e": exam})
    async with worker_db.session(a) as s:
        assert (await s.execute(text("SELECT count(*) FROM analyte_series"))).scalar() == 0
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(a)})
        await conn.execute(text("UPDATE exams SET status = 'ready' WHERE id = :e"), {"e": exam})
        await conn.execute(text("UPDATE observations SET unit_canonical_value = NULL WHERE id = :o"), {"o": obs})
    async with worker_db.session(a) as s:
        assert (await s.execute(text("SELECT count(*) FROM analyte_series"))).scalar() == 0
