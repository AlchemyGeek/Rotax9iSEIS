import type { TrendsPanel } from "../types/contract";
// Spec 12 — display units for fleet metrics with a known, fixed unit.
// Per-limit metrics (and overboost_time) carry their real unit straight
// from the engine profile as FleetMetric.unit (§11.7, Session C) — this
// table/fallback is only consulted when that field is absent.
export const TRENDS_METRIC_UNITS: Record<string, string> = {
  egt_spread: "°F",
  egt1_deviation: "°F",
  egt2_deviation: "°F",
  egt3_deviation: "°F",
  egt4_deviation: "°F",
  oil_temp_peak: "°F",
  coolant_temp_peak: "°F",
  oil_coolant_ratio: "",
  overboost_time: "s",
  cruise_efficiency: "nm/gal",
  cruise_fuel_flow: "gal/hr",
  climb_thermal_rate: "°F/min",
  takeoff_map_residual_inhg: "inHg",
};

export function unitFor(metricId: string): string {
  if (metricId in TRENDS_METRIC_UNITS) return TRENDS_METRIC_UNITS[metricId];
  if (metricId.endsWith("_time_above_pct") || metricId.endsWith("_time_beyond_outer_pct")) return "%";
  if (metricId.endsWith("_block_s")) return "s";
  return "";
}

// "cylinder 3" for egt3_deviation, else the metric id humanized.
// Spec 12 v0.11 §8.4: time_beyond_outer_pct names its bound when known.
// A label the engine sent with the panel (from the engine profile — the
// take-off power time limit is "Overboost" on the 915iS/916iS and has no
// boost wording on the 912iS) wins over the id humanized.
export interface TrendsLabels {
  panels: Record<string, string>;
  metrics: Record<string, string>;
}

export function trendsLabels(panels: readonly TrendsPanel[]): TrendsLabels {
  const out: TrendsLabels = { panels: {}, metrics: {} };
  for (const p of panels) {
    if (p.label) out.panels[p.panel] = p.label;
    for (const m of p.metrics) if (m.label) out.metrics[m.metric_id] = m.label;
  }
  return out;
}

export function metricLabel(metricId: string, outer?: { value: number; unit?: string }, labels?: TrendsLabels): string {
  if (metricId.endsWith("_time_beyond_outer_pct") && outer) {
    return `time beyond ${outer.value}${outer.unit ? ` ${outer.unit}` : ""}, % of engine time`;
  }
  const given = labels?.metrics[metricId];
  if (given) return given;
  const cyl = /^egt([1-4])_deviation$/.exec(metricId);
  if (cyl) return `cylinder ${cyl[1]}`;
  if (metricId === "egt_spread") return "EGT spread";
  return metricId.replace(/_/g, " ");
}

export const PANEL_LABELS: Record<string, string> = {
  cylinder_balance: "Cylinder balance",
  thermal: "Thermal",
  boost_power: "Boost / power",
  fuel: "Fuel",
};

export function panelLabel(panel: string, labels?: TrendsLabels): string {
  const given = labels?.panels[panel];
  if (panel.startsWith("limit:")) return `Limit: ${given ?? panel.slice("limit:".length).replace(/_/g, " ")}`;
  if (panel.startsWith("cas:")) return `Alert: ${panel.slice("cas:".length)}`;
  return PANEL_LABELS[panel] ?? panel.replace(/_/g, " ");
}
