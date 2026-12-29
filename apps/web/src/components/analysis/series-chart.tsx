import type { SeriesPoint } from "@/lib/api/analysis";
import { formatIsoDay, formatMonthYear } from "@/lib/format";

/* Gráfico da série de um analito (Fase 4, board Exame / LDL): linha das coletas sobre a faixa de referência
   sombreada, a última coleta em destaque e uma linha tracejada onde o laboratório muda. SVG próprio, sem biblioteca;
   a tabela "Histórico de coletas" é o equivalente para leitores de tela (o gráfico tem só um resumo). */

const W = 640;
const H = 240;
const M = { left: 44, right: 20, top: 20, bottom: 30 };

type Props = {
  points: SeriesPoint[];
  low: number | null;
  high: number | null;
  unit: string;
  format: (n: number) => string;
  summary: string;
};

function dayNumber(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number);
  return Date.UTC(y, m - 1, d) / 86_400_000;
}

/** Até 5 marcas "redondas" no eixo y. */
function ticks(min: number, max: number): number[] {
  const span = max - min || 1;
  const raw = span / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((f) => f * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(Number(v.toFixed(10)));
  return out;
}

export function SeriesChart({ points, low, high, unit, format, summary }: Props) {
  const values = points.map((p) => Number(p.value));
  const bounds = [...values, ...(low !== null ? [low] : []), ...(high !== null ? [high] : [])];
  let min = Math.min(...bounds);
  let max = Math.max(...bounds);
  const pad = (max - min || Math.abs(max) || 1) * 0.15;
  min -= pad;
  max += pad;
  if (min < 0 && Math.min(...values) >= 0) min = 0;

  const days = points.map((p) => dayNumber(p.collected_at));
  const first = Math.min(...days);
  const last = Math.max(...days);
  const plotW = W - M.left - M.right;
  const plotH = H - M.top - M.bottom;
  const x = (d: number) => (last === first ? M.left + plotW / 2 : M.left + ((d - first) / (last - first)) * plotW);
  const y = (v: number) => M.top + (1 - (v - min) / (max - min)) * plotH;

  const bandTop = y(high ?? max);
  const bandBottom = y(low ?? min);
  const path = points.map((p, i) => `${i ? "L" : "M"}${x(days[i]).toFixed(1)},${y(values[i]).toFixed(1)}`).join(" ");
  const labChange = points.findIndex(
    (p, i) => i > 0 && p.lab_name && points[i - 1].lab_name && p.lab_name !== points[i - 1].lab_name,
  );
  const lastIndex = points.length - 1;
  const xLabels = points.length > 6 ? points.filter((_, i) => i % Math.ceil(points.length / 6) === 0 || i === lastIndex) : points;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={summary}>
      {ticks(min, max).map((t) => (
        <g key={t}>
          <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} className="stroke-line" strokeWidth="1" />
          <text
            x={M.left - 8}
            y={y(t) + 4}
            textAnchor="end"
            className="fill-fg-secondary text-[20px] sm:text-[14px] lg:text-[11px]"
          >
            {format(t)}
          </text>
        </g>
      ))}
      {(low !== null || high !== null) && (
        <rect
          x={M.left}
          width={plotW}
          y={Math.min(bandTop, bandBottom)}
          height={Math.abs(bandBottom - bandTop)}
          className="fill-normal-bg"
          opacity="0.8"
        />
      )}
      {labChange > 0 && (
        <g>
          <line
            x1={(x(days[labChange - 1]) + x(days[labChange])) / 2}
            x2={(x(days[labChange - 1]) + x(days[labChange])) / 2}
            y1={M.top}
            y2={H - M.bottom}
            className="stroke-fg-secondary"
            strokeDasharray="4 4"
          />
          <text
            x={(x(days[labChange - 1]) + x(days[labChange])) / 2 + 6}
            y={M.top + 12}
            className="fill-fg-secondary text-[20px] sm:text-[14px] lg:text-[11px]"
          >
            Novo laboratório
          </text>
        </g>
      )}
      <path d={path} fill="none" className="stroke-brand" strokeWidth="2.5" strokeLinejoin="round" />
      {points.map((p, i) => (
        <circle
          key={p.observation_id}
          cx={x(days[i])}
          cy={y(values[i])}
          r={i === lastIndex ? 6 : 4}
          strokeWidth="2"
          className={i === lastIndex ? "fill-attention-solid stroke-surface" : "fill-surface stroke-brand"}
        >
          <title>{`${formatIsoDay(p.collected_at)} · ${format(values[i])} ${unit}`}</title>
        </circle>
      ))}
      {xLabels.map((p) => (
        <text
          key={p.observation_id}
          x={x(dayNumber(p.collected_at))}
          y={H - 8}
          textAnchor="middle"
          className="fill-fg-secondary text-[20px] sm:text-[14px] lg:text-[11px]"
        >
          {formatMonthYear(p.collected_at)}
        </text>
      ))}
    </svg>
  );
}
