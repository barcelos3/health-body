"use client";

/**
 * Fila de envio da tela Documentos (Fase 2, decisões D3, D5 e D6).
 *
 * Cada arquivo: confere tipo e tamanho no navegador → calcula o SHA-256 → registra na API (recebe a URL pré-assinada)
 * → envia direto ao armazenamento com progresso → confirma (`complete`) → espera a verificação do worker, que chega
 * pelos eventos. Até 3 arquivos ao mesmo tempo; o resto espera na fila. Falha de rede no envio tenta de novo até
 * 3 vezes, desde o começo do arquivo. Cancelar interrompe o envio e apaga o registro na API.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import {
  completeDocument,
  createDocument,
  deleteDocument,
  type DocumentItem,
} from "@/lib/api/documents";
import { formatWait } from "@/lib/api/problems";
import { REJECT_REASONS } from "@/lib/documents/labels";
import { looksLikePdf, putFile, sha256Hex, type Put } from "@/lib/documents/upload";
import { formatDate } from "@/lib/format";

export type UploadState =
  | "queued"
  | "hashing"
  | "uploading"
  | "verifying"
  | "stored"
  | "rejected"
  | "duplicate"
  | "failed"
  | "blocked";

export type UploadItem = {
  key: string;
  name: string;
  size: number;
  state: UploadState;
  /** 0 a 1, durante o envio. */
  progress: number;
  documentId?: string;
  /** Texto curto para a linha (motivo da recusa, data do envio anterior, erro). */
  detail?: string;
  pages?: number | null;
};

type Limits = { maxBytes: number; maxBatch: number; concurrency?: number; retries?: number };

type Options = {
  limits: Limits;
  /** Um documento mudou na API (para a lista de "Meus documentos" acompanhar). */
  onDocument?: (doc: DocumentItem) => void;
  put?: Put;
  hash?: (file: Blob) => Promise<string>;
  /** Espera entre tentativas do envio, em ms (cresce: 1×, 2×, 4×). */
  retryDelayMs?: number;
};

const ACTIVE: UploadState[] = ["hashing", "uploading"];
let counter = 0;

export function useUploads({ limits, onDocument, put = putFile, hash = sha256Hex, retryDelayMs = 1000 }: Options) {
  const [items, setItems] = useState<UploadItem[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const files = useRef(new Map<string, File>());
  const aborts = useRef(new Map<string, AbortController>());
  const running = useRef(new Set<string>());
  const concurrency = limits.concurrency ?? 3;
  const retries = limits.retries ?? 3;

  const patch = useCallback((key: string, change: Partial<UploadItem>) => {
    setItems((all) => all.map((it) => (it.key === key ? { ...it, ...change } : it)));
  }, []);

  const add = useCallback(
    (picked: File[]) => {
      if (!picked.length) return;
      const accepted = picked.slice(0, limits.maxBatch);
      setNotice(
        picked.length > limits.maxBatch
          ? `Envie até ${limits.maxBatch} arquivos por vez. Os primeiros ${limits.maxBatch} entraram na fila.`
          : null,
      );
      const fresh = accepted.map((file): UploadItem => {
        const key = `u${++counter}`;
        files.current.set(key, file);
        if (!looksLikePdf(file)) {
          return { key, name: file.name, size: file.size, state: "rejected", progress: 0, detail: REJECT_REASONS.not_pdf };
        }
        if (file.size > limits.maxBytes) {
          return { key, name: file.name, size: file.size, state: "rejected", progress: 0, detail: REJECT_REASONS.too_large };
        }
        if (file.size === 0) {
          return { key, name: file.name, size: 0, state: "rejected", progress: 0, detail: REJECT_REASONS.corrupted };
        }
        return { key, name: file.name, size: file.size, state: "queued", progress: 0 };
      });
      setItems((all) => [...fresh, ...all]);
    },
    [limits.maxBatch, limits.maxBytes],
  );

  const run = useCallback(
    async (item: UploadItem) => {
      const file = files.current.get(item.key);
      if (!file) return;
      const controller = new AbortController();
      aborts.current.set(item.key, controller);
      const cancelled = () => controller.signal.aborted;
      try {
        patch(item.key, { state: "hashing", progress: 0, detail: undefined });
        const sha = await hash(file);
        if (cancelled()) return;

        const created = await createDocument(item.name, file.size, sha);
        if (cancelled()) {
          if (created.ok) await deleteDocument(created.data.document.id);
          return;
        }
        if (!created.ok) {
          const p = created.problem;
          if (p.code === "duplicate") {
            const when = typeof p.extra?.created_at === "string" ? p.extra.created_at : null;
            return patch(item.key, {
              state: "duplicate",
              documentId: typeof p.extra?.document_id === "string" ? p.extra.document_id : undefined,
              detail: when ? `Você enviou este arquivo em ${formatDate(when)}` : "Você já enviou este arquivo",
            });
          }
          const blocked: Record<string, string> = {
            consent_required: "Aceite o uso dos dados de saúde em Privacidade para enviar exames",
            quota_exceeded: "Seu espaço está cheio. Exclua documentos antigos",
            too_many_pending: "Termine os envios em andamento antes de começar outros",
            upload_rate_limited: `Limite de envios por hora. Tente de novo em ${formatWait(p.retryAfter ?? 60)}`,
          };
          if (p.code && blocked[p.code]) return patch(item.key, { state: "blocked", detail: blocked[p.code] });
          if (p.errors.some((e) => e.code === "too_large")) {
            return patch(item.key, { state: "rejected", detail: REJECT_REASONS.too_large });
          }
          return patch(item.key, { state: "failed", detail: "Não foi possível começar o envio. Tente de novo" });
        }

        const { document, upload } = created.data;
        patch(item.key, { state: "uploading", documentId: document.id, progress: 0 });
        onDocument?.(document);
        let status = 0;
        for (let attempt = 0; attempt <= retries; attempt++) {
          if (attempt > 0) await new Promise((r) => setTimeout(r, retryDelayMs * 2 ** (attempt - 1)));
          if (cancelled()) return;
          ({ status } = await put(upload.url, upload.headers, file, (f) => patch(item.key, { progress: f }), controller.signal));
          if (cancelled()) return;
          // Rede caiu ou o armazenamento falhou: tenta de novo. Outros erros (assinatura, expirado) não adiantam repetir.
          if (status >= 200 && status < 300) break;
          if (status !== 0 && status < 500) break;
          patch(item.key, { progress: 0 });
        }
        if (status < 200 || status >= 300) {
          return patch(item.key, { state: "failed", detail: "A conexão caiu. Tente de novo" });
        }
        const done = await completeDocument(document.id);
        if (cancelled()) return;
        if (!done.ok) return patch(item.key, { state: "failed", detail: "O arquivo não chegou inteiro. Tente de novo" });
        patch(item.key, { state: "verifying", progress: 1 });
        onDocument?.(done.data);
      } finally {
        aborts.current.delete(item.key);
        running.current.delete(item.key);
      }
    },
    [hash, onDocument, patch, put, retries, retryDelayMs],
  );

  // Começa os próximos da fila sem passar do limite de envios simultâneos.
  useEffect(() => {
    const active = items.filter((it) => ACTIVE.includes(it.state)).length;
    const free = concurrency - Math.max(active, running.current.size);
    if (free <= 0) return;
    const next = items.filter((it) => it.state === "queued" && !running.current.has(it.key)).reverse().slice(0, free);
    for (const item of next) {
      running.current.add(item.key);
      void run(item);
    }
  }, [items, concurrency, run]);

  /** A API (ou um evento) disse o novo estado de um documento desta fila. */
  const update = useCallback((doc: DocumentItem) => {
    setItems((all) =>
      all.map((it) => {
        if (it.documentId !== doc.id || it.state === "duplicate") return it;
        // Guardado, ou já na leitura (Fase 3): para a fila de envio, o envio terminou.
        if (["stored", "extracting", "review", "ready", "failed"].includes(doc.status)) {
          return { ...it, state: "stored", pages: doc.page_count, detail: undefined };
        }
        if (doc.status === "rejected") {
          return { ...it, state: "rejected", detail: REJECT_REASONS[doc.reject_reason ?? ""] ?? "Arquivo recusado" };
        }
        if (doc.status === "uploaded" || doc.status === "scanning") return { ...it, state: "verifying" };
        return it;
      }),
    );
  }, []);

  const cancel = useCallback(
    async (key: string) => {
      const item = items.find((it) => it.key === key);
      aborts.current.get(key)?.abort();
      setItems((all) => all.filter((it) => it.key !== key));
      files.current.delete(key);
      if (item?.documentId && !["stored", "rejected", "duplicate", "verifying"].includes(item.state)) {
        await deleteDocument(item.documentId);
      }
    },
    [items],
  );

  const retry = useCallback(
    async (key: string) => {
      const item = items.find((it) => it.key === key);
      if (!item) return;
      // O registro aberto do envio que falhou ocuparia o mesmo arquivo (seria "já enviado"): apaga antes.
      if (item.documentId && item.state === "failed") await deleteDocument(item.documentId);
      patch(key, { state: "queued", progress: 0, documentId: undefined, detail: undefined });
    },
    [items, patch],
  );

  const clearFinished = useCallback(() => {
    setItems((all) => all.filter((it) => !["stored", "rejected", "duplicate", "blocked"].includes(it.state)));
  }, []);

  return { items, notice, add, cancel, retry, update, clearFinished };
}
