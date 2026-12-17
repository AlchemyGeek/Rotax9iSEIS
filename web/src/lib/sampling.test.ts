import { describe, it, expect } from "vitest";
import { samplingRate, samplingText, samplingTitle } from "./sampling";

describe("how a recording was sampled (#8)", () => {
  it("says the rate as a pilot reads it", () => {
    expect(samplingRate(5)).toBe("every 5 s");
    expect(samplingRate(1)).toBe("every 1 s");
    expect(samplingRate(0.25)).toBe("4 times a second");
    expect(samplingRate(0.1)).toBe("10 times a second");
    expect(samplingRate(1.2)).toBe("every 1.2 s");
  });

  it("adds the 1-second grid and how much of it was filled in", () => {
    expect(samplingText({ interval_s: 5, grid_s: 1, filled_share: 0.8 })).toBe("Logged every 5 s · on a 1 s grid, 80% filled in");
    expect(samplingText({ interval_s: 1, grid_s: null, filled_share: null })).toBe("Logged every 1 s");
    expect(samplingText({ interval_s: 5, samples: 232, grid_s: 1, filled_share: 0.8 }))
      .toBe("Logged every 5 s (232 rows) · on a 1 s grid, 80% filled in");
    expect(samplingText(undefined)).toBeNull();
    expect(samplingText({ interval_s: null, grid_s: null, filled_share: null })).toBeNull();
  });

  it("warns that a coarse log can miss short events", () => {
    expect(samplingTitle({ interval_s: 5, grid_s: 1, filled_share: 0.8 })).toContain("shorter than that may not appear");
    expect(samplingTitle({ interval_s: 0.25, grid_s: 1, filled_share: 0 })).not.toContain("may not appear");
  });
});
