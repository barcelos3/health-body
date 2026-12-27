import { describe, expect, it } from "vitest";

import { formatDate, formatDayTime, formatIsoDay, timeAgo } from "./format";

const now = new Date(2026, 11, 27, 15, 0);

describe("datas em pt-BR", () => {
  it("data curta como no Penpot", () => {
    expect(formatDate(new Date(2026, 11, 12, 10).toISOString())).toBe("12 dez 2026");
    expect(formatIsoDay("1988-03-14")).toBe("14 mar 1988");
  });

  it("dia e hora relativos a hoje", () => {
    expect(formatDayTime(new Date(2026, 11, 27, 9, 12).toISOString(), now)).toBe("hoje, 09:12");
    expect(formatDayTime(new Date(2026, 11, 26, 18, 5).toISOString(), now)).toBe("ontem, 18:05");
    expect(formatDayTime(new Date(2026, 11, 12, 14, 3).toISOString(), now)).toBe("12 dez, 14:03");
    expect(formatDayTime(new Date(2025, 0, 2, 8, 0).toISOString(), now)).toBe("2 jan 2025, 08:00");
  });

  it("tempo decorrido", () => {
    expect(timeAgo(new Date(2026, 11, 27, 14, 59, 30).toISOString(), now)).toBe("agora");
    expect(timeAgo(new Date(2026, 11, 25, 15, 0).toISOString(), now)).toBe("há 2 dias");
    expect(timeAgo(new Date(2026, 8, 20).toISOString(), now)).toBe("há 3 meses");
    expect(timeAgo(new Date(2026, 11, 6).toISOString(), now)).toBe("há 3 semanas");
  });
});
