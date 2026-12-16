import type { FlightTableRow, InsightSeverity } from "../types/contract";

// Spec 03 v0.43 §5.1: the Flights table's Insights column — the worst
// severity's badge and its number of events, info left out, with every
// severity's count in the tooltip.
const ORDER: Exclude<InsightSeverity, "info">[] = ["limit", "warning", "watch"];

export interface InsightsCell {
  severity: InsightSeverity;
  count: number;
  tooltip: string;
}

export function insightsCell(row: FlightTableRow): InsightsCell | null {
  const counts = row.event_counts;
  if (!counts) {
    // A row from a host without event_counts: the old count, never for info.
    if (!row.insight_count || !row.worst_severity || row.worst_severity === "info") return null;
    return { severity: row.worst_severity, count: row.insight_count, tooltip: `${row.insight_count} insight${row.insight_count === 1 ? "" : "s"}` };
  }
  const present = ORDER.filter((s) => (counts[s] ?? 0) > 0);
  if (present.length === 0) return null;
  const tooltip = present.map((s) => `${counts[s]} ${s} event${counts[s] === 1 ? "" : "s"}`).join(" · ");
  return { severity: present[0], count: counts[present[0]]!, tooltip };
}

// #8: what the Insights column says when no event is at or above watch, so
// it agrees with the flight page: informational insights only, no findings,
// or not assessed at all (a log not analysed, unreadable, or a ground run).
export interface NoEventsCell {
  text: string;
  tooltip: string;
}

export function noEventsCell(row: FlightTableRow): NoEventsCell {
  const n = row.insight_count;
  if (n == null || !row.flight_id) return { text: "—", tooltip: "Not assessed" };
  if (n > 0) {
    return { text: "info", tooltip: `${n} informational insight${n === 1 ? "" : "s"} — no event at a limit. Open the flight to read ${n === 1 ? "it" : "them"}.` };
  }
  return { text: "none", tooltip: "No findings" };
}

/** The event tooltip, with how events relate to the flight page's insights. */
export function eventsTooltip(cell: InsightsCell): string {
  return `${cell.tooltip}. One insight on the flight page can hold several events.`;
}
