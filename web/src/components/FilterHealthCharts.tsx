import { useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { EChartBase } from "./EChartBase";
import { BAND_ORDER, bandColor, bandLabel } from "../lib/bands";
import { colors, fontMono, fontSans } from "../theme/colors";
import type { FilterHealth } from "../types/contract";

type Series = FilterHealth["series"];

// Y-axis tick with its unit: "12°F", "5%", "40 rpm".
function withUnit(v: number, unit: string): string {
  if (!unit) return `${v}`;
  return unit === "%" || unit.startsWith("\u00b0") ? `${v}${unit}` : `${v} ${unit}`;
}

// "31 s", "3 min 41 s", "1 h 05 min".
export function formatSeconds(s: number): string {
  const t = Math.round(s);
  if (t < 60) return `${t} s`;
  if (t < 3600) return `${Math.floor(t / 60)} min${t % 60 ? ` ${t % 60} s` : ""}`;
  return `${Math.floor(t / 3600)} h ${String(Math.floor((t % 3600) / 60)).padStart(2, "0")} min`;
}

// A round axis top and step for 4 intervals, so a second axis can share them.
function niceScale(max: number): { top: number; step: number } {
  const raw = Math.max(max, 1e-9) / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = ([1, 2, 2.5, 5, 10].find((m) => m * mag >= raw) ?? 10) * mag;
  return { top: step * 4, step };
}

// The reading for an excess: the limit plus it, below the limit for a MIN.
export function readingFor(limitValue: number, limitType: "MIN" | "MAX" | undefined, excess: number): number {
  return limitType === "MIN" ? limitValue - excess : limitValue + excess;
}

function fmtNum(v: number): string {
  return Number.isInteger(v) ? `${v}` : v.toFixed(Math.abs(v) >= 100 ? 0 : 1);
}

function chartOption({
  series,
  field,
  unit,
  band,
  byWeather,
  showReference,
  limitValue,
  limitType,
}: {
  series: Series;
  field: "peak_excess" | "block_s" | "time_above_pct";
  unit: string;
  band?: number | null;
  byWeather: boolean;
  showReference: boolean;
  limitValue?: number;
  limitType?: "MIN" | "MAX";
}): EChartsOption {
  const pts = series.filter((s) => s[field] !== null && s[field] !== undefined && s.engine_hours !== null);
  // Spec 09 v0.25 §12.2: the excess chart also reads as the reading itself,
  // on a right-hand axis that shares the left one's ticks.
  const readingAxis = field === "peak_excess" && limitValue !== undefined;
  const scale = readingAxis ? niceScale(Math.max(...pts.map((s) => s[field] as number), band ?? 0)) : null;
  // The reference span covers every reference flight, plotted or not — a
  // reference flight without an exceedance has no magnitude point.
  const ref = showReference ? series.filter((s) => s.in_reference && s.engine_hours !== null).map((s) => s.engine_hours as number) : [];
  // Default: teal = flights, red = beyond the filter; while the filter is
  // drifting, its reference flights are grey and shaded (what drift is
  // measured against). Coloured by weather, breaches keep a red ring.
  const pointStyle = (s: Series[number]) => {
    if (byWeather) {
      const fill = s.band ? bandColor(s.band) : colors.textTertiary;
      return s.breaches > 0 ? { color: fill, borderColor: colors.severityLimit, borderWidth: 2 } : { color: fill };
    }
    return { color: s.breaches > 0 ? colors.severityLimit : showReference && s.in_reference ? colors.textTertiary : colors.chartData };
  };
  return {
    animation: false,
    grid: { left: 58, right: readingAxis ? 58 : 12, top: 10, bottom: 26 },
    tooltip: {
      trigger: "item",
      backgroundColor: colors.panelControl,
      borderColor: colors.border,
      textStyle: { color: colors.textPrimary, fontSize: 11, fontFamily: fontMono },
      formatter: (p: unknown) => {
        const s = pts[(p as { dataIndex: number }).dataIndex];
        if (!s) return "";
        const v = s[field] as number;
        const side = limitType === "MIN" ? "min" : "max";
        const reading = s.peak_value ?? (limitValue !== undefined ? readingFor(limitValue, limitType, v) : null);
        const valueLines =
          field === "peak_excess"
            ? [
                `${withUnit(Number(v.toFixed(2)), unit)} past the limit`,
                reading !== null && limitValue !== undefined ? `reading ${withUnit(Number(fmtNum(reading)), unit)} (${side} ${withUnit(limitValue, unit)})` : "",
              ]
            : field === "time_above_pct"
              ? [`${v.toFixed(1)}% of engine time${s.time_above_s !== null && s.time_above_s !== undefined ? ` · ${formatSeconds(s.time_above_s)}` : ""}`]
              : [`${v.toFixed(0)} ${unit}`];
        return [
          `${s.date ?? ""} · ${s.engine_hours?.toFixed(1)} h`,
          ...valueLines,
          s.band ? `band: ${bandLabel(s.band)}` : "",
          showReference && s.in_reference ? "reference flight" : "",
          s.breaches ? `${s.breaches} beyond the filter` : s.events ? `${s.events} event(s), all within the filter` : "",
          // Spec 09 v0.20 §12.2: per flight, the events hidden by phase.
          s.suppressed_by_phase ? `${s.suppressed_by_phase} suppressed by phase` : "",
        ].filter(Boolean).join("<br/>");
      },
    },
    xAxis: {
      type: "value",
      scale: true,
      axisLabel: { color: colors.textTertiary, fontSize: 10, fontFamily: fontMono, formatter: (v: number) => `${v.toFixed(0)}h` },
      axisLine: { lineStyle: { color: colors.border } },
      splitLine: { show: false },
    },
    yAxis: [
      {
        type: "value",
        scale: false,
        ...(scale ? { min: 0, max: scale.top, interval: scale.step } : {}),
        axisLabel: { color: colors.textTertiary, fontSize: 10, fontFamily: fontMono, formatter: (v: number) => withUnit(v, unit) },
        splitLine: { lineStyle: { color: colors.borderSubtle } },
      },
      ...(scale && limitValue !== undefined
        ? [{
            type: "value" as const,
            position: "right" as const,
            min: 0, max: scale.top, interval: scale.step,
            axisLabel: { color: colors.textTertiary, fontSize: 10, fontFamily: fontMono,
              formatter: (v: number) => withUnit(Number(fmtNum(readingFor(limitValue, limitType, v))), unit) },
            splitLine: { show: false },
          }]
        : []),
    ],
    series: [
      {
        type: "scatter",
        symbolSize: 6,
        data: pts.map((s) => ({ value: [s.engine_hours as number, s[field] as number], itemStyle: pointStyle(s) })),
        markArea: ref.length
          ? { silent: true, itemStyle: { color: colors.referenceFill }, data: [[{ xAxis: Math.min(...ref) - 0.5 }, { xAxis: Math.max(...ref) + 0.5 }]] }
          : undefined,
        markLine:
          band !== undefined && band !== null
            ? {
                silent: true,
                symbol: "none",
                lineStyle: { color: colors.severityWatch, type: "dashed" },
                label: { formatter: "filter band", position: "insideEndTop", color: colors.severityWatch, fontSize: 10, fontFamily: fontSans },
                data: [{ yAxis: band }],
              }
            : undefined,
      },
    ],
  };
}

function ChartTitle({ children }: { children: string }) {
  return <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text-secondary)", marginBottom: 2 }}>{children}</div>;
}

function Dot({ color, ring }: { color: string; ring?: string }) {
  return (
    <span
      style={{ display: "inline-block", width: 8, height: 8, borderRadius: "50%", background: color, border: ring ? `2px solid ${ring}` : undefined, marginRight: 5, verticalAlign: "middle" }}
    />
  );
}

const WEATHER_TOGGLE_LABEL: Record<string, string> = {
  oat_band: "Colour by outside temperature",
  da_band: "Colour by density altitude",
};

// Spec 09 §12.2: a filter's two small charts over flights — how far past
// the limit each flight went (with the filter band drawn) and how much of
// it was spent past the limit. Teal: flights; red: beyond the filter.
// While the filter is drifting, the reference flights it compares against
// are grey and shaded.
// For a weather-sensitive limit, an optional colouring by weather band
// (the Trends view's stratified colours) shows why a flight that looks
// high can still be normal for its conditions.
export function FilterHealthCharts({
  health,
  unit,
  limitValue,
  limitType,
  stratifyKind,
  blockLabel,
}: {
  health: FilterHealth;
  blockLabel?: string; // the take-off power time limit's block, named by the engine profile
  unit: string;
  limitValue: number;
  limitType?: "MIN" | "MAX";
  stratifyKind?: string | null;
}) {
  const [byWeather, setByWeather] = useState(false);
  const isOverboost = health.target.kind === "limit" && health.target.limit_id === "overboost";
  const magField = isOverboost ? "block_s" : "peak_excess";
  const band = health.resolved_band?.value;
  // The reference flights only matter to the pilot when the filter is
  // drifting away from them, so they're shaded only then.
  const showReference = Boolean(health.drift_details?.length);
  const bands = useMemo(
    () =>
      [...new Set(health.series.map((s) => s.band).filter((b): b is string => Boolean(b)))].sort(
        (a, b) => (BAND_ORDER[a] ?? 9) - (BAND_ORDER[b] ?? 9),
      ),
    [health],
  );
  const magOption = useMemo(
    () =>
      chartOption({
        series: health.series,
        field: magField,
        unit: isOverboost ? "s" : unit,
        band: isOverboost && band !== null && band !== undefined ? limitValue + band : band,
        byWeather,
        showReference,
        ...(isOverboost ? {} : { limitValue, limitType }),
      }),
    [health, magField, isOverboost, unit, band, limitValue, limitType, byWeather, showReference],
  );
  const pctOption = useMemo(
    () => chartOption({ series: health.series, field: "time_above_pct", unit: "%", byWeather, showReference }),
    [health, byWeather, showReference],
  );
  const legendStyle: React.CSSProperties = { fontSize: 11, color: "var(--text-tertiary)", display: "flex", gap: 14, flexWrap: "wrap", alignItems: "center" };
  // A limit none of the flights went past has no magnitudes to plot, and
  // its time-past-the-limit chart is all zeros — say so instead.
  const anyEvents = health.series.some((s) => s[magField] !== null && s[magField] !== undefined && s.engine_hours !== null);
  if (!anyEvents) {
    return (
      <div style={{ fontSize: 12, color: "var(--text-tertiary)" }}>
        None of your flights has gone past this limit yet, so there is nothing to chart.
      </div>
    );
  }
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={{ display: "grid", gridTemplateColumns: isOverboost ? "1fr" : "1fr 1fr", gap: 12 }}>
        <div>
          <ChartTitle>{isOverboost ? `Longest ${blockLabel ?? "continuous block"} (s)` : `How far past the limit (${unit}) · the reading on the right`}</ChartTitle>
          <EChartBase option={magOption} height={140} />
        </div>
        {!isOverboost && (
          <div>
            <ChartTitle>Time past the limit (% of engine time; the time on hover)</ChartTitle>
            <EChartBase option={pctOption} height={140} />
          </div>
        )}
      </div>
      <div style={legendStyle}>
        {byWeather ? (
          <>
            {bands.map((b) => (
              <span key={b}>
                <Dot color={bandColor(b)} />
                {bandLabel(b)}
              </span>
            ))}
            <span>
              <Dot color="transparent" ring={colors.severityLimit} />
              beyond your filter
            </span>
          </>
        ) : (
          <>
            {showReference && (
              <span>
                <Dot color={colors.textTertiary} />
                reference flights (shaded)
              </span>
            )}
            <span>
              <Dot color={colors.chartData} />
              {showReference ? "other flights" : "flights"}
            </span>
            <span>
              <Dot color={colors.severityLimit} />
              beyond your filter
            </span>
          </>
        )}
        {band !== null && band !== undefined && <span style={{ color: "var(--severity-watch)" }}>- - filter band</span>}
        {stratifyKind && bands.length > 1 && (
          <label style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 5, cursor: "pointer" }}>
            <input type="checkbox" checked={byWeather} onChange={(e) => setByWeather(e.target.checked)} />
            {WEATHER_TOGGLE_LABEL[stratifyKind] ?? "Colour by weather"}
          </label>
        )}
      </div>
    </div>
  );
}
