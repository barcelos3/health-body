import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE } from "@/components/auth/test-fixtures";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/tendencias",
}));

import { defaultSelection, scaleNote, unitProblem } from "./compare-analytes";
import { dateChipLabel } from "./compare-dates-dialog";
import { nameList, signalLine, TrendsPage, trendsShortSubtitle, trendsSubtitle } from "./trends-page";
import type { AnalyteTrend, MyAnalyte } from "@/lib/api/analysis";
import { resetSessionForTests, setSession } from "@/lib/api/session";

/* Fase 5, PR 7: Tendências (Penpot: Tendências / Desktop e Mobile, Uma coleta só). */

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

const ref = (slug: string, name: string, category: string, unit: string, decimals = 0) => ({
  slug,
  name,
  category,
  canonical_unit: unit,
  decimals,
  critical_low: null,
  critical_high: null,
});
const LDL = ref("ldl", "LDL colesterol", "lipidios", "mg/dL");
const GLI = ref("glicose", "Glicose em jejum", "glicose", "mg/dL");
const TSH = ref("tsh", "TSH", "tireoide", "mUI/L", 1);

const side = (value: string) => ({
  observation_id: crypto.randomUUID(),
  value,
  value_qualifier: null,
  status: null,
  status_side: null,
});
const item = (analyte: typeof LDL, before: string, after: string, direction: string | null, pct: string | null) => ({
  analyte,
  before: side(before),
  after: side(after),
  change: String(Number(after) - Number(before)),
  change_pct: pct,
  movement: Number(after) > Number(before) ? "up" : "down",
  direction,
});

const DATES = ["2025-03-10", "2025-09-10", "2026-12-12"];
const SCORES = {
  clinical_review: "pending",
  rules_version: 2,
  current: {
    collected_at: "2026-12-12",
    score: "79",
    coverage: 3,
    total_categories: 9,
    top_observation_ids: [],
    categories: [
      { category: "lipidios", score: "64", analytes: 2, top_observation_ids: [], trend_adjust: null },
      { category: "glicose", score: "88", analytes: 1, top_observation_ids: [], trend_adjust: null },
      { category: "tireoide", score: "92", analytes: 1, top_observation_ids: [], trend_adjust: null },
      { category: "hemograma", score: "95", analytes: 5, top_observation_ids: [], trend_adjust: null },
    ],
  },
  history: [
    { collected_at: DATES[0], score: "68", categories: { lipidios: "80", glicose: "70", tireoide: "75", hemograma: "90" } },
    { collected_at: DATES[1], score: "73", categories: { lipidios: "72", glicose: "80", tireoide: null, hemograma: "93" } },
    { collected_at: DATES[2], score: "79", categories: { lipidios: "64", glicose: "88", tireoide: "92", hemograma: "95" } },
  ],
};
const trend = (analyte: typeof LDL, over: Partial<AnalyteTrend> = {}) => ({
  analyte,
  approaching: null,
  change: "22",
  change_pct: "18.6",
  count: 3,
  direction: "worsening",
  first_day: DATES[0],
  first_value: "118",
  lab_changed: false,
  last_day: DATES[2],
  last_status: "attention",
  last_value: "140",
  movement: "up",
  previous_change: "5",
  signal: true,
  slope_per_year: "12",
  streak: 3,
  streak_movement: "up",
  ...over,
});
const TRENDS = {
  clinical_review: "pending",
  rules_version: 2,
  trends: [trend(LDL), trend(GLI, { signal: false }), trend(TSH, { streak: 4, streak_movement: "down", last_status: "normal" })],
};
const COMPARE = {
  clinical_review: "pending",
  rules_version: 2,
  dates: DATES,
  from: DATES[1],
  to: DATES[2],
  items: [
    item(LDL, "135", "140", "worsening", "3.7"),
    item(GLI, "104", "91", "improving", "-12.5"),
    item(TSH, "2.8", "2.8", "stable", "0.0"),
  ],
  counts: { improved: 1, worsened: 1, stable: 1, other: 0 },
};

const HDL = ref("hdl", "HDL colesterol", "lipidios", "mg/dL");
const VITD = ref("vitamina-d", "Vitamina D", "vitaminas", "ng/mL");
const mine = (a: typeof LDL, collections = 3) => ({
  analyte: a,
  collections,
  last_collected_at: DATES[2],
  last_status: "normal",
  last_value: "1",
  last_value_qualifier: null,
  synonyms: [],
});
const MINE = { analytes: [mine(LDL), mine(HDL), mine(GLI), mine(TSH), mine(VITD)] };
const seriesOf = (a: typeof LDL, values: string[]) => ({
  analyte: a,
  clinical_review: "pending",
  rules_version: 2,
  trend: null,
  points: values.map((v, i) => ({
    ...side(v),
    exam_id: `e-${i}`,
    collected_at: DATES[i],
    lab_name: null,
    ref_low: null,
    ref_high: null,
    ref_source: null,
  })),
});
const SERIES: Record<string, unknown> = {
  ldl: seriesOf(LDL, ["118", "130", "140"]),
  hdl: seriesOf(HDL, ["50", "48", "45"]),
  "vitamina-d": seriesOf(VITD, ["25", "22", "18"]),
};
let calls: string[] = [];

let routes: Record<string, () => Response>;

beforeEach(() => {
  resetSessionForTests();
  setSession("tok", 600);
  routes = {
    "/api/v1/me": () => json(200, ME),
    "/api/v1/scores": () => json(200, SCORES),
    "/api/v1/trends": () => json(200, TRENDS),
    "/api/v1/compare": () => json(200, COMPARE),
    "/api/v1/analytes/mine": () => json(200, MINE),
  };
  calls = [];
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
      calls.push(url.pathname + url.search);
      const slug = url.pathname.match(/^\/api\/v1\/analytes\/([^/]+)\/series$/)?.[1];
      if (slug && SERIES[slug]) return json(200, SERIES[slug]);
      const route = routes[url.pathname];
      if (!route) throw new Error(`rota inesperada ${request.url}`);
      return route();
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Tendências", () => {
  it("evolução da nota com as 3 categorias mais baixas, séries ligáveis e a tabela equivalente", async () => {
    render(<TrendsPage />);
    const evo = await screen.findByRole("region", { name: "Evolução da nota de saúde" });
    expect(within(evo).getByText("+11 pontos desde mar/25")).toBeInTheDocument();
    expect(within(evo).getByRole("img", { name: "Nota geral de 68 em mar/25 para 79 em dez/26." })).toBeInTheDocument();
    const group = within(evo).getByRole("group", { name: "Séries do gráfico" });
    // Hemograma (95) fica de fora: só as 3 notas mais baixas.
    expect(
      within(group)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Nota geral", "Lipídios", "Glicose", "Tireoide"]);
    expect(within(group).getByRole("button", { name: "Nota geral" })).toBeDisabled();
    const lipids = within(group).getByRole("button", { name: "Lipídios" });
    expect(evo.querySelector('[data-line="lipidios"]')).not.toBeNull();
    fireEvent.click(lipids);
    expect(lipids).toHaveAttribute("aria-pressed", "false");
    expect(evo.querySelector('[data-line="lipidios"]')).toBeNull();
    const table = within(evo).getByRole("table", { name: "Nota por data de coleta" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(4);
    expect(
      within(rows[2])
        .getAllByRole("cell")
        .map((c) => c.textContent),
    ).toEqual(["73", "72", "80", "—"]);
  });

  it("desde a última coleta, o que mudou com filtros e atenção à direção", async () => {
    render(<TrendsPage />);
    const since = await screen.findByRole("region", { name: "Desde a última coleta" });
    expect(within(since).getByText("10 set 2025 → 12 dez 2026 · 3 analitos comparados")).toBeInTheDocument();
    expect(within(since).getByText("Glicose em jejum")).toBeInTheDocument();

    const changed = screen.getByRole("region", { name: "O que mudou" });
    expect(within(changed).getAllByRole("listitem")).toHaveLength(2); // estável fica de fora
    expect(within(changed).getByText("135 → 140 mg/dL")).toBeInTheDocument();
    expect(within(changed).getByText("+3,7%")).toBeInTheDocument();
    fireEvent.click(within(changed).getByRole("button", { name: "Melhoraram" }));
    expect(within(changed).getAllByRole("listitem")).toHaveLength(1);
    expect(within(changed).getByText("Melhorou")).toBeInTheDocument();

    const signals = screen.getByRole("region", { name: "Atenção à direção" });
    const links = within(signals).getAllByRole("link");
    expect(links.map((l) => l.getAttribute("href"))).toEqual(["/exames/analito/tsh", "/exames/analito/ldl"]);
    expect(within(signals).getByText("Caindo há 4 coletas · ainda normal")).toBeInTheDocument();
    expect(within(signals).getByText("Isso é um sinal para acompanhar, não um diagnóstico.")).toBeInTheDocument();
    expect(screen.getByText(/ainda em revisão clínica/)).toBeInTheDocument();
  });

  it("uma coleta só e nenhuma coleta", async () => {
    routes["/api/v1/compare"] = () => json(200, { ...COMPARE, dates: [DATES[2]], from: null, to: null, items: [] });
    render(<TrendsPage />);
    expect(await screen.findByRole("heading", { name: "Ainda não dá para ver tendências" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Enviar exames de outras datas" })).toHaveAttribute("href", "/documentos");
    expect(screen.getByRole("link", { name: "Ver o resumo" })).toHaveAttribute("href", "/");
    cleanup();
    routes["/api/v1/compare"] = () => json(200, { ...COMPARE, dates: [], from: null, to: null, items: [] });
    render(<TrendsPage />);
    expect(await screen.findByRole("heading", { name: "Seus exames aparecem aqui" })).toBeInTheDocument();
  });

  it("erro de uma das chamadas vira aviso", async () => {
    routes["/api/v1/trends"] = () => json(500, { type: "about:blank", title: "Erro", status: 500, code: "internal" });
    render(<TrendsPage />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("textos", () => {
    expect(nameList(["Glicose", "Ferritina", "TSH", "A", "B", "C"])).toBe("Glicose, ferritina, TSH e mais 3");
    expect(nameList(["LDL colesterol", "Triglicérides"])).toBe("LDL colesterol e triglicérides");
    expect(nameList([])).toBe("");
    expect(signalLine(trend(LDL) as AnalyteTrend)).toBe("Subindo há 3 coletas · perto do limite");
    expect(signalLine(trend(LDL, { last_status: "abnormal", streak: 5 }) as AnalyteTrend)).toBe(
      "Subindo há 5 coletas · fora da faixa",
    );
    expect(trendsSubtitle(DATES)).toBe("Como seus resultados mudaram em 3 coletas, de mar/25 a dez/26");
    expect(trendsSubtitle([DATES[2]])).toBe("1 coleta, de dez/26");
    expect(trendsShortSubtitle(DATES)).toBe("3 coletas · mar/25 a dez/26");
  });

  it("comparar datas: escolhe De e Até, vê a prévia e troca a comparação; volta às duas últimas", async () => {
    render(<TrendsPage />);
    await screen.findByRole("region", { name: "Desde a última coleta" });
    fireEvent.click(screen.getAllByRole("button", { name: "Comparar datas" })[0]);
    const dialog = await screen.findByRole("dialog", { name: "Comparar datas" });
    const from = within(dialog).getByRole("group", { name: "De" });
    const to = within(dialog).getByRole("group", { name: "Até" });
    // Abre com as duas últimas; a última não pode ser "De".
    expect(within(from).getByRole("radio", { name: "10 set 2025" })).toBeChecked();
    expect(within(from).getByRole("radio", { name: "12 dez 2026" })).toBeDisabled();
    fireEvent.click(within(from).getByRole("radio", { name: "10 mar 2025" }));
    expect(within(to).getByRole("radio", { name: "10 mar 2025" })).toBeDisabled();
    expect(await within(dialog).findByText("10 mar 2025 a 12 dez 2026 · 3 exames nas duas datas")).toBeInTheDocument();
    routes["/api/v1/compare"] = () =>
      json(200, {
        ...COMPARE,
        from: DATES[0],
        items: [COMPARE.items[0]],
        counts: { improved: 0, worsened: 1, stable: 0, other: 0 },
      });
    fireEvent.click(within(dialog).getByRole("button", { name: "Comparar" }));
    const since = await screen.findByRole("region", { name: "Entre as datas escolhidas" });
    expect(within(since).getByText("10 mar 2025 → 12 dez 2026 · 1 analito comparado")).toBeInTheDocument();
    expect(calls).toContain("/api/v1/compare?from=2025-03-10&to=2026-12-12");
    expect(within(screen.getByRole("region", { name: "O que mudou" })).getAllByRole("listitem")).toHaveLength(1);
    fireEvent.click(within(since).getByRole("button", { name: "Voltar às duas últimas coletas" }));
    expect(await screen.findByRole("region", { name: "Desde a última coleta" })).toBeInTheDocument();
  });

  it("comparar analitos: começa pelo exame com sinal e a mesma unidade, adiciona, tira e explica unidades diferentes", async () => {
    render(<TrendsPage />);
    const box = await screen.findByRole("region", { name: "Comparar analitos" });
    const chosen = await within(box).findByRole("list", { name: "Analitos escolhidos" });
    expect(
      within(chosen)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["LDL colesterol", "HDL colesterol"]);
    expect(
      await within(box).findByRole("img", { name: "LDL colesterol, HDL colesterol em mg/dL, de mar/25 a dez/26." }),
    ).toBeInTheDocument();
    fireEvent.change(within(box).getByRole("combobox", { name: "Adicionar analito" }), { target: { value: "vitamina-d" } });
    expect(
      await within(box).findByText(/LDL colesterol e HDL colesterol em mg\/dL; Vitamina D em ng\/mL\. Em unidades diferentes/),
    ).toBeInTheDocument();
    expect(within(box).queryByRole("img")).toBeNull();
    fireEvent.click(within(box).getByRole("button", { name: "Tirar Vitamina D" }));
    expect(await within(box).findByRole("img")).toBeInTheDocument();
    const table = within(box).getByRole("table", { name: "Valores por data de coleta, em mg/dL" });
    expect(
      within(within(table).getAllByRole("row")[3])
        .getAllByRole("cell")
        .map((c) => c.textContent),
    ).toEqual(["140", "45"]);
  });

  it("textos da comparação", () => {
    expect(dateChipLabel(["2025-03-10", "2025-03-28", "2026-12-12"], "2025-03-10")).toBe("10 mar 2025");
    expect(dateChipLabel(["2025-03-10", "2026-12-12"], "2025-03-10")).toBe("mar/25");
    const m = MINE.analytes as unknown as MyAnalyte[];
    expect(defaultSelection(m, TRENDS.trends as unknown as AnalyteTrend[])).toEqual(["ldl", "hdl"]);
    expect(defaultSelection([], [])).toEqual([]);
    // O pior estado vem primeiro, mesmo que outro tenha sequência mais longa.
    const worse = [trend(TSH, { streak: 6, last_status: "normal" }), trend(VITD, { streak: 3, last_status: "abnormal" })];
    expect(defaultSelection(m, worse as unknown as AnalyteTrend[])).toEqual(["vitamina-d"]);
    expect(unitProblem([m[0], m[1]])).toBeNull();
    // Mesma unidade, escala muito diferente: o ponto de partida não junta, e a tela avisa se a pessoa juntar.
    const k = { ...mine(ref("potassio", "Potássio", "eletrolitos", "mmol/L", 1)), last_value: "6.8" };
    const na = { ...mine(ref("sodio", "Sódio", "eletrolitos", "mmol/L")), last_value: "140" };
    const kTrend = trend(k.analyte, { last_status: "critical" });
    expect(defaultSelection([k, na] as unknown as MyAnalyte[], [kTrend] as unknown as AnalyteTrend[])).toEqual(["potassio"]);
    const line = (label: string, v: number) => ({ label, values: [{ value: v }, { value: v + 1 }] });
    expect(scaleNote([line("Sódio", 140), line("Potássio", 4.5)])).toMatch(/^Sódio tem valores muito maiores que Potássio/);
    expect(scaleNote([line("LDL", 140), line("HDL", 45)])).toBeNull();
  });
});
