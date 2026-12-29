"""Análise no banco (Fase 4, PR 6): a série sintética de 5 coletas entra pelo banco e sai com status e notas.

Banco real, com o papel do worker (hb_worker) e a pessoa declarada. Os exames são gravados como o worker deixaria
depois da leitura (a leitura em si é testada em `test_reading.py`).
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from health_body_api.catalog import load_catalog
from health_body_api.db import Database
from health_body_api.rules import load_rules
from health_body_api.security.crypto import ColumnCipher
from health_body_worker.analysis.run import AnalysisDeps, analyze, rollout
from health_body_worker.normalize import parse_reference, parse_value

SERIES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "series"
CATALOG = load_catalog()
RULES = load_rules()


class Events:
    def __init__(self) -> None:
        self.published: list[dict[str, Any]] = []

    async def __call__(self, _user: uuid.UUID, messages: list[dict[str, Any]]) -> None:
        self.published.extend(messages)


async def _load_series(person: Any) -> dict[str, uuid.UUID]:
    """Grava as 5 coletas como exames prontos. Devolve o nome do analito → id do resultado da última coleta."""
    summary = json.loads((SERIES / "series.json").read_text(encoding="utf-8"))
    last: dict[str, uuid.UUID] = {}
    cipher = ColumnCipher(os.urandom(32))
    for i, d in enumerate(summary["documents"]):
        truth = json.loads((SERIES / d["file"].replace(".pdf", ".json")).read_text(encoding="utf-8"))
        doc, exam = uuid.uuid4(), uuid.uuid4()
        await person.sql(
            "INSERT INTO documents (id, user_id, filename_enc, size_bytes, sha256, status, quarantine_key) "
            "VALUES (:d, :u, :f, 10, :h, 'ready', :q)",
            d=doc,
            u=person.id,
            f=cipher.encrypt(b"laudo.pdf", person.id),
            h=hashlib.sha256(doc.bytes).digest(),
            q=f"{person.id}/{doc}",
        )
        await person.sql(
            "INSERT INTO exams (id, user_id, document_id, lab_name, collected_at, status) "
            "VALUES (:e, :u, :d, :lab, :c, 'ready')",
            e=exam,
            u=person.id,
            d=doc,
            lab=truth["laboratory"],
            c=datetime.fromisoformat(truth["collected_at"]).date(),
        )
        for j, r in enumerate(truth["results"]):
            analyte = CATALOG.lookup(r["analyte"])
            assert analyte is not None
            qualifier, value = parse_value(r["value_text"])
            low, high = parse_reference(r["reference_text"])
            oid = uuid.uuid4()
            await person.sql(
                "INSERT INTO observations (id, user_id, exam_id, analyte_slug, name_text, value_text, value_num, "
                "value_qualifier, unit, unit_canonical_value, reference_text, ref_low, ref_high, ref_source, "
                "confidence, source_page, source_segment) VALUES (:id, :u, :e, :a, :n, :vt, :vn, :q, :un, :cv, :rt, "
                ":lo, :hi, 'lab', 0.99, 1, :sg)",
                id=oid,
                u=person.id,
                e=exam,
                a=analyte.slug,
                n=r["analyte"],
                vt=r["value_text"],
                vn=value,
                q=qualifier,
                un=r["unit"],
                cv=analyte.to_canonical(value or 0, r["unit"]),
                rt=r["reference_text"],
                lo=analyte.to_canonical(low, r["unit"]) if low is not None else None,
                hi=analyte.to_canonical(high, r["unit"]) if high is not None else None,
                sg=j,
            )
            if i == len(summary["documents"]) - 1:
                last[r["analyte"]] = oid
    return last


@pytest.fixture
def deps(worker_db: Database) -> AnalysisDeps:
    return AnalysisDeps(db=worker_db, catalog=CATALOG, rules=RULES, publish=Events())


async def _rows(db: Database, user: uuid.UUID, query: str, **params: object) -> list[Any]:
    async with db.session(user) as s:
        return list((await s.execute(text(query), params)).all())


async def test_serie_vira_status_notas_e_evento(
    deps: AnalysisDeps, worker_db: Database, make_person: Callable[..., Any]
) -> None:
    person = await make_person()
    last = await _load_series(person)
    summary = await analyze(deps, person.id, "exam_confirmed")
    assert summary["outcome"] == "rules_only" and summary["results"] == 5 * 18 and summary["critical"] == 1

    expected = json.loads((SERIES / "series.json").read_text(encoding="utf-8"))["analytes"]
    rows = await _rows(worker_db, person.id, "SELECT id, status, status_side, rules_version FROM observations")
    by_id = {r.id: r for r in rows}
    for name, oid in last.items():
        assert by_id[oid].status == expected[name]["last_status"], name
        assert by_id[oid].rules_version == RULES.version
    assert by_id[last["Potássio"]].status_side == "high"
    assert by_id[last["Vitamina D (25-OH)"]].status_side == "low"

    overall = await _rows(
        worker_db,
        person.id,
        "SELECT collected_at, score, coverage FROM score_snapshots WHERE category IS NULL ORDER BY collected_at",
    )
    assert len(overall) == 5 and overall[-1].coverage == 8
    assert overall[-1].score < overall[0].score
    lip = await _rows(
        worker_db,
        person.id,
        "SELECT score, top_observation_ids FROM score_snapshots WHERE category = 'lipidios' "
        "ORDER BY collected_at DESC LIMIT 1",
    )
    assert lip[0].top_observation_ids and lip[0].top_observation_ids[0] in set(last.values())

    trends = {
        r.analyte_slug: r
        for r in await _rows(
            worker_db,
            person.id,
            "SELECT analyte_slug, count, direction, streak, signal, lab_changed FROM analyte_trends",
        )
    }
    assert len(trends) == 18 and summary["trends"] == 18
    for name, exp in expected.items():
        t = trends[CATALOG.lookup(name).slug]  # type: ignore[union-attr]
        assert t.count == 5 and t.lab_changed
        if "direction" in exp:
            assert t.direction == exp["direction"], name
        if "streak" in exp:
            assert (t.streak, t.signal) == (exp["streak"], True), name
    runs = await _rows(worker_db, person.id, "SELECT trigger, outcome, rules_version FROM analysis_runs")
    assert [(r.trigger, r.outcome, r.rules_version) for r in runs] == [("exam_confirmed", "rules_only", RULES.version)]
    events = deps.publish.published  # type: ignore[attr-defined]
    assert events == [{"kind": "analysis", "status": "updated", "critical": 1, "rules_version": RULES.version}]


async def test_repetir_nao_duplica_e_pedido_antigo_pula(
    deps: AnalysisDeps, worker_db: Database, make_person: Callable[..., Any]
) -> None:
    person = await make_person()
    await _load_series(person)
    before = datetime.now(UTC) - timedelta(seconds=1)
    await analyze(deps, person.id, "exam_confirmed")
    first = await _rows(worker_db, person.id, "SELECT count(*) AS n FROM score_snapshots")
    await analyze(deps, person.id, "correction")  # sem hora do pedido: roda sempre
    again = await _rows(worker_db, person.id, "SELECT count(*) AS n FROM score_snapshots")
    assert first[0].n == again[0].n > 0
    # Um pedido feito antes da última análise já foi atendido por ela: pula sem gravar nada.
    assert await analyze(deps, person.id, "correction", before) == {"outcome": "coalesced"}
    runs = await _rows(worker_db, person.id, "SELECT count(*) AS n FROM analysis_runs")
    assert runs[0].n == 2


async def test_resultado_que_sai_da_serie_perde_o_status_e_insight_antigo_fica_marcado(
    deps: AnalysisDeps, worker_db: Database, make_person: Callable[..., Any]
) -> None:
    person = await make_person()
    last = await _load_series(person)
    await analyze(deps, person.id, "exam_confirmed")
    k = last["Potássio"]
    run = await person.sql(
        "INSERT INTO analysis_runs (user_id, trigger, rules_version, outcome) VALUES (:u, 'refresh', 0, 'insights') "
        "RETURNING id",
        u=person.id,
    )
    await person.sql(
        "INSERT INTO insights (user_id, analysis_run_id, scope, analyte_slug, severity, title, body, "
        "evidence_observation_ids, rules_version) VALUES (:u, :r, 'analyte', 'ldl', 'attention', 'LDL subindo', "
        "'O LDL subiu.', :ev, 0)",
        u=person.id,
        r=run[0].id,  # type: ignore[attr-defined]
        ev=[last["LDL colesterol"]],
    )
    # "Não consigo ler" no potássio: sem número, sai da série e o status crítico some.
    await person.sql("UPDATE observations SET value_num = NULL, unit_canonical_value = NULL WHERE id = :o", o=k)
    summary = await analyze(deps, person.id, "correction")
    assert summary["critical"] == 0
    row = (await _rows(worker_db, person.id, "SELECT status, rules_version FROM observations WHERE id = :o", o=k))[0]
    assert (row.status, row.rules_version) == (None, None)
    stale = await _rows(worker_db, person.id, "SELECT stale FROM insights")
    assert [r.stale for r in stale] == [True]  # de uma versão anterior das regras


async def test_sem_exames_prontos_nao_tem_nota_e_outra_pessoa_nao_aparece(
    deps: AnalysisDeps, worker_db: Database, make_person: Callable[..., Any]
) -> None:
    a, b = await make_person(), await make_person()
    await _load_series(a)
    summary = await analyze(deps, b.id, "refresh")
    assert summary["results"] == 0 and summary["snapshots"] == 0 and summary["trends"] == 0
    assert await _rows(worker_db, b.id, "SELECT * FROM score_snapshots") == []
    assert await _rows(worker_db, b.id, "SELECT * FROM analyte_trends") == []
    await a.sql("UPDATE exams SET status = 'review'")  # tudo voltou para revisão
    assert (await analyze(deps, a.id, "correction"))["results"] == 0
    assert await _rows(worker_db, a.id, "SELECT * FROM score_snapshots") == []
    statuses = await _rows(worker_db, a.id, "SELECT DISTINCT status FROM observations")
    assert [r.status for r in statuses] == [None]


async def test_regras_novas_reanalisam_todo_mundo_uma_vez(
    worker_db: Database, migrator: AsyncEngine, make_person: Callable[..., Any]
) -> None:
    person = await make_person()
    await _load_series(person)
    version = 10_000 + secrets.randbelow(20_000)  # versão que nenhum outro teste usa
    try:
        users = await rollout(worker_db, version, page=1)  # páginas de 1, para passar pela paginação
        assert person.id in users and len(set(users)) == len(users)
        assert await rollout(worker_db, version) == []  # a segunda vez não faz nada
    finally:
        async with migrator.begin() as conn:
            await conn.execute(text("DELETE FROM rules_rollouts WHERE version = :v"), {"v": version})


async def test_perfil_decide_a_faixa_e_analito_fora_do_catalogo_fica_de_fora(
    worker_db: Database, make_person: Callable[..., Any]
) -> None:
    from health_body_api.catalog import Catalog

    person = await make_person()
    last = await _load_series(person)
    cipher = ColumnCipher(os.urandom(32))
    await person.sql(
        "INSERT INTO profiles (user_id, birth_date_enc, sex_at_birth) VALUES (:u, :b, 'male')",
        u=person.id,
        b=cipher.encrypt(b"1987-05-14", person.id),
    )
    # Sem a faixa do laudo na hemoglobina, vale a do catálogo para homens (13,5 a 17,5); a de mulheres (12 a 16) daria
    # normal. Sem a ldl no catálogo, o LDL não entra.
    hb = last["Hemoglobina"]
    await person.sql("UPDATE observations SET ref_low = NULL, ref_high = NULL, ref_source = NULL WHERE id = :o", o=hb)
    await person.sql("UPDATE observations SET value_num = 13.2, unit_canonical_value = 13.2 WHERE id = :o", o=hb)
    smaller = Catalog.build(a for a in CATALOG.analytes if a.slug != "ldl")
    deps = AnalysisDeps(db=worker_db, catalog=smaller, rules=RULES, cipher=cipher)
    summary = await analyze(deps, person.id, "refresh")
    assert summary["results"] == 5 * 17
    rows = await _rows(
        worker_db,
        person.id,
        "SELECT id, status, status_side FROM observations WHERE id IN (:a, :b)",
        a=hb,
        b=last["LDL colesterol"],
    )
    by_id = {r.id: (r.status, r.status_side) for r in rows}
    assert by_id[hb] == ("attention", "low")  # 13,2 está 0,3 abaixo de 13,5 (homem): até 10% de 4
    assert by_id[last["LDL colesterol"]] == (None, None)
    # Nascimento ilegível (outra chave): a idade cai no padrão adulto e a análise segue.
    wrong = AnalysisDeps(db=worker_db, catalog=CATALOG, rules=RULES, cipher=ColumnCipher(os.urandom(32)))
    assert (await analyze(wrong, person.id, "refresh"))["results"] == 5 * 18
