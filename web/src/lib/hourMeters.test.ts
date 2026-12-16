import { describe, it, expect } from "vitest";
import { hours, meterEnd, meterSpan, meterTitle } from "./hourMeters";

const tach = { meter: "tach", label: "Tach", start: 292.7, end: 293.0, end_estimated: false };

describe("hour meters (#8)", () => {
  it("always keeps one decimal", () => {
    expect(hours(293)).toBe("293.0");
    expect(hours(null)).toBe("—");
  });

  it("names the meter, start to end", () => {
    expect(meterEnd(tach)).toBe("Tach 293.0");
    expect(meterSpan(tach)).toBe("Tach 292.7 → 293.0");
    expect(meterSpan({ meter: "airframe", label: "Airframe", start: 10.5, end: null })).toBe("Airframe 10.5");
  });

  it("marks an estimated end", () => {
    const g3x = { meter: "engine", label: "Engine", start: 20.1, end: 20.3, end_estimated: true };
    expect(meterEnd(g3x)).toBe("Engine ≈20.3");
    expect(meterTitle(g3x, "end")).toContain("estimated");
    expect(meterTitle(tach, "end")).not.toContain("estimated");
  });
});
