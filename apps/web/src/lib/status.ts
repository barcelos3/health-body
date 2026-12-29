/** Estado de um resultado em relação à faixa de referência do laudo. */
export type ResultStatus = "normal" | "attention" | "abnormal" | "critical";

/** O que o selo mostra: os quatro estados e "Sem faixa" (resultado sem faixa de referência, nunca "normal"). */
export type ChipStatus = ResultStatus | "no_range";

export const STATUS_LABEL: Record<ChipStatus, string> = {
  normal: "Normal",
  attention: "Atenção",
  abnormal: "Alterado",
  critical: "Crítico",
  no_range: "Sem faixa",
};

/**
 * Faixa da nota de saúde (0 a 100): ≥ 80 normal, 60 a 79 atenção, 40 a 59 alterado, < 40 crítico.
 * Mesma regra das telas no Penpot.
 */
export function statusFromScore(score: number): ResultStatus {
  if (!Number.isFinite(score) || score < 0 || score > 100) {
    throw new RangeError(`nota fora de 0 a 100: ${score}`);
  }
  if (score >= 80) return "normal";
  if (score >= 60) return "attention";
  if (score >= 40) return "abnormal";
  return "critical";
}
