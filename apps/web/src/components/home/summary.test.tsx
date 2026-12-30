import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE } from "@/components/auth/test-fixtures";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/",
}));

import { SummaryPage, summarySubtitle } from "./summary-page";
import { hello, todayLabel } from "@/components/account/account-shell";
import type { Dashboard } from "@/lib/api/analysis";
import { resetSessionForTests, setSession } from "@/lib/api/session";

/* Fase 5, PR 6: Resumo (Penpot: Resumo / Desktop e Mobile, Vazio, Lendo o primeiro exame, Carregando). */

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

const LDL = {
  slug: "ldl",
  name: "LDL colesterol",
  category: "lipidios",
  canonical_unit: "mg/dL",
  decimals: 0,
  critical_low: null,
  critical_high: null,
};

const point = (day: string, value: string) => ({
  observation_id: `o-${day}`,
  exam_id: `e-${day}`,
  collected_at: day,
  lab_name: "Laboratório Vida Clara",
  value,
  value_qualifier: null,
  ref_low: null,
  ref_high: "130",
  ref_source: "lab",
  status: Number(value) > 130 ? "attention" : "normal",
  status_side: Number(value) > 130 ? "high" : null,
});

const EMPTY = {
  clinical_review: "pending",
  collections: 0,
  critical: [],
  exams_ready: 0,
  featured: null,
  insights: { enabled: false, items: [], total: 0 },
  last_collected_at: null,
  latest_exam: null,
  reading: 0,
  rules_version: 2,
  score: null,
} as unknown as Dashboard;

const FULL = {
  ...EMPTY,
  collections: 4,
  exams_ready: 4,
  last_collected_at: "2026-12-12",
  score: {
    label: "Bom",
    change: "4.2",
    previous_score: "75",
    current: {
      collected_at: "2026-12-12",
      score: "79.4",
      coverage: 2,
      total_categories: 3,
      top_observation_ids: [],
      categories: [
        { category: "lipidios", score: "64", analytes: 2, top_observation_ids: [], trend_adjust: null },
        { category: "hemograma", score: "92", analytes: 5, top_observation_ids: [], trend_adjust: null },
        { category: "tireoide", score: null, analytes: 0, top_observation_ids: [], trend_adjust: null },
      ],
    },
  },
  featured: {
    analyte: LDL,
    clinical_review: "pending",
    rules_version: 2,
    points: [point("2025-03-10", "118"), point("2026-06-10", "135"), point("2026-12-12", "140")],
    trend: { previous_change: "5", signal: true, streak: 3, streak_movement: "up" },
  },
  insights: {
    enabled: true,
    total: 5,
    items: [
      {
        id: "i-1",
        scope: "analyte",
        analyte: LDL,
        severity: "attention",
        title: "LDL subindo desde 2025",
        body: "O LDL subiu de 118 para 140 mg/dL em 21 meses.",
        questions_for_doctor: [],
        evidence: [],
        stale: false,
        created_at: "2026-12-29T10:00:00Z",
      },
    ],
  },
  latest_exam: {
    id: "e-2026-12-12",
    collected_at: "2026-12-12",
    lab_name: "Laboratório Vida Clara",
    results: [
      {
        observation_id: "o-1",
        analyte: LDL,
        value: "140",
        value_qualifier: null,
        ref_low: null,
        ref_high: "130",
        status: "attention",
        status_side: "high",
        direction: "worsening",
        movement: "up",
      },
    ],
  },
} as unknown as Dashboard;

let dashboard: () => Response;

beforeEach(() => {
  resetSessionForTests();
  setSession("tok", 600);
  dashboard = () => json(200, FULL);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
      const path = new URL(request.url).pathname;
      if (path === "/api/v1/me") return json(200, ME);
      if (path === "/api/v1/dashboard") return dashboard();
      throw new Error(`rota inesperada ${path}`);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Resumo", () => {
  it("nota com rótulo e diferença, categorias com nota, destaque, insights e últimos resultados", async () => {
    render(<SummaryPage />);
    const score = await screen.findByRole("region", { name: "Pontuação geral" });
    expect(within(score).getByText("Bom")).toBeInTheDocument();
    expect(within(score).getByText("79")).toBeInTheDocument();
    expect(within(score).getByText("+4 pontos vs. exame anterior")).toBeInTheDocument();
    expect(within(score).getByText("Baseada em 2 de 3 categorias · não é diagnóstico")).toBeInTheDocument();

    const categories = screen.getByRole("region", { name: "Categorias" });
    expect(within(categories).getAllByRole("listitem")).toHaveLength(2); // a sem nota fica de fora
    expect(within(categories).getByText("Atenção")).toBeInTheDocument(); // 64

    const featured = screen.getByRole("region", { name: "LDL colesterol" });
    expect(within(featured).getByRole("link", { name: "Ver histórico" })).toHaveAttribute("href", "/exames/analito/ldl");
    expect(within(featured).getByText("+5 vs. exame anterior")).toBeInTheDocument();
    expect(within(featured).getByText(/Subindo há 3 coletas seguidas/)).toBeInTheDocument();

    const insights = screen.getByRole("region", { name: "Insights da IA" });
    expect(within(insights).getByRole("article", { name: "LDL subindo desde 2025" })).toBeInTheDocument();
    expect(within(insights).getByRole("link", { name: "Ver todos (5)" })).toHaveAttribute("href", "/insights");

    const latest = screen.getByRole("region", { name: "Resultados mais recentes" });
    expect(within(latest).getByText("Exame de 12 dez 2026 · Laboratório Vida Clara")).toBeInTheDocument();
    expect(within(latest).getByRole("link", { name: "Ver todos os resultados" })).toHaveAttribute("href", "/exames/e-2026-12-12");
    const row = within(latest).getAllByRole("row")[1];
    expect(within(row).getByText("140 mg/dL")).toBeInTheDocument();
    expect(within(row).getByText("< 130 mg/dL")).toBeInTheDocument();
    expect(within(row).getByText("Subindo")).toBeInTheDocument();
    expect(within(latest).getByText(/ainda em revisão clínica/)).toBeInTheDocument();
  });

  it("vazio: convite para enviar, sem nota nem tabela", async () => {
    dashboard = () => json(200, EMPTY);
    render(<SummaryPage />);
    expect(await screen.findByRole("heading", { name: "Seu resumo aparece aqui" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Enviar exames" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("region", { name: "Pontuação geral" })).toBeNull();
  });

  it("lendo o primeiro exame e, com dados, o aviso de documentos em leitura", async () => {
    dashboard = () => json(200, { ...EMPTY, reading: 1 });
    render(<SummaryPage />);
    expect(await screen.findByRole("heading", { name: "Estamos lendo seu primeiro exame" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver em Documentos" })).toHaveAttribute("href", "/documentos");
    cleanup();

    dashboard = () => json(200, { ...FULL, reading: 2 });
    render(<SummaryPage />);
    expect(await screen.findByText(/2 documentos em leitura/)).toBeInTheDocument();
  });

  it("lendo: as 5 etapas com a atual e as feitas, e pergunta de novo até a leitura terminar", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let n = 0;
    dashboard = () => {
      n += 1;
      return json(200, n < 3 ? { ...EMPTY, reading: 1, reading_step: n === 1 ? "extracting" : "analyzing" } : FULL);
    };
    render(<SummaryPage />);
    const steps = await screen.findByRole("list", { name: "Etapas da leitura" });
    const items = within(steps).getAllByRole("listitem");
    expect(items).toHaveLength(5);
    expect(items[2]).toHaveAttribute("aria-current", "step");
    expect(items[2]).toHaveTextContent("Extraindo os resultados (etapa 3 de 5)");
    expect(items[0]).toHaveTextContent("(feito)");
    expect(items[4]).not.toHaveTextContent("(feito)");
    await vi.advanceTimersByTimeAsync(5_000);
    expect(await screen.findByText("Analisando os resultados (etapa 4 de 5)")).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(5_000);
    expect(await screen.findByRole("region", { name: "Pontuação geral" })).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(15_000);
    expect(n).toBe(3); // com a leitura pronta, para de perguntar
    vi.useRealTimers();
  });

  it("insights desligados convidam a ligar; crítico mostra o aviso fixo; código de recuperação avisa", async () => {
    dashboard = () =>
      json(200, {
        ...FULL,
        insights: { enabled: false, items: [], total: 0 },
        critical: [
          {
            analyte: { ...LDL, slug: "potassio", name: "Potássio", canonical_unit: "mmol/L", decimals: 1 },
            value: "6.8",
            value_qualifier: null,
            status_side: "high",
            collected_at: "2026-12-12",
          },
        ],
      });
    render(<SummaryPage recoveryLeft={1} />);
    expect(await screen.findByRole("link", { name: "Ligar insights" })).toHaveAttribute("href", "/insights");
    expect(screen.getByText("Potássio em 6,8 mmol/L, muito acima da faixa. Procure atendimento médico.")).toBeInTheDocument();
    expect(screen.getByText(/Restam 1 código\./)).toBeInTheDocument();
  });

  it("carregando e erro", async () => {
    let release: ((r: Response) => void) | null = null;
    dashboard = () => new Promise<Response>((r) => (release = r)) as unknown as Response;
    render(<SummaryPage />);
    expect(await screen.findByText("Carregando o resumo…")).toBeInTheDocument();
    // Responde só depois de o pedido sair (a tela mostra "Carregando…" antes disso).
    await waitFor(() => expect(release).not.toBeNull());
    release!(json(500, { type: "about:blank", title: "Erro", status: 500, code: "internal" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("título: no celular, Olá com o primeiro nome e o dia; subtítulo pela quantidade de exames", async () => {
    render(<SummaryPage />);
    const h1 = await screen.findByRole("heading", { level: 1 });
    expect(h1).toHaveTextContent("Olá, Marina");
    expect(h1).toHaveTextContent("Resumo da sua saúde");
    expect(hello("Marina Alves")).toBe("Olá, Marina");
    expect(hello(null)).toBe("Olá");
    expect(todayLabel(new Date(2026, 11, 22))).toBe("Terça, 22 dez");
    expect(summarySubtitle(FULL)).toBe("Baseado em 4 exames · último resultado em 12 dez 2026");
    expect(summarySubtitle(EMPTY)).toBe("Ainda não há exames lidos");
  });
});
