import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineStatusPage, EngineStatusRow } from "../types/contract";
import { appendPage, bitAt, clusters, type Overview } from "../lib/statusStrip";
import type { Timeline } from "../lib/useTimeline";
import { TimelinePanel } from "./TimelinePanel";
import { EngineStatus } from "./EngineStatus";

function sample(ordinal: number, set: boolean, selection: string | null = null): EngineStatusRow {
  return { ordinal, elapsed_s: ordinal, state: set ? "set" : "clear", selection,
    raw: set ? "90400007" : "90400005", word: set ? 0x90400007 : 0x90400005,
    continuous: ordinal > 1, parse: "valid", truncated: false, reason: null };
}
const before = sample(1, true);
const changed = sample(2, false, "edge");
const returned = sample(3, true, "return");
function page(samples: EngineStatusRow[], next_cursor: string | null = null): EngineStatusPage {
  return { supported: true, samples, next_cursor, time_source: "gps", egt_unit: "F", egt_unit_source: "assumed" };
}
const navigate = vi.fn();
const props = { navigate, fullEnd: 120, window: [0, 120] as [number, number], startLocal: "2025-01-01 09:10:00", tz: "EST" };
beforeEach(() => {
  navigate.mockClear();
  vi.stubGlobal("ResizeObserver", class {
    callback: ResizeObserverCallback;
    constructor(callback: ResizeObserverCallback) { this.callback = callback; }
    observe() { this.callback([{ contentRect: { width: 320 } }] as ResizeObserverEntry[], this as unknown as ResizeObserver); }
    disconnect() {}
  });
});
afterEach(() => vi.unstubAllGlobals());

it("preserves page-cut edges once and leaves gaps unfilled", () => {
  const v: Overview = { lastOrdinal: 0, spans: [], changes: [] };
  appendPage(v, [before]);
  appendPage(v, [before, changed, returned, { ...sample(8,true), continuous: false }, sample(9,true)]);
  expect(v.changes.map(c => c.selection)).toEqual(["edge", "return"]);
  expect(bitAt(v.spans, 2)).toBe("clear");
  expect(bitAt(v.spans, 1.5)).toBe("unknown");
  expect(bitAt(v.spans, 6)).toBe("unknown");
  expect(bitAt(v.spans, 8.5)).toBe("set");
  expect(clusters(v.changes, 0, 120, 320)).toHaveLength(1);
  expect(clusters(v.changes, 0, 4, 320)).toHaveLength(2);
});

it("leaves the chart alone without support, starts off and reads only the selected bracket", async () => {
  const engineStatusSamples = vi.fn().mockResolvedValueOnce(page([before],"next"))
    .mockResolvedValueOnce(page([changed,returned]))
    .mockResolvedValueOnce(page([{ ...before, rpm: 3100 }, { ...changed, rpm: 3250 }]));
  const source = { client: { engineStatusSamples }, flightId: "fixture" };
  const { rerender } = render(<EngineStatus {...props}>Analog</EngineStatus>);
  expect(screen.queryByRole("checkbox")).toBeNull();
  rerender(<EngineStatus {...props} source={source}>Analog</EngineStatus>);
  expect(engineStatusSamples).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(await screen.findByRole("button", { name: "2 nearby changes" }));
  expect(engineStatusSamples).toHaveBeenLastCalledWith("fixture", { cursor: "next" });
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "0" } });
  await waitFor(() => expect(navigate).toHaveBeenCalledWith(0, 12));
  expect(engineStatusSamples).toHaveBeenLastCalledWith("fixture", { selection: "edge" });
  expect(screen.getByText(/Recorded change/).textContent).toContain("09:10:02 EST");
  expect(screen.getByText("3250")).toBeTruthy();
  expect(screen.getByText("Analog")).toBeTruthy();
  expect(document.body.textContent).not.toMatch(/ECO|POWER/);
  fireEvent.click(screen.getByRole("checkbox"));
  expect(screen.queryByText(/Recorded change/)).toBeNull();
});

it("ignores a late reply after disabling the overlay", async () => {
  let resolve!: (value: EngineStatusPage) => void;
  const engineStatusSamples = vi.fn().mockImplementationOnce(() => new Promise(r => { resolve = r; }))
    .mockResolvedValueOnce({ supported: false, reason: "build", samples: [], next_cursor: null });
  render(<EngineStatus {...props} source={{ client: { engineStatusSamples }, flightId: "fixture" }}>Analog</EngineStatus>);
  const box = screen.getByRole("checkbox");
  fireEvent.click(box);
  fireEvent.click(box);
  fireEvent.click(box);
  resolve(page([before], "old"));
  expect(await screen.findByText(/Unsupported or unknown/)).toBeTruthy();
  expect(engineStatusSamples).toHaveBeenCalledTimes(2);
});


it("keeps the strip for a retry, displays session time and handles absent EGT units", async () => {
  const engineStatusSamples = vi.fn().mockResolvedValueOnce(page([before, changed]))
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce({ supported: true, samples: [before, { ...changed, session_s: 52.25 }], next_cursor: null })
    .mockRejectedValueOnce({ code: "NOT_FOUND" });
  render(<EngineStatus {...props} source={{ client: { engineStatusSamples }, flightId: "f" }}>Analog</EngineStatus>);
  fireEvent.click(screen.getByRole("checkbox"));
  const select = await screen.findByRole("combobox");
  const pick = () => fireEvent.change(select, { target: { value: "0" } });
  pick();
  expect(await screen.findByText(/again to retry/)).toBeTruthy();
  pick();
  expect(await screen.findByText("52.25")).toBeTruthy();
  expect(screen.getByText(/unit unknown/)).toBeTruthy();
  pick();
  expect(await screen.findByText(/Evidence unavailable/)).toBeTruthy();
  expect(screen.queryByRole("combobox")).toBeNull();
});

vi.mock("./PresetBar", () => ({ PresetBar: () => null }));
vi.mock("./ChannelPicker", () => ({ ChannelPicker: () => null }));
vi.mock("./PhaseMinimap", () => ({ PhaseMinimap: () => null }));
vi.mock("./PhaseCaption", () => ({ PhaseCaption: () => null }));
vi.mock("./ChannelTimeline", () => ({
  ChannelTimeline: ({ zoomWindow }: { zoomWindow: number[] | null }) =>
    <span>Chart zoom {JSON.stringify(zoomWindow)}</span>,
}));

it("keeps the chart zoom independent of visible-window feedback before opt-in", () => {
  const engineStatusSamples = vi.fn();
  const status = { key: "test", flightId: "f", client: { engineStatusSamples } };
  const panel = (start: number) => {
    const tl = { hasTimeline: true, fullEnd: 120, zoomWindow: [10, 90], visibleWindow: [start, 80],
      savePresetDraft: null } as Timeline;
    return <TimelinePanel tl={tl} status={status} phases={[]} availableChannels={null}
      startUtc={null} hasPhaseWarning={false} emptyText="" />;
  };
  const { rerender } = render(panel(20));
  rerender(panel(30));
  expect(screen.getByText("Chart zoom [10,90]")).toBeTruthy();
  expect(engineStatusSamples).not.toHaveBeenCalled();
});
