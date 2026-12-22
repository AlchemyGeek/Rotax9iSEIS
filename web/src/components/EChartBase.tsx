import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { LineChart, ScatterChart, CustomChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  AxisPointerComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import type { EChartsOption } from "echarts";

echarts.use([
  LineChart,
  ScatterChart,
  CustomChart,
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  AxisPointerComponent,
  CanvasRenderer,
]);

// The one shared chart wrapper (Spec 03 §6.1): a thin imperative-echarts
// binding, reused for Flight view's timeline and Trends' scatter. It owns
// nothing about chart *shape* — that's each caller's `option`, including
// any zoom range (as dataZoom start/end percentages baked into the option
// itself — imperative dispatchAction-after-the-fact zooming proved
// unreliable and was replaced by this simpler, single-code-path approach).
export interface EChartBaseProps {
  option: EChartsOption;
  height: number | string;
  onZoom?: (startValue: number, endValue: number) => void;
  // Fires from a second (Y-axis) dataZoom component, if the caller's
  // option defines one at dataZoom[1] — kept separate from onZoom rather
  // than folded into one callback so single-axis callers (ChannelTimeline)
  // are untouched.
  onZoomY?: (startValue: number, endValue: number) => void;
  // Spec 12 §8.3 — a clicked scatter point passes its own `data` array
  // through untouched (callers know their own point shape, e.g.
  // [x, value, flightId, date]); not fired for markLine/markArea clicks.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  onPointClick?: (data: any) => void;
  // I023-UI-008 (A1): identifies the zoom the option asks for (ChannelTimeline:
  // its zoomWindow). While it is unchanged, a redraw keeps the x window the
  // chart is actually showing — after a wheel zoom or drag — instead of
  // snapping back to the option's stale range. Callers without it: unchanged.
  zoomKey?: unknown;
}

export function EChartBase({ option, height, onZoom, onZoomY, onPointClick, zoomKey }: EChartBaseProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  // Issue #30: whether the user moved the window since zoomKey last changed.
  const userMoved = useRef(false);

  useEffect(() => {
    if (!containerRef.current) return;
    const chart = echarts.init(containerRef.current, null, { renderer: "canvas" });
    chartRef.current = chart;

    const resizeObserver = new ResizeObserver(() => chart.resize());
    resizeObserver.observe(containerRef.current);

    {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      chart.on("dataZoom", (params: any) => {
        // ECharts raises this for a user's drag or wheel, not for setOption.
        userMoved.current = true;
        if (!onZoom && !onZoomY) return;
        const opt = chart.getOption();
        const dzList = opt.dataZoom as { startValue?: number; endValue?: number }[] | undefined;
        const dzX = dzList?.[0];
        const dzY = dzList?.[1];

        // Single-axis callers (ChannelTimeline) have exactly one dataZoom
        // component, so there's nothing to disambiguate — any event on
        // this chart is *the* zoom/pan, full stop. Fire unconditionally.
        if (!onZoomY) {
          if (onZoom && dzX && dzX.startValue !== undefined && dzX.endValue !== undefined) {
            onZoom(dzX.startValue, dzX.endValue);
          }
          return;
        }

        // Two-axis callers (Trends) need to know *which* component a
        // given gesture actually moved (an x-only wheel-zoom shouldn't
        // report a y-pan) — matched by id, which both a programmatic
        // dispatchAction and a real mouse/wheel-driven roam gesture
        // populate consistently, unlike dataZoomIndex, which a real
        // gesture doesn't reliably set (verified: dispatchAction calls
        // that explicitly pass dataZoomIndex echo it back, but that
        // doesn't prove a real roam event does the same — matching on it
        // silently dropped every real-gesture event on a single-axis
        // chart, which is the bug this whole rewrite fixes).
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        const events: any[] = params?.batch ?? [params];
        const changedIds = new Set(events.map((p) => p?.dataZoomId).filter(Boolean));
        const dzXWithId = dzX as { id?: string } | undefined;
        const dzYWithId = dzY as { id?: string } | undefined;

        if (onZoom && dzX && dzXWithId?.id && changedIds.has(dzXWithId.id) && dzX.startValue !== undefined && dzX.endValue !== undefined) {
          onZoom(dzX.startValue, dzX.endValue);
        }
        if (onZoomY && dzY && dzYWithId?.id && changedIds.has(dzYWithId.id) && dzY.startValue !== undefined && dzY.endValue !== undefined) {
          onZoomY(dzY.startValue, dzY.endValue);
        }
      });
    }

    if (onPointClick) {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      chart.on("click", (params: any) => {
        if (params.componentType === "series" && params.seriesType === "scatter") onPointClick(params.data);
      });
    }

    return () => {
      resizeObserver.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const appliedZoomKey = useRef<unknown>(undefined);
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    let next = option;
    // Issue #30: keep the live window only when the user moved it. A window
    // ECharts derived from a transient axis (no series yet) is not intent.
    if (zoomKey !== undefined && appliedZoomKey.current === zoomKey && userMoved.current) {
      const dzOpt = (chart.getOption()?.dataZoom as { startValue?: number; endValue?: number }[] | undefined)?.[0];
      const asked = (option.dataZoom as Record<string, unknown>[] | undefined)?.[0];
      const xAxis = option.xAxis as { min?: unknown; max?: unknown } | undefined;
      const min = typeof xAxis?.min === "number" ? xAxis.min : 0;
      const max = xAxis?.max;
      // Kept as start/end percentages of the new axis, the same mechanism the
      // option uses, so the axis lays out exactly as for a navigated window.
      if (asked && typeof max === "number" && max > min && dzOpt?.startValue !== undefined && dzOpt?.endValue !== undefined) {
        const pct = (v: number) => Math.max(0, Math.min(100, ((v - min) / (max - min)) * 100));
        next = { ...option, dataZoom: [{ ...asked, start: pct(dzOpt.startValue), end: pct(dzOpt.endValue) },
          ...((option.dataZoom as Record<string, unknown>[]).slice(1))] };
      }
    }
    if (appliedZoomKey.current !== zoomKey) userMoved.current = false;
    appliedZoomKey.current = zoomKey;
    chart.setOption(next, { notMerge: true });
  }, [option, zoomKey]);

  return <div ref={containerRef} style={{ width: "100%", height }} />;
}
