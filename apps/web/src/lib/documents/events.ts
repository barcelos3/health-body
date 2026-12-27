/**
 * Progresso em tempo real (SSE de `GET /v1/documents/events`), lido com `fetch` porque o `EventSource` não manda o
 * cabeçalho `Authorization`. Reconecta sozinho com `Last-Event-ID`; a cada reconexão chama `onResync`, para a tela
 * recarregar a lista (algum evento pode ter se perdido enquanto a conexão estava caída).
 */

import { createAuthFetch } from "@/lib/api/session";

export type ProgressEvent = {
  id: number;
  document_id: string;
  stage: string;
  status: string;
  detail: string | null;
  at: string;
};

type Options = {
  onEvent: (event: ProgressEvent) => void;
  onResync: () => void;
  fetch?: (request: Request) => Promise<Response>;
  /** Espera antes de reconectar (cresce até 30 s se der erro). */
  delayMs?: number;
};

export function parseBlock(block: string): { event?: string; id?: string; data?: string } {
  const out: { event?: string; id?: string; data?: string } = {};
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const at = line.indexOf(":");
    const field = at === -1 ? line : line.slice(0, at);
    const value = at === -1 ? "" : line.slice(at + 1).replace(/^ /, "");
    if (field === "event") out.event = value;
    else if (field === "id") out.id = value;
    else if (field === "data") out.data = out.data === undefined ? value : `${out.data}\n${value}`;
  }
  return out;
}

export function followEvents({ onEvent, onResync, fetch: send = createAuthFetch(), delayMs = 1000 }: Options): () => void {
  const controller = new AbortController();
  let lastId: string | null = null;
  let wait = delayMs;
  let first = true;

  const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

  (async () => {
    while (!controller.signal.aborted) {
      try {
        const headers = new Headers({ Accept: "text/event-stream" });
        if (lastId) headers.set("Last-Event-ID", lastId);
        const response = await send(
          new Request(new URL("/api/v1/documents/events", window.location.origin), { headers, signal: controller.signal }),
        );
        if (!response.ok || !response.body) throw new Error(`status ${response.status}`);
        if (!first) onResync();
        first = false;
        wait = delayMs;
        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = "";
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += value;
          let cut: number;
          while ((cut = buffer.indexOf("\n\n")) !== -1) {
            const block = parseBlock(buffer.slice(0, cut));
            buffer = buffer.slice(cut + 2);
            if (block.id) lastId = block.id;
            if (block.event === "progress" && block.data) onEvent(JSON.parse(block.data) as ProgressEvent);
          }
        }
      } catch {
        if (controller.signal.aborted) return;
        wait = Math.min(wait * 2, 30_000);
        first = false;
      }
      if (!controller.signal.aborted) await sleep(wait);
    }
  })();

  return () => controller.abort();
}
