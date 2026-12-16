import { describe, it, expect } from "vitest";
import { engineLine, skippedBadge } from "./skippedEngine";
import type { ExclusionEntry } from "../types/contract";

const e = (x: Partial<ExclusionEntry>) =>
  ({ filename: "f.csv#s1", source: "auto", reason: "no airborne phase detected", category: "ground_session",
     excluded_at: "", user_override: false, ...x }) as ExclusionEntry;

describe("skipped ground sessions say whether the engine ran (#8)", () => {
  it("names a ground run and gives its length and peak rpm", () => {
    const run = e({ engine_ran: true, engine_run_min: 8, max_rpm: 3537, engine_data: true });
    expect(skippedBadge(run, "Ground session")).toBe("Ground run");
    expect(engineLine(run)).toBe("Engine ran 8 min · peak 3,537 rpm");
  });

  it("tells engine-off apart from no engine data", () => {
    expect(engineLine(e({ engine_ran: false, engine_data: true, max_rpm: 0 }))).toBe("Engine not running");
    expect(engineLine(e({ engine_ran: false, engine_data: false }))).toBe("No engine data — avionics on, engine off");
    expect(skippedBadge(e({ engine_ran: false, engine_data: false }), "Ground session")).toBe("Ground session");
  });

  it("says nothing when the server couldn't open the log", () => {
    expect(engineLine(e({}))).toBeNull();
    expect(skippedBadge(e({ category: "short_flight", engine_ran: true }), "Short flight")).toBe("Short flight");
  });
});
