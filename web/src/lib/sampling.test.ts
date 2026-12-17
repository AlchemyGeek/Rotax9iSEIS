import { describe, it, expect } from "vitest";
import { reducedSampling, samplingRate, samplingText, samplingTitle } from "./sampling";

describe("how a recording was sampled (#8)", () => {
  it("says the rate as a pilot reads it", () => {
    expect(samplingRate(5)).toBe("every 5 s");
    expect(samplingRate(1)).toBe("every 1 s");
    expect(samplingRate(0.25)).toBe("4 times a second");
    expect(samplingRate(0.1)).toBe("10 times a second");
    expect(samplingRate(1.2)).toBe("every 1.2 s");
  });

  it("a slow log: the grid and how much of it was filled in", () => {
    expect(samplingText({ interval_s: 5, samples: 232, grid_s: 1, filled_share: 0.8 }))
      .toBe("Logged every 5 s (232 rows) · on a 1 s grid, 80% filled in");
    expect(samplingText({ interval_s: 1, grid_s: null, filled_share: null })).toBe("Logged every 1 s");
    expect(samplingText(undefined)).toBeNull();
    expect(samplingText({ interval_s: null, grid_s: null, filled_share: null })).toBeNull();
  });

  it("warns that a coarse log can miss short events", () => {
    expect(samplingTitle({ interval_s: 5, grid_s: 1, filled_share: 0.8 })).toContain("shorter than that may not appear");
  });
});

describe("a log faster than the analysis (review H01)", () => {
  it.each([[0.25, "4 times a second", 4000], [0.1, "10 times a second", 1000]])(
    "%s s: says the analysis keeps 1 sample per second", (iv, rate, rows) => {
      const s = { interval_s: iv, samples: rows, grid_s: 1, filled_share: 0 };
      expect(reducedSampling(s)).toBe(true);
      expect(samplingText(s)).toBe(`Logged ${rate} (${rows.toLocaleString("en-US")} rows) · analysed at 1 sample per second`);
      expect(samplingTitle(s)).toContain("keeps one observation per second");
      expect(samplingTitle(s)).not.toContain("filled in");          // a zero filled share is not "all kept"
    });

  it("keeps interpolation separate from reduction", () => {
    const s = { interval_s: 0.25, samples: 4000, grid_s: 1, filled_share: 0.05 };
    expect(samplingText(s)).toBe("Logged 4 times a second (4,000 rows) · analysed at 1 sample per second · 5% of seconds filled in");
    expect(samplingTitle(s)).toContain("keeps one observation per second");
    expect(samplingTitle(s)).toContain("filled in");
  });
});

describe("invalid intervals show nothing (review H03)", () => {
  it.each([0, -1, Infinity, NaN])("%s", (iv) => {
    expect(samplingText({ interval_s: iv, samples: 3, grid_s: 1, filled_share: 0 })).toBeNull();
    expect(samplingTitle({ interval_s: iv, samples: 3, grid_s: 1, filled_share: 0 })).toBe("");
  });
});
