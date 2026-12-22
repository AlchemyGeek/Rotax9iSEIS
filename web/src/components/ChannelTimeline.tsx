import { useMemo, useEffect, useRef } from "react";
import type { EChartsOption } from "echarts";
import { EChartBase } from "./EChartBase";
import type { Phase, SeriesFixture } from "../types/contract";
import { clipPhasesToWindow, phaseAtTime, phaseColor, phaseColorAlpha, phaseLabel } from "../lib/phases";
import { elapsedClock, timelineTick } from "../lib/timeLabel";
import { colors, fontMono } from "../theme/colors";
import { escapeHtml } from "../lib/notebook";

// Each channel is now downsampled independently (Spec 07 §11.2) — active
// series no longer share a point at every x, so the readout can't lean on
// ECharts' own per-series axis-trigger matching. Binary search each
// series' own [elapsed_s, pct, real] data for whichever point sits
// nearest the cursor's x instead.
function nearestPoint(data: (number | null)[][], t: number): (number | null)[] | undefined {
  let lo = 0;
  let hi = data.length - 1;
  if (hi < 0) return undefined;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if ((data[mid][0] as number) < t) lo = mid + 1;
    else hi = mid;
  }
  if (lo > 0) {
    const dPrev = Math.abs((data[lo - 1][0] as number) - t);
    const dCurr = Math.abs((data[lo][0] as number) - t);
    if (dPrev <= dCurr) return data[lo - 1];
  }
  return data[lo];
}

interface Props {
  series: SeriesFixture;
  activeChannels: string[];
  colorFor: (id: string) => string;
  phases: Phase[];
  // marker_s: a precise moment within the highlighted window, distinct
  // from start_s/end_s — those are often padded for zoom context (Spec 09
  // §12.1's series_window evidence), which for a brief event (an ENGINE
  // ECU alert can be one row) leaves the outline box mostly padding with
  // nothing marking where the event itself actually was.
  highlight?: { start_s: number; end_s: number; marker_s?: number } | null;
  zoomWindow?: [number, number] | null;
  onZoomChange?: (start: number, end: number) => void;
  // Issue #30: the recording's duration (the header's full window) and an
  // identity that changes with the recording shown. With no zoomWindow the
  // chart shows [0, fullEnd], however much of the data has arrived.
  fullEnd?: number;
  recordingKey?: unknown;
  // Spec 03 v0.16 §5.2: one marker per Events-table row, same order and
  // the same two glyphs (▲ limit, ◆ CAS); a filtered event is muted, the
  // row the pilot is looking at is emphasised.
  markers?: EventMarker[];
  // Spec 07 §11.4: where the selected limit event reached its reported
  // worst value — the triangle marks where it began.
  worst?: { x_s: number; label: string } | null;
}

export interface EventMarker {
  id: string;
  n: number;
  x_s: number;
  source: "limit" | "cas" | "lane";
  label?: string;
  select?: () => void;
  muted?: boolean;
  active?: boolean;
}

// One overlaid chart, each channel indexed to 0-100% of its own
// full-flight min/max (Spec 05 v0.2 §4) — not a shared literal-value
// axis, not stacked small multiples (both tried and superseded). Real
// values/units live in the synced-cursor tooltip, never the axis, so the
// y-axis stays honest about being an index rather than a value scale.
// The active-channel chip row / picker lives one level up (Spec 07 §8) —
// this component only draws what's already been decided active.
// Issue #27: every cursor row names its channel. The label comes from the
// channel's own metadata (the registry's short label, carried on the series);
// only the lane volts keep their established shorter wording. A channel with
// no label is named by its id, never left to its colour.
const shortCursorLabels: Record<string, string> = { lane_a_volts: "Lane A", lane_b_volts: "Lane B" };
function cursorLabel(id: string, label: string | undefined): string {
  return shortCursorLabels[id] ?? (label?.trim() || id);
}

export function ChannelTimeline({ series, activeChannels, colorFor, phases, highlight, zoomWindow, onZoomChange, markers, worst, fullEnd = 0, recordingKey }: Props) {
  // The chart registers its click listener once per mount.
  const current = useRef(markers);
  useEffect(() => { current.current = markers; }, [markers]);
  // Must be memoized, not a plain .filter() — it's a dependency of the
  // option useMemo below, and an unmemoized array is a *new reference on
  // every render*. Dragging to pan fires 'dataZoom' events continuously,
  // each bubbling up through onZoom -> FlightView state -> a re-render
  // here; if `active` were unstable, that re-render would look like a
  // real dependency change, rebuild `option`, and setOption() would reset
  // the chart's zoom mid-drag — which is exactly the "doesn't
  // consistently move" symptom.
  const active = useMemo(() => activeChannels.filter((id) => series.channels[id]), [activeChannels, series]);

  // I023-UI-008 / Issue #30: a new key (navigation, reset, detail
  // replacement, another recording) applies the option's window; while it
  // holds, only a window the user moved to is kept across redraws.
  const zoomKey = useMemo(() => ({ recordingKey, zoomWindow: zoomWindow ?? null }), [recordingKey, zoomWindow]);

  const option = useMemo<EChartsOption>(() => {
    const seriesDefs = active.map((id) => {
      const ch = series.channels[id];
      const color = colorFor(id);
      const points = ch.points;
      const values = points.map((p) => p[1]).filter((v): v is number => v !== null);
      const min = values.length ? Math.min(...values) : 0;
      const max = values.length ? Math.max(...values) : 1;
      const range = max - min || 1;
      const data = points.map(([t, v]) => [t, v === null ? null : ((v - min) / range) * 100, v]);
      return { id, unit: ch.unit, label: cursorLabel(id, ch.label), color, data };
    });

    // The zoom range is baked into the option itself (start/end percentages
    // on the dataZoom component), rather than imperatively pushed via
    // dispatchAction after the fact — dispatchAction proved unreliable
    // here (targeting/timing issues that were hard to pin down), whereas
    // this goes through the same setOption() path that already renders
    // the chart correctly on every other change.
    const dataEnd = Math.max(0, ...seriesDefs.flatMap(({ data }) => (data.length ? [data[data.length - 1][0] as number] : [])));
    // An evidence window/marker can sit past a channel's last plotted
    // sample — e.g. an ENGINE ECU event right at SHUTDOWN, where RPM/oil
    // pressure have already gone to 0 or NaN and stopped being plotted a
    // few seconds earlier. The axis has to extend to cover it, or a
    // dataZoom percentage computed against dataEnd alone clips both the
    // zoom window and the marker's coordinate off the renderable domain
    // (ECharts doesn't draw a markPoint outside axis min/max).
    // Issue #30: the recording's own duration bounds the axis too, so a
    // moment with no series loaded (a preset or recording change) never
    // shrinks it to the last marker.
    const axisEnd = Math.max(fullEnd, dataEnd, zoomWindow?.[1] ?? 0, highlight?.end_s ?? 0, highlight?.marker_s ?? 0,
      ...(markers ?? []).map((m) => m.x_s));
    // No navigated window: the header's full window, [0, fullEnd].
    const asked = zoomWindow ?? (fullEnd > 0 ? [0, fullEnd] : null);
    let dzStart = 0;
    let dzEnd = 100;
    if (asked && axisEnd > 0) {
      dzStart = Math.max(0, Math.min(100, (asked[0] / axisEnd) * 100));
      dzEnd = Math.max(0, Math.min(100, (asked[1] / axisEnd) * 100));
    }

    // The chart's own background tint (Spec 03 v0.7 §5.2/§6.1) — what the
    // now-removed standalone phase band used to show. Segments are built
    // from the *full* flight (same clipPhasesToWindow call the minimap's
    // base strip uses, one shared source of truth) in absolute elapsed_s,
    // not window-relative percentages; the chart's own dataZoom already
    // shows only whatever's in the current window, so there's no separate
    // "clip to visible range" step to keep in sync on every zoom/pan —
    // it's the same mechanism that already draws the data correctly.
    const phaseTintAreas = clipPhasesToWindow(phases, 0, dataEnd || 1).map((seg) => [
      { xAxis: seg.start_s, itemStyle: { color: phaseColorAlpha(seg.phase, 0.1) } },
      { xAxis: seg.end_s },
    ]);
    // Evidence-jump highlight — an outline, not a fill. A filled overlay
    // at any visible opacity sits on the same visual channel as the phase
    // tint right under it and swamps it completely (confirmed by sampling
    // actual rendered pixels: a flight's pre-start/engine-start/warmup/
    // taxi stretch read as one uniform red wash, phase unreadable, even
    // though the right colors were technically still composited in). A
    // border marks the same window without ever competing with the tint.
    //
    // marker_s (a precise moment within the window, e.g. an ENGINE ECU
    // alert) replaces the box with a single dot instead — a padded zoom
    // window drawn as a box around a one-row event reads as "something
    // happened somewhere in here," when a dot at the exact point reads as
    // "here."  Only the box OR the dot shows for one insight, never both.
    const highlightArea = highlight && highlight.marker_s === undefined
      ? [
          { xAxis: highlight.start_s, itemStyle: { color: "transparent", borderColor: colors.severityLimit, borderWidth: 1.5 } },
          { xAxis: highlight.end_s },
        ]
      : null;
    const markAreaData = [...phaseTintAreas, ...(highlightArea ? [highlightArea] : [])];
    const markPointData = highlight?.marker_s !== undefined
      ? [{ coord: [highlight.marker_s, 94] }]
      : [];

    return {
      animation: false,
      // I023-UI-008 (A1): the plot keeps exactly these insets, which EngineStatus
      // shares. ECharts 6 otherwise narrows the grid when an edge tick label
      // (e.g. "03:56.73" after a pan) would overflow, moving every time by pixels.
      grid: { left: 32, right: 24, top: 16, bottom: 40, outerBoundsMode: "none" },
      axisPointer: { type: "line", lineStyle: { color: colors.brandTint } },
      tooltip: {
        trigger: "axis",
        backgroundColor: colors.panelControl,
        borderColor: colors.border,
        padding: 10,
        textStyle: { color: colors.textPrimary, fontSize: 11, fontFamily: fontMono },
        confine: true,
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        formatter: (params: any) => {
          const list = Array.isArray(params) ? params : [params];
          if (!list.length) return "";
          const t = Number(list[0].axisValue);
          const phase = phaseAtTime(phases, t);
          const phaseTag = phase
            ? ` <span style="color:${phaseColor(phase)};">&#9679;</span> ${phaseLabel(phase)}`
            : "";
          const lines = [`<div style="font-family:${fontMono};font-size:10px;color:${colors.textSecondary};margin-bottom:4px;">${elapsedClock(t)} elapsed${phaseTag}</div>`];
          for (const { unit, label, color, data } of seriesDefs) {
            const point = nearestPoint(data, t);
            const real = point?.[2];
            if (real === null || real === undefined) continue;
            lines.push(
              `<div data-cursor-row style="display:flex;justify-content:space-between;align-items:baseline;gap:16px;font-family:${fontMono};font-size:11px;color:${color};">`
              + `<span style="white-space:nowrap;">${real.toFixed(1)} ${escapeHtml(unit)}</span>`
              + `<span style="text-align:right;max-width:22ch;min-width:0;white-space:normal;overflow-wrap:anywhere;">${escapeHtml(label)}</span></div>`
            );
          }
          return lines.join("");
        },
      },
      dataZoom: [{ type: "inside", xAxisIndex: 0, filterMode: "none", start: dzStart, end: dzEnd }],
      xAxis: {
        type: "value",
        min: 0,
        max: axisEnd > 0 ? axisEnd : undefined,
        axisLabel: { formatter: timelineTick, hideOverlap: true, color: colors.textTertiary, fontSize: 10, fontFamily: fontMono },
        axisLine: { lineStyle: { color: colors.border } },
        axisTick: { show: false },
        splitLine: { show: false },
      },
      yAxis: {
        type: "value",
        min: 0,
        max: 100,
        interval: 100,
        axisLabel: {
          formatter: (v: number) => (v === 100 ? "100%" : v === 0 ? "0%" : ""),
          color: colors.textTertiary,
          fontSize: 9,
          fontFamily: fontMono,
        },
        axisLine: { show: false },
        splitLine: { lineStyle: { color: colors.panelControl, type: "dashed" } },
      },
      series: [...seriesDefs.map(({ color, data }, i) => ({
        type: "line",
        data,
        // data rows are [elapsed_s, normalized%, real value] — without an
        // explicit encode, ECharts' dimension auto-detection for a 3-column
        // dataset doesn't reliably treat column 0 as x, which silently
        // breaks dataZoom's startValue/endValue targeting.
        encode: { x: 0, y: 1 },
        showSymbol: false,
        lineStyle: { width: 1.8, color },
        color,
        markArea: i === 0 ? { silent: true, data: markAreaData } : undefined,
        markPoint: i === 0 && markPointData.length
          ? {
              silent: true,
              // Diamond, not circle — showSymbol on the line series below
              // is off (no per-point markers), but zoomed charts elsewhere
              // (Trends) do use circular points, so a different shape here
              // reads as "this is a flagged moment," not just another data
              // point that happened to get drawn bigger.
              symbol: "diamond",
              symbolSize: 12,
              // A channel line can be this same red (e.g. Oil Temp's
              // #e5484d is pixel-identical) and sit at the same normalized
              // height the marker does — a fill-only shape vanishes into
              // it. A white ring holds up regardless of what's underneath.
              itemStyle: { color: colors.severityLimit, borderColor: colors.panel, borderWidth: 2 },
              label: { show: false },
              data: markPointData,
            }
          : undefined,
      })),
      // Event markers along the bottom edge — their own series so they
      // draw even with no channel active, and carry a tooltip of their own.
      ...(markers && markers.length
        ? [{
            type: "scatter" as const,
            data: markers.map((m) => ({
              value: [m.x_s, m.source === "lane" ? 10 : 4],
              laneId: m.source === "lane" ? m.id : undefined,
              name: m.label ?? `${m.source === "cas" ? "◆" : "▲"}${m.n}`,
              symbol: m.source === "lane" ? "circle" : m.source === "cas" ? "diamond" : "triangle",
              symbolSize: m.active ? 15 : 10,
              itemStyle: {
                // Neutral, never a severity colour — the glyph is the
                // source distinction; the active row's marker is highlighted.
                color: m.active ? colors.chartHighlight : m.muted ? colors.textTertiary : colors.textPrimary,
                borderColor: m.active ? colors.bg : "transparent",
                borderWidth: m.active ? 2 : 0,
                opacity: m.muted ? 0.6 : 1,
              },
            })),
            tooltip: { trigger: "item" as const, formatter: (p: { name?: string }) => `Event ${p.name ?? ""}` },
            z: 5,
          }]
        : []),
      // The selected event's worst moment: a dashed line, labelled with the
      // value the event reports, neutral like the markers.
      ...(worst
        ? [{
            type: "line" as const, data: [], silent: true,
            markLine: {
              silent: true, symbol: "none",
              lineStyle: { color: colors.textPrimary, type: "dashed" as const, width: 1, opacity: 0.8 },
              label: { formatter: worst.label, position: "insideEndTop" as const, color: colors.textPrimary, fontFamily: fontMono, fontSize: 10 },
              data: [{ xAxis: worst.x_s }],
            },
          }]
        : [])],
    } as EChartsOption;
  }, [active, series, colorFor, phases, highlight, zoomWindow, markers, worst, fullEnd]);

  return (
    <div>
      <EChartBase option={option} height={260} zoomKey={zoomKey} onZoom={onZoomChange} onPointClick={data => {
        if (data?.laneId) current.current?.find(m => m.id === data.laneId)?.select?.();
      }} />
      <div style={{ fontSize: 11, color: colors.textTertiary, marginTop: 8 }}>
        Each line is indexed to 0–100% of its own flight range so shapes line up — real values with units are at the cursor.
      </div>
    </div>
  );
}
