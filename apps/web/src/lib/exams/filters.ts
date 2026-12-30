import type { ExamFilters } from "@/lib/api/exams";

/* Filtros da lista de Exames (D10 da Fase 5), guardados na URL para voltar e compartilhar a tela no próprio aparelho:
   `?periodo=6m|1a`, `?laboratorio=Nome` e `?fora=1`. Sem parâmetro, tudo. */

export type Period = "6m" | "1y" | "all";
export type Filters = { period: Period; lab: string | null; outOfRange: boolean };

export const NO_FILTERS: Filters = { period: "all", lab: null, outOfRange: false };

type Params = Record<string, string | string[] | undefined>;

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);

/** Lê os filtros da URL; valores desconhecidos viram "sem filtro". */
export function parseFilters(params: Params): Filters {
  const period = one(params.periodo);
  const lab = one(params.laboratorio)?.trim().slice(0, 120);
  return {
    period: period === "6m" ? "6m" : period === "1a" ? "1y" : "all",
    lab: lab ? lab : null,
    outOfRange: one(params.fora) === "1",
  };
}

/** A query string da URL ("" sem filtros). */
export function filtersQuery(f: Filters): string {
  const q = new URLSearchParams();
  if (f.period !== "all") q.set("periodo", f.period === "6m" ? "6m" : "1a");
  if (f.lab) q.set("laboratorio", f.lab);
  if (f.outOfRange) q.set("fora", "1");
  const s = q.toString();
  return s ? `?${s}` : "";
}

export function activeCount(f: Filters): number {
  return Number(f.period !== "all") + Number(!!f.lab) + Number(f.outOfRange);
}

/** "aaaa-mm-dd" de hoje menos N meses, no fuso do navegador (o dia 31 cai no último dia do mês). */
export function monthsAgo(months: number, today = new Date()): string {
  const d = new Date(today.getFullYear(), today.getMonth() - months, 1);
  const last = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
  d.setDate(Math.min(today.getDate(), last));
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Os filtros na forma da API. */
export function apiFilters(f: Filters, today = new Date()): ExamFilters {
  return {
    ...(f.period !== "all" ? { from: monthsAgo(f.period === "6m" ? 6 : 12, today) } : {}),
    ...(f.lab ? { lab: f.lab } : {}),
    ...(f.outOfRange ? { out_of_range: true } : {}),
  };
}
