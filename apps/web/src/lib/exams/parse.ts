/**
 * Lê um número digitado em pt-BR para a correção de um resultado: "18", "13,8", "4.500" (milhar), "1.234,5",
 * "< 0,5", "≥ 60". Ponto sozinho com 3 dígitos depois é milhar ("4.500" = 4500), como nos laudos; com 1 ou 2
 * dígitos é decimal ("13.8"). Devolve `null` quando não é um número.
 */

export type Qualifier = "<" | "<=" | ">" | ">=";
export type ParsedValue = { value: number; qualifier: Qualifier | null };

const QUALIFIERS: Record<string, Qualifier> = { "<": "<", "<=": "<=", "≤": "<=", ">": ">", ">=": ">=", "≥": ">=" };

export function parseBrNumber(input: string): ParsedValue | null {
  const m = input.trim().match(/^(<=|>=|<|>|≤|≥)?\s*([0-9][0-9.,]*)$/);
  if (!m) return null;
  let digits = m[2];
  if (digits.includes(",")) {
    if (!/^(\d{1,3}(\.\d{3})+|\d+),\d+$/.test(digits)) return null;
    digits = digits.replace(/\./g, "").replace(",", ".");
  } else if (/^\d{1,3}(\.\d{3})+$/.test(digits)) {
    digits = digits.replace(/\./g, "");
  } else if (!/^\d+(\.\d{1,2})?$/.test(digits)) {
    return null;
  }
  const value = Number(digits);
  if (!Number.isFinite(value)) return null;
  return { value, qualifier: m[1] ? QUALIFIERS[m[1]] : null };
}

const number = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 4 });

/** O valor como fica no campo de edição: "13,8", "< 0,5". */
export function editableValue(value: string | number | null, qualifier: string | null, fallback: string): string {
  if (value === null) return fallback;
  const text = number.format(Number(value));
  return qualifier ? `${qualifier} ${text}` : text;
}
