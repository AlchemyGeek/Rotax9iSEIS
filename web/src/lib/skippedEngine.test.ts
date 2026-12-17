import { describe, it, expect } from "vitest";
import { engineLine, engineRunLabel, includeOutcomeMessage } from "./skippedEngine";
import type { ExclusionEntry } from "../types/contract";

const e = (x: Partial<ExclusionEntry>) =>
  ({ filename: "f.csv#s1", source: "auto", reason: "no airborne phase detected", category: "ground_session",
     excluded_at: "", user_override: false, ...x }) as ExclusionEntry;

describe("a skipped ground session says why (#8)", () => {
  it("tells engine-off apart from no engine data", () => {
    expect(engineLine(e({ engine_ran: false, engine_data: true, max_rpm: 0 }))).toBe("Engine not running (RPM never above 500)");
    expect(engineLine(e({ engine_ran: false, engine_data: false }))).toBe("No RPM recorded — engine state unknown");
  });

  it("still describes an engine run kept skipped (the pilot's own entry)", () => {
    expect(engineLine(e({ engine_ran: true, engine_run_min: 8, max_rpm: 3537, engine_data: true })))
      .toBe("Engine ran 8 min · peak 3,537 rpm");
  });

  it("says nothing when the server couldn't open the log", () => {
    expect(engineLine(e({}))).toBeNull();
  });
});

describe("a Ground session row says whether the engine ran (#8)", () => {
  it("gives minutes, under a minute, or engine off", () => {
    expect(engineRunLabel(8.2)).toBe("engine ran 8 min");
    expect(engineRunLabel(0.4)).toBe("engine ran < 1 min");
    expect(engineRunLabel(0)).toBe("engine not running");
    expect(engineRunLabel(null)).toBe("no RPM recorded");
  });
});

describe("Include says what happened when it filed nothing (review R02)", () => {
  it("names the recovery path for each outcome", () => {
    expect(includeOutcomeMessage("f#s05", "needs_upload")).toContain("Upload the file again");
    expect(includeOutcomeMessage("f#s05", "changed")).toContain("different recording");
    expect(includeOutcomeMessage("f#s05", "not_filed")).toContain("couldn't be filed");
    expect(includeOutcomeMessage("f#s05", "filed")).toBeNull();
  });
});

describe("a few seconds of running is not 'engine off' (review F03)", () => {
  it("reads < 1 min for 1, 2 and 3 s", () => {
    for (const s of [1, 2, 3]) {
      expect(engineRunLabel(Math.round((s / 60) * 100) / 100)).toBe("engine ran < 1 min");    // 0.02, 0.03, 0.05
      expect(engineLine(e({ engine_ran: true, engine_run_min: Math.round((s / 60) * 100) / 100, engine_data: true })))
        .toBe("Engine ran < 1 min");
    }
  });
});
