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

  it("esconde o ícone dos leitores de tela", () => {
    const { container } = render(<StatusChip status="critical" />);
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });
});
