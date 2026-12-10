import { describe, expect, it } from "vitest";
import { metricLabel, panelLabel, trendsLabels } from "./trendsUnits";
import type { TrendsPanel } from "../types/contract";

// The take-off power time limit is named by the engine profile: the panel
// and its metrics carry the label, and the page shows it instead of the id.
describe("engine-supplied Trends labels", () => {
  const panels: TrendsPanel[] = [
    {
      panel: "limit:overboost", limit_id: "overboost", label: "Take-off power time limit (max continuous block)",
      metrics: [{ metric_id: "limit_overboost_block_s", role: "primary", worsening: "higher", phrasing: null,
        label: "longest block at take-off power" }],
    },
    {
      panel: "boost_power",
      metrics: [{ metric_id: "overboost_time", role: "primary", worsening: "higher", phrasing: null, label: "time at take-off power" }],
    },
  ];
  const labels = trendsLabels(panels);

  it("uses the profile's name for the limit panel and its metrics", () => {
    expect(panelLabel("limit:overboost", labels)).toBe("Limit: Take-off power time limit (max continuous block)");
    expect(metricLabel("limit_overboost_block_s", undefined, labels)).toBe("longest block at take-off power");
    expect(metricLabel("overboost_time", undefined, labels)).toBe("time at take-off power");
  });

  it("falls back to the id without a label", () => {
    expect(panelLabel("limit:overboost")).toBe("Limit: overboost");
    expect(metricLabel("overboost_time")).toBe("overboost time");
  });
});
