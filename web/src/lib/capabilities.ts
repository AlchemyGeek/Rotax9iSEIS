import { useEffect, useState } from "react";
import { getEngineClient } from "./engineClient";
import type { HostCapabilities } from "../types/contract";

// Spec 04 v0.7 §9.5 / Spec 03 §6.4: one build; the UI gates on the host's
// features, never on which host it is. Unknown (an older server, a test
// with a mocked client) behaves as the local server always has.

let loading: Promise<HostCapabilities | null> | null = null;
let known: HostCapabilities | null = null;

export function loadCapabilities(): Promise<HostCapabilities | null> {
  if (!loading) {
    loading = Promise.resolve()
      .then(() => getEngineClient().getCapabilities())
      .then((c) => (known = c ?? null), () => null);
  }
  return loading;
}

export function useCapabilities(): HostCapabilities | null {
  const [caps, setCaps] = useState<HostCapabilities | null>(known);
  useEffect(() => {
    let live = true;
    loadCapabilities().then((c) => { if (live) setCaps(c); });
    return () => { live = false; };
  }, []);
  return caps;
}

/** Tests: forget what was loaded. */
export function resetCapabilities() {
  loading = null;
  known = null;
}

// Spec 14 v0.27: which app is running — the page itself, a local server,
// or the one Claude Desktop's extension started. An older server that
// doesn't say is a local server.
export type Runtime = "browser" | "local_server" | "claude_desktop";

export function runtimeOf(caps: HostCapabilities): Runtime {
  if (caps.runtime) return caps.runtime;
  return caps.host === "browser" ? "browser" : "local_server";
}

/** The header's short label. */
export const RUNTIME_LABEL: Record<Runtime, string> = {
  browser: "In browser",
  local_server: "Local server",
  claude_desktop: "Claude Desktop",
};

/** Settings' sentence, after "Runs". */
export const RUNTIME_TEXT: Record<Runtime, string> = {
  browser: "in this browser — nothing installed, data in the browser's storage",
  local_server: "on this computer — the local server (slingology-eis serve)",
  claude_desktop: "on this computer — started by Claude Desktop's extension",
};
