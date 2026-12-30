"""Exames e resultados lidos dos laudos (Fase 3, PR 8): consulta, correção e confirmação pela pessoa.

O worker grava; a API só muda o que a revisão precisa (migração 0010). O que veio do laudo (`name_text`, `value_text`,
`reference_text`, página e caixa) nunca muda: é a evidência para a pessoa conferir. Toda correção e confirmação grava
auditoria, sem o valor. A RLS limita tudo ao dono: o id de outra pessoa responde 404, igual a um id que não existe.

Regras (decisão D7): corrigir um resultado limpa os motivos de revisão dele quando ele fica utilizável (analito do
catálogo e número na unidade canônica); confirmar o exame aceita os resultados utilizáveis como estão e deixa de fora
os outros, que não entram nas análises da Fase 4 até serem corrigidos. Um exame sem data de coleta não é confirmado,
porque a data é a base da linha do tempo.
"""

import uuid
from datetime import date, datetime, timedelta
from functools import cache
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from health_body_api import audit, events
from health_body_api.catalog import Analyte, Catalog, load_catalog
from health_body_api.config import Settings, get_settings
from health_body_api.deps import Authed, get_authed
from health_body_api.errors import problem
from health_body_api.queue import request_analysis
from health_body_api.schemas import (
    AnalyteOut,
    AnalytesOut,
    ExamConfirmed,
    ExamOut,
    ExamsOut,
    ExamSummary,
    ExamUpdateIn,
    ObservationOut,
    ObservationUpdateIn,
)
from health_body_api.security.net import ip_hash


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@cache
def get_catalog() -> Catalog:
    return load_catalog()


router = APIRouter(prefix="/v1", tags=["exams"], dependencies=[Depends(_no_store)])

# A transação é confirmada antes da resposta (ver routers_documents.AuthedDep).
AuthedDep = Annotated[Authed, Depends(get_authed, scope="function")]
SettingsDep = Annotated[Settings, Depends(get_settings)]
CatalogDep = Annotated[Catalog, Depends(get_catalog)]

_SUMMARY = (
    "SELECT e.id, e.document_id, e.lab_name, e.collected_at, e.status, e.review_reasons, e.created_at, "
    "e.confirmed_at, count(o.id) AS results, "
    "count(o.id) FILTER (WHERE cardinality(o.review_reasons) > 0) AS to_review, "
    "count(o.id) FILTER (WHERE o.status = 'critical') AS critical "
    "FROM exams e LEFT JOIN observations o ON o.exam_id = e.id "
)
_OBS = (
    "SELECT o.id, o.analyte_slug, a.name_pt AS analyte_name, a.category, a.canonical_unit, o.name_text, o.value_text, "
    "o.value_num, o.value_qualifier, o.unit, o.unit_canonical_value, o.reference_text, o.ref_low, o.ref_high, "
    "o.ref_source, o.flag, o.confidence, o.source_page, o.source_bbox, o.review_reasons, o.corrected_at, "
    "o.confirmed_at, o.status, o.status_side, o.status_reason "
    "FROM observations o LEFT JOIN analytes a ON a.slug = o.analyte_slug "
)
_EARLIEST = date(1900, 1, 1)


def _summary(r: object) -> ExamSummary:
    return ExamSummary.model_validate(r, from_attributes=True)


def _observation(r: object) -> ObservationOut:
    return ObservationOut.model_validate(r, from_attributes=True)


async def _exam_out(s: AsyncSession, exam_id: uuid.UUID) -> ExamOut:
    row = (await s.execute(text(_SUMMARY + "WHERE e.id = :e GROUP BY e.id"), {"e": exam_id})).first()
    if row is None:
        raise HTTPException(404, "Exame não encontrado")
    obs = (
        await s.execute(
            text(_OBS + "WHERE o.exam_id = :e ORDER BY o.source_page, o.source_segment, o.id"),
            {"e": exam_id},
        )
    ).all()
    return ExamOut(**_summary(row).model_dump(), observations=[_observation(o) for o in obs])


async def _lock_exam(s: AsyncSession, exam_id: uuid.UUID) -> object:
    row = (
        await s.execute(
            text("SELECT id, document_id, collected_at, status, review_reasons FROM exams WHERE id = :e FOR UPDATE"),
            {"e": exam_id},
        )
    ).first()
    if row is None:
        raise HTTPException(404, "Exame não encontrado")
    return row


@router.get("/analytes", response_model=AnalytesOut)
async def list_analytes(auth: AuthedDep, catalog: CatalogDep, response: Response) -> AnalytesOut:
    """O catálogo de analitos (nome, categoria e unidades aceitas), igual para todos; a tela de revisão usa."""
    del auth  # só precisa estar logado
    response.headers["Cache-Control"] = "private, max-age=3600"
    items = sorted(
        (
            AnalyteOut(
                slug=a.slug,
                name=a.name_pt,
                category=a.category,
                canonical_unit=a.canonical_unit,
                units=sorted(a.units, key=lambda u: (u != a.canonical_unit, u)),
                percent_of=a.percent_of,
            )
            for a in catalog.analytes
        ),
        key=lambda x: (x.category, x.name),
    )
    return AnalytesOut(analytes=items)


@router.get("/exams", response_model=ExamsOut)
async def list_exams(
    auth: AuthedDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: datetime | None = None,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    lab: Annotated[str | None, Query(min_length=1, max_length=120)] = None,
    out_of_range: bool = False,
) -> ExamsOut | Response:
    """Do mais novo ao mais antigo (pela leitura). `before` (o `next_before` da página anterior) pega a seguinte.

    Filtros (Fase 5, D10): `from` e `to` pela data da coleta (inclusivas; exame sem data fica de fora quando há
    filtro de data), `lab` por parte do nome do laboratório (sem diferenciar maiúsculas) e `out_of_range` só os
    exames com algum resultado em atenção, alterado ou crítico."""
    if from_ is not None and to is not None and from_ > to:
        return problem(422, "Dados inválidos", errors=[{"field": "from", "code": "after_to"}])
    pattern = None
    if lab is not None:
        pattern = "%" + lab.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = (
        await auth.db.execute(
            text(
                _SUMMARY + "WHERE (CAST(:b AS timestamptz) IS NULL OR e.created_at < CAST(:b AS timestamptz)) "
                "AND (CAST(:f AS date) IS NULL OR e.collected_at >= CAST(:f AS date)) "
                "AND (CAST(:t AS date) IS NULL OR e.collected_at <= CAST(:t AS date)) "
                "AND (CAST(:l AS text) IS NULL OR e.lab_name ILIKE CAST(:l AS text)) "
                "GROUP BY e.id "
                "HAVING NOT :o OR count(o.id) FILTER (WHERE o.status IN ('attention', 'abnormal', 'critical')) > 0 "
                "ORDER BY e.created_at DESC, e.id DESC LIMIT :n"
            ),
            {"b": before, "n": limit + 1, "f": from_, "t": to, "l": pattern, "o": out_of_range},
        )
    ).all()
    page = rows[:limit]
    return ExamsOut(exams=[_summary(r) for r in page], next_before=page[-1].created_at if len(rows) > limit else None)


@router.get("/exams/{exam_id}", response_model=ExamOut)
async def get_exam(exam_id: uuid.UUID, auth: AuthedDep) -> ExamOut:
    """O exame com os resultados na ordem do laudo, cada um com a página e a caixa de onde veio."""
    return await _exam_out(auth.db, exam_id)


@router.patch("/exams/{exam_id}", response_model=ExamOut)
async def update_exam(
    exam_id: uuid.UUID,
    body: ExamUpdateIn,
    auth: AuthedDep,
    settings: SettingsDep,
    background: BackgroundTasks,
    request: Request,
) -> ExamOut | Response:
    """Corrige a data da coleta. Limpa os motivos de revisão da data (ausente, inválida ou futura). Num exame pronto,
    pede a análise de novo (a data muda a ordem da série)."""
    exam = await _lock_exam(auth.db, exam_id)
    # Um dia de folga: a pessoa pode estar num fuso adiante do servidor.
    if not _EARLIEST <= body.collected_at <= date.today() + timedelta(days=1):
        return problem(422, "Dados inválidos", errors=[{"field": "collected_at", "code": "out_of_range"}])
    await auth.db.execute(
        text(
            "UPDATE exams SET collected_at = :c, review_reasons = ARRAY(SELECT r FROM unnest(review_reasons) AS r "
            "WHERE r NOT LIKE 'collected_at_%') WHERE id = :e"
        ),
        {"c": body.collected_at, "e": exam_id},
    )
    await audit.record(
        auth.db,
        action="exam_corrected",
        user_id=auth.user_id,
        resource=str(exam_id),
        ip_hash=ip_hash(request, settings),
    )
    if exam.status == "ready":  # type: ignore[attr-defined]
        request_analysis(background, request, auth.user_id, "correction")
    return await _exam_out(auth.db, exam_id)


async def _canonical(s: AsyncSession, analyte: Analyte, exam_id: uuid.UUID, value: float, unit: str) -> float | None:
    converted = analyte.to_canonical(value, unit)
    if converted is None and unit.strip() == "%" and analyte.percent_of:
        # Leucograma diferencial em %: o absoluto sai do total do mesmo exame, como no worker.
        total = (
            await s.execute(
                text(
                    "SELECT unit_canonical_value FROM observations WHERE exam_id = :e AND analyte_slug = :p "
                    "AND unit_canonical_value IS NOT NULL LIMIT 1"
                ),
                {"e": exam_id, "p": analyte.percent_of},
            )
        ).scalar()
        if total is not None:
            converted = round(value / 100 * float(total), analyte.decimals + 3)
    return converted


@router.patch("/observations/{observation_id}", response_model=ObservationOut)
async def update_observation(
    observation_id: uuid.UUID,
    body: ObservationUpdateIn,
    auth: AuthedDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    background: BackgroundTasks,
    request: Request,
) -> ObservationOut | Response:
    """Corrige o valor, o qualificador, a unidade ou o analito de um resultado.

    O valor convertido é recalculado. Unidade que o analito não aceita, ou valor fora do intervalo plausível, é
    recusado (422). Trocar o analito apaga a faixa de referência, que era do analito anterior; a Fase 4 usa a do
    catálogo. Num exame já pronto, o resultado corrigido e utilizável fica confirmado na hora.
    """
    row = (
        await auth.db.execute(
            text(
                "SELECT o.id, o.exam_id, o.analyte_slug, o.value_num, o.value_qualifier, o.unit, "
                "e.status AS exam_status FROM observations o JOIN exams e ON e.id = o.exam_id "
                "WHERE o.id = :o FOR UPDATE OF o, e"
            ),
            {"o": observation_id},
        )
    ).first()
    if row is None:
        raise HTTPException(404, "Resultado não encontrado")
    fields = body.model_fields_set
    slug = body.analyte_slug if "analyte_slug" in fields else row.analyte_slug
    value = body.value_num if "value_num" in fields else row.value_num
    qualifier = body.value_qualifier if "value_qualifier" in fields else row.value_qualifier
    unit = body.unit if "unit" in fields else row.unit
    analyte = catalog.get(slug) if slug else None
    if slug and analyte is None:
        return problem(422, "Dados inválidos", errors=[{"field": "analyte_slug", "code": "unknown"}])

    canonical: float | None = None
    if analyte is not None and value is not None and unit:
        canonical = await _canonical(auth.db, analyte, row.exam_id, float(value), unit)
        if canonical is None:
            return problem(
                422,
                "Esta unidade não é aceita para este exame.",
                errors=[{"field": "unit", "code": "unit_unknown"}],
                accepted_units=sorted(analyte.units),
            )
        if not analyte.plausible.contains(canonical):
            return problem(
                422,
                "Este valor não é possível para este exame.",
                code="implausible",
                errors=[{"field": "value_num", "code": "implausible"}],
            )
    usable = canonical is not None
    analyte_changed = slug != row.analyte_slug
    await auth.db.execute(
        text(
            "UPDATE observations SET analyte_slug = :a, value_num = :v, value_qualifier = :q, unit = :u, "
            "unit_canonical_value = :cv, corrected_at = now(), "
            "ref_low = CASE WHEN :changed THEN NULL ELSE ref_low END, "
            "ref_high = CASE WHEN :changed THEN NULL ELSE ref_high END, "
            "ref_source = CASE WHEN :changed THEN NULL ELSE ref_source END, "
            "review_reasons = CASE WHEN :usable THEN '{}'::text[] ELSE review_reasons END, "
            "confirmed_at = CASE WHEN :usable AND :ready THEN now() WHEN :usable THEN confirmed_at ELSE NULL END "
            "WHERE id = :o"
        ),
        {
            "a": slug,
            "v": value,
            "q": qualifier,
            "u": unit,
            "cv": canonical,
            "changed": analyte_changed,
            "usable": usable,
            "ready": row.exam_status == "ready",
            "o": observation_id,
        },
    )
    await audit.record(
        auth.db,
        action="observation_corrected",
        user_id=auth.user_id,
        resource=str(observation_id),
        ip_hash=ip_hash(request, settings),
    )
    if row.exam_status == "ready":
        request_analysis(background, request, auth.user_id, "correction")
    out = (await auth.db.execute(text(_OBS + "WHERE o.id = :o"), {"o": observation_id})).one()
    return _observation(out)


@router.post("/exams/{exam_id}/confirm", response_model=ExamConfirmed)
async def confirm_exam(
    exam_id: uuid.UUID, auth: AuthedDep, settings: SettingsDep, background: BackgroundTasks, request: Request
) -> ExamConfirmed | Response:
    """A pessoa terminou a revisão: o exame e o documento ficam prontos. Repetir não muda nada."""
    exam = await _lock_exam(auth.db, exam_id)
    if exam.collected_at is None:  # type: ignore[attr-defined]
        return problem(409, "Informe a data da coleta antes de confirmar.", code="collected_at_missing")
    if any(r.startswith("collected_at_") for r in exam.review_reasons):  # type: ignore[attr-defined]
        return problem(409, "Confira a data da coleta antes de confirmar.", code="collected_at_review")
    confirmed = len(
        (
            await auth.db.execute(
                text(
                    "UPDATE observations SET confirmed_at = coalesce(confirmed_at, now()), review_reasons = '{}' "
                    "WHERE exam_id = :e AND analyte_slug IS NOT NULL AND unit_canonical_value IS NOT NULL "
                    "RETURNING id"
                ),
                {"e": exam_id},
            )
        ).all()
    )
    total = (
        await auth.db.execute(text("SELECT count(*) FROM observations WHERE exam_id = :e"), {"e": exam_id})
    ).scalar_one()
    messages = []
    if exam.status == "review":  # type: ignore[attr-defined]
        await auth.db.execute(
            text("UPDATE exams SET status = 'ready', confirmed_at = now(), review_reasons = '{}' WHERE id = :e"),
            {"e": exam_id},
        )
        doc = exam.document_id  # type: ignore[attr-defined]
        await auth.db.execute(
            text("UPDATE documents SET status = 'ready', updated_at = now() WHERE id = :d AND status = 'review'"),
            {"d": doc},
        )
        messages.append(await events.record(auth.db, doc, auth.user_id, "review", "confirmed"))
        await audit.record(
            auth.db,
            action="exam_confirmed",
            user_id=auth.user_id,
            resource=str(exam_id),
            ip_hash=ip_hash(request, settings),
        )
        request_analysis(background, request, auth.user_id, "exam_confirmed")
    if messages:
        background.add_task(events.publish, request.app.state.redis, settings.events_prefix, auth.user_id, messages)
    return ExamConfirmed(exam=await _exam_out(auth.db, exam_id), confirmed=confirmed, skipped=total - confirmed)
