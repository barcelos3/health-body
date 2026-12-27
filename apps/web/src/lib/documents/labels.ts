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

export function documentStatus(doc: Pick<DocumentItem, "status" | "reject_reason">): StatusView {
  switch (doc.status) {
    case "pending":
      return { kind: "neutral", label: "Aguardando envio", detail: "O envio não terminou" };
    case "uploaded":
    case "scanning":
      return { kind: "progress", label: "Verificando", detail: "Conferindo o arquivo e procurando vírus" };
    case "stored":
      return { kind: "ok", label: "Guardado", detail: "Criptografado e visível só para você" };
    case "rejected":
      return { kind: "error", label: "Recusado", detail: REJECT_REASONS[doc.reject_reason ?? ""] ?? "Arquivo recusado" };
    default:
      return { kind: "neutral", label: "Expirado", detail: "O envio não terminou. Envie de novo" };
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
