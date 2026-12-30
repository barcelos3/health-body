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

test("Tendências com a série de 5 coletas: evolução da nota, o que mudou e atenção à direção", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("tendencias");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("tendências com as 5 coletas", async () =>
    (await getJson(token, "/v1/scores")).history?.length === 5 ? true : null,
  );
  await login(page, email);
  await skipMfaInvite(page);
  await page.getByRole("navigation", { name: "Menu principal" }).getByRole("link", { name: "Tendências" }).click();
  await expect(page).toHaveURL(/\/tendencias$/);
  await expect(page.getByText("Como seus resultados mudaram em 5 coletas, de mar/25 a dez/26")).toBeVisible();
  const evo = page.getByRole("region", { name: "Evolução da nota de saúde" });
  await expect(evo.getByRole("img", { name: /^Nota geral de \d+ em mar\/25 para \d+ em dez\/26\.$/ })).toBeVisible();
  await expect(evo.getByRole("group", { name: "Séries do gráfico" }).getByRole("button")).toHaveCount(4);
  const since = page.getByRole("region", { name: "Desde a última coleta" });
  await expect(since.getByText(/→ 12 dez 2026 · \d+ analitos comparados/)).toBeVisible();
  const signals = page.getByRole("region", { name: "Atenção à direção" });
  await expect(signals.getByRole("link", { name: /LDL colesterol.*Subindo há 5 coletas/ })).toBeVisible();
  await axeOk(page);
  // Teclado: o filtro e o link do analito.
  const changed = page.getByRole("region", { name: "O que mudou" });
  await changed.getByRole("button", { name: "Pioraram" }).focus();
  await page.keyboard.press("Enter");
  await expect(changed.getByRole("button", { name: "Pioraram" })).toHaveAttribute("aria-pressed", "true");
  await signals.getByRole("link", { name: /LDL colesterol/ }).click();
  await expect(page).toHaveURL(/\/exames\/analito\/ldl$/);
});

test("Tendências sem coletas: convite para enviar", async ({ page }) => {
  const email = await createVerifiedAccount("tendencias-vazio");
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/tendencias");
  await expect(page.getByRole("heading", { name: "Seus exames aparecem aqui" })).toBeVisible();
  await axeOk(page);
});

test("@celular Tendências pela aba, sem rolagem lateral", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("tendencias-celular");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("tendências com as 5 coletas", async () =>
    (await getJson(token, "/v1/scores")).history?.length === 5 ? true : null,
  );
  await login(page, email);
  await skipMfaInvite(page);
  const tabs = page.getByRole("navigation", { name: "Abas" });
  await tabs.getByRole("link", { name: "Tendências", exact: true }).click();
  await expect(tabs.getByRole("link", { name: "Tendências", exact: true })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("region", { name: "Atenção à direção" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Voltar" })).toHaveCount(0);
  const wide = await page.evaluate(() => {
    const limit = document.documentElement.clientWidth;
    return [...document.querySelectorAll<HTMLElement>("body *")]
      .filter((el) => el.getBoundingClientRect().right > limit + 1 && !el.parentElement?.closest(".overflow-x-auto"))
      .slice(0, 5)
      .map((el) => `${el.tagName.toLowerCase()}.${el.className.toString().slice(0, 60)}`);
  });
  expect(wide).toEqual([]);
  await axeOk(page);
});

test("comparar datas só com teclado e comparar analitos com a série", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("comparar");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("tendências com as 5 coletas", async () =>
    (await getJson(token, "/v1/scores")).history?.length === 5 ? true : null,
  );
  const dates: string[] = (await getJson(token, "/v1/compare")).dates;
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/tendencias");

  // Comparar datas: abre pelo teclado, escolhe a primeira coleta em "De" e compara.
  const open = page.getByRole("button", { name: "Comparar datas" }).first();
  await open.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Comparar datas" });
  await expect(dialog).toBeVisible();
  const first = dialog.getByRole("group", { name: "De" }).getByRole("radio").first();
  await first.focus();
  await page.keyboard.press("Space");
  await expect(first).toBeChecked();
  await expect(dialog.getByText(/ · \d+ exames nas duas datas$/)).toBeVisible();
  await axeOk(page);
  await dialog.getByRole("button", { name: "Comparar" }).focus();
  await page.keyboard.press("Enter");
  await expect(dialog).toBeHidden();
  const since = page.getByRole("region", { name: "Entre as datas escolhidas" });
  await expect(since).toBeVisible();
  const [y, m, d] = dates[0].split("-").map(Number);
  const months = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
  await expect(since.getByText(new RegExp(`^${d} ${months[m - 1]} ${y} → `))).toBeVisible();
  await since.getByRole("button", { name: "Voltar às duas últimas coletas" }).click();
  await expect(page.getByRole("region", { name: "Desde a última coleta" })).toBeVisible();

  // Comparar analitos: começa pelo sinal mais importante (na série, o potássio crítico e subindo) e os da mesma
  // categoria e unidade; outra unidade explica e não desenha.
  const box = page.getByRole("region", { name: "Comparar analitos" });
  const chosen = box.getByRole("list", { name: "Analitos escolhidos" });
  await expect(chosen.getByRole("listitem").first()).toHaveText("Potássio");
  await expect(chosen.getByRole("listitem")).toHaveCount(1); // o sódio, na mesma unidade, tem outra escala
  await expect(box.getByRole("img", { name: /em mmol\/L, de mar\/25 a dez\/26\.$/ })).toBeVisible();
  await box.getByRole("combobox", { name: "Adicionar analito" }).selectOption({ label: "LDL colesterol (mg/dL)" });
  await expect(box.getByText(/Em unidades diferentes, as linhas não se comparam/)).toBeVisible();
  await expect(box.getByRole("img")).toHaveCount(0);
  await box.getByRole("button", { name: "Tirar LDL colesterol" }).click();
  await expect(box.getByRole("img")).toBeVisible();
  await axeOk(page);
});

test("@celular comparar datas pela tela de Tendências", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("comparar-celular");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("tendências com as 5 coletas", async () =>
    (await getJson(token, "/v1/scores")).history?.length === 5 ? true : null,
  );
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/tendencias");
  await page.getByRole("region", { name: "Desde a última coleta" }).getByRole("button", { name: "Comparar datas" }).click();
  const dialog = page.getByRole("dialog", { name: "Comparar datas" });
  await dialog.getByRole("group", { name: "De" }).getByText("mar/25").click();
  await dialog.getByRole("button", { name: "Comparar" }).click();
  await expect(page.getByRole("region", { name: "Entre as datas escolhidas" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Comparar analitos" }).getByRole("img")).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await axeOk(page);
});

test("busca só com teclado: do Resumo ao analito e a um laudo", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("busca");
  const token = await apiToken(email);
  await loadSeries(token);
  await login(page, email);
  await skipMfaInvite(page);
  const input = page.getByRole("combobox", { name: "Buscar exame ou resultado" });
  await input.focus();
  await page.keyboard.type("ldl");
  const list = page.getByRole("listbox", { name: "Sugestões da busca" });
  await expect(list.getByRole("group", { name: "EXAMES" }).getByRole("option").first()).toContainText("LDL colesterol");
  await expect(page.getByText(/setas para escolher · Enter para abrir · Esc para fechar/)).toBeVisible();
  await axeOk(page);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/exames\/analito\/ldl$/);

  // Laudo pela data da coleta.
  await input.focus();
  await page.keyboard.type("dez 2026");
  await expect(list.getByRole("group", { name: "LAUDOS" }).getByRole("option")).toHaveCount(1);
  await page.keyboard.press("ArrowDown"); // sem exames com esse texto, o laudo já é o primeiro; a seta mantém nele
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/exames\/[0-9a-f-]{36}$/);

  // Esc fecha; nada encontrado avisa.
  await input.focus();
  await page.keyboard.type("xyzw");
  await expect(page.getByText("Nada encontrado para “xyzw” nos seus exames.")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(input).toHaveAttribute("aria-expanded", "false");
});

test("@celular busca pelo botão do topo", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("busca-celular");
  const token = await apiToken(email);
  await loadSeries(token);
  await login(page, email);
  await skipMfaInvite(page);
  const searchButton = page.getByRole("button", { name: "Buscar" });
  await searchButton.click();
  const dialog = page.getByRole("dialog", { name: "Buscar" });
  // Esc fecha o painel e o foco volta ao botão.
  await expect(dialog.getByRole("combobox")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(searchButton).toBeFocused();
  await searchButton.click();
  const input = dialog.getByRole("combobox", { name: "Buscar exame ou resultado" });
  await expect(input).toBeFocused();
  await input.fill("glicemia");
  await expect(dialog.getByRole("option", { name: /Glicose em jejum/ })).toBeVisible();
  await axeOk(page);
  await dialog.getByRole("option", { name: /Glicose em jejum/ }).click();
  await expect(page).toHaveURL(/\/exames\/analito\/glicose/);
  await expect(dialog).toHaveCount(0);
});

test("filtros em Exames ficam na URL: laboratório, período, fora da faixa e voltar", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("filtros");
  const token = await apiToken(email);
  await loadSeries(token);
  const labs = [...new Set((await getJson(token, "/v1/exams")).exams.map((e: { lab_name: string }) => e.lab_name))] as string[];
  expect(labs.length).toBe(2);
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/exames");
  const list = page.getByRole("list", { name: "Laudos lidos" });
  await expect(list.getByRole("listitem")).toHaveCount(5);
  const filters = page.getByRole("group", { name: "Filtros" });
  await filters.getByRole("combobox", { name: "Laboratório" }).selectOption(labs[0]);
  await expect(page).toHaveURL(new RegExp(`/exames\\?laboratorio=${encodeURIComponent(labs[0]).replace(/%20/g, "\\+")}$`));
  await expect(page.getByText(/· 1 filtro$/)).toBeVisible();
  const byLab = await list.getByRole("listitem").count();
  expect(byLab).toBeGreaterThan(0);
  expect(byLab).toBeLessThan(5);
  await axeOk(page);
  // Recarregar mantém o filtro; abrir um laudo e voltar também; "Limpar filtros" volta a tudo.
  await page.reload();
  await expect(list.getByRole("listitem")).toHaveCount(byLab);
  await list.getByRole("link").first().click();
  await expect(page).toHaveURL(/\/exames\/[0-9a-f-]{36}/);
  await page.goBack();
  await expect(page.getByText(/· 1 filtro$/)).toBeVisible();
  await expect(list.getByRole("listitem")).toHaveCount(byLab);
  await page.getByRole("button", { name: "Limpar filtros" }).click();
  await expect(page).toHaveURL(/\/exames$/);
  await expect(list.getByRole("listitem")).toHaveCount(5);
  // Fora da faixa usa o estado de cada resultado, que o worker calcula depois da leitura.
  await until("análise das 5 coletas", async () => ((await getJson(token, "/v1/scores")).history?.length === 5 ? true : null));
  await page.goto("/exames?fora=1");
  await expect(page.getByRole("button", { name: "Fora da faixa" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText(/· 1 filtro$/)).toBeVisible();
  // O período conta a partir de hoje: aqui só o estado do botão e a URL, sem contar laudos (a série tem datas fixas).
  await page.getByRole("group", { name: "Período" }).getByRole("button", { name: "6 meses" }).click();
  await expect(page).toHaveURL(/\/exames\?periodo=6m&fora=1$/);
  await expect(page.getByRole("group", { name: "Período" }).getByRole("button", { name: "6 meses" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("relatório para a consulta: do Resumo à folha A4, sem a moldura na impressão", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("relatorio");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("análise das 5 coletas", async () => ((await getJson(token, "/v1/scores")).history?.length === 5 ? true : null));
  await login(page, email);
  await skipMfaInvite(page);
  await page.getByRole("link", { name: /Relatório para a consulta/ }).click();
  await expect(page).toHaveURL(/\/relatorio$/);
  const sheet = page.getByRole("article", { name: "Relatório de exames" });
  await expect(sheet.getByText("Marina Alves")).toBeVisible();
  await expect(sheet.getByText(/^Período: mar\/25 a dez\/26 · gerado em /)).toBeVisible();
  await expect(
    sheet.getByRole("table", { name: "Resultados fora da faixa ou perto do limite" }).getByRole("rowheader").first(),
  ).toHaveText("Potássio");
  await expect(sheet.getByText(/subindo há 5 coletas/).first()).toBeVisible();
  // As linhas conferem com a API: mesmos exames fora da faixa, na mesma quantidade, e todos os outros na página 2.
  const latest = (await getJson(token, "/v1/dashboard")).latest_exam as {
    results: { analyte: { name: string }; status: string | null }[];
  };
  const flagged = latest.results.filter((r) => r.status && r.status !== "normal").map((r) => r.analyte.name);
  const flaggedTable = sheet.getByRole("table", { name: "Resultados fora da faixa ou perto do limite" });
  expect((await flaggedTable.getByRole("rowheader").allTextContents()).sort()).toEqual([...flagged].sort());
  await expect(sheet.getByRole("table", { name: "Demais resultados da última coleta" }).getByRole("rowheader")).toHaveCount(
    latest.results.length - flagged.length,
  );
  await axeOk(page);

  // Impressão: só a folha.
  await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("navigation", { name: "Menu principal" })).toBeHidden();
  await expect(page.getByRole("button", { name: "Imprimir ou salvar em PDF" })).toBeHidden();
  await expect(sheet).toBeVisible();
  const pdf = await page.pdf({ format: "A4", preferCSSPageSize: true });
  const pages = (pdf.toString("latin1").match(/\/Type\s*\/Page[^s]/g) ?? []).length;
  expect(pages).toBeGreaterThanOrEqual(1);
  expect(pages).toBeLessThanOrEqual(3);
  await test.info().attach("relatorio.pdf", { body: pdf, contentType: "application/pdf" });
});

test("só com teclado: pular para o conteúdo, Resumo → Tendências → Comparar datas → analito", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("teclado");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("análise das 5 coletas", async () => ((await getJson(token, "/v1/scores")).history?.length === 5 ? true : null));
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/");
  await expect(page.getByRole("region", { name: "Pontuação geral" })).toBeVisible();

  // O primeiro Tab mostra "Pular para o conteúdo"; Enter leva ao conteúdo, depois do menu e da busca.
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Pular para o conteúdo" });
  await expect(skip).toBeFocused();
  await expect(skip).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#conteudo$/);
  await page.keyboard.press("Tab");
  const inMain = await page.evaluate(() => !!document.activeElement?.closest("main"));
  expect(inMain).toBe(true);

  // Menu → Tendências pelo teclado.
  const menu = page.getByRole("navigation", { name: "Menu principal" });
  await menu.getByRole("link", { name: "Resumo" }).focus();
  for (let i = 0; i < 6; i++) {
    if (await menu.getByRole("link", { name: "Tendências" }).evaluate((el) => el === document.activeElement)) break;
    await page.keyboard.press("Tab");
  }
  await expect(menu.getByRole("link", { name: "Tendências" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/tendencias$/);

  // Comparar datas: abre, Esc fecha e o foco volta ao botão; abre de novo e compara.
  const open = page.getByRole("button", { name: "Comparar datas" }).first();
  await open.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Comparar datas" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(open).toBeFocused();
  await page.keyboard.press("Enter");
  await dialog.getByRole("button", { name: "Comparar" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("region", { name: "Entre as datas escolhidas" })).toBeVisible();

  // Atenção à direção → analito.
  const signal = page.getByRole("region", { name: "Atenção à direção" }).getByRole("link").first();
  await signal.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/exames\/analito\/[a-z0-9-]+$/);
  await axeOk(page);
});

test("@celular relatório e Exames com filtros: axe e sem rolagem lateral", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("axe-celular");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("análise das 5 coletas", async () => ((await getJson(token, "/v1/scores")).history?.length === 5 ? true : null));
  await login(page, email);
  await skipMfaInvite(page);
  for (const [path, ready] of [
    ["/relatorio", () => page.getByRole("article", { name: "Relatório de exames" })],
    ["/exames?fora=1", () => page.getByRole("list", { name: "Laudos lidos" })],
  ] as const) {
    await page.goto(path);
    await expect(ready()).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, `rolagem lateral em ${path}`).toBeLessThanOrEqual(0);
    await axeOk(page);
  }
});
