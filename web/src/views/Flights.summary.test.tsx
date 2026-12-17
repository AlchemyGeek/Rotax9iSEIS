import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, it, expect, vi } from "vitest";

// #8: the Flights list names the hour meter it shows (one decimal, an
// estimated end marked), says "info" / "none" rather than a bare dash,
// and offers "Add recording name".

const row = (over: Record<string, unknown>) => ({
  airport: "—", duration_min: 23.2, insight_count: 0, worst_severity: null, event_counts: {},
  in_baselines: true, status: "analyzed", log_folder: "/logs", ...over,
});

vi.mock("../lib/engineClient", () => {
  const overrides: Record<string, unknown> = {
    getActiveWorkspace: async () => ({
      active: true, manifest: { id: "ws", name: "W", engine_model: "912iS", log_folders: [{ path: "/logs", reachable: true }] },
    }),
    listFlightsWithStatus: async () => ({ rows: [
      row({ flight_id: "f_sky", date: "2026-11-28", engine_hours: 293, filename: "sky.csv#s22", insight_count: 1,
            worst_severity: "info", meter: { meter: "tach", label: "Tach", start: 292.7, end: 293, primary: true, end_estimated: false, end_rejected: false } }),
      row({ flight_id: "f_g3x", date: "2026-01-01", engine_hours: 20.3, filename: "log_20260101_120000_TEST.csv",
            meter: { meter: "engine", label: "Engine", start: 20.1, end: 20.3, primary: true, end_estimated: true, end_rejected: false } }),
      row({ flight_id: "f_old", date: "2025-06-01", engine_hours: 100, filename: "log_20250601_120000_TEST.csv" }),
      row({ flight_id: "f_run", date: "2025-05-01", engine_hours: 99, filename: "log_20250501_120000_TEST.csv",
            status: "ground_session", in_baselines: null, reference_eligible: false, engine_run_min: 8.2 }),
    ] }),
    listExclusions: async () => ({ entries: [], summary: {} }),
    getImportInfo: async () => ({ imported: false }),
    getScanProgress: async () => ({ active: false }),
  };
  const client = new Proxy(overrides, {
    get: (target, prop: string) => target[prop] ?? (async () => { throw new Error(`unmocked ${prop}`); }),
  });
  return { getEngineClient: () => client };
});

import { Flights } from "./Flights";

describe("Flights — the flight summary (#8)", () => {
  it("names the meter, keeps the decimal and marks an estimated end", async () => {
    render(<MemoryRouter initialEntries={["/flights"]}><Flights /></MemoryRouter>);
    const meters = (await screen.findAllByTestId("flight-meter")).map((e) => e.textContent?.trim());
    expect(meters.sort()).toEqual(["· Engine ≈20.3", "· Tach 293.0"].sort());
    expect(document.body.textContent).toContain("100.0 h");            // an analysis stored before 1.3.1
  });

  it("says info or none, not a bare dash, and offers to name a recording", async () => {
    render(<MemoryRouter initialEntries={["/flights"]}><Flights /></MemoryRouter>);
    const cells = (await screen.findAllByTestId("flight-insights-none")).map((e) => e.textContent);
    expect(cells.sort()).toEqual(["info", "none", "none", "none"]);
    expect(screen.getAllByText("Add recording name").length).toBeGreaterThan(0);
  });

  it("shows a ground run as never reference data, with no toggle (review R07)", async () => {
    render(<MemoryRouter initialEntries={["/flights"]}><Flights /></MemoryRouter>);
    const cell = await screen.findByTestId("reference-ineligible");
    expect(cell.textContent).toBe("—");
    expect(cell.getAttribute("title")).toContain("never reference data");
    expect((await screen.findByTestId("ground-engine")).textContent).toBe("engine ran 8 min");
  });
});
