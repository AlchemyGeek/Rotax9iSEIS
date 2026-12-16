import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, it, expect, vi } from "vitest";

// D21 (issue #3): a log not analysed yet shows the date the engine gave it.
// A SkyView file name's date is the day the log was downloaded, so it is
// labelled as such; a session's own date (the scan found it) is not.

const SKYVIEW = "2026-12-12-N000DY-SN00001-17.6.0.30385-USER_LOG_DATA.csv";
const row = (over: Record<string, unknown>) => ({
  flight_id: null, airport: "—", duration_min: null, engine_hours: null, insight_count: null,
  worst_severity: null, in_baselines: null, log_folder: "/logs", ...over,
});

vi.mock("../lib/engineClient", () => {
  const overrides: Record<string, unknown> = {
    getActiveWorkspace: async () => ({
      active: true, manifest: { id: "ws", name: "W", engine_model: "912iS", log_folders: [{ path: "/logs", reachable: true }] },
    }),
    listFlightsWithStatus: async () => ({ rows: [
      row({ source_key: "k1", date: "2026-12-11", date_basis: null, status: "needs_analysis", filename: `${SKYVIEW}#s02` }),
      row({ source_key: "k2", date: "2026-12-12", date_basis: "download", status: "needs_analysis", filename: `${SKYVIEW}#s03` }),
      row({ source_key: "k3", date: "2026-12-12", date_basis: "download", status: "unreadable",
            unreadable_reason: "Couldn't be read.", filename: SKYVIEW.replace("12-12-", "12-15-") }),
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

describe("Flights — dates of logs not analysed yet (D21)", () => {
  it("labels a SkyView download date, and only that", async () => {
    render(<MemoryRouter initialEntries={["/flights"]}><Flights /></MemoryRouter>);
    const pending = await screen.findAllByTestId("pending-row");
    const own = pending.find((r) => r.textContent?.includes("#s02"))!;
    const downloaded = pending.find((r) => r.textContent?.includes("#s03"))!;
    expect(own.textContent).toContain("2026-12-11");
    expect(own.querySelector("[data-testid=download-date]")).toBeNull();
    const label = downloaded.querySelector("[data-testid=download-date]")!;
    expect(label.textContent).toBe("2026-12-12 downloaded");
    expect(label.getAttribute("title")).toContain("not the date it was flown");
    const unreadable = await screen.findByTestId("unreadable-row");
    expect(unreadable.querySelector("[data-testid=download-date]")?.textContent).toBe("2026-12-12 downloaded");
  });
});
