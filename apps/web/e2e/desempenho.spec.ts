import type { CDPSession, Page } from "@playwright/test";

import { apiToken, createVerifiedAccount, expect, login, skipMfaInvite, test } from "./helpers";
import { getJson, loadSeries, until } from "./series";

/* Orçamento de desempenho da Fase 5 (D9): LCP abaixo de 2,5 s e CLS abaixo de 0,1 no Resumo, em Tendências e na página
   do analito, com a série sintética de 5 coletas, no build de produção. Rede "4G lenta" como a do Lighthouse (150 ms de
   ida e volta, 1,6 Mbit/s para baixo, 750 kbit/s para cima) e CPU 4 vezes mais lenta, pelo protocolo do Chrome. A página
   abre do zero (navegação completa), com a sessão recuperada pelo cookie, como quem volta ao app. */

const LCP_BUDGET_MS = 2_500;
const CLS_BUDGET = 0.1;

async function throttle(page: Page): Promise<CDPSession> {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Network.enable");
  await cdp.send("Network.emulateNetworkConditions", {
    offline: false,
    latency: 150,
    downloadThroughput: (1.6 * 1024 * 1024) / 8,
    uploadThroughput: (750 * 1024) / 8,
  });
  await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });
  return cdp;
}

type Result = { lcp: number; cls: number; element: string; content: number };

/** Abre a rota, espera o conteúdo e devolve o LCP e o CLS do navegador e quando o conteúdo ficou pronto (ms desde o
 *  início da navegação). O LCP costuma ser o título: os gráficos em SVG não contam como candidatos. */
async function measure(page: Page, path: string, ready: () => Promise<void>): Promise<Result> {
  await page.addInitScript(() => {
    const w = window as unknown as { __lcp: { t: number; el: string }; __cls: number };
    w.__lcp = { t: 0, el: "" };
    w.__cls = 0;
    new PerformanceObserver((list) => {
      for (const e of list.getEntries() as (PerformanceEntry & { element?: Element })[]) {
        w.__lcp = {
          t: e.startTime,
          el: e.element ? `${e.element.tagName.toLowerCase()}.${String(e.element.className).slice(0, 40)}` : "",
        };
      }
    }).observe({ type: "largest-contentful-paint", buffered: true });
    new PerformanceObserver((list) => {
      for (const e of list.getEntries() as (PerformanceEntry & { value: number; hadRecentInput: boolean })[]) {
        if (!e.hadRecentInput) w.__cls += e.value;
      }
    }).observe({ type: "layout-shift", buffered: true });
  });
  await page.goto(path);
  await ready();
  const content = Math.round(await page.evaluate(() => performance.now()));
  await page.waitForTimeout(1_500); // o navegador entrega o último candidato a LCP e as mudanças de layout
  const r = await page.evaluate(() => {
    const w = window as unknown as { __lcp: { t: number; el: string }; __cls: number };
    return { lcp: Math.round(w.__lcp.t), cls: Number(w.__cls.toFixed(3)), element: w.__lcp.el };
  });
  return { ...r, content };
}

/** Conteúdo pronto (a última seção da tela visível): acompanha, sem orçamento rígido; acima de 5 s avisa no relatório. */
const CONTENT_WARN_MS = 5_000;

async function run(page: Page) {
  test.setTimeout(300_000);
  const email = await createVerifiedAccount("desempenho");
  const token = await apiToken(email);
  await loadSeries(token);
  await until("análise das 5 coletas", async () => ((await getJson(token, "/v1/scores")).history?.length === 5 ? true : null));
  await login(page, email);
  await skipMfaInvite(page);

  await throttle(page);
  const results: Record<string, Result> = {};
  results["/"] = await measure(page, "/", () => page.getByRole("region", { name: "Resultados mais recentes" }).waitFor());
  results["/tendencias"] = await measure(page, "/tendencias", () =>
    page.getByRole("region", { name: "Atenção à direção" }).waitFor(),
  );
  results["/exames/analito/ldl"] = await measure(page, "/exames/analito/ldl", () => page.getByRole("table").waitFor());
  await test.info().attach("desempenho.json", { body: JSON.stringify(results, null, 2), contentType: "application/json" });
  console.log(`desempenho ${test.info().project.name}: ${JSON.stringify(results)}`);
  for (const [path, r] of Object.entries(results)) {
    expect(r.lcp, `LCP de ${path} (${r.element})`).toBeGreaterThan(0);
    expect(r.lcp, `LCP de ${path} (${r.element})`).toBeLessThan(LCP_BUDGET_MS);
    expect(r.cls, `CLS de ${path}`).toBeLessThan(CLS_BUDGET);
    if (r.content > CONTENT_WARN_MS) test.info().annotations.push({ type: "lento", description: `${path}: ${r.content} ms` });
  }
}

test("LCP e CLS dentro do orçamento no Resumo, em Tendências e na página do analito", async ({ page }) => {
  await run(page);
});

test("@celular LCP e CLS dentro do orçamento no celular", async ({ page }) => {
  await run(page);
});
