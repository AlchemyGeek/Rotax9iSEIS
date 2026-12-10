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
