import type { ExclusionEntry } from "../types/contract";

// #8: a skipped ground session says why — the engine never ran, or the log
// has no engine data. (A ground run with the engine running is a flight,
// Spec 02 v0.30; one still skipped is an entry the pilot made or one not
// yet reopened.) Only from an enriched entry (listExclusions with enrich);
// an entry the server couldn't open says nothing.

/** "Engine ran 8 min · peak 3,537 rpm" / "Engine not running" (RPM
 *  recorded, never above idle threshold) / "No RPM recorded — engine state
 *  unknown"; null when the server couldn't open the log. */
export function engineLine(e: ExclusionEntry): string | null {
  if (e.engine_ran == null) return null;
  if (e.engine_ran) {
    const rpm = e.max_rpm != null ? ` · peak ${Math.round(e.max_rpm).toLocaleString("en-US")} rpm` : "";
    return `Engine ran ${runMinutes(e.engine_run_min ?? 0)}${rpm}`;
  }
  return e.engine_data ? "Engine not running (RPM never above 500)" : "No RPM recorded — engine state unknown";
}

/** "8 min", or "< 1 min" for any positive time under a minute — never
 *  rounded down to nothing (review F03). */
function runMinutes(min: number): string {
  return min < 1 ? "< 1 min" : `${Math.round(min)} min`;
}

/** A Ground session row, in the three states the review asks to keep apart
 *  (F04): "engine ran 8 min" / "engine ran < 1 min" (running seen); "engine
 *  not running" (RPM recorded, never above 500); "no RPM recorded" (null:
 *  the engine's state is unknown). */
export function engineRunLabel(min: number | null): string {
  if (min == null) return "no RPM recorded";
  if (min <= 0) return "engine not running";
  return `engine ran ${runMinutes(min)}`;
}

/** What to tell the pilot when Include didn't file the recording (review R02). */
export function includeOutcomeMessage(filename: string, outcome: string | undefined): string | null {
  switch (outcome) {
    case "needs_upload":
      return `${filename}: the app has no copy of this recording (none of its file's sessions became a flight). Upload the file again to bring it in — it's marked to be included.`;
    case "changed":
      return `${filename}: the file under this name is now a different recording. Sync, then try again.`;
    case "unavailable":
      return `${filename} was marked to be included, but a watched folder isn't available right now. Reconnect it and Sync to bring it in.`;
    case "not_filed":
      return `${filename} was marked to be included, but it couldn't be filed as a flight. Try Sync, or upload the file again.`;
    default:
      return null;
  }
}

/** Why a skipped log's preview couldn't load (#8, Codex's A32 check): the
 *  server's reason when it gave one, else a connection failure. */
export function previewErrorMessage(filename: string, code: string | undefined): string {
  switch (code) {
    case "NO_KEPT_COPY":
      return `The app has no copy of ${filename}: it was uploaded, and none of its file's sessions became a flight. Upload the file again to preview or include it.`;
    case "RECORDING_CHANGED":
      return `${filename} now holds a different recording. Sync, then try again.`;
    case "SOURCE_UNAVAILABLE":
      return `${filename} couldn't be read: a watched folder isn't available right now. Reconnect it, then try again.`;
    default:
      return `Couldn't reach the app's server to load ${filename}. Check that it is running, then try again.`;
  }
}
