import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push }),
  usePathname: () => "/",
}));

import { SearchBox } from "./search-box";
import { normalize, searchAnalytes, searchExams } from "@/lib/search";
import { resetSessionForTests, setSession } from "@/lib/api/session";

/* Fase 5, PR 9 (D4): busca nos exames e laudos da pessoa (Penpot: Busca / Aberta / Desktop). */

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" },
  });

const ref = (slug: string, name: string, category: string, unit: string) => ({
  slug,
  name,
  category,
  canonical_unit: unit,
  decimals: 0,
  critical_low: null,
  critical_high: null,
});
const mine = (a: ReturnType<typeof ref>, value: string, status: string | null, synonyms: string[] = []) => ({
  analyte: a,
  collections: 3,
  last_collected_at: "2026-12-12",
  last_status: status,
  last_value: value,
  last_value_qualifier: null,
  synonyms,
});
const MINE = {
  analytes: [
    mine(ref("ldl", "LDL colesterol", "lipidios", "mg/dL"), "140", "attention", ["Colesterol LDL"]),
    mine(ref("hdl", "HDL colesterol", "lipidios", "mg/dL"), "52", "normal", ["Colesterol HDL"]),
    mine(ref("glicose", "Glicose em jejum", "glicose", "mg/dL"), "91", "normal", ["Glicemia"]),
    mine(ref("vitamina-d", "Vitamina D (25-OH)", "vitaminas", "ng/mL"), "18", "abnormal", ["Calcidiol"]),
  ],
};
const exam = (id: string, lab: string | null, day: string | null, status = "ready") => ({
  id,
  lab_name: lab,
  collected_at: day,
  confirmed_at: null,
  created_at: "2026-12-12T10:00:00Z",
  critical: 0,
  document_id: `d-${id}`,
  results: 18,
  review_reasons: [],
  status,
  to_review: 0,
});
const EXAMS = {
  exams: [exam("e1", "Laboratório Vida Clara", "2026-12-12"), exam("e2", "Lab Centro", "2025-03-10", "review")],
  next_before: null,
};

let calls: string[] = [];

beforeEach(() => {
  resetSessionForTests();
  setSession("tok", 600);
  push.mockReset();
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
      const path = new URL(request.url).pathname;
      calls.push(path);
      if (path === "/api/v1/analytes/mine") return json(200, MINE);
      if (path === "/api/v1/exams") return json(200, EXAMS);
      throw new Error(`rota inesperada ${path}`);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("busca: regras", () => {
  it("sem acento, sem maiúsculas, pelo nome, sinônimo e identificador; começo do nome primeiro", () => {
    expect(normalize("  Glicêmia   EM Jejum ")).toBe("glicemia em jejum");
    const names = (q: string) => searchAnalytes(MINE.analytes, q).map((a) => a.analyte.name);
    expect(names("ldl")).toEqual(["LDL colesterol"]);
    expect(names("colesterol")).toEqual(["HDL colesterol", "LDL colesterol"]);
    expect(names("GLICEMIA")).toEqual(["Glicose em jejum"]);
    expect(names("25")).toEqual(["Vitamina D (25-OH)"]);
    expect(names("vitamina d")).toEqual(["Vitamina D (25-OH)"]);
    expect(names("   ")).toEqual([]);
    expect(names("xyz")).toEqual([]);
  });

  it("laudos pelo laboratório e pela data", () => {
    const ids = (q: string) => searchExams(EXAMS.exams, q).map((e) => e.id);
    expect(ids("vida")).toEqual(["e1"]);
    expect(ids("lab")).toEqual(["e1", "e2"]);
    expect(ids("dez 2026")).toEqual(["e1"]);
    expect(ids("10/03/2025")).toEqual(["e2"]);
    expect(ids("2025-03")).toEqual(["e2"]);
  });
});

describe("busca: campo", () => {
  it("carrega no primeiro foco, agrupa, anda com as setas e abre com Enter", async () => {
    render(<SearchBox />);
    const input = screen.getByRole("combobox", { name: "Buscar exame ou resultado" });
    expect(calls).toEqual([]);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "colesterol" } });
    const list = await screen.findByRole("listbox", { name: "Sugestões da busca" });
    const group = within(list).getByRole("group", { name: "EXAMES" });
    const options = within(group).getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual([
      "HDL colesterolLipídios · 52 mg/dL · 12 dez 2026Normal",
      "LDL colesterolLipídios · 140 mg/dL · 12 dez 2026Atenção",
    ]);
    expect(input).toHaveAttribute("aria-expanded", "true");
    expect(input).toHaveAttribute("aria-activedescendant", options[0].id);
    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(input).toHaveAttribute("aria-activedescendant", options[1].id);
    expect(options[1]).toHaveAttribute("aria-selected", "true");
    fireEvent.keyDown(input, { key: "ArrowDown" }); // volta ao primeiro
    expect(input).toHaveAttribute("aria-activedescendant", options[0].id);
    fireEvent.keyDown(input, { key: "ArrowUp" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(push).toHaveBeenCalledWith("/exames/analito/ldl");
    expect(calls).toEqual(["/api/v1/analytes/mine", "/api/v1/exams"]);
  });

  it("laudos, nada encontrado, Esc fecha e o clique abre", async () => {
    render(<SearchBox />);
    const input = screen.getByRole("combobox");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "lab" } });
    const laudos = await screen.findByRole("group", { name: "LAUDOS" });
    expect(within(laudos).getByText("Coleta em 10 mar 2025 · 18 resultados · a revisar")).toBeInTheDocument();
    fireEvent.keyDown(input, { key: "Escape" });
    expect(input).toHaveAttribute("aria-expanded", "false");
    fireEvent.change(input, { target: { value: "xyz" } });
    expect(await screen.findByText("Nada encontrado para “xyz” nos seus exames.")).toBeInTheDocument();
    fireEvent.change(input, { target: { value: "vida" } });
    fireEvent.click(await screen.findByRole("option", { name: /Laboratório Vida Clara/ }));
    expect(push).toHaveBeenCalledWith("/exames/e1");
  });
});
