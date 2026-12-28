import { readFileSync } from "node:fs";
import { join } from "node:path";

import AxeBuilder from "@axe-core/playwright";
import type { Page, Route } from "@playwright/test";

import { expect, test } from "./helpers";

/* Revisão assistida (Fase 3, PR 10) no build de produção, com a CSP estrita: o pdf.js de verdade desenha um laudo
   sintético e a linha do valor fica destacada. Os dados do exame vêm de rotas simuladas (a leitura por IA ponta a
   ponta entra no PR 12); o PDF é o da pasta de laudos sintéticos, e as caixas são as do próprio PDF. A vigilância de
   `helpers.ts` derruba o teste em qualquer violação de CSP ou erro de JavaScript. */

// Os e2e rodam a partir de apps/web (playwright.config.ts).
const PDF = readFileSync(join(process.cwd(), "../../tests/fixtures/pdfs/vida-clara-tabela-2026-12-12.pdf"));

const ME = {
  id: "00000000-0000-4000-8000-000000000001",
  email: "revisao@example.com",
  display_name: "Pessoa de Teste",
  email_verified: true,
  email_verified_at: "2026-12-12T14:03:00Z",
  mfa_enabled: false,
  mfa_enabled_at: null,
  mfa_recovery_codes_left: 0,
  password_changed_at: "2026-09-20T10:00:00Z",
};

const obs = (id: string, slug: string | null, name: string, value: string, unit: string, ref: string, top: number, reasons: string[]) => ({
  id,
  analyte_slug: slug,
  analyte_name: slug ? name : null,
  category: slug ? "hemograma" : null,
  canonical_unit: unit,
  name_text: name,
  value_text: value,
  value_num: value.replace(".", "").replace(",", "."),
  value_qualifier: null,
  unit,
  unit_canonical_value: value,
  reference_text: ref,
  ref_low: null,
  ref_high: null,
  ref_source: "lab",
  flag: null,
  confidence: reasons.includes("low_confidence") ? "0.62" : "0.97",
  source_page: 1,
  source_bbox: { x0: 56.7, top, x1: 466.1, bottom: top + 9 },
  review_reasons: reasons,
  corrected_at: null,
  confirmed_at: null,
});

const OBSERVATIONS = [
  obs("o1", "rdw", "RDW", "13,4", "%", "11,5 a 14,5", 205.5, []),
  obs("o2", "neutrofilos", "Neutrófilos", "7.439", "/µL", "1.800 a 7.500", 222.5, ["low_confidence"]),
  obs("o3", null, "Hemácias", "4,11", "milhões/µL", "4,00 a 5,20", 256.5, ["unmatched"]),
];

async function mockApi(page: Page, saved: { confirmed: boolean }) {
  await page.route("**/api/v1/**", async (route: Route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (path.endsWith("/auth/refresh")) return json({ access_token: "t", token_type: "bearer", expires_in: 600 });
    if (path.endsWith("/v1/me")) return json(ME);
    if (path.endsWith("/v1/analytes"))
      return json({
        analytes: [{ slug: "hemacias", name: "Hemácias", category: "hemograma", canonical_unit: "milhões/µL", units: ["milhões/µL"], percent_of: null }],
      });
    if (path.endsWith("/v1/exams/e1"))
      return json({
        id: "e1",
        document_id: "d1",
        lab_name: "Laboratório Vida Clara",
        collected_at: "2026-12-12",
        status: "review",
        review_reasons: [],
        results: 3,
        to_review: 2,
        created_at: "2026-12-14T10:00:00Z",
        confirmed_at: null,
        observations: OBSERVATIONS,
      });
    if (path.endsWith("/v1/documents/d1")) return json({ id: "d1", filename: "vida-clara-tabela-2026-12-12.pdf", status: "review" });
    if (path.endsWith("/documents/d1/link")) return json({ url: "/api/v1/documents/d1/content?t=uso-unico", expires_in: 60 });
    if (path.endsWith("/documents/d1/content")) return route.fulfill({ status: 200, contentType: "application/pdf", body: PDF });
    if (request.method() === "PATCH" && path.endsWith("/observations/o3"))
      return json({ ...OBSERVATIONS[2], ...request.postDataJSON(), analyte_name: "Hemácias", review_reasons: [] });
    if (path.endsWith("/exams/e1/confirm")) {
      saved.confirmed = true;
      return json({ exam: {}, confirmed: 3, skipped: 0 });
    }
    return json({ title: "não simulado", status: 404 }, 404);
  });
}

/** Quantos pixels não brancos (texto e linhas) o canvas tem: zero quer dizer que o pdf.js não desenhou nada. */
const inkOf = (page: Page) =>
  page.evaluate(() => {
    const canvas = [...document.querySelectorAll("canvas")].find((c) => c.width > 0 && c.getBoundingClientRect().width > 0);
    if (!canvas) return 0;
    const data = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height).data;
    let dark = 0;
    for (let i = 0; i < data.length; i += 4) if (data[i + 3] > 0 && data[i] < 200 && data[i + 1] < 200 && data[i + 2] < 200) dark++;
    return dark;
  });

test("revisão: o pdf.js desenha o laudo com a linha destacada, sem violar a CSP, e salvar confirma", async ({ page }) => {
  const saved = { confirmed: false };
  await mockApi(page, saved);
  await page.goto("/exames/e1/revisar");
  await expect(page.getByRole("heading", { name: "2 valores para revisar" })).toBeVisible();
  await expect(page.getByRole("img", { name: /linha de Neutrófilos destacada/ })).toBeVisible();
  await expect.poll(() => inkOf(page), { timeout: 15_000 }).toBeGreaterThan(500);

  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  const serious = result.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id} (${v.nodes.length}) ${v.help}`)).toEqual([]);

  // Teclado: o foco começa no valor; Enter confere; o próximo pede o exame.
  await expect(page.getByLabel("Valor", { exact: true })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("progressbar", { name: "Valores conferidos" })).toHaveAttribute("aria-valuenow", "1");
  await page.getByLabel("Qual exame é este?").selectOption("hemacias");
  await page.getByRole("button", { name: /^Confirmar 4,11/ }).click();
  await expect(page.getByRole("progressbar", { name: "Valores conferidos" })).toHaveAttribute("aria-valuenow", "2");
  await page.getByRole("button", { name: "Salvar revisão" }).first().click();
  await expect(page).toHaveURL(/\/exames\/e1$/);
  expect(saved.confirmed).toBe(true);
});

test("@celular revisão: trecho do laudo legível, sem rolagem lateral", async ({ page }) => {
  await mockApi(page, { confirmed: false });
  await page.goto("/exames/e1/revisar");
  await expect(page.getByText(/Trecho do laudo · página 1/).first()).toBeVisible();
  await expect.poll(() => inkOf(page), { timeout: 15_000 }).toBeGreaterThan(200);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
});
