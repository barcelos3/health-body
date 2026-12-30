import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE } from "@/components/auth/test-fixtures";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/relatorio",
}));

import { rangeText, REPORT_FOOTER, REPORT_WARNING, ReportPage, signalSentence } from "./report-page";
import type { AnalyteTrend, DashboardResult } from "@/lib/api/analysis";
import { resetSessionForTests, setSession } from "@/lib/api/session";

/* Fase 5, PR 11 (D1): relatório para a consulta (Penpot: Relatório / A4). */

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" },
  });

const ME = {
  id: "00000000-0000-4000-8000-000000000001",
  email: EMAIL_FIXTURE,
  display_name: "Marina Alves",
  email_verified: true,
  email_verified_at: "2026-12-12T14:03:00Z",
  mfa_enabled: true,
  mfa_enabled_at: "2026-12-12T14:03:00Z",
  mfa_recovery_codes_left: 10,
  password_changed_at: "2026-09-20T10:00:00Z",
};

const ref = (slug: string, name: string, unit: string, decimals = 0) => ({
  slug,
  name,
  category: "lipidios",
  canonical_unit: unit,
  decimals,
  critical_low: null,
  critical_high: null,
});
const K = ref("potassio", "Potássio", "mmol/L", 1);
const LDL = ref("ldl", "LDL colesterol", "mg/dL");
const HB = ref("hemoglobina", "Hemoglobina", "g/dL", 1);
const result = (
  analyte: typeof K,
  value: string,
  status: string | null,
  low: string | null,
  high: string | null,
  movement = "up",
) => ({
  observation_id: `o-${analyte.slug}`,
  analyte,
  value,
  value_qualifier: null,
  ref_low: low,
  ref_high: high,
  status,
  status_side: status && status !== "normal" ? "high" : null,
  direction: null,
  movement,
});

const DASHBOARD = {
  clinical_review: "pending",
  collections: 5,
  exams_ready: 5,
  reading: 0,
  reading_step: null,
  rules_version: 2,
  last_collected_at: "2026-12-12",
  featured: null,
  insights: { enabled: true, total: 1, items: [] },
  critical: [{ analyte: K, value: "6.8", value_qualifier: null, status_side: "high", collected_at: "2026-12-12" }],
  score: {
    label: "Bom",
    change: "4",
    previous_score: "75",
    current: {
      collected_at: "2026-12-12",
      score: "79.4",
      coverage: 2,
      total_categories: 9,
      top_observation_ids: [],
      categories: [
        { category: "lipidios", score: "64", analytes: 2, top_observation_ids: [], trend_adjust: null },
        { category: "hemograma", score: "91", analytes: 5, top_observation_ids: [], trend_adjust: null },
      ],
    },
  },
  latest_exam: {
    id: "e-1",
    collected_at: "2026-12-12",
    lab_name: "Laboratório Vida Clara",
    results: [
      result(HB, "13.8", "normal", "12", "16", "flat"),
      result(LDL, "140", "attention", null, "130"),
      result(K, "6.8", "critical", "3.5", "5.1"),
    ],
  },
};
const TRENDS = {
  clinical_review: "pending",
  rules_version: 2,
  trends: [
    { analyte: LDL, signal: true, streak: 5, streak_movement: "up", last_status: "attention" },
    { analyte: HB, signal: false, streak: 1, streak_movement: "flat", last_status: "normal" },
  ],
};
const INSIGHTS = {
  enabled: true,
  collections: 5,
  first_collected_at: "2025-03-10",
  last_collected_at: "2026-12-12",
  updated_at: "2026-12-29T10:00:00Z",
  refresh_available_at: null,
  critical: [],
  clinical_review: "pending",
  insights: [
    {
      id: "i-1",
      scope: "analyte",
      analyte: K,
      severity: "important",
      title: "Potássio subiu muito e ficou acima do limite",
      body: "O potássio aumentou de 4,2 para 6,8 mmol/L em 21 meses.",
      questions_for_doctor: [],
      evidence: [
        {
          observation_id: "a",
          exam_id: "e-0",
          analyte: K,
          collected_at: "2025-03-10",
          value: "4.2",
          value_qualifier: null,
          status: "normal",
          status_side: null,
        },
        {
          observation_id: "b",
          exam_id: "e-1",
          analyte: K,
          collected_at: "2026-12-12",
          value: "6.8",
          value_qualifier: null,
          status: "critical",
          status_side: "high",
        },
      ],
      stale: false,
      created_at: "2026-12-29T10:00:00Z",
    },
  ],
};

let routes: Record<string, () => Response>;

beforeEach(() => {
  resetSessionForTests();
  setSession("tok", 600);
  routes = {
    "/api/v1/me": () => json(200, ME),
    "/api/v1/dashboard": () => json(200, DASHBOARD),
    "/api/v1/trends": () => json(200, TRENDS),
    "/api/v1/insights": () => json(200, INSIGHTS),
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
      const route = routes[new URL(request.url).pathname];
      if (!route) throw new Error(`rota inesperada ${request.url}`);
      return route();
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Relatório", () => {
  it("folha com nome, período, aviso, nota, resultados por gravidade, sinais, insights e rodapé", async () => {
    render(<ReportPage />);
    const sheet = await screen.findByRole("article", { name: "Relatório de exames" });
    expect(within(sheet).getByText("Marina Alves")).toBeInTheDocument();
    expect(within(sheet).getByText(/^Período: mar\/25 a dez\/26 · gerado em /)).toBeInTheDocument();
    expect(within(sheet).getByText(REPORT_WARNING)).toBeInTheDocument();
    expect(
      within(sheet).getByText("Potássio em 6,8 mmol/L, muito acima da faixa. Procure atendimento médico."),
    ).toBeInTheDocument();
    expect(within(sheet).getByText("de 100 · Bom")).toBeInTheDocument();
    expect(within(sheet).getByText("Lipídios 64 · Hemograma 91")).toBeInTheDocument();
    const flagged = within(sheet).getByRole("table", { name: "Resultados fora da faixa ou perto do limite" });
    expect(
      within(flagged)
        .getAllByRole("rowheader")
        .map((r) => r.textContent),
    ).toEqual(["Potássio", "LDL colesterol"]);
    expect(within(flagged).getByText("3,5 a 5,1")).toBeInTheDocument();
    expect(within(sheet).getByText(/E mais 1 resultado normal ou sem faixa/)).toBeInTheDocument();
    const rest = within(sheet).getByRole("table", { name: "Demais resultados da última coleta" });
    expect(within(rest).getByText("Hemoglobina")).toBeInTheDocument();
    expect(within(sheet).getByText("LDL colesterol subindo há 5 coletas, perto do limite.")).toBeInTheDocument();
    expect(within(sheet).getByText("Potássio subiu muito e ficou acima do limite")).toBeInTheDocument();
    expect(
      within(sheet).getByText("Em que se baseia: Potássio 4,2 mmol/L (mar/25); Potássio 6,8 mmol/L (dez/26)"),
    ).toBeInTheDocument();
    expect(within(sheet).getByText(REPORT_FOOTER)).toBeInTheDocument();
  });

  it("imprimir chama o navegador; sem exames, nada para imprimir", async () => {
    const print = vi.fn();
    vi.stubGlobal("print", print);
    render(<ReportPage />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Imprimir ou salvar em PDF" }))[0]);
    expect(print).toHaveBeenCalled();
    cleanup();
    routes["/api/v1/dashboard"] = () => json(200, { ...DASHBOARD, collections: 0, latest_exam: null, score: null });
    render(<ReportPage />);
    expect(await screen.findByRole("heading", { name: "Ainda não há o que relatar" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Imprimir ou salvar em PDF" })).toBeNull();
  });

  it("textos", () => {
    const r = (low: string | null, high: string | null) =>
      ({ ref_low: low, ref_high: high, analyte: LDL }) as unknown as DashboardResult;
    expect(rangeText(r(null, "150"))).toBe("abaixo de 150");
    expect(rangeText(r("40", null))).toBe("acima de 40");
    expect(rangeText(r(null, null))).toBe("—");
    const t = (over: object) =>
      ({ analyte: LDL, streak: 3, streak_movement: "down", last_status: "abnormal", ...over }) as unknown as AnalyteTrend;
    expect(signalSentence(t({}))).toBe("LDL colesterol caindo há 3 coletas, fora da faixa.");
    expect(signalSentence(t({ last_status: "normal", streak_movement: "up" }))).toBe(
      "LDL colesterol subindo há 3 coletas, ainda dentro da faixa.",
    );
  });
});
