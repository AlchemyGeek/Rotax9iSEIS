import type { EChartsOption } from "echarts";
import type { EventRule, RuleGroup, RuleOccurrence, RuleOccurrences } from "../types/contract";
import { colors, fontMono, fontSans } from "../theme/colors";
import { ECU_CLASS_LABEL, notLaneCheckText } from "./casEvent";

// Spec 09 v0.24 §12.5 / Spec 03 v0.42 §5.11 — the Events page: one card per
// rule (a limit at one level, or a classified CAS alert) with an occurrence,
// in severity groups. The engine (list_rule_occurrences) gives the rules in
// page order; this module words them and builds their charts. It judges
// nothing: no verdict words, and nothing on a normal_range card says
// "exceed" in any form (§12.5.7).

export const GROUP_LABEL: Record<RuleGroup, string> = {
  WARNING: "WARNING", CAUTION: "CAUTION", ADVISORY: "ADVISORY", info: "info",
};

export interface RuleGroupView {
  group: RuleGroup;
  heading: string; // "WARNING · 3 rules"
  rules: EventRule[];
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** §12.5.3: groups in the engine's order — it already sorted the rules. */
export function groupRules(rules: EventRule[]): RuleGroupView[] {
  const out: RuleGroupView[] = [];
  for (const r of rules) {
    let g = out[out.length - 1];
    if (!g || g.group !== r.group) {
      g = { group: r.group, heading: "", rules: [] };
      out.push(g);
    }
    g.rules.push(r);
  }
  for (const g of out) g.heading = `${GROUP_LABEL[g.group]} · ${plural(g.rules.length, "rule")}`;
  return out;
}

/** §12.5.4: "212 occurrences on 58 of 63 flights · last 2026-11-17". */
export function ruleCounts(rule: EventRule, flightsTotal: number): string {
  return `${plural(rule.occurrence_count, "occurrence")} on ${rule.flight_count} of ${plural(flightsTotal, "flight")}`
    + (rule.last_date ? ` · last ${rule.last_date}` : "");
}

/** §12.5.8. */
export function emptySentence(flightsTotal: number): string {
  return `No limit or CAS events on the ${plural(flightsTotal, "flight")} in this workspace.`;
}

/** §12.5.5: a fully suppressed rule with *Show filtered* off. */
export function allHiddenLine(rule: EventRule): string {
  return rule.occurrence_count === 1
    ? "the one occurrence is hidden by your filter"
    : `all ${rule.occurrence_count} occurrences are hidden by your filter`;
}

/** Q17: a flight with no engine-hours figure is counted under the card, not plotted. */
export function unplacedLine(rule: EventRule): string | null {
  if (!rule.unplaced_count) return null;
  return `${plural(rule.unplaced_count, "occurrence")} on flights without a Tach time ${rule.unplaced_count === 1 ? "is" : "are"} not plotted`;
}

/** Whether a `rule` URL value (rule id, limit id or CAS alert name) names this rule. */
export function ruleMatches(rule: EventRule, wanted: string | null): boolean {
  if (!wanted) return false;
  return wanted === rule.rule_id || wanted === rule.target || (rule.cas_id != null && wanted === rule.cas_id);
}

function fmtNum(v: number): string {
  return Number.isInteger(v) ? String(v) : v.toFixed(1);
}

function withUnit(v: number, unit?: string): string {
  return unit ? `${fmtNum(v)} ${unit}` : fmtNum(v);
}

function fmtDuration(s: number): string {
  const t = Math.round(s);
  return t < 60 ? `${t} s` : `${Math.floor(t / 60)} min${t % 60 ? ` ${t % 60} s` : ""}`;
}

/** The phases an occurrence passes through: in order when short, else each phase once. */
export function phasesText(phases: string[]): string {
  if (phases.length <= 3) return phases.join(" → ");
  return [...new Set(phases)].join(", ");
}

export interface BoundLine {
  value: number;
  label: string;
  kind: "normal" | "outer" | "filter";
}

/** §12.5.4–5: the OM figure or figures, each labelled with its figure, and the filter's band edge. */
export function boundLines(rule: EventRule, showFiltered: boolean): BoundLine[] {
  if (rule.kind !== "limit") return [];
  const side = rule.limit_type === "MIN" ? "min" : "max";
  const out: BoundLine[] = [];
  if (rule.normal_value != null) {
    out.push({
      value: rule.normal_value, kind: "normal",
      label: rule.outer_value != null ? `OM normal ${side} ${withUnit(rule.normal_value, rule.unit)}` : `OM ${side} ${withUnit(rule.normal_value, rule.unit)}`,
    });
  }
  if (rule.outer_value != null) {
    out.push({ value: rule.outer_value, kind: "outer", label: `OM outer figure ${withUnit(rule.outer_value, rule.unit)}` });
  }
  if (showFiltered && rule.filter?.band_edge != null) {
    out.push({ value: rule.filter.band_edge, kind: "filter", label: `your filter ${withUnit(rule.filter.band_edge, rule.unit)}` });
  }
  return out;
}

/** §12.5.4 / §12.5.6: a point's or tick's tooltip lines. */
export function occurrenceTooltip(rule: EventRule, o: RuleOccurrence, data: RuleOccurrences): string[] {
  const f = data.flights[o.flight_id];
  const where = f?.name || f?.route || f?.airport || f?.date || "";
  const lines = [`${o.local_start ?? o.start_utc ?? "—"}${where ? ` · ${where}` : ""}`];
  if (rule.kind === "cas") {
    const cls = o.classification ? ECU_CLASS_LABEL[o.classification] ?? o.classification : "—";
    const reason = notLaneCheckText({ not_lane_check_reason: o.not_lane_check_reason, lane_check_band: o.lane_check_band });
    lines.push(`${cls} (${phasesText(o.phases)}), ${fmtDuration(o.duration_s)}${reason ? ` — ${reason}` : ""}`);
  } else {
    lines.push(`${phasesText(o.phases)} · ${fmtDuration(o.duration_s)} · peak ${o.peak != null ? withUnit(o.peak, rule.unit) : "—"}`);
  }
  if (o.pressure_state) lines.push("Fuel pressure · " + o.pressure_state);
  if (o.suppressed) lines.push(`within your filter${o.suppressed_by ? ` (${o.suppressed_by})` : ""}`);
  if (o.tach_h != null) lines.push(`Tach ${o.tach_h.toFixed(2)} h`);
  return lines;
}

/** The Flight view link for an occurrence: its flight, opened at the event (§12.5.4). */
export function occurrenceHref(o: RuleOccurrence): string {
  return `/flights/${o.flight_id}?event=${encodeURIComponent(o.event_id)}`;
}

/** The Tach-time extent every card shares, so the cards line up. */
export function tachExtent(data: RuleOccurrences): { min: number; max: number } | null {
  const xs = data.rules.flatMap((r) => r.occurrences.map((o) => o.tach_h)).filter((x): x is number => x != null);
  if (!xs.length) return null;
  const min = Math.min(...xs), max = Math.max(...xs);
  const pad = Math.max((max - min) * 0.02, 0.5);
  return { min: Math.floor((min - pad) * 10) / 10, max: Math.ceil((max + pad) * 10) / 10 };
}

/** The occurrences a card draws: those with a Tach time, and with *Show filtered* off, the unsuppressed ones. */
export function visibleOccurrences(rule: EventRule, showFiltered: boolean): { o: RuleOccurrence; i: number }[] {
  return rule.occurrences
    .map((o, i) => ({ o, i }))
    .filter(({ o }) => o.tach_h != null && (showFiltered || !o.suppressed));
}

// Every point and tick has a tap target (Spec 03 principle 4): an
// invisible symbol this size over each mark carries the tooltip and the click.
export const TAP_TARGET_PX = 24;

const TOOLTIP = {
  trigger: "item" as const,
  backgroundColor: colors.panelControl,
  borderColor: colors.border,
  textStyle: { color: colors.textPrimary, fontSize: 11, fontFamily: fontMono },
};

function xAxis(extent: { min: number; max: number } | null) {
  return {
    type: "value" as const, scale: true, name: "Tach time", nameLocation: "end" as const, nameGap: 6,
    nameTextStyle: { color: colors.textTertiary, fontSize: 10, fontFamily: fontSans, align: "right" as const, verticalAlign: "top" as const, padding: [14, 0, 0, 0] },
    ...(extent ? { min: extent.min, max: extent.max } : {}),
    axisLabel: { color: colors.textTertiary, fontSize: 10, fontFamily: fontMono, formatter: (v: number) => `${v.toFixed(0)}h` },
    axisLine: { lineStyle: { color: colors.border } },
    splitLine: { show: false },
  };
}

/**
 * A limit rule's chart (§12.5.4): one point per occurrence, peak value
 * against Tach time; suppressed ones hollow; the bounds as labelled lines.
 * Data rows are [tach_h, peak, occurrence index].
 */
export function limitChartOption(rule: EventRule, data: RuleOccurrences, showFiltered: boolean,
  extent: { min: number; max: number } | null): EChartsOption {
  const shown = visibleOccurrences(rule, showFiltered);
  const solid = shown.filter(({ o }) => !o.suppressed).map(({ o, i }) => [o.tach_h, o.peak, i]);
  const hollow = shown.filter(({ o }) => o.suppressed).map(({ o, i }) => [o.tach_h, o.peak, i]);
  const lines = boundLines(rule, showFiltered);
  const ys = [...shown.map(({ o }) => o.peak).filter((v): v is number => v != null), ...lines.map((l) => l.value)];
  const lo = Math.min(...ys), hi = Math.max(...ys);
  const pad = Math.max((hi - lo) * 0.08, Math.abs(hi) * 0.002, 0.5);
  const color = rule.level === "normal_range" ? colors.severityInfo : colors.chartData;
  const unit = rule.unit;
  const lineStyle: Record<BoundLine["kind"], { color: string; type: "solid" | "dotted" | "dashed" }> = {
    normal: { color: colors.severityLimit, type: "solid" },
    outer: { color: colors.severityLimit, type: "dotted" },
    filter: { color: colors.severityWatch, type: "dashed" },
  };
  return {
    animation: false,
    grid: { left: 58, right: 12, top: 14, bottom: 30 },
    tooltip: {
      ...TOOLTIP,
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      formatter: (p: any) => (Array.isArray(p.data) ? occurrenceTooltip(rule, rule.occurrences[p.data[2]], data).join("<br/>") : ""),
    },
    xAxis: xAxis(extent),
    yAxis: {
      type: "value", scale: false, min: Math.floor((lo - pad) * 10) / 10, max: Math.ceil((hi + pad) * 10) / 10,
      // The extremes are the padded data range, not round figures: only the ticks between are labelled.
      axisLabel: { color: colors.textTertiary, fontSize: 10, fontFamily: fontMono, showMinLabel: false, showMaxLabel: false,
        formatter: (v: number) => withUnit(v, unit) },
      splitLine: { lineStyle: { color: colors.borderSubtle } },
    },
    dataZoom: [{ type: "inside", xAxisIndex: 0, filterMode: "none" }],
    series: [
      { type: "scatter", name: "occurrences", data: solid, symbol: "circle", symbolSize: 7, silent: true,
        itemStyle: { color } },
      // Hollow: a ring in the point colour, nothing inside (§12.5.5).
      { type: "scatter", name: "filtered", data: hollow, symbol: "circle", symbolSize: 7, silent: true,
        // Filled with the card's own colour so the ring reads as hollow (a transparent fill drew solid).
        itemStyle: { color: colors.panel, borderColor: color, borderWidth: 1.5, opacity: 1 }, z: 3 },
      // The tap targets: invisible, larger, over every shown mark.
      { type: "scatter", name: "targets", data: shown.map(({ o, i }) => [o.tach_h, o.peak, i]), symbolSize: TAP_TARGET_PX,
        itemStyle: { color: "rgba(0,0,0,0)" }, emphasis: { disabled: true }, z: 5 },
      // One silent series per line: ECharts would otherwise share one style.
      ...lines.map((l) => ({
        type: "line" as const, data: [], silent: true,
        markLine: {
          silent: true, symbol: "none",
          lineStyle: { ...lineStyle[l.kind], width: 1.5 },
          label: {
            formatter: l.label, position: l.kind === "outer" ? "insideEndBottom" as const : "insideEndTop" as const,
            color: lineStyle[l.kind].color, fontFamily: fontSans, fontSize: 10,
          },
          data: [{ yAxis: l.value, name: l.kind }],
        },
      })),
    ],
  } as EChartsOption;
}

/** A CAS alert's strip (§12.5.6): one tick per occurrence on the same axis; no value axis, no line. */
export function casStripOption(rule: EventRule, data: RuleOccurrences, showFiltered: boolean,
  extent: { min: number; max: number } | null): EChartsOption {
  const shown = visibleOccurrences(rule, showFiltered);
  const tick = (suppressed: boolean) => shown.filter(({ o }) => o.suppressed === suppressed).map(({ o, i }) => [o.tach_h, 1, i]);
  return {
    animation: false,
    grid: { left: 58, right: 12, top: 4, bottom: 30 },
    tooltip: {
      ...TOOLTIP,
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      formatter: (p: any) => (Array.isArray(p.data) ? occurrenceTooltip(rule, rule.occurrences[p.data[2]], data).join("<br/>") : ""),
    },
    xAxis: xAxis(extent),
    yAxis: { type: "value", show: false, min: 0, max: 2 },
    dataZoom: [{ type: "inside", xAxisIndex: 0, filterMode: "none" }],
    series: [
      { type: "scatter", name: "occurrences", data: tick(false), symbol: "rect", symbolSize: [4, 18], silent: true,
        itemStyle: { color: colors.textSecondary } },
      { type: "scatter", name: "filtered", data: tick(true), symbol: "rect", symbolSize: [4, 18], silent: true,
        itemStyle: { color: colors.panel, borderColor: colors.textSecondary, borderWidth: 1.2, opacity: 1 }, z: 3 },
      { type: "scatter", name: "targets", data: shown.map(({ o, i }) => [o.tach_h, 1, i]), symbol: "rect",
        symbolSize: [TAP_TARGET_PX, 30], itemStyle: { color: "rgba(0,0,0,0)" }, emphasis: { disabled: true }, z: 5 },
    ],
  } as EChartsOption;
}
