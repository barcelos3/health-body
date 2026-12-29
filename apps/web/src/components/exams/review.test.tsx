import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE } from "@/components/auth/test-fixtures";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), push }), usePathname: () => "/exames/e1/revisar" }));

// O pdf.js é trocado: o desenho de verdade é conferido no navegador. Aqui importa o que a tela pede e grava.
const rendered: { page: number; width: number }[] = [];
vi.mock("@/lib/pdf/pdf", () => ({
  openPdf: vi.fn(async () => ({ numPages: 2, loadingTask: { destroy: vi.fn() } })),
  renderPage: vi.fn(async (_doc: unknown, page: number, _canvas: unknown, width: number) => {
    rendered.push({ page, width });
    return { width, height: width * 1.4, scale: 1, task: { promise: Promise.resolve(), cancel: vi.fn() } };
  }),
}));

import { ReviewPage } from "./review-page";
import { editableValue, parseBrNumber } from "@/lib/exams/parse";
import type { Observation } from "@/lib/api/exams";
import { resetSessionForTests, setSession } from "@/lib/api/session";

type Route = (body: unknown) => Response;
let routes: Record<string, Route> = {};
const calls: { method: string; path: string; body: unknown }[] = [];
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

const obs = (id: string, over: Partial<Observation> = {}): Observation => ({
  id,
  analyte_slug: "vitamina-d",
  analyte_name: "Vitamina D (25-OH)",
  category: "vitaminas-minerais",
  canonical_unit: "ng/mL",
  name_text: "Vitamina D (25-OH)",
  value_text: "18",
  value_num: "18",
  value_qualifier: null,
  unit: "ng/mL",
  unit_canonical_value: "18",
  reference_text: "30 a 100",
  ref_low: null,
  ref_high: null,
  ref_source: "lab",
  flag: null,
  confidence: "0.62",
  source_page: 2,
  source_bbox: { x0: 56, top: 200, x1: 466, bottom: 209 },
  review_reasons: [],
  corrected_at: null,
  confirmed_at: null,
  status: null,
  status_side: null,
  status_reason: null,
  ...over,
});

const ANALYTES = {
  analytes: [
    {
      slug: "magnesio",
      name: "Magnésio",
      category: "eletrolitos",
      canonical_unit: "mg/dL",
      units: ["mg/dL", "mmol/L", "mEq/L"],
      percent_of: null,
    },
    {
      slug: "vitamina-d",
      name: "Vitamina D (25-OH)",
      category: "vitaminas-minerais",
      canonical_unit: "ng/mL",
      units: ["ng/mL", "nmol/L"],
      percent_of: null,
    },
  ],
};

function setup(observations: Observation[], exam: Record<string, unknown> = {}) {
  routes["GET /api/v1/exams/e1"] = () =>
    json(200, {
      id: "e1",
      document_id: "d1",
      lab_name: "Laboratório Vida Clara",
      collected_at: "2026-12-12",
      status: "review",
      review_reasons: [],
      results: observations.length,
      to_review: observations.filter((o) => o.review_reasons.length).length,
      created_at: "2026-12-14T10:00:00Z",
      confirmed_at: null,
      observations,
      ...exam,
    });
  routes["GET /api/v1/analytes"] = () => json(200, ANALYTES);
  routes["GET /api/v1/documents/d1"] = () => json(200, { id: "d1", filename: "vitaminas-e-minerais.pdf", status: "review" });
  routes["POST /api/v1/documents/d1/link"] = () => json(200, { url: "/api/v1/documents/d1/content?t=s", expires_in: 60 });
  routes["GET /api/v1/documents/d1/content"] = () => new Response(new Uint8Array([37, 80, 68, 70]), { status: 200 });
  render(<ReviewPage id="e1" />);
}

const patched = (id: string) =>
  calls.filter((c) => c.method === "PATCH" && c.path === `/api/v1/observations/${id}`).map((c) => c.body);

beforeEach(() => {
  routes = { "GET /api/v1/me": () => json(200, ME) };
  calls.length = 0;
  rendered.length = 0;
  push.mockReset();
  resetSessionForTests();
  setSession("tok", 600);
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 600 });
  HTMLElement.prototype.scrollTo = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
      const path = new URL(request.url).pathname;
      const text = await request.clone().text();
      const body = text ? JSON.parse(text) : null;
      calls.push({ method: request.method, path, body });
      const route = routes[`${request.method} ${path}`];
      if (!route) throw new Error(`rota inesperada ${request.method} ${path}`);
      return route(body);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("número em pt-BR", () => {
  it("lê como nos laudos", () => {
    expect(parseBrNumber("18")).toEqual({ value: 18, qualifier: null });
    expect(parseBrNumber("13,8")).toEqual({ value: 13.8, qualifier: null });
    expect(parseBrNumber("4.500")).toEqual({ value: 4500, qualifier: null });
    expect(parseBrNumber("1.234,5")).toEqual({ value: 1234.5, qualifier: null });
    expect(parseBrNumber("13.8")).toEqual({ value: 13.8, qualifier: null });
    expect(parseBrNumber("< 0,5")).toEqual({ value: 0.5, qualifier: "<" });
    expect(parseBrNumber("≥60")).toEqual({ value: 60, qualifier: ">=" });
    for (const bad of ["", "abc", "1,2,3", "12.34.5", "-3", "1e5"]) expect(parseBrNumber(bad)).toBeNull();
    expect(editableValue("6500.000000", null, "x")).toBe("6.500");
    expect(editableValue("0.5", "<", "x")).toBe("< 0,5");
    expect(editableValue(null, null, "ver nota")).toBe("ver nota");
  });
});

describe("Revisão", () => {
  it("mostra só o que conferir, desenha a página do valor e confirmar sem mudar não grava nada", async () => {
    setup([
      obs("ok", { review_reasons: [], analyte_name: "Vitamina B12", source_page: 1 }),
      obs("vd", { review_reasons: ["low_confidence"] }),
      obs("mg", {
        analyte_slug: "magnesio",
        analyte_name: "Magnésio",
        unit: "mg/dL",
        value_num: "2.1",
        value_text: "2,1",
        review_reasons: ["ocr"],
      }),
    ]);
    expect(await screen.findByRole("heading", { name: "2 valores para revisar" })).toBeInTheDocument();
    expect(screen.getByText("vitaminas-e-minerais.pdf · Laboratório Vida Clara · coleta 12 dez 2026")).toBeInTheDocument();
    const value = await screen.findByLabelText("Valor");
    await waitFor(() => expect(value).toHaveFocus());
    expect(value).toHaveValue("18");
    expect(screen.getByText("62%")).toBeInTheDocument();
    expect(screen.getByText(/1 valor lido sem nada a conferir/)).toBeInTheDocument();
    await waitFor(() => expect(rendered.some((r) => r.page === 2)).toBe(true)); // a página do valor ativo
    expect(screen.getAllByRole("img", { name: /linha de Vitamina D \(25-OH\) destacada/ }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: /Salvar revisão · 2 pendentes/ })[0]).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Confirmar 18 ng/mL" }));
    await waitFor(() => expect(screen.getByText("1 de 2 conferidos")).toBeInTheDocument());
    expect(patched("vd")).toEqual([]);
    expect(screen.getByText("Vitamina D (25-OH) conferido. 1 de 2 conferidos.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Valor")).toHaveValue("2,1")); // foi para o próximo
  });

  it("corrigir grava só o que mudou e mostra o erro da unidade no campo", async () => {
    const vd = obs("vd", { review_reasons: ["unit_unknown"], unit: "ng/ml" });
    setup([vd]);
    const unit = await screen.findByLabelText("Unidade");
    routes["PATCH /api/v1/observations/vd"] = (body) =>
      (body as { unit?: string }).unit === "nmol/L"
        ? json(422, { title: "Dados inválidos", status: 422, errors: [{ field: "unit", code: "unit_unknown" }] })
        : json(200, { ...vd, ...(body as object), review_reasons: [], corrected_at: "2026-12-28T10:00:00Z" });
    fireEvent.change(unit, { target: { value: "nmol/L" } });
    fireEvent.click(screen.getByRole("button", { name: /^Confirmar/ }));
    expect(await screen.findByText("Esta unidade não é aceita para este exame.")).toBeInTheDocument();
    expect(unit).toHaveAttribute("aria-invalid", "true");

    fireEvent.change(unit, { target: { value: "ng/mL" } });
    fireEvent.change(screen.getByLabelText("Valor"), { target: { value: "16" } });
    fireEvent.submit(screen.getByLabelText("Valor").closest("form")!); // Enter no campo
    await waitFor(() => expect(screen.getByText("1 de 1 conferidos")).toBeInTheDocument());
    expect(patched("vd").at(-1)).toEqual({ value_num: 16, unit: "ng/mL" });
    expect(screen.getAllByRole("button", { name: "Salvar revisão" })[0]).toBeEnabled();
  });

  it("número que não é número não sai do navegador", async () => {
    setup([obs("vd", { review_reasons: ["ocr"] })]);
    fireEvent.change(await screen.findByLabelText("Valor"), { target: { value: "l8" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirmar" }));
    expect(await screen.findByText(/Digite o número como está no laudo/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
  });

  it("exame não reconhecido pede o analito; Não consigo ler deixa o valor fora", async () => {
    const solto = obs("solto", {
      analyte_slug: null,
      analyte_name: null,
      category: null,
      name_text: "Mg sérico",
      unit: "mEq/L",
      review_reasons: ["unmatched"],
    });
    const outro = obs("outro", { review_reasons: ["value_not_in_source"] });
    setup([solto, outro]);
    const which = await screen.findByLabelText("Qual exame é este?");
    fireEvent.click(screen.getByRole("button", { name: "Confirmar 18 mEq/L" }));
    expect(await screen.findByText(/Escolha qual exame é este/)).toBeInTheDocument();
    routes["PATCH /api/v1/observations/solto"] = (body) =>
      json(200, { ...solto, ...(body as object), analyte_name: "Magnésio", review_reasons: [] });
    fireEvent.change(which, { target: { value: "magnesio" } });
    expect(screen.getByLabelText("Unidade")).toHaveValue("mEq/L"); // a unidade do laudo vale para o analito escolhido
    fireEvent.click(screen.getByRole("button", { name: "Confirmar 18 mEq/L" }));
    await waitFor(() => expect(patched("solto")).toEqual([{ analyte_slug: "magnesio" }]));

    routes["PATCH /api/v1/observations/outro"] = (body) =>
      json(200, { ...outro, ...(body as object), value_num: null, review_reasons: ["value_not_in_source"] });
    fireEvent.click(await screen.findByRole("button", { name: "Não consigo ler" }));
    await waitFor(() => expect(patched("outro")).toEqual([{ value_num: null }]));
    const list = screen.getByRole("list", { name: "Valores para conferir" });
    expect(within(list).getByText("Fora das análises")).toBeInTheDocument();
  });

  it("data da coleta entra na fila e salvar a revisão confirma o exame", async () => {
    setup([obs("vd", { review_reasons: ["ocr"] })], { collected_at: null, review_reasons: ["collected_at_missing"] });
    const date = await screen.findByLabelText("Data da coleta (como está no laudo)");
    routes["PATCH /api/v1/exams/e1"] = (body) =>
      json(200, {
        id: "e1",
        document_id: "d1",
        lab_name: "Laboratório Vida Clara",
        collected_at: (body as { collected_at: string }).collected_at,
        status: "review",
        review_reasons: [],
        results: 1,
        to_review: 1,
        created_at: "2026-12-14T10:00:00Z",
        confirmed_at: null,
        observations: [],
      });
    fireEvent.change(date, { target: { value: "2026-12-11" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirmar a data" }));
    await waitFor(() => expect(screen.getByText("1 de 2 conferidos")).toBeInTheDocument());
    expect(calls.find((c) => c.method === "PATCH" && c.path === "/api/v1/exams/e1")?.body).toEqual({
      collected_at: "2026-12-11",
    });

    fireEvent.click(await screen.findByRole("button", { name: "Confirmar 18 ng/mL" }));
    routes["POST /api/v1/exams/e1/confirm"] = () => json(200, { exam: {}, confirmed: 1, skipped: 0 });
    const save = screen.getAllByRole("button", { name: "Salvar revisão" })[0];
    await waitFor(() => expect(save).toBeEnabled());
    fireEvent.click(save);
    await waitFor(() => expect(push).toHaveBeenCalledWith("/exames/e1"));
  });

  it("sem o PDF a revisão continua e avisa", async () => {
    setup([obs("vd", { review_reasons: ["ocr"] })]);
    routes["GET /api/v1/documents/d1/content"] = () => new Response(null, { status: 404 });
    expect(await screen.findAllByText(/Não foi possível abrir o laudo aqui/)).not.toHaveLength(0);
    expect(screen.getByLabelText("Valor")).toBeInTheDocument();
  });
});
