import { formatIsoDay, formatMonthYear } from "@/lib/format";

/* Gráficos de várias linhas do board Tendências: a evolução da nota (0 a 100, nota geral e até 3 categorias) e
   "Comparar analitos" (até 4 exames da mesma unidade). Cada série tem cor e traço próprios (contínuo, tracejado,
   pontilhado, traço e ponto), para não depender só da cor. SVG próprio, sem biblioteca; o resumo vai no `aria-label` e
   a tabela equivalente fica abaixo do gráfico. */

const W = 640;
const H = 260;
const M = { left: 56, right: 36, top: 16, bottom: 30 };

export type ChartLine = {
  key: string;
  label: string;
  /** Classe de traço (`stroke-…`) e de preenchimento (`fill-…`) da série. */
  stroke: string;
  fill: string;
  dash?: string;
  values: { day: string; value: number | null }[];
};

/** Cores e traços das séries, na ordem. */
export const LINE_STYLES = [
  { stroke: "stroke-brand", fill: "fill-brand", dash: undefined },
  { stroke: "stroke-info", fill: "fill-info", dash: "8 5" },
  { stroke: "stroke-attention-solid", fill: "fill-attention-solid", dash: "2 5" },
  { stroke: "stroke-fg-secondary", fill: "fill-fg-secondary", dash: "12 4 2 4" },
] as const;

function dayNumber(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number);
  return Date.UTC(y, m - 1, d) / 86_400_000;
}

/** Até 5 marcas "redondas" entre `min` e `max`. */
export function niceTicks(min: number, max: number): number[] {
  const span = max - min || 1;
  const raw = span / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((f) => f * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(Number(v.toFixed(10)));
  return out;
}

type LineChartProps = {
  days: string[];
  lines: ChartLine[];
  summary: string;
  min: number;
  max: number;
  ticks: number[];
  format: (n: number) => string;
  /** Texto do ponto no `<title>`: "LDL · 12 dez 2026 · 140 mg/dL". */
  unit?: string;
  /** A primeira série mais grossa (a nota geral). */
  emphasizeFirst?: boolean;
};

export function LineChart({ days, lines, summary, min, max, ticks, format, unit, emphasizeFirst = false }: LineChartProps) {
  const nums = days.map(dayNumber);
  const first = Math.min(...nums);
  const last = Math.max(...nums);
  const plotW = W - M.left - M.right;
  const plotH = H - M.top - M.bottom;
  const x = (d: number) => (last === first ? M.left + plotW / 2 : M.left + ((d - first) / (last - first)) * plotW);
  const y = (v: number) => M.top + (1 - (v - min) / (max - min || 1)) * plotH;
  const xLabels = days.length > 6 ? days.filter((_, i) => i % Math.ceil(days.length / 6) === 0 || i === days.length - 1) : days;
  const label = "fill-fg-secondary text-[20px] sm:text-[14px] lg:text-[11px]";

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={summary}>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} className="stroke-line" strokeWidth="1" />
          <text x={M.left - 8} y={y(t) + 4} textAnchor="end" className={label}>
            {format(t)}
          </text>
        </g>
      ))}
      {lines.map((l, li) => {
        const thick = emphasizeFirst && li === 0;
        const pts = l.values.filter((v) => v.value !== null) as { day: string; value: number }[];
        const d = pts.map((p, i) => `${i ? "L" : "M"}${x(dayNumber(p.day)).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
        return (
          <g key={l.key} data-line={l.key}>
            <path
              d={d}
              fill="none"
              className={l.stroke}
              strokeWidth={thick ? 3 : 2}
              strokeDasharray={l.dash}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
            {pts.map((p) => (
              <circle
                key={p.day}
                cx={x(dayNumber(p.day))}
                cy={y(p.value)}
                r={thick ? 4.5 : 3.5}
                className={`${l.fill} stroke-surface`}
                strokeWidth="1.5"
              >
                <title>{`${l.label} · ${formatIsoDay(p.day)} · ${format(p.value)}${unit ? ` ${unit}` : ""}`}</title>
              </circle>
            ))}
          </g>
        );
      })}
      {xLabels.map((d) => (
        <text key={d} x={x(dayNumber(d))} y={H - 8} textAnchor="middle" className={label}>
          {formatMonthYear(d)}
        </text>
      ))}
    </svg>
  );
}

/** A nota, de 0 a 100: o eixo começa em 40 (ou mais abaixo, se alguma nota descer disso). */
export function ScoreChart({ days, lines, summary }: { days: string[]; lines: ChartLine[]; summary: string }) {
  const all = lines.flatMap((l) => l.values.map((v) => v.value)).filter((v): v is number => v !== null);
  const min = Math.max(0, Math.min(40, Math.floor((Math.min(...all, 100) - 10) / 20) * 20));
  const ticks: number[] = [];
  for (let t = min; t <= 100; t += 20) ticks.push(t);
  return (
    <LineChart days={days} lines={lines} summary={summary} min={min} max={100} ticks={ticks} format={String} emphasizeFirst />
  );
}

/** Amostra da série na legenda: o mesmo traço do gráfico. */
export function LineSwatch({ stroke, dash, thick }: { stroke: string; dash?: string; thick?: boolean }) {
  return (
    <svg aria-hidden="true" width="24" height="10" viewBox="0 0 24 10" className="shrink-0">
      <line
        x1="1"
        x2="23"
        y1="5"
        y2="5"
        className={stroke}
        strokeWidth={thick ? 3 : 2}
        strokeDasharray={dash}
        strokeLinecap="round"
      />
    </svg>
  );
}
