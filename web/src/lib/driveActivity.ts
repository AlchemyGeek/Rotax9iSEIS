import { useSyncExternalStore } from "react";

// Spec 14 v0.28: what Drive is doing, kept outside the Settings page. A sync
// runs in the engine whether or not the page that started it is still open;
// leaving Settings mid-sync and coming back shows it still running, or what
// it did, and the header shows it from every page.

export interface DriveActivity {
  /** What is happening ("Syncing with Google Drive…"), or null when idle. */
  working: string | null;
  /** When `working` began (ms since epoch). */
  startedAt: number | null;
  /** What the last action did, once it finished. */
  note: string | null;
  /** The last failure, in words. */
  error: string | null;
  /** Which action `working` belongs to: only that action clears it. */
  runId: number;
}

const IDLE: DriveActivity = { working: null, startedAt: null, note: null, error: null, runId: 0 };
let nextRun = 0;
let state: DriveActivity = IDLE;
const listeners = new Set<() => void>();

export function driveActivity(): DriveActivity {
  return state;
}

export function setDriveActivity(patch: Partial<DriveActivity>): void {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}

function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useDriveActivity(): DriveActivity {
  return useSyncExternalStore(subscribe, driveActivity, driveActivity);
}

/** An action begins: it is the one shown until it ends. Returns its id. */
export function startDriveActivity(label: string): number {
  nextRun += 1;
  setDriveActivity({ working: label, startedAt: Date.now(), note: null, runId: nextRun });
  return nextRun;
}

/** An action ends; a newer one still running is left showing. */
export function endDriveActivity(runId: number, patch: Partial<DriveActivity> = {}): void {
  if (state.runId === runId) setDriveActivity({ ...patch, working: null, startedAt: null });
  else setDriveActivity(patch);
}

/** Tests: back to idle. */
export function resetDriveActivity(): void {
  state = IDLE;
  listeners.forEach((l) => l());
}
