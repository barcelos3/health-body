"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { AppShell } from "@/components/account/account-shell";
import { StatusChip } from "@/components/status-chip/status-chip";
import { Icon } from "@/components/ui/icon";
import { listExams, type ExamSummary } from "@/lib/api/exams";
import { genericMessage } from "@/lib/api/problems";
import { formatIsoDay } from "@/lib/format";

/* Exames lidos dos laudos (Fase 3). Mesmo layout de tabela do Penpot (Exames / Desktop). Fase 4: exame pronto com
   valor crítico ganha o selo, para a pessoa não perder o aviso. */

export const EDUCATIONAL = "Informação educativa. Não substitui avaliação médica.";

const COLUMNS = "lg:grid-cols-[minmax(0,1fr)_150px_130px_minmax(0,220px)_44px]";

function subtitle(exams: ExamSummary[]): string {
  const results = exams.reduce((n, e) => n + e.results, 0);
  const last = exams
    .map((e) => e.collected_at)
    .filter((d): d is string => Boolean(d))
    .sort()
    .at(-1);
  const parts = [
    `${results} ${results === 1 ? "resultado" : "resultados"} de ${exams.length} ${exams.length === 1 ? "exame" : "exames"}`,
  ];
  if (last) parts.push(`última coleta em ${formatIsoDay(last)}`);
  return parts.join(" · ");
}

function ExamRow({ exam }: { exam: ExamSummary }) {
  const review = exam.status === "review";
  const toConfirm = exam.to_review || (exam.review_reasons.length ? 1 : 0);
  return (
    <li className="border-t border-line">
      <Link
        href={review ? `/exames/${exam.id}/revisar` : `/exames/${exam.id}`}
        className={`flex flex-col gap-2 px-5 py-4 hover:bg-subtle lg:grid ${COLUMNS} lg:items-center lg:gap-4 lg:px-6`}
      >
        <span className="min-w-0">
          <span className="block truncate text-sm font-semibold text-fg">{exam.lab_name ?? "Laboratório não identificado"}</span>
          <span className="block text-xs text-fg-secondary lg:hidden">
            {exam.collected_at ? `Coleta em ${formatIsoDay(exam.collected_at)}` : "Data da coleta não encontrada"}
          </span>
        </span>
        <span className="hidden text-sm text-fg-secondary lg:block">
          {exam.collected_at ? formatIsoDay(exam.collected_at) : "—"}
        </span>
        <span className="text-sm text-fg-secondary">
          {exam.results} {exam.results === 1 ? "resultado" : "resultados"}
        </span>
        <span className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex h-7 items-center gap-1.5 rounded-full px-2.5 text-xs font-semibold ${
              review ? "bg-attention-bg text-attention-fg" : "bg-normal-bg text-normal-fg"
            }`}
          >
            <Icon name={review ? "info" : "circle-check"} size={14} />
            {review ? "Revisar" : "Pronto"}
          </span>
          {review && (
            <span className="text-xs text-attention-fg">
              {toConfirm} {toConfirm === 1 ? "valor a confirmar" : "valores a confirmar"}
            </span>
          )}
          {!review && exam.critical > 0 && (
            <StatusChip status="critical" label={exam.critical === 1 ? "1 valor crítico" : `${exam.critical} valores críticos`} />
          )}
        </span>
        <Icon name="chevron-right" className="hidden text-fg-secondary lg:block" />
      </Link>
    </li>
  );
}

export function ExamsPage() {
  const [exams, setExams] = useState<ExamSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [next, setNext] = useState<string | null>(null);

  useEffect(() => {
    void listExams().then((r) => {
      if (r.ok) {
        setExams(r.data.exams);
        setNext(r.data.next_before ?? null);
      } else setError(genericMessage(r.problem));
    });
  }, []);

  async function more() {
    if (!next) return;
    const r = await listExams(next);
    if (!r.ok) return setError(genericMessage(r.problem));
    setExams((all) => [...(all ?? []), ...r.data.exams]);
    setNext(r.data.next_before ?? null);
  }

  return (
    <AppShell
      title="Exames"
      subtitle={exams?.length ? subtitle(exams) : "Os resultados lidos dos seus laudos"}
      action={
        <Link
          href="/documentos"
          className="inline-flex h-12 items-center gap-2 rounded-full bg-brand px-5 text-md font-semibold text-fg-on-brand hover:bg-brand-hover"
        >
          <Icon name="upload-cloud" />
          Enviar exames
        </Link>
      }
    >
      {error && (
        <div role="alert" className="rounded-xl border border-critical-solid bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {error}
        </div>
      )}
      <section aria-labelledby="exames-titulo" className="overflow-hidden rounded-2xl border border-line bg-surface">
        <div className="px-5 py-4 lg:px-6">
          <h2 id="exames-titulo" className="text-md font-semibold text-fg">
            Laudos lidos
          </h2>
          <p className="text-xs text-fg-secondary">
            {exams === null
              ? "Carregando…"
              : exams.length
                ? `${exams.length} ${exams.length === 1 ? "exame" : "exames"}`
                : "Nenhum exame lido ainda"}
          </p>
        </div>
        {exams && exams.length === 0 && (
          <div className="flex flex-col items-center gap-2 border-t border-line px-6 py-12 text-center">
            <span className="grid size-16 place-items-center rounded-full bg-brand-subtle text-brand">
              <Icon name="flask-conical" size={26} />
            </span>
            <h3 className="text-md font-semibold text-fg">Seus resultados aparecem aqui</h3>
            <p className="text-sm text-fg-secondary">
              Envie um PDF em{" "}
              <Link href="/documentos" className="font-semibold text-brand underline underline-offset-2">
                Documentos
              </Link>{" "}
              e ligue a leitura automática.
            </p>
          </div>
        )}
        {exams && exams.length > 0 && (
          <>
            <div
              aria-hidden="true"
              className={`hidden border-t border-line bg-subtle px-6 py-3 text-xs font-semibold tracking-wider text-fg-secondary lg:grid ${COLUMNS} lg:gap-4`}
            >
              <span>LABORATÓRIO</span>
              <span>DATA DA COLETA</span>
              <span>RESULTADOS</span>
              <span>ESTADO</span>
              <span />
            </div>
            <ul aria-label="Laudos lidos">
              {exams.map((e) => (
                <ExamRow key={e.id} exam={e} />
              ))}
            </ul>
            {next && (
              <div className="border-t border-line px-5 py-3 lg:px-6">
                <button
                  type="button"
                  onClick={() => void more()}
                  className="min-h-touch text-sm font-semibold text-brand hover:text-brand-hover"
                >
                  Mostrar mais
                </button>
              </div>
            )}
          </>
        )}
        <p className="flex items-center gap-2 border-t border-line px-5 py-4 text-xs text-fg-secondary lg:px-6">
          <Icon name="shield-check" size={14} className="shrink-0 text-brand" />A faixa de referência é a do laudo de cada
          laboratório. {EDUCATIONAL}
        </p>
      </section>
    </AppShell>
  );
}
