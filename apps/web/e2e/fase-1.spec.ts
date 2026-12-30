import AxeBuilder from "@axe-core/playwright";

import {
  alertBox,
  createVerifiedAccount,
  expect,
  login,
  mailLink,
  mailSubjects,
  newEmail,
  skipMfaInvite,
  NEW_PASSPHRASE,
  PASSPHRASE,
  test,
  totp,
} from "./helpers";

/* e2e da Fase 1 (critério de pronto do plano): do cadastro ao login com MFA, recuperação de senha, bloqueio,
   teclado, acessibilidade (axe) e celular. Navegador real, API real, CSP estrita do build de produção. */

test("cadastro → confirmação → login → ativar MFA → login com o app → login com código de recuperação", async ({
  page,
}) => {
  const email = newEmail("cadastro");

  // Cadastro
  await page.goto("/criar-conta");
  await page.getByLabel("Nome").fill("Marina");
  await page.getByLabel("Data de nascimento").fill("1990-05-20");
  await page.getByLabel("E-mail").fill(email);
  await page.getByLabel("Senha", { exact: true }).fill(PASSPHRASE);
  await expect(page.getByText(/Senha (forte|muito forte)/)).toBeVisible({ timeout: 15_000 });
  await page.getByRole("checkbox", { name: /Li e aceito/ }).check();
  await page.getByRole("checkbox", { name: /Autorizo o tratamento/ }).check();
  await page.getByRole("button", { name: "Criar conta" }).click();
  await expect(page.getByRole("heading", { name: "Confirme seu e-mail" })).toBeVisible();

  // Confirmação pelo link do e-mail: o token sai do endereço
  await page.goto(await mailLink(email, /Confirme seu e-mail/));
  await expect(page.getByRole("heading", { name: "E-mail confirmado" })).toBeVisible();
  expect(new URL(page.url()).hash).toBe("");

  // Login
  await page.getByRole("link", { name: "Entrar" }).click();
  await page.getByLabel("E-mail").fill(email);
  await page.getByLabel("Senha", { exact: true }).fill(PASSPHRASE);
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("heading", { name: "Proteja sua conta" })).toBeVisible();
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length + document.cookie.length)).toBe(0);

  // Ativar MFA pelo convite do login (com a senha e um código calculado da chave mostrada)
  await page.getByRole("link", { name: "Ativar agora" }).click();
  const secret = (await page.locator("code").textContent()) ?? "";
  expect(secret.replace(/\s/g, "")).toMatch(/^[A-Z2-7]{32}$/);
  await expect(page.getByRole("img", { name: /QR code/ })).toBeVisible();
  await page.getByLabel("Código de 6 dígitos").fill(totp(secret));
  await page.getByLabel("Sua senha").fill(PASSPHRASE);
  await page.getByRole("button", { name: "Confirmar e ativar" }).click();
  const items = page.getByRole("list", { name: "Códigos de recuperação" }).getByRole("listitem");
  await expect(items).toHaveCount(10);
  const codes = await items.allTextContents();
  await expect(page.getByRole("button", { name: "Concluir" })).toBeDisabled();
  await page.getByRole("checkbox", { name: /Guardei/ }).check();
  await page.getByRole("button", { name: "Concluir" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Resumo da sua saúde" })).toBeVisible();
  await page.goto("/perfil/seguranca");
  await expect(page.getByText("10 de 10 códigos de recuperação restantes")).toBeVisible();
  expect((await mailSubjects(email)).some((s) => /ativada/.test(s))).toBe(true);

  // Sair e entrar de novo: agora pede o código do app (um passo adiante: o da ativação já foi usado)
  await page.getByRole("button", { name: "Sair", exact: true }).click();
  await expect(page).toHaveURL(/\/entrar\?aviso=saiu/);
  await login(page, email);
  await expect(page.getByRole("heading", { name: "Verifique sua identidade" })).toBeVisible();
  await page.getByLabel("Código de 6 dígitos").fill(totp(secret, 1));
  await expect(page.getByRole("heading", { level: 1, name: "Resumo da sua saúde" })).toBeVisible();

  // E com um código de recuperação
  await page.getByRole("button", { name: "Sair" }).click();
  await login(page, email);
  await page.getByRole("button", { name: "Usar código de recuperação" }).click();
  await page.getByLabel("Código de recuperação").fill(codes[0]);
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByText(/Restam 9 códigos/)).toBeVisible();

  // O mesmo código não serve duas vezes
  await page.getByRole("button", { name: "Sair" }).click();
  await login(page, email);
  await page.getByRole("button", { name: "Usar código de recuperação" }).click();
  await page.getByLabel("Código de recuperação").fill(codes[0]);
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(alertBox(page)).toContainText("incorreto ou já usado");
});

test("recuperação de senha: link do e-mail, senha nova e a sessão antiga cai", async ({ page, browser }) => {
  const email = await createVerifiedAccount("senha");
  // Uma sessão aberta em outro navegador, que deve cair.
  const other = await browser.newContext();
  const otherPage = await other.newPage();
  await login(otherPage, email);
  await skipMfaInvite(otherPage);

  await page.goto("/esqueci-senha");
  await page.getByLabel("E-mail").fill(email);
  await page.getByRole("button", { name: "Enviar link" }).click();
  await expect(page.getByRole("heading", { name: "Verifique seu e-mail" })).toBeVisible();
  await page.goto(await mailLink(email, /Redefina sua senha/));
  await page.getByLabel("Nova senha", { exact: true }).fill(NEW_PASSPHRASE);
  await page.getByLabel("Confirmar nova senha").fill(NEW_PASSPHRASE);
  await expect(page.getByText(/Senha (forte|muito forte)/)).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Salvar nova senha" }).click();
  await expect(page).toHaveURL(/aviso=senha-alterada/);
  await expect(page.getByRole("status")).toContainText("Senha alterada");

  await login(page, email, NEW_PASSPHRASE);
  await skipMfaInvite(page);

  await otherPage.reload();
  await expect(otherPage).toHaveURL(/\/entrar/);
  await other.close();
});

test("senha errada cinco vezes bloqueia com contagem regressiva", async ({ page }) => {
  const email = await createVerifiedAccount("bloqueio");
  await page.goto("/entrar");
  await page.getByLabel("E-mail").fill(email);
  for (let i = 0; i < 5; i++) {
    await page.getByLabel("Senha", { exact: true }).fill(`errada-${i}`);
    await page.getByRole("button", { name: "Entrar" }).click();
    await expect(alertBox(page)).toBeVisible();
  }
  await page.getByLabel("Senha", { exact: true }).fill(PASSPHRASE);
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(alertBox(page)).toContainText(/tente de novo em \d+:\d\d/);
  await expect(page.getByRole("button", { name: "Entrar" })).toBeDisabled();
});

test("login só com o teclado", async ({ page }) => {
  const email = await createVerifiedAccount("teclado");
  await page.goto("/entrar");
  await page.keyboard.press("Tab");
  // Do começo da página até o campo de e-mail, só com Tab.
  for (let i = 0; i < 10 && !(await page.getByLabel("E-mail").evaluate((el) => el === document.activeElement)); i++) {
    await page.keyboard.press("Tab");
  }
  await expect(page.getByLabel("E-mail")).toBeFocused();
  await page.keyboard.type(email);
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Senha", { exact: true })).toBeFocused();
  await page.keyboard.type(PASSPHRASE);
  await page.keyboard.press("Enter");
  await skipMfaInvite(page);
});

test("acessibilidade (axe, WCAG 2.2 A e AA) nas telas da fase", async ({ page }) => {
  const check = async (label: string) => {
    const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    const serious = result.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(
      serious.map((v) => `${label}: ${v.id} (${v.nodes.length}) ${v.help}`),
      `violações graves em ${label}`,
    ).toEqual([]);
  };
  for (const path of ["/entrar", "/criar-conta", "/esqueci-senha", "/nova-senha", "/verificar-email"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    await check(path);
  }
  const email = await createVerifiedAccount("axe");
  await login(page, email);
  await skipMfaInvite(page);
  for (const path of ["/", "/proteja-sua-conta", "/perfil", "/perfil/seguranca", "/perfil/privacidade", "/verificacao-em-duas-etapas"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    await check(path);
  }
});

test("@celular telas sem rolagem lateral e com saída da conta", async ({ page }) => {
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  for (const path of ["/entrar", "/criar-conta", "/esqueci-senha"]) {
    await page.goto(path);
    expect(await overflow(), path).toBeLessThanOrEqual(0);
  }
  const email = await createVerifiedAccount("celular");
  await login(page, email);
  await expect(page.getByRole("heading", { name: "Proteja sua conta" })).toBeVisible();
  expect(await overflow(), "/proteja-sua-conta").toBeLessThanOrEqual(0);
  await skipMfaInvite(page);
  for (const path of ["/perfil", "/perfil/seguranca", "/perfil/privacidade"]) {
    await page.goto(path);
    await expect(page.getByRole("button", { name: "Sair da conta" })).toBeVisible();
    expect(await overflow(), path).toBeLessThanOrEqual(0);
  }
  await page.getByRole("button", { name: "Sair da conta" }).click();
  await expect(page).toHaveURL(/\/entrar\?aviso=saiu/);
});
