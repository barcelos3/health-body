import AxeBuilder from "@axe-core/playwright";

import { API_URL, WEB_URL } from "../playwright.config";
import {
  apiToken,
  createVerifiedAccount,
  eicarPdf,
  expect,
  laudo,
  login,
  skipMfaInvite,
  test,
  uploadViaApi,
  waitForStatus,
} from "./helpers";

/* e2e da Fase 2 (definição de pronto do plano): 20 PDFs ao mesmo tempo sem passar o arquivo pela API, EICAR recusado
   pelo antivírus, ver, baixar e excluir, uma pessoa sem acesso aos documentos da outra, acessibilidade e celular.
   API, worker, SeaweedFS e ClamAV de verdade. */

async function openDocuments(page: import("@playwright/test").Page, tag: string, askAi = false): Promise<string> {
  // Fase 3: sem o consentimento de IA, a tela pede para ligar a leitura depois do envio. Nestes testes da Fase 2 o
  // pedido é dispensado ("Agora não" na sessão); o teste da leitura desligada o vê.
  if (!askAi) await page.addInitScript(() => sessionStorage.setItem("hb:ai-consent-dismissed", "1"));
  const email = await createVerifiedAccount(tag);
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/documentos");
  await expect(page.getByRole("heading", { name: "Meus documentos" })).toBeVisible();
  return email;
}

const list = (page: import("@playwright/test").Page) => page.getByRole("list", { name: "Meus documentos" });

test("20 PDFs ao mesmo tempo vão direto ao armazenamento e são guardados", async ({ page }) => {
  test.setTimeout(180_000);
  await openDocuments(page, "vinte");
  // Nenhuma requisição à própria origem leva o arquivo: o PDF só vai ao armazenamento.
  const toApi: number[] = [];
  const toStorage: string[] = [];
  page.on("request", (request) => {
    const size = request.postDataBuffer()?.length ?? 0;
    if (request.url().startsWith(WEB_URL)) toApi.push(size);
    else if (request.method() === "PUT") toStorage.push(request.url());
  });
  const files = Array.from({ length: 20 }, (_, i) => ({
    name: `laudo-${String(i + 1).padStart(2, "0")}.pdf`,
    mimeType: "application/pdf",
    buffer: laudo(`vinte-${i}`),
  }));
  await page.locator('input[type="file"]').setInputFiles(files);
  await expect(list(page).getByText("Leitura desligada")).toHaveCount(20, { timeout: 150_000 });
  expect(toStorage).toHaveLength(20);
  expect(toStorage.every((url) => !url.includes("laudo-"))).toBe(true); // a chave do objeto só tem ids
  expect(Math.max(...toApi)).toBeLessThan(1024);
  await expect(page.getByText(/Espaço usado: 20 de 500 documentos/).first()).toBeVisible();
});

test("PDF com vírus (EICAR) é recusado pelo antivírus e um arquivo que não é PDF, pela validação", async ({ page }) => {
  await openDocuments(page, "virus");
  await page.locator('input[type="file"]').setInputFiles([
    { name: "exame-infectado.pdf", mimeType: "application/pdf", buffer: eicarPdf() },
    { name: "foto-renomeada.pdf", mimeType: "application/pdf", buffer: Buffer.from("\x89PNG nao e pdf") },
  ]);
  const rows = list(page);
  await expect(rows.getByText("Vírus encontrado. O arquivo foi apagado")).toBeVisible({ timeout: 60_000 });
  await expect(rows.getByText("Não é um PDF válido")).toBeVisible();
  await expect(rows.getByRole("button", { name: "Baixar exame-infectado.pdf" })).toHaveCount(0);
});

test("ver, baixar e excluir um documento guardado", async ({ page, context }) => {
  await openDocuments(page, "ver");
  const data = laudo("ver");
  await page.locator('input[type="file"]').setInputFiles({ name: "hemograma março.pdf", mimeType: "application/pdf", buffer: data });
  await expect(list(page).getByText("Leitura desligada")).toBeVisible({ timeout: 60_000 });

  // Ver: abre uma aba com o link de uso único; o mesmo link não serve duas vezes.
  // A resposta é lida pelo evento de rede: o Chromium sem interface do CI não tem
  // visualizador de PDF e trata a aba como download (a navegação é abortada).
  const content = /\/api\/v1\/documents\/[0-9a-f-]+\/content\?t=/;
  const [tab, first] = await Promise.all([
    context.waitForEvent("page"),
    context.waitForEvent("response", (r) => content.test(r.url())),
    (async () => {
      await page.getByRole("button", { name: "Mais ações para hemograma março.pdf" }).click();
      await page.getByRole("button", { name: "Ver PDF" }).click();
    })(),
  ]);
  expect(first.status()).toBe(200);
  expect(first.headers()["content-type"]).toContain("application/pdf");
  const again = await page.request.get(first.url());
  expect(again.status()).toBe(404);
  await tab.close();

  // Baixar: o arquivo é o mesmo que foi enviado, com o nome original.
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Baixar hemograma março.pdf" }).click()]);
  expect(download.suggestedFilename()).toBe("hemograma março.pdf");
  const saved = await download.createReadStream();
  const chunks: Buffer[] = [];
  for await (const chunk of saved) chunks.push(chunk as Buffer);
  expect(Buffer.concat(chunks).equals(data)).toBe(true);

  // Excluir: some da lista e continua fora depois de recarregar.
  await page.getByRole("button", { name: "Mais ações para hemograma março.pdf" }).click();
  await page.getByRole("button", { name: "Excluir", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Excluir documento" }).click();
  await expect(list(page)).toHaveCount(0);
  await page.reload();
  await expect(page.getByText("Seus exames aparecem aqui")).toBeVisible();
});

test("uma pessoa não alcança os documentos da outra", async () => {
  const a = await apiToken(await createVerifiedAccount("dona"));
  const b = await apiToken(await createVerifiedAccount("outra"));
  const id = await uploadViaApi(a, "laudo-da-dona.pdf", laudo("dona"));
  await waitForStatus(a, id, "stored");
  const as = (token: string) => ({ authorization: `Bearer ${token}`, "content-type": "application/json", "x-requested-with": "health-body" });
  for (const [method, path] of [
    ["GET", `/v1/documents/${id}`],
    ["POST", `/v1/documents/${id}/link`],
    ["POST", `/v1/documents/${id}/complete`],
    ["DELETE", `/v1/documents/${id}`],
  ] as const) {
    const r = await fetch(`${API_URL}${path}`, { method, headers: as(b), body: method === "POST" ? "{}" : undefined });
    expect(r.status, `${method} ${path}`).toBe(404);
  }
  const listB = await (await fetch(`${API_URL}/v1/documents`, { headers: as(b) })).json();
  expect(listB.documents).toEqual([]);
  // A dona continua com o documento.
  expect((await fetch(`${API_URL}/v1/documents/${id}`, { headers: as(a) })).status).toBe(200);
});

test("acessibilidade (axe, WCAG 2.2 A e AA) em Documentos, vazia e com envio", async ({ page }) => {
  await openDocuments(page, "axe-docs");
  const check = async (label: string) => {
    const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    const serious = result.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(serious.map((v) => `${label}: ${v.id} (${v.nodes.length}) ${v.help}`), `violações graves em ${label}`).toEqual([]);
  };
  await check("vazia");
  await page.locator('input[type="file"]').setInputFiles({ name: "laudo.pdf", mimeType: "application/pdf", buffer: laudo("axe") });
  await expect(list(page).getByText("Leitura desligada")).toBeVisible({ timeout: 60_000 });
  await check("com documento");
});

test("@celular Documentos sem rolagem lateral, com envio e lista", async ({ page }) => {
  await openDocuments(page, "celular-docs");
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(await overflow()).toBeLessThanOrEqual(0);
  await page.locator('input[type="file"]').setInputFiles({ name: "laudo-celular.pdf", mimeType: "application/pdf", buffer: laudo("celular") });
  await expect(list(page).getByText("Leitura desligada")).toBeVisible({ timeout: 60_000 });
  expect(await overflow()).toBeLessThanOrEqual(0);
});

test("leitura desligada: o envio pede para ligar a leitura automática e Agora não guarda sem ler", async ({ page }) => {
  await openDocuments(page, "leitura-desligada", true);
  await expect(page.getByText(/A leitura automática está desligada/)).toBeVisible();
  await page.locator('input[type="file"]').setInputFiles({ name: "laudo.pdf", mimeType: "application/pdf", buffer: laudo("ia") });
  const dialog = page.getByRole("dialog", { name: "Ligar a leitura automática dos exames?" });
  await expect(dialog).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText(/Estados Unidos/)).toBeVisible();
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  const serious = result.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id} (${v.nodes.length}) ${v.help}`)).toEqual([]);
  await dialog.getByRole("button", { name: "Agora não" }).click();
  await expect(dialog).toBeHidden();
  await expect(list(page).getByText("Leitura desligada")).toBeVisible();
  await expect(list(page).getByRole("button", { name: "Ligar leitura" })).toBeVisible();
});
