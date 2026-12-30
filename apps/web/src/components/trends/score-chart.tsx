import { formatIsoDay, formatMonthYear } from "@/lib/format";

/* Gráfico da evolução da nota (Fase 5, board Tendências): a nota geral e até 3 categorias, de 0 a 100, uma linha por
   série. Cada série tem cor e traço próprios (contínuo, tracejado, pontilhado), para não depender só da cor. SVG
   próprio, sem biblioteca; o resumo vai no `aria-label` e a tabela equivalente fica abaixo do gráfico. */

const W = 640;
const H = 260;
const M = { left: 56, right: 36, top: 16, bottom: 30 };

export type ScoreLine = {
  key: string;
  label: string;
  /** Classe de traço (`stroke-…`) e de preenchimento (`fill-…`) da série. */
  stroke: string;
  fill: string;
  dash?: string;
  values: { day: string; score: number | null }[];
};

/** Cores e traços das séries, na ordem: geral, depois as categorias. */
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

export function ScoreChart({ days, lines, summary }: { days: string[]; lines: ScoreLine[]; summary: string }) {
  const all = lines.flatMap((l) => l.values.map((v) => v.score)).filter((v): v is number => v !== null);
  const min = Math.max(0, Math.min(40, Math.floor((Math.min(...all, 100) - 10) / 20) * 20));
  const ticks: number[] = [];
  for (let t = min; t <= 100; t += 20) ticks.push(t);
  const nums = days.map(dayNumber);
  const first = Math.min(...nums);
  const last = Math.max(...nums);
  const plotW = W - M.left - M.right;
  const plotH = H - M.top - M.bottom;
  const x = (d: number) => (last === first ? M.left + plotW / 2 : M.left + ((d - first) / (last - first)) * plotW);
  const y = (v: number) => M.top + (1 - (v - min) / (100 - min)) * plotH;
  const xLabels = days.length > 6 ? days.filter((_, i) => i % Math.ceil(days.length / 6) === 0 || i === days.length - 1) : days;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={summary}>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} className="stroke-line" strokeWidth="1" />
          <text
            x={M.left - 8}
            y={y(t) + 4}
            textAnchor="end"
            className="fill-fg-secondary text-[20px] sm:text-[14px] lg:text-[11px]"
          >
            {t}
          </text>
        </g>
      ))}
      {lines.map((l, li) => {
        const pts = l.values.filter((v) => v.score !== null) as { day: string; score: number }[];
        const d = pts.map((p, i) => `${i ? "L" : "M"}${x(dayNumber(p.day)).toFixed(1)},${y(p.score).toFixed(1)}`).join(" ");
        return (
          <g key={l.key} data-line={l.key}>
            <path
              d={d}
              fill="none"
              className={l.stroke}
              strokeWidth={li === 0 ? 3 : 2}
              strokeDasharray={l.dash}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
            {pts.map((p) => (
              <circle
                key={p.day}
                cx={x(dayNumber(p.day))}
                cy={y(p.score)}
                r={li === 0 ? 4.5 : 3.5}
                className={`${l.fill} stroke-surface`}
                strokeWidth="1.5"
              >
                <title>{`${l.label} · ${formatIsoDay(p.day)} · ${p.score}`}</title>
              </circle>
            ))}
          </g>
        );
      })}
      {xLabels.map((d) => (
        <text
          key={d}
          x={x(dayNumber(d))}
          y={H - 8}
          textAnchor="middle"
          className="fill-fg-secondary text-[20px] sm:text-[14px] lg:text-[11px]"
        >
          {formatMonthYear(d)}
        </text>
      ))}
    </svg>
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
