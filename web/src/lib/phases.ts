import type { Phase } from "../types/contract";

export interface ClippedSegment {
  phase: string;
  start_s: number;
  end_s: number;
  widthPct: number;
}

// Fixed, one hue per phase (Spec 03 v0.5 §5.2) — chosen to avoid any
// collision with the severity palette or the channel-picker colors, so
// nothing on the Flight view screen accidentally reads as a severity
// signal. UNKNOWN is the fallback for anything not in this list.
export const PHASE_ORDER = [
  "PRE_START", "ENGINE_START", "WARMUP", "TAXI", "TAKEOFF_ROLL", "CLIMB",
  "CRUISE", "DESCENT", "APPROACH", "LANDING_ROLL", "SHUTDOWN", "UNKNOWN",
] as const;

const PHASE_COLORS: Record<string, string> = {
  PRE_START: "#4B5563",
  ENGINE_START: "#7C6F57",
  WARMUP: "#8B7E6A",
  TAXI: "#84CC16",
  TAKEOFF_ROLL: "#6366F1",
  CLIMB: "#22C55E",
  CRUISE: "#0EA5E9",
  DESCENT: "#A855F7",
  APPROACH: "#EC4899",
  LANDING_ROLL: "#14B8A6",
  SHUTDOWN: "#374151",
  // Presentation only (issue #8): WARMUP after the flight, shown as cool-down.
  COOLDOWN: "#6B7A8C",
  UNKNOWN: "#1F2937",
};

export function phaseColor(phase: string): string {
  return PHASE_COLORS[phase] ?? PHASE_COLORS.UNKNOWN;
}

// For the Flight view chart's background tint (Spec 03 v0.7 §5.2) — a
// low-opacity wash behind the data, not a solid fill. Canvas fillStyle
// accepts rgba() literals fine (unlike CSS custom properties, which
// silently fail on <canvas> — see theme/colors.ts), so a plain hex->rgba
// conversion is all this needs.
export function phaseColorAlpha(phase: string, alpha: number): string {
  const hex = phaseColor(phase).replace("#", "");
  const r = parseInt(hex.slice(0, 2), 16);
  const g = parseInt(hex.slice(2, 4), 16);
  const b = parseInt(hex.slice(4, 6), 16);
  return `rgba(${r},${g},${b},${alpha})`;
}

export function phaseLabel(phase: string): string {
  if (phase === "COOLDOWN") return "cool-down";
  return phase.toLowerCase().replace(/_/g, " ");
}

// Legend order for the Flight view: the engine's phases plus the
// presentation-only cool-down. PHASE_ORDER itself stays the engine contract
// (filters and limits use it), so cool-down is never a filterable phase.
export const LEGEND_ORDER = [
  "PRE_START", "ENGINE_START", "WARMUP", "TAXI", "TAKEOFF_ROLL", "CLIMB",
  "CRUISE", "DESCENT", "APPROACH", "LANDING_ROLL", "COOLDOWN", "SHUTDOWN", "UNKNOWN",
] as const;

const AIRBORNE = new Set(["CLIMB", "CRUISE", "DESCENT", "APPROACH", "LANDING_ROLL"]);

// Issue #8, presentation label only: the engine labels the idle after landing
// WARMUP, which reads as pre-flight. For display, a WARMUP segment that comes
// after the flight's last airborne phase is shown as COOLDOWN. Stored phases,
// filters, limits and analysis are unchanged; stops between circuits (a later
// takeoff follows) stay WARMUP.
// Cool-down ends at the first SHUTDOWN or ENGINE_START after the flight: a
// WARMUP after an engine restart is a new warm-up, not cool-down.
export function presentPhases<T extends { phase: string; start_s: number }>(phases: T[]): T[] {
  let lastAir = -Infinity;
  for (const p of phases) if (AIRBORNE.has(p.phase)) lastAir = Math.max(lastAir, p.start_s);
  if (lastAir === -Infinity) return phases;
  let stopAt = Infinity;
  for (const p of phases) {
    if (p.start_s > lastAir && (p.phase === "SHUTDOWN" || p.phase === "ENGINE_START")) stopAt = Math.min(stopAt, p.start_s);
  }
  return phases.map((p) =>
    p.phase === "WARMUP" && p.start_s > lastAir && p.start_s < stopAt ? { ...p, phase: "COOLDOWN" } : p);
}

// The phase active at a given elapsed_s — the synced-cursor readout's use
// (Spec 03 v0.7 §5.2's chart tint already encodes this visually; this is
// the same fact read back as text). Picks whichever phase most recently
// started at or before t, not an exact [start_s, end_s) containment
// check, so a cursor sitting exactly on the flight's last sample (at or
// past that phase's own end_s, a common rounding case) still resolves to
// it instead of coming up empty.
export function phaseAtTime(phases: Phase[], t: number): string | undefined {
  let found: Phase | undefined;
  for (const p of phases) {
    if (p.start_s <= t && (!found || p.start_s > found.start_s)) found = p;
  }
  return found?.phase;
}

// Shared by the phase band (clipped to the current zoom window) and the
// minimap (always clipped to the full flight) — Spec 03 v0.4 §6.1: "two
// views of the same phase data at two different scopes... implement from
// one shared phase-segment calculation," not two pieces of logic that
// happen to agree today. Segment durations/widths are recomputed against
// [windowStart, windowEnd], never a phase's own full extent — a phase
// entirely outside the window is dropped, one straddling the edge is
// truncated to what's actually visible.
export function clipPhasesToWindow(phases: Phase[], windowStart: number, windowEnd: number): ClippedSegment[] {
  const span = windowEnd - windowStart || 1;
  const segments: ClippedSegment[] = [];
  for (const p of phases) {
    const s = Math.max(p.start_s, windowStart);
    const e = Math.min(p.end_s, windowEnd);
    if (e <= s) continue;
    segments.push({ phase: p.phase, start_s: s, end_s: e, widthPct: ((e - s) / span) * 100 });
  }
  return segments;
}

export interface PhaseTotal {
  phase: string;
  totalS: number;
}

// A flight revisits phases (e.g. climb/cruise/descent repeat every leg of
// a multi-stop or pattern flight) — summing each phase's segments into one
// total is far more readable than a chronological list of every individual
// occurrence, and matches how a pilot actually thinks about a flight's time
// breakdown ("47 minutes of cruise", not six separate cruise segments).
export function totalsByPhase(segments: ClippedSegment[]): PhaseTotal[] {
  const totals = new Map<string, number>();
  for (const seg of segments) {
    totals.set(seg.phase, (totals.get(seg.phase) ?? 0) + (seg.end_s - seg.start_s));
  }
  // LEGEND_ORDER, not PHASE_ORDER: the presentation-only cool-down is a
  // displayed phase too, so its time must appear in the caption totals.
  return LEGEND_ORDER
    .filter((phase) => totals.has(phase))
    .map((phase) => ({ phase, totalS: totals.get(phase)! }));
}

export function formatDuration(seconds: number): string {
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m ${sec}s`;
}
