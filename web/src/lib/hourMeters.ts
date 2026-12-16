import type { HourMeter } from "../types/contract";

// #8: hour-meter readings as a pilot reads them — always one decimal
// (293.0, not 293), the meter named, an estimated end marked.

export function hours(v: number | null | undefined): string {
  return v == null ? "—" : v.toFixed(1);
}

/** "Tach 293.0" — the reading at the end of the flight, for the Flights list.
 *  A meter with no end reading shows its start, said as such. */
export function meterEnd(m: HourMeter): string {
  if (m.end == null) return `${m.label} ${hours(m.start)} at start`;
  return `${m.label} ${m.end_estimated ? "≈" : ""}${hours(m.end)}`;
}

/** "Tach 292.7 → 293.0" — start to end, for the flight page. A missing
 *  reading is left out, never filled from the other end. */
export function meterSpan(m: HourMeter): string {
  if (m.end == null) return `${m.label} ${hours(m.start)} at start`;
  if (m.start == null) return `${m.label} → ${m.end_estimated ? "≈" : ""}${hours(m.end)}`;
  return `${m.label} ${hours(m.start)} → ${m.end_estimated ? "≈" : ""}${hours(m.end)}`;
}

export function meterTitle(m: HourMeter, at: "end" | "span"): string {
  const est = m.end_estimated ? " The end is estimated from the flight's duration: the log doesn't record it." : "";
  const gap = m.end_rejected
    ? " The end reading was rejected: the meter went backwards or read invalid, so it isn't shown or estimated."
    : m.start == null ? " The log has no reading at the start." : m.end == null ? " The log has no reading at the end." : "";
  return (at === "end" ? `${m.label} hours at the end of the flight.` : `${m.label} hours, start → end.`) + est + gap;
}
