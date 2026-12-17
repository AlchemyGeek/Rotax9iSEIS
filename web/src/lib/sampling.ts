import type { Sampling } from "../types/contract";

// #8: how a recording was sampled — what a chart of it can and can't show.
// Two things kept apart (review H01): a log FASTER than the 1-second grid
// keeps only one observation a second (sample reduction); a log SLOWER
// than it has seconds filled in between its rows (interpolation).

/** A usable interval: finite and positive (review H03). */
function interval(s: Sampling | null | undefined): number | null {
  const v = s?.interval_s;
  return typeof v === "number" && Number.isFinite(v) && v > 0 ? v : null;
}

/** "every 5 s", "every 1 s", "4 times a second". */
export function samplingRate(interval_s: number): string {
  if (interval_s >= 1) return `every ${Number(interval_s.toFixed(interval_s < 10 ? 2 : 0))} s`;
  const perSecond = 1 / interval_s;
  return `${Number(perSecond.toFixed(perSecond < 10 ? 1 : 0))} times a second`;
}

/** Whether the analysis keeps fewer observations than the log has. */
export function reducedSampling(s: Sampling | null | undefined): boolean {
  const v = interval(s);
  return v != null && s?.grid_s != null && v < s.grid_s - 1e-9;
}

/** "Logged 4 times a second (4,000 rows) · analysed at 1 sample per second";
 *  "Logged every 5 s (232 rows) · on a 1 s grid, 80% filled in"; null when
 *  unknown (an analysis from before 1.3.3, or no valid interval). */
export function samplingText(s: Sampling | null | undefined): string | null {
  const v = interval(s);
  if (!s || v == null) return null;
  const rows = s.samples != null ? ` (${s.samples.toLocaleString("en-US")} rows)` : "";
  const filled = s.filled_share != null && s.filled_share > 0 ? Math.round(s.filled_share * 100) : 0;
  if (reducedSampling(s)) {
    const perGrid = s.grid_s === 1 ? "1 sample per second" : `1 sample every ${s.grid_s} s`;
    return `Logged ${samplingRate(v)}${rows} · analysed at ${perGrid}${filled ? ` · ${filled}% of seconds filled in` : ""}`;
  }
  const grid = s.grid_s != null ? ` · on a ${s.grid_s} s grid${filled ? `, ${filled}% filled in` : ""}` : "";
  return `Logged ${samplingRate(v)}${rows}${grid}`;
}

/** The hover: what the analysis kept, what was filled in, what may be missed. */
export function samplingTitle(s: Sampling | null | undefined): string {
  const v = interval(s);
  if (!s || v == null) return "";
  const base = "The interval between the log's own rows, measured before analysis.";
  const reduced = reducedSampling(s)
    ? " The analysis keeps one observation per second of this log, so a brief event or peak between kept observations may be absent from the chart and the results."
    : "";
  const filled = s.filled_share != null && s.filled_share > 0
    ? " Seconds with no row of their own are filled in (interpolated across short gaps), not measured."
    : "";
  const coarse = v > 2
    ? ` Logged only every ${Number(v.toFixed(1))} s: a spike or dip shorter than that may not appear at all, and a peak may read low.`
    : "";
  return base + reduced + filled + coarse;
}
