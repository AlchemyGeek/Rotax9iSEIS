import { describe, expect, it } from "vitest";
import { clipPhasesToWindow, LEGEND_ORDER, PHASE_ORDER, phaseLabel, presentPhases, totalsByPhase } from "./phases";

const seg = (phase: string, start_s: number, end_s: number) => ({ phase, start_s, end_s });

describe("presentPhases (issue #8, presentation only)", () => {
  it("shows WARMUP after the last airborne phase as cool-down", () => {
    const out = presentPhases([seg("WARMUP", 0, 100), seg("TAXI", 100, 120), seg("CLIMB", 130, 400),
      seg("LANDING_ROLL", 900, 910), seg("TAXI", 910, 960), seg("WARMUP", 960, 1000), seg("SHUTDOWN", 1000, 1010)]);
    expect(out.map((p) => p.phase)).toEqual(["WARMUP", "TAXI", "CLIMB", "LANDING_ROLL", "TAXI", "COOLDOWN", "SHUTDOWN"]);
  });
  it("keeps WARMUP between circuits (a later takeoff follows)", () => {
    const out = presentPhases([seg("LANDING_ROLL", 100, 110), seg("WARMUP", 110, 200), seg("TAXI", 200, 210),
      seg("TAKEOFF_ROLL", 210, 220), seg("CLIMB", 220, 300), seg("LANDING_ROLL", 600, 610), seg("WARMUP", 610, 700)]);
    expect(out.map((p) => p.phase)).toEqual(["LANDING_ROLL", "WARMUP", "TAXI", "TAKEOFF_ROLL", "CLIMB", "LANDING_ROLL", "COOLDOWN"]);
  });
  it("leaves a ground run unchanged and does not mutate its input", () => {
    const input = [seg("ENGINE_START", 0, 5), seg("WARMUP", 5, 300), seg("SHUTDOWN", 300, 310)];
    expect(presentPhases(input)).toBe(input);
    const flight = [seg("CLIMB", 0, 10), seg("WARMUP", 10, 20)];
    presentPhases(flight);
    expect(flight[1].phase).toBe("WARMUP");
  });
  it("is not a filterable engine phase", () => {
    expect(PHASE_ORDER).not.toContain("COOLDOWN");
    expect(LEGEND_ORDER).toContain("COOLDOWN");
    expect(phaseLabel("COOLDOWN")).toBe("cool-down");
  });
});


describe("cool-down review fixes", () => {
  it("C01: caption totals include cool-down alongside taxi", () => {
    const shown = presentPhases([seg("CLIMB", 0, 100), seg("LANDING_ROLL", 100, 110),
      seg("TAXI", 110, 170), seg("WARMUP", 170, 230)]);
    const totals = totalsByPhase(clipPhasesToWindow(shown, 110, 230));
    expect(totals).toEqual([{ phase: "TAXI", totalS: 60 }, { phase: "COOLDOWN", totalS: 60 }]);
  });
  it("C02: a WARMUP after shutdown and restart stays WARMUP", () => {
    const out = presentPhases([seg("LANDING_ROLL", 100, 110), seg("TAXI", 110, 150), seg("WARMUP", 150, 200),
      seg("SHUTDOWN", 200, 260), seg("ENGINE_START", 260, 262), seg("WARMUP", 262, 400)]);
    expect(out.map((p) => p.phase)).toEqual(["LANDING_ROLL", "TAXI", "COOLDOWN", "SHUTDOWN", "ENGINE_START", "WARMUP"]);
  });
  it("C02: a restart without a SHUTDOWN segment also ends cool-down", () => {
    const out = presentPhases([seg("CLIMB", 0, 100), seg("WARMUP", 100, 150), seg("ENGINE_START", 150, 152), seg("WARMUP", 152, 200)]);
    expect(out.map((p) => p.phase)).toEqual(["CLIMB", "COOLDOWN", "ENGINE_START", "WARMUP"]);
  });
});
