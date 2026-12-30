import AxeBuilder from "@axe-core/playwright";

import { apiToken, createVerifiedAccount, expect, login, skipMfaInvite, test } from "./helpers";
import { getJson, loadSeries, until } from "./series";

/* e2e da Fase 5: navegação do celular (PR 5, D2 do plano) e o Resumo (PR 6). */

test("@celular abas, enviar, avatar e voltar; o fim da tela não fica atrás da barra", async ({ page }) => {
  const email = await createVerifiedAccount("navegacao-celular");
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/exames");
  const tabs = page.getByRole("navigation", { name: "Abas" });
  await expect(tabs).toBeVisible();
  await expect(tabs.getByRole("link", { name: "Exames", exact: true })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("link", { name: "Voltar" })).toHaveCount(0); // tela de primeiro nível
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);

  // Alvos de toque de pelo menos 48 px.
  for (const link of await tabs.getByRole("link").all()) {
    const box = await link.boundingBox();
    expect(box && box.height >= 48 && box.width >= 48).toBeTruthy();
  }

  await tabs.getByRole("link", { name: "Documentos", exact: true }).click();
  await expect(page).toHaveURL(/\/documentos$/);
  await expect(tabs.getByRole("link", { name: "Documentos", exact: true })).toHaveAttribute("aria-current", "page");
  await tabs.getByRole("link", { name: "Enviar exames" }).click();
  await expect(page).toHaveURL(/\/documentos$/);

  await page.getByRole("main").getByRole("link", { name: "Perfil" }).click();
  await expect(page).toHaveURL(/\/perfil$/);
  // O último elemento da tela (Sair da conta) não fica escondido atrás da barra fixa.
  const exit = page.getByRole("button", { name: "Sair da conta" });
  await exit.scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  const [e, t] = await Promise.all([exit.boundingBox(), tabs.boundingBox()]);
  expect(e && t && e.y + e.height <= t.y).toBeTruthy();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  await page.getByRole("link", { name: "Voltar" }).click();
  await expect(page).toHaveURL(/\/$/);
});

const axeOk = async (page: import("@playwright/test").Page) => {
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
};

test("Resumo vazio: convite para enviar", async ({ page }) => {
  const email = await createVerifiedAccount("resumo-vazio");
  await login(page, email);
  await skipMfaInvite(page);
  await expect(page.getByRole("heading", { name: "Seu resumo aparece aqui" })).toBeVisible();
  await expect(page.getByText("Ainda não há exames lidos")).toBeVisible();
  await axeOk(page);
});

test("Resumo com a série de 5 coletas: nota, destaque, insights e últimos resultados", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("resumo");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("Resumo com as 5 coletas", async () => {
    const d = await getJson(token, "/v1/dashboard");
    return d.collections === 5 && d.featured?.trend?.count === 5 ? d : null;
  });
  await login(page, email);
  await skipMfaInvite(page);
  await expect(page.getByText(/Baseado em 5 exames · último resultado em 12 dez 2026/)).toBeVisible();
  const score = page.getByRole("region", { name: "Pontuação geral" });
  await expect(score.getByText(/Baseada em 8 de \d+ categorias · não é diagnóstico/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Categorias" }).getByRole("listitem")).toHaveCount(8);
  await expect(page.getByText(/Potássio em 6,8 mmol\/L, muito acima da faixa/)).toBeVisible();
  await expect(page.getByRole("img", { name: /, 5 coletas\.$/ })).toBeVisible();
  await expect(page.getByRole("link", { name: "Ligar insights" })).toBeVisible();
  const latest = page.getByRole("region", { name: "Resultados mais recentes" });
  await expect(latest.getByRole("link", { name: "LDL colesterol" })).toBeVisible();
  await axeOk(page);
  await latest.getByRole("link", { name: "Ver todos os resultados" }).click();
  await expect(page).toHaveURL(/\/exames\/[0-9a-f-]+$/);
});

test("@celular Resumo: Olá com o nome e sem rolagem lateral", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("resumo-celular");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("Resumo com as 5 coletas", async () =>
    (await getJson(token, "/v1/dashboard")).featured?.trend?.count === 5 ? true : null,
  );
  await login(page, email);
  await skipMfaInvite(page);
  await expect(page.getByRole("heading", { level: 1, name: "Olá, Marina" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Resultados mais recentes" })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await axeOk(page);
});
