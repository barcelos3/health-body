"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { AppShell, useAccount } from "@/components/account/account-shell";
import { SEVERITY } from "@/components/insights/insight-card";
import { StatusChip } from "@/components/status-chip/status-chip";
import { Icon } from "@/components/ui/icon";
import {
  getDashboard,
  getInsights,
  getTrends,
  type AnalyteTrend,
  type Dashboard,
  type DashboardResult,
  type Insight,
  type Insights,
  type Trends,
} from "@/lib/api/analysis";
import { genericMessage } from "@/lib/api/problems";
import { CATEGORIES, criticalFromResults } from "@/lib/exams/labels";
import { formatDate, formatIsoDay, formatMonthYear } from "@/lib/format";
import type { ChipStatus } from "@/lib/status";

/* Relatório para a consulta (Fase 5, PR 11, D1; Penpot: Relatório / A4). Uma página feita para imprimir: o navegador
   imprime ou salva em PDF ("Imprimir → Salvar como PDF"). Nenhum PDF com dado de saúde é gerado nem guardado no
   servidor. Na tela, a folha aparece com a barra de ações; na impressão, só a folha (a moldura some com `print:hidden`).
   Tudo vem das rotas que o Resumo, Tendências e Insights já usam; o texto em volta é fixo. */

export const REPORT_FOOTER =
  "Informação educativa. Não substitui avaliação médica. Estado e tendência vêm de regras fixas, ainda em revisão clínica; os textos da IA têm cada número conferido automaticamente.";
export const REPORT_WARNING =
  "Este relatório tem dados de saúde. Guarde ou descarte com cuidado; ele não fica salvo no Health Body.";

type Data = { dashboard: Dashboard; trends: Trends; insights: Insights };

const MOVEMENT: Record<string, string> = { up: "Subindo", down: "Caindo", flat: "Estável" };
const STATUS_ORDER: Record<string, number> = { critical: 0, abnormal: 1, attention: 2, normal: 3 };

function number(value: string, decimals: number, qualifier: string | null = null): string {
  const nf = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: decimals });
  return `${qualifier ? `${qualifier} ` : ""}${nf.format(Number(value))}`;
}

/** "3,5 a 5,1", "abaixo de 150", "acima de 40" ou "—". */
export function rangeText(r: Pick<DashboardResult, "ref_low" | "ref_high" | "analyte">): string {
  const f = (v: string) => number(v, r.analyte.decimals);
  if (r.ref_low !== null && r.ref_high !== null) return `${f(r.ref_low)} a ${f(r.ref_high)}`;
  if (r.ref_high !== null) return `abaixo de ${f(r.ref_high)}`;
  if (r.ref_low !== null) return `acima de ${f(r.ref_low)}`;
  return "—";
}

/** "LDL colesterol subindo há 5 coletas, já fora da faixa." */
export function signalSentence(t: AnalyteTrend): string {
  const verb = t.streak_movement === "down" ? "caindo" : "subindo";
  const where =
    t.last_status === "normal"
      ? "ainda dentro da faixa"
      : t.last_status === "attention"
        ? "perto do limite"
        : t.last_status
          ? "fora da faixa"
          : null;
  return `${t.analyte.name} ${verb} há ${t.streak} coletas${where ? `, ${where}` : ""}.`;
}

function evidenceText(i: Insight): string {
  return i.evidence
    .map(
      (e) =>
        `${e.analyte.name} ${number(e.value, e.analyte.decimals, e.value_qualifier)} ${e.analyte.canonical_unit} (${formatMonthYear(e.collected_at)})`,
    )
    .join("; ");
}

function Load({ onData, onError }: { onData: (d: Data) => void; onError: (m: string) => void }) {
  useEffect(() => {
    void Promise.all([getDashboard(), getTrends(), getInsights()]).then(([d, t, i]) => {
      const failed = [d, t, i].find((r) => !r.ok);
      if (failed && !failed.ok) return onError(genericMessage(failed.problem));
      if (d.ok && t.ok && i.ok) onData({ dashboard: d.data, trends: t.data, insights: i.data });
    });
  }, [onData, onError]);
  return null;
}

function ResultsTable({ caption, results }: { caption: string; results: DashboardResult[] }) {
  return (
    <div
      // Rola na tela estreita; pelo teclado também (WCAG 2.1.1), e o leitor de tela anuncia o nome.
      role="region"
      aria-label={caption}
      tabIndex={0}
      className="relative max-w-full overflow-x-auto rounded-md print:overflow-visible"
    >
      <table className="w-full min-w-[520px] text-left text-[13px] print:min-w-0 print:text-[11px]">
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-subtle text-[11px] tracking-wider text-fg-secondary">
          <tr>
            {["EXAME", "VALOR", "FAIXA", "ESTADO", "TENDÊNCIA"].map((h) => (
              <th key={h} scope="col" className="px-2 py-2 font-semibold">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {results.map((r) => {
            const chip: ChipStatus | null = r.status ?? (r.ref_low === null && r.ref_high === null ? "no_range" : null);
            return (
              <tr key={r.observation_id} className="border-t border-line break-inside-avoid">
                <th scope="row" className="px-2 py-1.5 font-medium text-fg">
                  {r.analyte.name}
                </th>
                <td className="px-2 py-1.5 text-fg">
                  {number(r.value, r.analyte.decimals, r.value_qualifier)} {r.analyte.canonical_unit}
                </td>
                <td className="px-2 py-1.5 text-fg-secondary">{rangeText(r)}</td>
                <td className="px-2 py-1.5">{chip ? <StatusChip status={chip} /> : "—"}</td>
                <td className="px-2 py-1.5 text-fg-secondary">{r.movement ? MOVEMENT[r.movement] : "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Sheet({ data }: { data: Data }) {
  const { me } = useAccount();
  const { dashboard: d, trends, insights } = data;
  const first = insights.first_collected_at;
  const last = d.last_collected_at;
  const period =
    first && last ? (first === last ? formatMonthYear(last) : `${formatMonthYear(first)} a ${formatMonthYear(last)}`) : null;
  const score = d.score;
  const now = score?.current.score ? Math.round(Number(score.current.score)) : null;
  const rated = score?.current.categories.filter((c) => c.score !== null) ?? [];
  const results = [...(d.latest_exam?.results ?? [])].sort(
    (a, b) => (STATUS_ORDER[a.status ?? "normal"] ?? 4) - (STATUS_ORDER[b.status ?? "normal"] ?? 4),
  );
  const flagged = results.filter((r) => r.status && r.status !== "normal");
  const others = results.filter((r) => !r.status || r.status === "normal");
  const signals = trends.trends.filter((t) => t.signal && t.streak_movement !== "flat").sort((a, b) => b.streak - a.streak);
  const critical = criticalFromResults(d.critical);
  const h3 = "text-[15px] font-bold text-fg print:text-[13px]";

  return (
    <article
      aria-label="Relatório de exames"
      className="mx-auto flex w-full max-w-[794px] flex-col gap-5 rounded-2xl border border-line bg-surface p-6 text-fg shadow-sm lg:p-12 print:max-w-none print:gap-4 print:rounded-none print:border-0 print:p-0 print:shadow-none"
    >
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm font-bold text-brand">Health Body</p>
          <h2 className="text-2xl font-extrabold print:text-xl">Relatório de exames</h2>
        </div>
        <div className="text-right text-xs text-fg-secondary">
          <p className="text-sm font-semibold text-fg">{me.display_name ?? me.email}</p>
          <p>
            {period ? `Período: ${period} · ` : ""}gerado em {formatDate(new Date().toISOString())}
          </p>
        </div>
      </header>
      <p className="flex items-start gap-2 rounded-lg bg-attention-bg px-3 py-2 text-xs text-attention-fg">
        <Icon name="lock" size={14} className="mt-0.5 shrink-0" />
        {REPORT_WARNING}
      </p>
      {critical && (
        <p className="flex items-start gap-2 rounded-lg bg-critical-bg px-3 py-2 text-sm font-semibold text-critical-fg">
          <Icon name="octagon-alert" size={16} className="mt-0.5 shrink-0" />
          {critical}
        </p>
      )}

      <section aria-labelledby="r-nota" className="flex flex-col gap-2 break-inside-avoid">
        <h3 id="r-nota" className={h3}>
          Nota geral
        </h3>
        {now !== null ? (
          <>
            <div className="flex flex-wrap items-end gap-x-6 gap-y-1">
              <p className="flex items-baseline gap-2">
                <span className="text-4xl font-extrabold">{now}</span>
                <span className="text-sm text-fg-secondary">de 100{score?.label ? ` · ${score.label}` : ""}</span>
              </p>
              <p className="text-xs text-fg-secondary">
                Baseada em {rated.length} de {score?.current.total_categories} categorias. A nota resume seus resultados; não é
                diagnóstico.
              </p>
            </div>
            <p className="text-xs text-fg">
              {rated.map((c) => `${CATEGORIES[c.category] ?? c.category} ${Math.round(Number(c.score))}`).join(" · ")}
            </p>
          </>
        ) : (
          <p className="text-sm text-fg-secondary">Sem nota: os resultados lidos não cobrem nenhuma categoria com faixa.</p>
        )}
      </section>

      {d.latest_exam && (
        <section aria-labelledby="r-resultados" className="flex flex-col gap-2">
          <h3 id="r-resultados" className={h3}>
            Resultados da última coleta ({formatIsoDay(d.latest_exam.collected_at)}
            {d.latest_exam.lab_name ? `, ${d.latest_exam.lab_name}` : ""})
          </h3>
          {flagged.length > 0 ? (
            <ResultsTable caption="Resultados fora da faixa ou perto do limite" results={flagged} />
          ) : (
            <p className="text-sm text-fg-secondary">Todos os resultados desta coleta estão dentro da faixa.</p>
          )}
          {flagged.length > 0 && others.length > 0 && (
            <p className="text-xs text-fg-secondary">
              E mais {others.length} {others.length === 1 ? "resultado normal ou sem faixa" : "resultados normais ou sem faixa"},
              na lista completa abaixo.
            </p>
          )}
        </section>
      )}

      <section aria-labelledby="r-sinais" className="flex flex-col gap-2 break-inside-avoid">
        <h3 id="r-sinais" className={h3}>
          Sinais para acompanhar
        </h3>
        {signals.length > 0 ? (
          <ul className="flex list-disc flex-col gap-1 pl-5 text-sm">
            {signals.map((t) => (
              <li key={t.analyte.slug}>{signalSentence(t)}</li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-fg-secondary">Nenhum exame mudou na mesma direção em 3 ou mais coletas seguidas.</p>
        )}
      </section>

      <section aria-labelledby="r-insights" className="flex flex-col gap-2">
        <h3 id="r-insights" className={h3}>
          Insights da IA
        </h3>
        {!insights.enabled ? (
          <p className="text-sm text-fg-secondary">Os insights da IA estão desligados.</p>
        ) : insights.insights.length === 0 ? (
          <p className="text-sm text-fg-secondary">Ainda não há insights.</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {insights.insights.map((i) => (
              <li key={i.id} className="flex flex-col gap-1 rounded-lg border border-line p-3 break-inside-avoid">
                <p className="flex flex-wrap items-center gap-2">
                  <StatusChip status={SEVERITY[i.severity].chip} label={SEVERITY[i.severity].label} />
                  <span className="text-sm font-semibold">{i.title}</span>
                </p>
                <p className="text-sm">{i.body}</p>
                {i.evidence.length > 0 && <p className="text-xs text-fg-secondary">Em que se baseia: {evidenceText(i)}</p>}
              </li>
            ))}
          </ul>
        )}
      </section>

      {others.length > 0 && (
        <section aria-labelledby="r-todos" className="flex flex-col gap-2 print:break-before-page">
          <h3 id="r-todos" className={h3}>
            {flagged.length > 0 ? "Demais resultados da última coleta" : "Resultados"}
          </h3>
          <ResultsTable caption="Demais resultados da última coleta" results={others} />
        </section>
      )}

      <footer className="border-t border-line pt-3 text-[11px] text-fg-secondary">{REPORT_FOOTER}</footer>
    </article>
  );
}

export function ReportPage() {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const empty = data && data.dashboard.collections === 0;

  return (
    <AppShell
      title="Relatório para a consulta"
      subtitle="Para levar ao médico: imprima ou salve em PDF pelo navegador"
      action={
        data && !empty ? (
          <button
            type="button"
            onClick={() => window.print()}
            className="inline-flex h-11 items-center gap-2 rounded-md bg-brand px-4 text-sm font-semibold text-fg-on-brand hover:bg-brand-hover"
          >
            <Icon name="download" size={16} />
            Imprimir ou salvar em PDF
          </button>
        ) : null
      }
    >
      <Load onData={setData} onError={setError} />
      {error && (
        <div role="alert" className="rounded-xl border border-critical-solid bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {error}
        </div>
      )}
      {!data && !error && (
        <p role="status" className="text-sm text-fg-secondary">
          Carregando…
        </p>
      )}
      {empty && (
        <section className="flex max-w-2xl flex-col gap-3 rounded-2xl border border-line bg-surface p-6">
          <h2 className="text-xl font-bold text-fg">Ainda não há o que relatar</h2>
          <p className="text-sm text-fg-secondary">O relatório aparece quando houver pelo menos um exame lido e pronto.</p>
          <Link href="/documentos" className="text-sm font-semibold text-brand underline-offset-2 hover:underline">
            Enviar exames
          </Link>
        </section>
      )}
      {data && !empty && (
        <>
          <div className="flex flex-col gap-2 lg:hidden print:hidden">
            <button
              type="button"
              onClick={() => window.print()}
              className="inline-flex h-12 items-center justify-center gap-2 rounded-full bg-brand px-4 text-sm font-semibold text-fg-on-brand"
            >
              <Icon name="download" size={16} />
              Imprimir ou salvar em PDF
            </button>
          </div>
          <p className="text-xs text-fg-secondary print:hidden">
            O PDF é feito pelo seu navegador, no seu aparelho. O Health Body não gera nem guarda cópia.
          </p>
          <Sheet data={data} />
        </>
      )}
    </AppShell>
  );
}
