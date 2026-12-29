import { readFileSync } from "node:fs";
import { join } from "node:path";

import AxeBuilder from "@axe-core/playwright";

import { API_URL, WEB_URL } from "../playwright.config";
import consent from "../src/content/consent.json";
import { apiToken, createVerifiedAccount, expect, login, skipMfaInvite, test, uploadViaApi } from "./helpers";

/* e2e da Fase 4 (PRs 8 e 9): a série sintética de 5 coletas da mesma pessoa passa pela pipeline inteira (antivírus, leitura
   com o provedor falso, que responde pelas colunas do texto porque não há gravação para estes laudos, normalização e a
   análise no worker) e chega às telas: estado de cada resultado, aviso de valor crítico e a página do analito. E o
   consentimento dos insights, ligado e desligado em Privacidade. */

const SERIES = join(process.cwd(), "../../tests/fixtures/series");
const summary = JSON.parse(readFileSync(join(SERIES, "series.json"), "utf-8"));
const HEADERS = { "content-type": "application/json", "x-requested-with": "health-body", origin: WEB_URL };
const as = (token: string) => ({ ...HEADERS, authorization: `Bearer ${token}` });

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- respostas da API lidas só para conferir campos
async function getJson(token: string, path: string): Promise<Record<string, any>> {
  return (await fetch(`${API_URL}${path}`, { headers: as(token) })).json();
}

async function until<T>(what: string, fn: () => Promise<T | null>, timeoutMs = 120_000): Promise<T> {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    const value = await fn();
    if (value !== null) return value;
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`não aconteceu: ${what}`);
}

/** Envia a série, espera cada leitura terminar e confirma o que ficou em revisão, como a pessoa faria. */
async function loadSeries(token: string): Promise<string[]> {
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

test("série de 5 coletas: análise no worker, página do analito e aviso de valor crítico", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("serie");
  const token = await apiToken(email);
  const exams = await loadSeries(token);

  // A análise roda no worker depois da última confirmação (com o atraso que junta mudanças seguidas).
  const ldl = await until("tendência do LDL com as 5 coletas", async () => {
    const s = await getJson(token, "/v1/analytes/ldl/series");
    return s.trend?.count === 5 ? s : null;
  });
  expect(ldl.points.map((p: { value: string }) => Number(p.value))).toEqual(summary.analytes["LDL colesterol"].values);
  expect(ldl.trend).toMatchObject({ direction: "worsening", streak: 5, signal: true, lab_changed: true });
  const scores = await getJson(token, "/v1/scores");
  expect(scores.history).toHaveLength(5);
  expect(scores.current.coverage).toBe(8);
  expect(Number(scores.current.score)).toBeLessThan(Number(scores.history[0].score));

  await login(page, email);
  await skipMfaInvite(page);
  await page.goto(`/exames/${exams.at(-1)}`);
  await expect(page.getByText(/Potássio em 6,8 mmol\/L, muito acima da faixa\. Procure atendimento médico\./)).toBeVisible();
  const lipids = page.getByRole("list", { name: "Lipídios" });
  await expect(lipids.getByRole("link", { name: "LDL colesterol" })).toBeVisible();
  await expect(lipids.getByText("Atenção").first()).toBeVisible();
  const axeExam = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axeExam.violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);

  await lipids.getByRole("link", { name: "LDL colesterol" }).click();
  await expect(page).toHaveURL(/\/exames\/analito\/ldl$/);
  await expect(page.getByText("Faixa desejável: abaixo de 130 mg/dL")).toBeVisible();
  const chart = page.getByRole("img", { name: /^LDL colesterol: 140 mg\/dL em 12 dez 2026, \+22 mg\/dL desde mar\/25\.$/ });
  await expect(chart).toBeVisible();
  await expect(chart.locator("circle")).toHaveCount(5);
  await expect(page.getByText(/Subindo há 5 coletas seguidas/)).toBeVisible();
  await expect(page.getByRole("table").getByRole("row")).toHaveCount(6);
  await expect(page.getByText("5 coletas · 2 laboratórios")).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
});

test("@celular página do analito com gráfico e histórico, sem rolagem lateral", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("analito-celular");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("tendência do LDL", async () =>
    (await getJson(token, "/v1/analytes/ldl/series")).trend?.count === 5 ? true : null,
  );
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/exames/analito/ldl");
  await expect(page.getByRole("img", { name: /^LDL colesterol: 140 mg\/dL/ })).toBeVisible();
  await expect(page.getByRole("table")).toBeVisible();
  // Quem passa da largura da tela (vazio quando não há rolagem lateral), para o erro dizer onde está o problema.
  const wide = await page.evaluate(() => {
    const limit = document.documentElement.clientWidth;
    return [...document.querySelectorAll<HTMLElement>("body *")]
      .filter((el) => el.getBoundingClientRect().right > limit + 1 && !el.parentElement?.closest(".overflow-x-auto"))
      .slice(0, 5)
      .map((el) => `${el.tagName.toLowerCase()}.${el.className.toString().slice(0, 60)}`);
  });
  expect(wide).toEqual([]);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("insights em Privacidade: ligar passa pelo termo, desligar avisa que apaga os escritos", async ({ page }) => {
  const email = await createVerifiedAccount("insights-consentimento");
  const token = await apiToken(email);
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/perfil/privacidade");
  const row = page.getByRole("listitem").filter({ hasText: "Insights da IA" });
  await row.getByRole("button", { name: "Aceitar" }).click();
  const dialog = page.getByRole("dialog", { name: "Ligar os insights da IA?" });
  await expect(dialog).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
  await dialog.getByRole("button", { name: "Ligar insights" }).click();
  await expect(page.getByText("Consentimento de insights da IA aceito.")).toBeVisible();
  const state = async (kind = "ai_insights") =>
    // eslint-disable-next-line @typescript-eslint/no-explicit-any -- só o campo conferido
    (await getJson(token, "/v1/me/consents")).consents.find((c: any) => c.type === kind);
  expect(await state()).toMatchObject({ active: true, version: consent.ai_insights.version });
  expect(await state("ai_processing")).toMatchObject({ active: false }); // consentimentos separados (D2)
  await row.getByRole("button", { name: "Revogar" }).click();
  const revoke = page.getByRole("dialog", { name: "Revogar o consentimento de insights da IA?" });
  await expect(revoke.getByText(/insights já escritos são apagados/)).toBeVisible();
  await revoke.getByRole("button", { name: "Desligar e apagar insights" }).click();
  await expect(page.getByText("Consentimento de insights da IA revogado.")).toBeVisible();
  expect(await state()).toMatchObject({ active: false });
});

test("insights: ligar na tela, a IA escreve pelo resumo e o analito mostra o seu", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("insights-tela");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("tendência do LDL", async () =>
    (await getJson(token, "/v1/analytes/ldl/series")).trend?.count === 5 ? true : null,
  );
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/insights");
  await expect(page.getByRole("heading", { name: "Os insights estão desligados" })).toBeVisible();
  await page.getByRole("button", { name: "Ligar insights" }).click();
  await page.getByRole("dialog", { name: "Ligar os insights da IA?" }).getByRole("button", { name: "Ligar insights" }).click();
  // No dia da gravação (29/12/2026), o resumo bate com a resposta real gravada do gpt-4.1 (5 insights); em outro mês,
  // o provedor falso dos e2e escreve um por analito com sequência longa (3). A tela mostra o que a API devolve.
  await expect(page.getByRole("article").first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Potássio em 6,8 mmol/L, muito acima da faixa. Procure atendimento médico.")).toBeVisible();
  await expect(page.getByText(/Com base em 5 coletas, de mar\/25 a dez\/26/)).toBeVisible();
  await expect(page.getByText(/Informação educativa. Não substitui avaliação médica./)).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(axe.violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
  const runs = await getJson(token, "/v1/insights");
  expect(runs.enabled && runs.updated_at && [3, 5].includes(runs.insights.length)).toBeTruthy();
  await expect(page.getByRole("article")).toHaveCount(runs.insights.length);
  // Atualizar logo depois: o intervalo de 10 minutos desliga o botão.
  await expect(page.getByRole("button", { name: "Atualizar", exact: true })).toBeDisabled();

  const slug = runs.insights[0].analyte.slug;
  await page.goto(`/exames/analito/${slug}`);
  const section = page.getByRole("region", { name: "O que a IA notou" });
  await expect(section.getByRole("article").first()).toBeVisible();
  await expect(section.getByRole("link", { name: "Ver todos os insights" })).toHaveAttribute("href", "/insights");
});

test("@celular insights sem rolagem lateral", async ({ page }) => {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("insights-celular");
  const token = await apiToken(email);
  await loadSeries(token);
  await fetch(`${API_URL}/v1/me/consents`, {
    method: "POST",
    headers: as(token),
    body: JSON.stringify({ type: "ai_insights", version: consent.ai_insights.version }),
  });
  await until("insights escritos", async () => ((await getJson(token, "/v1/insights")).insights?.length ? true : null));
  await login(page, email);
  await skipMfaInvite(page);
  await page.goto("/insights");
  await expect(page.getByRole("article").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Atualizar insights" })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
