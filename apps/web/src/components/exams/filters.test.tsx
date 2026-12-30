import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE } from "@/components/auth/test-fixtures";

const replace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push: vi.fn() }),
  usePathname: () => "/exames",
}));

import { ExamsPage } from "./exams-page";
import { resetSessionForTests, setSession } from "@/lib/api/session";
import { STEP_LABELS, documentStatus, stepView } from "@/lib/documents/labels";
import { activeCount, apiFilters, filtersQuery, monthsAgo, NO_FILTERS, parseFilters } from "@/lib/exams/filters";

/* Fase 5, PR 10: filtros da lista de Exames na URL (D10) e a etapa da leitura em Documentos (D12). */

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

const exam = (id: string, lab: string, day: string) => ({
  id,
  lab_name: lab,
  collected_at: day,
  confirmed_at: null,
  created_at: "2026-12-12T10:00:00Z",
  critical: 0,
  document_id: `d-${id}`,
  results: 10,
  review_reasons: [],
  status: "ready",
  to_review: 0,
});
const ALL = [exam("a", "Laboratório Vida Clara", "2026-12-12"), exam("b", "Lab Centro", "2025-03-10")];

let calls: string[] = [];

beforeEach(() => {
  resetSessionForTests();
  setSession("tok", 600);
  replace.mockReset();
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
      const url = new URL(request.url);
      if (url.pathname === "/api/v1/me") return json(200, ME);
      if (url.pathname === "/api/v1/exams") {
        calls.push(url.search);
        const lab = url.searchParams.get("lab");
        const exams = lab ? ALL.filter((e) => e.lab_name.includes(lab)) : ALL;
        return json(200, { exams: url.searchParams.get("out_of_range") ? [] : exams, next_before: null });
      }
      throw new Error(`rota inesperada ${url.pathname}`);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("filtros: regras", () => {
  it("lê e escreve a URL, ignora valores estranhos e conta os ativos", () => {
    expect(parseFilters({})).toEqual(NO_FILTERS);
    const f = parseFilters({ periodo: "6m", laboratorio: " Lab Centro ", fora: "1" });
    expect(f).toEqual({ period: "6m", lab: "Lab Centro", outOfRange: true });
    expect(filtersQuery(f)).toBe("?periodo=6m&laboratorio=Lab+Centro&fora=1");
    expect(filtersQuery(NO_FILTERS)).toBe("");
    expect(parseFilters({ periodo: "10a", fora: "sim", laboratorio: "" })).toEqual(NO_FILTERS);
    expect(parseFilters({ periodo: "1a" }).period).toBe("1y");
    expect(activeCount(f)).toBe(3);
  });

  it("período vira a data inicial da coleta, sem pular o fim do mês", () => {
    expect(monthsAgo(6, new Date(2026, 11, 30))).toBe("2026-06-30");
    expect(monthsAgo(6, new Date(2026, 7, 31))).toBe("2026-02-28");
    expect(monthsAgo(12, new Date(2026, 11, 12))).toBe("2025-12-12");
    expect(apiFilters({ period: "1y", lab: "Vida", outOfRange: true }, new Date(2026, 11, 12))).toEqual({
      from: "2025-12-12",
      lab: "Vida",
      out_of_range: true,
    });
    expect(apiFilters(NO_FILTERS)).toEqual({});
  });
});

describe("filtros: tela", () => {
  it("começa pela URL, troca o filtro, atualiza a URL e limpa", async () => {
    render(<ExamsPage initial={{ period: "all", lab: "Lab Centro", outOfRange: false }} />);
    const list = await screen.findByRole("list", { name: "Laudos lidos" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(1);
    expect(calls[0]).toContain("lab=Lab%20Centro");
    const filters = screen.getByRole("group", { name: "Filtros" });
    const lab = await within(filters).findByRole("combobox", { name: "Laboratório" });
    await waitFor(() => expect(within(lab).getAllByRole("option")).toHaveLength(3));
    expect(screen.getByText(/· 1 filtro$/)).toBeInTheDocument();

    fireEvent.click(within(filters).getByRole("button", { name: "Fora da faixa" }));
    expect(replace).toHaveBeenLastCalledWith("/exames?laboratorio=Lab+Centro&fora=1", { scroll: false });
    expect(await screen.findByText("Nenhum laudo bate com esses filtros.")).toBeInTheDocument();
    expect(calls.at(-1)).toContain("out_of_range=true");

    fireEvent.click(within(screen.getByRole("group", { name: "Período" })).getByRole("button", { name: "6 meses" }));
    expect(replace).toHaveBeenLastCalledWith("/exames?periodo=6m&laboratorio=Lab+Centro&fora=1", { scroll: false });
    expect(calls.at(-1)).toMatch(/from=\d{4}-\d{2}-\d{2}/);

    fireEvent.click(screen.getAllByRole("button", { name: "Limpar filtros" })[0]);
    expect(replace).toHaveBeenLastCalledWith("/exames", { scroll: false });
    await waitFor(() =>
      expect(within(screen.getByRole("list", { name: "Laudos lidos" })).getAllByRole("listitem")).toHaveLength(2),
    );
  });
});

describe("etapa da leitura", () => {
  it("número e texto de cada etapa; Processando mostra a etapa", () => {
    expect(STEP_LABELS).toHaveLength(5);
    expect(stepView("checking")).toEqual({ n: 1, label: "Verificando o arquivo" });
    expect(stepView("reading_scans")).toEqual({ n: 2, label: "Lendo as páginas escaneadas" });
    expect(stepView("analyzing").n).toBe(4);
    expect(documentStatus({ status: "extracting", reject_reason: null, step: "extracting" }).detail).toBe(
      "Extraindo os resultados · etapa 3 de 5",
    );
    expect(documentStatus({ status: "extracting", reject_reason: null }).detail).toBe("Lendo o laudo");
  });
});
