import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineStatusPage, EngineStatusRow } from "../types/contract";
import { appendPage, bitAt, clusters, interpretRuns, type Overview } from "../lib/statusStrip";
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
    .mockResolvedValueOnce(page([
      { ...before, rpm: 3100, ordinal: 12, source_record: 10, recorded_gps: "2025-01-01 12:00:03" },
      { ...changed, rpm: 3250, ordinal: 13, source_record: 11, recorded_gps: "2025-01-01 11:59:46" },
    ]));
  const source = { client: { engineStatusSamples }, flightId: "fixture" };
  const { rerender } = render(<EngineStatus {...props}>Analog</EngineStatus>);
  expect(screen.queryByRole("checkbox")).toBeNull();
  rerender(<EngineStatus {...props} source={source}>Analog</EngineStatus>);
  expect(engineStatusSamples).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("checkbox"));
  const edge = await screen.findByRole("button", { name: /09:10:02 EST · Inferred ECO → POWER/ });
  fireEvent.focus(edge);
  expect(screen.getByText(/09:10:02 EST · Inferred ECO/)).toBeTruthy();
  fireEvent.blur(edge);
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(screen.getByText("Uncertain")).toBeTruthy();
  expect(engineStatusSamples).toHaveBeenLastCalledWith("fixture", { cursor: "next" });
  fireEvent.click(edge);
  await waitFor(() => expect(navigate).toHaveBeenCalledWith(0, 12));
  expect(engineStatusSamples).toHaveBeenLastCalledWith("fixture", { selection: "edge" });
  expect(screen.getByText(/Recorded change/).textContent).toContain("09:10:02 EST");
  expect(screen.getByText("3250")).toBeTruthy();
  const values = (label: string) => Array.from(screen.getByText(label).parentElement!.querySelectorAll("td"), td => td.textContent);
  expect(values("Recorded GPS")).toEqual(["2025-01-01 12:00:03", "2025-01-01 11:59:46"]);
  expect(values("CSV record")).toEqual(["10", "11"]);
  expect(values("Line after header")).toEqual(["12", "13"]);
  expect(screen.getByText("Analog")).toBeTruthy();
  expect(screen.getAllByRole("checkbox")).toHaveLength(1);
  expect(screen.queryByText(/Infer engine mode|engine status bit 1/i)).toBeNull();
  expect(values("Bit 1")).toEqual(["set", "clear"]);
  expect(values("Status (hex)")).toEqual(["90400007", "90400005"]);
  expect(screen.getByText(/Recorded change/).textContent).toContain("Inferred ECO → POWER");
  expect(screen.queryByText(/manufacturer/i)).toBeNull();
  expect(edge.getAttribute("aria-pressed")).toBe("true");
  expect(screen.queryByRole("tooltip")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "What is this?" }));
  expect(screen.getByRole("tooltip").textContent).toContain("only for complete cycles");
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("tooltip")).toBeNull();
  expect(screen.getByText("3250")).toBeTruthy();
  expect(screen.getByRole("group", { name: "Engine mode transitions" }).textContent).not.toMatch(/[↑↓0-9]/);
  expect(engineStatusSamples).toHaveBeenCalledTimes(3);
  expect(navigate).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("checkbox", { name: "ECO/POWER mode" }));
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
  const target = await screen.findByRole("button", { name: /09:10:02/ });
  const pick = () => fireEvent.click(target);
  pick();
  expect(await screen.findByText(/again to retry/)).toBeTruthy();
  pick();
  expect(await screen.findByText("52.25")).toBeTruthy();
  expect(screen.getByText("Recorded GPS").parentElement?.textContent).toBe("Recorded GPS——");
  expect(screen.getByText("CSV record").parentElement?.textContent).toBe("CSV record——");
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


it("distinguishes the numeric power channel from inferred mode", () => {
  const tl = { hasTimeline: true, fullEnd: 120, zoomWindow: null, visibleWindow: [0, 120],
    activeSlots: ["power_pct"], slotGroups: [], channelRegistry: [], savePresetDraft: null } as unknown as Timeline;
  render(<TimelinePanel tl={tl} phases={[]} availableChannels={["rpm"]}
    startUtc={null} hasPhaseWarning={false} emptyText="" />);
  expect(screen.getByText("Engine power (%) not recorded in this log.")).toBeTruthy();
});

it("selects closely spaced transitions independently and explains ambiguity", async () => {
  const far = { ...sample(4, false, "far"), elapsed_s: 100 };
  const next = { ...sample(5, true, "next"), elapsed_s: 101 };
  const loss = { ...sample(6, false, "loss"), elapsed_s: 102 };
  const missing = { ...sample(7, false), state: "unknown" as const, continuous: false, elapsed_s: 103, reason: "lane_uncertain" };
  const engineStatusSamples = vi.fn().mockResolvedValueOnce(page([before, changed, returned, far, next, loss, missing]))
    .mockResolvedValueOnce(page([next, loss]));
  render(<EngineStatus {...props} source={{ client: { engineStatusSamples }, flightId: "f" }}>Chart</EngineStatus>);
  fireEvent.click(screen.getByRole("checkbox"));
  const lossButton = await screen.findByRole("button", { name: /09:11:42 EST · Ambiguous · lane data loss/ });
  fireEvent.click(lossButton);
  await screen.findByText(/Recorded change/);
  expect(lossButton.getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByText(/Recorded change/).textContent).toContain("Ambiguous · lane data loss");
  expect(engineStatusSamples).toHaveBeenLastCalledWith("f", { selection: "loss" });
});

function interpret(rows: EngineStatusRow[]) {
  const view: Overview = { lastOrdinal: 0, spans: [], changes: [] };
  for (const row of rows) appendPage(view, [row]); // every boundary is a page cut
  interpretRuns(view.spans);
  return view;
}

it("infers only complete supported cycles and preserves adjacent short cycles", () => {
  const v = interpret([before, changed, returned, sample(4, false, "down"), sample(5, true, "up")]);
  expect(v.spans.map(s => s.inferred)).toEqual(["ECO", "POWER", "ECO", "POWER", "ECO"]);
  expect(v.changes.map(c => c.selection)).toEqual(["edge", "return", "down", "up"]);
  expect(bitAt(v.spans, 1.5)).toBe("unknown");
  for (const partial of [[before, changed], [changed, returned]]) {
    expect(interpret(partial).changes[0].interpretation).toMatch(/incomplete/);
  }
});

it("retains lane-loss markers without pairing through the unknown interval", () => {
  const loss: EngineStatusRow = { ...sample(3, false), continuous: false, state: "unknown", reason: "lane_uncertain" };
  for (const lead of [[before, changed], [before]]) {
    const v = interpret([...lead, { ...loss, ordinal: lead.length + 1 },
      { ...sample(lead.length + 2, false), continuous: false }, sample(lead.length + 3, true, "up")]);
    expect(v.changes).toHaveLength(lead.length);
    expect(v.changes.every(c => c.interpretation === "Ambiguous · lane data loss")).toBe(true);
    expect(v.spans.every(s => !s.inferred)).toBe(true);
  }
});

it("keeps tach loss, clock breaks, alternate words and mixed runs ambiguous", () => {
  const shutdown = interpret([before, changed, sample(3, false),
    { ...sample(4, false), continuous: false, state: "unknown", reason: "tach_unavailable" }]);
  expect(shutdown.changes[0].interpretation).toMatch(/Ambiguous.*tach lost/);
  const gap = interpret([before, changed, { ...sample(3, false), continuous: false }, sample(4, true, "up")]);
  expect(gap.changes.every(c => c.interpretation?.includes("incomplete"))).toBe(true);
  const alternate = [before, changed, returned].map(s => ({ ...s, word: s.word! - 4 }));
  const mixed = [before, changed, { ...sample(3, false), word: 0x00400005 }, sample(4, true, "up")];
  for (const rows of [alternate, mixed]) {
    const v = interpret(rows);
    expect(v.changes).toHaveLength(2);
    expect(v.changes.every(c => c.interpretation?.includes("other status word"))).toBe(true);
    expect(v.spans.every(s => !s.inferred)).toBe(true);
  }
});

it("restores only a verified selection without zooming again and resets for another flight", async () => {
  const overview = page([before, changed, returned]);
  const detail = page([before, changed]);
  const engineStatusSamples = vi.fn().mockResolvedValueOnce(overview).mockResolvedValueOnce(detail)
    .mockResolvedValueOnce(overview).mockResolvedValueOnce(detail)
    .mockResolvedValueOnce(page([before, { ...changed, selection: "different" }, returned]));
  const panel = (flightId: string) => {
    const tl = { hasTimeline: true, fullEnd: 120, visibleWindow: [0, 120], zoomWindow: null,
      savePresetDraft: null, navigateTo: navigate } as unknown as Timeline;
    return <TimelinePanel tl={tl} status={{ key: "same", client: { engineStatusSamples }, flightId }}
      phases={[]} availableChannels={null} startUtc={null} hasPhaseWarning={false} emptyText="" />;
  };
  const { rerender } = render(panel("one"));
  const box = screen.getByRole("checkbox") as HTMLInputElement;
  expect(box.checked).toBe(false);
  fireEvent.click(box);
  fireEvent.click(await screen.findByRole("button", { name: /Inferred ECO → POWER/ }));
  await screen.findByText(/Recorded change/);
  fireEvent.click(box);
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(screen.queryByText("Bit 1")).toBeNull();
  fireEvent.click(box);
  await screen.findByText(/Recorded change/);
  expect(screen.getByRole("button", { pressed: true })).toBeTruthy();
  expect(navigate).toHaveBeenCalledTimes(1);
  fireEvent.click(box);
  fireEvent.click(box);
  expect(await screen.findByRole("group", { name: "Engine mode transitions" })).toBeTruthy();
  expect(screen.queryByText(/Recorded change/)).toBeNull();
  rerender(panel("two"));
  expect((screen.getByRole("checkbox") as HTMLInputElement).checked).toBe(false);
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(engineStatusSamples).toHaveBeenCalledTimes(5);
});
