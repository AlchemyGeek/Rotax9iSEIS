import { describe, it, expect } from "vitest";
import { hours, meterEnd, meterSpan, meterTitle } from "./hourMeters";

const tach = { meter: "tach", label: "Tach", start: 292.7, end: 293.0, primary: true, end_estimated: false, end_rejected: false };

describe("hour meters (#8)", () => {
  it("always keeps one decimal", () => {
    expect(hours(293)).toBe("293.0");
    expect(hours(null)).toBe("—");
  });

  it("names the meter, start to end", () => {
    expect(meterEnd(tach)).toBe("Tach 293.0");
    expect(meterSpan(tach)).toBe("Tach 292.7 → 293.0");
    expect(meterSpan({ meter: "airframe", label: "Airframe", start: 10.5, end: null, primary: false, end_estimated: false, end_rejected: false }))
      .toBe("Airframe 10.5 at start");
  });

  it("marks an estimated end", () => {
    const g3x = { meter: "engine", label: "Engine", start: 20.1, end: 20.3, primary: true, end_estimated: true, end_rejected: false };
    expect(meterEnd(g3x)).toBe("Engine ≈20.3");
    expect(meterTitle(g3x, "end")).toContain("estimated");
    expect(meterTitle(tach, "end")).not.toContain("estimated");
  });

  it("never fills a missing reading from the other end (#8 R04)", () => {
    const endOnly = { meter: "hobbs", label: "Hobbs", start: null, end: 384.0, primary: false, end_estimated: false, end_rejected: false };
    expect(meterSpan(endOnly)).toBe("Hobbs → 384.0");
    expect(meterTitle(endOnly, "span")).toContain("no reading at the start");
    const can = { meter: "engine_time", label: "CAN engine", start: 378.6, end: null, primary: false, end_estimated: false, end_rejected: false };
    expect(meterEnd(can)).toBe("CAN engine 378.6 at start");
  });

  it("says a rejected end was rejected, and shows no end (#8 R07)", () => {
    const reset = { meter: "tach", label: "Tach", start: 292.7, end: null, primary: true, end_estimated: false, end_rejected: true };
    expect(meterSpan(reset)).toBe("Tach 292.7 at start");
    expect(meterTitle(reset, "span")).toContain("rejected");
  });
});
