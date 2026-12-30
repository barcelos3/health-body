import AxeBuilder from "@axe-core/playwright";

import { createVerifiedAccount, expect, login, skipMfaInvite, test } from "./helpers";

/* e2e da Fase 5: navegação do celular (PR 5, D2 do plano). */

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
