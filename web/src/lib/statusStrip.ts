import type { BitState, EngineStatusRow } from "../types/contract";

// The overview retains time spans and opaque selections, never the full raw sample pages.
export interface Span { start: number; end: number; state: BitState }
export interface Change { before: number; at: number; state: BitState; selection: string }
export interface Overview {
  spans: Span[];
  changes: Change[];
  lastOrdinal: number;
  timeSource?: string;
}

export function appendPage(view: Overview, rows: EngineStatusRow[]) {
  for (const row of rows) {
    if (row.ordinal <= view.lastOrdinal) continue;
    view.lastOrdinal = row.ordinal;
    const prev = view.spans.at(-1);
    const t = row.elapsed_s;
    if (prev && row.continuous && prev.end < t) {
      if (row.selection) {
        view.changes.push({ before: prev.end, at: t, state: row.state, selection: row.selection });
      } else if (prev.state === row.state) {
        prev.end = t;
        continue;
      }
    }
    if (row.state !== "unknown") view.spans.push({ start: t, end: t, state: row.state });
  }
}

// No nearest-neighbor extrapolation over gaps, including the change bracket itself.
export function bitAt(spans: Span[], t: number): BitState {
  let lo = 0, hi = spans.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (spans[mid].start <= t) lo = mid + 1;
    else hi = mid;
  }
  const span = spans[lo - 1];
  return span && t <= span.end ? span.state : "unknown";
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
