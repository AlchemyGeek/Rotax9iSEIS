import { act, render } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import type { SeriesFixture } from "../types/contract";

// Issue #30 (CR-001, CR-009): the real ECharts, not a stand-in. jsdom has no
// canvas, so the same chart renders to SVG at a fixed size; axis, dataZoom and
// pixel mapping are ECharts' own. The plot is 904 − 32 − 24 = 848 px wide.
vi.mock("echarts/renderers", async (load) => {
  const real = await load<typeof import("echarts/renderers")>();
  return { ...real, CanvasRenderer: real.SVGRenderer };
});
vi.mock("echarts/core", async (load) => {
  const real = await load<typeof import("echarts/core")>();
  return { ...real, init: (dom: HTMLElement, theme: unknown, opts: object) =>
    real.init(dom, theme as string, { ...opts, renderer: "svg", width: 904, height: 260 }) };
});

const echarts = await import("echarts/core");
const { ChannelTimeline } = await import("./ChannelTimeline");

beforeAll(() => {
  // zrender measures text with a canvas when it has one; jsdom has none.
  HTMLCanvasElement.prototype.getContext = (() => null) as unknown as HTMLCanvasElement["getContext"];
  globalThis.ResizeObserver = class { observe() {} disconnect() {} } as unknown as typeof ResizeObserver;
});
afterEach(() => document.body.replaceChildren());

const LEFT = 32, RIGHT = 904 - 24;
const markers = [{ id: "lane-0", n: 0, x_s: 4.06, source: "lane" as const }, { id: "lane-1", n: 1, x_s: 8.06, source: "lane" as const }];
const empty = (flight_id: string): SeriesFixture => ({ flight_id, channels: {} });
function loaded(flight_id: string, end: number, ...ids: string[]): SeriesFixture {
  const points = Array.from({ length: end + 1 }, (_, t) => [t, 100 + (t % 7)]);
  return { flight_id, channels: Object.fromEntries(ids.map((id) => [id, { unit: "u", label: id, points }])) };
}

function chart() {
  const dom = document.querySelector<HTMLElement>("[_echarts_instance_]")!;
  return echarts.getInstanceByDom(dom)!;
}
function domain() {
  const dz = (chart().getOption().dataZoom as { startValue: number; endValue: number }[])[0];
  return [dz.startValue, dz.endValue];
}
/** Pixel error of the chart's x mapping at a window's ends: the header's window must fill the plot. */
function endpointError([s, e]: number[]) {
  const px = (t: number) => chart().convertToPixel({ xAxisIndex: 0 }, t) as number;
  return Math.max(Math.abs(px(s) - LEFT), Math.abs(px(e) - RIGHT));
}
const props = { colorFor: () => "#888", phases: [], markers, onZoomChange: () => {} };

it("CR-001: a preset whose series arrive late keeps the full flight, not the last marker", () => {
  const view = render(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm")} activeChannels={["rpm"]} fullEnd={791} recordingKey={1} />);
  expect(endpointError([0, 791])).toBeLessThanOrEqual(1);      // initial: the header's 791 s, not the last point's 789
  view.rerender(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm")} activeChannels={["fuel_flow_gph"]} fullEnd={791} recordingKey={1} />);
  expect(domain()[1]).toBeCloseTo(791, 1);                    // nothing loaded yet: before #30 the axis was 0–8.06
  view.rerender(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm", "fuel_flow_gph")} activeChannels={["fuel_flow_gph"]} fullEnd={791} recordingKey={1} />);
  expect(domain()[0]).toBeCloseTo(0, 3);
  expect(domain()[1]).toBeCloseTo(791, 1);
  expect(endpointError([0, 791])).toBeLessThanOrEqual(1);
});

it("a window the user moved to is kept while series load, and the recording's change resets it", () => {
  const view = render(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm")} activeChannels={["rpm"]} fullEnd={791} recordingKey={1} />);
  act(() => { chart().dispatchAction({ type: "dataZoom", startValue: 100, endValue: 300 }); });   // a drag or wheel
  view.rerender(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm")} activeChannels={["oat_c"]} fullEnd={791} recordingKey={1} />);
  view.rerender(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm", "oat_c")} activeChannels={["oat_c"]} fullEnd={791} recordingKey={1} />);
  expect(domain()[0]).toBeCloseTo(100, 1);
  expect(domain()[1]).toBeCloseTo(300, 1);
  expect(endpointError([100, 300])).toBeLessThanOrEqual(1);
  // Another recording: its own full duration, never the previous window.
  view.rerender(<ChannelTimeline {...props} series={empty("garmin")} activeChannels={["oat_c"]} fullEnd={756} recordingKey={2} />);
  view.rerender(<ChannelTimeline {...props} series={loaded("garmin", 754, "oat_c")} activeChannels={["oat_c"]} fullEnd={756} recordingKey={2} />);
  expect(domain()[0]).toBeCloseTo(0, 3);
  expect(domain()[1]).toBeCloseTo(756, 1);
  expect(endpointError([0, 756])).toBeLessThanOrEqual(1);
});

it("a navigated window holds through a moment with no series", () => {
  const nav: [number, number] = [200, 284];
  const view = render(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm")} activeChannels={["rpm"]} zoomWindow={nav} fullEnd={791} recordingKey={1} />);
  view.rerender(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm")} activeChannels={["map_inhg"]} zoomWindow={nav} fullEnd={791} recordingKey={1} />);
  view.rerender(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm", "map_inhg")} activeChannels={["map_inhg"]} zoomWindow={nav} fullEnd={791} recordingKey={1} />);
  expect(domain()[0]).toBeCloseTo(200, 1);
  expect(domain()[1]).toBeCloseTo(284, 1);
  expect(endpointError(nav)).toBeLessThanOrEqual(1);
});

it("a reset after a drag returns to the full flight", () => {
  const full: [number, number] = [0, 791];
  const view = render(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm")} activeChannels={["rpm"]} zoomWindow={full} fullEnd={791} recordingKey={1} />);
  act(() => { chart().dispatchAction({ type: "dataZoom", startValue: 50, endValue: 150 }); });
  view.rerender(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm", "oat_c")} activeChannels={["rpm", "oat_c"]} zoomWindow={full} fullEnd={791} recordingKey={1} />);
  expect(domain()[1]).toBeCloseTo(150, 1);                    // same request: the drag stands
  view.rerender(<ChannelTimeline {...props} series={loaded("sky", 789, "rpm", "oat_c")} activeChannels={["rpm", "oat_c"]} zoomWindow={[0, 791]} fullEnd={791} recordingKey={1} />);
  expect(domain()[0]).toBeCloseTo(0, 3);                      // a new [0, fullEnd] request: Full flight
  expect(domain()[1]).toBeCloseTo(791, 1);
});
