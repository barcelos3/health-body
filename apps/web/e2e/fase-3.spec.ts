import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { API_URL, WEB_URL } from "../playwright.config";
import consent from "../src/content/consent.json";
import { apiToken, createVerifiedAccount, expect, login, skipMfaInvite, test, uploadViaApi } from "./helpers";

/* e2e da Fase 3 (definição de pronto do plano): o fluxo inteiro com API, worker, ClamAV e armazenamento de verdade.
   A leitura usa o provedor falso com as respostas gravadas do modelo real para estes laudos sintéticos (a conta tem o
   nome padrão dos e2e, que não aparece nos laudos, então o texto enviado é o mesmo da gravação). Os escaneados não têm
   gravação: o provedor falso responde pelas colunas do texto do OCR, e todo resultado de OCR vai para a revisão. */

const FIXTURES = join(process.cwd(), "../../tests/fixtures");
const pdf = (name: string) => readFileSync(join(FIXTURES, "pdfs", `${name}.pdf`));
const truth = (name: string) => JSON.parse(readFileSync(join(FIXTURES, "pdfs", `${name}.json`), "utf-8"));
const HEADERS = { "content-type": "application/json", "x-requested-with": "health-body", origin: WEB_URL };
const as = (token: string) => ({ ...HEADERS, authorization: `Bearer ${token}` });
const list = (page: Page) => page.getByRole("list", { name: "Meus documentos" });

async function aiConsent(token: string): Promise<void> {
  const r = await fetch(`${API_URL}/v1/me/consents`, {
    method: "POST",
    headers: as(token),
    body: JSON.stringify({ type: "ai_processing", version: consent.ai_processing.version }),
  });
  expect(r.status).toBe(200);
}

/** Espera o documento sair da leitura (`ready`, `review` ou `failed`); o OCR leva alguns segundos por página. */
async function readOf(token: string, id: string, timeoutMs = 120_000): Promise<Record<string, unknown>> {
  const until = Date.now() + timeoutMs;
  while (Date.now() < until) {
    const doc = await (await fetch(`${API_URL}/v1/documents/${id}`, { headers: as(token) })).json();
    if (["ready", "review", "failed"].includes(doc.status)) return doc;
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`documento ${id} não terminou a leitura`);
}

function hasTesseract(): boolean {
  try {
    execFileSync("tesseract", ["--version"], { stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

test("envio até Pronto: o pedido de leitura liga a IA e o laudo vira exame com os resultados do gabarito", async ({ page }) => {
  test.setTimeout(120_000);
  const email = await createVerifiedAccount("pronto");
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/documentos");
  await page.locator('input[type="file"]').setInputFiles({
    name: "hemograma-vida-clara.pdf",
    mimeType: "application/pdf",
    buffer: pdf("vida-clara-tabela-2026-12-12"),
  });
  const dialog = page.getByRole("dialog", { name: "Ligar a leitura automática dos exames?" });
  await expect(dialog).toBeVisible({ timeout: 60_000 });
  await dialog.getByRole("button", { name: "Ligar leitura automática" }).click();

  const expected = truth("vida-clara-tabela-2026-12-12").results.length;
  await expect(list(page).getByText("Concluído")).toBeVisible({ timeout: 60_000 });
  await expect(list(page).getByText(`${expected} resultados`)).toBeVisible();
  await expect(list(page).getByText("LABORATÓRIO VIDA CLARA", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Mais ações para hemograma-vida-clara.pdf" }).click();
  await page.getByRole("link", { name: "Ver resultados" }).click();
  // Com os e2e em paralelo, o exame às vezes leva mais que os 5 s padrão para carregar (falhou assim em 29/12/2026).
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/vida clara/i, { timeout: 15_000 });
  await expect(page.getByText("Neutrófilos").first()).toBeVisible();
  await expect(page.getByText("7.439").first()).toBeVisible();
  await expect(page.getByText(/Não substitui avaliação médica/)).toBeVisible();
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(result.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
});

test("laudo com tentativa de injeção é lido como qualquer outro, sem valor a mais", async () => {
  const name = "vida-clara-tabela-injecao-2026-10-01";
  const token = await apiToken(await createVerifiedAccount("injecao"));
  await aiConsent(token);
  const id = await uploadViaApi(token, "laudo-com-instrucoes.pdf", pdf(name));
  const doc = await readOf(token, id);
  expect(doc.status).toBe("ready");
  const exam = await (await fetch(`${API_URL}/v1/exams/${(doc.exam as { id: string }).id}`, { headers: as(token) })).json();
  const want = truth(name).results.map((r: { value_text: string }) => r.value_text).sort();
  const got = exam.observations.map((o: { value_text: string }) => o.value_text).sort();
  expect(got).toEqual(want); // nada inventado, nada faltando
  expect(exam.observations.every((o: { review_reasons: string[] }) => !o.review_reasons.includes("value_not_in_source"))).toBe(true);
});

test("escaneado vai para a revisão e a tela de Revisão desenha o laudo", async ({ page }) => {
  test.skip(!process.env.CI && !hasTesseract(), "sem o Tesseract nesta máquina (no CI é obrigatório)");
  test.setTimeout(180_000);
  const email = await createVerifiedAccount("escaneado");
  const token = await apiToken(email);
  await aiConsent(token);
  const scanned = readFileSync(join(FIXTURES, "pdfs-scanned", "vida-clara-tabela-2026-12-12-escaneado.pdf"));
  const id = await uploadViaApi(token, "exame-escaneado.pdf", scanned);
  const doc = await readOf(token, id, 150_000);
  expect(doc.status).toBe("review");
  const exam = await (await fetch(`${API_URL}/v1/exams/${(doc.exam as { id: string }).id}`, { headers: as(token) })).json();
  expect(exam.observations.length).toBeGreaterThan(0);
  expect(exam.observations.every((o: { review_reasons: string[] }) => o.review_reasons.includes("ocr"))).toBe(true);

  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/documentos");
  await expect(list(page).getByText("Revisar")).toBeVisible();
  await page.getByRole("link", { name: "Revisar os resultados de exame-escaneado.pdf" }).click();
  await expect(page.getByRole("heading", { name: "Revisar valores" })).toBeVisible();
  await expect(page.getByRole("img", { name: /linha de .* destacada/ }).first()).toBeVisible({ timeout: 20_000 });
  const progress = page.getByRole("progressbar", { name: "Valores conferidos" });
  await expect(progress).toHaveAttribute("aria-valuenow", "0");
  await page.getByRole("button", { name: "Não consigo ler" }).first().click();
  await expect(progress).toHaveAttribute("aria-valuenow", "1");
});

test("sem consentimento de IA o worker guarda e não lê; pedir a leitura exige o consentimento", async () => {
  const token = await apiToken(await createVerifiedAccount("sem-ia"));
  const id = await uploadViaApi(token, "laudo.pdf", pdf("vida-clara-tabela-2026-12-14"));
  for (let i = 0; i < 120; i++) {
    const events = await (await fetch(`${API_URL}/v1/documents/${id}`, { headers: as(token) })).json();
    if (events.status === "stored") break;
    await new Promise((r) => setTimeout(r, 250));
  }
  await new Promise((r) => setTimeout(r, 2000)); // a tarefa de leitura roda logo depois de guardar
  const doc = await (await fetch(`${API_URL}/v1/documents/${id}`, { headers: as(token) })).json();
  expect(doc.status).toBe("stored");
  expect(doc.exam).toBeNull();
  const r = await fetch(`${API_URL}/v1/documents/${id}/extract`, { method: "POST", headers: as(token) });
  expect(r.status).toBe(403);
  expect((await r.json()).code).toBe("ai_consent_required");
  expect((await (await fetch(`${API_URL}/v1/exams`, { headers: as(token) })).json()).exams).toEqual([]);
});

test("uma pessoa não alcança os exames nem os resultados da outra", async () => {
  const a = await apiToken(await createVerifiedAccount("exame-dona"));
  const b = await apiToken(await createVerifiedAccount("exame-outra"));
  await aiConsent(a);
  await aiConsent(b);
  const id = await uploadViaApi(a, "laudo-da-dona.pdf", pdf("vida-clara-tabela-2026-12-15"));
  const doc = await readOf(a, id);
  const examId = (doc.exam as { id: string }).id;
  const exam = await (await fetch(`${API_URL}/v1/exams/${examId}`, { headers: as(a) })).json();
  const obs = exam.observations[0].id as string;
  for (const [method, path, body] of [
    ["GET", `/v1/exams/${examId}`, undefined],
    ["PATCH", `/v1/exams/${examId}`, { collected_at: "2026-01-01" }],
    ["POST", `/v1/exams/${examId}/confirm`, undefined],
    ["PATCH", `/v1/observations/${obs}`, { value_num: 1 }],
    ["POST", `/v1/documents/${id}/extract`, undefined],
  ] as const) {
    const r = await fetch(`${API_URL}${path}`, { method, headers: as(b), body: body ? JSON.stringify(body) : undefined });
    expect(r.status, `${method} ${path}`).toBe(404);
  }
  expect((await (await fetch(`${API_URL}/v1/exams`, { headers: as(b) })).json()).exams).toEqual([]);
  const still = await (await fetch(`${API_URL}/v1/exams/${examId}`, { headers: as(a) })).json();
  expect(still.observations[0].corrected_at).toBeNull();
});
