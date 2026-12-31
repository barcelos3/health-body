import AxeBuilder from "@axe-core/playwright";

import {
  apiToken,
  createVerifiedAccount,
  expect,
  laudo,
  login,
  mailSubjects,
  PASSPHRASE,
  skipMfaInvite,
  test,
  uploadViaApi,
  waitForStatus,
} from "./helpers";

/* e2e da Fase 6: exportar os dados em Privacidade (PR 3, D1), com API, worker e armazenamento de verdade. */

const axeOk = async (page: import("@playwright/test").Page) => {
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
};

test("exportar com a senha, esperar pronta, baixar o ZIP com o JSON e o PDF", async ({ page }) => {
  test.setTimeout(120_000);
  const email = await createVerifiedAccount("exportar");
  const token = await apiToken(email);
  const pdf = laudo("exportacao");
  const id = await uploadViaApi(token, "hemograma março.pdf", pdf);
  await waitForStatus(token, id, "stored"); // sem o consentimento de IA, fica guardado sem leitura

  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/perfil/privacidade");
  const card = page.locator("section", { has: page.getByRole("heading", { name: "Seus dados" }) });
  await expect(card.getByRole("link", { name: "Relatório para a consulta (PDF)" })).toHaveAttribute("href", "/relatorio");
  await card.getByRole("button", { name: "Exportar meus dados" }).click();
  const dialog = page.getByRole("dialog", { name: "Exportar todos os seus dados?" });
  await expect(dialog).toBeVisible();
  await axeOk(page);
  await dialog.getByLabel("Confirme com a sua senha").fill("senha-errada-de-proposito");
  await dialog.getByRole("button", { name: "Preparar exportação" }).click();
  await expect(dialog.getByText("Senha incorreta.")).toBeVisible();
  await dialog.getByLabel("Confirme com a sua senha").fill(PASSPHRASE);
  await dialog.getByRole("button", { name: "Preparar exportação" }).click();
  await expect(dialog).toBeHidden();

  // Preparando (pode passar rápido) e depois pronta: a tela consulta a lista sozinha.
  const downloadButton = card.getByRole("button", { name: "Baixar exportação (ZIP)" });
  await expect(downloadButton).toBeVisible({ timeout: 60_000 });
  await expect(card.getByText(/Sua exportação está pronta: 1 arquivo ZIP/)).toBeVisible();
  await axeOk(page);

  const [download] = await Promise.all([page.waitForEvent("download"), downloadButton.click()]);
  expect(download.suggestedFilename()).toMatch(/^health-body-dados-\d{4}-\d{2}-\d{2}\.zip$/);
  const chunks: Buffer[] = [];
  for await (const chunk of await download.createReadStream()) chunks.push(chunk as Buffer);
  const zip = Buffer.concat(chunks);
  expect(zip.subarray(0, 2).toString()).toBe("PK");
  // Os nomes ficam em claro nos cabeçalhos do ZIP; o PDF vai sem compressão, igual ao enviado.
  expect(zip.includes(Buffer.from("dados.json"))).toBe(true);
  expect(zip.includes(Buffer.from("LEIA-ME.txt"))).toBe(true);
  expect(zip.includes(Buffer.from("pdfs/001-hemograma março.pdf"))).toBe(true);
  expect(zip.includes(pdf)).toBe(true);

  expect(await mailSubjects(email)).toContain("Sua exportação está pronta");
  await page.reload();
  const activity = page.locator("section", { has: page.getByRole("heading", { name: "Atividade da conta" }) });
  await expect(activity.getByText("Exportação dos dados baixada")).toBeVisible();
  await expect(activity.getByText("Exportação dos dados pedida")).toBeVisible();
  // Um pedido por hora: o botão volta como "Baixar" enquanto a pronta vale.
  await expect(card.getByRole("button", { name: "Baixar exportação (ZIP)" })).toBeVisible();
});

test("@celular exportar: diálogo e pronta cabem na tela, sem rolagem lateral", async ({ page }) => {
  test.setTimeout(120_000);
  const email = await createVerifiedAccount("exportar-celular");
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/perfil/privacidade");
  await page.getByRole("button", { name: "Exportar meus dados" }).click();
  const dialog = page.getByRole("dialog", { name: "Exportar todos os seus dados?" });
  await dialog.getByLabel("Confirme com a sua senha").fill(PASSPHRASE);
  const box = await dialog.boundingBox();
  const viewport = page.viewportSize();
  expect(box && viewport && box.x >= 0 && box.x + box.width <= viewport.width).toBeTruthy();
  await axeOk(page);
  await dialog.getByRole("button", { name: "Preparar exportação" }).click();
  await expect(page.getByRole("button", { name: "Baixar exportação (ZIP)" })).toBeVisible({ timeout: 60_000 });
  await axeOk(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
