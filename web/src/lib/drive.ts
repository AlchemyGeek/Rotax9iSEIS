import type { DriveUnlinkReason, DriveDiscovered } from "../types/contract";

// Spec 17 §14–§15 — wording for Settings → App's Google Drive panel.

export const UNLINKED_TEXT: Record<DriveUnlinkReason, string> = {
  pilot: "Sync is off for this workspace. Its copy in Google Drive is still there; turning sync on again picks up from it.",
  access_revoked:
    "Sync was turned off because Google no longer accepted this computer's sign-in (access removed in your Google Account, or the sign-in expired). Sign in again, then turn sync back on.",
  deleted_in_drive:
    "Sync was turned off because this workspace's copy was deleted from Google Drive. Nothing on this computer was changed.",
  deleted_from_here: "This workspace's copy was deleted from Google Drive from this computer. Turning sync on again makes a fresh copy.",
};

export const DISCOVERED_TEXT: Record<DriveDiscovered["status"], string> = {
  added: "Added to this computer",
  linked: "Already synced here",
  known: "Already on this computer (sync off)",
  unsupported: "Can't be opened here",
};

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

export function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

export function whenText(iso?: string | null): string {
  if (!iso) return "never";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

// A conflict's path, as the pilot knows the thing.
export function conflictLabel(path: string): string {
  if (path === "aircraft/aircraft.json") return "The aircraft's details";
  if (path === "aircraft/notes.md") return "The aircraft's notes";
  if (path.startsWith("documents/")) return `Document ${path.slice("documents/".length)}`;
  return path;
}

// What a sync did, in a line (Spec 17 §8): shown when Sync now, or turning
// sync on, finishes.
export interface DriveSyncResult {
  pull?: { pulled?: string[]; flights_added?: string[]; flights_updated?: string[]; flights_removed?: string[] } | null;
  push?: { pushed?: string[]; logs_uploaded?: number } | null;
  conflicts?: unknown[];
  drive_copy_deleted?: boolean;
}

export function syncSummary(r: DriveSyncResult | null | undefined, at: Date = new Date()): string {
  const time = at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (!r) return `Synced at ${time}.`;
  if (r.drive_copy_deleted) return "This workspace's copy was deleted from Google Drive, so sync was turned off. Nothing here was changed.";
  const sent = r.push?.pushed?.length ?? 0;
  const logs = r.push?.logs_uploaded ?? 0;
  const got = r.pull?.pulled?.length ?? 0;
  const added = r.pull?.flights_added?.length ?? 0;
  const updated = r.pull?.flights_updated?.length ?? 0;
  const removed = r.pull?.flights_removed?.length ?? 0;
  const parts: string[] = [];
  if (sent || logs) parts.push(`sent ${[sent && plural(sent, "change"), logs && plural(logs, "log")].filter(Boolean).join(" and ")}`);
  if (got) parts.push(`received ${plural(got, "change")}`);
  if (added) parts.push(`${plural(added, "flight")} added from another computer`);
  if (updated) parts.push(`${plural(updated, "flight")} updated from another computer`);
  if (removed) parts.push(`${plural(removed, "flight")} removed on another computer`);
  const conflicts = r.conflicts?.length ?? 0;
  const tail = conflicts ? ` ${plural(conflicts, "conflict")} to look at below.` : "";
  return parts.length ? `Synced at ${time}: ${parts.join(", ")}.${tail}` : `Synced at ${time}: already up to date.${tail}`;
}
