import type { BitState, EngineStatusRow } from "../types/contract";

// The overview retains time spans and opaque selections, never the full raw sample pages.
export interface Span {
  start: number;
  end: number;
  state: BitState;
  word: number | null;
  entry?: Change;
  exit?: Change;
  laneGap?: boolean;
  tachLost?: boolean;
  inferred?: "ECO" | "POWER";
}
export interface Change { before: number; at: number; state: BitState; selection: string; interpretation?: string }
export interface Overview {
  spans: Span[];
  changes: Change[];
  lastOrdinal: number;
  lastReason?: string | null;
  laneGap?: boolean;
  timeSource?: string;
}

export function appendPage(view: Overview, rows: EngineStatusRow[]) {
  for (const row of rows) {
    if (row.ordinal <= view.lastOrdinal) continue;
    const priorOrdinal = view.lastOrdinal;
    const priorReason = view.lastReason;
    view.lastOrdinal = row.ordinal;
    const prev = view.spans.at(-1);
    const t = row.elapsed_s;
    const adjacent = row.ordinal === priorOrdinal + 1;
    view.lastReason = row.reason;
    if (row.state === "unknown") {
      if (row.reason === "lane_uncertain") view.laneGap = true;
      if (prev && adjacent && !priorReason) {
        prev.laneGap ||= row.reason === "lane_uncertain";
        prev.tachLost = row.reason === "tach_unavailable";
      }
      continue;
    }
    const span: Span = { start: t, end: t, state: row.state, word: row.word, laneGap: adjacent && priorReason === "lane_uncertain" };
    if (prev && row.continuous && prev.end < t) {
      if (row.selection) {
        const change = { before: prev.end, at: t, state: row.state, selection: row.selection };
        prev.exit = span.entry = change;
        view.changes.push(change);
      } else if (prev.state === row.state) {
        prev.end = t;
        // Keep the raw span intact, but never extrapolate a mapping to a mixed word run.
        if (prev.word !== row.word) prev.word = null;
        continue;
      }
    }
    view.spans.push(span);
  }
}

// Resolve in recording order after paging. An interruption separates the two
// halves even if the next usable observation has the same bit value.
export function interpretRuns(spans: Span[]) {
  for (const [i, run] of spans.entries()) {
    if (run.state !== "clear") continue;
    const left = spans[i - 1], right = spans[i + 1];
    const other = run.word !== 0x90400005 ||
      (run.entry && left?.word !== 0x90400007) || (run.exit && right?.word !== 0x90400007);
    if (!other && run.entry && run.exit && left?.exit === run.entry && right?.entry === run.exit) {
      left.inferred = right.inferred = "ECO";
      run.inferred = "POWER";
      run.entry.interpretation = "Inferred ECO → POWER";
      run.exit.interpretation = "Inferred POWER → ECO";
      continue;
    }
    const reason = run.laneGap ? "lane data loss" :
      run.tachLost ? "tach lost, possible shutdown" :
      other ? "other status word" : "incomplete cycle";
    if (run.entry) run.entry.interpretation = "Ambiguous · " + reason;
    if (run.exit) run.exit.interpretation = "Ambiguous · " + reason;
  }
}

// No nearest-neighbor extrapolation over gaps, including the change bracket itself.
export function spanAt(spans: Span[], t: number) {
  let lo = 0, hi = spans.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (spans[mid].start <= t) lo = mid + 1;
    else hi = mid;
  }
  const span = spans[lo - 1];
  return span && t <= span.end ? span : undefined;
}

export function bitAt(spans: Span[], t: number): BitState {
  return spanAt(spans, t)?.state ?? "unknown";
}

export function clusters(changes: Change[], start: number, end: number, width: number) {
  const groups: Change[][] = [];
  for (const change of changes) {
    if (change.at < start || change.at > end) continue;
    const group = groups.at(-1);
    if (group && (change.at - group[0].at) * width < 32 * (end - start)) group.push(change);
    else groups.push([change]);
  }
  return groups;
}
