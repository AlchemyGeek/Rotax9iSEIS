# Spec 17 — Drive-Synced Workspaces

**Project:** SlingologyEIS
**Status:** v0.1 — initial draft, capturing the owner's design decisions from a requirements discussion on cross-device sync via the pilot's own Google Drive (2026-12-10)
**Suggested repo path:** `docs/specs/17-drive-synced-workspaces.md`
**Builds on:** Spec 02 (workspace layout, the reference-not-copy log model, export/import), Spec 04 (the `LogSource` abstraction, the three-host model), Spec 14 (Settings → App), Spec 16 (the Claude Desktop extension and MCP server, D17 *Move my workspace*)
**Revises:** Spec 02 (a Drive-backed storage realization alongside disk and OPFS; the workspace registry gains an optional per-workspace sync link), Spec 04 (a third `LogSource` implementation, backed by the Drive API), Spec 14 (Settings → App gains a per-workspace *Sync with Google Drive* control), Spec 16 (the local server and the Desktop/MCP extension share one local auth token instead of authenticating separately)
**Scope:** letting a pilot's own workspace — its configuration, journal, studies, and the logs it references — follow them across the machines they personally use (browser, local server, Claude Desktop/MCP), by syncing through the pilot's own Google Drive account.

**Out of scope / not changed by this spec:** this is not multi-user sharing. Nothing here changes who else can see a workspace — Spec 02's export/import (including Spec 16 D17's *Move my workspace*) remains the only way a workspace crosses between different people's Drive accounts. A workspace received that way is an ordinary new local workspace, exactly as Spec 02 §7 describes, whether or not Drive sync is ever turned on for it.

**Revision history**

| Version | Change |
|---|---|
| 0.1 | Initial draft. Local-file reference model stays canonical (Spec 02 unchanged); Drive is a mirror, never a second master. Per-workspace opt-in sync (§5) — a workspace is never synced just because it exists locally, including one freshly imported from someone else. A single deduplicated log pool in Drive, keyed by the existing content fingerprint (§6), with each synced workspace's Drive folder holding only its manifest and artifacts (baselines, models, insight rules, journal, studies) that reference pool entries — never copies, mirroring the local relationship. `drive.file` OAuth scope with one project-wide client the maintainer registers (§7) — no per-user Google Cloud setup. Local server and the Desktop/MCP extension share one local token file; the browser authenticates separately (§8). Sync runs automatically at open/close/write checkpoints, debounced, with a manual *Sync now* for the one case automation can't anticipate (§9). Conflict handling: optimistic concurrency for artifacts (detect and block, no silent overwrite) and a content-fingerprint check for logs (§10). A newly connected device discovers and pulls every synced workspace's manifest/artifacts automatically; logs stream down lazily, one flight at a time, never as a bulk download (§11). No local cache eviction in v1 — kept simple, revisited if dataset size (e.g. a future fleet workspace) makes it necessary (§11, backlog). Kept distinct from Spec 16 D17 *Move my workspace*, which remains the lightweight, no-Google-account, one-time hand-off for the casual user (§12). Settings → App's existing data-location control (Spec 02 §5.8.1, Spec 14 §5.2) is unchanged — considered and declined making it more broadly hand-editable; no real use case yet (§13). |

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

- **Q1.** Exact local token-store file location/format shared between the local server and the Desktop/MCP extension (§7) — Code's call, following this repo's existing local-state conventions.
- **Q2.** What happens to a workspace's existing Drive copy when the pilot turns sync off for it (§4) — left in place (orphaned but harmless under `drive.file`) or offered for deletion. Needs a decision before Settings' toggle ships.
- **Q3.** De-authorization/revocation flow — if the pilot revokes the app's Drive access (from their Google Account settings, outside the app), what the app should show on its next sync attempt. Not yet designed.
- **Q4.** Whether a workspace's Drive manifest needs any representation for a referenced fingerprint whose local folder has since become unreachable (Spec 02 §5.5's missing-log-vs-unreachable-folder distinction) — likely "no change, the existing rescan/missing handling already covers it," but not yet confirmed against the Drive-specific discovery path.
