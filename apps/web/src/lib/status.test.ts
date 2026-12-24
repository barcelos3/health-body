import { describe, expect, it } from "vitest";
import { statusFromScore } from "./status";

describe("statusFromScore", () => {
  it.each([
    [100, "normal"],
    [80, "normal"],
    [79, "attention"],
    [60, "attention"],
    [59, "abnormal"],
    [40, "abnormal"],
    [39, "critical"],
    [0, "critical"],
  ])("nota %i é %s", (score, expected) => {
    expect(statusFromScore(score)).toBe(expected);
  });

  it.each([-1, 101, Number.NaN])("rejeita %s", (score) => {
    expect(() => statusFromScore(score)).toThrow(RangeError);
  });
});
