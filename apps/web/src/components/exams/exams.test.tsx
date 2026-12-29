import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE } from "@/components/auth/test-fixtures";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/exames",
}));

import { ExamPage } from "./exam-page";
import { ExamsPage } from "./exams-page";
import {
  formatReference,
  formatValue,
  groupByCategory,
  reviewReason,
} from "@/lib/exams/labels";
import type { Observation } from "@/lib/api/exams";
import { resetSessionForTests, setSession } from "@/lib/api/session";

type Route = (body: unknown) => Response;
let routes: Record<string, Route> = {};
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type":
        status >= 400 ? "application/problem+json" : "application/json",
    },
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

const summary = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  document_id: `doc-${id}`,
  lab_name: "Laboratório Vida Clara",
  collected_at: "2026-12-12",
  status: "ready",
  review_reasons: [],
  results: 34,
  to_review: 0,
  created_at: "2026-12-14T10:00:00Z",
  confirmed_at: null,
  critical: 0,
  ...over,
});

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
  status: null,
  status_side: null,
  status_reason: null,
  ...over,
});

beforeEach(() => {
  routes = { "GET /api/v1/me": () => json(200, ME) };
  resetSessionForTests();
  setSession("tok", 600);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request =
        input instanceof Request
          ? input
          : new Request(new URL(String(input), "http://localhost"), init);
      const url = new URL(request.url);
      const text = await request.clone().text();
      const route = routes[`${request.method} ${url.pathname}`];
      if (!route)
        throw new Error(`rota inesperada ${request.method} ${url.pathname}`);
      return route(text ? JSON.parse(text) : null);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("formatos", () => {
  it("valor, faixa, motivos e grupos em pt-BR", () => {
    expect(formatValue(obs({ value_num: "6500.000000" }))).toBe("6.500");
    expect(formatValue(obs({ value_num: "13.8" }))).toBe("13,8");
    expect(formatValue(obs({ value_num: "0.5", value_qualifier: "<" }))).toBe(
      "< 0,5",
    );
    expect(
      formatValue(obs({ value_num: null, value_text: "não reagente" })),
    ).toBe("não reagente");
    expect(formatReference(obs())).toBe("Desejável < 130");
    expect(
      formatReference(
        obs({ reference_text: null, ref_low: "70", ref_high: "99" }),
      ),
    ).toBe("70 a 99 mg/dL");
    expect(
      formatReference(
        obs({ reference_text: null, ref_low: "40", ref_high: null }),
      ),
    ).toBe("> 40 mg/dL");
    expect(
      formatReference(
        obs({ reference_text: null, ref_low: null, ref_high: null }),
      ),
    ).toBe("—");
    expect(reviewReason("ocr")).toMatch(/escaneada/);
    expect(reviewReason("ocr_too_large")).toMatch(/página/);
    expect(reviewReason("qualquer")).toBe("Confira este valor");
    const groups = groupByCategory([
      obs({ category: null, analyte_name: null }),
      obs({ category: "lipidios" }),
      obs({ category: "hemograma" }),
    ]);
    expect(groups.map((g) => g.label)).toEqual([
      "Hemograma",
      "Lipídios",
      "Não reconhecidos",
    ]);
  });
});

describe("Exames", () => {
  it("lista os laudos lidos com estado e link para cada um", async () => {
    routes["GET /api/v1/exams"] = () =>
      json(200, {
        exams: [
          summary("a"),
          summary("b", {
            status: "review",
            to_review: 3,
            lab_name: null,
            collected_at: null,
            results: 12,
          }),
        ],
        next_before: null,
      });
    render(<ExamsPage />);
    const list = await screen.findByRole("list", { name: "Laudos lidos" });
    expect(
      within(list).getByText("Laboratório Vida Clara"),
    ).toBeInTheDocument();
    expect(
      within(list).getByText("Laboratório não identificado"),
    ).toBeInTheDocument();
    expect(within(list).getByText("3 valores a confirmar")).toBeInTheDocument();
    expect(within(list).getAllByRole("link")[0]).toHaveAttribute(
      "href",
      "/exames/a",
    );
    expect(
      screen.getByText(
        "46 resultados de 2 exames · última coleta em 12 dez 2026",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Não substitui avaliação médica/),
    ).toBeInTheDocument();
  });

  it("sem exames aponta para Documentos", async () => {
    routes["GET /api/v1/exams"] = () =>
      json(200, { exams: [], next_before: null });
    render(<ExamsPage />);
    expect(
      await screen.findByText("Seus resultados aparecem aqui"),
    ).toBeInTheDocument();
    expect(
      screen
        .getAllByRole("link", { name: /Documentos/ })
        .some((l) => l.getAttribute("href") === "/documentos"),
    ).toBe(true);
  });

  it("um exame mostra os resultados por categoria, o que confirmar e abre o PDF", async () => {
    routes["GET /api/v1/exams/a"] = () =>
      json(200, {
        ...summary("a", {
          status: "review",
          to_review: 1,
          results: 3,
          review_reasons: ["collected_at_missing"],
          collected_at: null,
        }),
        observations: [
          obs(),
          obs({
            analyte_slug: "hemoglobina",
            analyte_name: "Hemoglobina",
            category: "hemograma",
            name_text: "HB",
            value_num: "13.8",
            unit: "g/dL",
            source_page: 2,
            review_reasons: ["ocr"],
          }),
          obs({
            analyte_slug: null,
            analyte_name: null,
            category: null,
            name_text: "Observação",
            value_num: null,
            value_text: "ver nota",
            unit: null,
            review_reasons: ["unmatched"],
          }),
        ],
      });
    routes["POST /api/v1/documents/doc-a/link"] = () =>
      json(200, { url: "/api/v1/documents/doc-a/content?t=s", expires_in: 60 });
    render(<ExamPage id="a" />);
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Laboratório Vida Clara",
      }),
    ).toBeInTheDocument();
    const hemo = screen.getByRole("list", { name: "Hemograma" });
    expect(within(hemo).getByText("13,8")).toBeInTheDocument();
    expect(within(hemo).getByText("No laudo: HB · pág. 2")).toBeInTheDocument();
    expect(
      within(hemo).getByText("Lido de uma página escaneada"),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole("list", { name: "Não reconhecidos" })).getByText(
        "ver nota",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "2 valores precisam da sua confirmação. Data da coleta não encontrada.",
    );
    expect(
      screen.getByText(/Não substitui avaliação médica/),
    ).toBeInTheDocument();

    const tab = {
      opener: {} as unknown,
      location: { href: "" },
      close: vi.fn(),
    };
    vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    fireEvent.click(
      screen.getAllByRole("button", { name: "Ver laudo em PDF" })[0],
    );
    await waitFor(() =>
      expect(tab.location.href).toBe("/api/v1/documents/doc-a/content?t=s"),
    );
    expect(tab.opener).toBeNull();
  });

  it("exame de outra pessoa ou apagado mostra o erro", async () => {
    routes["GET /api/v1/exams/x"] = () =>
      json(404, { title: "Exame não encontrado", status: 404 });
    render(<ExamPage id="x" />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
