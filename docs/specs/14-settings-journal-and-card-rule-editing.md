# Spec 14 — Settings, Journal, and Rule Editing on the Card

**Project:** SlingologyEIS web platform
**Status:** v0.31 — Single mode control help (I023-UI-007). v0.30 — Experimental mode inline help (§7.4, issue #23). v0.29 — Settings gains an **Aircraft** tab for SkyView configuration (§5.4, Spec 19, proposed); v0.28 — a Drive sync is seen from every page and still shown on returning to Settings; v0.27 — the app says which one is running (in the browser, a local server, or started by Claude Desktop) in the header and Settings; v0.26 — the Google Drive panel shows when it is working and what a sync did; v0.25 — Settings → App's Google Drive panel as built: sign-in from the page, the workspace's switch and Sync now, conflicts with Reload, Delete from Google Drive, the aircraft's documents switch, workspaces found in Drive (Spec 17 v0.6); v0.24 — Settings → App gains a per-workspace *Sync with Google Drive* control (Spec 17, proposed); v0.23 — a Journal reversal is confirmed with a button that names it; *Remove filter* is *Delete filter* (owner, Nov 29 2026); v0.22 — J1–J14 confirmed (owner, Nov 25 2026); v0.21 — the Journal redesign as built (Nov 25 2026, for 1.1.1; Spec 03 v0.38, Spec 16 v1.4): §6.4's *As built (v0.21)* table; v0.20 — Journal page redesign: a register of one-line entries grouped by kind in order of consequence, notices first, actions in menus, a research finding as a title and one line (owner's usability review, Nov 25 2026; Spec 03 v0.35, Spec 16 v1.2); v0.19 — Research is shown (Spec 06 v0.5; Q3 closed for good; §6 gains the `study_finding` Journal kind); v0.18 — Log channels: an assignment may mark one value as *not a reading* (§5.3, Spec 01 v0.25, implemented); v0.17 — Q4 closed (live preview in both hosts, 156–211 ms under Pyodide); v0.16 — Storage panel measures space used from the data root, not the browser estimate (Spec 04 v0.7); v0.15 — Settings → App shows a **Storage** panel in the browser host (§5.2.1), for Spec 04 v0.4; v0.14 — Settings → Engine gains **Log channels** (§5.3) for Spec 01 v0.23's general-purpose analog assignments; v0.13 — the Settings changelog is replaced by Journal entries for changed settings (§5, §6.1, §6.3), implemented; the Engine tab's *What's new* waits for Spec 13's generated page. v0.12 — §5.2 (data location in Settings → App) implemented. v0.11: v0.2–v0.5 implemented on `webui` (`ac62b20`…`282631c`; `4839600`…`03c0017`; `c68c145`…`d84ee5d`; `55e6b32`…`dfe88a6`, 2026-10-11/12). v0.6 (tidy-up: §7.5 additions, *Include again* through the exclusion dialog, Settings `n_min` list shows disabled topics) implemented 2026-10-13. **Spec implemented**; remaining follow-ups live elsewhere: Spec 01 revision note (§8), Spec 11 silencing levels, Pyodide preview latency (Q4). §4–§7 decided, §10 open.
**Suggested repo path:** `docs/specs/14-settings-journal-and-card-rule-editing.md`
**Builds on:** Spec 02 (`FleetSelection`, `rules/active.json`, `annotations.json`, app-level vs workspace-level settings §6.4), Spec 03 (§3 principle 6, §4 nav, §5.5 Baselines & models, §5.6 Annotations, §5.7 Settings), Spec 09 (filters, "what would this hide?" preview v0.2, Notes page), Spec 10 (§6.1 rules that do not reflect what runs), Spec 11 (insight layer — paused; three silencing levels, settings shown on the card), Spec 12 (Trends as a change page — recent window, reference pinning)
**Supersedes:** Spec 03 §5.5 (the rule playground as a page) and the part of principle 6 that places all tuning in Baselines & Models
**Baseline reviewed:** branch `webui` at commit `5d029fc` (2026-10-05); `web/src/views/Baselines.tsx`, `Annotations.tsx`, `Settings.tsx`; `insight_rules.json` v1.3; `engines/916iS.json`

**Revision history**

| Version | Change |
|---|---|
| 0.6 | **From implementation of v0.5.** §7.5 table gains the controls found outside it: Reference & Models save (*every metric*), copy filters (*every limit copied*), Journal reversals (scope of the decision undone), Trends shift-history delete (*this metric*). *Include again* uses the same dialog and preview as *Exclude* rather than acting in one click (§7.1). Tail-number grouping is a workspace definition, not a §7.5 decision — it goes to the Settings changelog. §7.3 clarified: the collapsed card applies to every topic that has a card; topics with no card (fixed in engine code) get none; *Enable* closes the open `disabled_topic` entry. Settings `n_min` list shows disabled topics marked *disabled* instead of hiding them (§5.1). Spec 01 note made concrete. |
| 0.7 | ECU leaves the top-level nav (Spec 03 v0.14, Spec 10 D19): its content is now Flight-view CAS event rows and a Trends panel. §4 table, activity grouping and nav sketch updated; acceptance 1 amended. No other change. |
| 0.8 | §7.5 scope caption: the object noun follows the filter target — "this limit" for a limit, "this alert" for a CAS target (Spec 09 v0.18). |
| 0.9 | **Editor leaves the card** (Flight view review, 2026-10-13; Spec 03 v0.16). The topic card's disclosure becomes **read-only** (triggers, current values, met/not met, `enabled` state); one action, *Edit rules…*, opens the editor as a **side panel** over the Flight view, in context (topic + originating flight), with the §7.2 flow unchanged (preview, Apply, Cancel, Reset, scope captions, Journal). *Edit trigger ↓* on an insight card opens the panel directly. The decision that there is no rule list in Settings stands; what moves is only where the inputs render. §7.3 amended. |
| 0.14 | **Log channels** (Spec 01 v0.23 decision 3, 2026-10-17). The Engine tab gains a *Log channels* panel (§5.3) where the pilot assigns a source's raw general-purpose analog inputs to registry channels (e.g. AXIS analog 7 → CO ppm). Nothing is assigned by default; an assignment is a changed setting (§5) with a Journal entry. |
| 0.15 | **Storage panel for the browser host (§5.2.1)** (Spec 04 v0.4, 2026-10-17). Where the data location can't be chosen — the browser's data root is the site's private storage — the App tab answers the same question differently: how much space the data uses, whether the browser has promised to keep it, *Export all workspaces…* and *Delete all data on this device*. Shown or hidden by the host's `data_location` / `persistent_storage_status` features (Spec 03 §6.4). Acceptance 21. Q4's Pyodide half is scheduled (Spec 04 Q8). |
| 0.16 | **Space used comes from the host** (Spec 04 v0.7 probe finding, 2026-10-19). `navigator.storage.estimate()` was stale after deletes on Safari and wrong after a restart on Chrome, so §5.2.1 shows the size of the data root as measured by the host (a `get_storage_usage` operation, both hosts), with the browser's quota figure omitted. The "may be cleared" line is the normal state: `persist()` returned false on both browsers. |
| 0.18 | §5.3: an assignment may declare one sentinel value (e.g. 254 on an AXIS analog input before the sensor reports) that is treated as missing, not as a reading; stored as Spec 02 §6.6's object form; the Journal entry names it ("analog 7 is CO ppm, 254 is not a reading"). Spec 01 v0.25/v0.26. |
| 0.17 | **Q4 closed** (Spec 04 v0.8, 2026-10-19): a rule-edit what-if round trip measured 156–211 ms in the browser host on 58 flights, so the debounced live preview stands in both hosts. §5.2.1: after *Delete all data on this device* the app goes to the first-run state itself. || 0.10 | **Journal is a register, not a log** (2026-10-14). The user wants to know what is *in force*, not what happened. §6 rewritten: one entry per live decision; reversing a decision **removes** its entry (no closed/struck-through entries); re-editing a decision **updates** its entry; the counted effect is **live**, recomputed on open, not a snapshot; the *backfilled* badge goes (imported decisions are ordinary entries); the Settings changelog remains the configuration history and Journal does not duplicate or link into it line by line. §7.1 reversal, §7.2 Apply, §7.3 Enable and acceptance 9/12/17 amended. History survives where it is already kept for other reasons — `LimitFilter.history[]` (Spec 09 §9), the Settings changelog, Spec 12 shift history — not on this page. |
| 0.11 | **From implementation of v0.10** (bd9a268). Two corrections the build got right and the spec had loose: (1) rule-edit entries are **derived** — a topic whose `rules/active.json` differs from shipped has an entry, whether or not the edit was made through the app, and the register is reconciled with its sources on every read (imports decisions without an entry, drops entries whose decision is gone); "upsert on edit" was a weaker statement of the same thing. (2) With one entry per rule there is no "previous value": **Revert and Reset to shipped are one action**, named *Reset to shipped*. §6.1 row, §7.2 step 4 and §7.3 wording aligned. Also recorded: notices a pilot has reviewed stay cleared until the decision is edited again. |
| 0.12 | **Data location in Settings → App (§5.2, proposed;** Spec 02 v0.10 §5.8.1**).** The App tab shows where the pilot's data lives and why (default, chosen, or fixed by the environment), with *Change…* and *Use default location*. The flow states what will happen — move into an empty folder, or use one that already holds data — before anything happens. A move keeps the old copy and says where it is. Local server only. Not an analysis setting, so it is not in the changelog. Acceptance 19. |
| 0.13 | **No Settings changelog; Journal is the one register of what is in force** (2026-10-15). The user wants to know what is in effect now, not what happened. v0.10 made Journal a register of decisions but left changed settings in a separate history list, and the line it drew — Settings changes the computation, Journal holds decisions about results — didn't hold: rule edits already change the computation and are derived Journal entries. Now every setting that changes results and differs from shipped is a derived Journal entry, built the same way as a rule edit (§6.1); Settings marks those values and links to the entry (§5). Display-only settings get no entry. The changelog (`settings_changelog.json`) is no longer written or shown. App upgrades are not decisions: the Engine tab shows the version in effect and its user-facing *What's new* (§5, Spec 13). §6.3 rewritten; §7.5's tail-number note and acceptance 2 updated; new acceptance 20. |
| 0.5 | **From implementation of v0.4 steps 1–3.** A disabled topic's card **stays, collapsed** to one line with *Enable*, uniformly for every topic — as built, the engine returned no result for a disabled topic and its card vanished, leaving Journal as the only way back (§7.3). `margin_min_f` and `consecutive_flights` leave the §7.4 list: they are fixed in engine code, not editable triggers; Code's draft wording kept for when they are. Preview wording adopted as built (§7.2). Spec 01 to note that a disabled topic still returns a topic result carrying `enabled: false` and no analysis. §7.5 scope labelling was not built in the v0.4 run and remains pending. |
| 0.4 | **From implementation of v0.3, and inline help.** Insight card keeps a *jump* to its topic card's open disclosure — one editor, reachable from the insight (§7.3). Engine gap found: `overboost_time`, `map_at_takeoff`, `engine_ecu_inflight`, `limit_exceedances` never read their `enabled` flag; disabling them changed the file and Journal but suppressed nothing — made a guard with a uniform test (§7.3). New §7.4 inline help: when a parameter or section gets help, what it says, where the text lives. New §7.5 scope labelling: every decision control says, before it is touched, whether it applies to this flight or to all flights in the workspace — a trigger edited from one flight's topic card is a workspace rule, and nothing said so until the preview. Acceptance 13–16. `trigger_status` per topic now in the engine contract (Spec 01 to note). |
| 0.3 | **From implementation of v0.2.** Rule editing moves from the *insight* card to the *topic* card (§7.3), so a trigger that never fires can still be edited in context — found live: no trend trigger fires on the 53-flight set, so no trend rule had an entry point. `n_min` is per-trigger in `rules/active.json`, not a global field; §5.1 corrected to show it read-only. Backfilled Journal entries are marked as backfilled and carry no counted effect (§6.1); backfill must be idempotent. Exclusion dialog has one field, reason (§7.1). Q4 part-resolved: 57 ms preview on 53 flights, local-server mode; Pyodide unmeasured. Acknowledge and disable-topic levels stay unbuilt until Spec 11 (§7.2). |
| 0.2 | Q3 decided: Research stays out of the nav until Spec 06 exists (§4, §9 criterion 1). |
| 0.23 | **A reversal's button names it** (owner, 2026-11-29). §6.4 J8: the confirm button under a Journal entry's reversal reads the reversal — *Delete filter*, *Enable*, *Reset to shipped*, *Unpin*, *Delete*, *Remove from Journal*, *Un-acknowledge* — not *Apply to all flights*, which read as re-applying the filter; the scope caption above it still says what it reaches. A limit filter's reversal is *Delete filter* (was *Remove filter*), in the ⋯ menu, that dialog and the filter editor; there is no per-flight removal, so the action and its scope are one. §7.5's *Placement* notes the exception; editing keeps *Apply to …*. |
| 0.22 | **Owner's confirmations** (Nov 25 2026): J1–J14 as built; released as 1.1.1. |
| 0.21 | **As built** (2026-11-25, branch `research-ui`, for 1.1.1; Spec 03 v0.38, Spec 16 v1.4). §6.4 as v0.20 describes it, with the decisions the build made in §6.4's *As built (v0.21)* table (J1–J14): where research findings sit, the glyphs, the one-phrase effects and section totals, how titles are made, the finding's length and first-sentence rule, rewritten findings keeping their dates, the filter manager in place of the list. `get_journal` returns each entry's `title` and `effect.short` (and, for a finding, `finding` and `summary`) and the page's `sections` — the page computes nothing. Verified on a copy of the owner's data root (1 filter, 2 research findings rewritten from their notebooks). Screenshots `journal.png`, `journal-filter-card.png` re-shot. No engine-version change. |
| 0.20 | **Journal redesign** (owner's review of his own Journal, 2026-11-25). The page showed every field of every entry at once in one grey at 12–13 px, and a research finding's *title* was the notebook's whole summary in bold. §6.4 rewritten: change notices first and only when present; entries one line each — kind glyph, title, the live effect as one phrase, date — grouped by kind in order of consequence (limit filters, excluded flights, changed settings and rule edits, disabled topics, pinned reference, annotations, acknowledged insights; the last two collapsed by default), section headers with count and total effect; click expands an entry to value, scope, reason, note, dates and a `⋯` menu with the actions; the kind chips and the *Limit filters* tab go (a search box, the group toggle *by kind / by date / by flight*, *Manage limit filters →* in the filters section); one accent for notices. §6.1: a research finding entry carries the notebook's **title** and a **one-line finding** (`study_finish finding`, else the note, else the summary's first sentence) with the summary behind the expand and a link to the notebook; Spec 16 v1.2 makes `study_finish` write it so. |
| 0.19 | **Research arrives** (Spec 06 v0.5, 2026-11-07). §4: Research is the fourth destination, gated by the host's `research` capability — the condition Q3 set is met. §6: a new Journal kind, `study_finding` ("Research finding"), noted from a study's result with a link back; *Remove from Journal* is its removal action and leaves the study untouched. |
| 0.1 | Initial draft. Activity-based page grouping (§4); Settings as a tabbed section with Baselines & Models demoted into it as **Reference & Models** (§5); Annotations/Notes renamed **Journal** and defined as the decision journal (§6); "In baselines" → "In reference" and exclusion from an insight card (§7.1); the Rules playground retired as a page, rule editing moved to the insight card with the fleet-wide preview shown before apply (§7.2). |
| 0.24 | **Drive sync control** (Spec 17 v0.1, proposed, 2026-12-10). Settings → App gains a per-workspace *Sync with Google Drive* toggle, beside the existing data-location control (§5.2, unchanged). Off by default for every workspace, including one just imported or received via *Move my workspace* (Spec 16 D17) — sync is never implied by how a workspace was created. Turning it on authenticates if needed and performs an initial sync. Not an analysis setting; no Journal entry (same treatment as the data-location control, §5.2's note: "Not an analysis setting, so it is not in the changelog"). |
| 0.25 | **Google Drive panel as built** (Spec 17 v0.6 §16, Session B, 2026-12-10). Settings → App, below Data location, only where `features.drive_sync` is on (the local server; the browser shows nothing). *Sign in with Google* starts the consent flow in the server and polls until the browser is done (a link to the consent page if no browser opens; Cancel stops waiting); *Sign out*; "isn't set up on this computer" when no OAuth client is found. **This workspace:** *Sync this workspace with Google Drive* (never on by itself — not by import, not by Move my workspace), last sync, changes not in Drive yet, the last failure in words, *Sync now*, why sync is off when it is (turned off here / access removed / deleted in Drive / deleted from this computer), *Delete from Google Drive…* showing what would go — documents, logs no other synced workspace uses, shared logs kept — and that other computers keep their copies. **Conflicts** (the workspace's, the aircraft's, the documents'): named as the pilot knows them ("The aircraft's notes"), both copies kept, *Reload from Google Drive* with a line that the change must be redone. **This aircraft:** *Also sync this aircraft's documents*, with what this computer would upload (count and size) before it is on; when on, how many are in Drive and fetched here; *Delete documents from Google Drive…*. **Workspaces in your Google Drive:** *Find workspaces in Google Drive* and each one's status. Uses the existing panel styles and theme colours. |
| 0.26 | **Drive panel: working, then done** (owner's usability feedback, 2026-12-10). Greyed-out controls alone didn't say a sync was running. While any Drive action runs, the panel shows a strip at its top — a turning ring and what is happening ("Syncing with Google Drive…", "Turning sync on — sending this workspace to Google Drive…"), and after 3 s how long it has taken, with a bar sweeping along its foot and a soft pulse (both still under *reduce motion*), shown for at least 0.9 s so a quick sync is seen rather than flickering; the button pressed says so too (*Syncing…*). When it finishes, a line says what happened: for a sync, what was sent (changes, logs) and received (changes, flights added or removed elsewhere), or "already up to date", and any conflicts to look at. |
| 0.27 | **Which app is running** (owner, 2026-12-10). The same pages run three ways — in the browser, on a local server (`slingology-eis serve`), and on the server Claude Desktop's extension starts — and nothing said which. `get_capabilities` gains `runtime`: `browser`, `local_server` or `claude_desktop` (the extension's pages server says so when it starts; an older server that doesn't say is a local server). The header shows a small label after the lockup on every page — *In browser*, *Local server*, *Claude Desktop* — whose tooltip is the full sentence; Settings → App's About and Settings → Engine's About line say *Runs* in this browser (nothing installed, data in the browser's storage) / on this computer — the local server / on this computer — started by Claude Desktop's extension. Spec 04 v1.4 §9.8. |
| 0.28 | **A sync outlives the page** (owner's testing, 2026-12-11). Leaving Settings mid-sync never stopped the sync — it runs in the engine — but the panel forgot it: coming back showed it idle with *Sync now* enabled, and what the sync did was lost. What Drive is doing (the action and when it began, what the last one did, the last failure) is now kept by the app rather than the panel: on returning, the working strip is still there with its elapsed time, then the summary. While any Drive action runs, the header shows a small *Google Drive…* indicator with a turning ring beside the app label, on every page; its tooltip says what is happening and it links to Settings → App. Only the action that started the strip clears it. Web only. |
| 0.31 | Rename the mode control and retain its qualification disclosure (§7.4). |
| 0.30 | Register the experimental mode explanation on the Flight timeline (§7.4). |
| 0.29 | **Aircraft tab** (Spec 19 v0.8, issue #7, 2026-12-17; proposed). New §5.4: import SkyView `.dfg`/`.sfg`, list configurations, assign them to ranges of recordings; a changed assignment is a §5 changed setting with a Journal entry. Shown only when the workspace has a SkyView recording or a configuration. Garmin-only workspaces see no change. |

**Note on numbering:** 06 stays reserved for Research mode. 11 (insight layer), 12 (Trends as a change page) and 13 (documentation system) exist as drafts outside this branch.

---

## 1. Purpose

The Baselines & Models page asks "How are my baselines built, and can I fix one that's wrong?" (Spec 03 §5.5). Evaluated against who actually opens it and what they find there, it does three unrelated jobs — governs the reference, hosts the rule playground, and shows read-outs that belong to other pages — and it does them for a user who has already had the baseline numbers shown to them on the Flight view analysis line and on Trends. A casual pilot gets the value of baselines without ever visiting the page.

This spec puts each of those jobs where a pilot would look for it, under one organising rule: **Settings holds what changes the computation; Journal holds what the user has decided about the results.** It also closes a workflow gap found on the way — a pilot cannot exclude a flight from the insight that made them want to — and decides where rule thresholds are edited now that the playground's page is gone.

## 2. Scope and boundaries

| This spec owns | Owned elsewhere |
|---|---|
| The grouping of top-level destinations by activity (§4) | Each view's own content: Flights (Spec 03 §5.1), Flight view (§5.2), Trends (Spec 12) |
| Settings as a section, its tabs and what each holds (§5) | The settings' *values and semantics*: `outlier_z_threshold`, `n_min` (Spec 01 §8.4), recent window and pinning (Spec 12), engine overrides schema (Spec 02 §6.4) |
| Journal: what it lists, how entries are created, reviewed and reversed (§6) | Each decision's engine behaviour: filters (Spec 09), silencing levels and markers (Spec 11), annotations (Spec 01 R3) |
| The user-facing term "reference", and the exclusion workflow from an insight card (§7.1) | Membership vs contribution, `FleetSelection`, rescan (Spec 02 §5.1, §6.3) |
| Where a rule is edited and what the user sees before applying (§7.2) | Which rules exist and whether they run (Spec 10); the rule schema (Spec 01, `insight_rules.json`) |

**Non-goals:** designing Research mode (Spec 06, reserved) — §4 only fixes where it sits and that it needs a path out; designing engine overrides; changing any threshold or default; mobile phone layout (Spec 04's tested scope stands).

## 3. Definitions

- **Reference** — user-facing word for what a flight is compared against: the personal baseline (mean, σ, n) for a metric, built from the contributing flights, stratified where the metric is, and either rolling or pinned (Spec 12). "Baseline" remains the internal term (`baselines.json`, Spec 09 frozen baselines, function names).
- **Contributing flight** — a workspace member whose metrics feed the reference. Membership is decided by folders (Spec 02 §5.1); contribution is the only in-app selection.
- **Decision** — a user action that changes what is *shown* without changing what is *computed*: acknowledging an insight, filtering a limit, disabling a topic, editing a rule, annotating a flight. Excluding a flight is also a decision, though it does change the computation (§7.1 explains why it lives in both places).
- **Preview** — the fleet-wide consequence of a pending change, computed before it is applied: insights added, removed, or changed in severity, with the flights concerned.

## 4. Destinations by activity

Pages are grouped by **what the user is doing**, not by who the user is. There is no "advanced" area: the same pilot is casual on one day and investigating a worrying trend the next, and an "advanced" drawer collects everything with no internal logic while teaching the casual user that its contents are not for them.

| Activity | Shape | Destinations |
|---|---|---|
| Fly and look | read, every flight | Flights · Flight view · Trends |
| Decide about results | act in context, review later | **Journal** (§6) |
| Investigate | iterate, produce a finding | Research (Spec 06, reserved) |
| Configure the computation | set, rarely revisit | **Settings** (§5), from the gear icon |

Nav shell (replaces Spec 03 §4's sketch):

```
[Logo]  [Workspace: N117ZS ▾]   Flights   Trends   Journal   ⚙
```

Four everyday destinations, Journal beside them, Settings behind the gear. Baselines leaves the top level. Research is **shown** since Spec 06 v0.5 (v0.19; Q3's condition met), gated by the host's `research` capability, a distinct destination with a defined path *out*: a finding becomes a Journal decision or a Settings change carrying provenance ("filter created from Research task #4"), per Spec 03 principle 6's Explore → operational path.

## 5. Settings

Settings becomes a section with tabs. It holds everything that changes what the engine computes, split as Spec 02 §6.4 already splits the files.

| Tab | Contents | Source |
|---|---|---|
| **Engine** | Active engine profile and version; the OM limits it ships, read-only, with phase-aware suppression shown per limit; engine overrides when designed (`reason`/`source` mandatory); **Log channels** (§5.3, v0.14) | `engines/<model>.json`, `engine_overrides.json`, `WorkspaceSettings.channel_assignments` |
| **Aircraft** (v0.29) | SkyView configuration and its applicability (§5.4, Spec 19); shown only when the workspace has a SkyView recording or a configuration | `aircraft_config.json` (Spec 02 §6.9) |
| **Reference & Models** | §5.1 | `FleetSelection.baseline_config`, `baselines.json`, `models.json` |
| **App** | Units; last active workspace; workspace export and import (Spec 02 v0.11 §7; anonymise-on-export default removed); platform notes (Safari folder re-pick); data location (§5.2, local server only, v0.12) or Storage (§5.2.1, browser only, v0.15) | app-level settings; the location file (Spec 02 §5.8.1) |

~~The three tabs share **one changelog**~~ — removed in v0.13. A pilot asking "why does this flight look different?" wants what is in effect now, and that has one home: Journal (§6).

- **Changed settings are marked.** Every setting that changes results and differs from its shipped value shows the shipped value beside it and links to its Journal entry (§6.1). *Reset to shipped* is available in both places.
- **Which settings count.** Those that change what the engine computes or reports: the Reference & Models fields held in `FleetSelection.baseline_config` — global `outlier_z_threshold`, per-metric overrides, the recent window, the OM-margin fraction, per-metric band kind — and engine overrides once designed. Display-only settings (units, workspace reopened on launch, anonymise-on-export default, chart presets) change nothing about results and get no entry. Pins, exclusions, filters and rule edits are already Journal entries of their own.
- **App upgrades** are not decisions, so nothing is in force to list. The Engine tab shows the engine version in effect and the user-facing *What's new* for it (Spec 13's generated page); Sync's re-analysis prompt (Spec 03 §5.1) is the signal that a new version changed results.

### 5.1 Reference & Models

**Question answered:** "What is my engine being compared against, and how is that built?"

Presented as what the engine is compared against, grouped by metric, with controls inline and tables one click deep. It is a control-and-provenance surface, not a report.

| Panel | Contents | Control |
|---|---|---|
| Contributing flights | "23 of 26 flights contribute · 3 excluded", excluded flights listed with reasons | Links to Flights filtered to excluded; no list of its own (Spec 03 v0.6). **Rebuild reference** stays an explicit action |
| Comparison | global `outlier_z_threshold` (default 2.0), per-metric overrides where set; `n_min` shown per trigger, read-only (it lives in `rules/active.json` and is edited on the topic card, §7.3); disabled topics listed and marked *disabled*, not hidden (v0.6) | `outlier_z_threshold` editable; "reset to shipped" |
| Window | recent window — last 10 engine hours with ≥ 5 flights, capped at 15 (Spec 12) | editable within Spec 12's bounds |
| Reference per metric | rolling or **pinned** at a date/engine-hour, with the pin's reason (Spec 12) | pin / unpin per metric; Spec 09 filters keep their own frozen reference, shown read-only here with a link to the filter in Journal |
| Stratification | which metrics stratify by DA band, which by OAT band, and the band edges | read-only in v1 (bands are research-paper §6.2 constants) |
| Models | fitted models — takeoff MAP vs PA/OAT: R², n, residual SD, last refit | refit; link to the Trends residual panel (Spec 12 v0.3) |

What is **not** here: baseline values as the page's main content (they are on cards and Trends); per-topic rule editing (§7.2); limit filter management and drift (Journal, §6).

### 5.2 Data location (App tab, v0.12)

**Question answered:** "Where is my data, and can I put it somewhere else?" The behaviour is Spec 02 §5.8.1; this section is only how it shows.

- **Shown:** the data root's full path, and how many workspaces it holds. One line says how the path was chosen: *Default location*, *Chosen by you*, or *Set by the environment (SLINGOLOGY_EIS_HOME)*. A note says log folders stay where they are.
- **Change…** opens a path field, the same control as Add folder (Spec 03 §5.1). Once a path is entered, the panel says what will happen before anything does. It's one of:
  - *Move your data here*, with the number of workspaces and the size to copy.
  - *Use the data already here*, with the number of workspaces it holds and a note that the current data stays where it is.
  - The reason it can't be used (Spec 02 §5.8.1's refusals).

  The confirm button names the action: **Move data** or **Use this location**.
- **During a move:** progress, like a scan's. The rest of the app is unavailable until the move finishes, as it would be during a switch of workspace.
- **After a move:** "Your data now lives in …. The previous copy is still in …; you can delete it once you're happy." The app never offers to delete it.
- **Use default location** appears only when a location has been chosen. It runs the same flow against the default folder.
- **Fixed by the environment:** path and source are shown; *Change…* and *Use default location* are not.
- **Missing location:** if the chosen location can't be reached at launch, the app opens on a notice in place of every page, not just this tab. The notice names the folder and offers *Try again* and *Choose another location*, the latter opening this flow.
- **Not a Journal entry:** the data location changes where results are kept, not what is computed (§5), so it has no entry (v0.13; was: not in the changelog).
- **Browser mode:** the section isn't shown (Spec 02 §5.9); §5.2.1 takes its place.

### 5.2.1 Storage (App tab, browser host, v0.15)

**Question answered:** "Is my data safe on this device, and how do I keep a copy?" Shown when the host reports `persistent_storage_status` and not `data_location` (Spec 03 §6.4).

- **Shown:** space used by all workspaces — measured by the host walking the data root (`get_storage_usage`, v0.16; the browser's `estimate()` is not shown, it proved unreliable), per workspace on expand — and one line: *The browser has agreed to keep this data* or *The browser may clear this data if space runs low — export a copy to be safe*. A note says logs stay in the pilot's own folders and are never stored here.
- **Export all workspaces…** runs Spec 02 §7.2's export for each workspace in turn, one file each.
- **Delete all data on this device** removes the data root after a confirmation that names the number of workspaces, then takes the app to the first-run state itself (no reload needed — v0.17). It never touches log folders.
- **Not a Journal entry**, for the same reason as the data location.
- The one-time durable-storage request happens when the first workspace is created (Spec 02 §9), not from this panel; the panel only reports the outcome.

### 5.3 Log channels (Engine tab, v0.14)

**Question answered:** "My avionics log a channel the app doesn't know the meaning of — what is it?"

Some sources (Garmin AXIS today) write general-purpose analog inputs under generic names; what they carry is wired per aircraft — CO ppm on one, a backup bus voltage on another. The app never guesses (Spec 01 §6.5). This panel is where the pilot says.

- **Shown:** one row per raw general-purpose channel seen in any log of the workspace (`gp_analog_3`, `gp_analog_7`, …), with the source that logs it, the value range observed, and its assignment — *Not assigned* (default) or a registry channel name with its unit. Rows appear only once a source logging such channels is in the workspace; a G3X-only workspace shows the panel with *No general-purpose channels in this workspace's logs.*
- **Assigning:** a picker listing registry channels the source does **not** log natively (so `co_ppm` is offered for an AXIS log, `rpm` is not), plus *Not assigned*. A one-line inline help (§7.4) explains that the meaning comes from the aircraft's EIS configuration and that an unassigned channel stays viewable under its raw name.
- **Not a reading (v0.18):** beside the picker, an optional *Ignore value* field for one sentinel the input emits when the sensor isn't reporting (the AXIS analog inputs read 254 for the first seconds after boot). Rows with that value become missing under the assigned name; the raw channel keeps them. Inline help gives the AXIS example. The Journal entry states it: *Log channels — analog 7 is CO ppm, 254 is not a reading (AXIS card, Aircraft log)*.
- **Scope label (§7.5):** *All flights in this workspace.*
- **Effect:** the assigned channel appears under its registry name in charts, the channel picker and any CAS co-active readings (Spec 01 §8.6); the raw name disappears from the picker for that channel. Flights whose logs carry the raw channel become *Needs re-analysis* (Spec 02 §8); Sync asks before re-running (Spec 03 §5.1).
- **Changed setting:** an assignment differs from the shipped value (none), so it carries the §5 marker, a Journal entry *Log channels — analog 7 is CO ppm (AXIS)*, and *Reset to shipped* (clears it).
- **Export:** assignments travel with the workspace (Spec 02 §7.1), so a recipient sees the same channel names.
- **Not here:** renaming or re-uniting native channels; engine overrides (their own row when designed); Research-mode channel definitions (Spec 06).

### 5.4 Aircraft (v0.29, Spec 19)

**Question answered:** "How is this aircraft's engine wired, and which recordings does that apply to?"

Shown only when the workspace has a SkyView recording or an imported configuration.

- **Import:** *Add configuration…* takes the `USER_CONFIG.dfg` and `SENSOR_CONFIG.sfg` of one export together (Spec 19); one alone is refused, asking for its companion. The export time is the file's if stated, else entered by the pilot (the file's modified time may be offered as a default to confirm). Only the engine/sensor subset is kept (Spec 19 §3); the page says so in one line. In a workspace with more than one aircraft group, the import asks which aircraft. Problems found (unknown sensor, user calibration present) are listed on the configuration as codes.
- **Configurations:** one row per distinct configuration (Spec 19 `config_id`), with its export time and what changed from the previous one (e.g. *fuel pressure: KAV V2 150PSI → KAV V2 150PSI DIFF*).
- **Recordings:** each recording's applicability — bracketed, confirmed, unknown, conflicting (Spec 19 §5). The pilot can assign a configuration to recordings chosen as a range (stored as that set; a recording added later is not included) or clear an assignment.
- **Changed setting:** an assignment carries the §5 marker and a Journal entry *Aircraft configuration — <configuration> applies to <range>*; *Reset* clears it.
- **Not here:** editing a configuration; engine limits (Engine tab); Log channels (§5.3).

## 6. Journal

The Annotations page (Spec 03 §5.6; "Notes" in Spec 09 and in conversation) is renamed **Journal** and redefined. It is the user's **register of decisions in force**: every decision (§3) is created somewhere else in the flow — on a card, in Flights, in the editor panel, from a Research task — and is listed here while it stands, for review, editing and reversal. Journal creates nothing itself except a free-text annotation.

**Register, not log (v0.10; reconciled v0.11).** An entry exists exactly as long as its decision does, and the register is **derived from its sources** — `filters.json`, `rules/active.json` against shipped, exclusions, pins, annotations — and reconciled with them on every read, so a decision made or undone by any path (the app, a CLI, a hand edit) is reflected without a separate write. Reversing a decision (removing a filter, enabling a topic, including a flight again, reverting a rule, unpinning, deleting a note) **removes** the entry. Re-editing a decision **updates** its entry in place — a filter edited three times is one entry showing its current values. The page never shows closed, struck-through or superseded entries, and never shows a sequence of changes to one decision. History is not Journal's job, and since v0.13 there is no separate configuration history either: filter history stays in `LimitFilter.history[]` (Spec 09 §9), reference history in Spec 12's shift history.

### 6.1 Entries

| Kind | Created from | Updated by | Removed by |
|---|---|---|---|
| Acknowledged insight (one insight, one flight) | insight card | — | un-acknowledge on the card or here |
| Limit / alert filter (Spec 09) | Events row, insight card | editing the filter (preview first) | removing the filter |
| Disabled topic | topic card, editor panel | — | *Enable* |
| Rule edit (§7.2) — derived: exists while `rules/active.json` differs from shipped for the topic | editor panel (or any edit of the active rules) | a further edit of the same rule | *Reset to shipped* |
| Changed setting (v0.13) — derived: exists while a results-affecting setting (§5) differs from shipped; one entry per setting, per-metric overrides one entry per metric | Settings → Reference & Models (or any edit of `baseline_config`) | a further edit of the same setting | *Reset to shipped*, here or in Settings |
| Flight excluded from reference (§7.1) | insight card, Flights row, Flight view header | editing the reason | *Include again* |
| Reference pinned (Spec 12) | Trends, Reference & Models | re-pinning | *Unpin* |
| Annotation (free text on a flight, event or time) | any card, Events row, Trends time axis (Spec 12 v2), Journal | editing the text | deleting it |
| Research finding (v0.19; v0.20) — the notebook's title and a **one-line finding** (`study_finish finding`, else its note, else the summary's first sentence), the summary behind the expand, a link to the notebook | `study_finish journal` (Spec 16) | finishing the notebook again | *Remove from Journal* (the notebook keeps its result) |

Each entry carries: what the decision is **now** (current values; for a rule edit, the current value and the shipped default), where it applies (link to the flight, limit, topic or metric), the reason/note, when it was made and last changed, and its **live counted effect** — recomputed when the page opens, not stored: "suppressing 9 events on 6 flights", "removing 11 insights on 9 flights", "excluded: changes 2 verdicts". A decision whose live effect is zero is shown with that fact ("currently suppresses nothing"), which is itself the cue to remove it.

**Imported decisions.** Decisions that predate `journal.json` (existing filters, exclusions, pins) are imported once, as ordinary entries dated to the import. No *backfilled* badge: with live effects there is no missing "before" state to apologise for. Import is idempotent, keyed on the source record.

### 6.2 Change notices

Oct 4 principle 3 — the system's job is to tell the user when something changed in their operations. Journal is where those notices live, on the live entry: a filter whose reference has drifted (Spec 09 §8), an excluded flight whose exclusion no longer changes any verdict, a pinned reference now older than the recent window, a decision whose live effect has fallen to zero. Each notice sits on its entry with the same preview-and-apply controls as the original decision, and clears when the decision is edited, confirmed or removed. "Effect has grown since made" is no longer a separate notice: the live effect on the entry says so.

### 6.3 Journal and Settings (v0.13)

**Journal answers one question: what is in force now that makes my results differ from the shipped app?** Decisions about results (filters, exclusions, acknowledgements, disabled topics, pins, annotations) and changed settings (rule edits, Reference & Models values) are all entries, derived from their sources and removed when reverted. **Settings is where settings are edited**; it marks changed values and links to their entries, and keeps no history. The v0.10–v0.11 split — Settings for what changes the computation, Journal for decisions about results, with a changelog for history — is withdrawn: the line didn't hold for rule edits, and the question it served (history) isn't one the user asks.

### 6.4 Layout (v0.20)

**The page answers one glance: what is in force, and does anything need me?** Then it lets the user open an entry.

1. **Needs a look** — change notices (§6.2), first, as a short distinct block (the page's one accent colour), one line each: what drifted and its single action. Absent when there are none; no empty header.
2. **Entries, one line each, grouped by kind** in order of consequence: *Limit filters · Excluded flights · Changed settings and rule edits · Disabled topics · Pinned reference · Annotations · Acknowledged insights*. A section header carries its count and a total effect in one phrase (*4 filters · hiding 212 events on 50 flights*); filters, exclusions and settings are open by default, annotations and acknowledgements collapsed (an empty section is not shown; a Journal with only acknowledgements shows them open). A line is: kind glyph · **title** (body size, regular weight) · the live effect as one secondary phrase (*184 events · 50 flights*; a hollow dot and grey when zero — the cue to remove) · date, right. Click expands the entry in place: current value (mono — the only mono on the page), where it applies, the reason and note in quotes, made / changed, and a `⋯` menu with *Edit*, the kind's reversal (*Delete filter*, *Include again*, *Enable*, *Reset to shipped*, *Unpin*, *Delete*, *Remove from Journal*) and the §7.5 scope caption with the original preview. A research finding's line is the notebook title and the one-line finding; its expand shows the summary and *Open the notebook*.
3. **Controls**: a search box (title, reason, note, flight) and the group toggle — *by kind* (default) · *by date* · *by flight* (as Flights). The kind chips and the *Limit filters* tab are gone; the filters section header links *Manage limit filters →* (Spec 09's editor).
4. **Type**: titles at body size, secondary text one step down and one grey, dates in that grey (not mono), nothing under 13 px; about two lines per entry collapsed.
5. An empty Journal says so in one line.

**As built (v0.21).** Verified in server mode on a copy of the owner's data root and on the synthetic docs root, and in browser mode headless. Decisions the build made:

| # | Decision |
|---|---|
| J1 | **Order**: *Limit filters · Excluded flights · Changed settings and rule edits · Disabled topics · Pinned reference · Research findings · Annotations · Acknowledged insights*. Research findings (not placed by v0.20) sit after the pinned reference and are open by default. **Confirmed** (owner, Nov 25 2026). |
| J2 | **Glyphs**, one per kind, in the grey, with the kind's name as the tooltip: ⊖ limit filter · ⊘ excluded flight · ≠ changed setting and rule edit · ○ disabled topic · ⌖ pinned reference · ▤ research finding · ❝ annotation · ✓ acknowledged insight. **Confirmed** (owner, Nov 25 2026). |
| J3 | **The effect as one phrase**, computed by the engine (`effect.short`): *9 events · 6 flights* / *hides nothing*; *11 insights · 9 flights* / *removes nothing*; a rule edit or setting *+1 insight · 1 flight*, *−3 insights · 2 flights*, *no change*, with *· k Trends metrics* when it moves Trends; *topic off*; *changes 1 verdict* / *changes no verdict*; a pin *N flights · pinned date*. Zero effect is grey with a hollow dot. A finding's line shows the finding where the others show the effect. **Confirmed** (owner, Nov 25 2026). |
| J4 | **Section totals** count each flight once across the section's entries: *1 filter · hiding 193 events on 51 flights*, *1 flight · changing no other flight's verdict*, *2 changed · changing insights on 3 flights*, *1 topic off · removing 11 insights on 9 flights*, *2 metrics pinned*, *2 findings*, *3 notes*. Computed by the engine (`sections`). **Confirmed** (owner, Nov 25 2026). |
| J5 | **Titles** are the engine's (`title`): a filter, its limit's label; a rule edit or disabled topic, the topic's title; a setting, its label; a pin, the metric's name; an annotation, its note's first line; a finding, the notebook's name. **Confirmed** (owner, Nov 25 2026). |
| J6 | **Open and folded**: annotations and acknowledged insights start folded, the rest open; a Journal with a single section shows it open whatever its kind; an empty section is absent. A search opens every section it matches in; a search that matches nothing says so in one line. **Confirmed** (owner, Nov 25 2026). |
| J7 | **By date** groups by the day of the last change, newest first; **by flight** groups flight-scoped entries under the flight's date and route and the rest under *Whole workspace*. **Confirmed** (owner, Nov 25 2026). |
| J8 | **A line** expands in place (one at a time is not enforced); the entry a link focuses (`?entry=`) opens expanded. The `⋯` menu holds *Edit*, the reversal (*Delete filter*, *Include again*, *Enable*, *Reset to shipped*, *Unpin*, *Delete*, *Remove from Journal*, *Un-acknowledge*) which first shows its scope caption and what it would change, and *Open the notebook* for a finding. **Confirmed** (owner, Nov 25 2026). |
| J9 | **Expanded**: the value in mono; the effect as a sentence; the scope caption with a link to where the decision applies; reason and note in curly quotes; *made … · changed …*. A finding shows its notebook's summary and *Open the notebook*. **Confirmed** (owner, Nov 25 2026). |
| J10 | **Notices**: the *Needs a look* block (the page's one accent) lists each notice with *Keep it*, or *Review the filter →* for a breached or drifting filter; the line it belongs to carries a small dot in the same accent. **Confirmed** (owner, Nov 25 2026). |
| J11 | **Manage limit filters →** replaces the list with Spec 09's filter manager and *← Back to the Journal*; it is the URL's `?filters=1`. **Confirmed** (owner, Nov 25 2026). |
| J12 | **The finding**: one sentence, whitespace collapsed, at most 240 characters (longer is refused, `BAD_PARAMS`). Without one, the note; else the summary's first sentence — its first line, cut at a full stop outside brackets and followed by a capital or the end of the line, so a citation's *Ed. 0 Rev. 1, p. 30* doesn't cut it. **Confirmed** (owner, Nov 25 2026). |
| J13 | **Rewritten findings**: on every Journal read, each finding entry's line and its notebook name are re-derived from the notebook; the entry keeps its dates (a rewrite is not a change the owner made). A notebook no longer there leaves its entry as it was. **Confirmed** (owner, Nov 25 2026). |
| J14 | **Type**: nothing under 13 px on the page; titles at body size, the rest one step down in one grey; the page's only colour is the notices' accent. **Confirmed** (owner, Nov 25 2026). |

## 7. Workflows

### 7.1 Excluding a flight from the reference

**Terminology.** "In baselines" (Flights column), "Included in baselines / Excluded (reason)" (Flight view header) and "Fleet selection" (Baselines) become **"In reference"**, **"Contributes to reference / Excluded from reference (reason)"**, and **"Contributing flights"**. No internal name changes.

**Three entry points, one outcome.**

- **From an insight card** (new). Any insight that compares against a reference — `baseline_deviation`, outlier, `trend` — offers *Exclude this flight from reference →*. A small dialog takes the reason (required) — one field, since `FleetSelection.excluded` stores one string. This is the entry point most pilots will use: they are looking at the flight that is wrong, and the reason is in front of them.
- **From Flights** (exists). The "In reference" toggle on the row, same dialog.
- **From a Trends point.** Click-through to Flight view, then the card action. No exclusion directly from the chart, so the reason is always given with the flight in view.

**After confirming:** the reference recomputes (explicit rebuild, or the pending-rebuild banner if rebuild is deferred — Spec 03 principle 3); the Flight view header shows the new state; a Journal entry is written; every insight on other flights whose verdict changed because the reference moved carries a **"reference changed"** marker (Spec 11), and Trends' change summary notes the recomputation (Spec 12).

**Reversal:** *Include again* from the Flights toggle, the Flight view header, or the Journal entry — through the same dialog and preview as *Exclude* (v0.6), since it has the same consequence in reverse. The Journal entry is removed (§6, v0.10).

**Not offered:** bulk exclusion by rule ("all flights under 20 minutes"). That is membership, and membership is folders. An excluded flight is still analysed and still shows its own insights; it only stops shaping other flights' reference.

### 7.2 Editing a rule on the card

The Rules playground is retired as a page. Its reason to exist — seeing the fleet-wide consequence of a threshold change *before* committing to it — is kept and moved to where the decision is actually made: the insight card. The user must see the implication of a decision before applying it, and must not have to leave the flight to do so.

**Edit flow**

1. The card shows the setting that produced the insight, e.g. *trend · R² ≥ 0.5 · n ≥ 10* (Spec 11: observation insights ship on by default with their settings on the card). From v0.3 the same edit is available on the topic card whether or not an insight fired — §7.3.
2. The user changes a value inline.
3. Before anything is applied, the card shows the **preview** across the workspace, computed by the existing `whatIfRules` path (`evaluate_insights` against every contributing flight):
   *"On your 42 flights: 4 changes (1 newly flagged, 3 cleared, 0 changed severity)"* — counts are flights, not insights; affected flights are linked. While computing, the card says so rather than promising an instant answer (Pyodide mode, large workspaces).
4. **Apply** writes `rules/active.json` — still one workspace-wide copy (Spec 03 Q2), never a per-flight rule — and a Journal entry showing the rule's current value against the shipped default (a further edit updates the same entry; *Reset to shipped* removes it, §6 v0.10). **Cancel** discards. **Reset to shipped** is offered per rule in the editor panel and from the Journal entry; it is the only reversal of a rule edit — there is no separate *Revert* to a previous value (v0.11).

**Same shape for silencing**, scaled to scope (Spec 11's three levels): acknowledge → "this card only"; filter → "suppresses 7 events across 5 flights"; disable topic → "removes 11 insights across 9 flights". One pattern, learned once, for every decision that changes what is shown. Only the filter level exists today (Spec 09); acknowledge and disable-topic arrive with Spec 11 — Journal shows their kinds empty until then, never fabricated.

**Reverse path.** When a later flight carries a "rule changed" or "reference changed" marker, the card shows what changed, when, and the reason given, and offers the decision's reversal with the same preview — *Reset to shipped* for a rule change, *Include again* / *Unpin* for a reference change (v0.11: the marker's action is the Journal entry's removal, not a separate undo).

**What moves where**

| From Baselines & Models (today) | To |
|---|---|
| Per-topic trigger editing with live diff | Topic card on Flight view (§7.3), including the insight card when one fired |
| Global `outlier_z_threshold` | Settings → Reference & Models (`n_min` stays per trigger, edited on the topic card) |
| "Reset to shipped defaults" (all rules) | Settings → Reference & Models |
| Limit filter drift read-out | Journal change notices (§6.2) |
| Fleet selection summary | Settings → Reference & Models, "Contributing flights" |
| Engine overrides placeholder | Settings → Engine |
| Fleet-wide rule browser, systematic tuning across many thresholds | Research, when designed. Not a v1 need: a contributor validating a rule change before a PR is doing research |

**Guards**

- A rule the engine never evaluates must not be editable. Spec 10 §6.1's removals (`flight_phase_mix`, `egt4_elevation`) and the `map_at_takeoff` config fix land before or with this spec.
- The preview counts insights by (`rule_id`, `severity`) per flight, as the playground's diff does today; a change in analysis-line wording alone is not a change.

### 7.3 Editing a rule on the topic card (v0.3)

**Problem found in implementation.** An insight card exists only once its trigger has fired. A trigger that never fires — today, every `trend` trigger, since no metric reaches R² ≥ 0.5 on the real flight set — has no card and therefore no entry point. The retired playground could edit any rule; the insight card cannot.

**Decision.** The edit affordance lives on the **topic card** in Flight view's Analysis section, which exists for every topic on every flight (Spec 03 §5.2: the analysis line is always present, the insight line conditional). The insight card is the topic card with an insight; the edit is the same control in both states. Settings gains no rule list — a trigger threshold decides what is *shown*, so it is a decision made where results are shown, not configuration.

**Topic card, disclosed detail (amended v0.9).** The card keeps its analysis line. A disclosure ("triggers") opens the topic's triggers with their current values and, per trigger, whether it was met on this flight and by how much — e.g. *trend · R² ≥ 0.5 · n ≥ 10 — not met: R² 0.30 over 23 flights* — and the topic's `enabled` state. **Nothing on the card is editable.** One action, **Edit rules…**, opens the rule editor panel.

**Rule editor panel (v0.9).** A side sheet over the Flight view, opened from a topic card or from an insight card's *Edit trigger ↓*. It carries the topic, the originating flight and the current rule set. Each value is editable with the §7.2 flow unchanged: preview before apply (fleet-wide, the originating flight highlighted), Apply writes `rules/active.json` and a Journal entry, Cancel discards, Reset to shipped per rule; the `enabled` toggle is here too. Every control carries its §7.5 scope caption. Closing the panel returns to the card at the same scroll position. The panel is the one editor; no inputs are rendered anywhere on the Flight view outside it. Why: the Flight view is a reading surface for every pilot; the editor is a mode a researcher asks for (Spec 03 principle 6). v0.3's reason for editing from the card — a never-firing trigger needs an entry point — is unchanged, since the panel is opened from that card.

**Scope.** All trigger types (`threshold`, `baseline_deviation`, `trend`, structural conditions where only severity is editable) and the topic's `enabled` flag, which is the same thing as Spec 11's disable-topic level and reports its scope before apply like any other edit. Topics whose rules the engine does not evaluate are not shown (§7.2 guards).

**One editor, reachable from the insight (v0.4, amended v0.9).** The editor panel is rendered once. The insight card carries *Edit trigger ↓*, which opens the panel for that topic; the topic card's disclosure carries *Edit rules…*, which does the same. The pilot who saw the insight gets to the edit in one click; the implementation stays single.

**Disabled topic (v0.5, clarified v0.6).** A disabled topic's card does not disappear. It stays in Analysis, collapsed to one line — *EGT spread · disabled · Enable* — with empty analysis text and no insight, and is not counted among topics "analysed with nothing to flag". *Enable* uses the same preview-before-apply flow and **removes** the `disabled_topic` Journal entry (§6 v0.10). Uniform for every topic **that has a card**, `egt_cyl_deviation` included; topics whose rules are fixed in engine code and have no card get no collapsed line either (§7.2 guards). The engine still returns a topic result for a disabled topic — `enabled: false`, empty `analysis.text`, no `trigger_status`, no `limit_refs`, no insight — in its usual position (Spec 01 to record).

**Guard (v0.4).** Every evaluated topic honours its `enabled` flag before evaluating — found in v0.3 that four did not (`overboost_time`, `map_at_takeoff`, `engine_ecu_inflight`, `limit_exceedances`), so disabling them wrote the file and the Journal but suppressed nothing. The fix is a correctness change, not a heuristic change, but goes through the Spec 10 / `CLAUDE.md` snapshot comparison like any engine edit. For `limit_exceedances`, disabling the topic hides its *insights*; limit *events* are still detected and still feed Spec 09 filters and the Trends per-limit metrics, since those are not the topic.

### 7.4 Inline help (v0.4)

**When.** A parameter or section gets inline help only when its label and value do not tell a pilot what it does and what changing it affects. Not every field; the test is "would a pilot who has never read a spec know what happens if they change this?"

**What.** One sentence, plain language. It names the consequence, not the statistic: *R² ≥ 0.5* alone is not help; *how clearly the points must line up before a trend is reported — lower reports trends sooner, with more false alarms* is. No sentence longer than the field it explains deserves.

**How.** Disclosed — an ⓘ or a short caption under the field — never a paragraph in the layout. All help text lives in **one registry keyed by setting or trigger id**, so Spec 13's documentation can reuse it and the two cannot drift.

**Where (v1 list; nothing added outside it without reporting).**

| Surface | Gets help | Does not |
|---|---|---|
| Settings → Reference & Models | `outlier_z_threshold`; recent window; pinning; "contributing flights"; stratification (why DA for some metrics, OAT for others) | the flight count itself; *Rebuild reference* |
| Settings → Engine | phase-aware suppression windows; what "overrides: none" means | the limit values (they carry the OM reference) |
| Topic card triggers | `r2_min`, `n_min`; `baseline_deviation` (what the reference is, what σ means here); `enabled` (*stops this topic reporting; past Journal entries stay*) | `threshold` against an OM limit; severity. (`margin_min_f`, `consecutive_flights` are fixed in engine code, not editable — if they become triggers: *how much hotter than the next cylinder the hottest must be before it counts — lower notices a change sooner but reacts to near-ties*; *how many flights in a row a different cylinder must be hottest before it is reported — fewer reports sooner, more ignores one-off flights*) |
| Preview | what *N changes (x newly flagged, y cleared, z changed severity)* counts — flights, not insights | — |
| Journal | live counted effect (what it counts, that it is recomputed); change notices (generic wording — a decision whose basis has moved — with the limit filter as the example, not the only case) | entry kinds |
| Flight timeline | *ECO/POWER mode* (experimental, no manufacturer validation, complete cycles and uncertain data) | Raw bit direction |
| Flight view header | *Excluded from reference* (still analysed; no longer shapes other flights) | *Contributes to reference* |

### 7.5 Scope labelling (v0.4)

**Problem.** A trigger edited on a topic card changes `rules/active.json`, which is workspace-wide — but the pilot is standing on one flight when they edit it, so the natural reading is "fix this flight". The preview ("on your 50 flights…") says otherwise, but only after the edit. Pinning a reference on Trends has the same ambiguity.

**Rule.** Every decision control states its scope **before** the user touches it, with the same fixed wording everywhere, and the Apply button repeats it. There are three scopes:

| Scope | Caption | Controls |
|---|---|---|
| This flight | *This flight only* | acknowledge (Spec 11); exclude from reference and *Include again* — with the note *other flights' comparisons will move* |
| This metric or limit, all flights | *All flights in this workspace — this metric* / *— this limit*. For a CAS target the noun is *this alert*. | pin / unpin reference (Trends, Reference & Models); limit filters (Spec 09); delete a shift-history event (Trends, Spec 12) |
| This topic, all flights | *All flights in this workspace — this topic* | every trigger edit; `enabled` / *Enable* |
| Every metric or limit, all flights | *All flights in this workspace — every metric* / *— every limit copied* | Reference & Models save (`outlier_z_threshold`, window); copy filters between workspaces (Spec 09 §9) |
| The decision being undone | the caption of the original decision | Journal reversals (Reset to shipped, Unpin, Remove, Include again) |

**Not a §7.5 control:** grouping tail numbers as one aircraft is a workspace definition, not a decision about results; it is shown where it is defined (the workspace's settings), not in Journal (v0.13).

**Placement.** A one-line caption at the top of the disclosure or dialog; the Apply button reads *Apply to this flight* or *Apply to all flights* (a Journal reversal's button names the reversal instead — *Delete filter*, *Enable*, *Reset to shipped* — v0.23); the preview then confirms the count. The caption is not help text (§7.4) — it is always visible, not disclosed.

## 8. Impact on existing specs

| Spec | Change |
|---|---|
| **03** | §5.2 Flight view: topic card gains the triggers disclosure (§7.3), the "Contributes to reference / Excluded" header, exclude-from-card, and the "reference changed" / "rule changed" markers; §4 nav per §4 here; §5.5 replaced by a pointer to §5.1 here; §5.6 Annotations → Journal (§6 here); §5.7 Settings → tabbed section (§5 here); principle 6 restated: tuning happens on the card and in Settings, Research is the destination for systematic work; wireframes `Baselines.dc.html`, `Annotations.dc.html`, `Settings.dc.html` superseded |
| **09** | Filter management stays with the user's decisions (Journal). The v0.2 "what would this hide?" preview is the same pattern as §7.2; the per-limit drift threshold remains the metric's `outlier_z_threshold`, edited in Reference & Models |
| **01** | `trigger_status` and `enabled` per topic are now in the engine contract (v0.3 implementation); every evaluated topic honours `enabled` (§7.3 guard); a disabled topic still returns a topic result in its usual position with `enabled: false`, empty `analysis.text`, no `trigger_status`, no `limit_refs` and no insight; topics with no card return nothing (v0.5–0.6). To be recorded at Spec 01's next revision |
| **13** (deferred) | Inline help text (§7.4) is the first tier of user documentation; Spec 13 reuses the registry rather than rewriting it |
| **11** (paused) | Adopt §7.1 (exclude from a card), §7.2 and §7.3 (edit with preview before apply, on the topic card; silencing levels report scope before apply; "reference changed" / "rule changed" markers with Revert) when it resumes. The topic `enabled` flag edited per §7.3 *is* the disable-topic level |
| **12** | Recent window and pinning are configured in Reference & Models; the change summary notes reference recomputation after an exclusion |
| **02** | No schema change. `FleetSelection`, `rules/active.json`, `annotations.json` and the settings split are unchanged; only where they are edited moves. v0.12: the data location (§5.2) is Spec 02 v0.10 §5.8.1 |
| **10** | §6.1 removals become a prerequisite (§7.2 guards) |

## 9. Acceptance criteria

1. The top-level nav shows Flights, Trends, Journal and the Settings gear; no Baselines, ECU or Research entry (ECU removed v0.7).
2. Settings has Engine, Reference & Models and App tabs. No changelog is shown or written (v0.13); every results-affecting setting that differs from shipped is marked with its shipped value and links to its Journal entry.
3. No user-facing string says "baseline(s)"; "reference" is used throughout. Internal names unchanged.
4. A flight can be excluded from the reference from a `baseline_deviation`, outlier or trend insight card, with a required reason, and the exclusion appears in Flights, Flight view, Reference & Models and Journal; *Include again* works from each of Flights, Flight view and Journal.
5. Editing a rule value on a topic card (with or without a fired insight) shows the fleet-wide preview (added / removed / severity-changed insights, flights linked) before Apply; Apply writes `rules/active.json` and a Journal entry with the counted effect; Cancel leaves `rules/active.json` byte-identical.
6. The preview from the card equals the retired playground's diff for the same edit, verified on the project logs for at least one `threshold`, one `baseline_deviation` and one `trend` trigger.
7. Each of the three silencing levels states its scope (count of insights / events / flights) before Apply.
8. After an exclusion that changes any other flight's verdict, that flight's card carries the "reference changed" marker and *Include again* from it restores the previous verdict.
9. Journal lists every entry kind in §6.1, most recently changed first, each with its live counted effect and removal from the entry; a reversed decision's entry is **gone** (v0.10), a re-edited decision has **one** entry.
10. `Baselines.tsx`'s rule playground is removed; no route serves it.
11. (v0.3) Every trigger of every evaluated topic can be edited from the topic card on a flight where it did not fire, verified on the project logs by loosening a `trend` trigger (`egt_spread`, `r2_min`) from a flight with no trend insight and seeing the preview report the flights that would gain one.
12. (v0.3, v0.10) Opening a workspace that predates `journal.json` from two clients at once produces exactly one imported entry per source record, indistinguishable from a user-made one apart from its date.
13. (v0.4) Every evaluated topic, disabled from its topic card, produces no insight on any flight in the project logs; `limit_exceedances` disabled still yields limit events to Spec 09 filters and Trends. Snapshot comparison shows no other change.
14. (v0.4) *edit trigger ↓* on an insight card lands on its topic card with the disclosure open; there is one editor implementation.
15. (v0.4) Every item in §7.4's "Gets help" column has help; no help text exceeds one sentence; all help text is in one registry; nothing in the "Does not" column has help.
16. (v0.4) Every control in §7.5's table shows its scope caption before interaction and on its Apply button, with the fixed wording; no decision control exists outside the table without one.
17. (v0.5) Disabling any topic from its card leaves a one-line collapsed card with *Enable* on every flight; *Enable* previews, applies and removes the Journal entry; `egt_cyl_deviation` behaves identically to the others.
18. (v0.6) *Include again* from Flights and Flight view opens the exclusion dialog with its scope caption and preview; Trends shift-history delete carries its caption; the Settings `n_min` list shows a disabled topic marked *disabled*.
19. (v0.12) In local-server mode, Settings → App shows the data root and its source.
    - A move into an empty folder copies every workspace. The app reopens on the same workspace, and flights, filters, Journal and app settings are identical. The old folder is untouched.
    - Choosing a folder that holds a registry switches to it without copying.
    - A non-empty folder without a registry is refused, and nothing is written.
    - With `SLINGOLOGY_EIS_HOME` set, the location can't be changed from the UI.
    - A missing chosen location opens on the notice, not on the defaults.
20. **Changed settings in Journal (v0.13).** Changing the global `outlier_z_threshold`, a per-metric override or the recent window creates one Journal entry per setting showing current and shipped values and the live effect; a further change updates it in place; *Reset to shipped* (in Journal or Settings) removes it and leaves `baseline_config` at the shipped value. Changing units creates no entry. An existing `settings_changelog.json` is ignored and not deleted. With every setting at shipped, Journal shows no setting entries.
21. (v0.15) In the browser host, Settings → App shows the Storage panel (§5.2.1) and not the data location; the reverse in local-server mode; both decided by the host's features, not by inspecting the URL.

## 10. Open questions

| # | Question | Leaning |
|---|---|---|
| Q1 | Does the Engine tab show overrides in v1, or only the shipped profile until `engine_overrides.json` is designed? | Shipped profile only, read-only, with the suppression windows visible. No evidence yet that a shipped profile needs overriding (Baselines.tsx comment). |
| Q2 | Journal grouping: by kind or by time? | Time, newest first, with kind chips — same as Flights. Change notices pinned to the top while unresolved. |
| Q3 | ~~Is Research shown in the nav before Spec 06 exists?~~ | **Resolved v0.2 — no.** Hidden until Spec 06 is designed; no placeholder. **Closed v0.19:** Spec 06 is designed and built; Research is shown, gated by capability (Spec 03 §4, §5.10). |
| Q4 | Should the card preview run on every keystroke (playground behaviour, debounced) or on an explicit "Preview" step? | **Local-server mode resolved v0.3:** debounced live preview — measured 57 ms mean (48–75 ms, 5 runs) for a what-if round trip on 53 real flights. **Pyodide mode resolved v0.17:** 156–211 ms on 58 flights — live preview in both hosts. |
| Q5 | Does a reversed rule edit restore the exact previous values or the shipped default? | Exact previous values (the Journal entry holds them); "reset to shipped" is a separate action. |
