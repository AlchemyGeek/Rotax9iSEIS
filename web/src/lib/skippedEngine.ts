import type { ExclusionEntry } from "../types/contract";

// #8 ground runs: a skipped ground session says whether the engine ran.
// Only from an enriched entry (listExclusions with enrich); an entry the
// server couldn't open says nothing.

/** The badge: "Ground run" for a ground session with the engine running. */
export function skippedBadge(e: ExclusionEntry, categoryLabel: string): string {
  return e.category === "ground_session" && e.engine_ran ? "Ground run" : categoryLabel;
}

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
