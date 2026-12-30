"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { AppShell } from "@/components/account/account-shell";
import { SeriesChart } from "@/components/analysis/series-chart";
import { EDUCATIONAL } from "@/components/exams/exams-page";
import { InsightCard, inSentence } from "@/components/insights/insight-card";
import { StatusChip } from "@/components/status-chip/status-chip";
import { Icon } from "@/components/ui/icon";
import { getInsights, getSeries, type AnalyteSeries, type Insights, type SeriesPoint } from "@/lib/api/analysis";
import { genericMessage } from "@/lib/api/problems";
import { CATEGORIES } from "@/lib/exams/labels";
import { formatIsoDay, formatMonthYear } from "@/lib/format";
import type { ChipStatus } from "@/lib/status";

/* Página do analito (Fase 4, board Exame / LDL): a última coleta com o estado, o gráfico com a faixa, a variação no
   período, o sinal de "mesma direção em várias coletas" e o histórico. Com uma coleta só, "sem dados suficientes"
   para tendência. Tudo vem calculado do worker (`GET /v1/analytes/{slug}/series`). */

type Period = "6m" | "1y" | "all";
const PERIODS: { id: Period; label: string; days: number | null }[] = [
  { id: "6m", label: "6 meses", days: 183 },
  { id: "1y", label: "1 ano", days: 366 },
  { id: "all", label: "Tudo", days: null },
];

function dayNumber(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number);
  return Date.UTC(y, m - 1, d) / 86_400_000;
}

export function referenceLabel(p: SeriesPoint | undefined, unit: string, fmt: (n: number) => string): string | null {
  if (!p || (p.ref_low === null && p.ref_high === null)) return null;
  const source = p.ref_source === "catalog" ? " (referência geral, o laudo não trouxe)" : "";
  if (p.ref_low !== null && p.ref_high !== null)
    return `Faixa: ${fmt(Number(p.ref_low))} a ${fmt(Number(p.ref_high))} ${unit}${source}`;
  if (p.ref_high !== null) return `Faixa desejável: abaixo de ${fmt(Number(p.ref_high))} ${unit}${source}`;
  return `Faixa desejável: acima de ${fmt(Number(p.ref_low))} ${unit}${source}`;
}

function shortReference(p: SeriesPoint, fmt: (n: number) => string): string {
  if (p.ref_low !== null && p.ref_high !== null) return `${fmt(Number(p.ref_low))} a ${fmt(Number(p.ref_high))}`;
  if (p.ref_high !== null) return `< ${fmt(Number(p.ref_high))}`;
  if (p.ref_low !== null) return `> ${fmt(Number(p.ref_low))}`;
  return "—";
}

function chipOf(p: SeriesPoint): ChipStatus | null {
  if (p.status) return p.status;
  return p.ref_low === null && p.ref_high === null ? "no_range" : null;
}

function signed(n: number, fmt: (n: number) => string): string {
  if (n === 0) return "0";
  return `${n > 0 ? "+" : "−"}${fmt(Math.abs(n))}`;
}

function Delta({ value, fmt }: { value: number | null; fmt: (n: number) => string }) {
  if (value === null) return <span className="text-fg-secondary">—</span>;
  return (
    <span className="inline-flex items-center gap-1 text-fg">
      {value !== 0 && <Icon name={value > 0 ? "trending-up" : "trending-down"} size={14} className="text-fg-secondary" />}
      {signed(value, fmt)}
    </span>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl bg-subtle px-4 py-3">
      <span className="block text-xs text-fg-secondary">{label}</span>
      <span className="block text-sm font-medium text-fg">{value}</span>
    </div>
  );
}

export function AnalytePage({ slug }: { slug: string }) {
  const [data, setData] = useState<AnalyteSeries | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [period, setPeriod] = useState<Period>("all");
  const [insights, setInsights] = useState<Insights | null>(null);

  useEffect(() => {
    void getSeries(slug).then((r) => (r.ok ? setData(r.data) : setError(genericMessage(r.problem))));
    // Os insights são um extra: se não vierem, a página segue sem eles.
    void getInsights(slug).then((r) => r.ok && setInsights(r.data));
  }, [slug]);

  const fmt = useMemo(() => {
    const nf = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: data?.analyte.decimals ?? 2 });
    return (n: number) => nf.format(n);
  }, [data]);

  const all = useMemo(() => data?.points ?? [], [data]);
  const lastPoint = all.at(-1);
  const shown = useMemo(() => {
    const days = PERIODS.find((p) => p.id === period)?.days ?? null;
    if (days === null || !lastPoint) return all;
    const end = dayNumber(lastPoint.collected_at);
    return all.filter((p) => end - dayNumber(p.collected_at) <= days);
  }, [all, lastPoint, period]);

  const unit = data?.analyte.canonical_unit ?? "";
  const trend = data?.trend ?? null;
  const labs = new Set(all.map((p) => p.lab_name).filter(Boolean));
  const firstShown = shown[0];
  const change = shown.length >= 2 ? Number(shown.at(-1)!.value) - Number(firstShown.value) : null;
  const changePct =
    change !== null && Number(firstShown.value) !== 0 ? (change / Math.abs(Number(firstShown.value))) * 100 : null;
  const pct = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1, signDisplay: "always" });
  const reference = referenceLabel(lastPoint, unit, fmt);
  const lastChip = lastPoint ? chipOf(lastPoint) : null;
  const name = data?.analyte.name ?? "Exame";

  const summary = lastPoint
    ? `${name}: ${fmt(Number(lastPoint.value))} ${unit} em ${formatIsoDay(lastPoint.collected_at)}` +
      (change !== null && firstShown
        ? `, ${signed(change, fmt)} ${unit} desde ${formatMonthYear(firstShown.collected_at)}.`
        : ".")
    : name;

  return (
    <AppShell
      title={name}
      subtitle={
        data
          ? [
              `Exames › ${CATEGORIES[data.analyte.category] ?? data.analyte.category}`,
              lastPoint ? `última coleta em ${formatIsoDay(lastPoint.collected_at)}` : null,
              lastPoint?.lab_name ?? null,
            ]
              .filter(Boolean)
              .join(" · ")
          : undefined
      }
    >
      {error && (
        <div role="alert" className="rounded-xl border border-critical-solid bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {error}
        </div>
      )}
      {lastPoint?.status === "critical" && (
        <div className="flex items-start gap-3 rounded-xl bg-critical-bg px-4 py-3 text-sm font-medium text-critical-fg">
          <Icon name="octagon-alert" size={18} className="mt-0.5 shrink-0" />
          <p>
            {name} em {fmt(Number(lastPoint.value))} {unit}, {lastPoint.status_side === "low" ? "muito abaixo" : "muito acima"} da
            faixa. Procure atendimento médico.
          </p>
        </div>
      )}
      {data && all.length === 0 && (
        <section className="flex flex-col items-start gap-3 rounded-2xl border border-line bg-surface p-6">
          <h2 className="text-lg font-semibold text-fg">Ainda não há resultados deste exame</h2>
          <p className="text-sm text-fg-secondary">
            Quando um laudo com {name} for lido e estiver pronto, o valor e o histórico aparecem aqui.
          </p>
          <Link href="/documentos" className="text-sm font-semibold text-brand underline-offset-2 hover:underline">
            Enviar exames
          </Link>
        </section>
      )}
      {data && lastPoint && (
        <section
          aria-label="Última coleta e evolução"
          className="flex min-w-0 flex-col gap-5 rounded-2xl border border-line bg-surface p-5 lg:p-6"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-md font-semibold text-fg">{name}</h2>
              {reference && <p className="text-xs text-fg-secondary">{reference}</p>}
            </div>
            {all.length >= 2 && (
              <div role="group" aria-label="Período" className="flex rounded-full bg-subtle p-1">
                {PERIODS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    aria-pressed={period === p.id}
                    onClick={() => setPeriod(p.id)}
                    className={`min-h-10 rounded-full px-4 text-sm ${
                      period === p.id ? "bg-surface font-semibold text-fg shadow-sm" : "text-fg-secondary hover:text-fg"
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-4xl font-bold text-fg">
              {lastPoint.value_qualifier ? `${lastPoint.value_qualifier} ` : ""}
              {fmt(Number(lastPoint.value))}
            </span>
            <span className="text-md text-fg-secondary">{unit}</span>
            {lastChip && <StatusChip status={lastChip} />}
            {trend?.previous_change != null && (
              <span className="inline-flex items-center gap-1 text-xs text-fg-secondary">
                <Delta value={Number(trend.previous_change)} fmt={fmt} /> vs. exame anterior
              </span>
            )}
          </div>
          {shown.length >= 2 ? (
            <SeriesChart
              points={shown}
              low={lastPoint.ref_low === null ? null : Number(lastPoint.ref_low)}
              high={lastPoint.ref_high === null ? null : Number(lastPoint.ref_high)}
              unit={unit}
              format={fmt}
              summary={summary}
            />
          ) : (
            <p className="rounded-xl bg-subtle px-4 py-3 text-sm text-fg-secondary">
              {all.length >= 2
                ? "Só uma coleta neste período. Escolha um período maior para ver a evolução."
                : "Sem dados suficientes para a tendência: com uma coleta só, ainda não dá para ver se o valor está subindo ou descendo. Envie exames de outras datas para acompanhar."}
            </p>
          )}
          {trend?.signal && (
            <p className="flex items-start gap-2 rounded-xl bg-attention-bg px-4 py-3 text-sm text-attention-fg">
              <Icon
                name={trend.streak_movement === "down" ? "trending-down" : "trending-up"}
                size={18}
                className="mt-0.5 shrink-0"
              />
              {trend.streak_movement === "down" ? "Descendo" : "Subindo"} há {trend.streak} coletas seguidas. Isso é um sinal para
              acompanhar, não um diagnóstico.
            </p>
          )}
          {shown.length >= 2 && firstShown && (
            <div className="grid gap-3 sm:grid-cols-3">
              <Tile
                label="Primeiro exame"
                value={`${fmt(Number(firstShown.value))} ${unit} · ${formatMonthYear(firstShown.collected_at)}`}
              />
              <Tile
                label="Variação no período"
                value={`${signed(change ?? 0, fmt)} ${unit}${changePct !== null ? ` (${pct.format(changePct)}%)` : ""}`}
              />
              <Tile label="Exames no período" value={`${shown.length} ${shown.length === 1 ? "resultado" : "resultados"}`} />
            </div>
          )}
        </section>
      )}
      {data && lastPoint && insights && (
        <section aria-labelledby="insights-analito" className="flex min-w-0 flex-col gap-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 id="insights-analito" className="text-md font-semibold text-fg">
              O que a IA notou
            </h2>
            <Link href="/insights" className="text-sm font-semibold text-brand underline-offset-2 hover:underline">
              {insights.enabled ? "Ver todos os insights" : "Ligar insights"}
            </Link>
          </div>
          {insights.enabled && insights.insights.length > 0 ? (
            insights.insights.map((i) => (
              <InsightCard key={i.id} insight={i} headingLevel={3} hideLink={i.analyte?.slug === slug} />
            ))
          ) : (
            <p className="rounded-xl bg-subtle px-4 py-3 text-sm text-fg-secondary">
              {!insights.enabled
                ? `Com os insights ligados, a IA explica em poucas palavras como o seu ${inSentence(name)} mudou.`
                : all.length < 2
                  ? `Com mais coletas, a IA conta aqui como o seu ${inSentence(name)} mudou ao longo do tempo.`
                  : "Ainda não há insight sobre este exame."}
            </p>
          )}
        </section>
      )}
      {data && all.length > 0 && (
        <section aria-labelledby="historico" className="min-w-0 overflow-hidden rounded-2xl border border-line bg-surface">
          <div className="flex flex-wrap items-baseline justify-between gap-2 px-5 py-4 lg:px-6">
            <h2 id="historico" className="text-md font-semibold text-fg">
              Histórico de coletas
            </h2>
            <span className="text-xs text-fg-secondary">
              {all.length} {all.length === 1 ? "coleta" : "coletas"} · {labs.size}{" "}
              {labs.size === 1 ? "laboratório" : "laboratórios"}
            </span>
          </div>
          <div className="relative max-w-full overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-sm">
              <thead className="bg-subtle text-xs tracking-wider text-fg-secondary">
                <tr>
                  <th scope="col" className="px-5 py-3 font-semibold lg:px-6">
                    DATA DA COLETA
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">
                    VALOR
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">
                    VARIAÇÃO
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">
                    LABORATÓRIO
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">
                    REFERÊNCIA
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">
                    ESTADO
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">
                    <span className="sr-only">Exame</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {[...all].reverse().map((p, i, rev) => {
                  const prev = rev[i + 1];
                  const chip = chipOf(p);
                  return (
                    <tr key={p.observation_id} className="border-t border-line">
                      <td className="px-5 py-3 text-fg lg:px-6">{formatIsoDay(p.collected_at)}</td>
                      <td className="px-3 py-3 text-fg">
                        {p.value_qualifier ? `${p.value_qualifier} ` : ""}
                        {fmt(Number(p.value))} {unit}
                      </td>
                      <td className="px-3 py-3">
                        <Delta value={prev ? Number(p.value) - Number(prev.value) : null} fmt={fmt} />
                      </td>
                      <td className="px-3 py-3 text-fg">{p.lab_name ?? "—"}</td>
                      <td className="px-3 py-3 text-fg-secondary">{shortReference(p, fmt)}</td>
                      <td className="px-3 py-3">
                        {chip ? <StatusChip status={chip} /> : <span className="text-fg-secondary">—</span>}
                      </td>
                      <td className="px-3 py-3">
                        <Link
                          href={`/exames/${p.exam_id}`}
                          className="text-sm font-semibold text-brand underline-offset-2 hover:underline"
                        >
                          Ver exame
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="flex items-center gap-2 border-t border-line px-5 py-4 text-xs text-fg-secondary lg:px-6">
            <Icon name="shield-check" size={14} className="shrink-0 text-brand" />O estado usa a faixa de cada laudo e regras
            fixas, ainda em revisão clínica. {EDUCATIONAL}
          </p>
        </section>
      )}
    </AppShell>
  );
}
