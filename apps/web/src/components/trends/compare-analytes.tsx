"use client";

import { useEffect, useRef, useState } from "react";

import { Icon } from "@/components/ui/icon";
import { getMyAnalytes, getSeries, type AnalyteSeries, type AnalyteTrend, type MyAnalyte } from "@/lib/api/analysis";
import { genericMessage } from "@/lib/api/problems";
import { CATEGORIES } from "@/lib/exams/labels";
import { formatIsoDay, formatMonthYear } from "@/lib/format";

import { LINE_STYLES, LineChart, LineSwatch, niceTicks, type ChartLine } from "./score-chart";

/* "Comparar analitos" (Fase 5, PR 8, D11; board Tendências): até 4 exames da pessoa no mesmo gráfico, cada um com
   cor e traço próprios. Só faz sentido na mesma unidade: com unidades diferentes, a tela explica e não desenha. A lista
   vem de `GET /v1/analytes/mine`; cada série, de `GET /v1/analytes/{slug}/series` (a mesma da página do analito). */

export const MAX_ANALYTES = 4;

const STATUS_RANK: Record<string, number> = { critical: 0, abnormal: 1, attention: 2, normal: 3 };

/** Ponto de partida: o sinal de direção mais importante (pior estado na última coleta, depois piorando, depois a
 *  sequência mais longa) e os exames da mesma categoria e unidade, até 3. Sem sinal, o primeiro com 2 coletas. */
export function defaultSelection(mine: MyAnalyte[], trends: AnalyteTrend[]): string[] {
  const usable = mine.filter((a) => a.collections >= 2);
  const has = (slug: string) => usable.some((a) => a.analyte.slug === slug);
  const signals = trends
    .filter((t) => t.signal && has(t.analyte.slug))
    .sort(
      (a, b) =>
        (STATUS_RANK[a.last_status ?? "normal"] ?? 3) - (STATUS_RANK[b.last_status ?? "normal"] ?? 3) ||
        Number(b.direction === "worsening") - Number(a.direction === "worsening") ||
        b.streak - a.streak,
    );
  const lead = signals[0]?.analyte ?? usable[0]?.analyte;
  if (!lead) return [];
  const leadValue = Math.abs(Number(usable.find((a) => a.analyte.slug === lead.slug)?.last_value ?? 0));
  const same = usable.filter(
    (a) =>
      a.analyte.slug !== lead.slug &&
      a.analyte.category === lead.category &&
      a.analyte.canonical_unit === lead.canonical_unit &&
      similarScale(leadValue, Math.abs(Number(a.last_value))),
  );
  return [lead.slug, ...same.slice(0, 2).map((a) => a.analyte.slug)];
}

/** Valores na mesma ordem de grandeza (até 4 vezes um do outro): no mesmo eixo, as duas linhas ficam legíveis. */
function similarScale(a: number, b: number): boolean {
  if (a === 0 || b === 0) return a === b;
  return Math.max(a, b) / Math.min(a, b) <= 4;
}

/** Aviso quando a unidade é a mesma, mas um exame tem valores muito maiores que outro (sódio e potássio). */
export function scaleNote(lines: { label: string; values: { value: number | null }[] }[]): string | null {
  const typical = lines
    .map((l) => {
      const v = l.values
        .map((x) => x.value)
        .filter((x): x is number => x !== null)
        .map(Math.abs);
      return { label: l.label, v: v.length ? v.reduce((s, x) => s + x, 0) / v.length : 0 };
    })
    .filter((t) => t.v > 0);
  if (typical.length < 2) return null;
  const big = typical.reduce((a, b) => (b.v > a.v ? b : a));
  const small = typical.reduce((a, b) => (b.v < a.v ? b : a));
  if (big.v / small.v <= 10) return null;
  return `${big.label} tem valores muito maiores que ${small.label}: no mesmo eixo, a linha de ${small.label} fica quase reta. Para ver a variação dele, tire ${big.label} ou abra a página do exame.`;
}

/** Explicação quando as unidades não batem; `null` se todas são iguais. */
export function unitProblem(chosen: MyAnalyte[]): string | null {
  const units = [...new Set(chosen.map((a) => a.analyte.canonical_unit))];
  if (units.length <= 1) return null;
  const parts = units.map((u) => {
    const names = chosen.filter((a) => a.analyte.canonical_unit === u).map((a) => a.analyte.name);
    return `${names.join(" e ")} em ${u}`;
  });
  return `${parts.join("; ")}. Em unidades diferentes, as linhas não se comparam no mesmo gráfico: tire um deles ou escolha exames da mesma unidade.`;
}

export function CompareAnalytes({ trends }: { trends: AnalyteTrend[] }) {
  const [mine, setMine] = useState<MyAnalyte[] | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [series, setSeries] = useState<Record<string, AnalyteSeries>>({});
  const [error, setError] = useState<string | null>(null);
  const requested = useRef(new Set<string>());

  useEffect(() => {
    void getMyAnalytes().then((r) => {
      if (!r.ok) return setError(genericMessage(r.problem));
      setMine(r.data.analytes);
      setSelected(defaultSelection(r.data.analytes, trends));
    });
  }, [trends]);

  useEffect(() => {
    for (const slug of selected) {
      if (requested.current.has(slug)) continue;
      requested.current.add(slug);
      void getSeries(slug).then((r) => r.ok && setSeries((s) => ({ ...s, [slug]: r.data })));
    }
  }, [selected]);

  const chosen = selected.map((s) => mine?.find((a) => a.analyte.slug === s)).filter((a): a is MyAnalyte => !!a);
  const problem = unitProblem(chosen);
  const loaded = chosen.map((a) => series[a.analyte.slug]).filter((s): s is AnalyteSeries => !!s);
  const ready = chosen.length > 0 && loaded.length === chosen.length;
  const unit = chosen[0]?.analyte.canonical_unit ?? "";
  const decimals = Math.max(0, ...chosen.map((a) => a.analyte.decimals));
  const nf = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: decimals });
  const fmt = (n: number) => nf.format(n);
  const days = [...new Set(loaded.flatMap((s) => s.points.map((p) => p.collected_at)))].sort();
  const lines: ChartLine[] = loaded.map((s, i) => ({
    key: s.analyte.slug,
    label: s.analyte.name,
    ...LINE_STYLES[i],
    values: days.map((d) => {
      const p = s.points.find((x) => x.collected_at === d);
      return { day: d, value: p ? Number(p.value) : null };
    }),
  }));
  const values = lines.flatMap((l) => l.values.map((v) => v.value)).filter((v): v is number => v !== null);
  let min = Math.min(...values);
  let max = Math.max(...values);
  const pad = (max - min || Math.abs(max) || 1) * 0.15;
  min = Math.max(values.every((v) => v >= 0) ? 0 : -Infinity, min - pad);
  max += pad;
  const ticks = values.length ? niceTicks(min, max) : [];
  if (ticks.length) {
    min = Math.min(min, ticks[0]);
    max = Math.max(max, ticks.at(-1)!);
  }
  const summary =
    ready && days.length
      ? `${chosen.map((a) => a.analyte.name).join(", ")} em ${unit}, de ${formatMonthYear(days[0])} a ${formatMonthYear(days.at(-1)!)}.`
      : "Comparação de exames.";

  const byCategory = Object.entries(
    (mine ?? []).reduce<Record<string, MyAnalyte[]>>((acc, a) => {
      (acc[a.analyte.category] ??= []).push(a);
      return acc;
    }, {}),
  );

  return (
    <section
      aria-labelledby="comparar-analitos"
      className="flex min-w-0 flex-col gap-4 rounded-2xl border border-line bg-surface p-5 lg:p-6"
    >
      <div>
        <h2 id="comparar-analitos" className="text-md font-semibold text-fg">
          Comparar analitos
        </h2>
        <p className="text-xs text-fg-secondary">Escolha até {MAX_ANALYTES} analitos com a mesma unidade</p>
      </div>
      {error && (
        <p role="alert" className="rounded-xl bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {error}
        </p>
      )}
      {mine && (
        <div className="flex flex-wrap items-center gap-2">
          <ul aria-label="Analitos escolhidos" className="flex flex-wrap gap-2">
            {chosen.map((a, i) => (
              <li
                key={a.analyte.slug}
                className="inline-flex min-h-10 items-center gap-2 rounded-full border border-line-strong pl-3 text-sm text-fg"
              >
                <LineSwatch stroke={LINE_STYLES[i].stroke} dash={LINE_STYLES[i].dash} />
                {a.analyte.name}
                <button
                  type="button"
                  aria-label={`Tirar ${a.analyte.name}`}
                  onClick={() => setSelected((s) => s.filter((x) => x !== a.analyte.slug))}
                  className="grid size-10 place-items-center rounded-full text-fg-secondary hover:bg-subtle hover:text-fg"
                >
                  <Icon name="x" size={14} />
                </button>
              </li>
            ))}
          </ul>
          {selected.length < MAX_ANALYTES && (
            <label className="inline-flex min-h-10 items-center gap-2 text-sm">
              <span className="sr-only">Adicionar analito</span>
              <select
                value=""
                onChange={(e) => e.target.value && setSelected((s) => [...s, e.target.value])}
                className="min-h-10 rounded-full border border-dashed border-line-strong bg-surface px-3 text-sm font-semibold text-brand"
              >
                <option value="">+ Adicionar</option>
                {byCategory.map(([cat, items]) => (
                  <optgroup key={cat} label={CATEGORIES[cat] ?? cat}>
                    {items.map((a) => (
                      <option key={a.analyte.slug} value={a.analyte.slug} disabled={selected.includes(a.analyte.slug)}>
                        {a.analyte.name} ({a.analyte.canonical_unit})
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </label>
          )}
        </div>
      )}
      {!mine && !error && (
        <p role="status" className="text-sm text-fg-secondary">
          Carregando os exames…
        </p>
      )}
      {mine && chosen.length === 0 && (
        <p className="rounded-xl bg-subtle px-4 py-3 text-sm text-fg-secondary">
          {mine.length === 0 ? "Ainda não há exames para comparar." : "Adicione um exame para ver a evolução dele aqui."}
        </p>
      )}
      {problem && (
        <p className="flex items-start gap-2 rounded-xl bg-attention-bg px-4 py-3 text-sm text-attention-fg">
          <Icon name="info" size={18} className="mt-0.5 shrink-0" />
          {problem}
        </p>
      )}
      {!problem && chosen.length > 0 && !ready && (
        <p role="status" className="text-sm text-fg-secondary">
          Carregando…
        </p>
      )}
      {!problem && ready && days.length > 0 && (
        <>
          {scaleNote(lines) && (
            <p className="flex items-start gap-2 rounded-xl bg-info-subtle px-4 py-3 text-sm text-fg">
              <Icon name="info" size={18} className="mt-0.5 shrink-0 text-info" />
              {scaleNote(lines)}
            </p>
          )}
          <div className="w-full lg:max-w-[760px]">
            <LineChart days={days} lines={lines} summary={summary} min={min} max={max} ticks={ticks} format={fmt} unit={unit} />
          </div>
          <details className="text-sm">
            <summary className="inline-flex min-h-touch cursor-pointer items-center font-semibold text-brand">
              Ver os números
            </summary>
            <div className="relative mt-2 max-w-full overflow-x-auto">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">Valores por data de coleta, em {unit}</caption>
                <thead className="text-xs text-fg-secondary">
                  <tr>
                    <th scope="col" className="py-2 pr-3 font-semibold">
                      Coleta
                    </th>
                    {lines.map((l) => (
                      <th key={l.key} scope="col" className="px-3 py-2 font-semibold">
                        {l.label} ({unit})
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
                      {lines.map((l) => (
                        <td key={l.key} className="px-3 py-2 text-fg">
                          {l.values[di].value === null ? "—" : fmt(l.values[di].value!)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </section>
  );
}
