import { useCallback, useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { getEngineClient } from "../lib/engineClient";
import { useCapabilities } from "../lib/capabilities";
import { requestGoogleToken, revokeGoogleToken } from "../lib/googleSignIn";
import { DISCOVERED_TEXT, UNLINKED_TEXT, conflictLabel, formatBytes, plural, syncSummary, whenText } from "../lib/drive";
import type { DriveSyncResult } from "../lib/drive";
import type {
  DriveConflict, DriveDeletePlan, DriveDiscovered, DriveDocumentsSwitch, DriveSignIn, DriveStatus,
} from "../types/contract";
import { endDriveActivity, setDriveActivity, startDriveActivity, useDriveActivity } from "../lib/driveActivity";

// Spec 17 §14–§15, Spec 14 (Settings → App) — sync with the pilot's Google
// Drive: sign-in, the workspace's switch, conflicts, the aircraft's
// documents, and workspaces found in Drive. Rendered only where
// features.drive_sync is on (the caller gates on the capability).

const client = getEngineClient();

// The browser's last access token, for Sign out to revoke (Session D).
let browserToken: string | null = null;

const BUTTON: CSSProperties = { fontSize: 11, padding: "5px 10px", borderRadius: 6, background: "transparent", border: "1px solid var(--border)", color: "var(--text-secondary)", cursor: "pointer" };
const PRIMARY: CSSProperties = { ...BUTTON, background: "var(--brand)", border: "none", color: "var(--on-brand)", fontWeight: 600 };
const DANGER: CSSProperties = { ...BUTTON, color: "var(--severity-limit)", borderColor: "var(--severity-limit)" };
const NOTE: CSSProperties = { fontSize: 11, color: "var(--text-tertiary)", marginTop: 6 };
const ROW: CSSProperties = { display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginTop: 8 };
const SUB: CSSProperties = { fontSize: 11, fontWeight: 700, letterSpacing: 0.5, color: "var(--text-tertiary)", marginTop: 16, marginBottom: 6 };

function message(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function Conflicts({ items, busy, onReload }: { items: DriveConflict[]; busy: boolean; onReload: (path: string) => void }) {
  if (!items.length) return null;
  return (
    <div role="alert" style={{ marginTop: 10, padding: 10, borderRadius: 6, border: "1px solid var(--severity-warning)" }}>
      {items.map((c) => (
        <div key={c.path} style={{ fontSize: 12, marginBottom: 6 }}>
          <div><strong>{conflictLabel(c.path)}</strong> was changed on another computer while you changed it here.</div>
          <div style={NOTE}>Your copy is kept and Google Drive keeps theirs; neither is overwritten. Reloading takes Drive's copy — redo your change afterwards.</div>
          <button type="button" style={{ ...BUTTON, marginTop: 6 }} disabled={busy} onClick={() => onReload(c.path)}>
            Reload from Google Drive
          </button>
        </div>
      ))}
    </div>
  );
}

// A visible "working" strip: a turning ring, what is happening, and — once it
// takes a while — how long it has been going. Drive calls can take seconds.
// An indeterminate bar sweeping along the strip's foot, and a soft pulse of
// the strip itself; still for anyone who asked for reduced motion.
const WORKING_CSS = `
.drive-working { animation: drive-working-pulse 1.6s ease-in-out infinite; }
.drive-working-track { position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: var(--border-subtle); }
.drive-working-bar { position: absolute; top: 0; bottom: 0; width: 35%; border-radius: 2px; background: var(--brand-tint);
  animation: drive-working-sweep 1.2s ease-in-out infinite; }
@keyframes drive-working-sweep { 0% { left: -35%; } 100% { left: 100%; } }
@keyframes drive-working-pulse { 0%, 100% { box-shadow: 0 0 0 0 transparent; } 50% { box-shadow: 0 0 0 3px var(--brand-fill); } }
@media (prefers-reduced-motion: reduce) {
  .drive-working, .drive-working-bar { animation: none; }
  .drive-working-bar { left: 0; width: 100%; opacity: 0.5; }
}
`;

// Shown at least this long, so a quick sync is seen to happen, not flicker.
const MIN_WORKING_MS = 900;

function Working({ label, startedAt }: { label: string; startedAt: number }) {
  const since = () => Math.floor((Date.now() - startedAt) / 1000);
  const [secs, setSecs] = useState(since);
  useEffect(() => {
    const t = window.setInterval(() => setSecs(since()), 1000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [label, startedAt]);
  return (
    <div role="status" aria-live="polite" data-testid="drive-working" className="drive-working"
      style={{ position: "relative", overflow: "hidden", display: "flex", alignItems: "center", gap: 8, fontSize: 12, fontWeight: 600, color: "var(--text-primary)",
        padding: "8px 10px 10px", borderRadius: 6, background: "var(--brand-fill)", border: "1px solid var(--brand-tint)", marginBottom: 10 }}>
      <style>{WORKING_CSS}</style>
      <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
        <circle cx="7" cy="7" r="5.5" fill="none" stroke="var(--border)" strokeWidth="2" />
        <path d="M7 1.5 A5.5 5.5 0 0 1 12.5 7" fill="none" stroke="var(--brand-tint)" strokeWidth="2" strokeLinecap="round">
          <animateTransform attributeName="transform" type="rotate" from="0 7 7" to="360 7 7" dur="0.9s" repeatCount="indefinite" />
        </path>
      </svg>
      <span>{label}</span>
      {secs >= 3 && <span style={{ fontWeight: 400, color: "var(--text-tertiary)" }}>{secs} s</span>}
      <span className="drive-working-track" aria-hidden="true"><span className="drive-working-bar" /></span>
    </div>
  );
}

export function DrivePanel({ panelStyle, titleStyle }: { panelStyle: CSSProperties; titleStyle: CSSProperties }) {
  const caps = useCapabilities();
  const [status, setStatus] = useState<DriveStatus | null>(null);
  // Spec 14 v0.28: what Drive is doing lives outside this page, so leaving
  // Settings mid-sync and coming back still shows it.
  const { working, startedAt, note, error } = useDriveActivity();
  const setError = (e: string | null) => setDriveActivity({ error: e });
  const busy = working !== null;
  const [signIn, setSignIn] = useState<DriveSignIn | null>(null);
  const [plan, setPlan] = useState<DriveDeletePlan | null>(null);
  const [docs, setDocs] = useState<DriveDocumentsSwitch | null>(null);
  const [docsPlan, setDocsPlan] = useState<DriveDeletePlan | null>(null);
  const [found, setFound] = useState<DriveDiscovered[] | null>(null);
  const polling = useRef<number | null>(null);

  const refresh = useCallback(async () => {
    try {
      const st = await client.drive<DriveStatus>("drive_status");
      setStatus(st);
      setError(null);
      // The aircraft's documents sync only where documents are read (not the browser).
      if (st.aircraft && st.auth.backend !== "browser") setDocs(await client.drive<DriveDocumentsSwitch>("drive_aircraft_documents"));
      else setDocs(null);
    } catch (e) {
      setError(message(e));
    }
  }, []);

  useEffect(() => {
    void refresh();
    return () => {
      if (polling.current !== null) window.clearInterval(polling.current);
    };
  }, [refresh]);

  // Every Drive action goes through here: `label` says what is happening
  // while it runs, `done` what happened when it finishes.
  const run = async <T,>(label: string, what: () => Promise<T>, done?: string | ((r: T) => string)) => {
    const started = Date.now();
    const id = startDriveActivity(label);
    try {
      const r = await what();
      setDriveActivity({ note: done ? (typeof done === "string" ? done : done(r)) : null, error: null });
    } catch (e) {
      setError(message(e));
    } finally {
      await refresh();
      const left = MIN_WORKING_MS - (Date.now() - started);
      if (left > 0) await new Promise((r) => window.setTimeout(r, left));
      endDriveActivity(id);
    }
  };
  const syncDone = (r: { sync?: DriveSyncResult }) => syncSummary(r?.sync);

  const stopPolling = () => {
    if (polling.current !== null) window.clearInterval(polling.current);
    polling.current = null;
  };

  const startSignIn = async () => {
    setError(null);
    try {
      const got = await client.drive<DriveSignIn>("drive_sign_in");
      setSignIn(got);
      if (got.state !== "waiting") {
        await refresh();
        return;
      }
      stopPolling();
      polling.current = window.setInterval(async () => {
        try {
          const st = await client.drive<DriveSignIn>("drive_sign_in_status");
          setSignIn(st);
          if (st.state !== "waiting") {
            stopPolling();
            await refresh();
          }
        } catch (e) {
          stopPolling();
          setError(message(e));
        }
      }, 1000);
    } catch (e) {
      setError(message(e));
    }
  };

  // Session D: the browser signs in itself — Google's popup, from this click —
  // and hands the hour-long token to the engine worker.
  const browserSignIn = () => void run("Signing in with Google…", async () => {
    const tok = await requestGoogleToken();
    browserToken = tok.access_token;
    await client.drive("drive_browser_token", { configured: true, access_token: tok.access_token, expires_in: tok.expires_in });
  }, "Signed in. This browser now syncs with Google Drive.");

  const browserSignOut = () => void run("Signing out…", async () => {
    await revokeGoogleToken(browserToken);
    browserToken = null;
    await client.drive("drive_browser_token", { forget: true });
  }, "Signed out in this browser.");

  const auth = status?.auth;
  const inBrowser = Boolean(caps?.features.drive_browser_sign_in);
  const ws = status?.workspace ?? null;
  const ac = status?.aircraft ?? null;

  return (
    <div style={panelStyle} data-testid="drive-panel">
      <div style={{ ...titleStyle, marginBottom: 4 }}>Google Drive</div>
      <div style={{ fontSize: 11, color: "var(--text-tertiary)", marginBottom: 12 }}>
        Keep a workspace in step between your computers through your own Google Drive. Sync is off until you turn it on for a workspace; your logs stay where they are, and Drive gets one copy of each.
      </div>

      {error && <div role="alert" style={{ fontSize: 12, color: "var(--severity-limit)", marginBottom: 8 }}>{error}</div>}
      {working && <Working label={working} startedAt={startedAt ?? Date.now()} />}
      {!working && note && <div role="status" style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 8 }}>✓ {note}</div>}

      {!status && !error && <div style={NOTE}>Checking…</div>}

      {auth && !auth.configured && (
        <div style={{ fontSize: 12 }}>
          {inBrowser
            ? "Google Drive isn't set up for this site."
            : <>Google Drive isn't set up on this computer: no Google sign-in client was found. {auth.error ?? ""}</>}
        </div>
      )}

      {auth && auth.configured && !auth.signed_in && inBrowser && (
        <div>
          <div style={{ fontSize: 12 }}>
            {auth.expired
              ? "Your Google sign-in in this browser has expired — it lasts about an hour. Sign in again to keep syncing; nothing was lost, changes wait here until then."
              : "Not signed in to Google Drive in this browser."}
          </div>
          <div style={ROW}>
            <button type="button" style={PRIMARY} disabled={busy} onClick={browserSignIn}>
              {auth.expired ? "Sign in again" : "Sign in with Google"}
            </button>
          </div>
          <div style={NOTE}>A Google window opens. EIS asks only for the files it creates in your Drive; it can't see anything else there. Your other computers' synced workspaces are found under Workspaces in your Google Drive.</div>
        </div>
      )}

      {auth && auth.configured && !auth.signed_in && !inBrowser && (
        <div>
          <div style={{ fontSize: 12 }}>Not signed in to Google Drive on this computer.</div>
          {signIn?.state === "waiting" ? (
            <div style={NOTE}>
              Finish signing in in your browser.{" "}
              {signIn.url && <a href={signIn.url} target="_blank" rel="noreferrer">Open Google's sign-in page</a>}{" "}
              <button type="button" style={BUTTON} onClick={() => { stopPolling(); setSignIn(null); }}>Cancel</button>
            </div>
          ) : (
            <div style={ROW}>
              <button type="button" style={PRIMARY} onClick={() => void startSignIn()}>Sign in with Google</button>
            </div>
          )}
          {signIn?.state === "failed" && <div role="alert" style={{ ...NOTE, color: "var(--severity-limit)" }}>{signIn.error}</div>}
          <div style={NOTE}>EIS asks only for the files it creates in your Drive; it can't see anything else there.</div>
        </div>
      )}

      {auth && auth.signed_in && (
        <div style={ROW}>
          <span style={{ fontSize: 12 }}>
            Signed in{auth.account ? <> as <strong>{auth.account}</strong></> : null}.
            {auth.backend === "fixture" && " (a test folder standing in for Google Drive)"}
          </span>
          {auth.backend === "google" && (
            <button type="button" style={BUTTON} disabled={busy} onClick={() => void run("Signing out…", () => client.drive("drive_sign_out"), "Signed out on this computer.")}>
              Sign out
            </button>
          )}
          {auth.backend === "browser" && (
            <button type="button" style={BUTTON} disabled={busy} onClick={browserSignOut}>Sign out</button>
          )}
        </div>
      )}

      {auth?.signed_in && ws && (
        <>
          <div style={SUB}>THIS WORKSPACE</div>
          <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 8 }}>
            <input
              type="checkbox"
              checked={ws.linked}
              disabled={busy}
              onChange={(e) => {
                const on = e.target.checked;
                void run(
                  on ? "Turning sync on — sending this workspace to Google Drive…" : "Turning sync off…",
                  () => client.drive<{ sync?: DriveSyncResult }>(on ? "drive_link_workspace" : "drive_unlink_workspace"),
                  on ? (r) => `Sync is on. ${syncSummary(r?.sync)}` : "Sync is off. The copy in Google Drive is still there.",
                );
              }}
            />
            Sync this workspace with Google Drive
          </label>
          {ws.linked ? (
            <>
              <div style={NOTE}>
                Last synced {whenText(ws.last_push_at ?? ws.last_pull_at)}.
                {ws.pending_changes.length > 0 && ` ${plural(ws.pending_changes.length, "change")} not in Drive yet.`}
              </div>
              {ws.last_error && <div style={{ ...NOTE, color: "var(--severity-limit)" }}>Last attempt failed: {ws.last_error.message}</div>}
              <div style={ROW}>
                <button type="button" style={BUTTON} disabled={busy} onClick={() => void run("Syncing with Google Drive…", () => client.drive<{ sync?: DriveSyncResult }>("drive_sync_workspace"), syncDone)}>
                  {working === "Syncing with Google Drive…" ? "Syncing…" : "Sync now"}
                </button>
              </div>
            </>
          ) : (
            ws.unlinked && <div style={NOTE}>{UNLINKED_TEXT[ws.unlinked.reason]}</div>
          )}
          <Conflicts
            items={[...ws.conflicts, ...(ac?.conflicts ?? []), ...(ac?.documents.conflicts ?? [])]}
            busy={busy}
            onReload={(path) => void run("Reloading from Google Drive…", () => client.drive("drive_sync_workspace", { take_drive: [path] }), "Reloaded from Google Drive.")}
          />
          {plan ? (
            <div role="dialog" aria-label="Delete from Google Drive" style={{ marginTop: 10, fontSize: 12 }}>
              {plan.in_drive ? (
                <>
                  <div>
                    Move this workspace's copy in Google Drive to Drive's trash: {plural(plan.documents, "document")} and {plural(plan.logs_to_trash ?? 0, "log")} no other synced workspace uses
                    {(plan.logs_kept_shared ?? 0) > 0 && ` (${plural(plan.logs_kept_shared ?? 0, "shared log")} stay)`}.
                  </div>
                  <div style={NOTE}>Other computers that sync this workspace stop syncing it and keep their own copy. Nothing on this computer is deleted. Drive keeps trashed files for 30 days.</div>
                  <div style={ROW}>
                    <button type="button" style={DANGER} disabled={busy} onClick={() => void run("Moving this workspace's copy to Drive's trash…", async () => { await client.drive("drive_delete_workspace", { confirm: true }); setPlan(null); }, "Deleted from Google Drive. Sync is off here.")}>
                      Delete from Google Drive
                    </button>
                    <button type="button" style={BUTTON} onClick={() => setPlan(null)}>Cancel</button>
                  </div>
                </>
              ) : (
                <div>This workspace has no copy in Google Drive. <button type="button" style={BUTTON} onClick={() => setPlan(null)}>OK</button></div>
              )}
            </div>
          ) : (
            <div style={ROW}>
              <button type="button" style={BUTTON} disabled={busy} onClick={() => void run("Checking what is in Google Drive…", async () => setPlan(await client.drive<DriveDeletePlan>("drive_delete_workspace")))}>
                Delete from Google Drive…
              </button>
            </div>
          )}
        </>
      )}

      {auth?.signed_in && ac && docs && (
        <>
          <div style={SUB}>THIS AIRCRAFT</div>
          <div style={NOTE}>The aircraft's details and notes travel with its synced workspaces.</div>
          <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 8, marginTop: 8 }}>
            <input
              type="checkbox"
              checked={docs.enabled}
              disabled={busy}
              onChange={(e) => { const on = e.target.checked; void run(on ? "Turning document sync on — sending this computer's documents to Google Drive…" : "Turning document sync off…", () => client.drive("drive_aircraft_documents", { enabled: on }), on ? "Document sync is on." : "Document sync is off."); }}
            />
            Also sync this aircraft's documents
          </label>
          {!docs.enabled ? (
            <div style={NOTE}>
              From this computer: {plural(docs.preview.documents, "document")}, {formatBytes(docs.preview.bytes)}
              {docs.preview.folders.length === 0 && " (no documents folders set — Settings → Aircraft)"}. Other computers fetch a document the first time it's opened. EIS never changes the folders you chose.
            </div>
          ) : (
            <>
              <div style={NOTE}>
                {plural(docs.in_drive, "document")} in Google Drive, {docs.fetched} on this computer.
                {docs.pending_changes.length > 0 && ` ${plural(docs.pending_changes.length, "change")} not in Drive yet.`}
              </div>
              {docsPlan ? (
                <div role="dialog" aria-label="Delete documents from Google Drive" style={{ marginTop: 8, fontSize: 12 }}>
                  <div>Move this aircraft's {plural(docsPlan.documents, "document")} in Google Drive to Drive's trash and turn document sync off on every computer.</div>
                  <div style={NOTE}>Nothing on any computer is deleted; what other computers already fetched stays readable there.</div>
                  <div style={ROW}>
                    <button type="button" style={DANGER} disabled={busy} onClick={() => void run("Moving the documents to Drive's trash…", async () => { await client.drive("drive_delete_aircraft_documents", { confirm: true }); setDocsPlan(null); }, "The documents were deleted from Google Drive.")}>
                      Delete documents from Google Drive
                    </button>
                    <button type="button" style={BUTTON} onClick={() => setDocsPlan(null)}>Cancel</button>
                  </div>
                </div>
              ) : (
                <div style={ROW}>
                  <button type="button" style={BUTTON} disabled={busy} onClick={() => void run("Checking what is in Google Drive…", async () => setDocsPlan(await client.drive<DriveDeletePlan>("drive_delete_aircraft_documents")))}>
                    Delete documents from Google Drive…
                  </button>
                </div>
              )}
            </>
          )}
        </>
      )}

      {auth?.signed_in && (
        <>
          <div style={SUB}>WORKSPACES IN YOUR GOOGLE DRIVE</div>
          <div style={NOTE}>Workspaces synced from your other computers. Ones not on this computer are added with their flights and analyses; a log is fetched only when you open its flight.</div>
          <div style={ROW}>
            <button type="button" style={BUTTON} disabled={busy} onClick={() => void run("Looking for workspaces in Google Drive…", async () => setFound((await client.drive<{ workspaces: DriveDiscovered[] }>("drive_discover_workspaces")).workspaces))}>
              Find workspaces in Google Drive
            </button>
          </div>
          {found && (
            found.length === 0 ? (
              <div style={NOTE}>No synced workspaces in this Google Drive yet.</div>
            ) : (
              <ul style={{ fontSize: 12, paddingLeft: 18, marginTop: 8 }}>
                {found.map((w) => (
                  <li key={w.workspace_id}>
                    <strong>{w.name}</strong> — {plural(w.flight_count, "flight")} · {DISCOVERED_TEXT[w.status]}{w.reason ? ` (${w.reason})` : ""}
                  </li>
                ))}
              </ul>
            )
          )}
        </>
      )}
    </div>
  );
}
