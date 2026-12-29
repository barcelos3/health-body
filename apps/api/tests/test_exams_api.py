"""Exames e resultados pela API (Fase 3, PR 8): consulta, correção, confirmação, nova leitura e isolamento.

Banco, Redis e armazenamento reais. O exame é gravado como o worker grava (dono do banco declarando a pessoa), para
não depender da IA.
"""

import json
import sys
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest
from conftest import Api
from sqlalchemy.ext.asyncio import AsyncEngine
from test_documents_api import _pdf, _stored, _user

from health_body_api.catalog import load_catalog
from health_body_api.consent import CURRENT_VERSIONS

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
async def _catalog(migrator_engine: AsyncEngine) -> AsyncIterator[None]:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from load_catalog import load

    await load(migrator_engine, load_catalog())
    yield


async def _me(api: Api, h: dict[str, str]) -> uuid.UUID:
    return await api.user_id((await api.http.get("/v1/me", headers=h)).json()["email"])


async def _ai_consent(api: Api, h: dict[str, str]) -> None:
    r = await api.http.post(
        "/v1/me/consents", json={"type": "ai_processing", "version": CURRENT_VERSIONS["ai_processing"]}, headers=h
    )
    assert r.status_code == 200, r.text


async def _exam(
    api: Api, h: dict[str, str], *, status: str = "review", collected_at: str | None = "2026-03-15"
) -> tuple[uuid.UUID, uuid.UUID, dict[str, uuid.UUID]]:
    """Documento guardado com um exame lido: glicose (com motivo de revisão), leucócitos e um resultado sem analito."""
    user = await _me(api, h)
    doc = uuid.UUID(str(await _stored(api, h, _pdf())))
    await api.admin_exec("UPDATE documents SET status = :s WHERE id = :d", user, s=status, d=doc)
    exam = uuid.uuid4()
    reasons = [] if collected_at else ["collected_at_missing"]
    await api.admin_exec(
        "INSERT INTO exams (id, user_id, document_id, lab_name, collected_at, status, review_reasons) "
        "VALUES (:e, :u, :d, 'Laboratório Fictício', CAST(:c AS date), :s, :r)",
        user,
        e=exam,
        u=user,
        d=doc,
        c=collected_at,
        s=status,
        r=reasons,
    )
    ids = {"glicose": uuid.uuid4(), "leucocitos": uuid.uuid4(), "solto": uuid.uuid4()}
    rows = [
        (ids["glicose"], "glicose-jejum", "Glicemia de jejum", "9,2", 9.2, "mg/dL", 9.2, ["implausible"], 70, 99),
        (ids["leucocitos"], "leucocitos", "Leucócitos", "6.500", 6500, "/mm³", 6500, [], None, None),
        (ids["solto"], None, "Observação geral", "ver nota", None, None, None, ["unmatched"], None, None),
    ]
    for i, (oid, slug, name, vt, vn, unit, cv, rr, lo, hi) in enumerate(rows):
        await api.admin_exec(
            "INSERT INTO observations (id, user_id, exam_id, analyte_slug, name_text, value_text, value_num, unit, "
            "unit_canonical_value, ref_low, ref_high, ref_source, confidence, source_page, source_segment, "
            "source_bbox, review_reasons) VALUES (:id, :u, :e, :a, :n, :vt, :vn, :un, :cv, :lo, :hi, "
            "CASE WHEN CAST(:lo AS numeric) IS NULL THEN NULL ELSE 'lab' END, 0.95, 1, :sg, CAST(:bb AS jsonb), :rr)",
            user,
            id=oid,
            u=user,
            e=exam,
            a=slug,
            n=name,
            vt=vt,
            vn=vn,
            un=unit,
            cv=cv,
            lo=lo,
            hi=hi,
            sg=i,
            bb=json.dumps({"x0": 40.0, "top": 100.0 + i * 12, "x1": 300.0, "bottom": 110.0 + i * 12}),
            rr=rr,
        )
    return doc, exam, ids


async def test_lista_e_detalhe_do_exame_com_a_evidencia(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    doc, exam, ids = await _exam(api, h)
    r = await api.http.get("/v1/exams", headers=h)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    [summary] = r.json()["exams"]
    assert summary["id"] == str(exam) and summary["document_id"] == str(doc)
    assert (summary["results"], summary["to_review"], summary["status"]) == (3, 2, "review")
    assert r.json()["next_before"] is None

    d = (await api.http.get(f"/v1/exams/{exam}", headers=h)).json()
    names = [o["name_text"] for o in d["observations"]]
    assert names == ["Glicemia de jejum", "Leucócitos", "Observação geral"]  # na ordem do laudo
    glic = d["observations"][0]
    assert glic["analyte_name"] == "Glicose em jejum" and glic["canonical_unit"] == "mg/dL"
    assert glic["value_text"] == "9,2" and glic["source_page"] == 1 and glic["source_bbox"]["x0"] == 40.0
    assert glic["review_reasons"] == ["implausible"] and glic["corrected_at"] is None
    assert d["observations"][2]["analyte_slug"] is None

    # Documento lido continua visível e o PDF continua abrindo.
    doc_out = (await api.http.get(f"/v1/documents/{doc}", headers=h)).json()
    assert doc_out["status"] == "review" and doc_out["fail_reason"] is None
    assert doc_out["exam"] == {
        "id": str(exam),
        "lab_name": "Laboratório Fictício",
        "collected_at": "2026-03-15",
        "results": 3,
        "to_review": 2,
    }
    listed = (await api.http.get("/v1/documents", headers=h)).json()["documents"]
    assert listed[0]["exam"]["id"] == str(exam)
    assert (await api.http.post(f"/v1/documents/{doc}/link", json={}, headers=h)).status_code == 200
    assert (await api.http.get("/v1/documents", headers=h)).status_code == 200
    assert ids


async def test_paginacao_dos_exames(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    for _ in range(3):
        await _exam(api, h)
    first = (await api.http.get("/v1/exams?limit=2", headers=h)).json()
    assert len(first["exams"]) == 2 and first["next_before"]
    rest = (await api.http.get("/v1/exams", params={"limit": 2, "before": first["next_before"]}, headers=h)).json()
    assert len(rest["exams"]) == 1 and rest["next_before"] is None


async def test_corrigir_valor_e_unidade_recalcula_e_audita_sem_o_valor(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    _, exam, ids = await _exam(api, h)
    r = await api.http.patch(f"/v1/observations/{ids['glicose']}", json={"value_num": 5.1, "unit": "mmol/L"}, headers=h)
    assert r.status_code == 200, r.text
    o = r.json()
    assert float(o["value_num"]) == 5.1 and o["unit"] == "mmol/L"
    assert round(float(o["unit_canonical_value"])) == 92  # 5,1 mmol/L em mg/dL
    assert o["value_text"] == "9,2"  # o que estava no laudo não muda
    assert o["review_reasons"] == [] and o["corrected_at"] and o["confirmed_at"] is None  # exame em revisão
    assert float(o["ref_low"]) == 70  # mesmo analito: a faixa continua

    audit = (await api.http.get("/v1/me/audit", headers=h)).json()
    entry = next(e for e in audit["items"] if e["action"] == "observation_corrected")
    # Só os campos de texto livre podem carregar o valor; `id` e `at` (horário) contêm dígitos por acaso.
    free = json.dumps({k: v for k, v in entry.items() if k not in ("id", "at")})
    assert "5.1" not in free and "5,1" not in free and "92" not in free
    user = await _me(api, h)
    rows = await api.admin_exec(
        "SELECT resource FROM audit_logs WHERE action = 'observation_corrected' AND user_id = :u", user, u=user
    )
    assert [r.resource for r in rows] == [str(ids["glicose"])]  # type: ignore[attr-defined]
    assert exam


async def test_correcoes_recusadas(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    _, _, ids = await _exam(api, h)
    url = f"/v1/observations/{ids['glicose']}"
    bad_unit = await api.http.patch(url, json={"unit": "g/L"}, headers=h)
    assert bad_unit.status_code == 422 and bad_unit.json()["errors"][0]["code"] == "unit_unknown"
    assert "mmol/L" in bad_unit.json()["accepted_units"]
    impossible = await api.http.patch(url, json={"value_num": 99999}, headers=h)
    assert impossible.status_code == 422 and impossible.json()["code"] == "implausible"
    unknown = await api.http.patch(url, json={"analyte_slug": "nao-existe"}, headers=h)
    assert unknown.status_code == 422 and unknown.json()["errors"][0]["field"] == "analyte_slug"
    assert (await api.http.patch(url, json={}, headers=h)).status_code == 422
    assert (await api.http.patch(url, json={"value_text": "1"}, headers=h)).status_code == 422  # evidência não muda
    assert (
        await api.http.patch(f"/v1/observations/{uuid.uuid4()}", json={"unit": "mg/dL"}, headers=h)
    ).status_code == 404


async def test_trocar_o_analito_e_percentual_pelo_total(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    _, _, ids = await _exam(api, h, status="ready")
    # O resultado solto vira neutrófilos em %: o absoluto sai dos leucócitos do mesmo exame.
    r = await api.http.patch(
        f"/v1/observations/{ids['solto']}",
        json={"analyte_slug": "neutrofilos", "value_num": 60, "unit": "%"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["analyte_name"] and float(o["unit_canonical_value"]) == 3900
    assert o["review_reasons"] == [] and o["confirmed_at"]  # exame pronto: corrigido e utilizável fica confirmado
    # Trocar o analito apaga a faixa do anterior.
    g = await api.http.patch(
        f"/v1/observations/{ids['glicose']}", json={"analyte_slug": "glicose", "value_num": 92}, headers=h
    )
    assert g.status_code == 200 and g.json()["ref_low"] is None and g.json()["ref_source"] is None
    # Tirar o número deixa o resultado fora das análises.
    n = await api.http.patch(f"/v1/observations/{ids['leucocitos']}", json={"value_num": None}, headers=h)
    assert n.status_code == 200 and n.json()["unit_canonical_value"] is None and n.json()["confirmed_at"] is None


async def test_data_da_coleta_e_confirmacao(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    doc, exam, ids = await _exam(api, h, collected_at=None)
    missing = await api.http.post(f"/v1/exams/{exam}/confirm", headers=h)
    assert missing.status_code == 409 and missing.json()["code"] == "collected_at_missing"
    future = await api.http.patch(f"/v1/exams/{exam}", json={"collected_at": "2999-01-01"}, headers=h)
    assert future.status_code == 422
    ok = await api.http.patch(f"/v1/exams/{exam}", json={"collected_at": "2026-03-14"}, headers=h)
    assert ok.status_code == 200 and ok.json()["collected_at"] == "2026-03-14" and ok.json()["review_reasons"] == []

    c = await api.http.post(f"/v1/exams/{exam}/confirm", headers=h)
    assert c.status_code == 200, c.text
    body = c.json()
    assert (body["confirmed"], body["skipped"]) == (2, 1)  # o resultado sem analito fica de fora
    assert body["exam"]["status"] == "ready" and body["exam"]["confirmed_at"] and body["exam"]["to_review"] == 1
    obs = {o["id"]: o for o in body["exam"]["observations"]}
    assert obs[str(ids["glicose"])]["confirmed_at"] and obs[str(ids["glicose"])]["review_reasons"] == []
    assert obs[str(ids["solto"])]["confirmed_at"] is None
    assert (await api.http.get(f"/v1/documents/{doc}", headers=h)).json()["status"] == "ready"

    again = await api.http.post(f"/v1/exams/{exam}/confirm", headers=h)
    assert again.status_code == 200 and again.json()["confirmed"] == 2
    # Fase 4: confirmar pede a análise uma vez (repetir não pede de novo); antes de confirmar, corrigir não pede.
    user_id = await _me(api, h)
    assert api.queue.analyses == [(user_id, "exam_confirmed")]  # type: ignore[attr-defined]
    user = await _me(api, h)
    events = await api.admin_exec(
        "SELECT stage, status FROM processing_events WHERE document_id = :d AND stage = 'review'", user, d=doc
    )
    assert [(e.stage, e.status) for e in events] == [("review", "confirmed")]  # type: ignore[attr-defined]
    audit = (await api.http.get("/v1/me/audit", headers=h)).json()["items"]
    assert {"exam_corrected", "exam_confirmed"} <= {e["action"] for e in audit}


async def test_nova_leitura_pede_consentimento_e_so_vale_para_guardado_ou_falha(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    user = await _me(api, h)
    doc = await _stored(api, h, _pdf())
    url = f"/v1/documents/{doc}/extract"
    no_consent = await api.http.post(url, headers=h)
    assert no_consent.status_code == 403 and no_consent.json()["code"] == "ai_consent_required"
    await _ai_consent(api, h)

    r = await api.http.post(url, headers=h)
    assert r.status_code == 202 and r.json()["status"] == "stored"
    assert api.queue.reads == [(user, uuid.UUID(str(doc)))]  # type: ignore[attr-defined]

    await api.admin_exec(
        "UPDATE documents SET status = 'failed', fail_reason = 'unreadable' WHERE id = :d", user, d=uuid.UUID(str(doc))
    )
    failed = (await api.http.get(f"/v1/documents/{doc}", headers=h)).json()
    assert failed["status"] == "failed" and failed["fail_reason"] == "unreadable"
    retry = await api.http.post(url, headers=h)
    assert retry.status_code == 202 and retry.json()["status"] == "stored" and retry.json()["fail_reason"] is None
    assert len(api.queue.reads) == 2  # type: ignore[attr-defined]

    await api.admin_exec("UPDATE documents SET status = 'extracting' WHERE id = :d", user, d=uuid.UUID(str(doc)))
    running = await api.http.post(url, headers=h)
    assert running.status_code == 202 and len(api.queue.reads) == 2  # type: ignore[attr-defined]

    reviewed, _, _ = await _exam(api, h)
    done = await api.http.post(f"/v1/documents/{reviewed}/extract", headers=h)
    assert done.status_code == 409 and done.json()["code"] == "invalid_state"  # apagaria as correções
    events = await api.admin_exec(
        "SELECT status FROM processing_events WHERE document_id = :d AND stage = 'read'", user, d=uuid.UUID(str(doc))
    )
    assert [e.status for e in events] == ["queued", "queued"]  # type: ignore[attr-defined]


async def test_nova_leitura_tem_limite_e_fila_fora_do_ar_nao_perde_o_pedido(doc_api: Callable[..., Api]) -> None:
    api = doc_api(extract_per_hour=1)
    h = await _user(api)
    await _ai_consent(api, h)
    doc = await _stored(api, h, _pdf())
    api.queue.fail = True  # type: ignore[attr-defined]
    assert (await api.http.post(f"/v1/documents/{doc}/extract", headers=h)).status_code == 202
    limited = await api.http.post(f"/v1/documents/{doc}/extract", headers=h)
    assert limited.status_code == 429 and limited.json()["code"] == "extract_rate_limited"


async def test_outra_pessoa_nao_ve_nem_corrige(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    ha = await _user(api)
    doc, exam, ids = await _exam(api, ha)
    hb = await _user(api)
    await _ai_consent(api, hb)
    assert (await api.http.get("/v1/exams", headers=hb)).json()["exams"] == []
    assert (await api.http.get(f"/v1/exams/{exam}", headers=hb)).status_code == 404
    assert (
        await api.http.patch(f"/v1/exams/{exam}", json={"collected_at": "2026-01-01"}, headers=hb)
    ).status_code == 404
    assert (await api.http.post(f"/v1/exams/{exam}/confirm", headers=hb)).status_code == 404
    patch = await api.http.patch(f"/v1/observations/{ids['glicose']}", json={"value_num": 90}, headers=hb)
    assert patch.status_code == 404
    assert (await api.http.post(f"/v1/documents/{doc}/extract", headers=hb)).status_code == 404
    # Nada mudou para A.
    a = (await api.http.get(f"/v1/exams/{exam}", headers=ha)).json()
    assert a["status"] == "review" and a["observations"][0]["corrected_at"] is None


async def test_rotas_pedem_login(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    assert (await api.http.get("/v1/exams")).status_code == 401
    assert (await api.http.patch(f"/v1/observations/{uuid.uuid4()}", json={"unit": "x"})).status_code == 401


async def test_catalogo_de_analitos_para_a_revisao(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    assert (await api.http.get("/v1/analytes")).status_code == 401
    h = await _user(api)
    r = await api.http.get("/v1/analytes", headers=h)
    assert r.status_code == 200 and "max-age" in r.headers["cache-control"]
    items = {a["slug"]: a for a in r.json()["analytes"]}
    assert len(items) == len(load_catalog())
    glic = items["glicose-jejum"]
    assert glic["name"] == "Glicose em jejum" and glic["units"][0] == "mg/dL" and "mmol/L" in glic["units"]
    assert items["neutrofilos"]["percent_of"] == "leucocitos"


async def test_nao_consigo_ler_vale_para_resultado_sem_analito(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    user = await _me(api, h)
    _, _, ids = await _exam(api, h)
    # Como no laudo escaneado: o OCR leu um número, mas o nome não casou com o catálogo.
    await api.admin_exec(
        "UPDATE observations SET value_text = '11,54', value_num = 11.54, review_reasons = ARRAY['unmatched', 'ocr'] "
        "WHERE id = :id",
        user,
        id=ids["solto"],
    )
    r = await api.http.patch(f"/v1/observations/{ids['solto']}", json={"value_num": None}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["value_num"] is None and r.json()["analyte_slug"] is None


async def test_mudar_exame_pronto_pede_a_analise_e_fila_fora_do_ar_nao_quebra(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    user = await _me(api, h)
    doc, exam, ids = await _exam(api, h, status="ready")
    r = await api.http.patch(f"/v1/observations/{ids['glicose']}", json={"value_num": 92}, headers=h)
    assert r.status_code == 200
    r = await api.http.patch(f"/v1/exams/{exam}", json={"collected_at": "2026-03-10"}, headers=h)
    assert r.status_code == 200
    await api.admin_exec("UPDATE documents SET status = 'ready' WHERE id = :d", user, d=doc)
    api.queue.fail = True  # type: ignore[attr-defined]
    assert (
        await api.http.delete(f"/v1/documents/{doc}", headers=h)
    ).status_code == 204  # a exclusão não depende da fila
    api.queue.fail = False  # type: ignore[attr-defined]
    assert api.queue.analyses == [(user, "correction"), (user, "correction")]  # type: ignore[attr-defined]
    doc2, _, _ = await _exam(api, h, status="ready")
    await api.admin_exec("UPDATE documents SET status = 'ready' WHERE id = :d", user, d=doc2)
    assert (await api.http.delete(f"/v1/documents/{doc2}", headers=h)).status_code == 204
    assert api.queue.analyses[-1] == (user, "exam_deleted")  # type: ignore[attr-defined]


async def test_em_revisao_corrigir_nao_pede_analise_e_sem_fila_nada_quebra(doc_api: Callable[..., Api]) -> None:
    api = doc_api()
    h = await _user(api)
    _, exam, ids = await _exam(api, h)
    assert (
        await api.http.patch(f"/v1/observations/{ids['glicose']}", json={"value_num": 92}, headers=h)
    ).status_code == 200
    assert api.queue.analyses == []  # type: ignore[attr-defined]
    api.app.state.queue = None
    assert (await api.http.post(f"/v1/exams/{exam}/confirm", headers=h)).status_code == 200
