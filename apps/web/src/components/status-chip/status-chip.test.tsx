import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { StatusChip } from "./status-chip";

afterEach(cleanup);

describe("StatusChip", () => {
  it("mostra o texto do estado, não só a cor", () => {
    render(<StatusChip status="attention" />);
    expect(screen.getByText("Atenção")).toBeDefined();
  });

  it("aceita um rótulo próprio", () => {
    render(<StatusChip status="normal" label="Bom" />);
    expect(screen.getByText("Bom")).toBeDefined();
  });

  it("tem o selo Sem faixa, que nunca é normal", () => {
    const { container } = render(<StatusChip status="no_range" />);
    expect(screen.getByText("Sem faixa")).toBeDefined();
    expect(container.querySelector("[data-status=no_range]")?.className).toContain("bg-subtle");
  });

  it("esconde o ícone dos leitores de tela", () => {
    const { container } = render(<StatusChip status="critical" />);
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });
});
