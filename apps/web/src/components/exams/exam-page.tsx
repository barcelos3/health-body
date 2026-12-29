"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { AppShell } from "@/components/account/account-shell";
import { EDUCATIONAL } from "@/components/exams/exams-page";
import { StatusChip } from "@/components/status-chip/status-chip";
import { Button } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import { documentLink } from "@/lib/api/documents";
import { getExam, type Exam, type Observation } from "@/lib/api/exams";
import { genericMessage } from "@/lib/api/problems";
import { criticalMessage, formatReference, formatValue, groupByCategory, reviewReason, statusView } from "@/lib/exams/labels";
import { formatIsoDay } from "@/lib/format";

/* Um exame lido: os resultados do laudo por categoria, com a página de onde cada um veio. Em revisão (Fase 3), o que
   precisa de confirmação; pronto (Fase 4, board Exame analisado), o estado de cada resultado por regra e o aviso fixo
   de valor crítico. O nome do analito leva à página dele, com o histórico. */

const COLUMNS = "lg:grid-cols-[minmax(0,1fr)_160px_minmax(0,200px)_minmax(0,220px)]";

function ResultRow({ o, ready }: { o: Observation; ready: boolean }) {
  const name = o.analyte_name ?? o.name_text;
  const differs = o.analyte_name && o.analyte_name.toLowerCase() !== o.name_text.toLowerCase();
  const view = ready ? statusView(o) : null;
  const detailTone =
    view?.chip === "critical"
      ? "text-critical-fg"
      : view?.chip === "abnormal"
        ? "text-abnormal-fg"
        : view?.chip === "attention"
          ? "text-attention-fg"
          : "text-fg-secondary";
  return (
    <li className={`flex flex-col gap-2 border-t border-line px-5 py-4 lg:grid ${COLUMNS} lg:items-center lg:gap-4 lg:px-6`}>
      <span className="min-w-0">
        {o.analyte_slug ? (
          <Link
            href={`/exames/analito/${o.analyte_slug}`}
            className="block text-sm font-medium text-fg underline-offset-2 hover:underline"
          >
            {name}
          </Link>
        ) : (
          <span className="block text-sm font-medium text-fg">{name}</span>
        )}
        <span className="block text-xs text-fg-secondary">
          {differs ? `No laudo: ${o.name_text} · ` : ""}pág. {o.source_page}
        </span>
      </span>
      <span className="text-fg">
        <span className="text-lg font-bold">{formatValue(o)}</span>
        {o.unit && <span className="ml-1.5 text-xs text-fg-secondary">{o.unit}</span>}
      </span>
      <span className="text-sm text-fg-secondary">
        <span className="lg:hidden">Referência: </span>
        {formatReference(o)}
      </span>
      <span className="flex flex-wrap items-center gap-2 lg:flex-col lg:items-start lg:gap-1">
        {o.review_reasons.length > 0 ? (
          <>
            <span className="inline-flex h-7 items-center gap-1.5 rounded-full bg-attention-bg px-2.5 text-xs font-semibold text-attention-fg">
              <Icon name="info" size={14} />
              Confirmar
            </span>
            <span className="text-xs text-attention-fg">{o.review_reasons.map(reviewReason).join(" · ")}</span>
          </>
        ) : view ? (
          <>
            <StatusChip status={view.chip} />
            {view.detail && <span className={`text-xs ${detailTone}`}>{view.detail}</span>}
          </>
        ) : o.corrected_at ? (
          <span className="text-xs text-fg-secondary">Corrigido por você</span>
        ) : null}
      </span>
    </li>
  );
}

export function ExamPage({ id }: { id: string }) {
  const [exam, setExam] = useState<Exam | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void getExam(id).then((r) => (r.ok ? setExam(r.data) : setError(genericMessage(r.problem))));
  }, [id]);

  async function openPdf() {
    if (!exam) return;
    const tab = window.open("", "_blank");
    const link = await documentLink(exam.document_id, "inline");
    if (!link.ok) {
      tab?.close();
      return setError(genericMessage(link.problem));
    }
    if (tab) {
      tab.opener = null;
      tab.location.href = link.data.url;
    } else window.location.assign(link.data.url);
  }

  const toConfirm = exam ? exam.observations.filter((o) => o.review_reasons.length).length : 0;
  const ready = exam?.status === "ready";
  const critical = exam && ready ? criticalMessage(exam.observations) : null;
  const examReasons = exam?.review_reasons ?? [];
  const pdfButton = (
    <Button variant="solid" onClick={() => void openPdf()} className="h-12 px-5 text-md" disabled={!exam}>
      <Icon name="file-text" />
      Ver laudo em PDF
    </Button>
  );

  return (
    <AppShell
      title={exam ? (exam.lab_name ?? "Exame") : "Exame"}
      subtitle={
        exam
          ? `Exames › ${exam.collected_at ? `coleta em ${formatIsoDay(exam.collected_at)}` : "data da coleta não encontrada"} · ${exam.results} ${exam.results === 1 ? "resultado" : "resultados"}`
          : undefined
      }
      action={pdfButton}
    >
      {error && (
        <div role="alert" className="rounded-xl border border-critical-solid bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {error}
        </div>
      )}
      {exam && <div className="lg:hidden">{pdfButton}</div>}
      {critical && (
        <div className="flex items-start gap-3 rounded-xl bg-critical-bg px-4 py-3 text-sm font-medium text-critical-fg">
          <Icon name="octagon-alert" size={18} className="mt-0.5 shrink-0" />
          <p>{critical}</p>
        </div>
      )}
      {exam && exam.status === "review" && (
        <div role="status" className="flex items-start gap-3 rounded-xl bg-attention-bg px-4 py-3 text-sm text-attention-fg">
          <Icon name="info" size={18} className="mt-0.5" />
          <span>
            {toConfirm > 0 && `${toConfirm} ${toConfirm === 1 ? "valor precisa" : "valores precisam"} da sua confirmação. `}
            {examReasons.map(reviewReason).join(". ")}
            {examReasons.length > 0 && ". "}
            Os valores marcados ficam fora das análises até você revisar.
          </span>
          <Link
            href={`/exames/${exam.id}/revisar`}
            className="ml-auto inline-flex min-h-touch shrink-0 items-center rounded-full bg-attention-solid px-4 text-sm font-semibold text-fg-on-brand hover:opacity-90"
          >
            Revisar valores
          </Link>
        </div>
      )}
      {exam && (
        <section aria-label="Resultados" className="overflow-hidden rounded-2xl border border-line bg-surface">
          <div
            aria-hidden="true"
            className={`hidden bg-subtle px-6 py-3 text-xs font-semibold tracking-wider text-fg-secondary lg:grid ${COLUMNS} lg:gap-4`}
          >
            <span>ANALITO</span>
            <span>VALOR</span>
            <span>FAIXA DE REFERÊNCIA</span>
            <span>{ready ? "ESTADO" : "CONFERÊNCIA"}</span>
          </div>
          {groupByCategory(exam.observations).map((g) => (
            <div key={g.key}>
              <h2 className="flex items-baseline gap-2 border-t border-line px-5 py-3 text-sm font-semibold text-fg lg:px-6">
                {g.label}
                <span className="text-xs font-normal text-fg-secondary">
                  {g.items.length} {g.items.length === 1 ? "analito" : "analitos"}
                </span>
              </h2>
              <ul aria-label={g.label}>
                {g.items.map((o) => (
                  <ResultRow key={o.id} o={o} ready={ready} />
                ))}
              </ul>
            </div>
          ))}
          <p className="flex items-center gap-2 border-t border-line px-5 py-4 text-xs text-fg-secondary lg:px-6">
            <Icon name="shield-check" size={14} className="shrink-0 text-brand" />
            {ready
              ? "O estado usa a faixa do laudo e regras fixas, ainda em revisão clínica. "
              : "A faixa de referência é a do laudo do laboratório. "}
            {EDUCATIONAL}
          </p>
        </section>
      )}
    </AppShell>
  );
}
