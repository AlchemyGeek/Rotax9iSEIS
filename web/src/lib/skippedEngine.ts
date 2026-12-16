import type { ExclusionEntry } from "../types/contract";

// #8: a skipped ground session says why — the engine never ran, or the log
// has no engine data. (A ground run with the engine running is a flight,
// Spec 02 v0.30; one still skipped is an entry the pilot made or one not
// yet reopened.) Only from an enriched entry (listExclusions with enrich);
// an entry the server couldn't open says nothing.

/** "Engine ran 8 min · peak 3,537 rpm" / "Engine not running" /
 *  "No engine data — avionics on, engine off"; null when unknown. */
export function engineLine(e: ExclusionEntry): string | null {
  if (e.engine_ran == null) return null;
  if (e.engine_ran) {
    const rpm = e.max_rpm != null ? ` · peak ${Math.round(e.max_rpm).toLocaleString("en-US")} rpm` : "";
    return `Engine ran ${e.engine_run_min ?? 0} min${rpm}`;
  }
  return e.engine_data ? "Engine not running" : "No engine data — avionics on, engine off";
}

/** A Ground session row: "engine ran 8 min" / "engine ran < 1 min" / "engine off". */
export function engineRunLabel(min: number): string {
  if (min <= 0) return "engine off";
  return min < 1 ? "engine ran < 1 min" : `engine ran ${Math.round(min)} min`;
}
