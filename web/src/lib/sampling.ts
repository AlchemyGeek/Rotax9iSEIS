import type { Sampling } from "../types/contract";

// #8: how a recording was sampled — what a chart of it can and can't show.

/** "every 5 s", "every 1 s", "4 times a second". */
export function samplingRate(interval_s: number): string {
  if (interval_s >= 1) return `every ${Number(interval_s.toFixed(interval_s < 10 ? 2 : 0))} s`;
  const perSecond = 1 / interval_s;
  return `${Number(perSecond.toFixed(perSecond < 10 ? 1 : 0))} times a second`;
}

/** "Logged every 5 s (232 rows) · on a 1 s grid, 80% filled in"; null when unknown
 *  (an analysis from before 1.3.3). */
export function samplingText(s: Sampling | null | undefined): string | null {
  if (!s || s.interval_s == null) return null;
  const grid = s.grid_s != null && s.filled_share != null
    ? ` · on a ${s.grid_s} s grid, ${Math.round(s.filled_share * 100)}% filled in`
    : "";
  const rows = s.samples != null ? ` (${s.samples.toLocaleString("en-US")} rows)` : "";
  return `Logged ${samplingRate(s.interval_s)}${rows}${grid}`;
}

/** The caution for a coarse log: what it may miss. */
export function samplingTitle(s: Sampling | null | undefined): string {
  if (!s || s.interval_s == null) return "";
  const base = "The median interval between the log's own rows.";
  const grid = s.grid_s != null ? " Rows between them are filled in on the chart's 1-second grid (interpolated across short gaps), not measured." : "";
  const coarse = s.interval_s > 2
    ? ` Logged only every ${Number(s.interval_s.toFixed(1))} s: a spike or dip shorter than that may not appear at all, and a peak may read low.`
    : "";
  return base + grid + coarse;
}
