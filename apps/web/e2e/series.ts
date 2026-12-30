import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect } from "@playwright/test";

import { API_URL, WEB_URL } from "../playwright.config";
import consent from "../src/content/consent.json";
import { uploadViaApi } from "./helpers";

/* A série sintética de 5 coletas da mesma pessoa (tests/fixtures/series), enviada pela API como a pessoa faria. Usada
   pelos e2e das Fases 4 e 5. */

export const SERIES = join(process.cwd(), "../../tests/fixtures/series");
export const summary = JSON.parse(readFileSync(join(SERIES, "series.json"), "utf-8"));
export const HEADERS = { "content-type": "application/json", "x-requested-with": "health-body", origin: WEB_URL };
export const as = (token: string) => ({ ...HEADERS, authorization: `Bearer ${token}` });

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- respostas da API lidas só para conferir campos
export async function getJson(token: string, path: string): Promise<Record<string, any>> {
  return (await fetch(`${API_URL}${path}`, { headers: as(token) })).json();
}

export async function until<T>(what: string, fn: () => Promise<T | null>, timeoutMs = 120_000): Promise<T> {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    const value = await fn();
    if (value !== null) return value;
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`não aconteceu: ${what}`);
}

/** Envia a série, espera cada leitura terminar e confirma o que ficou em revisão, como a pessoa faria. */
export async function loadSeries(token: string): Promise<string[]> {
  const r = await fetch(`${API_URL}/v1/me/consents`, {
    method: "POST",
    headers: as(token),
    body: JSON.stringify({ type: "ai_processing", version: consent.ai_processing.version }),
  });
  expect(r.status).toBe(200);
  const exams: string[] = [];
  for (const d of summary.documents) {
    const id = await uploadViaApi(token, d.file, readFileSync(join(SERIES, d.file)));
    const doc = await until(`leitura de ${d.file}`, async () => {
      const doc = await getJson(token, `/v1/documents/${id}`);
      return ["ready", "review", "failed"].includes(doc.status) ? doc : null;
    });
    expect(doc.status).not.toBe("failed");
    const exam = doc.exam.id as string;
    if (doc.status === "review") {
      const c = await fetch(`${API_URL}/v1/exams/${exam}/confirm`, { method: "POST", headers: as(token) });
      expect(c.status).toBe(200);
    }
    exams.push(exam);
  }
  return exams;
}
