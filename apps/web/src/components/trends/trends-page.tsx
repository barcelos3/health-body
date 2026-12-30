"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { AppShell } from "@/components/account/account-shell";
import { inSentence } from "@/components/insights/insight-card";
import { StatusChip } from "@/components/status-chip/status-chip";
import { Icon } from "@/components/ui/icon";
import {
  getCompare,
  getScores,
  getTrends,
  type AnalyteTrend,
  type Compare,
  type CompareItem,
  type Scores,
  type Trends,
} from "@/lib/api/analysis";
import { genericMessage } from "@/lib/api/problems";
import { CATEGORIES } from "@/lib/exams/labels";
import { formatIsoDay, formatMonthYear } from "@/lib/format";
import type { ChipStatus } from "@/lib/status";

import { CompareAnalytes } from "./compare-analytes";
import { CompareDatesDialog, type Range } from "./compare-dates-dialog";
import { LINE_STYLES, LineSwatch, ScoreChart, type ChartLine } from "./score-chart";

/* Tendências (Fase 5, PR 7; Penpot: Tendências / Desktop e Mobile, Uma coleta só). A evolução da nota geral e de até 3
   categorias (`GET /v1/scores`), o que mudou entre as duas últimas coletas (`GET /v1/compare`, com a mesma regra da
   tendência do worker, D6) e os exames que vêm mudando na mesma direção há várias coletas (`GET /v1/trends`). Tudo é
   calculado na API e no worker; aqui só o texto. "Comparar datas" e "Comparar analitos" (PR 8) trocam a comparação e põem vários exames num gráfico. */

export const SIGNAL_NOTE = "Isso é um sinal para acompanhar, não um diagnóstico.";

type Data = { scores: Scores; trends: Trends; compare: Compare };
type Filter = "all" | "improving" | "worsening";

const card = "flex min-w-0 flex-col gap-4 rounded-2xl border border-line bg-surface p-5 lg:p-6";
const primaryButton =
  "inline-flex h-11 items-center justify-center gap-2 rounded-md bg-brand px-4 text-sm font-semibold text-fg-on-brand hover:bg-brand-hover";
const outlineButton =
  "inline-flex h-11 items-center justify-center gap-2 rounded-md border border-line bg-surface px-4 text-sm font-semibold text-fg hover:bg-subtle";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const pctFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: "always" });

/** "Glicose, ferritina, TSH e mais 3". */
export function nameList(names: string[], max = 3): string {
  const shown = names.slice(0, max).map((n, i) => (i === 0 ? n : inSentence(n)));
  const rest = names.length - shown.length;
  if (rest > 0) return `${shown.join(", ")} e mais ${rest}`;
  if (shown.length <= 1) return shown.join("");
  return `${shown.slice(0, -1).join(", ")} e ${shown.at(-1)}`;
}

/** Valor de um lado da comparação, com o qualificador e as casas do analito. */
function sideValue(item: CompareItem, side: "before" | "after"): string {
  const s = item[side];
  const nf = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: item.analyte.decimals });
  return `${s.value_qualifier ? `${s.value_qualifier} ` : ""}${nf.format(Number(s.value))}`;
}

/** "Subindo há 5 coletas · ainda normal". */
export function signalLine(t: AnalyteTrend): string {
  const verb = t.streak_movement === "down" ? "Caindo" : "Subindo";
  const where =
    t.last_status === "normal"
      ? "ainda normal"
      : t.last_status === "attention"
        ? "perto do limite"
        : t.last_status === "abnormal" || t.last_status === "critical"
          ? "fora da faixa"
          : null;
  return `${verb} há ${t.streak} coletas${where ? ` · ${where}` : ""}`;
}

export function trendsSubtitle(dates: string[]): string {
  if (dates.length === 0) return "Ainda não há exames lidos";
  if (dates.length === 1) return `1 coleta, de ${formatMonthYear(dates[0])}`;
  return `Como seus resultados mudaram em ${dates.length} coletas, de ${formatMonthYear(dates[0])} a ${formatMonthYear(dates.at(-1)!)}`;
}

/** Linha curta do celular (Tendências / Mobile): "5 coletas · mar/25 a dez/26". */
export function trendsShortSubtitle(dates: string[]): string {
  if (dates.length < 2) return trendsSubtitle(dates);
  return `${dates.length} coletas · ${formatMonthYear(dates[0])} a ${formatMonthYear(dates.at(-1)!)}`;
}

function Load({ onData, onError }: { onData: (d: Data) => void; onError: (m: string) => void }) {
  // Dentro da moldura: só monta com a sessão recuperada.
  useEffect(() => {
    void Promise.all([getScores(), getTrends(), getCompare()]).then(([s, t, c]) => {
      const failed = [s, t, c].find((r) => !r.ok);
      if (failed && !failed.ok) return onError(genericMessage(failed.problem));
      if (s.ok && t.ok && c.ok) onData({ scores: s.data, trends: t.data, compare: c.data });
    });
  }, [onData, onError]);
  return null;
}

function NotEnough({ dates }: { dates: string[] }) {
  const none = dates.length === 0;
  return (
    <section aria-labelledby="sem-tendencia" className={`${card} max-w-2xl lg:p-8`}>
      <h2 id="sem-tendencia" className="text-xl font-bold text-fg">
        {none ? "Seus exames aparecem aqui" : "Ainda não dá para ver tendências"}
      </h2>
      <p className="text-sm text-fg-secondary">
        {none
          ? "Envie os PDFs dos seus exames. A partir da segunda coleta aparecem a evolução da nota, o que melhorou e o que piorou e os sinais para acompanhar."
          : "Com uma coleta só, não dá para saber o que mudou. A partir da segunda coleta aparecem a evolução da nota, o que melhorou e o que piorou e os sinais para acompanhar."}
      </p>
      <div className="flex flex-wrap gap-3">
        <Link href="/documentos" className={primaryButton}>
          <Icon name="upload-cloud" size={16} />
          {none ? "Enviar exames" : "Enviar exames de outras datas"}
        </Link>
        <Link href="/" className={outlineButton}>
          Ver o resumo
        </Link>
      </div>
      <p className="text-xs text-fg-muted">Sinais para acompanhar, não diagnósticos.</p>
    </section>
  );
}

function ScoreEvolution({ scores }: { scores: Scores }) {
  const history = scores.history;
  const days = history.map((h) => h.collected_at);
  // As 3 categorias com a nota mais baixa na última coleta: as que mais pedem atenção.
  const categories = (scores.current?.categories ?? [])
    .filter((c) => c.score !== null)
    .sort((a, b) => Number(a.score) - Number(b.score))
    .slice(0, 3)
    .map((c) => c.category);
  const [hidden, setHidden] = useState<string[]>([]);
  const series: ChartLine[] = [
    {
      key: "geral",
      label: "Nota geral",
      ...LINE_STYLES[0],
      values: history.map((h) => ({ day: h.collected_at, value: h.score === null ? null : Math.round(Number(h.score)) })),
    },
    ...categories.map((c, i) => ({
      key: c,
      label: CATEGORIES[c] ?? c,
      ...LINE_STYLES[i + 1],
      values: history.map((h) => {
        const v = h.categories[c];
        return { day: h.collected_at, value: v === null || v === undefined ? null : Math.round(Number(v)) };
      }),
    })),
  ];
  const overall = series[0].values.filter((v) => v.value !== null);
  const now = overall.at(-1);
  const start = overall[0];
  const change = now && start && overall.length >= 2 ? now.value! - start.value! : null;
  const shown = series.filter((l) => !hidden.includes(l.key));
  const summary =
    now && start
      ? `Nota geral de ${start.value} em ${formatMonthYear(start.day)} para ${now.value} em ${formatMonthYear(now.day)}.`
      : "Evolução da nota de saúde.";

  return (
    <section aria-labelledby="evolucao" className={card}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="evolucao" className="text-md font-semibold text-fg">
            Evolução da nota de saúde
          </h2>
          <p className="text-xs text-fg-secondary">Nota geral e por categoria, de 0 a 100 · não é diagnóstico</p>
        </div>
        {now && (
          <p className="flex items-baseline gap-2">
            <span className="text-4xl font-extrabold text-fg">{now.value}</span>
            {change !== null && start && (
              <span className="text-sm text-fg-secondary">
                {change === 0
                  ? `igual a ${formatMonthYear(start.day)}`
                  : `${change > 0 ? "+" : "−"}${plural(Math.abs(change), "ponto", "pontos")} desde ${formatMonthYear(start.day)}`}
              </span>
            )}
          </p>
        )}
      </div>
      <ScoreChart days={days} lines={shown} summary={summary} />
      <div role="group" aria-label="Séries do gráfico" className="flex flex-wrap gap-2">
        {series.map((l, i) => {
          const on = !hidden.includes(l.key);
          return (
            <button
              key={l.key}
              type="button"
              aria-pressed={on}
              disabled={i === 0}
              onClick={() => setHidden((h) => (on ? [...h, l.key] : h.filter((k) => k !== l.key)))}
              className={`inline-flex min-h-10 items-center gap-2 rounded-full border px-3 text-sm ${
                on ? "border-line-strong bg-surface text-fg" : "border-line bg-subtle text-fg-muted line-through"
              } disabled:cursor-default`}
            >
              <LineSwatch stroke={l.stroke} dash={l.dash} thick={i === 0} />
              {l.label}
            </button>
          );
        })}
      </div>
      <details className="text-sm">
        <summary className="inline-flex min-h-touch cursor-pointer items-center font-semibold text-brand">Ver os números</summary>
        <div className="relative mt-2 max-w-full overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Nota por data de coleta</caption>
            <thead className="text-xs text-fg-secondary">
              <tr>
                <th scope="col" className="py-2 pr-3 font-semibold">
                  Coleta
                </th>
                {series.map((l) => (
                  <th key={l.key} scope="col" className="px-3 py-2 font-semibold">
                    {l.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {days.map((d, di) => (
                <tr key={d} className="border-t border-line">
                  <th scope="row" className="py-2 pr-3 font-normal text-fg">
                    {formatIsoDay(d)}
                  </th>
                  {series.map((l) => (
                    <td key={l.key} className="px-3 py-2 text-fg">
                      {l.values[di].value ?? "—"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  );
}

function SinceLast({
  compare,
  chosen,
  onPick,
  onReset,
}: {
  compare: Compare;
  chosen: boolean;
  onPick: () => void;
  onReset: () => void;
}) {
  const { counts, items } = compare;
  const names = (d: CompareItem["direction"]) => items.filter((i) => i.direction === d).map((i) => i.analyte.name);
  const tiles: { label: string; n: number; detail: string; icon: "trending-up" | "trending-down" | "minus"; tone: string }[] = [
    {
      label: "Melhoraram",
      n: counts.improved,
      detail: nameList(names("improving")),
      icon: "trending-up",
      tone: "text-normal-fg",
    },
    {
      label: "Pioraram",
      n: counts.worsened,
      detail: nameList(names("worsening")),
      icon: "trending-down",
      tone: "text-attention-fg",
    },
    {
      label: "Estáveis",
      n: counts.stable,
      detail: "Mudança pequena perto da faixa de referência",
      icon: "minus",
      tone: "text-fg-secondary",
    },
  ];
  return (
    <section aria-labelledby="desde" className={card}>
      <div>
        <h2 id="desde" className="text-md font-semibold text-fg">
          {chosen ? "Entre as datas escolhidas" : "Desde a última coleta"}
        </h2>
        {compare.from && compare.to && (
          <p className="text-xs text-fg-secondary">
            {formatIsoDay(compare.from)} → {formatIsoDay(compare.to)} ·{" "}
            {plural(items.length, "analito comparado", "analitos comparados")}
          </p>
        )}
      </div>
      <ul className="grid grid-cols-3 gap-3 lg:grid-cols-1">
        {tiles.map((t) => (
          <li key={t.label} className="flex min-w-0 flex-col gap-1 rounded-xl bg-subtle p-4">
            <span className={`inline-flex items-center gap-2 text-2xl font-bold ${t.tone}`}>
              <Icon name={t.icon} size={18} />
              {t.n}
            </span>
            <span className="text-sm font-medium text-fg">{t.label}</span>
            {t.n > 0 && <span className="hidden text-xs text-fg-secondary lg:block">{t.detail}</span>}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-x-4">
        <button
          type="button"
          onClick={onPick}
          className="inline-flex min-h-touch items-center gap-1 text-sm font-semibold text-brand lg:hidden"
        >
          <Icon name="calendar" size={16} />
          Comparar datas
        </button>
        {chosen && (
          <button
            type="button"
            onClick={onReset}
            className="inline-flex min-h-touch items-center text-sm font-semibold text-brand"
          >
            Voltar às duas últimas coletas
          </button>
        )}
      </div>
      {counts.other > 0 && (
        <p className="text-xs text-fg-secondary">
          {plural(counts.other, "exame sem direção", "exames sem direção")} (sem faixa de referência ou com valor tipo “&lt;
          0,5”).
        </p>
      )}
    </section>
  );
}

const DIRECTION_CHIP: Record<string, { chip: ChipStatus; label: string }> = {
  improving: { chip: "normal", label: "Melhorou" },
  worsening: { chip: "attention", label: "Piorou" },
};

function WhatChanged({ compare, chosen }: { compare: Compare; chosen: boolean }) {
  const period = chosen ? "entre as datas escolhidas" : "entre as duas últimas coletas";
  const [filter, setFilter] = useState<Filter>("all");
  const changed = compare.items.filter((i) => i.direction === "improving" || i.direction === "worsening");
  const shown = filter === "all" ? changed : changed.filter((i) => i.direction === filter);
  const filters: { id: Filter; label: string }[] = [
    { id: "all", label: "Todos" },
    { id: "improving", label: "Melhoraram" },
    { id: "worsening", label: "Pioraram" },
  ];
  return (
    <section aria-labelledby="mudou" className={card}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="mudou" className="text-md font-semibold text-fg">
          O que mudou
        </h2>
        <div role="group" aria-label="Filtrar o que mudou" className="flex rounded-full bg-subtle p-1">
          {filters.map((f) => (
            <button
              key={f.id}
              type="button"
              aria-pressed={filter === f.id}
              onClick={() => setFilter(f.id)}
              className={`min-h-10 rounded-full px-4 text-sm ${
                filter === f.id ? "bg-surface font-semibold text-fg shadow-sm" : "text-fg-secondary hover:text-fg"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>
      {shown.length === 0 ? (
        <p className="rounded-xl bg-subtle px-4 py-3 text-sm text-fg-secondary">
          {changed.length === 0
            ? `Nada mudou o bastante ${period}.`
            : filter === "improving"
              ? `Nenhum exame melhorou ${period}.`
              : `Nenhum exame piorou ${period}.`}
        </p>
      ) : (
        <ul className="flex flex-col">
          {shown.map((i) => {
            const d = DIRECTION_CHIP[i.direction!];
            return (
              <li
                key={i.analyte.slug}
                className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 border-t border-line py-3 first:border-t-0 sm:grid-cols-[minmax(0,1fr)_auto_auto_auto]"
              >
                <div className="min-w-0">
                  <Link
                    href={`/exames/analito/${i.analyte.slug}`}
                    className="font-medium text-fg underline-offset-2 hover:underline"
                  >
                    {i.analyte.name}
                  </Link>
                  <span className="block text-xs text-fg-secondary">{CATEGORIES[i.analyte.category] ?? i.analyte.category}</span>
                </div>
                <span className="text-sm text-fg sm:text-right">
                  {sideValue(i, "before")} → {sideValue(i, "after")} {i.analyte.canonical_unit}
                </span>
                <span className="text-sm text-fg-secondary sm:w-16 sm:text-right">
                  {i.change_pct === null ? "" : `${pctFormat.format(Number(i.change_pct))}%`}
                </span>
                <span className="sm:w-24 sm:text-right">
                  <StatusChip status={d.chip} label={d.label} />
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function Signals({ trends }: { trends: Trends }) {
  const items = trends.trends.filter((t) => t.signal && t.streak_movement !== "flat").sort((a, b) => b.streak - a.streak);
  return (
    <section aria-labelledby="direcao" className={card}>
      <div>
        <h2 id="direcao" className="text-md font-semibold text-fg">
          Atenção à direção
        </h2>
        <p className="text-xs text-fg-secondary">Mesma direção em 3 ou mais coletas seguidas</p>
      </div>
      {items.length === 0 ? (
        <p className="rounded-xl bg-subtle px-4 py-3 text-sm text-fg-secondary">
          Nenhum exame mudou na mesma direção em 3 ou mais coletas seguidas.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((t) => (
            <li key={t.analyte.slug}>
              <Link
                href={`/exames/analito/${t.analyte.slug}`}
                className="flex min-h-touch items-center gap-3 rounded-xl bg-subtle px-4 py-3 hover:bg-brand-subtle"
              >
                <Icon
                  name={t.streak_movement === "down" ? "trending-down" : "trending-up"}
                  size={18}
                  className="shrink-0 text-attention-fg"
                />
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium text-fg">{t.analyte.name}</span>
                  <span className="block text-xs text-fg-secondary">{signalLine(t)}</span>
                </span>
                <Icon name="chevron-right" size={16} className="shrink-0 text-fg-secondary" />
              </Link>
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-fg-secondary">{SIGNAL_NOTE}</p>
    </section>
  );
}

export function TrendsPage() {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  // Quem abriu "Comparar datas": o foco volta para ele quando o diálogo fecha (o diálogo sai da árvore).
  const opener = useRef<HTMLElement | null>(null);
  const openPicker = () => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setPicking(true);
  };
  const closePicker = () => {
    setPicking(false);
    requestAnimationFrame(() => opener.current?.focus());
  };
  // Datas escolhidas em "Comparar datas" e a comparação delas; sem escolha, a das duas últimas coletas.
  const [range, setRange] = useState<Range | null>(null);
  const [chosenCompare, setChosenCompare] = useState<Compare | null>(null);
  const [compareError, setCompareError] = useState<string | null>(null);
  const dates = data?.compare.dates ?? [];
  const compare = (range && chosenCompare) || data?.compare;

  async function compareDates(r: Range) {
    closePicker();
    setCompareError(null);
    const res = await getCompare(r);
    if (!res.ok) return setCompareError(genericMessage(res.problem));
    setRange(r);
    setChosenCompare(res.data);
  }

  function reset() {
    setRange(null);
    setChosenCompare(null);
  }

  return (
    <AppShell
      title="Tendências"
      subtitle={data ? trendsSubtitle(dates) : undefined}
      action={
        data && dates.length >= 2 ? (
          <button type="button" onClick={openPicker} className={outlineButton}>
            <Icon name="calendar" size={16} />
            Comparar datas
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
      {data && <p className="-mt-3 text-xs text-fg-secondary lg:hidden">{trendsShortSubtitle(dates)}</p>}
      {data && dates.length < 2 && <NotEnough dates={dates} />}
      {compareError && (
        <div role="alert" className="rounded-xl border border-critical-solid bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {compareError}
        </div>
      )}
      {data && dates.length >= 2 && (
        <>
          <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,340px)] lg:gap-6">
            <ScoreEvolution scores={data.scores} />
            <SinceLast compare={compare!} chosen={!!range} onPick={openPicker} onReset={reset} />
          </div>
          <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,340px)] lg:gap-6">
            <WhatChanged compare={compare!} chosen={!!range} />
            <Signals trends={data.trends} />
          </div>
          <CompareAnalytes trends={data.trends.trends} />
          {picking && (
            <CompareDatesDialog open={picking} dates={dates} initial={range} onCancel={closePicker} onCompare={compareDates} />
          )}
          <p className="flex items-center gap-2 text-xs text-fg-secondary">
            <Icon name="shield-check" size={14} className="shrink-0 text-brand" />
            {data.compare.clinical_review === "pending"
              ? "Notas, direções e sinais usam regras fixas, ainda em revisão clínica. "
              : "Notas, direções e sinais usam regras fixas. "}
            Informação educativa. Não substitui avaliação médica.
          </p>
        </>
      )}
    </AppShell>
  );
}
