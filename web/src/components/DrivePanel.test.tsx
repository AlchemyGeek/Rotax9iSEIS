import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { DrivePanel } from "./DrivePanel";
import { resetCapabilities } from "../lib/capabilities";
import { driveActivity, resetDriveActivity } from "../lib/driveActivity";
import type { DriveAuth, DriveDocumentsSwitch, DriveStatus, DriveWorkspaceStatus } from "../types/contract";

// Spec 17 §14–§15, Spec 14 Settings → App — the Google Drive panel's states.

const AUTH_IN: DriveAuth = { backend: "google", configured: true, signed_in: true, account: "pilot@example.invalid" };
const WS: DriveWorkspaceStatus = {
  workspace_id: "ws_1", linked: true, last_pull_at: "2026-12-10T10:00:00+00:00", last_push_at: "2026-12-10T10:05:00+00:00",
  last_error: null, conflicts: [], pending_changes: [], unlinked: null,
};
const DOCS: DriveDocumentsSwitch = {
  aircraft_id: "ac_1", enabled: false, in_drive: 0, fetched: 0, conflicts: [], pending_changes: [],
  preview: { documents: 3, bytes: 3 * 1024 * 1024, folders: ["/Users/pilot/Manuals"] },
};

const state = {
  status: null as DriveStatus | null,
  docs: DOCS,
  calls: [] as { op: string; params: Record<string, unknown> }[],
  signIn: [] as string[],
  hold: null as Promise<void> | null,
  browser: false,
};

const google = { requested: 0, revoked: [] as (string | null)[] };
vi.mock("../lib/googleSignIn", () => ({
  requestGoogleToken: async () => { google.requested += 1; return { access_token: "tok-1", expires_in: 3599 }; },
  revokeGoogleToken: async (t: string | null) => { google.revoked.push(t); },
}));

vi.mock("../lib/engineClient", () => ({
  getEngineClient: () => ({
    getCapabilities: async () => ({ host: state.browser ? "browser" : "server", engine_version: "x", host_version: "x",
      features: { drive_sync: true, drive_browser_sign_in: state.browser, documents: !state.browser } }),
    drive: async (op: string, params: Record<string, unknown> = {}) => {
      state.calls.push({ op, params });
      switch (op) {
        case "drive_status":
          return state.status;
        case "drive_aircraft_documents":
          return state.docs;
        case "drive_sign_in":
          return { state: state.signIn.shift() ?? "waiting", url: "https://accounts.google.com/o/oauth2/v2/auth?x", auth: null };
        case "drive_sign_in_status":
          return { state: state.signIn.shift() ?? "done", auth: AUTH_IN };
        case "drive_delete_workspace":
          return params.confirm ? { deleted: true, in_drive: true, documents: 9, logs_to_trash: 2, logs_kept_shared: 1 }
            : { deleted: false, in_drive: true, documents: 9, logs_to_trash: 2, logs_kept_shared: 1 };
        case "drive_browser_token":
          if (params.forget) state.status = { ...state.status!, auth: { backend: "browser", configured: true, signed_in: false } };
          else state.status = { ...state.status!, auth: { backend: "browser", configured: true, signed_in: true, account: "pilot@example.invalid" } };
          return { auth: state.status!.auth };
        case "drive_sync_workspace":
          if (state.hold) await state.hold;
          return { sync: { pull: { pulled: ["filters.json"], flights_added: ["f1"] }, push: { pushed: ["journal.json"], logs_uploaded: 1 }, conflicts: [] } };
        default:
          return {};
      }
    },
  }),
}));

const PANEL = {};

function ops() {
  return state.calls.map((c) => c.op).filter((o) => o !== "drive_status" && o !== "drive_aircraft_documents");
}

describe("DrivePanel", () => {
  beforeEach(() => {
    state.status = { auth: AUTH_IN, workspace: { ...WS }, aircraft: null };
    state.docs = { ...DOCS };
    state.calls = [];
    state.signIn = [];
    state.hold = null;
    state.browser = false;
    google.requested = 0;
    google.revoked = [];
    resetCapabilities();
    resetDriveActivity();
  });

  it("says plainly when no Google client is configured", async () => {
    state.status = { auth: { backend: "google", configured: false, signed_in: false }, workspace: null, aircraft: null };
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    expect(await screen.findByText(/isn't set up on this computer/)).toBeTruthy();
    expect(screen.queryByText("Sign in with Google")).toBeNull();
  });

  it("signs in from the page and polls until the browser is done", async () => {
    state.status = { auth: { backend: "google", configured: true, signed_in: false }, workspace: null, aircraft: null };
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    fireEvent.click(await screen.findByText("Sign in with Google"));
    expect(await screen.findByText(/Finish signing in in your browser/)).toBeTruthy();
    state.status = { auth: AUTH_IN, workspace: { ...WS }, aircraft: null };
    expect(await screen.findByText(/pilot@example.invalid/, {}, { timeout: 3000 })).toBeTruthy();
    expect(ops()).toEqual(["drive_sign_in", "drive_sign_in_status"]);
  });

  it("shows a synced workspace with pending changes, and Sync now", async () => {
    state.status!.workspace = { ...WS, pending_changes: ["filters.json", "journal.json"] };
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    expect(await screen.findByText(/2 changes not in Drive yet/)).toBeTruthy();
    expect((screen.getByLabelText("Sync this workspace with Google Drive") as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByText("Sync now"));
    await waitFor(() => expect(ops()).toEqual(["drive_sync_workspace"]));
  });

  it.each([
    ["pilot", /still there; turning sync on again/],
    ["access_revoked", /no longer accepted this computer's sign-in/],
    ["deleted_in_drive", /copy was deleted from Google Drive\. Nothing/],
    ["deleted_from_here", /makes a fresh copy/],
  ] as const)("says why sync is off (%s)", async (reason, text) => {
    state.status!.workspace = { ...WS, linked: false, unlinked: { reason, at: "2026-12-10T10:00:00+00:00" } };
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    expect(await screen.findByText(text)).toBeTruthy();
  });

  it("turning sync on links the workspace", async () => {
    state.status!.workspace = { ...WS, linked: false };
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    fireEvent.click(await screen.findByLabelText("Sync this workspace with Google Drive"));
    await waitFor(() => expect(ops()).toEqual(["drive_link_workspace"]));
  });

  it("a conflict names the thing and reloads Drive's copy", async () => {
    state.status!.workspace = { ...WS, conflicts: [{ path: "filters.json", drive_version: 4 }] };
    state.status!.aircraft = { aircraft_id: "ac_1", conflicts: [{ path: "aircraft/notes.md" }], pending_changes: [],
      documents: { enabled: false, in_drive: 0, fetched: 0, conflicts: [], pending_changes: [] } };
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    expect(await screen.findByText("The aircraft's notes")).toBeTruthy();
    const reload = screen.getAllByText("Reload from Google Drive");
    expect(reload).toHaveLength(2);
    fireEvent.click(reload[1]);
    await waitFor(() => expect(state.calls.find((c) => c.op === "drive_sync_workspace")?.params).toEqual({ take_drive: ["aircraft/notes.md"] }));
  });

  it("delete from Drive shows what would go before anything is deleted", async () => {
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    fireEvent.click(await screen.findByText("Delete from Google Drive…"));
    expect(await screen.findByText(/9 documents and 2 logs no other synced workspace uses/)).toBeTruthy();
    expect(screen.getByText(/keep their own copy\. Nothing on this computer is deleted/)).toBeTruthy();
    expect(state.calls.filter((c) => c.op === "drive_delete_workspace").map((c) => c.params)).toEqual([{}]);
    await waitFor(() => expect((screen.getByText("Delete from Google Drive") as HTMLButtonElement).disabled).toBe(false), { timeout: 3000 });
    fireEvent.click(screen.getByText("Delete from Google Drive"));
    await waitFor(() => expect(state.calls.filter((c) => c.op === "drive_delete_workspace").map((c) => c.params)).toEqual([{}, { confirm: true }]));
  });

  it("the documents switch shows what this computer would upload first", async () => {
    state.status!.aircraft = { aircraft_id: "ac_1", conflicts: [], pending_changes: [],
      documents: { enabled: false, in_drive: 0, fetched: 0, conflicts: [], pending_changes: [] } };
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    expect(await screen.findByText(/3 documents, 3\.0 MB/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Also sync this aircraft's documents"));
    await waitFor(() => expect(state.calls.some((c) => c.op === "drive_aircraft_documents" && c.params.enabled === true)).toBe(true));
  });

  it("shows that a sync is running, then what it did", async () => {
    let release!: () => void;
    state.hold = new Promise<void>((r) => { release = r; });
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    fireEvent.click(await screen.findByText("Sync now"));
    expect((await screen.findByTestId("drive-working")).textContent).toContain("Syncing with Google Drive…");
    expect(screen.getByText("Syncing…")).toBeTruthy();
    release();
    expect(await screen.findByText(/sent 1 change and 1 log, received 1 change, 1 flight added from another computer/)).toBeTruthy();
    expect(screen.queryByTestId("drive-working")).toBeNull();
  });

  it("a sync goes on when Settings is left, and coming back shows it, then what it did (Spec 14 v0.28)", async () => {
    let release!: () => void;
    state.hold = new Promise<void>((r) => { release = r; });
    const first = render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    fireEvent.click(await screen.findByText("Sync now"));
    await screen.findByTestId("drive-working");
    first.unmount();
    expect(driveActivity().working).toBe("Syncing with Google Drive…");
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    expect((await screen.findByTestId("drive-working")).textContent).toContain("Syncing with Google Drive…");
    expect(screen.getByText("Syncing…")).toBeTruthy();
    release();
    expect(await screen.findByText(/sent 1 change and 1 log/)).toBeTruthy();
    expect(screen.queryByTestId("drive-working")).toBeNull();
    expect(ops().filter((o) => o === "drive_sync_workspace")).toHaveLength(1);
  });

  it("in the browser, signs in with Google's own window and hands the token to the engine", async () => {
    state.browser = true;
    state.status = { auth: { backend: "browser", configured: true, signed_in: false }, workspace: { ...WS }, aircraft: null };
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    await screen.findByText(/in this browser/);          // the browser's panel, not the first render's
    fireEvent.click(screen.getByText("Sign in with Google"));
    expect(await screen.findByText(/pilot@example.invalid/, {}, { timeout: 3000 })).toBeTruthy();
    expect(google.requested).toBe(1);
    expect(state.calls.find((c) => c.op === "drive_browser_token")?.params).toEqual(
      { configured: true, access_token: "tok-1", expires_in: 3599 });
    expect(ops()).not.toContain("drive_sign_in");                      // never the server's flow
    await waitFor(() => expect((screen.getByText("Sign out") as HTMLButtonElement).disabled).toBe(false), { timeout: 3000 });
    fireEvent.click(screen.getByText("Sign out"));
    expect(await screen.findByText("Sign in with Google", {}, { timeout: 3000 })).toBeTruthy();
    expect(google.revoked).toEqual(["tok-1"]);
  });

  it("in the browser, an expired sign-in asks to sign in again", async () => {
    state.browser = true;
    state.status = { auth: { backend: "browser", configured: true, signed_in: false, expired: true }, workspace: { ...WS }, aircraft: null };
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    expect(await screen.findByText(/has expired — it lasts about an hour/)).toBeTruthy();
    expect(screen.getByText("Sign in again")).toBeTruthy();
  });

  it("in the browser, the aircraft's documents aren't offered", async () => {
    state.browser = true;
    state.status = { auth: { backend: "browser", configured: true, signed_in: true, account: "p" }, workspace: { ...WS },
      aircraft: { aircraft_id: "ac_1", conflicts: [], pending_changes: [], documents: { enabled: false, in_drive: 0, fetched: 0, conflicts: [], pending_changes: [] } } };
    render(<DrivePanel panelStyle={PANEL} titleStyle={PANEL} />);
    expect(await screen.findByText("Sync this workspace with Google Drive")).toBeTruthy();
    expect(screen.queryByText("Also sync this aircraft's documents")).toBeNull();
    expect(state.calls.some((c) => c.op === "drive_aircraft_documents")).toBe(false);
  });
});

