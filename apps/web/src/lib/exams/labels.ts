/** Textos e formatos das telas de exames (Fase 3), em pt-BR. A API manda números, códigos e motivos. */

import type { Observation } from "@/lib/api/exams";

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
