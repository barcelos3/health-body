import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE } from "@/components/auth/test-fixtures";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/insights",
}));

import { InsightCard, inSentence } from "./insight-card";
import { InsightsPage } from "./insights-page";
import type { Insight, Insights } from "@/lib/api/analysis";
import { criticalFromResults } from "@/lib/exams/labels";
import { resetSessionForTests, setSession } from "@/lib/api/session";

/* Fase 4, PR 12a: tela Insights (Penpot: Insights, Desligados e Consentimento) e o cartão de insight. */

type Route = (body?: unknown) => Response;
let routes: Record<string, Route> = {};
let calls: { method: string; path: string; body: unknown }[] = [];
const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json", ...headers },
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
const LDL = ref("ldl", "LDL colesterol", "mg/dL");
const K = ref("potassio", "Potássio", "mmol/L", 1);

const ev = (day: string, value: string, analyte = LDL) => ({
  observation_id: `o-${analyte.slug}-${day}`,
  exam_id: `e-${day}`,
  analyte,
  collected_at: day,
  value,
  value_qualifier: null,
  status: "attention" as const,
  status_side: "high" as const,
});

const insight = (over: Partial<Insight> = {}): Insight => ({
  id: crypto.randomUUID(),
  scope: "analyte",
  analyte: LDL,
  severity: "attention",
  title: "LDL subindo há 5 coletas",
  body: "O LDL foi de 118 para 140 mg/dL em 21 meses.",
  questions_for_doctor: ["Em quanto tempo vale repetir o exame?"],
  evidence: [ev("2025-03-10", "118"), ev("2026-12-12", "140")],
  stale: false,
  created_at: "2026-12-29T10:00:00Z",
  ...over,
});

const data = (over: Partial<Insights> = {}): Insights => ({
  enabled: true,
  insights: [insight()],
  collections: 5,
  first_collected_at: "2025-03-10",
  last_collected_at: "2026-12-12",
  updated_at: "2026-12-29T10:00:00Z",
  refresh_available_at: null,
  critical: [{ analyte: K, value: "6.8", value_qualifier: null, status_side: "high", collected_at: "2026-12-12" }],
  clinical_review: "pending",
  ...over,
});

beforeEach(() => {
  calls = [];
  routes = { "GET /api/v1/me": () => json(200, ME) };
  resetSessionForTests();
  setSession("tok", 600);
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
      const url = new URL(request.url);
      const text = request.method === "GET" ? "" : await request.text();
      const body = text ? JSON.parse(text) : undefined;
      calls.push({ method: request.method, path: url.pathname + url.search, body });
      const route = routes[`${request.method} ${url.pathname}`];
      if (!route) throw new Error(`rota inesperada ${request.method} ${url.pathname}`);
      return route(body);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("cartão de insight", () => {
  it("selo da severidade, evidências com mês, perguntas e link para o analito", () => {
    render(<InsightCard insight={insight({ stale: true })} />);
    const card = screen.getByRole("article", { name: "LDL subindo há 5 coletas" });
    expect(within(card).getByText("Atenção")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "LDL colesterol · 118 mg/dL · mar/25" })).toHaveAttribute(
      "href",
      "/exames/e-2025-03-10",
    );
    expect(within(card).getByText("Em quanto tempo vale repetir o exame?")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Ver LDL colesterol" })).toHaveAttribute("href", "/exames/analito/ldl");
    expect(within(card).getByText(/versão anterior das regras/)).toBeInTheDocument();
  });

  it("geral sem link, sem perguntas e com o selo de cada severidade", () => {
    const { rerender } = render(
      <InsightCard insight={insight({ scope: "overall", analyte: null, severity: "info", questions_for_doctor: [] })} />,
    );
    expect(screen.getByText("Informativo")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^Ver / })).toBeNull();
    expect(screen.queryByText("PARA CONVERSAR COM SEU MÉDICO")).toBeNull();
    rerender(<InsightCard insight={insight({ severity: "important" })} hideLink headingLevel={3} />);
    expect(screen.getByText("Importante")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3 })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^Ver / })).toBeNull();
  });

  it("nome no meio da frase mantém siglas", () => {
    expect(inSentence("Leucócitos")).toBe("leucócitos");
    expect(inSentence("LDL colesterol")).toBe("LDL colesterol");
    expect(inSentence("TSH")).toBe("TSH");
    expect(inSentence("T4 livre")).toBe("T4 livre");
  });

  it("aviso crítico fixo a partir dos resultados", () => {
    expect(criticalFromResults([])).toBeNull();
    expect(criticalFromResults(data().critical)).toBe(
      "Potássio em 6,8 mmol/L, muito acima da faixa. Procure atendimento médico.",
    );
    const two = [...data().critical, { ...data().critical[0], analyte: LDL, status_side: "low" }];
    expect(criticalFromResults(two)).toBe("Potássio e LDL colesterol estão muito fora da faixa. Procure atendimento médico.");
  });
});

describe("tela Insights", () => {
  it("lista os insights com a base, o aviso crítico e o rodapé", async () => {
    routes["GET /api/v1/insights"] = () => json(200, data());
    render(<InsightsPage />);
    expect(await screen.findByRole("article", { name: "LDL subindo há 5 coletas" })).toBeInTheDocument();
    expect(screen.getByText(/Com base em 5 coletas, de mar\/25 a dez\/26 · atualizados em 29 dez 2026/)).toBeInTheDocument();
    expect(screen.getByText("Potássio em 6,8 mmol/L, muito acima da faixa. Procure atendimento médico.")).toBeInTheDocument();
    expect(screen.getByText(/Informação educativa. Não substitui avaliação médica./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Privacidade" })).toHaveAttribute("href", "/perfil/privacidade");
  });

  it("desligados: liga pelo diálogo do termo e espera a primeira rodada", async () => {
    let enabled = false;
    routes["GET /api/v1/insights"] = () =>
      json(
        200,
        enabled ? data({ updated_at: "2026-12-29T11:00:00Z" }) : data({ enabled: false, insights: [], updated_at: null }),
      );
    routes["POST /api/v1/me/consents"] = () => ((enabled = true), json(200, { consents: [], history: [] }));
    render(<InsightsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Ligar insights" }));
    const dialog = await screen.findByRole("dialog", { name: "Ligar os insights da IA?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Ligar insights" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ type: "ai_insights", version: "2026-12-28" }),
    );
    expect(await screen.findByRole("article", { name: "LDL subindo há 5 coletas" })).toBeInTheDocument();
    expect(screen.queryByText("Os insights estão desligados")).toBeNull();
  });

  it("atualizar pede a rodada e consulta até a data mudar; cedo demais avisa", async () => {
    let version = 0;
    routes["GET /api/v1/insights"] = () =>
      json(200, data({ updated_at: version ? "2026-12-29T11:00:00Z" : "2026-12-29T10:00:00Z" }));
    routes["POST /api/v1/insights/refresh"] = () => ((version = 1), json(202, { queued: true }));
    render(<InsightsPage />);
    const [button] = await screen.findAllByRole("button", { name: /Atualizar/ });
    fireEvent.click(button);
    expect(await screen.findByText("A IA está escrevendo os insights. Isso leva alguns segundos.")).toBeInTheDocument();
    // A próxima consulta (3 s) vê a data nova e para de esperar.
    await waitFor(() => expect(screen.queryByText(/está escrevendo/)).toBeNull(), { timeout: 5_000 });
    expect(calls.filter((c) => c.path === "/api/v1/insights")).toHaveLength(2);
    routes["POST /api/v1/insights/refresh"] = () =>
      json(429, { code: "insights_refresh_too_soon", retry_after: 300 }, { "Retry-After": "300" });
    fireEvent.click(screen.getAllByRole("button", { name: /Atualizar/ })[0]);
    expect(await screen.findByText(/atualizados há pouco/)).toBeInTheDocument();
  }, 10_000);

  it("intervalo ativo desliga o botão; sem exames e sem insights explicam o porquê", async () => {
    routes["GET /api/v1/insights"] = () => json(200, data({ refresh_available_at: "2026-12-29T10:10:00Z" }));
    const { unmount } = render(<InsightsPage />);
    const buttons = await screen.findAllByRole("button", { name: /Atualizar/ });
    expect(buttons.every((b) => (b as HTMLButtonElement).disabled)).toBe(true);
    expect(screen.getByText(/Dá para atualizar de novo a partir das/)).toBeInTheDocument();
    unmount();
    routes["GET /api/v1/insights"] = () =>
      json(200, data({ collections: 0, insights: [], critical: [], first_collected_at: null, last_collected_at: null }));
    const second = render(<InsightsPage />);
    expect(await screen.findByText("Ainda não há exames prontos")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Atualizar/ })).toBeNull();
    second.unmount();
    routes["GET /api/v1/insights"] = () => json(200, data({ insights: [], updated_at: null }));
    render(<InsightsPage />);
    expect(await screen.findByText("Use o botão Atualizar para a IA escrever os primeiros.")).toBeInTheDocument();
  });

  it("erro ao carregar aparece como alerta", async () => {
    routes["GET /api/v1/insights"] = () => json(500, {});
    render(<InsightsPage />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
