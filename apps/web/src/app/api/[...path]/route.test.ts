import { describe, expect, it } from "vitest";

import * as route from "./route";

describe("rota /api/[...path]", () => {
  it("repassa todos os métodos que o cliente usa", () => {
    // Sem a exportação, o Next responde 405 e a chamada nunca chega à API (a revisão não gravava correções).
    for (const method of ["GET", "POST", "PUT", "PATCH", "DELETE"]) {
      expect(typeof (route as Record<string, unknown>)[method], method).toBe("function");
    }
  });
});
