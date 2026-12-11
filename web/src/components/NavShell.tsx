import { type ReactNode, useEffect, useState } from "react";
import { Link, NavLink } from "react-router-dom";
import { getEngineClient } from "../lib/engineClient";
import { appSettings as fixtureAppSettings, workspaceRegistry as fixtureWorkspaceRegistry } from "../lib/fixtures";
import type { WorkspaceRegistryEntry } from "../types/contract";
import { useFilterAttention } from "../lib/filterAttention";
import { useShiftHistoryAttention } from "../lib/shiftHistoryAttention";
import { ImportWorkspaceDialog } from "./ImportWorkspaceDialog";
import { NewWorkspaceDialog } from "./NewWorkspace";
import { setTheme, useTheme } from "../lib/theme";
import { useDriveActivity } from "../lib/driveActivity";
import { RUNTIME_LABEL, RUNTIME_TEXT, runtimeOf, useCapabilities } from "../lib/capabilities";
import { dismissMovedNote, takeMovedNote } from "../lib/moveWorkspace";

const client = getEngineClient();

// Spec 15 §6: the docs site, confirmed permanent. One constant — there is
// no redirect layer to absorb a move.
export const DOCS_URL = "https://alchemygeek.github.io/Rotax9iSEIS/";
// Spec 15 §10: bug reports and feature requests.
export const FEEDBACK_URL = "https://feedback.slingology.synology.me/";

const ICON_BUTTON: React.CSSProperties = {
  width: 32, height: 32, borderRadius: 8, background: "var(--panel)", border: "1px solid var(--border)",
  color: "var(--text-secondary)", display: "flex", alignItems: "center", justifyContent: "center",
};

// Spec 15 §6: dark ⇄ light. The icon shows where a click goes: a sun in
// the dark theme, a moon in the light one.
function ThemeToggle() {
  const theme = useTheme();
  const next = theme === "dark" ? "light" : "dark";
  const label = next === "light" ? "Switch to the light theme" : "Switch to the dark theme";
  return (
    <button type="button" onClick={() => void setTheme(next)} title={label} aria-label={label} data-testid="theme-toggle"
      style={{ ...ICON_BUTTON, cursor: "pointer", padding: 0 }}>
      {theme === "dark" ? (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
        </svg>
      ) : (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 12.79A9 9 0 1111.21 3 7 7 0 0021 12.79z" />
        </svg>
      )}
    </button>
  );
}

const NAV_LINK_STYLE = ({ isActive }: { isActive: boolean }) => ({
  padding: "6px 14px",
  borderRadius: 8,
  fontSize: 13,
  fontWeight: isActive ? 600 : 500,
  color: isActive ? "var(--brand-tint)" : "var(--text-secondary)",
  background: isActive ? "var(--brand-fill)" : "transparent",
  textDecoration: "none",
});

// Active workspace's name, a dropdown to the others, and "+ New workspace"
// (Spec 03 §4) — permanent in the nav because switching workspaces is
// something a pilot managing more than one aircraft does routinely, not
// configuration set once. Live-first with a fixture fallback, same
// convention as FlightView/Trends/Settings: a genuinely empty registry
// (server reachable, zero workspaces created yet) is real data and shown
// as-is, not covered up with the fixture — only an actual connection
// failure falls back to it.
function WorkspaceSwitcher() {
  const [open, setOpen] = useState(false);
  const [workspaces, setWorkspaces] = useState<WorkspaceRegistryEntry[]>(fixtureWorkspaceRegistry.workspaces);
  const [activeId, setActiveId] = useState<string | null>(fixtureAppSettings.last_active_workspace_id);
  const [usingFixture, setUsingFixture] = useState(true);
  const [busy, setBusy] = useState(false);
  // Spec 03 v0.19 §5.8: Import workspace… from the switcher too.
  const [importing, setImporting] = useState(false);
  const [creating, setCreating] = useState(false);
  // Until the server answers, show no workspace at all — not the sample
  // registry's name, nor "+ New workspace" for someone who has some.
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [active, list] = await Promise.all([client.getActiveWorkspace(), client.listWorkspaces()]);
        if (cancelled) return;
        setWorkspaces(list);
        setActiveId(active.active && active.manifest ? active.manifest.id : null);
        setUsingFixture(false);
      } catch {
        if (!cancelled) {
          setWorkspaces(fixtureWorkspaceRegistry.workspaces);
          setActiveId(fixtureAppSettings.last_active_workspace_id);
          setUsingFixture(true);
        }
      } finally {
        if (!cancelled) setLoaded(true);
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, []);

  const active = workspaces.find((w) => w.id === activeId) ?? workspaces[0] ?? null;
  const others = workspaces.filter((w) => w.id !== active?.id);

  // A full reload after switching/creating is a deliberately blunt
  // guarantee: every already-mounted view (Flights, Trends, Settings...)
  // refetches under the new active workspace, with no cross-component
  // state store to keep in sync — there isn't one today, and building
  // one just for this would be a much bigger change than this pass.
  async function handleSwitch(id: string) {
    if (usingFixture || id === active?.id) return;
    setBusy(true);
    try {
      await client.switchWorkspace(id);
      window.location.hash = "#/flights";
      window.location.reload();
    } catch {
      setBusy(false);
    }
  }

  if (!loaded) {
    return <div data-testid="workspace-switcher-loading" style={{ minWidth: 120, height: 28 }} />;
  }

  if (!active) {
    // Real, empty registry: the first-workspace page (Flights) holds the
    // three ways to start one (Spec 16 D18).
    return (
      <button
        onClick={() => { window.location.hash = "#/flights"; }}
        data-testid="new-workspace-open"
        style={{
          padding: "6px 12px", borderRadius: 8, background: "var(--panel-control)",
          border: "1px dashed var(--border)", color: "var(--text-secondary)", fontSize: 12, cursor: "pointer",
        }}
      >
        + New workspace
      </button>
    );
  }

  return (
    <div style={{ position: "relative" }}>
      <button
        onClick={() => setOpen((o) => !o)}
        style={{
          display: "flex", alignItems: "center", gap: 6, padding: "6px 12px", borderRadius: 8,
          background: "var(--panel-control)", border: "1px solid var(--border)", color: "var(--text-primary)",
          fontSize: 12, fontWeight: 600, cursor: "pointer", maxWidth: 220,
        }}
      >
        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{active.name}</span>
        <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" style={{ flexShrink: 0 }}>
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>
      {open && (
        <>
          <div onClick={() => setOpen(false)} style={{ position: "fixed", inset: 0, zIndex: 10 }} />
          <div
            style={{
              position: "absolute", top: "calc(100% + 6px)", left: 0, minWidth: 260, zIndex: 11,
              background: "var(--panel)", border: "1px solid var(--border)", borderRadius: 10,
              padding: 6, boxShadow: "0 8px 24px rgba(0,0,0,0.4)",
            }}
          >
            <div style={{ padding: "8px 10px", fontSize: 12, fontWeight: 600, color: "var(--ok)" }}>
              {active.name}
              <div className="mono" style={{ fontSize: 10, color: "var(--text-tertiary)", fontWeight: 400 }}>
                {active.flight_count} flights &middot; {active.log_folder_count} log folder{active.log_folder_count === 1 ? "" : "s"} &middot; active
              </div>
            </div>
            {others.map((w) => (
              <div
                key={w.id}
                onClick={() => handleSwitch(w.id)}
                style={{
                  padding: "8px 10px", fontSize: 12, color: "var(--text-secondary)",
                  cursor: usingFixture ? "default" : "pointer", borderRadius: 6, opacity: busy ? 0.5 : 1,
                }}
                onMouseEnter={(e) => !usingFixture && (e.currentTarget.style.background = "var(--panel-control)")}
                onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
                title={usingFixture ? "no local server reachable — start `slingology-eis serve` to switch workspaces" : "switch to this workspace"}
              >
                {w.name}
                <div className="mono" style={{ fontSize: 10, color: "var(--text-tertiary)" }}>{w.flight_count} flights</div>
              </div>
            ))}
            <div style={{ borderTop: "1px solid var(--border)", marginTop: 4, paddingTop: 4 }}>
              <div
                onClick={() => { if (!usingFixture) { setOpen(false); setCreating(true); } }}
                data-testid="new-workspace-open"
                style={{ padding: "8px 10px", fontSize: 12, color: usingFixture ? "var(--text-tertiary)" : "var(--link)", cursor: usingFixture ? "default" : "pointer" }}
                title={usingFixture ? "no local server reachable" : undefined}
              >
                + New workspace
              </div>
              <div
                onClick={() => { if (!usingFixture) { setOpen(false); setImporting(true); } }}
                style={{ padding: "8px 10px", fontSize: 12, color: usingFixture ? "var(--text-tertiary)" : "var(--text-secondary)", cursor: usingFixture ? "default" : "pointer" }}
              >
                Import workspace…
              </div>
            </div>
          </div>
        </>
      )}
      {creating && <NewWorkspaceDialog onClose={() => setCreating(false)} onImport={() => { setCreating(false); setImporting(true); }} />}
      {importing && <ImportWorkspaceDialog onClose={() => setImporting(false)} />}
    </div>
  );
}

export function NavShell({ right, children }: { right?: ReactNode; children: ReactNode }) {
  const filterAttention = useFilterAttention();
  const shiftHistoryAttention = useShiftHistoryAttention();
  // Spec 06 §12 / Spec 03 §4: Research is shown when the host offers it
  // (features.research), hidden on an older host — a feature gate, never a
  // host-kind check.
  const caps = useCapabilities();
  const drive = useDriveActivity();
  const research = caps?.features.research === true;
  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        background: "var(--bg)",
        overflow: "hidden",
      }}
    >
      <div
        style={{
          height: 56,
          flexShrink: 0,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "0 24px",
          borderBottom: "1px solid var(--border)",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 20 }}>
          {/* Spec 15 §1: the family mark and lockup — SLINGOLOGY carries the
              weight, the app name sits smaller underneath. */}
          <span data-testid="brand-lockup" style={{ display: "flex", alignItems: "center", gap: 9 }}>
            {/* A light ring lifts the mark's slate circle off the dark bar; the
                artwork itself is the family's, unchanged (§1). */}
            {/* §8: about 70% of the 56 px bar, on a thin ring that separates it from the bar. */}
            <img src="eis-mark.png" alt="" width={40} height={40}
              style={{ display: "block", borderRadius: "50%", background: "var(--mark-ring)", padding: 1.5 }} />
            <span style={{ display: "flex", flexDirection: "column", lineHeight: 1 }}>
              <span style={{ fontWeight: 700, fontSize: 14, letterSpacing: 1.2 }}>SLINGOLOGY</span>
              <span style={{ fontWeight: 600, fontSize: 10, letterSpacing: 2.4, color: "var(--text-secondary)", marginTop: 3 }}>EIS</span>
            </span>
          </span>
          {/* Spec 14 v0.27: which app this is, on every page. */}
          {caps && (
            <span data-testid="runtime-badge" title={`Runs ${RUNTIME_TEXT[runtimeOf(caps)]}`}
              style={{ fontSize: 10, fontWeight: 600, letterSpacing: 0.4, padding: "2px 7px", borderRadius: 9,
                border: "1px solid var(--border)", color: "var(--text-secondary)", whiteSpace: "nowrap" }}>
              {RUNTIME_LABEL[runtimeOf(caps)]}
            </span>
          )}
          {/* Spec 14 v0.28: a Drive sync is seen from every page, not only Settings. */}
          {drive.working && (
            <Link to="/settings?tab=app" data-testid="drive-activity" title={drive.working}
              style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 11, fontWeight: 600, padding: "2px 8px",
                borderRadius: 9, background: "var(--brand-fill)", border: "1px solid var(--brand-tint)", color: "var(--text-primary)",
                textDecoration: "none", whiteSpace: "nowrap" }}>
              <svg width="11" height="11" viewBox="0 0 14 14" aria-hidden="true">
                <circle cx="7" cy="7" r="5.5" fill="none" stroke="var(--border)" strokeWidth="2" />
                <path d="M7 1.5 A5.5 5.5 0 0 1 12.5 7" fill="none" stroke="var(--brand-tint)" strokeWidth="2" strokeLinecap="round">
                  <animateTransform attributeName="transform" type="rotate" from="0 7 7" to="360 7 7" dur="0.9s" repeatCount="indefinite" />
                </path>
              </svg>
              Google Drive…
            </Link>
          )}
          <WorkspaceSwitcher />
          <nav style={{ display: "flex", gap: 4 }}>
            <NavLink to="/flights" end style={NAV_LINK_STYLE}>
              Flights
            </NavLink>
            {/* Spec 03 v0.42 §4: Events, between Flights and Trends, on every host. */}
            <NavLink to="/events" style={NAV_LINK_STYLE} data-testid="nav-events">
              Events
            </NavLink>
            <NavLink to="/trends" style={NAV_LINK_STYLE}>
              Trends
              {shiftHistoryAttention > 0 && (
                <span
                  title={`${shiftHistoryAttention} open change${shiftHistoryAttention === 1 ? "" : "s"}`}
                  style={{ marginLeft: 6, minWidth: 16, height: 16, borderRadius: 8, padding: "0 4px", background: "var(--text-tertiary)", color: "var(--bg)", fontSize: 10, fontWeight: 700, display: "inline-flex", alignItems: "center", justifyContent: "center" }}
                >
                  {shiftHistoryAttention}
                </span>
              )}
            </NavLink>
            {research && (
              <NavLink to="/research" style={NAV_LINK_STYLE} data-testid="nav-research">
                Research
              </NavLink>
            )}
            <NavLink to="/journal" style={NAV_LINK_STYLE}>
              Journal
              {filterAttention > 0 && (
                <span
                  title={`${filterAttention} limit filter${filterAttention === 1 ? "" : "s"} breached or drifting`}
                  style={{ marginLeft: 6, minWidth: 16, height: 16, borderRadius: 8, padding: "0 4px", background: "var(--severity-warning)", color: "var(--bg)", fontSize: 10, fontWeight: 700, display: "inline-flex", alignItems: "center", justifyContent: "center" }}
                >
                  {filterAttention}
                </span>
              )}
            </NavLink>
          </nav>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {right}
          {/* Spec 15 §6, §10: Feedback and Docs leave the app, so plain links in
              a new tab, in the muted icon color — never the brand's "active" color. */}
          <a
            href={FEEDBACK_URL}
            target="_blank"
            rel="noopener noreferrer"
            title="Report a bug or request a feature (opens in a new tab)"
            aria-label="Report a bug or request a feature (opens in a new tab)"
            data-testid="nav-feedback"
            style={{ ...ICON_BUTTON, textDecoration: "none" }}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z" />
            </svg>
          </a>
          <a
            href={DOCS_URL}
            target="_blank"
            rel="noopener noreferrer"
            title="Documentation (opens in a new tab)"
            aria-label="Documentation (opens in a new tab)"
            style={{ ...ICON_BUTTON, textDecoration: "none" }}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M2 4h6a4 4 0 014 4v13a3 3 0 00-3-3H2z" />
              <path d="M22 4h-6a4 4 0 00-4 4v13a3 3 0 013-3h7z" />
            </svg>
          </a>
          {/* §6: Feedback and Docs leave the app; the theme and Settings act on it. */}
          <span aria-hidden="true" style={{ width: 1, height: 22, background: "var(--border)", margin: "0 4px" }} />
          <ThemeToggle />
          <NavLink
            to="/settings"
            title="Settings"
            aria-label="Settings"
            style={({ isActive }) => ({
              ...ICON_BUTTON,
              background: isActive ? "var(--brand-fill)" : "var(--panel)",
              color: isActive ? "var(--brand-tint)" : "var(--text-secondary)",
              textDecoration: "none",
            })}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="12" cy="12" r="3" />
              <path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 11-2.83 2.83l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 11-2.83-2.83l.06-.06a1.65 1.65 0 00.33-1.82 1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 112.83-2.83l.06.06a1.65 1.65 0 001.82.33H9a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 112.83 2.83l-.06.06a1.65 1.65 0 00-.33 1.82V9a1.65 1.65 0 001.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z" />
            </svg>
          </NavLink>
        </div>
      </div>
      <MovedNote />
      <div style={{ flexGrow: 1, minHeight: 0, display: "flex" }}>{children}</div>
    </div>
  );
}

// Spec 16 D17: the local pages just after Move my workspace — one line,
// until dismissed (this tab only).
function MovedNote() {
  const [moved, setMoved] = useState<string | null>(() => takeMovedNote());
  if (!moved) return null;
  return (
    <div data-testid="moved-note" style={{ display: "flex", alignItems: "center", gap: 10, padding: "8px 28px", fontSize: 12,
      background: "var(--brand-fill)", borderBottom: "1px solid var(--border)", color: "var(--text-primary)" }}>
      <span style={{ flexGrow: 1 }}>
        Your workspace is here now, moved from the website. Link your log folder on <a href="#/flights">Flights</a> and Sync to see its flights.
      </span>
      <button type="button" onClick={() => { dismissMovedNote(); setMoved(null); }} aria-label="Dismiss"
        style={{ background: "none", border: "none", color: "var(--text-secondary)", cursor: "pointer", fontSize: 14 }}>×</button>
    </div>
  );
}
