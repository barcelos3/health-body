/** Textos e formatos da tela Documentos, em pt-BR, iguais ao Penpot. A API manda só estados e códigos. */

import type { DocumentItem } from "@/lib/api/documents";

export type ChipKind = "progress" | "ok" | "warn" | "error" | "neutral";
export type StatusView = { kind: ChipKind; label: string; detail: string };

export const REJECT_REASONS: Record<string, string> = {
  not_pdf: "Não é um PDF válido",
  too_large: "Maior que 20 MB",
  too_many_pages: "Mais de 100 páginas",
  encrypted: "PDF protegido por senha. Envie uma cópia sem senha",
  active_content: "PDF com script ou anexo, recusado por segurança",
  malware: "Vírus encontrado. O arquivo foi apagado",
  corrupted: "Arquivo ilegível. Envie outra cópia",
  hash_mismatch: "O arquivo mudou durante o envio. Envie de novo",
};

export const FAIL_REASONS: Record<string, string> = {
  unreadable: "Arquivo ilegível",
  too_complex: "PDF complexo demais para ler",
  too_large: "Páginas grandes demais para ler",
  too_many_pages: "Mais páginas do que dá para ler",
  no_results: "Nenhum resultado encontrado",
  needs_review: "Não foi possível ler os resultados",
};

type StatusInput = Pick<DocumentItem, "status" | "reject_reason"> &
  Partial<Pick<DocumentItem, "fail_reason" | "exam" | "step">>;

export type ReadingStep = NonNullable<DocumentItem["step"]>;

/** As 5 etapas que a tela mostra (D12 da Fase 5): o número vem da etapa que o worker gravou, sem porcentagem. */
export const STEP_LABELS = [
  "Verificando o arquivo",
  "Lendo o texto",
  "Extraindo os resultados",
  "Analisando os resultados",
  "Pronto para conferir",
] as const;

/** Número (1 a 5) e texto da etapa. Páginas escaneadas são a mesma etapa 2, com outro texto. */
export function stepView(step: ReadingStep): { n: number; label: string } {
  switch (step) {
    case "checking":
      return { n: 1, label: STEP_LABELS[0] };
    case "reading_text":
      return { n: 2, label: STEP_LABELS[1] };
    case "reading_scans":
      return { n: 2, label: "Lendo as páginas escaneadas" };
    case "extracting":
      return { n: 3, label: STEP_LABELS[2] };
    case "analyzing":
      return { n: 4, label: STEP_LABELS[3] };
  }
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Estado de um documento como a lista mostra. `aiOn`: a leitura automática está ligada (consentimento de IA). */
export function documentStatus(doc: StatusInput, aiOn = true): StatusView {
  switch (doc.status) {
    case "pending":
      return { kind: "neutral", label: "Aguardando envio", detail: "O envio não terminou" };
    case "uploaded":
    case "scanning":
      return { kind: "progress", label: "Verificando", detail: "Conferindo o arquivo e procurando vírus" };
    case "stored":
      return aiOn
        ? { kind: "ok", label: "Guardado", detail: "Aguardando a leitura" }
        : { kind: "neutral", label: "Leitura desligada", detail: "" };
    case "extracting": {
      if (!doc.step) return { kind: "progress", label: "Processando", detail: "Lendo o laudo" };
      const v = stepView(doc.step);
      return { kind: "progress", label: "Processando", detail: `${v.label} · etapa ${v.n} de 5` };
    }
    case "review": {
      const n = doc.exam?.to_review ?? 0;
      return {
        kind: "warn",
        label: "Revisar",
        detail: n ? plural(n, "valor a confirmar", "valores a confirmar") : "Confirme a data da coleta",
      };
    }
    case "ready":
      return { kind: "ok", label: "Concluído", detail: plural(doc.exam?.results ?? 0, "resultado", "resultados") };
    case "failed":
      return { kind: "error", label: "Falhou", detail: FAIL_REASONS[doc.fail_reason ?? ""] ?? "Não foi possível ler" };
    case "rejected":
      return { kind: "error", label: "Recusado", detail: REJECT_REASONS[doc.reject_reason ?? ""] ?? "Arquivo recusado" };
    default:
      return { kind: "neutral", label: "Expirado", detail: "O envio não terminou. Envie de novo" };
  }
}

export type DocumentGroup = "all" | "processing" | "review" | "done";

/** Abas da lista (Penpot: Todos, Processando, Revisar, Concluídos). */
export function documentGroup(doc: Pick<DocumentItem, "status">, aiOn = true): Exclude<DocumentGroup, "all"> | null {
  switch (doc.status) {
    case "pending":
    case "uploaded":
    case "scanning":
    case "extracting":
      return "processing";
    case "stored":
      return aiOn ? "processing" : null;
    case "review":
      return "review";
    case "ready":
      return "done";
    default:
      return null;
  }
}

/** Coluna Laboratório: o nome lido do laudo ou o que está acontecendo com a leitura. */
export function documentLab(doc: Pick<DocumentItem, "status"> & Partial<Pick<DocumentItem, "exam">>): string {
  if (doc.exam?.lab_name) return doc.exam.lab_name;
  switch (doc.status) {
    case "stored":
      return "Ainda não lido";
    case "extracting":
      return "Identificando…";
    case "review":
    case "ready":
    case "failed":
      return "Não identificado";
    default:
      return "—";
  }
}

/** "820 KB", "1,2 MB", "2 GB" (base 1024, uma casa decimal em pt-BR). */
export function formatBytes(bytes: number): string {
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const rounded = unit === 0 || value >= 10 ? Math.round(value) : Math.round(value * 10) / 10;
  return `${String(rounded).replace(".", ",")} ${units[unit]}`;
}

export function documentMeta(doc: Pick<DocumentItem, "size_bytes" | "page_count">): string {
  const pages = doc.page_count ? ` · ${doc.page_count} pág.` : "";
  return `PDF · ${formatBytes(doc.size_bytes)}${pages}`;
}
