import { describe, expect, it } from "vitest";
import { formatEta } from "./formatEta";

describe("formatEta", () => {
  it("handles null, short and ranged ETAs", () => {
    expect(formatEta(null)).toBe("Waiting for a counter to open");
    expect(formatEta({ position: 1, p10_min: 0, p50_min: 2, p90_min: 4 })).toBe("< 5 min");
    expect(formatEta({ position: 4, p10_min: 12, p50_min: 16, p90_min: 20 })).toBe("12–20 min");
  });
});
