"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { AppShell } from "@/components/account/account-shell";
import { referenceLabel } from "@/components/analysis/analyte-page";
import { SeriesChart } from "@/components/analysis/series-chart";
import { EDUCATIONAL } from "@/components/exams/exams-page";
import { InsightCard } from "@/components/insights/insight-card";
import { StatusChip } from "@/components/status-chip/status-chip";
import { Alert } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import { getDashboard, type Dashboard, type DashboardResult } from "@/lib/api/analysis";
import { genericMessage } from "@/lib/api/problems";
import { STEP_LABELS, stepView, type ReadingStep } from "@/lib/documents/labels";
import { CATEGORIES, criticalFromResults } from "@/lib/exams/labels";
import { formatIsoDay } from "@/lib/format";
import { statusFromScore, type ChipStatus } from "@/lib/status";

/* Resumo, a tela inicial (Fase 5, PR 6; Penpot: Resumo / Desktop e Mobile, Vazio, Lendo o primeiro exame e
   Carregando). Tudo vem de `GET /v1/dashboard` numa ida: a nota geral com o rótulo das regras (D3), as categorias, o
   exame em destaque escolhido por regra (D8), os 3 primeiros insights, os resultados do último exame e quantos
   documentos estão em leitura. Os números são do worker; aqui só o texto em volta. */

/** Cor do selo da nota geral pelo rótulo das regras v2. */
const LABEL_CHIP: Record<string, ChipStatus> = {
  Ótimo: "normal",
  Bom: "normal",
  Atenção: "attention",
  "Precisa de cuidado": "abnormal",
};

const MOVEMENT: Record<string, { label: string; icon: "trending-up" | "trending-down" | "minus" }> = {
  up: { label: "Subindo", icon: "trending-up" },
  down: { label: "Caindo", icon: "trending-down" },
  flat: { label: "Estável", icon: "minus" },
};

const card = "flex min-w-0 flex-col gap-4 rounded-2xl border border-line bg-surface p-5 lg:p-6";
const linkStyle =
  "inline-flex min-h-touch items-center gap-1 text-sm font-semibold text-brand underline-offset-2 hover:underline";
const primaryButton =
  "inline-flex h-11 items-center justify-center gap-2 rounded-md bg-brand px-4 text-sm font-semibold text-fg-on-brand hover:bg-brand-hover";
const outlineButton =
  "inline-flex h-11 items-center justify-center gap-2 rounded-md border border-line bg-surface px-4 text-sm font-semibold text-fg hover:bg-subtle";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const score = (s: string) => Math.round(Number(s));

function number(value: string, decimals: number, qualifier: string | null = null): string {
  const nf = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: decimals });
  return `${qualifier ? `${qualifier} ` : ""}${nf.format(Number(value))}`;
}

function reference(r: DashboardResult): string {
  const f = (v: string) => number(v, r.analyte.decimals);
  const unit = r.analyte.canonical_unit;
  if (r.ref_low !== null && r.ref_high !== null) return `${f(r.ref_low)} – ${f(r.ref_high)} ${unit}`;
  if (r.ref_high !== null) return `< ${f(r.ref_high)} ${unit}`;
  if (r.ref_low !== null) return `> ${f(r.ref_low)} ${unit}`;
  return "—";
}

export function summarySubtitle(d: Dashboard): string {
  if (d.collections === 0) return d.reading > 0 ? "Lendo seu primeiro exame" : "Ainda não há exames lidos";
  return (
    `Baseado em ${plural(d.collections, "exame", "exames")}` +
    (d.last_collected_at ? ` · último resultado em ${formatIsoDay(d.last_collected_at)}` : "")
  );
}

function Steps({ items }: { items: string[] }) {
  return (
    <ol className="flex flex-col gap-3">
      {items.map((s, i) => (
        <li key={s} className="flex items-center gap-3 text-sm text-fg">
          <span
            aria-hidden="true"
            className="grid size-7 shrink-0 place-items-center rounded-full bg-brand-subtle text-xs font-bold text-brand"
          >
            {i + 1}
          </span>
          {s}
        </li>
      ))}
    </ol>
  );
}

function Empty() {
  return (
    <section aria-labelledby="resumo-vazio" className={`${card} max-w-2xl lg:p-8`}>
      <h2 id="resumo-vazio" className="text-xl font-bold text-fg">
        Seu resumo aparece aqui
      </h2>
      <p className="text-sm text-fg-secondary">
        Envie os PDFs dos seus exames. Quando a leitura terminar, aparecem a nota geral, as categorias, o exame em destaque, os
        insights e os resultados mais recentes.
      </p>
      <Steps
        items={[
          "Envie os PDFs, um ou vários de uma vez",
          "Confira o que a leitura encontrou, se ela pedir",
          "Acompanhe a nota, as tendências e os insights ao longo do tempo",
        ]}
      />
      <div>
        <Link href="/documentos" className={primaryButton}>
          <Icon name="upload-cloud" size={16} />
          Enviar exames
        </Link>
      </div>
      <p className="text-xs text-fg-muted">{EDUCATIONAL}</p>
    </section>
  );
}

/** As 5 etapas, com as já feitas marcadas, a atual em destaque e as próximas apagadas (D12). */
function ReadingSteps({ step }: { step: ReadingStep | null }) {
  const current = step ? stepView(step) : { n: 1, label: STEP_LABELS[0] };
  return (
    <ol aria-label="Etapas da leitura" className="flex flex-col gap-3">
      {STEP_LABELS.map((label, i) => {
        const n = i + 1;
        const done = n < current.n;
        const now = n === current.n;
        return (
          <li key={label} aria-current={now ? "step" : undefined} className="flex items-center gap-3 text-sm">
            <span
              aria-hidden="true"
              className={`grid size-7 shrink-0 place-items-center rounded-full text-xs font-bold ${
                done ? "bg-normal-bg text-normal-fg" : now ? "bg-brand text-fg-on-brand" : "bg-subtle text-fg-muted"
              }`}
            >
              {done ? <Icon name="circle-check" size={16} /> : n}
            </span>
            <span className={done ? "text-fg-secondary" : now ? "font-semibold text-fg" : "text-fg-muted"}>
              {now ? `${current.label} (etapa ${n} de 5)` : label}
              {done && <span className="sr-only"> (feito)</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function FirstReading({ reading, step }: { reading: number; step: ReadingStep | null }) {
  return (
    <section aria-labelledby="resumo-lendo" className={`${card} max-w-2xl lg:p-8`}>
      <h2 id="resumo-lendo" className="flex items-center gap-2 text-xl font-bold text-fg">
        <Icon name="loader" size={20} className="animate-spin text-brand motion-reduce:animate-none" />
        {reading === 1 ? "Estamos lendo seu primeiro exame" : `Estamos lendo ${reading} documentos`}
      </h2>
      <p className="text-sm text-fg-secondary">
        Isso leva de alguns segundos a poucos minutos. Você pode sair desta tela: quando a leitura terminar, o resumo aparece aqui
        e em Documentos.
      </p>
      <ReadingSteps step={step} />
      <div className="flex flex-wrap gap-3">
        <Link href="/documentos" className={primaryButton}>
          Ver em Documentos
        </Link>
        <Link href="/documentos" className={outlineButton}>
          Enviar mais exames
        </Link>
      </div>
      <p className="text-xs text-fg-muted">{EDUCATIONAL}</p>
    </section>
  );
}

function Loading() {
  const block = "animate-pulse rounded-2xl bg-subtle motion-reduce:animate-none";
  return (
    <div aria-busy="true" className="flex flex-col gap-5 lg:gap-6">
      <p role="status" className="sr-only">
        Carregando o resumo…
      </p>
      <div className="grid gap-5 lg:grid-cols-[360px_1fr] lg:gap-6">
        <div className={`${block} h-64`} />
        <div className={`${block} h-64`} />
      </div>
      <div className="grid gap-5 lg:grid-cols-[1fr_360px] lg:gap-6">
        <div className={`${block} h-96`} />
        <div className={`${block} h-96`} />
      </div>
      <div className={`${block} h-72`} />
    </div>
  );
}

function ScoreCard({ data }: { data: Dashboard }) {
  const s = data.score;
  if (!s || s.current.score === null) {
    return (
      <section aria-labelledby="nota" className={card}>
        <h2 id="nota" className="text-md font-semibold text-fg">
          Pontuação geral
        </h2>
        <p className="text-sm text-fg-secondary">
          Ainda não dá para calcular a nota: os resultados lidos não cobrem nenhuma categoria com faixa de referência.
        </p>
      </section>
    );
  }
  const now = score(s.current.score);
  const change = s.change === null ? null : score(s.change);
  const rated = s.current.categories.filter((c) => c.score !== null).length;
  return (
    <section aria-labelledby="nota" className={card}>
      <div className="flex items-center justify-between gap-2">
        <h2 id="nota" className="text-md font-semibold text-fg">
          Pontuação geral
        </h2>
        {s.label && <StatusChip status={LABEL_CHIP[s.label] ?? "attention"} label={s.label} />}
      </div>
      <p className="flex items-baseline gap-2">
        <span className="text-6xl font-extrabold text-fg">{now}</span>
        <span className="text-md text-fg-secondary">de 100</span>
      </p>
      {change !== null && (
        <p className="inline-flex items-center gap-1 text-sm text-fg">
          {change !== 0 && <Icon name={change > 0 ? "trending-up" : "trending-down"} size={16} className="text-fg-secondary" />}
          {change === 0
            ? "Igual ao exame anterior"
            : `${change > 0 ? "+" : "−"}${plural(Math.abs(change), "ponto", "pontos")} vs. exame anterior`}
        </p>
      )}
      <p className="text-xs text-fg-secondary">
        Baseada em {rated} de {s.current.total_categories} categorias · não é diagnóstico
      </p>
    </section>
  );
}

function Categories({ data }: { data: Dashboard }) {
  const items = (data.score?.current.categories ?? []).filter((c) => c.score !== null);
  if (items.length === 0) return null;
  return (
    <section aria-labelledby="categorias" className={card}>
      <div className="flex items-center justify-between gap-2">
        <h2 id="categorias" className="text-md font-semibold text-fg">
          Categorias
        </h2>
        <Link href="/exames" className={linkStyle}>
          Ver exames
        </Link>
      </div>
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {items.map((c) => {
          const n = score(c.score!);
          return (
            <li key={c.category} className="flex flex-col items-start gap-2 rounded-xl bg-subtle p-4">
              <span className="text-sm font-medium text-fg">{CATEGORIES[c.category] ?? c.category}</span>
              <span className="text-2xl font-bold text-fg">
                {n}
                <span className="text-xs font-normal text-fg-secondary">/100</span>
              </span>
              <StatusChip status={statusFromScore(n)} />
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Featured({ data }: { data: Dashboard }) {
  const f = data.featured;
  const fmt = useMemo(() => {
    const nf = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: f?.analyte.decimals ?? 2 });
    return (n: number) => nf.format(n);
  }, [f]);
  if (!f || f.points.length === 0) return null;
  const last = f.points.at(-1)!;
  const unit = f.analyte.canonical_unit;
  const ref = referenceLabel(last, unit, fmt);
  const prev = f.trend?.previous_change ?? null;
  const chip: ChipStatus | null = last.status ?? (last.ref_low === null && last.ref_high === null ? "no_range" : null);
  return (
    <section aria-labelledby="destaque" className={card}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-xs font-semibold tracking-wider text-fg-muted">EM DESTAQUE</p>
          <h2 id="destaque" className="text-md font-semibold text-fg">
            {f.analyte.name}
          </h2>
          {ref && <p className="text-xs text-fg-secondary">{ref}</p>}
        </div>
        <Link href={`/exames/analito/${f.analyte.slug}`} className={linkStyle}>
          Ver histórico
          <Icon name="chevron-right" size={14} />
        </Link>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-4xl font-bold text-fg">
          {last.value_qualifier ? `${last.value_qualifier} ` : ""}
          {fmt(Number(last.value))}
        </span>
        <span className="text-md text-fg-secondary">{unit}</span>
        {chip && <StatusChip status={chip} />}
        {prev !== null && Number(prev) !== 0 && (
          <span className="text-xs text-fg-secondary">
            {Number(prev) > 0 ? "+" : "−"}
            {fmt(Math.abs(Number(prev)))} vs. exame anterior
          </span>
        )}
      </div>
      {f.points.length >= 2 ? (
        <SeriesChart
          points={f.points}
          low={last.ref_low === null ? null : Number(last.ref_low)}
          high={last.ref_high === null ? null : Number(last.ref_high)}
          unit={unit}
          format={fmt}
          summary={`${f.analyte.name}: ${fmt(Number(last.value))} ${unit} em ${formatIsoDay(last.collected_at)}, ${plural(
            f.points.length,
            "coleta",
            "coletas",
          )}.`}
        />
      ) : (
        <p className="rounded-xl bg-subtle px-4 py-3 text-sm text-fg-secondary">
          Com uma coleta só, ainda não dá para ver a tendência. Envie exames de outras datas para acompanhar.
        </p>
      )}
      {f.trend?.signal && (
        <p className="flex items-start gap-2 rounded-xl bg-attention-bg px-4 py-3 text-sm text-attention-fg">
          <Icon
            name={f.trend.streak_movement === "down" ? "trending-down" : "trending-up"}
            size={18}
            className="mt-0.5 shrink-0"
          />
          {f.trend.streak_movement === "down" ? "Descendo" : "Subindo"} há {f.trend.streak} coletas seguidas. Isso é um sinal para
          acompanhar, não um diagnóstico.
        </p>
      )}
    </section>
  );
}

function InsightsBox({ data }: { data: Dashboard }) {
  const ins = data.insights;
  return (
    <section aria-labelledby="insights-resumo" className="flex min-w-0 flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <h2 id="insights-resumo" className="text-md font-semibold text-fg">
          Insights da IA
        </h2>
        <Link href="/insights" className={linkStyle}>
          {!ins.enabled ? "Ligar insights" : ins.total > ins.items.length ? `Ver todos (${ins.total})` : "Ver todos"}
        </Link>
      </div>
      {ins.enabled && ins.items.length > 0 ? (
        ins.items.map((i) => <InsightCard key={i.id} insight={i} headingLevel={3} />)
      ) : (
        <p className="rounded-xl bg-subtle px-4 py-3 text-sm text-fg-secondary">
          {ins.enabled
            ? "Ainda não há insights. Eles aparecem depois que a IA olhar seus resultados."
            : "Com os insights ligados, a IA explica em poucas palavras o que mudou nos seus resultados."}
        </p>
      )}
    </section>
  );
}

function Latest({ data }: { data: Dashboard }) {
  const e = data.latest_exam;
  if (!e || e.results.length === 0) return null;
  return (
    <section aria-labelledby="recentes" className="min-w-0 overflow-hidden rounded-2xl border border-line bg-surface">
      <div className="flex flex-wrap items-baseline justify-between gap-2 px-5 py-4 lg:px-6">
        <div>
          <h2 id="recentes" className="text-md font-semibold text-fg">
            Resultados mais recentes
          </h2>
          <p className="text-xs text-fg-secondary">
            Exame de {formatIsoDay(e.collected_at)}
            {e.lab_name ? ` · ${e.lab_name}` : ""}
          </p>
        </div>
        <Link href={`/exames/${e.id}`} className={linkStyle}>
          Ver todos os resultados
        </Link>
      </div>
      <div className="relative max-w-full overflow-x-auto">
        <table className="w-full min-w-[640px] text-left text-sm">
          <thead className="bg-subtle text-xs tracking-wider text-fg-secondary">
            <tr>
              {["ANALITO", "VALOR", "REFERÊNCIA", "ESTADO", "TENDÊNCIA"].map((h, i) => (
                <th key={h} scope="col" className={`py-3 font-semibold ${i === 0 ? "px-5 lg:px-6" : "px-3"}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {e.results.map((r) => {
              const chip: ChipStatus | null = r.status ?? (r.ref_low === null && r.ref_high === null ? "no_range" : null);
              const mv = r.movement ? MOVEMENT[r.movement] : null;
              return (
                <tr key={r.observation_id} className="border-t border-line">
                  <td className="px-5 py-3 lg:px-6">
                    <Link
                      href={`/exames/analito/${r.analyte.slug}`}
                      className="font-medium text-fg underline-offset-2 hover:underline"
                    >
                      {r.analyte.name}
                    </Link>
                    <span className="block text-xs text-fg-secondary">
                      {CATEGORIES[r.analyte.category] ?? r.analyte.category}
                    </span>
                  </td>
                  <td className="px-3 py-3 text-fg">
                    {number(r.value, r.analyte.decimals, r.value_qualifier)} {r.analyte.canonical_unit}
                  </td>
                  <td className="px-3 py-3 text-fg-secondary">{reference(r)}</td>
                  <td className="px-3 py-3">
                    {chip ? <StatusChip status={chip} /> : <span className="text-fg-secondary">—</span>}
                  </td>
                  <td className="px-3 py-3">
                    {mv ? (
                      <span className="inline-flex items-center gap-1 text-fg">
                        <Icon name={mv.icon} size={14} className="text-fg-secondary" />
                        {mv.label}
                      </span>
                    ) : (
                      <span className="text-fg-secondary">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="flex items-center gap-2 border-t border-line px-5 py-4 text-xs text-fg-secondary lg:px-6">
        <Icon name="shield-check" size={14} className="shrink-0 text-brand" />
        {data.clinical_review === "pending"
          ? "A nota e os estados usam a faixa de cada laudo e regras fixas, ainda em revisão clínica. "
          : "A nota e os estados usam a faixa de cada laudo e regras fixas. "}
        {EDUCATIONAL}
      </p>
    </section>
  );
}

/** Busca o Resumo. Fica dentro da moldura, que só monta o conteúdo depois de recuperar a sessão: assim a primeira
 *  chamada já sai com o token, sem um 401 seguido de nova tentativa. */
function Load({ onData, onError, round }: { onData: (d: Dashboard) => void; onError: (m: string) => void; round: number }) {
  useEffect(() => {
    void getDashboard().then((r) => (r.ok ? onData(r.data) : onError(genericMessage(r.problem))));
  }, [onData, onError, round]);
  return null;
}

/** Enquanto há documento em leitura, o Resumo pergunta de novo a cada 5 s (por até 10 minutos), para a etapa andar e
 *  o resumo aparecer quando a leitura terminar. */
const POLL_MS = 5_000;
const POLL_ROUNDS = 120;

export function SummaryPage({ recoveryLeft }: { recoveryLeft?: number }) {
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  const reading = data?.reading ?? 0;

  useEffect(() => {
    if (reading === 0 || round >= POLL_ROUNDS) return;
    const t = setTimeout(() => setRound((r) => r + 1), POLL_MS);
    return () => clearTimeout(t);
  }, [reading, round, data]);

  const critical = data ? criticalFromResults(data.critical) : null;
  const hasData = !!data && data.collections > 0;

  return (
    <AppShell
      title="Resumo da sua saúde"
      greeting
      subtitle={data ? summarySubtitle(data) : undefined}
      action={
        <Link href="/documentos" className={primaryButton}>
          <Icon name="upload-cloud" size={16} />
          Enviar exames
        </Link>
      }
    >
      <Load onData={setData} onError={setError} round={round} />
      {typeof recoveryLeft === "number" && (
        <Alert tone="info">
          Você entrou com um código de recuperação. Restam {plural(recoveryLeft, "código", "códigos")}. Gere códigos novos em{" "}
          <Link href="/perfil/seguranca" className="font-semibold underline">
            Segurança
          </Link>{" "}
          assim que puder.
        </Alert>
      )}
      {error && (
        <div role="alert" className="rounded-xl border border-critical-solid bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {error}
        </div>
      )}
      {!data && !error && <Loading />}
      {data &&
        !hasData &&
        (data.reading > 0 ? <FirstReading reading={data.reading} step={data.reading_step ?? null} /> : <Empty />)}
      {critical && (
        <div className="flex items-start gap-3 rounded-xl bg-critical-bg px-4 py-3 text-sm font-medium text-critical-fg">
          <Icon name="octagon-alert" size={18} className="mt-0.5 shrink-0" />
          <p>{critical}</p>
        </div>
      )}
      {hasData && data.reading > 0 && (
        <p className="flex flex-wrap items-center gap-2 rounded-xl bg-brand-subtle px-4 py-3 text-sm text-fg">
          <Icon name="loader" size={16} className="animate-spin text-brand motion-reduce:animate-none" />
          {data.reading === 1 ? "1 documento em leitura." : `${data.reading} documentos em leitura.`} O resumo muda quando a
          leitura terminar.
          <Link href="/documentos" className="font-semibold text-brand underline-offset-2 hover:underline">
            Ver em Documentos
          </Link>
        </p>
      )}
      {hasData && (
        <>
          <div className="grid gap-5 lg:grid-cols-[minmax(0,360px)_minmax(0,1fr)] lg:gap-6">
            <ScoreCard data={data} />
            <Categories data={data} />
          </div>
          <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,380px)] lg:gap-6">
            <Featured data={data} />
            <InsightsBox data={data} />
          </div>
          <Latest data={data} />
          <Link
            href="/relatorio"
            className="flex min-h-touch items-center gap-3 rounded-2xl border border-line bg-surface px-5 py-4 hover:bg-subtle"
          >
            <Icon name="file-text" size={20} className="shrink-0 text-brand" />
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold text-fg">Relatório para a consulta</span>
              <span className="block text-xs text-fg-secondary">
                Nota, resultados, sinais e insights numa folha A4, para imprimir ou salvar em PDF
              </span>
            </span>
            <Icon name="chevron-right" size={16} className="shrink-0 text-fg-secondary" />
          </Link>
        </>
      )}
    </AppShell>
  );
}
