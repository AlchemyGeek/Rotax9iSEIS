import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, it } from "vitest";
import { ChartSessionProvider } from "./chartSession";
import { useTimeline } from "./useTimeline";
import type { SeriesResult } from "./engineClient";

// Issue #30: a channel reply for a recording no longer shown is dropped.
// Reproduced in the browser before the fix: a late SkyView reply replaced the
// Garmin chart's key and drew SkyView's fuel channels on the Garmin flight.
const registry = {
  channels: ["rpm", "fuel_flow_gph", "oat_c"].map((id) => ({
    id, unit: "u", description: id, label: id, group: "engine", slot_group: null, companions: [], unit_variant_of: null,
  })),
  slot_groups: [], max_chart_slots: 6,
};
const presets = [{ id: "overview", label: "Overview", description: "", channels: ["rpm"] }];
const phases = [{ phase: "CRUISE", start_s: 0, end_s: 100 }] as never;
const wrapper = ({ children }: { children: ReactNode }) => <ChartSessionProvider>{children}</ChartSessionProvider>;

function deferred() {
  let resolve!: (v: SeriesResult) => void;
  const promise = new Promise<SeriesResult>((r) => { resolve = r; });
  return { promise, resolve };
}
const series = (...ids: string[]): SeriesResult => Object.fromEntries(ids.map((id) => [id, [[0, 1], [100, 2]]]));

async function setup(tl: ReturnType<typeof useTimeline>, key: string, fetch: (ids: string[]) => Promise<SeriesResult>) {
  await act(async () => {
    const carried = tl.beginFlight();
    await tl.setupLive({ key, fetch, registry, presets, appSettings: {} as never, carried, isCancelled: () => false });
  });
}

it("drops a previous recording's reply (A → B)", async () => {
  const { result } = renderHook(() => useTimeline({ phases, usingFixture: false }), { wrapper });
  const late = deferred();
  await setup(result.current, "A", async (ids) => ids.includes("fuel_flow_gph") ? late.promise : series(...ids));
  act(() => result.current.showChannels(["fuel_flow_gph"]));        // A's reply is held
  await setup(result.current, "B", async (ids) => series(...ids.filter((id) => id !== "fuel_flow_gph")));
  await act(async () => { late.resolve(series("fuel_flow_gph")); await late.promise; });
  expect(result.current.seriesCache.flight_id).toBe("B");
  expect(Object.keys(result.current.seriesCache.channels)).not.toContain("fuel_flow_gph");
});

it("drops a reply from an earlier opening of the same recording (A → B → A)", async () => {
  const { result } = renderHook(() => useTimeline({ phases, usingFixture: false }), { wrapper });
  const late = deferred();
  await setup(result.current, "A", async (ids) => ids.includes("oat_c") ? late.promise : series(...ids));
  act(() => result.current.showChannels(["oat_c"]));
  await setup(result.current, "B", async (ids) => series(...ids));
  const epoch = result.current.recordingEpoch;
  await setup(result.current, "A", async (ids) => series(...ids.filter((id) => id !== "oat_c")));
  expect(result.current.recordingEpoch).toBeGreaterThan(epoch);
  await act(async () => { late.resolve(series("oat_c")); await late.promise; });
  expect(result.current.seriesCache.flight_id).toBe("A");
  expect(Object.keys(result.current.seriesCache.channels)).not.toContain("oat_c");
});

it("still merges the current recording's own reply", async () => {
  const { result } = renderHook(() => useTimeline({ phases, usingFixture: false }), { wrapper });
  const late = deferred();
  await setup(result.current, "A", async (ids) => ids.includes("oat_c") ? late.promise : series(...ids));
  act(() => result.current.showChannels(["rpm", "oat_c"]));
  await act(async () => { late.resolve(series("oat_c")); await late.promise; });
  expect(result.current.seriesCache.flight_id).toBe("A");
  expect(Object.keys(result.current.seriesCache.channels).sort()).toEqual(["oat_c", "rpm"]);
});
