/** Textos e formatos das telas de exames (Fase 3), em pt-BR. A API manda números, códigos e motivos. */

import type { Observation } from "@/lib/api/exams";
import type { ChipStatus } from "@/lib/status";

export const CATEGORIES: Record<string, string> = {
  hemograma: "Hemograma",
  glicose: "Glicose",
  lipidios: "Lipídios",
  figado: "Fígado",
  rins: "Rins",
  tireoide: "Tireoide",
  "vitaminas-minerais": "Vitaminas e minerais",
  inflamacao: "Inflamação",
  eletrolitos: "Eletrólitos",
};
// Ordem das categorias na tela (a mesma do catálogo e do Penpot).
const ORDER = Object.keys(CATEGORIES);

export const REVIEW_REASONS: Record<string, string> = {
  ocr: "Lido de uma página escaneada",
  low_confidence: "Leitura incerta",
  implausible: "Valor fora do possível",
  unit_unknown: "Unidade desconhecida",
  unmatched: "Exame não reconhecido",
  fuzzy_match: "Nome parecido com outro exame",
  not_numeric: "Sem valor numérico",
  value_not_in_source: "Valor não encontrado no laudo",
  collected_at_missing: "Data da coleta não encontrada",
  collected_at_invalid: "Data da coleta inválida",
  collected_at_future: "Data da coleta no futuro",
};

export function reviewReason(code: string): string {
  if (code.startsWith("ocr_")) return "Uma página não pôde ser lida";
  return REVIEW_REASONS[code] ?? "Confira este valor";
}

const number = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 4 });

/** "6.500", "13,8", "< 0,5". Sem número, o texto como está no laudo. */
export function formatValue(o: Pick<Observation, "value_num" | "value_qualifier" | "value_text">): string {
  if (o.value_num === null) return o.value_text;
  const value = number.format(Number(o.value_num));
  return o.value_qualifier ? `${o.value_qualifier} ${value}` : value;
}

/** A faixa como está no laudo; senão, a do catálogo na unidade canônica ("70 a 99", "< 130", "> 40"). */
export function formatReference(
  o: Pick<Observation, "reference_text" | "ref_low" | "ref_high" | "ref_source" | "canonical_unit">,
): string {
  if (o.reference_text) return o.reference_text;
  const low = o.ref_low === null ? null : number.format(Number(o.ref_low));
  const high = o.ref_high === null ? null : number.format(Number(o.ref_high));
  const unit = o.canonical_unit ? ` ${o.canonical_unit}` : "";
  if (low && high) return `${low} a ${high}${unit}`;
  if (high) return `< ${high}${unit}`;
  if (low) return `> ${low}${unit}`;
  return "—";
}

export type Group = { key: string; label: string; items: Observation[] };

/** Resultados por categoria, na ordem do catálogo; os não reconhecidos por último. A ordem do laudo é mantida. */
export function groupByCategory(observations: Observation[]): Group[] {
  const groups = new Map<string, Observation[]>();
  for (const o of observations) {
    const key = o.category ?? "outros";
    groups.set(key, [...(groups.get(key) ?? []), o]);
  }
  const rank = (key: string) =>
    key === "outros" ? ORDER.length + 1 : ORDER.indexOf(key) === -1 ? ORDER.length : ORDER.indexOf(key);
  return [...groups.entries()]
    .sort(([a], [b]) => rank(a) - rank(b))
    .map(([key, items]) => ({
      key,
      label: key === "outros" ? "Não reconhecidos" : (CATEGORIES[key] ?? key),
      items,
    }));
}

// --- Fase 4: estado de cada resultado, por regra (o worker calcula; aqui só o texto) ---

export type StatusView = { chip: ChipStatus; detail: string | null };

const FAR: Record<string, string> = { high: "Muito acima da faixa", low: "Muito abaixo da faixa" };
const OUT: Record<string, string> = { high: "Acima da faixa", low: "Abaixo da faixa" };
const NEAR_OUT: Record<string, string> = { high: "Um pouco acima da faixa", low: "Um pouco abaixo da faixa" };
const NEAR_IN: Record<string, string> = { high: "Perto do limite e subindo", low: "Perto do limite e descendo" };

function inside(o: Pick<Observation, "unit_canonical_value" | "ref_low" | "ref_high">): boolean {
  if (o.unit_canonical_value === null) return false;
  const v = Number(o.unit_canonical_value);
  return (o.ref_low === null || v >= Number(o.ref_low)) && (o.ref_high === null || v <= Number(o.ref_high));
}

/** O selo e a linha de detalhe do resultado. `null`: sem nada para mostrar (ainda não analisado). */
export function statusView(
  o: Pick<
    Observation,
    "status" | "status_side" | "status_reason" | "analyte_slug" | "unit_canonical_value" | "ref_low" | "ref_high"
  >,
): StatusView | null {
  const side = o.status_side ?? "";
  if (o.status === "critical") return { chip: "critical", detail: FAR[side] ?? null };
  if (o.status === "abnormal") return { chip: "abnormal", detail: OUT[side] ?? null };
  if (o.status === "attention") return { chip: "attention", detail: (inside(o) ? NEAR_IN : NEAR_OUT)[side] ?? null };
  if (o.status === "normal") return { chip: "normal", detail: null };
  if (o.analyte_slug === null || o.unit_canonical_value === null) return { chip: "no_range", detail: "Fora das análises" };
  if (o.status_reason === "no_range") return { chip: "no_range", detail: "Sem faixa de referência" };
  if (o.status_reason === "ambiguous_qualifier") return { chip: "no_range", detail: "O valor com < ou > não decide" };
  return null;
}

/** O aviso fixo de valor crítico (decisão D12): texto por regra, nunca da IA. `null` sem nenhum crítico. */
export function criticalMessage(
  observations: Pick<
    Observation,
    "status" | "status_side" | "analyte_name" | "name_text" | "value_num" | "value_qualifier" | "value_text" | "unit"
  >[],
): string | null {
  const critical = observations.filter((o) => o.status === "critical");
  if (critical.length === 0) return null;
  if (critical.length === 1) {
    const o = critical[0];
    const where = o.status_side === "low" ? "muito abaixo da faixa" : "muito acima da faixa";
    const unit = o.unit ? ` ${o.unit}` : "";
    return `${o.analyte_name ?? o.name_text} em ${formatValue(o)}${unit}, ${where}. Procure atendimento médico.`;
  }
  const names = critical.map((o) => o.analyte_name ?? o.name_text);
  const list = `${names.slice(0, -1).join(", ")} e ${names.at(-1)}`;
  return `${list} estão muito fora da faixa. Procure atendimento médico.`;
}

/** O mesmo aviso fixo de valor crítico (D12) a partir dos últimos resultados críticos de cada analito (tela Insights).
 *  `null` sem nenhum. */
export function criticalFromResults(
  items: {
    analyte: { name: string; canonical_unit: string; decimals: number };
    value: string;
    value_qualifier: string | null;
    status_side: string | null;
  }[],
): string | null {
  if (items.length === 0) return null;
  if (items.length === 1) {
    const c = items[0];
    const nf = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: c.analyte.decimals });
    const where = c.status_side === "low" ? "muito abaixo da faixa" : "muito acima da faixa";
    const value = `${c.value_qualifier ? `${c.value_qualifier} ` : ""}${nf.format(Number(c.value))}`;
    return `${c.analyte.name} em ${value} ${c.analyte.canonical_unit}, ${where}. Procure atendimento médico.`;
  }
  const names = items.map((c) => c.analyte.name);
  return `${names.slice(0, -1).join(", ")} e ${names.at(-1)} estão muito fora da faixa. Procure atendimento médico.`;
}
