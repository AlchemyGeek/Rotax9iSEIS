import { render } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { EChartsOption } from "echarts";

// I023-UI-008 (A1): a redraw keeps the x window the chart is showing after a
// wheel zoom or drag, while the requested zoom (zoomKey) is unchanged; a new
// zoomKey applies the option's zoom. Callers without zoomKey are unchanged.
// A fake chart stands in for ECharts on an axis 0–400: its live window is what
// setOption last applied, or what a simulated gesture moved it to.
const calls: EChartsOption[] = [];
let live: { startValue?: number; endValue?: number } = {};
let onDataZoom: (() => void) | undefined;
// A user's drag or wheel: the live window moves and ECharts raises dataZoom.
const gesture = (startValue: number, endValue: number) => { live = { startValue, endValue }; onDataZoom?.(); };
vi.mock("echarts/core", () => ({
  use: () => {},
  init: () => ({
    on: (name: string, fn: () => void) => { if (name === "dataZoom") onDataZoom = fn; }, resize: () => {}, dispose: () => {},
    getOption: () => ({ dataZoom: [live] }),
    setOption: (o: EChartsOption) => {
      calls.push(o);
      const dz = (o.dataZoom as { start?: number; end?: number }[])[0];
      live = { startValue: (dz.start ?? 0) * 4, endValue: (dz.end ?? 100) * 4 };
    },
  }),
}));
vi.mock("echarts/charts", () => ({ LineChart: {}, ScatterChart: {}, CustomChart: {} }));
vi.mock("echarts/components", () => ({ GridComponent: {}, TooltipComponent: {}, DataZoomComponent: {},
  MarkAreaComponent: {}, MarkLineComponent: {}, MarkPointComponent: {}, AxisPointerComponent: {} }));
vi.mock("echarts/renderers", () => ({ CanvasRenderer: {} }));
globalThis.ResizeObserver = class { observe() {} disconnect() {} } as unknown as typeof ResizeObserver;

const { EChartBase } = await import("./EChartBase");
const opt = (start: number, end: number, tag = 0, max = 400): EChartsOption =>
  ({ dataZoom: [{ type: "inside", start, end }], xAxis: { type: "value", min: 0, max }, series: [{ id: "s" + tag }] }) as EChartsOption;
const dz = (o: EChartsOption) => (o.dataZoom as Record<string, number>[])[0];
beforeEach(() => { calls.length = 0; live = {}; onDataZoom = undefined; });

it("a redraw after a pan keeps the panned window (stale option zoom)", () => {
  const key = [200, 284];
  const { rerender } = render(<EChartBase option={opt(50, 71)} height={260} zoomKey={key} />);
  expect(live).toEqual({ startValue: 200, endValue: 284 });
  gesture(198, 282);                                   // the pilot drags 2 s left
  rerender(<EChartBase option={opt(50, 71, 1)} height={260} zoomKey={key} />);   // parent redraw, new inputs
  expect(dz(calls.at(-1)!)).toMatchObject({ type: "inside", start: 49.5, end: 70.5 });
});

it("the kept window is re-expressed against a changed axis end", () => {
  const key = [200, 284];
  const { rerender } = render(<EChartBase option={opt(50, 71)} height={260} zoomKey={key} />);
  gesture(198, 282);
  rerender(<EChartBase option={opt(25, 35.5, 1, 800)} height={260} zoomKey={key} />);   // detail widened the axis
  expect(dz(calls.at(-1)!)).toMatchObject({ start: 24.75, end: 35.25 });
});

it("a new zoomKey (navigation, reset, detail replacement) applies the option's zoom", () => {
  const { rerender } = render(<EChartBase option={opt(50, 71)} height={260} zoomKey={[200, 284]} />);
  gesture(198, 282);
  rerender(<EChartBase option={opt(0, 100, 1)} height={260} zoomKey={[0, 400]} />);
  expect(dz(calls.at(-1)!)).toMatchObject({ start: 0, end: 100 });
});

it("without zoomKey a redraw uses the option as before", () => {
  const { rerender } = render(<EChartBase option={opt(50, 71)} height={260} />);
  gesture(198, 282);
  rerender(<EChartBase option={opt(50, 71, 1)} height={260} />);
  expect(dz(calls.at(-1)!)).toMatchObject({ start: 50, end: 71 });
});

it("an unchanged option does not redraw", () => {
  const o = opt(50, 71);
  const key = [200, 284];
  const { rerender } = render(<EChartBase option={o} height={260} zoomKey={key} />);
  rerender(<EChartBase option={o} height={260} zoomKey={key} />);
  expect(calls.length).toBe(1);
});

// Issue #30 (CR-001): with no series loaded the axis was the last marker's
// time, so the chart's own window was 0–8 s; that window is not the user's.
it("a window ECharts derived without a gesture is not kept", () => {
  const key = { recordingKey: 1, zoomWindow: null };
  const { rerender } = render(<EChartBase option={opt(0, 100, 0, 8)} height={260} zoomKey={key} />);
  live = { startValue: 0, endValue: 8 };              // what ECharts shows on the transient axis
  rerender(<EChartBase option={opt(0, 100, 1, 791)} height={260} zoomKey={key} />);   // the series arrive
  expect(dz(calls.at(-1)!)).toMatchObject({ start: 0, end: 100 });
});

it("a gesture is forgotten when the key changes (another recording)", () => {
  const { rerender } = render(<EChartBase option={opt(0, 100)} height={260} zoomKey={{ recordingKey: 1 }} />);
  gesture(100, 200);
  const next = { recordingKey: 2 };
  rerender(<EChartBase option={opt(0, 100, 1, 756)} height={260} zoomKey={next} />);
  expect(dz(calls.at(-1)!)).toMatchObject({ start: 0, end: 100 });
  rerender(<EChartBase option={opt(0, 100, 2, 756)} height={260} zoomKey={next} />);   // a later redraw, no gesture
  expect(dz(calls.at(-1)!)).toMatchObject({ start: 0, end: 100 });
});
