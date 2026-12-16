import { describe, expect, it } from "vitest";
import { insightsCell, noEventsCell } from "./flightEventCounts";
import type { FlightTableRow } from "../types/contract";

function row(extra: Partial<FlightTableRow>): FlightTableRow {
  return {
    flight_id: "f1", date: "2026-10-16", airport: "XAA1", duration_min: 60, engine_hours: 100,
    insight_count: 3, worst_severity: "limit", in_baselines: true, status: "analyzed", ...extra,
  } as FlightTableRow;
}

describe("Flights → Insights column (Spec 03 v0.43 §5.1)", () => {
  it("shows the worst severity's events, info left out, with the breakdown in the tooltip", () => {
    // One limit event beyond the filter, one within it (watch), and an info band insight.
    const c = insightsCell(row({ event_counts: { limit: 1, watch: 1 } }));
    expect(c).toEqual({ severity: "limit", count: 1, tooltip: "1 limit event · 1 watch event" });
  });

  it("counts every event at the worst severity", () => {
    expect(insightsCell(row({ event_counts: { warning: 3, watch: 2 } }))).toEqual(
      { severity: "warning", count: 3, tooltip: "3 warning events · 2 watch events" });
  });

  it("shows nothing when the flight has only info insights", () => {
    expect(insightsCell(row({ insight_count: 1, worst_severity: "info", event_counts: {} }))).toBeNull();
  });

  it("falls back to the insight count on a row without event_counts, never for info", () => {
    expect(insightsCell(row({ insight_count: 2, worst_severity: "watch" }))?.count).toBe(2);
    expect(insightsCell(row({ insight_count: 2, worst_severity: "info" }))).toBeNull();
  });
});

describe("noEventsCell (#8)", () => {
  it("tells info-only, no findings and not assessed apart", () => {
    expect(noEventsCell(row({ flight_id: "f", insight_count: 1, worst_severity: "info", event_counts: {} }))).toEqual(
      { text: "info", tooltip: "1 informational insight — no event at a limit. Open the flight to read it." });
    expect(noEventsCell(row({ flight_id: "f", insight_count: 0, event_counts: {} })).text).toBe("none");
    expect(noEventsCell(row({ flight_id: null, insight_count: null })).text).toBe("—");
  });
});
