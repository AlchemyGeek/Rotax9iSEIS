# Spec 17 — Drive-Synced Workspaces

**Project:** SlingologyEIS
**Status:** v0.11 — changing the data location sends pending changes first, pulls after, and warns that a moved-from copy is still linked (Spec 02 v0.29); v0.10 — Session D built: the browser syncs a workspace through Drive itself (§16.9), checked live by the owner; v0.9 — the browser's Web client sees the default folder the Desktop client created (§16.8, live); v0.8 — Session C built: the Claude Desktop extension's tools sync like the pages (§16.7). v0.7 — the owner decides Q5: no size cap; documents sync only for an aircraft with a synced workspace. v0.6 — Session B built: the aircraft record and its documents sync (§15 as built in §16), and Settings → App's Google Drive panel. v0.5 — the aircraft record and the aircraft's documents sync too (§15, owner, proposed — not built); the browser goes straight to the app's default Drive folder, the Picker only a fallback (§6). v0.4 — Q2 and Q3 built in the engine and the local server (`drive_delete_workspace`; revoked access turns sync off); a workspace deleted from Drive stops syncing elsewhere without touching local data. v0.3 — the owner decides Q2 and Q3. v0.2 — Session A built: the engine and the local-server host (Drive `LogSource`, sign-in and the shared token file, the Drive layout, link/pull/push/discover, conflicts), reached through the local server and the CLI; Settings, the browser and the Desktop/MCP wiring are later sessions (§14). Q1 closed; Q2 provisional. v0.1 — initial draft, capturing the owner's design decisions from a requirements discussion on cross-device sync via the pilot's own Google Drive (2026-12-10)
**Suggested repo path:** `docs/specs/17-drive-synced-workspaces.md`
**Builds on:** Spec 02 (workspace layout, the reference-not-copy log model, export/import), Spec 04 (the `LogSource` abstraction, the three-host model), Spec 14 (Settings → App), Spec 16 (the Claude Desktop extension and MCP server, D17 *Move my workspace*)
**Revises:** Spec 02 (a Drive-backed storage realization alongside disk and OPFS; the workspace registry gains an optional per-workspace sync link), Spec 04 (a third `LogSource` implementation, backed by the Drive API), Spec 14 (Settings → App gains a per-workspace *Sync with Google Drive* control), Spec 16 (the local server and the Desktop/MCP extension share one local auth token instead of authenticating separately)
**Scope:** letting a pilot's own workspace — its configuration, journal, studies, and the logs it references — follow them across the machines they personally use (browser, local server, Claude Desktop/MCP), by syncing through the pilot's own Google Drive account.

**Out of scope / not changed by this spec:** this is not multi-user sharing. Nothing here changes who else can see a workspace — Spec 02's export/import (including Spec 16 D17's *Move my workspace*) remains the only way a workspace crosses between different people's Drive accounts. A workspace received that way is an ordinary new local workspace, exactly as Spec 02 §7 describes, whether or not Drive sync is ever turned on for it.

**Revision history**

| Version | Change |
|---|---|
| 0.1 | Initial draft. Local-file reference model stays canonical (Spec 02 unchanged); Drive is a mirror, never a second master. Per-workspace opt-in sync (§5) — a workspace is never synced just because it exists locally, including one freshly imported from someone else. A single deduplicated log pool in Drive, keyed by the existing content fingerprint (§6), with each synced workspace's Drive folder holding only its manifest and artifacts (baselines, models, insight rules, journal, studies) that reference pool entries — never copies, mirroring the local relationship. `drive.file` OAuth scope with one project-wide client the maintainer registers (§7) — no per-user Google Cloud setup. Local server and the Desktop/MCP extension share one local token file; the browser authenticates separately (§8). Sync runs automatically at open/close/write checkpoints, debounced, with a manual *Sync now* for the one case automation can't anticipate (§9). Conflict handling: optimistic concurrency for artifacts (detect and block, no silent overwrite) and a content-fingerprint check for logs (§10). A newly connected device discovers and pulls every synced workspace's manifest/artifacts automatically; logs stream down lazily, one flight at a time, never as a bulk download (§11). No local cache eviction in v1 — kept simple, revisited if dataset size (e.g. a future fleet workspace) makes it necessary (§11, backlog). Kept distinct from Spec 16 D17 *Move my workspace*, which remains the lightweight, no-Google-account, one-time hand-off for the casual user (§12). Settings → App's existing data-location control (Spec 02 §5.8.1, Spec 14 §5.2) is unchanged — considered and declined making it more broadly hand-editable; no real use case yet (§13). |
| 0.2 | **Session A — engine and local-server host** (2026-12-10). Built on `main`: the `drive.file` installed-app sign-in and the shared token file (closes Q1), a Drive-backed `LogSource` beside disk and supplied, the Drive layout, per-workspace link (opt-in), pull on open/switch, debounced push after writes with optimistic concurrency, Sync now, new-device discovery; five server-host operations behind `features.drive_sync`, and the CLI (`drive-auth`, `drive status/link/unlink/sync/discover`). As built, with every call this spec left to Code, in §14. Turning sync off leaves the Drive copy (provisional pending Q2). Not built here: Settings → App's toggle (Spec 14), the browser's own OAuth and Picker (Spec 04), the Desktop/MCP extension reading the token (Spec 16). |
| 0.3 | **Q2 and Q3 decided** (owner, 2026-12-10). Q2: turning sync off never deletes the Drive copy; a separate action, *Delete from Google Drive*, removes the workspace's Drive folder and the pool logs no other synced workspace references, warning that other computers syncing it lose it (§4, §14.7). Q3: when Google reports the app's access revoked, sync is turned off for every synced workspace on that computer, as if the pilot had opted out; they sign in again and turn it on per workspace (§7, §14.3). Decisions only; the build is a later session. |
| 0.4 | **Q2 and Q3 built** (2026-12-10), engine and local-server host, as §14.1, §14.7. Q2: a sixth operation, `drive_delete_workspace` (CLI `drive delete [--yes]`), reports what would go and, with `confirm`, moves the workspace's Drive folder and its unshared pool logs to Drive's trash; refused (`DRIVE_DELETE_REFUSED`) on a computer that reads that workspace's logs from Drive. Q3: Google refusing the refresh token answers `DRIVE_ACCESS_REVOKED` and turns sync off for every synced workspace on the computer, deleting the token. Found on the way and fixed: a pull or push that found the workspace's Drive copy gone (deleted here, elsewhere or by hand) would have treated every document as deleted in Drive and removed the unchanged local copies; it now turns sync off and changes nothing locally. `drive_status` reports why a workspace isn't synced (`unlinked.reason`). |
| 0.5 | **Aircraft and documents; no Picker by default** (owner, 2026-12-10; proposed, not built). §15 (new): the aircraft record (Spec 16 D10: `aircraft.json` without `documents_dirs`, and `notes.md`) syncs whenever one of the aircraft's workspaces is synced; the aircraft's documents (Spec 16 D11, D20) sync under their own per-aircraft switch — copied to Drive, fetched on another computer only when opened, new and changed files both ways under §9's rules, a local deletion trashing Drive's copy only if Drive's is the one last seen. Spec 16 D11 changes with it (Spec 16 v1.20). §6: under `drive.file`, access to what the app created belongs to the Google Cloud project, not to one OAuth client, so the browser's Web client in the same project reaches the default `SlingologyEIS` folder directly after sign-in; the Picker is kept only as the fallback if a live check shows otherwise. |
| 0.6 | **Session B — aircraft, documents, Settings** (2026-12-10). Built on `main`: the aircraft record travels with its synced workspaces (§15.1), the aircraft's documents under their own switch (§15.2–§15.3), Settings → App's Google Drive panel (Spec 14 v0.25) with sign-in from the page; five more server operations (§16.1). As built, with every call left to Code and where it differs from §15, in §16. |
| 0.7 | **Q5 decided** (owner, 2026-12-10). No size cap on the aircraft's documents, per file or per aircraft — the switch's preview (count and size) is the pilot's check, and Drive's quota is theirs. Documents sync only for an aircraft with a synced workspace, as built. Nothing changes in the code. |
| 0.8 | **Session C — the Claude Desktop extension** (2026-12-10). The MCP server's context has Drive on: the shared token, a pull when the tools open a synced workspace and every 5 minutes after, a debounced push after a tool writes, pending pushes sent when Desktop closes the connection; the document tools list and fetch Drive's documents. As built in §16.7. |
| 0.9 | **Session D, step 1: the Web client sees the folder** (2026-12-10, live). A read-only page signed in with the maintainer's Web application client (same Cloud project as the Desktop client, scope `drive.file`, Google Identity Services token flow) found `SlingologyEIS/` and read a workspace manifest, the logs and the aircraft folder that the Desktop client created. Confirms v0.5's no-Picker decision for the browser. §16.8. |
| 0.10 | **Session D — the browser** (2026-12-11). The browser host syncs like the local server: same engine, same layout, same rules, its HTTP going through the page. Sign-in by Google Identity Services' token client; the Web client's id is committed in the site (owner's decision — it is not secret); the access token is handed to the worker and never stored; a page-run push replaces the server's timer. Documents stay server-only. §16.9. |
| 0.11 | **Changing the data location** (owner's question, 2026-12-11; Spec 02 v0.29). `change_data_location` flushes the pusher before copying (what the old folder owed Drive is sent, not copied as owed) and runs `drive_on_open` once the new root is open; the answer gains `drive_synced`, the count of linked workspaces after a move, and the page's message after the reload warns that the old copy holds the same links. The old copy is not changed: it stays a faithful backup. |

---

## 1. Why

The pilot already uses more than one machine against the same aircraft's data — a laptop at the hangar, a desktop at home, and increasingly the Claude Desktop/MCP tier (Spec 16) for Investigations. Today a workspace lives wherever its local folder happens to be; moving it to another machine means Spec 02 §7's export/import, a manual, one-time step each time. This spec lets a workspace the pilot actively uses stay current on every machine they use it from, automatically, without changing anything about how workspaces or logs already work locally.

## 2. Relationship to the existing local model (Spec 02)

Nothing here changes Spec 02 §5: logs still live in the pilot's own folders, outside the app's control; a workspace still only *references* folders, never copies or owns logs; two workspaces share logs only when the pilot has pointed them at the same folder. Drive sync is a layer added on top of this model, not a replacement for it. A workspace with Drive sync turned off behaves exactly as Spec 02 describes today.

## 3. Drive is a mirror, never a second master

The pilot's local folder structure stays canonical. Drive's job is to carry a synced workspace's data to other machines, not to become the authoritative copy. Concretely:

- If a local file and Drive ever disagree for an artifact, §10 governs — the pilot is told and asked, nothing is silently overwritten in either direction.
- The app never requires Drive to be reachable to open or use a workspace. Offline edits queue and sync when a connection returns (§9).
- This choice was made over the alternative (Drive as the sole source of truth, with every machine treating local disk as a cache) specifically because it keeps the reference-not-copy principle intact: Drive is additive, not a redesign of what a workspace is.

## 4. Per-workspace opt-in (Spec 02 registry, Spec 14 Settings)

A workspace syncs to Drive only when the pilot turns it on for that workspace. Nothing syncs by default, including:

- A workspace created in the ordinary way from local logs.
- A workspace received via Spec 02 §7 import, or via Spec 16 D17 *Move my workspace* — receiving someone else's workspace never implies you want it mirrored into your own Drive.

This keeps the earlier design principle ("subsets are organized by the pilot in their own file system") intact on the Drive side: the pilot chooses, for each workspace individually, whether it travels with them.

**Settings → App (Spec 14 §5):** a workspace-level *Sync with Google Drive* toggle sits alongside the existing per-workspace settings. Turning it on authenticates (§7–§8) if not already done, creates the workspace's Drive folder if it doesn't exist (§6), and performs an initial sync (§11). Turning it off stops future syncing for that workspace; whether the existing Drive copy is left in place or offered for deletion is an open question (§14, Q4).

## 5. Drive layout

```
<Drive app folder>/
  logs/                          ← one deduplicated pool, keyed by content fingerprint (Spec 02 §5.7)
    <fingerprint>.csv
    ...
  workspaces/
    <workspace-id>/
      manifest.json               ← which log fingerprints this workspace references
      baselines.json
      models.json
      insight_rules.json
      journal/
      studies/
      ...
```

This mirrors the local shape (Spec 02 §5.1, §5.3): the pool plays the role the pilot's own log folder plays locally (logs stored once), and a workspace's Drive folder plays the role of its local `manifest.json`/registry entry (a reference list and the workspace's own artifacts, never a log copy). A workspace's Drive manifest only ever lists fingerprints; whether two synced workspaces end up sharing pool entries depends entirely on whether they reference overlapping local folders, exactly as today.

## 6. OAuth scope and app identity

- **Scope:** `drive.file` — the app can see only files it created, plus any a pilot explicitly selects via Google's file picker. It cannot list or read anything else in the pilot's Drive.
- **One project-wide OAuth client,** registered once by the maintainer and shipped in the open-source code (the client id is not a secret for this flow; embedding it is the standard shape for an installed/native app using `drive.file`). No pilot ever creates their own Google Cloud project or credentials.
- **Maintainer's one-time task:** move the app out of Google's "Testing" publishing status via the lighter non-sensitive/sensitive-scope verification path (domain ownership, a privacy policy page, basic app information) — this is what's required before this ships beyond the maintainer's own use; a Testing-status app's tokens expire every 7 days.
- A device that has never touched a given workspace's Drive folder (i.e. didn't create it) gets there via the Drive picker once, which under `drive.file` grants ongoing access to whatever the pilot selects — no further prompts on that device afterward.
- **v0.5 (owner): the default folder, no Picker.** `drive.file` grants access to the files an app created, where the app is the Google Cloud project — every OAuth client in it (the Desktop client of the local server and extension, the Web client of the browser). Every runtime therefore goes straight to the one default folder, `SlingologyEIS/`, after sign-in, as the second computer did in the live check (§14.9a); the pilot never picks a folder. The Picker stays only as the fallback should the browser session's first live check (its Web client, same project) find the folder not visible. The maintainer creates the Web client in the same project as the Desktop client.

## 7. Authentication per runtime

Three runtimes, two authentication paths:

- **Local server mode and the Claude Desktop/MCP extension** are both local processes on the same machine. The first of the two to authenticate writes the resulting token to one shared local file (location and format: Code's call, consistent with how this repo already handles local app state); the other checks there first and reuses it, refreshing as needed, rather than prompting its own consent screen. This cuts a given machine's number of Google consent screens to roughly one, not one per runtime.
- **Browser (Pyodide, no backend process)** always does its own OAuth flow — there is no local filesystem to share a token file with, and no server process to hold one on its behalf.

## 8. Sync triggers

Sync is automatic, not something the pilot has to remember:

- **Pull** happens when a synced workspace is opened or switched to.
- **Push** happens after any artifact write (debounced, so a run of edits doesn't push on every keystroke) and when the workspace is closed or the pilot switches away from it.
- **Manual override:** a *Sync now* action remains available for the one case automation can't anticipate — wanting to push immediately before moving to another machine.
- **Offline:** a write made with no connection queues locally and syncs once connectivity returns; it is never lost, and the workspace stays fully usable offline the whole time (§3).

## 9. Conflict handling

Logs and artifacts fail differently and are handled differently:

- **Logs** are effectively immutable once a flight is over, so there is no real edit-conflict case — only presence/absence (does this log exist on both sides yet) and, rarely, a fingerprint mismatch under the same filename (treated as a distinct log and flagged, the same handling Spec 02 §5.7 already gives duplicate-named imports).
- **Artifacts** (baselines, insight rules, journal, studies) use **optimistic concurrency**: before writing a change back to Drive, the app checks the file's revision/`modifiedTime` against what this machine last saw. If it hasn't moved, the write proceeds normally. If it has — meaning the same artifact was changed from another of the pilot's own machines since this one last synced — the write is refused and the pilot is told to reload before continuing, rather than one edit silently overwriting the other. No merge logic is attempted; the fix when this fires is to reload and redo the one edit.

## 10. New-device behavior and local caching

- Connecting a new device to Drive (via the picker, §6–§7) discovers every workspace the pilot has synced and pulls each one's manifest and artifacts automatically — this is cheap, since §11 means no log data is part of that pull.
- **Logs stream down lazily:** opening a flight is what triggers that flight's log to download, never a bulk pull of an entire workspace's logs on first connect.
- **No eviction in v1:** once a log is downloaded to a given machine, it stays (OPFS in the browser, local disk otherwise) — there is no cache-size cap or least-recently-used eviction. This matches the dataset sizes already proven in practice (Spec 04's 120-log parity runs). **Backlog item:** revisit this if a much larger dataset — the already-backlogged "fleet workspaces" case (many aircraft sharing a workspace) being the likely trigger — makes unbounded local storage growth a real problem.

## 11. Relationship to "Move my workspace" (Spec 16 D17)

Both mechanisms are kept, deliberately serving different needs rather than one replacing the other:

- **Move my workspace** (Spec 16 D17) stays the lightweight, no-Google-account, one-time local hand-off from the website tier to the Claude Desktop extension — for a pilot who wants to try the extension once and has no interest in ongoing multi-device sync.
- **Drive sync** (this spec) is the opt-in, continuous mechanism for a pilot who wants a workspace they actively use to be live on several of their own machines.

A pilot may use either, both, or neither for a given workspace. Folding D17 into Drive sync was considered and rejected: it would require a Google account and OAuth consent for a case that today needs neither, regressing the simplicity D17 was specifically built for.

## 12. Considered and declined: hand-editable Data Location

Settings → App's existing data-location display (Spec 02 §5.8.1, Spec 14 §5.2, §5.2.1) is unchanged by this spec. Making it — or a workspace's local log-folder reference — more broadly hand-editable than it already is was discussed and set aside: no real use case for it exists today, and the one part of "Data Location" genuinely worth guarding against hand-editing (which Drive folder/account a workspace trusts) is deliberately kept behind the guided picker/connect flow (§6–§7) rather than a raw settings field, specifically to avoid two workspaces (or two different Drive accounts) getting silently cross-wired.

## 13. Open questions

- **Q1.** Exact local token-store file location/format shared between the local server and the Desktop/MCP extension (§7) — Code's call, following this repo's existing local-state conventions. **Closed v0.2:** §14.3.
- **Q2.** What happens to a workspace's existing Drive copy when the pilot turns sync off for it (§4) — left in place (orphaned but harmless under `drive.file`) or offered for deletion. Needs a decision before Settings' toggle ships. *v0.2: built provisionally as "left in place", nothing deleted (§14.7).* **Decided v0.3 (owner):** turning sync off never deletes. A separate *Delete from Google Drive* action removes the workspace's folder in Drive and every pool log no other synced workspace's Drive manifest references, after a warning that any other computer syncing the workspace loses it there (its local copy is untouched and it stops syncing). Built v0.4 (§14.7).
- **Q3.** De-authorization/revocation flow — if the pilot revokes the app's Drive access (from their Google Account settings, outside the app), what the app should show on its next sync attempt. Not yet designed. **Decided v0.3 (owner):** treat it as the pilot opting out — on this computer, sync is turned off for every synced workspace (as `drive_unlink_workspace`: the Drive copy and this computer's sync record are kept, nothing deleted) and the dead token is removed; Settings shows signed out. The pilot signs in again and turns sync on per workspace, which resumes from the same Drive folder. "Revoked" means Google refusing the refresh token (`invalid_grant`); no token, offline, or a 401 that a refresh cures are not revocation. Note: Google also answers `invalid_grant` when a refresh token expires — after 7 days for a client still in *Testing* publishing status, or after six months unused — so before the consent screen is published to *Production*, testers will see sync turn off weekly. Built v0.4 (§14.7).
- **Q5.** *(v0.7: decided by the owner — no size cap, per file or per aircraft; the switch shows what this computer would upload, count and size, before it's turned on. Documents sync only for an aircraft with at least one synced workspace (`DRIVE_NOT_LINKED` otherwise). As built, §16.3.)* Aircraft documents (§15): whether a size cap per file or per aircraft is needed before upload (manuals run to tens of MB; Drive's own quota is the pilot's), and whether documents sync for aircraft whose workspaces aren't synced. Proposed answers in §15; to confirm in the session that builds it.
- **Q4.** Whether a workspace's Drive manifest needs any representation for a referenced fingerprint whose local folder has since become unreachable (Spec 02 §5.5's missing-log-vs-unreachable-folder distinction) — likely "no change, the existing rescan/missing handling already covers it," but not yet confirmed against the Drive-specific discovery path.

## 14. Session A as built (v0.2)

Engine and local-server host only, on `main`. Code in `slingology_eis/drive/` (`oauth.py`, `backend.py`, `connect.py`, `layout.py`, `source.py`, `sync.py`), the host operations in `host.py`, the CLI in `cli.py`. Tests: `tests/unit/test_drive_auth.py`, `test_drive_source.py`, `test_drive_sync.py` — all against `FolderDriveBackend`, a folder that stands in for Drive; no Google credentials anywhere in the suite.

### 14.1 Operations and capabilities

| Operation | What it does | Notes |
|---|---|---|
| `drive_status` | Signed in or not (and as whom), whether an OAuth client is configured, which backend; for the active (or named) workspace: linked, last pull/push, documents changed here and not yet in Drive, conflicts, last error | Never returns a token |
| `drive_link_workspace` | Turns sync on (§4): finds or makes `workspaces/<id>/`, records the link, runs a first sync (pull, then push: logs into the pool, documents, manifest) | Re-linking finds the same folder |
| `drive_unlink_workspace` | Turns sync off; the Drive copy is left as it is | Q2, §14.7 |
| `drive_delete_workspace` | *Delete from Google Drive* (Q2): without `confirm`, what would go (documents, logs to trash, shared logs kept); with it, moves them to Drive's trash and turns sync off here | v0.4, §14.7 |
| `drive_sync_workspace` | *Sync now* (§8): pull, then push; if another machine changed the flights in between, pull and push once more. `take_drive: [paths]` reloads conflicted documents from Drive (§9) | Returns `conflicts` |
| `drive_discover_workspaces` | Every synced workspace in this Drive (§10); one not known here joins the registry with its documents and analyses, no log | Status per workspace: `added`, `linked`, `known`, `unsupported` |

All six are server-host operations (five in v0.2) (`_HOST_ONLY`); the browser answers `UNSUPPORTED_IN_HOST`. `get_capabilities.features.drive_sync` is `true` on the local server (and the CLI's host), `false` in the browser and under Pyodide. Errors: `DRIVE_NOT_CONFIGURED` (no OAuth client), `DRIVE_NOT_SIGNED_IN` (no token, or a token for another client), `DRIVE_ACCESS_REVOKED` (Google refused the refresh token — Q3, v0.4: sync is turned off on this computer), `DRIVE_DELETE_REFUSED`, `DRIVE_UNAVAILABLE` (offline, timeout, 5xx, rate limit), `DRIVE_NOT_LINKED`, `DRIVE_NOT_FOUND`, `DRIVE_ERROR`.

Automatic triggers (§8), in the server host: a synced workspace pulls when the server starts (in the background — Drive is never needed to start, §3) and when the pilot switches to it; the workspace being left is pushed first. After any operation not named `get_*`, `list_*`, `drive_*`, `assess_*`, `preview_*`, `explain*`, `search_*` or `read_*`, a push is scheduled 5 s after the last write (one timer per workspace, reset by each write); pending pushes go when the server stops. A push with nothing changed makes no Drive call.

CLI: `slingology-eis drive-auth [--no-browser] [--forget]`; `slingology-eis drive {status|link|unlink|sync|discover} [--workspace W] [--take-drive PATH]`. `SLINGOLOGY_EIS_DRIVE_FIXTURE=<folder>` points the CLI and the server at a stand-in Drive folder for development.

### 14.2 The OAuth client

Never hardcoded. Looked up, first match wins: `SLINGOLOGY_EIS_GOOGLE_CLIENT_ID` (+ `_SECRET`); `SLINGOLOGY_EIS_GOOGLE_CLIENT_FILE` (the JSON Google Cloud Console downloads, or `{client_id, client_secret}`); `google_oauth_client.json` in the per-user configuration folder; `slingology_eis/drive/oauth_client.json` in the package — where the maintainer's client goes once registered (§6). With none, every Drive operation answers `DRIVE_NOT_CONFIGURED` naming these places. The flow: system browser to Google's consent page, scope `drive.file`, PKCE (S256), `access_type=offline`; a loopback listener on `127.0.0.1:<free port>` catches the redirect (state checked) and stops; the code is exchanged for a refresh token.

### 14.3 The shared token file (closes Q1)

`google_drive_token.json` in the per-user configuration folder — the folder that already holds `location.json` (Spec 02 §5.8.1): `~/Library/Application Support/SlingologyEIS/` on macOS, `%APPDATA%\SlingologyEIS\` on Windows, `$XDG_CONFIG_HOME/slingology-eis/` (or `~/.config/slingology-eis/`) elsewhere. Per machine and per user; outside the data root, which may move or sit in a synced folder, and which a token must never travel with. The Desktop extension's bundled engine resolves the same folder, so it can read the file as it is (wiring it is Spec 16's later session).

Format: JSON, mode 0600 — `{version: 1, provider: "google", scope, client_id, access_token, token_type, expires_at (epoch s), refresh_token, obtained_at, refreshed_at, account, written_by}`. A token whose `client_id` isn't the configured client's is treated as no sign-in. Writes are atomic (a temporary file beside it, then rename), so a process reading it never sees half a file. A refresh is taken under an advisory lock on `google_drive_token.json.lock` and re-reads the file first: if another process refreshed meanwhile, its token is used — one refresh, not two. `drive-auth --forget` deletes the file (signing out on this machine; Google's own app list is the pilot's, Q3).

### 14.4 Layout in Drive (§5), as built

```
SlingologyEIS/                         appProperties.eis_kind = "app"
  logs/<fingerprint>.csv               eis_kind "log", eis_source_key, eis_filename (the log's own name)
  workspaces/<workspace id>/           eis_kind "workspace"
    manifest.json                      {format: "eis-drive-workspace", version: 1,
                                        workspace: {id, name, engine_model, primary_tail_number},
                                        aircraft: {…the export's aircraft fields},
                                        flights: [{flight_id, imports: [{source_key, filename, via}]}]}
    settings.json, journal.json, filters.json, annotations.json, fleet/selection.json,
    studies/<id>/notebook.ipynb, flights/<id>/analysis.json, fleet/analysis.json, …
```

Decisions (Code's call):

- **Documents are stored flat** in the workspace folder, each named by its path in the local workspace (and `appProperties.eis_path`), not in nested Drive folders: one listing call sees every document and its `version`, where nested folders would cost a call per folder (a workspace has one per flight). §5's `journal/` and `studies/` become `journal.json` and `studies/<id>/…` names.
- **What travels follows the export's table** (Spec 02 §7.1, `workspace_export.DOCUMENTS`), so a new document can't be forgotten in one place and not the other. Every *carried* document is an **artifact** — conflict-checked (§9). The analyses — `flights/*/analysis.json`, `flights/*/ident.json`, `fleet/analysis.json` (§5's "baselines" and "models") — travel as **derived** documents, so a new machine shows the whole workspace without reading a log (§10); recomputable from the logs and the carried settings, they are last-writer-wins and never a conflict. The rest stays on each machine: the local `manifest.json` (its folders are this machine's), per-flight `sources.json` (paths), uploaded logs' copies (their bytes go to the pool), the pilot's documents (Spec 16 §4.2), the inbox cache, `unreadable.json`, `channel_ranges.json`.
- **`settings.json` travels without `last_view`** (where this machine's window was): otherwise every navigation on two machines would conflict. A pulled `settings.json` keeps the local `last_view`.
- The **manifest lists fingerprints only**, as §5 says; it carries no paths. A flight with several imports lists each fingerprint once.
- Two machines creating the app folder at the same moment would make two; every machine then settles on the one with the lowest id. Not handled further.

### 14.5 Sync, as built

**State** is `drive_sync.json` in the workspace (class *local*: never exported): the link, the Drive folder, and per document its Drive id, the `version` this machine last saw and the content hash it had then; the manifest the same way; the flights and fingerprints of the manifest last seen. A change on either side is a difference from that record, so an offline edit needs no queue (§8): the next push finds it.

**Pull** (open, switch, Sync now): one listing of the workspace folder. A manifest whose `version` moved is read: a flight this machine doesn't have gets a `sources.json` pointing at the workspace's Drive folder (below) and the workspace's local manifest gains that folder; a flight in the manifest last seen and gone from this one was removed elsewhere and is removed here. Each document whose `version` moved is downloaded; it replaces the local copy only if the local copy hasn't changed since the last sync (or is the same); otherwise an artifact is recorded as a conflict and left alone, and a derived document keeps the local copy, to be pushed. A document deleted in Drive is deleted here if unchanged here.

**Push** (debounced, close, switch away, Sync now): first every log a flight references and the pool doesn't have yet is uploaded (by fingerprint, once; a log whose folder can't be reached now waits for the next push). Then each document changed here: immediately before writing, its Drive `version` is re-read; if it moved since this machine last saw it, an artifact's write is **refused** and recorded as a conflict — never overwritten. A document read mid-write (JSON that doesn't parse) waits for the next push. A document deleted here is trashed in Drive if Drive's copy is the one last seen. Last, the manifest, under the same check; if it moved (another machine added or removed flights), *Sync now* and the automatic push pull first and push again.

**Conflicts (§9):** listed by `drive_status` and `drive_sync_workspace` with Drive's version and time; both copies are kept (the local file is untouched, Drive keeps the other machine's). The pilot reloads (`take_drive`), which takes Drive's copy and clears the conflict, then redoes the edit. No merge.

Drive's own `version` field is the revision checked (it moves on every change). The check and the write are two calls, so a write landing between them is possible; Drive v3 offers no conditional update for file content. The window is the one call.

### 14.6 The Drive `LogSource` (Spec 04 v1.3)

A workspace whose logs come from Drive has the log folder `{"path": "Google Drive", "folder_id": "drive:<workspace id>"}`. The server host wraps the transport's factory (`DriveAwareSources`): a `drive:` folder is served from the pool, every other folder by the wrapped factory, unchanged. The listing is one call, restricted to the fingerprints the workspace's Drive manifest references (the pool is shared); an entry is `<fingerprint>/<log's own name>`, so names, exclusions and filename dates are as on disk, and entries are in the order the same logs would list from one folder on disk (by name) — the scan takes logs in listing order, which decides, for one, which export path of a flight it meets first. A read downloads the log the first time, checks it against its fingerprint (a mismatch is refused, §9), keeps it in `<data root>/cache/drive_logs/<fingerprint>.csv` (no eviction, §10) and never fetches it again; a kept log reads offline. Drive unreachable lists as None — the folder-unreachable case every source has: nothing under it is marked missing.

A read is a download, so the source says `costly_reads`, and the scan holds such a source to the pending check's fast path (Spec 02 v0.19 §5.7): a listed log whose folder, path, size and modified time match a known import, or a recorded unreadable log, isn't read unless its flight is being re-analysed. Disk and page-supplied folders are read exactly as before. With it, a new machine's scan, or the Flights page's Sync, reads nothing; opening a flight fetches that one log.

### 14.7 Turning sync off, and deleting the Drive copy (Q2), revoked access (Q3)

`drive_unlink_workspace` stops pulling and pushing for that workspace and drops the registry link. The Drive copy is left exactly as it is; nothing is deleted. The local record of what was synced stays, so logs already reached through Drive still read (a new machine's workspace keeps working), and turning sync on again resumes from it in the same folder. Pending the owner's decision on Q2.

*Delete from Google Drive* (v0.4, `drive_delete_workspace`): first it reports, changing nothing: the workspace's documents in Drive, the logs that would go (those its Drive manifest references that no other synced workspace's manifest does) and the shared logs that stay. With `confirm: true` it moves the workspace folder and those logs to Drive's trash (Drive keeps them 30 days), turns sync off here (`unlinked.reason = "deleted_from_here"`) and clears this computer's record of the Drive copy, so turning sync on again makes a fresh one. Nothing local is deleted. It is refused where this computer reads that workspace's logs from Drive (a workspace found on Drive, §10): the flights here would be left without logs.

**A Drive copy that's gone** — deleted with this action elsewhere, or by hand in Drive — shows up at the next pull or push as a workspace folder with no manifest where one was synced before. Sync then turns off (`"deleted_in_drive"`) and nothing local changes: the documents are not treated as deleted in Drive, and nothing is written into the trashed folder.

**Revoked access (Q3, v0.4).** Only Google refusing the refresh token (`invalid_grant`) counts: the token file is deleted, pending pushes are dropped, and every synced workspace on the computer is turned off (`"access_revoked"`), each keeping its Drive copy and sync record; the operation answers `DRIVE_ACCESS_REVOKED`. Caught wherever the server talks to Drive (link, Sync now, discover, the pull on open, the debounced push). No token, offline, and a 401 that one refresh cures change nothing.

### 14.8 Parity (Part 2)

The same logs, read from a folder on disk and from the Drive pool, give byte-identical analyses (`flights/*/analysis.json`), identical source records except where the log sits (folder, path, modified time) and identical export documents (Spec 02 §7) — `test_drive_source.py`: synthetic (four flights in a folder and a subfolder, one unreadable log) and a slice of the real set (14 logs — G3X SD-card and Garmin Pilot copies of the same flights, ground sessions, an AXIS log — giving 5 flights; the rest are admitted as not flights, identically). One difference was found and fixed on the way: the Drive listing first sorted by `<fingerprint>/<name>`, which changed the order of the export's admission record; it now lists by name. Byte-identical files under two names (the same log copied twice in one folder) are one log in the pool, by design (§5); a folder holding such copies imports one flight either way, but the disk workspace records both files.

### 14.9 Where Session A differs from §1–§10, and what it found

- **§6 Picker.** Not built (browser). Under `drive.file`, Drive grants an app access to the files it created, by OAuth client, not by machine; the local server on a second machine, signed in with the same client, sees the app folder without a picker. Discovery (§10) is a listing of `workspaces/`. Checked live (2026-12-10, the maintainer's Desktop client, one account): a second data root signed in with the same client listed and adopted the workspace with no picker. Both roots shared one token file; a separate sign-in on another computer is the same grant (per user and client) and wasn't repeated.
- **§4 Settings toggle** and **§7 the browser's own OAuth**: later sessions; the operations they need exist.
- **§8 "on close"**: the server pushes pending changes when it stops; there is no per-tab close in the server host.
- **Removal (Spec 02 §5.5).** A flight removed on one machine is removed on the others. But `remove_flights` rescans, and a flight whose log is still reachable comes straight back, as it always has on disk — and on a Drive-backed machine the pool is reachable. So, as today, a removal sticks only for a log gone from every watched folder; nothing deletes a log from the pool. Owner's call whether the pool should ever drop logs.
- **Unreadable logs from a Drive folder** are shown on Flights like any other (the Flights list checked for the file on disk, which a Drive folder never has). A browser-supplied folder has the same disk check and so never shows its unreadable logs; left as it was, noted for the browser session.
- **The CLI's `import` command** analyses logs into a workspace without sources or log folders (the notebook path). Its flights have no fingerprints to sync; sync covers workspaces built by folders (`add_log_folder`) and by dropped files (`import_files`, whose bytes the push uploads from the workspace's copy).
- **The aircraft record** (Spec 16 D10) is not a workspace document; the manifest carries the export's aircraft fields and discovery assigns the workspace with them (same engine serial → same aircraft). Aircraft notes and document folders don't travel.
- **The registry** of a new machine gains the workspace under the same id; a name already used here gets " (Google Drive)" appended.

### 14.9a Live check (2026-12-10)

Against real Google Drive, with the maintainer's Desktop OAuth client, two data roots on one computer standing for two machines, four logs (two flights): sign-in through the loopback; link pushed nine documents and two logs; discovery on the second root added the workspace with both flights and fetched no log; opening one flight fetched one log, reopening fetched none; the same filter edited on both, the second sync was refused as a conflict with both copies kept, and reloading Drive's copy cleared it. One fix came out of it: Python builds with no CA certificates of their own (the python.org macOS build) now verify Google's endpoints with `certifi`'s bundle.

### 14.10 Recommended next sessions

1. **Settings → App** (Spec 14): the per-workspace toggle, signed-in state, conflict notice with *Reload*, *Sync now*, and a sign-in that starts the consent flow from the page (a server operation wrapping `oauth.authorize`; the page polls). Smallest, and it makes the feature usable on the local server.
2. **Desktop/MCP** (Spec 16): the extension reads the token file (it resolves the same folder already), installs the Drive-aware factory, and pulls on open / pushes after writes — mostly wiring, plus a trim rule for any tool that reports sync state.
3. **Browser** (Spec 04): its own OAuth (Google Identity Services token client) and the Picker, a JS backend with the same five calls as `DriveBackend`, the pool's reads through the supplied-source path, and OPFS for the kept logs. Largest; best after the Settings page exists to drive it.

## 15. The aircraft record and its documents (v0.5, proposed — not built)

Session A synced workspaces only. A pilot's data root also holds the **aircraft** (Spec 16 D10): `aircraft/<aircraft id>/aircraft.json` (airframe, engine serial, propeller, controller, firmware, avionics, the `workspaces` it owns, `documents_dirs`) and `notes.md`. The aircraft's **documents** (Spec 16 D11, D20: manuals, maintenance logs, equipment lists — PDF, Markdown, text, CSV, XLSX) are read in place from the folders in `documents_dirs`, anywhere on disk. Nothing else under the data root is the pilot's own: `cache/` is rebuilt, the registry and `location.json` are per computer.

### 15.1 The aircraft record

- Syncs **whenever at least one of the aircraft's workspaces is synced** — no switch of its own. Turning the last of its workspaces' sync off stops it.
- In Drive: `SlingologyEIS/aircraft/<aircraft id>/aircraft.json` and `notes.md`, flat like a workspace folder (§14.4).
- `aircraft.json` travels **without `documents_dirs`** (paths are this computer's; cf. `settings.json` without `last_view`). Its `workspaces` list travels; on another computer a workspace only belongs to it there once that workspace is there.
- Both files are **artifacts**: conflict-checked exactly as §9 / §14.5 — a second computer's edit is refused, both copies kept, *Reload* resolves.
- Discovery (§10) adopts the aircraft with the workspace, replacing today's rebuild of the aircraft from the workspace manifest's aircraft fields (§14.9); same aircraft id on every computer.

### 15.2 The aircraft's documents

- **Their own switch, per aircraft, off by default** — manuals can be large and some records private. On it needs signed-in Drive and the aircraft record syncing (15.1).
- **Up:** with the switch on, every document under the aircraft's `documents_dirs` (the same files `documents_list` sees — formats, subfolders, exclusions as Spec 16 D11/D20) is copied to `SlingologyEIS/aircraft/<aircraft id>/documents/`, each named by `<documents dir name>/<path inside it>` (`appProperties` carry the path and a content hash), flat as in §14.4. Several `documents_dirs` whose names collide are told apart by a suffix.
- **Down, lazily:** another computer adds `<data root>/aircraft/<aircraft id>/documents/` to its own `documents_dirs` (it is the Drive-backed documents folder there, as `drive:<workspace id>` is for logs). Listing and search work at once from Drive's listing plus the synced document index (15.3); a file's bytes are fetched the first time it's opened (`document_read`, or the bench), kept, never re-fetched unless Drive's copy changes; no eviction (cf. §10).
- **Changes, both ways:** a new or changed file is pushed after a quiet moment (§8) and pulled on open/switch/Sync now, with §9's rules — a change made on both computers is a conflict, both kept, the pilot reloads one. Detected by content hash, not modified time.
- **Deletion:** a file deleted locally moves Drive's copy to Drive's trash only if Drive's copy is the one this computer last saw; a file deleted in Drive is deleted locally only if unchanged locally, and only in the Drive-backed documents folder — **never in the pilot's own `documents_dirs`**, which EIS only ever reads.
- **Turning it off** stops syncing documents; Drive's copies stay (as Q2). *Delete from Google Drive* for the aircraft's documents is the same separate action as for a workspace (§14.7).

### 15.3 What else travels

- The **document index** (extracted text and page map, keyed by file hash, Spec 16 D11) travels as a **derived** document (last-writer-wins, never a conflict), so search and `documents_list` work on a computer that hasn't fetched the files.
- Nothing travels for an aircraft whose documents switch is off, beyond 15.1.

### 15.4 What changes elsewhere

- **Spec 16 D11** (v1.20): "nothing is copied" becomes "nothing is copied locally; with the aircraft's document sync on, a copy goes to the pilot's own Drive". The Drive-backed documents folder is EIS's own (under the data root) and the only documents folder EIS ever writes.
- **Spec 02:** the registry's aircraft gains an optional sync link like a workspace's (`drive_sync`, §14.1 of Spec 02 v0.26), with `documents: true|false`; the aircraft's local sync record is `aircraft/<id>/drive_sync.json`, never exported.
- **Spec 14:** Settings → App shows the documents switch beside each aircraft.
- **Not changed:** the workspace export (Spec 02 §7) — documents still never go into an export.

## 16. Session B as built (v0.6)

Engine, local-server host and Settings → App, on `main`. Code: `slingology_eis/drive/docset.py` (the document rules for any folder of files), `aircraft_sync.py`, `documents_sync.py`; `investigations/documents.py` and `ops.py` for documents in Drive; `web/src/components/DrivePanel.tsx`. Tests: `tests/unit/test_drive_aircraft.py`, the sign-in test in `test_drive_sync.py`, `web/src/components/DrivePanel.test.tsx` — the stand-in Drive throughout.

### 16.1 Operations

| Operation | What it does |
|---|---|
| `drive_aircraft_documents` | The aircraft's documents switch: `enabled: true/false`, or the state; always with `preview` — what this computer would upload (count, bytes, folders). Turning it on needs one of the aircraft's workspaces synced (`DRIVE_NOT_LINKED`). |
| `drive_delete_aircraft_documents` | Without `confirm`, how many documents would go; with it, the documents folder in Drive to Drive's trash and the switch off (it travels, so off everywhere). Nothing on any computer deleted. |
| `drive_sign_in` | Settings' *Sign in with Google*: the consent flow in the server, in the background; answers `waiting` and the consent URL. |
| `drive_sign_in_status` | `idle` / `waiting` / `done` / `failed` (with why), and the sign-in state. |
| `drive_sign_out` | The token file goes; synced workspaces stay linked and wait for a sign-in. |

All server-host only, under `features.drive_sync`. `drive_status` gains `aircraft`: its conflicts and pending changes (paths `aircraft/<file>`) and `documents` (switch, in Drive, fetched here, conflicts `documents/<name>`, pending). `take_drive` takes those paths too.

### 16.2 The aircraft record (§15.1), as built

- Synced as part of each synced workspace's pull and push — one listing of `SlingologyEIS/aircraft/<aircraft id>/` and nothing written when nothing changed, so an aircraft with several synced workspaces costs a listing per workspace sync, not a second write.
- `aircraft.json` travels without `documents_dirs` **and without `workspaces`** (Code's call, against §15.1's "its `workspaces` list travels"): which workspaces belong to the aircraft on a computer is that computer's registry; carrying the list would make every computer with a different set of workspaces edit the same field, a conflict each time.
- The Drive manifest names the workspace's `aircraft_id`; discovery adopts that aircraft under the same id, from Drive's record (the manifest's fields if an older push left none), before the registry's migration would otherwise invent one.
- A record deleted in Drive is never deleted locally; an aircraft folder gone from Drive is made anew at the next sync, nothing local taken as deleted.

### 16.3 The documents (§15.2–§15.3), as built

- **The switch** is `documents_sync` in `aircraft.json` (Code's call, against §15.4's registry field): it travels with the record, so turning it on anywhere turns it on for every computer syncing the aircraft, and off the same way. Set only by `drive_aircraft_documents`, not by `aircraft_set`.
- **Names:** each computer uploads the documents in the folders it chose, as `<folder name>/<path>` (folder names told apart as `documents_list` does). Another computer keeps Drive's in an EIS-owned folder **per name**, `aircraft/<id>/documents/<folder name>/`, listed beside its own folders, so a computer with Drive's documents only lists them under the same names as the computer they came from. A computer whose own folder has the same name as one in Drive treats those as its own.
- **What goes up:** a document in one of this computer's own folders, and its extracted pages (`.index/<hash>.json`, derived) — computed here before upload; a document that can't be read here (a PDF without pypdf) goes without pages. A copy fetched from Drive never goes up.
- **Down:** the pages at once (small); a document's bytes when a tool first reads it (`document_read`), checked against the hash recorded at upload, then kept. `documents_list` lists the rest from Drive with `in_drive: true` and their page counts.
- **The pilot's own folders are read-only to EIS.** A change in Drive to a document that lives in one here is a conflict (the file stays; *Reload* isn't possible for it — the pilot replaces their file or the other computer's). A document removed from Drive by hand that still lives in a folder here goes up again. A deletion in Drive removes only a fetched copy, and only if unchanged.
- **Q5 (decided, v0.7):** no size cap; an aircraft needs a synced workspace before its documents can sync. Turning the switch on shows what this computer would upload (count and size) first; Drive's quota is the pilot's.
- **The bench** (Spec 16 D14): its `documents_dirs` include the EIS-owned folders, so a document fetched by a tool is visible to `eis.Document`; one not fetched yet isn't (the worker can't fetch). Noted in Spec 16 v1.21.
- **Switch off:** nothing more is uploaded or fetched; what was fetched stays readable. *Delete documents from Google Drive* trashes Drive's copies and turns the switch off everywhere.

### 16.4 Settings → App (Spec 14 v0.25)

As Spec 14 v0.25 describes. Sign-in from the page runs the CLI's flow in the server — the browser that opens is the system's, on the computer running the server, which for the local server is the pilot's own. Checked live in server mode with a throwaway data root and the stand-in Drive: link, the documents switch, the delete preview. Not shown where `drive_sync` is off: the browser build's capability is false.

### 16.5 Not built, or different, and what Session B found

- §15.4's registry field for the aircraft's link: not needed — the aircraft follows its workspaces (above).
- The workspace's own sync code was not moved onto `docset.py`; the two follow the same rules and the same tests, and folding them together is a refactor for later.
- Discovery from the page adds every workspace found, as the operation does; no per-workspace choice.
- After discovery the page's workspace switcher shows the new workspaces on its next refresh.
- Q4 (a referenced log whose folder became unreachable): nothing in Session B touched it; no new observation.

### 16.6 Recommended next sessions

1. **Desktop/MCP** (Spec 16): the extension's context with Drive on (`drive=False` today), the shared token, pull on open and push after writes; `documents_list`/`document_read` then fetch as on the server. Trim rules for any tool that reports sync state.
2. **Browser** (Spec 04, §6 v0.5): the Web client in the same Cloud project, its first live check of the default folder, a JS `DriveBackend`, OPFS for fetched logs and documents, then the panel above with `drive_sync` on.

### 16.7 Session C — the Claude Desktop extension, as built (v0.8)

The extension is one process: the MCP server on stdio and the pages on 127.0.0.1:8420, each with its own host context. The pages' context already had Drive (it is the local server's); the tools' context had it off. Now both have it.

- **Sign-in:** nothing new. The extension reads the token the pages (*Sign in with Google*, served by the extension itself) or `slingology-eis drive-auth` wrote in the per-user configuration folder, and the same OAuth client. A computer not signed in, or a workspace not synced, behaves exactly as before.
- **Pull:** when the tools first open a synced workspace, then again on the first call after 5 minutes (`PULL_EVERY_S`; Code's call). The process lives as long as Claude Desktop, so "on open" alone would never see another computer's later changes, and a Drive round trip on every tool call would slow every answer. A pull that fails (offline) is recorded and the tools read what is here (§3).
- **Push:** a tool that writes (a notebook, a cell, an inbox decision…) schedules the same debounced push as a page's write (§8, 5 s). When Desktop closes the connection, pending pushes go before the process exits.
- **Pages and tools together:** each context has its own pusher; the per-workspace sync lock (Session A) keeps one sync of a workspace at a time in the process, and Drive's versions guard against everything else (Desktop's second, short-lived process included).
- **Written by:** the extension marks what it writes to Drive as `extension` (the pages: `server`, the CLI: `cli`).
- **Documents:** `documents_list` lists the documents from another computer (`in_drive: true`) and `document_read` fetches one on first read (Session B's machinery; the tools' descriptions now say so). The bench gap of §16.3 remains.
- **No new tools.** Sync state, sign-in, Sync now and conflicts stay in the pages (Settings → App); a tool reporting sync state, and its trim rule, wasn't needed for this.
- **Takes effect with the next extension build.** Tests: `tests/unit/test_drive_mcp.py`, against the stand-in Drive.

Next: the browser (§16.6 item 2).

### 16.8 Session D, step 1 — the browser sees the folder (v0.9, live)

Against real Google Drive, from `http://localhost:5173` (an authorized JavaScript origin of the Web client, with `http://localhost:8000` and the published site's origin): Google Identity Services' token client (`initTokenClient`, scope `drive.file`, a popup, no redirect, no client secret) gave an access token; with it the page listed `SlingologyEIS/` in My Drive, its `workspaces/`, `logs/` and `aircraft/` folders, and downloaded a workspace's `manifest.json` (name and flight count matched the local server's). Drive answered the browser's cross-origin requests directly. So under `drive.file` every client of the Cloud project shares the app's files, and the browser goes straight to the default folder, as v0.5 decided; the Picker stays unneeded.

Still open for Session D: where the Web client's id lives in the published site (it is not secret, but it is the maintainer's), and the access token's one-hour life (renewed through the same token client, without a consent screen while the pilot is signed in to Google).

### 16.9 Session D — the browser, as built (v0.10)

- **One engine, a different transport.** `GoogleDriveBackend` sends every request through one method (`_send`), so error handling (401 refreshes once, 404, 5xx/429 and rate limits as *unavailable*) is shared. `BrowserDriveBackend` (`drive/browser.py`) overrides only `_send`: a synchronous `XMLHttpRequest` from the worker, bytes in and out, header names matched without regard to case. Nothing else in sync, the `LogSource` or the layout knows it is in a browser.
- **Sign-in (§7).** The page signs in with Google Identity Services' token client (`drive.file`, a popup, no client secret) and passes the access token, its lifetime and the account to the worker (`drive_browser_token`); *Sign out* revokes it and forgets it. The token lives only in the worker's memory — a reload asks again. It lasts about an hour; once it has run out (a minute's margin) Drive work waits quietly and the panel says *Sign in again*. A refused token never turns sync off (that is only for access the pilot removed, §14.7): it forgets the token and asks again. After sign-in the open workspace pulls, then pushes.
- **The Web client's id** is in `web/src/lib/googleSignIn.ts` (owner, 2026-12-10). Its authorized origins are the published site and `localhost:8000`/`5173` for development. A build without it shows no Drive panel (`features.drive_sync` off).
- **Pushes (§8).** The worker has no threads, so the page asks every 4 s (`drive_push_pending`), when the engine is idle, for whatever is due — the same 5 s debounce as the server — and for everything on `pagehide`.
- **Gating.** `drive_status`, link, unlink, sync, discover, delete and the pending push run in both hosts; `drive_browser_token` only in the browser; the server's sign-in flow and the aircraft's documents only on the server (`features.drive_browser_sign_in` tells the panel which sign-in to show). In the browser, documents are left alone: neither listed nor fetched.
- **Tests.** The transport's error mapping and header handling against a fake `_send`; the browser host with and without a Web client; the page-run pusher; the panel's browser sign-in, expiry and sign-out. The Pyodide run of the operations tests passes (142).
- **Checked live** by the owner (2026-12-11), on real Drive from `localhost:5173`: signing in from the page, finding the workspaces in Drive, and opening a flight whose log comes from Drive. Not built: renewing the token without the popup; the aircraft's documents in the browser.
