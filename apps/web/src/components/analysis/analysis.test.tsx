import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE } from "@/components/auth/test-fixtures";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/exames",
}));

import { AnalytePage } from "./analyte-page";
import { ExamPage } from "@/components/exams/exam-page";
import { ExamsPage } from "@/components/exams/exams-page";
import type { AnalyteSeries, SeriesPoint } from "@/lib/api/analysis";
import type { Observation } from "@/lib/api/exams";
import { criticalMessage, statusView } from "@/lib/exams/labels";
import { formatMonthYear } from "@/lib/format";
import { resetSessionForTests, setSession } from "@/lib/api/session";

/* Fase 4, PR 8: estado de cada resultado, aviso de valor crítico e a página do analito (board Exame / LDL). */

type Route = () => Response;
let routes: Record<string, Route> = {};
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

const obs = (over: Partial<Observation> = {}): Observation => ({
  id: crypto.randomUUID(),
  analyte_slug: "ldl",
  analyte_name: "LDL colesterol",
  category: "lipidios",
  canonical_unit: "mg/dL",
  name_text: "LDL colesterol",
  value_text: "140",
  value_num: "140",
  value_qualifier: null,
  unit: "mg/dL",
  unit_canonical_value: "140",
  reference_text: "Desejável < 130",
  ref_low: null,
  ref_high: "130",
  ref_source: "lab",
  flag: null,
  confidence: "0.98",
  source_page: 1,
  source_bbox: null,
  review_reasons: [],
  corrected_at: null,
  confirmed_at: null,
  status: "attention",
  status_side: "high",
  status_reason: null,
  ...over,
});

const exam = (observations: Observation[], over: Record<string, unknown> = {}) => ({
  id: "e1",
  document_id: "d1",
  lab_name: "Laboratório Vida Clara",
  collected_at: "2026-12-12",
  status: "ready",
  review_reasons: [],
  results: observations.length,
  to_review: 0,
  critical: observations.filter((o) => o.status === "critical").length,
  created_at: "2026-12-14T10:00:00Z",
  confirmed_at: null,
  observations,
  ...over,
});

const point = (day: string, value: string, over: Partial<SeriesPoint> = {}): SeriesPoint => ({
  observation_id: `o-${day}`,
  exam_id: `e-${day}`,
  collected_at: day,
  value,
  value_qualifier: null,
  ref_low: null,
  ref_high: "130",
  ref_source: "lab",
  status: Number(value) > 130 ? "attention" : "normal",
  status_side: Number(value) > 130 ? "high" : null,
  lab_name: "Laboratório Vida Clara",
  ...over,
});

const LDL = {
  slug: "ldl",
  name: "LDL colesterol",
  category: "lipidios",
  canonical_unit: "mg/dL",
  decimals: 0,
  critical_low: null,
  critical_high: null,
};

const series = (points: SeriesPoint[], trend: AnalyteSeries["trend"] = null): AnalyteSeries => ({
  analyte: LDL,
  points,
  trend,
  rules_version: 1,
  clinical_review: "pending",
});

const TREND: NonNullable<AnalyteSeries["trend"]> = {
  count: 5,
  first_day: "2025-03-10",
  first_value: "118",
  last_day: "2026-12-12",
  last_value: "140",
  change: "22",
  change_pct: "18.64",
  previous_change: "5",
  slope_per_year: "12.5",
  movement: "up",
  direction: "worsening",
  approaching: "high",
  streak: 5,
  streak_movement: "up",
  signal: true,
  lab_changed: true,
};

const NO_INSIGHTS = {
  enabled: false,
  insights: [],
  collections: 0,
  first_collected_at: null,
  last_collected_at: null,
  updated_at: null,
  refresh_available_at: null,
  critical: [],
  clinical_review: "pending",
};

beforeEach(() => {
  routes = { "GET /api/v1/me": () => json(200, ME), "GET /api/v1/insights": () => json(200, NO_INSIGHTS) };
  resetSessionForTests();
  setSession("tok", 600);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
      const url = new URL(request.url);
      const route = routes[`${request.method} ${url.pathname}`];
      if (!route) throw new Error(`rota inesperada ${request.method} ${url.pathname}`);
      return route();
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("textos do estado", () => {
  it("selo e detalhe de cada estado, sem nunca chamar de normal o que não tem faixa", () => {
    expect(statusView(obs())).toEqual({ chip: "attention", detail: "Um pouco acima da faixa" });
    expect(statusView(obs({ unit_canonical_value: "125" }))).toEqual({ chip: "attention", detail: "Perto do limite e subindo" });
    expect(statusView(obs({ status: "abnormal", status_side: "low", ref_low: "30" }))).toEqual({
      chip: "abnormal",
      detail: "Abaixo da faixa",
    });
    expect(statusView(obs({ status: "critical" }))?.detail).toBe("Muito acima da faixa");
    expect(statusView(obs({ status: "normal", status_side: null }))).toEqual({ chip: "normal", detail: null });
    expect(statusView(obs({ status: null, status_side: null, analyte_slug: null }))).toEqual({
      chip: "no_range",
      detail: "Fora das análises",
    });
    expect(statusView(obs({ status: null, status_reason: "no_range" }))?.detail).toBe("Sem faixa de referência");
    expect(statusView(obs({ status: null, status_reason: "ambiguous_qualifier" }))?.detail).toBe("O valor com < ou > não decide");
    expect(statusView(obs({ status: null, status_side: null }))).toBeNull(); // ainda não analisado
  });

  it("aviso crítico fixo, com o valor como está no laudo", () => {
    expect(criticalMessage([obs()])).toBeNull();
    const k = obs({ status: "critical", analyte_name: "Potássio", value_num: "6.8", unit: "mmol/L" });
    expect(criticalMessage([k])).toBe("Potássio em 6,8 mmol/L, muito acima da faixa. Procure atendimento médico.");
    const na = obs({ status: "critical", status_side: "low", analyte_name: "Sódio" });
    const ca = obs({ status: "critical", analyte_name: "Cálcio" });
    expect(criticalMessage([k, na, ca])).toBe("Potássio, Sódio e Cálcio estão muito fora da faixa. Procure atendimento médico.");
    expect(formatMonthYear("2025-03-10")).toBe("mar/25");
  });
});

describe("exame analisado", () => {
  it("mostra o estado de cada resultado, o aviso crítico e leva à página do analito", async () => {
    routes["GET /api/v1/exams/e1"] = () =>
      json(
        200,
        exam([
          obs(),
          obs({ analyte_slug: "potassio", analyte_name: "Potássio", status: "critical", value_num: "6.8", unit: "mmol/L" }),
          obs({
            analyte_slug: null,
            analyte_name: null,
            category: null,
            name_text: "Observação",
            status: null,
            status_side: null,
          }),
        ]),
      );
    render(<ExamPage id="e1" />);
    expect(await screen.findByText("Potássio em 6,8 mmol/L, muito acima da faixa. Procure atendimento médico.")).toBeDefined();
    expect(screen.getByText("ESTADO")).toBeDefined();
    const rows = within(screen.getByRole("list", { name: "Lipídios" })).getAllByRole("listitem");
    expect(within(rows[0]).getByText("Atenção")).toBeDefined();
    expect(within(rows[0]).getByText("Um pouco acima da faixa")).toBeDefined();
    expect(within(rows[0]).getByRole("link", { name: "LDL colesterol" })).toHaveAttribute("href", "/exames/analito/ldl");
    const other = screen.getByRole("list", { name: "Não reconhecidos" });
    expect(within(other).getByText("Sem faixa")).toBeDefined();
    expect(within(other).getByText("Fora das análises")).toBeDefined();
    expect(within(other).queryByRole("link")).toBeNull();
    expect(screen.getByText(/regras fixas, ainda em revisão clínica/)).toBeDefined();
  });

  it("em revisão continua mostrando o que confirmar, sem estado nem aviso", async () => {
    routes["GET /api/v1/exams/e1"] = () =>
      json(200, exam([obs({ status: "critical", review_reasons: ["ocr"] })], { status: "review", to_review: 1 }));
    render(<ExamPage id="e1" />);
    expect(await screen.findByText("Confirmar")).toBeDefined();
    expect(screen.getByText("CONFERÊNCIA")).toBeDefined();
    expect(screen.queryByText(/Procure atendimento médico/)).toBeNull();
  });

  it("a lista de exames marca o exame com valor crítico", async () => {
    const summary: Record<string, unknown> = exam([obs({ status: "critical" })]);
    delete summary.observations;
    routes["GET /api/v1/exams"] = () => json(200, { exams: [summary, { ...summary, id: "e2", critical: 2 }], next_before: null });
    render(<ExamsPage />);
    expect(await screen.findByText("1 valor crítico")).toBeDefined();
    expect(screen.getByText("2 valores críticos")).toBeDefined();
  });
});

describe("página do analito", () => {
  const five = [
    point("2025-03-10", "118", { lab_name: "Diagnósticos Horizonte" }),
    point("2025-06-12", "124", { lab_name: "Diagnósticos Horizonte" }),
    point("2025-09-10", "129"),
    point("2026-03-15", "135"),
    point("2026-12-12", "140"),
  ];

  it("última coleta, gráfico, variação, sinal e histórico", async () => {
    routes["GET /api/v1/analytes/ldl/series"] = () => json(200, series(five, TREND));
    render(<AnalytePage slug="ldl" />);
    expect(await screen.findByText("Faixa desejável: abaixo de 130 mg/dL")).toBeDefined();
    const chart = screen.getByRole("img");
    expect(chart.getAttribute("aria-label")).toBe("LDL colesterol: 140 mg/dL em 12 dez 2026, +22 mg/dL desde mar/25.");
    expect(chart.querySelectorAll("circle")).toHaveLength(5);
    expect(within(chart).getByText("Novo laboratório")).toBeDefined();
    expect(screen.getByText("vs. exame anterior")).toBeDefined();
    expect(screen.getByText(/Subindo há 5 coletas seguidas/)).toBeDefined();
    expect(screen.getByText("+22 mg/dL (+18,6%)")).toBeDefined();
    expect(screen.getByText("118 mg/dL · mar/25")).toBeDefined();
    const table = screen.getByRole("table");
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(6); // cabeçalho e 5 coletas, da mais nova para a mais antiga
    expect(within(rows[1]).getByText("12 dez 2026")).toBeDefined();
    expect(within(rows[1]).getByText("+5")).toBeDefined();
    expect(within(rows[1]).getByRole("link", { name: "Ver exame" })).toHaveAttribute("href", "/exames/e-2026-12-12");
    expect(within(rows[5]).getAllByText("—").length).toBeGreaterThan(0); // a primeira não tem variação
    expect(screen.getByText("5 coletas · 2 laboratórios")).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: "6 meses" }));
    expect(screen.getByRole("button", { name: "6 meses" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/Só uma coleta neste período/)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "1 ano" }));
    await waitFor(() => expect(screen.getByRole("img").querySelectorAll("circle")).toHaveLength(2));
    expect(screen.getByText("+5 mg/dL (+3,7%)")).toBeDefined();
  });

  it("insights do analito: cartão sem o link para a própria página; desligados convidam a ligar", async () => {
    routes["GET /api/v1/analytes/ldl/series"] = () => json(200, series(five, TREND));
    routes["GET /api/v1/insights"] = () =>
      json(200, {
        ...NO_INSIGHTS,
        enabled: true,
        insights: [
          {
            id: "i1",
            scope: "analyte",
            analyte: LDL,
            severity: "attention",
            title: "LDL subindo há 5 coletas",
            body: "O LDL foi de 118 para 140 mg/dL em 21 meses.",
            questions_for_doctor: [],
            evidence: [{ ...five[4], analyte: LDL, observation_id: "o1", exam_id: "e1" }],
            stale: false,
            created_at: "2026-12-29T10:00:00Z",
          },
        ],
      });
    render(<AnalytePage slug="ldl" />);
    const section = await screen.findByRole("region", { name: "O que a IA notou" });
    expect(within(section).getByRole("article", { name: "LDL subindo há 5 coletas" })).toBeDefined();
    expect(within(section).queryByRole("link", { name: /^Ver LDL/ })).toBeNull();
    expect(within(section).getByRole("link", { name: "Ver todos os insights" })).toHaveAttribute("href", "/insights");
    cleanup();
    routes["GET /api/v1/insights"] = () => json(200, NO_INSIGHTS);
    render(<AnalytePage slug="ldl" />);
    expect(await screen.findByText(/Com os insights ligados, a IA explica/)).toBeDefined();
    expect(screen.getByRole("link", { name: "Ligar insights" })).toHaveAttribute("href", "/insights");
  });

  it("com uma coleta só, sem dados suficientes para a tendência", async () => {
    routes["GET /api/v1/analytes/ldl/series"] = () => json(200, series([five[4]]));
    routes["GET /api/v1/insights"] = () => json(200, { ...NO_INSIGHTS, enabled: true });
    render(<AnalytePage slug="ldl" />);
    expect(await screen.findByText(/Sem dados suficientes para a tendência/)).toBeDefined();
    expect(await screen.findByText(/Com mais coletas, a IA conta aqui como o seu LDL colesterol mudou/)).toBeDefined();
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.queryByRole("group", { name: "Período" })).toBeNull();
    expect(screen.getByText("1 coleta · 1 laboratório")).toBeDefined();
  });

  it("sem coletas, convite para enviar; valor crítico ganha o aviso fixo; erro aparece", async () => {
    routes["GET /api/v1/analytes/ldl/series"] = () => json(200, series([]));
    render(<AnalytePage slug="ldl" />);
    expect(await screen.findByText("Ainda não há resultados deste exame")).toBeDefined();
    expect(within(screen.getByRole("main")).getByRole("link", { name: "Enviar exames" })).toHaveAttribute("href", "/documentos");
    cleanup();

    const k = { ...LDL, slug: "potassio", name: "Potássio", canonical_unit: "mmol/L", decimals: 1 };
    routes["GET /api/v1/analytes/potassio/series"] = () =>
      json(200, {
        ...series([point("2026-12-12", "6.8", { status: "critical", status_side: "high", ref_low: "3.5", ref_high: "5.1" })]),
        analyte: k,
      });
    render(<AnalytePage slug="potassio" />);
    expect(await screen.findByText(/Potássio em 6,8 mmol\/L, muito acima da faixa. Procure atendimento médico./)).toBeDefined();
    expect(screen.getByText("Faixa: 3,5 a 5,1 mmol/L")).toBeDefined();
    cleanup();

    routes["GET /api/v1/analytes/x/series"] = () =>
      json(404, { type: "about:blank", title: "Exame não encontrado", status: 404, detail: null });
    render(<AnalytePage slug="x" />);
    expect(await screen.findByRole("alert")).toBeDefined();
  });
});
