import { render, screen, fireEvent } from "@testing-library/react";
import { it, expect, vi } from "vitest";
import { EngineRpcError } from "../lib/engineClient";
import { LaneEvidencePanel, LaneSamplesPanel } from "./LaneEvidencePanel";

it("identifies the reporter and retrieves native samples for the selected window", async () => {
  const select = vi.fn();
  const laneSamples = vi.fn().mockResolvedValue({ total: 1, samples: [
    { elapsed_s: 12.25, rpm: 3450, volts_a: null, volts_b: 14, A: null, B: "00080001" },
  ] });
  const evidence = { source: "skyview_device_status" as const, outcome: "one" as const, recording_interval_s: .25,
    intervals: [{ lane_off: "A" as const, reported_by: "B" as const, start_utc: "2026-01-01T13:12:31.25Z",
      elapsed_s: 12.25, duration_s: .25, rows: 1, rpm_median: 3507.8, in_runup_band: true }] };
  const { rerender } = render(<LaneEvidencePanel evidence={evidence} select={select} openWindow={vi.fn()}
    startLocal="2026-01-01 08:12:19" tz="EST" />);
  expect(screen.getByText("08:12:31 EST · ~0.25 s · 3,508 RPM")).toBeTruthy();
  expect(screen.getByText("One lane detected.")).toBeTruthy();
  fireEvent.click(screen.getByText("Lane A off"));
  expect(select).toHaveBeenCalledWith(0);
  expect(laneSamples).not.toHaveBeenCalled();
  rerender(<LaneSamplesPanel client={{ laneSamples }} flightId="fixture" range={[2, 23]} close={vi.fn()} />);
  expect(await screen.findByText("00080001")).toBeTruthy();
  expect(laneSamples).toHaveBeenCalledWith("fixture", 2, 23, 0);
});

it.each([
  [new EngineRpcError("NOT_FOUND", "missing"), /Reconnect and sync/],
  [new EngineRpcError("BAD_PARAMS", "window"), /Invalid sample window/],
  [new Error("network"), /reopen the table to retry/],
] as const)("explains sample request failures (%s)", async (error, expected) => {
  const laneSamples = vi.fn().mockRejectedValue(error);
  render(<LaneSamplesPanel flightId="fixture" client={{ laneSamples }} range={[0, 10]} close={vi.fn()} />);
  expect(await screen.findByText(expected)).toBeTruthy();
});

it("keeps missing evidence distinct from incomplete coverage", () => {
  const openWindow = vi.fn();
  const evidence = { source: "skyview_device_status" as const, recording_interval_s: 1, intervals: [] };
  const { rerender } = render(<LaneEvidencePanel select={vi.fn()} openWindow={openWindow}
    evidence={{ ...evidence, outcome: "none" }} />);
  expect(screen.getByText("No check found.")).toBeTruthy();
  fireEvent.click(screen.getByText(/View evidence/));
  expect(openWindow).toHaveBeenCalledOnce();
  rerender(<LaneEvidencePanel select={vi.fn()} openWindow={openWindow}
    evidence={{ ...evidence, outcome: "unable_to_assess", reason: "status_unavailable" }} />);
  expect(screen.getByText(/Can’t tell — missing status/)).toBeTruthy();
});

it("shows the closest opposite lanes across the RPM boundary and retains the earlier observation", () => {
  const select = vi.fn();
  const intervals = [
    { lane_off: "A", reported_by: "B", elapsed_s: 0, duration_s: 2, rpm_median: 2180 },
    { lane_off: "A", reported_by: "B", elapsed_s: 301, duration_s: 6, rpm_median: 3508 },
    { lane_off: "B", reported_by: "A", elapsed_s: 313, duration_s: 6, rpm_median: 3494 },
  ] as const;
  render(<LaneEvidencePanel select={select} openWindow={vi.fn()} evidence={{
    source: "skyview_device_status", outcome: "both", recording_interval_s: 1,
    intervals: intervals.map(x => ({ ...x, rows: x.duration_s, start_utc: null, in_runup_band: x.rpm_median >= 3500 })),
  }} />);
  const a = screen.getByText(/3,508 RPM/);
  const b = screen.getByText(/3,494 RPM/);
  expect(a.closest("details")).toBeNull();
  expect(b.closest("details")).toBeNull();
  fireEvent.click(screen.getByText(/View evidence/));
  expect(select).toHaveBeenLastCalledWith(1, 2);
  fireEvent.click(b);
  expect(select).toHaveBeenLastCalledWith(2);
  const earlier = screen.getByText(/2,180 RPM/);
  expect(earlier.closest("details")?.open).toBe(false);
  fireEvent.click(screen.getByText("Additional observations (1)"));
  fireEvent.click(earlier);
  expect(select).toHaveBeenLastCalledWith(0);
});
