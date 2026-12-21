# Changelog — SlingologyEIS

All notable changes to SlingologyEIS — the `slingology_eis` engine, the `slingology-eis` CLI and
the web UI — are recorded here. Check your installed version with:

```bash
slingology-eis --version
# or
python -c "import slingology_eis; print(slingology_eis.__version__)"
```

The version is the **engine** version: it changes whenever the analysis a stored flight carries
could differ from what the current code would produce, and the web UI's Sync offers to re-analyse
flights whose stored result predates the running engine. Web-only changes don't bump it.

---

## 1.3.2 — December 16, 2026

**Ground runs and short flights are flights; uploaded workspaces work fully** (issue #8 on the
`redmark-dev/Rotax9iSEIS` fork; Spec 01 v0.35, Spec 02 v0.30–v0.31, Spec 03 v0.46, Spec 16 E15),
with the corrections from two independent code reviews.

**Existing workspaces:** the engine version moves from 1.3.1 to **1.3.2**, so the next Sync offers
to re-analyse every stored flight. Say yes once: each flight gains its engine running time. The same
Sync also brings back, once, any ground runs and short flights that earlier versions skipped (see
below). Every other result is unchanged; flight identity, names, notes and exclusions are kept.

### Ground runs and short flights

- **A ground run is a flight.** A session that never left the ground but where the engine ran (RPM
  above 500) is listed with status *Ground session*. It has duration, engine hours and insights
  like any flight, but it is never reference data: it stays out of baselines and Trends, and its
  *In reference* column reads *—* with nothing to toggle. Only a session in which the engine never
  ran, or with no RPM recorded at all, is still skipped. This applies to G3X, AXIS and SkyView logs.
- **Each Ground session row says what the engine did:** *engine ran 8 min* (or *< 1 min*),
  *engine not running* (RPM recorded, never above 500) or *no RPM recorded*. The time comes from the
  RPM trace, so an engine that started and stopped early is not counted as running to the end.
- **A short flight is an ordinary flight.** Anything airborne under 10 minutes used to be skipped,
  which hid pattern work and test flights (two circuits testing a prop pitch change, say). It is
  now a flight in the reference set, labelled *Short flight* so it is easy to find or exclude.
- **Skipped ground runs and short flights come back once**, at the first Sync: logs in a watched
  folder are offered for analysis; uploaded logs are filed from the copy the app keeps. Skips you
  made yourself are left alone, and the step is retried until it has finished (an unplugged folder
  or an interrupted Sync loses nothing).
- **A recording with no GPS fix** that never took off is placed where the aircraft was: the airport
  and time zone of the flight before it (or after it), within 14 days. A 1-minute power-up no longer
  reads *16:20 UTC+00:00 · —* beside the same morning's sessions at 67FL in EST.

### Workspaces built by uploading files

- **Skipped sessions of an uploaded file** now preview with their chart, show their date, duration
  and airborne time in the Skipped list, and can be included: the app reads them from the copy it
  keeps of every uploaded file one of whose sessions became a flight.
- **Include** opens the flight that holds the recording you asked for, never just the first new
  flight a scan happened to find, and otherwise says what happened: upload the file again, the
  recording under that name has changed, or it couldn't be filed.
- **A recording you excluded stays out when you upload it again**, as it already did in a folder
  scan and the CLI. Include it to bring it back.
- **The Skipped list says why** a ground session was skipped: *Engine not running (RPM never above
  500)* or *No RPM recorded — engine state unknown*.

### Fixes

- **Including a flight back into the reference** rebuilds it at once. The reference used to keep
  the excluded flight's result until something else rebuilt it.
- **A missing reference cache** is rebuilt with your exclusions, baseline settings and filters.
- **The flight page of a ground run** says *Not reference data — a ground run* and offers no
  *Exclude this flight from reference*.

---

## 1.3.1 — December 16, 2026

**The flight summary names its hour meters** (issue #8 on the `redmark-dev/Rotax9iSEIS` fork;
Spec 01 v0.34 §8.3.1, Spec 03 v0.45).

**Existing workspaces:** the engine version moves from 1.3.0 to **1.3.1**, so the next Sync offers
to re-analyse every stored flight. Until a flight is re-analysed it shows its engine hours as before.

- **Every hour meter, named.** A SkyView flight shows Tach, CAN engine time and Hobbs; an AXIS flight
  Tach (and Hobbs from an aircraft log); a G3X flight Engine and Airframe. The Flights list shows the
  engine-hours meter's end reading (*Tach 293.0*); the flight page shows each meter start → end.
  Readings always show one decimal (*293.0*, not *293*), and an estimated end is marked *≈*.
- **AXIS engine hours at the end of a flight** are the last tach reading in the log, no longer the
  start plus the flight's duration. Trends and the Events tach axis use the same figure. An aircraft
  log whose header lacks its tach reading takes it from the tach channel.
- **Readings that can't be trusted are left out:** zero, reset or invalid readings, from every log
  format, and a reading first or last seen more than three minutes from the recording's edge (a
  SkyView's CAN engine time that stopped mid-flight, say). Nothing is filled in from the other end,
  and a meter that ran backwards gets no estimated end: its end engine hours are left unknown.
- **Insights column:** *info* for a flight with only informational insights, *none* for no findings,
  and *—* only when the flight hasn't been assessed.
- **Add recording name** replaces *+ name*.

---

## 1.3.0 — December 16, 2026

**Dynon SkyView logs**, alongside the Garmin G3X, Garmin Pilot and AXIS logs, and **local times
from the airports' time zones**. Issues #1–#3 and #4 (deferred work) on the
`redmark-dev/Rotax9iSEIS` fork.

**Existing workspaces:** the engine version moves from 1.2.4 to **1.3.0**, so the next Sync offers
to re-analyse every stored flight. Say yes once. A Garmin flight's analysis is unchanged apart from
its version. Flight identification is recomputed too (local time, see below).

### Dynon SkyView

- **Reads SkyView `USER_LOG_DATA` CSVs**, including `-PART_nn` downloads, one flight per power cycle
  (`<file>#s02`, …). Times come from the GPS clock (the 18 s leap-second step handled), else the
  display's System Time or a neighbouring session. A 4 Hz or 5 s log goes onto the same 1-second
  grid as a Garmin log, holes of up to 5 s filled. The Rotax ECU's CAN readings are preferred, and
  the analog senders fill their gaps. Temperatures reach the app in °F whichever unit the log uses.
- **`ALERT_DATA` and `BLACK_BOX_LOG_DATA`** files are recognised and set aside as unsupported. A
  Garmin log that happens to carry such a name still loads.
- **Fuel pressure** logged against outside air is referred to manifold pressure when the log shows
  it clearly. The value as logged is kept as its own channel, and the flight's quality notes say
  which applies.
- **Altitude:** pressure altitude with the departure's altimeter setting drives the phases and the
  maximum altitude. *Indicated Alt (reconstructed)* follows the setting the pilot dialled in, and
  is chartable.
- **General-purpose inputs** without a sensor name (`GP Input N`) arrive as *Analog N*, ready to be
  named in Settings → Log channels, as AXIS inputs are. Named sensors keep their names.
- **Rolling downloads.** A SkyView download repeats every earlier power cycle, and a later one can
  extend the last. Each recording is one flight however many downloads hold it. A longer download
  of a flight replaces the shorter one as its analysed source only when every row of the shorter
  one matches, and never by guesswork. Downloads that disagree stay separate flights. A shorter
  download that a later, conflicting one makes ambiguous is flagged on its flight and in the Sync
  result, and never moved silently. Uploads, folder scans and the CLI decide this the same way, in
  any order of files.
- **Verified sources.** Charts, research, exports and Drive read a SkyView flight only from the
  recording its analysis came from. A replaced file reads as unavailable, never as another flight.
- **Exclusions** (ground sessions, short flights, your own) belong to the recording, not the file
  name, so a later download under the same name is judged afresh.
- **Logs not analysed yet** show the date their own clock gives, else the download date from the
  file name, marked *downloaded*.
- **Drive sync** reports a flight another computer extended with a longer download.

### Local time from the airports' time zones (all log formats without a zone)

- AXIS and SkyView logs keep UTC times, and their local time used to come from the longitude. That
  gave the wrong zone near a zone boundary: Sarasota (KSRQ) and Tallahassee came out Central,
  Honolulu UTC−11.
- The bundled airport table now carries each airport's IANA zone and standard offset. A flight's
  local time is its departure airport's zone (else the nearest airport's, within 150 km), with
  daylight saving by region, switching at its hour (02:00 local in the US and Canada, 01:00 UTC
  in Europe) rather than at midnight. Its arrival time is in the arrival airport's zone. The
  longitude remains as a labelled fallback, UTC without GPS.
- G3X logs carry their own zone and are unchanged. Stored flights' identification is recomputed
  on the next Sync.

### Other changes

- A research set that includes SkyView slices gets a general caveat on recording and damping
  differences between sources. A set mixing only G3X and AXIS keeps its specific one.
- `slingology-eis import` adds to the workspace's fleet instead of replacing it with the files
  just imported.

### Checked

Full suite: 1,380 tests (in-process, HTTP and the browser engine under Pyodide); web 387 tests.
On a 912iS owner's 16 SkyView downloads (aggregate):
- 144 recordings, 27 flights, 169 exclusions;
- a folder scan, an upload and a CLI import agree;
- every channel matches the CSV;
- reopening and importing again change nothing;
- re-analysis at 1.3.0 changes only the version.

---

## 1.2.5 — December 18, 2026

**Records from another server: Claude reads your maintenance tracker beside EIS** (Spec 18 v0.1–v0.3;
Spec 16 v1.24–v1.31, D21), three fixes to Google Drive sync and Settings, and research paper
Edition 0.5.

**Existing workspaces:** the engine version stays **1.2.4** — nothing stored changes and Sync offers
no re-analysis. The extension and the server mode gain one tool; the website's pages change only
in the Drive and Settings fixes below. The extension's bundle keeps version 1.2.4 (it follows the
engine): install this release's `.mcpb` over the old one to get the new tool.

### Records from another server (Spec 18, Spec 16 D21, §3.11 RN1–RN8, §3.12 RV1–RV5)

- **A records server beside EIS.** When Claude Desktop also has a maintenance-records MCP server
  connected — SlingologyMX, or any other — Claude uses it in an investigation for what EIS cannot
  know: when a service bulletin was done, a part replaced, firmware loaded. EIS does not call that
  server and stores nothing from it except what Claude writes to the aircraft's notes.
- **Spec 18, Records servers** — what such a server should offer: owner-only access over OAuth, a
  description of its record types, listing by date range, text search and fetch by id, bounded
  pages; an equipment item's current version is current, not history. SlingologyMX is the
  reference shape, not a requirement: the guide asks for these capabilities, never for tool
  names (v0.3). `docs/specs/mx-records-server.md` is the companion page for the MX authors.
- **New tool `aircraft_note_append`** (both hosts; **37 tools**). Appends one dated, sourced line,
  `- <date> — <text> (<source>)`, under `## Timeline` in the aircraft's `notes.md` (the heading is
  made at the end if absent). Never edits or removes; the same line twice is written once. Date,
  text and source are required.
- **Before/after** finds the change's date on a records server when one is connected, cites the
  record in *Scope* and *How this was done* (never in *Findings*), and copies the fact into the
  notes' Timeline, its source the server's name and the record's own id (*SlingologyMX record 142*).
- **The guide** tells Claude to read a server's record types first and to treat an equipment
  version as current, not history.
- **Acceptance 27 and 28** pass against two differently shaped stub servers (SlingologyMX's shape
  and a *Hangar Logbook* with other tool names and fields), run in a Desktop-shaped harness and
  over stdio; the scripted run picks each tool by its description. The owner's Claude Desktop run
  of *Before/after* with SlingologyMX beside the extension confirmed it (RN1–RN8, RV1–RV5).

### Google Drive sync and Settings

- **A sync outlives the Settings page** (Spec 14 v0.28). Leaving Settings while a sync runs no
  longer loses its progress: coming back shows the strip with its elapsed time, then the summary,
  and the header shows a *Google Drive…* indicator on every page while it runs.
- **Change data location with Drive on** (Spec 02 v0.29, Spec 17 v0.11) sends pending changes
  before copying, pulls the open workspace once the new folder is open, and says afterwards that
  the old copy is still linked to Drive and must not be opened with EIS again (the extension
  included).
- **Settings → Aircraft: documents folders save on Add and Remove** (Spec 16 v1.24). A folder added
  used to be kept only after a separate *Save folders*; leaving the page dropped it. *Save folders*
  is gone; a refused path stays in the box with the error.

### Documentation
- **Research paper, Edition 0.5** (`docs/ROTAX 91XiS Engine Data Analytics.md`, also on the
  documentation site): 65 flights re-derived from engine 1.2.4 analyses; new sections on what a
  logged channel is (G3X and AXIS manifold pressure), Investigations and how far to trust them,
  and the take-off rpm and manifold-pressure cycle; ECO/POWER observed on throttle-logged
  flights; the take-off MAP model and fuel pressure re-read. No change to the engine or the app.
- **Take-off rpm readings withdrawn** from the paper, Specs 01, 06, 09, 10 and 16 and the topic
  register: per-aircraft counts and magnitudes are no longer quoted. Wording only; rules, caps and
  tests unchanged.
- The tool and prompt references cover `aircraft_note_append` and the records-server step;
  *Research investigations* gains *Other records*. Research-paper section pointers corrected
  (stratification §6.2, fuel quantity §7.7).

---

## 1.2.4 — December 11, 2026

**Google Drive sync: a workspace on every computer you use** (Spec 17 v0.1–v0.10; Spec 14 v0.24–v0.27,
Spec 02 v0.26–v0.28, Spec 04 v1.3–v1.4, Spec 16 v1.19–v1.23), and two fixes to the analysis.

**Existing workspaces:** the engine version moves from 1.2.0 to **1.2.4** (1.2.3: phases; 1.2.4:
the take-off power time limit's name), so the next Sync offers to re-analyse every stored flight.
Say yes once. No exceedance changes on the 127 test logs.

### Google Drive sync (Spec 17)

- **Opt-in, per workspace.** Settings → App gains a **Google Drive** panel: *Sign in with Google*,
  then *Sync this workspace with Google Drive*. Never on by itself — not for a new workspace, an
  imported one or one received with *Move my workspace*. Drive is a mirror of what is on each
  computer, never a second master; the app never needs Drive to open or use a workspace, and
  offline changes go at the next sync.
- **Scope `drive.file`**, one OAuth client project for every runtime: EIS sees only the files it
  creates, in one default `SlingologyEIS/` folder that every computer and browser goes straight to
  after sign-in — no folder picker (§6, live-checked from the browser's client, §16.8).
- **Sign-in.** On the local server and in the Claude Desktop extension, one sign-in per computer,
  shared through `google_drive_token.json` in the per-user configuration folder (refreshed under a
  lock, written atomically, mode 0600). In the browser, Google's own sign-in window; the sign-in
  lasts about an hour and the panel offers *Sign in again*, changes waiting meanwhile.
- **What travels:** the workspace's carried documents (settings without the window's last view,
  filters, Journal, annotations, notebooks) as conflict-checked artifacts; the analyses as derived
  documents (last writer wins), so another computer shows the workspace without reading a log; each
  log once, in a pool keyed by content fingerprint. The workspace's local folders, sources and
  caches stay on each computer.
- **When:** a pull when a synced workspace opens or is switched to (and at server start, in the
  background); a push 5 s after the last write, when switching away and when the server stops;
  *Sync now*. The extension pulls when its tools open a workspace and every 5 minutes after, and
  pushes after a tool writes. The panel shows what a sync is doing while it runs and what it did
  (*Synced at 14:05: sent 3 changes, received 1 change*).
- **Another computer:** *Find workspaces in Google Drive* adds each synced workspace with its
  flights, analyses and decisions and no log; a flight's log is fetched when the flight is opened,
  checked against its fingerprint and kept (no eviction). Flights added or removed on one computer
  follow on the others.
- **Conflicts:** the same document changed on two computers is never overwritten either way: the
  write is refused, both copies are kept, and the panel names it with *Reload from Google Drive*.
  No merge.
- **The aircraft** (§15): its details and notes travel with any of its synced workspaces. Its
  documents (manuals, records) sync under their own switch, off by default, with a preview of what
  would upload; fetched on another computer the first time a tool reads one; the pilot's own
  documents folders are never written. No size cap (Q5). Server and extension only.
- **Turning it off** leaves the Drive copy; *Delete from Google Drive…* shows what would go, then
  moves the workspace's copy and its unshared logs to Drive's trash (Q2). Removing EIS's access in
  the Google account turns sync off for every workspace on that computer, nothing deleted (Q3). A
  Drive copy deleted elsewhere turns sync off here without touching local data.
- **Which app is running** (Spec 14 v0.27). The same pages run in the browser, on a local server
  and on the server Claude Desktop's extension starts; a small label in the header now says which
  (*In browser*, *Local server*, *Claude Desktop*), and Settings → App's About spells it out.
- **CLI:** `slingology-eis drive-auth [--no-browser] [--forget]` and
  `slingology-eis drive {status|link|unlink|sync|discover|delete}`.
- **Dependencies:** `certifi` (Google's TLS on a Python with no CA certificates of its own, such as
  the python.org macOS build).
- **Privacy policy** published on the documentation site, as Google requires for its sign-in.

### Analysis

- **Taxi-in after landing is TAXI** (engine 1.2.3; BACKLOG S1). An airborne phase or the landing
  roll now ends on indicated airspeed and GPS ground speed rather than rpm; the landing roll ends
  after 5 s below 20 kt, and an engine stop from an airborne state goes straight to shutdown.
  Without a ground-speed channel the rpm test still applies. Over 127 logs, 57 change (about
  16,800 rows, mostly landing roll → taxi); no exceedance changes; ground rows labelled descent or
  approach: 8 flights → 0; two multi-leg logs now have their second legs. Research acceptance
  (Spec 06 v1.2): 59 flights and 96 full-power slices; period and swing unchanged.
- **The take-off power time limit is named by the engine profile** (engine 1.2.4; Spec 09 v0.27).
  The 912iS says *Take-off power time limit* with no boost wording; the 915iS and 916iS keep
  *Overboost*. Everywhere the name appears — the limits table, events, the filter charts, Trends.
  The OM figures and the limit's id are unchanged; stored filters and Journal entries need no
  migration.

### Investigations

- **The extension's data folder is a starting value, not a lock** (Spec 02 v0.28, Spec 16 v1.22).
  With Claude Desktop's *EIS data folder* set, Settings → App offered no way to change the folder.
  Now the extension adopts its setting only when it is new or changed since the last start; a
  change made in the pages afterwards stands. Nothing is moved by adopting. Takes effect with the
  next extension build.

### Documentation

New walkthrough *Use a workspace on more than one computer*; the first-workspace walkthrough, the
home page, *Logs, flights and workspaces*, export and import, documents, the settings reference,
the glossary and the privacy policy mention sync. *Install the extension* describes the data
folder setting as a starting point; the OM limits page names the take-off power time limit per
engine; *Phases of flight* describes ground speed and the taxi-in.

---

## 1.2.2 — November 30, 2026

**Maintenance and equipment records are documents too** (Spec 16 v1.15–v1.17, D20). Claude can now
read the aircraft's records in an investigation — a maintenance log, an equipment list, anything the
owner or a maintenance-tracking tool exports as a spreadsheet — from the same documents folders as
the manuals, read in place and never copied.

**Existing workspaces:** the engine version stays **1.2.0** — nothing stored changes and Sync offers
no re-analysis. Investigations (the Claude Desktop extension and the server mode) only; the website
is unchanged.

### Records (Spec 16 D20, §3.10 RC1–RC10)

- **What is read:** `.csv` and `.xlsx` files under the documents folders, every sheet of a workbook
  (RC1). CSV through the standard library — delimiter sniffed, UTF-8 else Latin-1; XLSX through
  `openpyxl`, a new dependency of the `investigations` extra, bundled in the extension (RC2).
  `.xls`, `.ods`, `.xlsm` and live spreadsheet links are not read.
- **`documents_list`** lists a spreadsheet one entry per sheet: `columns` (row 1, as found),
  `row_count`, the first 3 rows and `pages`, in place of a manual's first line; at most 50 sheets
  listed per workbook (RC4, RC6).
- **`document_read`** reads a sheet a page of rows at a time below its columns: up to 50 rows and
  12,000 characters a page, so a wide sheet's pages hold fewer rows; each page gives the sheet's own
  row numbers for citation; up to 3 pages a read under the same budget; no row cap (RC7, revised by
  the owner). `sheet` names a workbook's tab (exact, else ignoring case); a workbook of one sheet
  needs none (RC3). No `find` on a sheet (RC8).
- **Cells as stored, as text:** numbers as written, dates in ISO 8601, a formula's last computed
  value, no display formatting; trailing empty cells and rows dropped; a cell over 2,000 characters
  cut and marked (RC5). EIS does not decide which column is a date or what a row means — that stays
  with the investigator (D15).
- **The bench:** `eis.document(name, sheet=)` with `.columns`, `.page(n)`, `.rows()`,
  `.page_count`, through the same reader as the tool (RC9). The index cache keeps a spreadsheet's
  sheets as it keeps a manual's pages (RC10).
- The guide's tool map, the tool reference and the `eis` library reference describe records.

### Documentation

*Set up your aircraft and documents* gains *Maintenance records and equipment lists* (what is read,
headings in the first row, values not formatting, files on your computer only); Investigations and
the first-investigation walkthrough mention records.

---

## 1.2.1 — November 30, 2026

**The Events page: every occurrence of a limit or alert, across your flights** (Spec 09 v0.24–v0.26
§12.5, Phase 10; Spec 03 v0.42–v0.44 §5.11), and four fixes to things pilots found confusing in
1.2.0.

**Existing workspaces:** the engine version stays **1.2.0** — nothing stored changes and Sync
offers no re-analysis. Web, host and MCP changes only.

### Events page (Spec 09 §12.5, Spec 03 §5.11)

- **A new top-level page**, between Flights and Trends: one card per rule with an occurrence — a
  limit at one level (a fuel-pressure *normal range* card and its *limit* card are separate rules)
  or a classified CAS alert — grouped WARNING, CAUTION and info, each group headed with its number
  of rules. A card's header counts occurrences, flights and the last date
  (*106 occurrences on 58 of 61 flights · last 2026-11-04*).
- **One point per occurrence** at the reading it reached, against Tach time, with the OM figures
  drawn as lines and the OM's help sentence under the chart; CAS alerts as ticks. Hover gives the
  flight and the value; a click opens the Flight view at that event (`?event=`). No trend line and
  no verdict — that is Trends' job.
- **Filters:** occurrences inside a filter are drawn as rings with the filter's edge as a line;
  *Show filtered* is remembered per workspace; a rule whose every occurrence is filtered collapses
  to one line. Flights excluded from the reference are still shown.
- **Two ways in:** *All occurrences →* on an event row in the Flight view, and *Every occurrence →*
  in the header of each limit and alert panel on Trends. The page takes the window's full width.
- **Engine:** `list_rule_occurrences` on both hosts, identical in process, over HTTP and under
  Pyodide. Per-rule counts on the reference workspace (63 flights) and the G3X contract set
  (53 flights) equal the Flight view's in every case; browser parity 63 of 63 analyses and the
  6 rules identical on the 126 test logs.
- **MCP:** `events_list` — without a rule, every rule with an occurrence in the page's order; with
  a rule, its occurrences (pages of 50) and their flights. The guide's tool map gains one line;
  the tool reference is regenerated (**36 tools**).

### Fixes

- **Flights' *Insights* column counts events, not insights** (Spec 03 v0.43). It showed every
  insight, info included, and read as "limits exceeded" once 1.2.0 put an info fuel-pressure
  insight on most flights. It now shows the worst severity and its event count, info left out,
  the breakdown on hover, and *—* for a flight with only info insights. On the 63-flight workspace
  the limit (13) and watch (47) badges are unchanged; 3 flights that showed an info badge now
  show *—*.
- **Filter charts give the reading and the time** (Spec 09 v0.25). The peak chart gains a
  right-hand axis in the reading itself (20 rpm under the 1,800 rpm idle minimum reads 1,780 rpm)
  and its tooltip gives both; the time chart's tooltip gives the seconds beside the %.
- **Journal: a reversal's confirm button names it** (Spec 14 v0.23). Removing a limit filter was
  confirmed with *Apply to all flights*, which read as re-applying it. The button now names the
  action — *Delete filter* (was *Remove filter*), *Enable*, *Reset to shipped*, … — in the menu,
  the dialog and the filter editor.
- **"Look at this inbox item" takes the item's title** (Spec 16 v1.13). The prompt asked for a
  candidate id the Research inbox never shows; it now takes the title (or a few words of it), and
  without one Claude lists the open items and asks.
- **Investigation guide §0** (Spec 16 v1.11, F22): what the owner reports seeing is of the EFIS and
  the real engine, not of the application.

### Documentation

New page *Events: every occurrence, across your flights*; the first-flight walkthrough, limits and
events, Trends and the glossary point to it. Flights' Insights column, the filter charts' reading
axis and *Delete filter* described where they appear. Screenshots retaken: Flights, the Events
page, a filtered event card, a filter's Journal card.

---

## 1.2.0 — November 28, 2026

**Two figures from the Operators Manual: the normal range and the outer bound** (Spec 09 v0.22–v0.23
§6.9, Phase 9). Where the OM prints two figures for one reading — fuel pressure 46 psi with 51 psi
acceptable for at most 3 s after a power setting change; oil pressure 72.5 psi with 101.5 psi
acceptable at cold start and warming up — the engine profile now holds both. A reading between
them is an **info** event that carries both figures and the OM's own words and is never called an
exceedance; only a reading past the outer figure is an event at the limit's severity.

**Existing workspaces:** the engine version moves to 1.2.0, so the next Sync offers to re-analyse
every stored flight. Say yes once. On the 126 test logs the only changes are the fuel- and
oil-pressure limits below; every other limit's events are identical.

### Limits (Spec 09 §6.9, Spec 01 v0.32)

- **Two levels under one limit.** A limit with an outer bound forms *normal range* events between
  the figures, at info, and *limit* events beyond the outer figure, at the limit's severity. A
  band excursion of 3 s or less is dropped (the OM's allowance; applied to every short excursion,
  with or without a power change — owner, Q16). The allowance never applies beyond the outer
  bound. The limit's own gates (phases, minimum rpm, minimum duration) apply at both levels.
- **Event text** is built from the profile: *Fuel pressure 47.6 psi for 12 min — above the 46 psi
  normal maximum, below 51 psi. OM: acceptable for max. 3 s after a power setting change.*
- **Profile changes (916iS, 915iS, 912iS):**
  - `fuel_press_max`: outer bound 51 psi, 3 s allowance; the per-phase minimum durations (climb
    10 s, cruise 30 s, descent 10 s) are removed, so taxi, takeoff and landing are checked again;
    `min_rpm: 1000` added (with the engine stopped the pump alone holds the rail in the band).
  - `fuel_press_min`: outer bound 36 psi, 3 s allowance; `min_rpm` and 10 s kept.
  - `oil_press_max`: outer bound 101.5 psi (102 on the 912iS), no allowance.
    `oil_press_cold_max` is **retired** — its figure is now the outer bound; a filter on it
    reports *unknown limit*, notes stay on their flights.
  - `oil_press_min_low_rpm` added to the 916iS and 915iS: 11.6 psi below 3,500 rpm, WARNING, not
    filterable, 10 s (this project's duration, not an OM figure: oil pressure takes up to 5 s to
    build at start).
  - 916iS bus-voltage notes say *Not an OM limit*, as on the other engines.
- **On the test logs:** `fuel_press_max` limit events 207 on 55 logs → 0; normal-range events 439
  on 88 logs. `fuel_press_min` keeps its one event. No new limit-level event anywhere.
- **Topics register (Spec 10 v0.15 D21):** the `fuel_press_max` allowlist entry is retired — the
  offset on N117ZS is now a normal-range event at info; saturation counts limit-level events only.

### Filters, Trends and the app (Spec 09 §12.1, Spec 12 v0.11, Spec 03 v0.41)

- **One filter covers both levels**, measured from the normal figure; the editor shows both
  figures with the OM wording and previews the effect at each level. Existing filters keep their
  meaning.
- **Insights:** one per limit per level; a normal-range insight is info.
- **Events table:** a normal-range event reads its sentence with both figures; every expanded
  limit row ends with the limit's help sentence.
- **Settings → Engine:** the outer figure beside the normal one, *info between · severity beyond*.
- **Trends:** normal-range flights as half-height info ticks; the limit panel's header gives both
  frequencies (*in the normal range on … · beyond 51 psi on …*); the outer figure as a dotted line
  on the excess strip; a new *time beyond the outer figure* strip. The panel's OM line stays the
  normal figure for now (Spec 12 Q6).
- **Metrics:** excess is measured from the normal figure; `time_above_pct` counts each second once
  across both levels; new `time_beyond_outer_pct`.
- **Investigations:** MCP events carry their level, both figures and the OM note; `profile_get`
  returns both figures; the guide never calls a normal-range event an exceedance.
- **The text report** (`notebooks/04`) counts limit-level exceedances and normal-range readings
  separately.

### Documentation

- *Operators Manual limits and events*, *Your decisions*, *Trends*, *Phases of flight*, the
  glossary (*Normal range*) and the settings reference describe the two figures; the OM limits
  page shows both; *From an insight to a decision* is rewritten around the idle-RPM minimum while
  taxiing; screenshots retaken on 1.2.0.

---

## 1.1.2 — November 27, 2026

**The notebook has a shape** (Spec 16 D19, after the owner's first full investigation read as sound
analysis in an unreadable document). A page and notebook release; the engine stays at 1.1.0.

- **Seven sections, in a fixed order, written by EIS**: *1 The question* (as asked, with scope and
  qualifications — flights, references, what was taken as given, what the logs cannot tell),
  *2 Answer* (what the data shows, in up to five bullets with numbers; what it means), *3 Proposed
  actions* (what · who · what it would settle; *none* allowed; *re-check after N flights* when EIS
  can watch), *4 Findings* (one sentence each, with one numbered, captioned evidence cell),
  *5 How this was done*, *6 Follow-ups* (dated; each ends with *What changed above*), *7 Working*
  (everything exploratory, folded). Sections 1–3 are structured fields of `study_finish`, typeset
  on the page, in the HTML export and as a generated cell in JupyterLab; a re-finish rewrites them
  in place and keeps the previous version in history.
- **Cell roles**: `evidence` (open, numbered *Table n / Figure n / Log view n*, captioned),
  `support` (the calculation, folded as *show the calculation*), `scratch` (under *Working*),
  `narrative`. `eis.table(df, caption, units)` and `eis.figure(fig, caption)` produce evidence with
  readable headers, units and rounding; raw `print` output is refused as evidence at finish, and a
  calculation with nothing after it is named. New tools `study_followup` and `cell_edit` (role,
  section, text) let Claude reshape without re-running.
- **Guide v2**: plan before computing; explore in scratch; a finding is one sentence and one
  evidence cell; outside context (forums, bulletins) labelled and kept out of *Findings*; a
  follow-up rewrites the Answer and says what changed.
- The card says *n actions*; the Journal line is the Answer's first bullet. Older notebooks are not
  moved until finished again.
- **Found by the acceptance run**: re-finishing the owner's fuel-pressure notebook on a copy showed
  its 2026-11-26 phase table wrong (a hand-rolled time-in-phase share that counted only crossings
  inside one phase); measured second by second, approach is above 46 psi 92 % of its time, not 4 %.
  The next release adds `eis.phase_share` and the guide's check of each finding against its
  evidence (Spec 16 F19), raises the bench's cell limit (F20) and resolves a relative data root
  (F21).

## 1.1.1 — November 25, 2026

**The Research page and the Journal, redesigned** after the owner's review of his own workspace: both
had grown by accretion, every item expanded, every action a button, every field in one grey. A page
release — the engine stays at 1.1.0 and nothing is re-analysed.

### Research home (Spec 03 v0.34–v0.39, Spec 16 v1.1–v1.5)

- **Notebooks first, as cards.** Each card says what the notebook can say about itself without
  anyone typing it: where it started (your marks ✎, raised by EIS ◉, asked in Claude Desktop ?,
  imported ↓), its status coloured by the resolution it gave, the question in one line, the
  channels it touched in the Flight view's colours, how many flights over which dates, how much
  evidence (log views, figures, tables) and which tests it used, whether its outputs are current,
  and its **tags** — two or three topic words Claude gives at `study_finish`, or that you add with
  the `+`. Click a tag to filter. Newest first; the filter row appears above six notebooks.
- **The inbox as a digest.** One line per item — status, title, *2 marks* or *recurring pattern ·
  10 of 10* — that opens in place; the only standing button is *Open the investigation*; every
  other action is in a `⋯` menu. *Inbox (n open · m watching)*: *open* is *new* and
  *investigating*; watched items sit under their own subhead above *Show resolved*.
- **Notebook page**: *Re-run* and an *Actions* menu; the summary folds; the setup cell is hidden;
  the chart's timeline header reads the flight's local clock and zone, as the captions do (also on
  the Flight view). Time strings are short everywhere — `Jan 1 · 12:01–12:03 (+1:50 into the
  flight)` — with the full form on hover. The HTML export's header follows the page.
- The model sentence and *How it works* moved into the page's help; the *Move my workspace* banner
  can be dismissed (it stays in Settings → App).

### Journal (Spec 14 v0.20–v0.22)

- **A register you can read at a glance.** Change notices first, and only when there are any.
  Then one line per decision — a kind glyph, the title, the live effect as one phrase (*193 events
  · 51 flights*; grey and hollow when it does nothing), the date — grouped by kind in order of
  consequence: limit filters, excluded flights, changed settings and rule edits, disabled topics,
  pinned reference, research findings, annotations, acknowledged insights. Section headers carry
  the count and the total effect; annotations and acknowledgements start folded. A line expands to
  the value, the scope, the reason and note, the dates and a `⋯` menu with the actions. A search
  box and *by kind · by date · by flight* replace the nine kind chips; *Manage limit filters →*
  replaces the tab.
- **A research finding is a line, not a report.** `study_finish` now takes a one-sentence
  `finding`; the Journal shows the notebook's title and that sentence, with the summary one click
  away. Entries written before 1.1.1 are re-derived from their notebooks.

### Fixes

- The browser walkthrough's "nothing loaded from elsewhere" check had been failing since 1.1.0 on
  *Move my workspace*'s probe of `127.0.0.1:8420`; it now allows that one address and nothing else.
- The anonymised-export test searched compressed zip bytes; it now reads the entries.

## 1.1.0 — November 18, 2026

**Investigations: Claude investigates, EIS measures.** SlingologyEIS gains a third way in beside the
browser and the local server: a **Claude Desktop extension** (one `.mcpb` file, nothing else to
install) that lets your own Claude investigate your engine with EIS's instruments, write the
investigation as a Jupyter notebook you can read in the app or run in JupyterLab, and read the
Operators Manual and service bulletins from your own folders. The app itself learns to *look* —
period and swing strips on the flight chart, *Mark for Claude* on any window — and an **inbox**
raises recurring patterns from your flights for you or Claude to take up. Flights now carry their
route, resolved from GPS; documents and settings belong to the aircraft; and the **1.0.2** aircraft
log work, never released on its own, ships here.

**Existing workspaces:** the engine version moves to 1.1.0, so the next Sync offers to re-analyse
every stored flight; say yes once. Of the 124 test logs only the aircraft log's result changes
(1.0.2 below); the flights' *analysis* is otherwise identical, and the re-analysis is what fills in
the new flight facts — route, local times, takeoffs and landings, cruise DA and OAT.

**The acceptance case** is the N117ZS takeoff rpm oscillation: a 180 rpm swing every 3.8 s about
the governor's 5,700 rpm setpoint, in 94 of 100 full-power segments since April 2026, manifold
pressure in step at zero lag, fuel flow a second behind — found by hand in October, reproduced by
Claude through the tools in November, written up as a notebook with the OM's rpm-scheduled boost
target plotted over the samples (`docs/research/2026-10-takeoff-rpm-oscillation.md`).

### Investigations (Spec 16 v1.0, Spec 06 v1.1)

- **The Claude Desktop extension.** `slingology-eis-<version>-macos-{arm64,x86_64}.mcpb` on the
  release: a standalone Python with the engine, its dependencies and the built pages. Installed
  in Claude Desktop (Settings → Extensions → Advanced → Install Extension…), it runs one process
  that answers Claude's tool calls over MCP and serves the EIS pages at `127.0.0.1:8420` while
  Desktop is open. Settings: the EIS data folder, the aircraft, log folders. Unsigned for now:
  Desktop shows its warning. A `pip install "slingology-eis[investigations]"` and
  `slingology-eis mcp` in `claude_desktop_config.json` is the equivalent for developers.
- **33 tools in five layers** (`slingology-eis mcp tools`): `guide` first — the method, every
  tool's parameter forms with an example, the aircraft record and your notes, the documents, the
  workspace; raw material (`flights_list` with routes and names, `flights_find` by description,
  `flight_get`, `series_get`, `fleet_metrics`, `trends_summary`); the instrument (presets, slices,
  samples, the four questions, `signal_analyze`, `rows_compare`); the bench (`code_run`); context
  (`profile_get`, `aircraft_get`, `documents_list`, `document_read`, `journal_list`, studies);
  the record (`study_create`, `cell_append`, `study_finish`, the inbox, your marks). Writing tools
  are marked so Desktop asks before first use; nothing deletes logs, changes filters or limits,
  or writes Journal entries other than study findings. Four **prompts** in Desktop's `+` menu:
  *Investigate*, *Look at this inbox item*, *Before/after*, *Review new flights*.
- **The notebook is a Jupyter notebook.** `studies/<id>/notebook.ipynb`, authored by Claude cell
  by cell; code runs on a sandboxed bench (worker process, 60 s / 2 GB caps, no network, writes
  only under the study; a kernel-level boundary on macOS) against the **`eis` library** —
  `eis.flights`, `eis.find`, `eis.load`, `eis.slices`, `eis.cycling` / `coupling` / `groups` /
  `unusual`, `eis.compare`, `eis.signal`, `eis.metrics`, `eis.trends`, `eis.document`,
  `eis.logview`. The same functions the tools call, so a notebook's number is the tool's number
  and carries its OM reference and caveats. The notebook opens and runs unchanged in JupyterLab
  (`from slingology_eis import eis; eis.open(...)` is its first cell); outputs produced there
  show as *ran elsewhere* on the Research page until re-run or accepted. Re-run / accept /
  discard keep pending outputs beside the stored ones. A finished notebook reopens when a
  follow-up adds analysis and keeps its earlier summaries. Export is the notebook (zip) or an
  HTML page; import maps flights by fingerprint and marks cells whose flights are absent.
- **The log-view cell.** `eis.logview(flight, start, end, channels, marks)` embeds the flight
  chart for a window: a static strip chart everywhere, the live Flight view on the Research page,
  with *Open flight* to the whole flight at that time and those channels.
- **The Flight view learns to look.** A *Signal* toggle lights period and swing strips over the
  whole flight per channel; zooming shows the window's swing, period and coupling beside their
  OM references. **Mark for Claude** on any zoomed window: a note and a question (new or open);
  your questions sit in the inbox beside what EIS raised, each mark opening its flight at the
  window; Claude's notebook starts from your marks. A mark is where to look and a sentence — no
  analysis is stored with it.
- **The inbox.** A deterministic scan after each import, gated on recurrence (a pattern in 6 of
  the last 10 full-power slices at *normal* sensitivity; *quiet* 8/10, *curious* 4/10 in
  Settings → Research) raises candidates with their evidence — a repeating period, a shift, a
  group apart. Nothing runs unattended; resolution is yours (*nothing here*, *watch*, *acted*)
  or Claude's through a finished notebook.
- **The aircraft record.** A registry object every workspace belongs to: airframe, engine,
  propeller, controller, firmware, avionics, your **notes** for the investigator, and
  **documents folders** — the Operators Manual and service bulletins read in place from your own
  folders (PDF, Markdown, text; an index cache under the data root; never copied). Settings →
  Aircraft edits it and moves workspaces between aircraft; `guide` flags a workspace whose engine
  profile disagrees with its aircraft.
- **One research model.** The manual Research workbench of the `research` branch's first attempt
  — hand studies, question forms, the Signal and Compare screens, `.eisstudy` — is gone; the
  Research page is notebooks and the inbox. Spec 06 is now the *instrument* behind `eis.*` and
  the tools: slices (presets, condition rules, phase and hand slices), descriptors, the four
  questions with their result contract (finding, evidence, magnitude beside its reference,
  caveats), windows proposed from the data. Comparing is something you ask Claude.
- **What the website can do.** Everything but run code and talk to Claude: it renders notebooks
  (live log views included), shows the inbox and your questions, lets you mark windows, and
  invites the extension install where a bench or Claude is needed. **Move my workspace**: when
  the website finds EIS running on this computer it offers to move your browser workspace to it
  in one click (export → the local server's import → open the local pages); the local server now
  answers only loopback origins and, on that one route, the website's.

### Flights, workspaces and settings (Spec 01 v0.30, Spec 02 v0.24, Spec 03 v0.33)

- **Routes from GPS.** Departure, arrival and intermediate stops resolved against a bundled,
  offline airport table (OurAirports, 28,916 airports with a runway ≥ 300 m), with takeoff and
  landing counts, maximum altitude, cruise DA and OAT, and local start/end times (the zone from
  the log, else from longitude). AXIS logs, whose file names carry no airport, get routes too.
  The Flights list shows the route; **Find a flight** searches by description ("Oct 24, three
  landings, Bellingham"); a flight can be **named** in place.
- **Three ways to start a workspace**: *Create from logs*, *Import a workspace*, *Load from a
  folder* (Chrome and Edge keep the folder across visits; Safari reads it for the visit; the
  server and the extension link it).
- **Settings → Aircraft** (record, notes, documents folders, workspaces) and **Settings →
  Research** (inbox sensitivity). Every time the tools and pages show is the flight's local time
  with its offset.

### Fixes and small changes

- `groups` accepts `split: "source"` as shorthand; a wrong form names the valid ones.
- A cycle faster than the 1 Hz log can resolve (period under ~3 s with a clear peak) is
  described as such (`below_floor`) rather than as *no cycling*.
- `analyze_signal` gains `skip_onset_s` and suggests it when a window opens on a power ramp.
- Document search is case-insensitive; the OM reference text says *peaks at* rather than *top*.
- The bench drains a stopped cell's output before the *Stopped* message (CI's memory-cap flake).
- A straight-line window reports no period (CI flake).
- The local server's CORS is no longer `*`.

### Docs (Spec 13 v0.5)

*Investigating your engine* on the documentation site: the one model (look → mark → ask → read),
*What EIS measures*, the `eis` library, the tools and prompts, the notebook format; walkthroughs
for installing the extension, your first investigation, marking something for Claude, running a
notebook in JupyterLab, aircraft documents, your first workspace. Screenshots are shot from
synthetic data by script.

### Included from 1.0.2 (unreleased)

**The Garmin Pilot aircraft log.** The AXIS writes a second record of every power-up — the log it
hands to Garmin Pilot, which uploads it to flyGarmin — and SlingologyEIS now reads it and merges
it with the SD-card log of the same flight. Also: full chart detail when zoomed, an event's worst
moment on the chart, a light theme, the build shown in Settings, and a feedback link.

**Existing workspaces:** the engine version moves (to 1.1.0, with the work above), so the next Sync offers to re-analyse
every stored flight. Say yes once. Of the 124 test logs only the aircraft log's result changes
(it failed to load before); the 115 G3X logs and 8 AXIS SD-card logs analyse exactly as in
1.0.1.

#### The aircraft log (Spec 01 v0.25–0.26, Spec 02 v0.20, Spec 03 v0.28)

- **A fourth source format, *Aircraft log*.** Files downloaded from flyGarmin as
  `aircraft-log-<IDENT>-<UTC start>.csv` are recognised from their header. The clock is the
  file's UTC `timestamp` plus its constant UTC offset, rounded to the second (`localDate` and
  `localTime` are never used); engine hours come from the header's `tach1Out` and the
  end-of-flight hours from `tach1In`; `trueTrack` maps to track; `engine1ThrottlePosition` becomes
  a new channel, *throttle*. The file has no tail number, so the ident is read from the file
  name — a renamed file loads with an empty ident and the mixed-aircraft notice asks.
- **One flight, two records.** An AXIS SD-card log and the aircraft log of the same flight merge
  into one flight with two imports, whether they arrive in the same Sync, in different ones, or
  by upload — matched exactly or, when the SD-card log starts after the engine is running, by
  overlap. The aircraft log is analysed (it always covers the whole power-up, with the engine
  start and shutdown), and the merged flight keeps the id it was first filed under, so notes,
  filters and Journal entries stay attached. Two overlapping files of the same format are still
  resolved as before, keeping the more complete one.
- **Labels.** The Source column, Log preview, Log channels and the Journal name the four formats
  *G3X*, *Garmin Pilot*, *AXIS card* and *Aircraft log*; a merged flight's row shows the analysed
  file first and the other as *also: AXIS card*. The drop zone names the aircraft log.
- **ENGINE ECU classification on AXIS.** An SD-card log may open at boot (with the engine start)
  or with the engine already running; both are handled without a diagnostic, and the aircraft
  log's boot and cranking runs classify as ground start.
- **Anonymised exports** rename an aircraft log to `aircraft-log-ANON-n-<UTC start>.csv`.

#### Log channels (Spec 14 v0.18)

- A channel assignment may name one **Ignore value** — a number the input sends while its sensor
  isn't reporting (the AXIS analog inputs read 254 for the first seconds after boot). Readings
  with that value are treated as missing under the assigned name; the raw channel keeps them.
  The Journal entry states it.

#### Flight chart (Spec 07 v0.3)

- **Detail on zoom.** Zoomed to ten minutes or less, the chart fetches the visible stretch at full
  resolution and draws it in place of the whole-flight envelope, so the reading at the cursor is
  the log's own. `get_flight_series` takes optional `start_s`/`end_s`.
- **An event's worst moment.** The triangle still marks where a limit event started; selecting
  the event now adds a dashed line where it reached the value it reports, labelled
  *worst 49.0 psi*. Found from the log, not stored — no analysis change.
- Fixed: zooming out after opening an event no longer jumps back to the event's window.

#### App (Spec 15 v0.6–v0.8)

- **Light theme.** A dark/light setting (dark by default) with a sun/moon toggle in the top bar;
  every colour, chart palette and severity colour has a light value checked for contrast.
- **Top bar:** *Feedback* (opens https://feedback.slingology.synology.me/ in a new tab) and *Docs*
  on the left of a divider, theme and Settings on the right; the mark is larger.
- **Settings → App → About:** *This build* — version, build commit and date, *· modified* for a
  build from uncommitted changes — and *Report a bug or request a feature*. The offline-cache
  update notice names the same build.
- **Offline updates:** a new release that the browser had already begun installing when the page
  loaded is now taken up at once, instead of waiting for every tab of the site to close.
- Flights: the date and folder groups share one set of column widths; long file names are cut
  with an ellipsis, whole on hover.

#### CLI

- `slingology-eis flights` lists a flight exported twice (SD card and Garmin Pilot) once, says
  *N duplicate exports merged*, and lists the merged copies with `--show-excluded`. Listing only.

#### Documentation

- The pilot documentation site gains the research paper (Edition 0.4), a sample workspace
  (release `sample-workspace`), header links to the app and the feedback board, and pages updated
  for the browser-first app and the four log formats.

---

## 1.0.1 — October 19, 2026

**The in-browser release.** The merge of the `pyodide` branch into `main`. SlingologyEIS now
runs in two ways over one engine: as before, a local server on your own computer
(`slingology-eis serve`), and new, **entirely inside your browser** from a hosted static site —
the Python engine runs in a Web Worker under Pyodide, your workspace lives in the browser's own
storage, and your logs are read from the folder you point at and never leave your device. Both
modes produce byte-identical analyses. Also in this release: the pilot documentation site, the
Slingology visual identity, and a second Garmin AXIS log's findings.

**Existing workspaces:** the version jump from 1.0.0 marks every stored flight for re-analysis
on the next Sync. Say yes once. The only analysis change since 1.0.0 is the AXIS CAS alias
normalisation (below); G3X logs are unaffected.

### Running in the browser (Spec 04 Part B)

- **Open the hosted site and it works.** No install. On first visit the page loads the pinned
  Pyodide runtime, numpy, pandas and the engine wheel into a Web Worker; later visits are a
  warm start of a few seconds, with the loading state shown. The runtime is self-hosted with the
  site, not fetched from a CDN. (Working with no network at all — a service worker precaching
  the runtime — is the next step, BACKLOG P1.)
- **Your workspace is in the browser.** The data root — the same `registry.json`, settings and
  `workspaces/<id>/` layout the server writes to disk — lives in the browser's origin private
  file system (OPFS), confirmed to persist across reloads and browser restarts on macOS Chrome
  and Safari. Settings → App → *Storage* shows the space used in total and per workspace, whether
  storage is persistent, *Export all*, and *Delete all data* (back to first run without a reload).
- **Your logs are read from your folder.** Flights has *Choose folder…*: Chrome keeps the folder
  handle between visits (an *Allow access* prompt on return); Safari can't, so each visit offers
  *Not connected — reconnect* with a one-time note that analyses are already here and
  reconnecting is only needed to sync or open charts. Dropped folders work in both. A folder is
  listed once per session and again only on Sync, reconnect or add; Flights opens from the
  stored documents alone without re-reading any log (each known log's path, size and modified
  time are recorded beside its fingerprint). A file over 100 MB is refused with a message.
- **One host, three transports.** The 90 operations, their dispatcher and the active-workspace
  context moved from the HTTP server into a transport-neutral host (`slingology_eis/host.py`);
  `server.py` is now only HTTP, and `browser_host.py` is the worker's Python entry. Every
  operation that reads raw logs is a coroutine that pauses on a file request the page fulfils —
  the server and CLI, whose sources read from disk, run it inline and behave exactly as before.
  The scan streams: one log read at a time, every byte-dependent step done while it is in hand,
  then released. The same operations tests run in-process, over HTTP, and under Pyodide in
  Node.js.
- **The page asks the host what it can do**, never which host it is: `runtime.json` names the
  mode (`{"host":"server"}`, served by `serve` itself, or `{"host":"browser", …}` shipped with
  the static site), and the UI gates each control on `get_capabilities` (choose a folder, add a
  folder by path, persistent-storage status, data location, download URLs). Server-only
  operations answer `UNSUPPORTED_IN_HOST`. A missing `runtime.json` says *This installation is
  incomplete* rather than guessing.
- **Measured** (Spec 04 §7): the 120-log test set synced in headless Chrome from the static
  build — all 58 flight analyses and the export's documents byte-identical to server mode; heap
  peak 277 MB; a rule-edit preview ≈180 ms, so Spec 14's preview is live in both modes. iPad is
  deferred, not a current target.
- **What the browser mode can't do:** choose a data location (storage is the browser's), add a
  folder by typed path, or hand the OS a download URL — exports arrive as ordinary browser
  downloads.

### Packaging

- **`pip install slingology-eis` then `slingology-eis serve` needs no Node.** The wheel carries
  the built web UI as package data, with the engine profiles and topic help, so the server mode
  runs from the wheel alone. The git-checkout path (`npm run build`) remains for development.
- **Static-site build target:** `npm run build:browser` emits one folder — `index.html`, the UI,
  `runtime.json`, the pinned Pyodide files and the engine wheel — for any static host. Nothing
  depends on cross-origin isolation, so GitHub Pages serves it. The Pyodide version is pinned in
  `PYODIDE_VERSION`.
- **CI** builds the wheel and the static site from the same commit and runs the Python suite,
  the web tests, and the operations tests under Pyodide in Node.

### Pilot documentation site

- `docs/` now holds the pilot documentation, built with MkDocs Material and published to
  **https://alchemygeek.github.io/Rotax9iSEIS/**: thirteen concept pages (what EIS tells you,
  why FADEC is different, logs/flights/workspaces, phases of flight, limits and events, topics
  and insights, your reference, your decisions, the Journal, Trends, cylinder balance, sharing a
  workspace, the topics), four walkthroughs (first workspace, first flight, insight to decision,
  export/import), and reference pages (OM limits generated from `engines/*.json`, settings,
  glossary, further reading). Each concept page carries an *In brief* block on top and *how it
  works* below, with hand-drawn diagrams and screenshots from a real workspace; derivations are
  left to the specs and the research paper. `docs/README-docs.md` says how to build it. The
  specs and research paper stay under `docs/` for developers, outside the site's navigation.

### Branding (Spec 15)

- SlingologyEIS takes its place in the Slingology app family: the shared aircraft-silhouette
  icon and **SLINGOLOGY / EIS** wordmark, and EIS's own colour, a muted slate-blue (`#3D5A73`)
  chosen to stay clear of the severity and phase palettes. Applied to the web UI (logos,
  favicons) and the documentation site.

### Garmin AXIS, second log (Spec 01 v0.24) — engine 1.0.1

- The AXIS column set **varies between logs** (102 columns on one, 117 on the next —
  autopilot and terrain/traffic fields appear only when used); mapping is by column name,
  unknown columns are tolerated, and nothing depends on column count or position.
- **AXIS CAS wording is normalised to the G3X's** through a per-source alias table (*EFIS ON
  BACKUP* → *EFIS ON BKUP*, *NAV ON BACKUP* → *NAV ON BKUP*), joined with ` / ` as the G3X
  does; *TER N/A* is matched before the splitter so its `/` isn't read as a separator. This is
  the 1.0.1 engine bump: a stored AXIS analysis from 1.0.0 names those alerts differently.
- A log that opens with the engine already running raises nothing beyond
  `LOG_RESAMPLED_TO_1HZ`. Whether AXIS names the ECU alert `ENGINE ECU` is still unconfirmed —
  neither AXIS log carries one.

### Fixes

- **CLI: a configured data location wins.** With `SLINGOLOGY_EIS_HOME` or a chosen location set
  and no `--workspace`, a command uses that location's active workspace, and stops with a usage
  error (naming the folder and how to create a workspace) if it has none — nothing is written to
  a checkout's `data/` any more. The developer-checkout fallback applies only when nothing is
  configured.
- A first run with no workspace shows an empty Journal and real Settings instead of an error or
  the sample page.
- *Delete all data* returns to the first-run state in place; the progress line counts analysed
  flights; a folder can't be listed twice in one walk.

### Tests

- Python suite: 910 tests at the last branch commit (unit, contract, CLI, characterization, and
  the operations tests three ways); web: 198 vitest tests; browser parity and UI walk-through
  runs under `spike/browser-host/`; the OPFS persistence probe under `spike/persistence/`.

### Known at release

- `npx vitest run` still exits non-zero on the jsdom `scrollIntoView` error (BACKLOG P5)
  although every test passes.
- Browser mode is validated on macOS Chrome and Safari only; iPad is deferred. Safari does not
  keep folder access between visits (by design of the browser).
- The browser mode needs the network to load the runtime on each visit until the service worker
  lands (BACKLOG P1). Pyodide interpreter snapshots, which would cut the warm start further, are
  experimental and not used.

---

## 1.0.0 — October 17, 2026

**The web UI release.** This is the merge of the `webui` branch into `main`: everything built
since 0.11.0 (September 23), when SlingologyEIS was a command-line toolkit with "a future browser
UI" in its README. It now runs as a local web application — `slingology-eis serve`, then open
`http://127.0.0.1:8420/` — over the same engine the CLI uses. Logs stay in your own folders; the
app references them and never copies or uploads them.

**Existing workspaces:** the version jump from 0.30.0 marks every stored flight for re-analysis.
On the next Sync the Flights page will say *"Found N flights needing re-analysis. Analyze now?"*.
Say yes once. Between 0.30.0 and 1.0.0 no G3X log's analysis changed; the version also covers
two small behaviour changes that alter no real log's result (the airport hint is read only from
Garmin `log_…` file names; the EGT-split check runs only on an engine whose OM defines one).

Engine versions 0.12.0 to 0.30.0 were cut on the branch as the work landed; the ledger at the end
of this entry maps each number to the behaviour change it carried, for anyone reading a stored
`engine_version`. The entries for 0.14.0–0.22.0 below this one were written at the time and are
kept as they were.

### Web UI and local server

- **`slingology-eis serve`** starts a local server on `127.0.0.1` (default port 8420) that serves
  the built web UI from `web/dist/` and a JSON RPC API at `POST /rpc`. The UI is a React/Vite
  single-page app (`web/`), built once with `npm run build`. Nothing listens on the network and
  nothing is sent anywhere.
- **Navigation:** Flights · Trends · Journal · Settings (gear). Each is described below. The
  Baselines, Annotations and ECU pages that existed on the branch at various points are gone;
  their old routes redirect to where the function now lives.
- **Offline-first with fixtures:** every view renders a sample workspace when no server is
  reachable, so the UI can be developed and tested without one. A server error on a page shows
  the error and a way back instead of a blank app.
- Tested on macOS Chrome, macOS Safari and iPad Safari; no other platforms are checked.

### Workspaces (Spec 02)

- **Any number of workspaces, one active at a time.** A workspace is an app-managed folder
  holding derived results only — per-flight analyses, the fleet reference, rules, filters, notes,
  the Journal — under `~/SlingologyEIS/workspaces/<id>/` for a packaged install or `data/workspaces/`
  in a git checkout, with `registry.json` beside them. Create, switch, rename and delete (typed
  `DELETE` confirmation) from the UI; `slingology-eis workspace list|create` from the CLI.
- **Log folders are referenced, never copied.** A workspace watches one or more folders
  (subfolders included). Flights are identified by a content fingerprint, so a renamed or moved
  log is re-matched rather than duplicated; a log that disappears is kept as *missing* and keeps
  its place in the reference until it is removed; a missing log that reappears is recovered.
- **Log admission.** Every discovered file is classified before it becomes a flight: ground
  session (no airborne phase), short flight (airborne time under `min_flight_duration_min`,
  default 10, in `config.json`), or corrupt log (an internal gap over 5 minutes). Skipped logs are
  recorded in `exclusions.json` with the reason, listed under *Skipped* on the Flights page, and
  can be included again. Duplicate exports of the same flight collapse to one. The same classifier
  runs in the CLI loader, the folder scan and drag-and-drop import, so the three can't disagree.
- **Unreadable logs are said so, with the reason.** A file the loader can't read, or one that
  reads but fails analysis, is recorded in `unreadable.json` (*Format not recognised — not a
  Garmin engine log this app can read*, or *Couldn't be analysed …*), shown as *Unreadable* on
  Flights, not offered by Sync again, and retried after an engine update or when the file changes.
  One such log never stops the others.
- **Where your data lives is yours to choose.** The data root — `registry.json`, app settings,
  `workspaces/` — defaults to `~/SlingologyEIS` (or `data/` in a git checkout) and can be moved
  from Settings → App or `slingology-eis data-location set PATH`: the data is copied into an empty
  folder and checked, the old copy is kept, and the choice is remembered in a per-user
  `location.json` (`SLINGOLOGY_EIS_HOME` overrides it). A chosen location that is missing — an
  unplugged drive — opens on a notice with *Try again*, never silently on the defaults.
- **Share a workspace.** Settings → App → *Export workspace…* writes `<name>.eisworkspace` (your
  settings, decisions and a flight manifest — never analyses) or, with *Include logs*, a
  `<name>.zip` holding it and the logs. *Anonymise logs* replaces the aircraft with a pseudonym,
  blanks the GPS, nav and radio columns, gives the files neutral names and recomputes every id,
  and the dialog lists where your own notes still name the aircraft. *Import workspace…* takes
  the zip or the `.eisworkspace` as is, refuses an export from a newer engine, creates a new
  workspace, links the zip's own logs, matches the sender's flights (found / missing / extra) and
  lands on the Sync prompt; the sender's decisions stay dormant until their log arrives. CLI:
  `export-workspace`, `import-workspace`.
- **Flight exclusions from the reference.** A flight can be excluded from (and re-included in)
  the fleet reference with a reason, from the Flights row or the Flight view header, through one
  dialog that previews how many other flights' verdicts would move. CLI: `flights
  [--show-excluded]`, `exclude FILE --reason`, `include FILE`.
- **Mixed-aircraft notice.** A workspace with more than one tail number is told so (one aircraft
  per workspace is the recommendation), with aliases for ident typos.
- **Sync asks before analysing.** Sync discovers moved, missing, recovered and new logs and stale
  flights, then asks once: *"Found N new logs and M flights needing re-analysis. Analyze now?"*.
  *Not now* leaves the work visible in the table as *Needs analysis* / *Needs re-analysis* with an
  *Analyze N* button. Analysis runs with per-flight progress. Three or more dropped files get the
  same question; one or two analyse immediately.

### Flights

- One row per flight: date, duration, insight count and worst severity, source folder and format
  (G3X / Garmin Pilot / AXIS), reference membership (✓ / ✕ with the reason on hover). Status filters, a *Skipped (N)* panel for logs that
  were not admitted (category, reason, date, recording and airborne minutes, *Include*), and an
  onboarding drop zone while the workspace has no folders; after that, *Add logs…* and *Sync*.
- **Log preview** (`/logs/<file name>`): a read-only page for a skipped log — header, the full
  timeline chart, CAS alerts and ENGINE ECU runs by class — with one action, *Include this log*.

### Flight view

- **Header** with the flight facts row — figures a pilot records rather than judges: fuel burned,
  cruise nm/gal, cruise fuel flow, lane check (*both lanes ✓ / one lane only / not detected*) —
  and the flight's reference status.
- **Timeline chart** (Spec 07): channel presets (shipped set in `chart_presets.json`, user presets
  saved from the chart and managed under Settings), a searchable grouped channel picker with
  individual cylinder EGTs, per-channel min/max downsampling that preserves peaks, phase tint
  with the phase named in the cursor readout, per-phase time totals, zoom, and an evidence jump
  from any insight that outlines the window it came from. Chart state carries across flights
  within a session.
- **Events section** between the chart and the topic cards: one chronological table of every
  event on the flight — OM-limit exceedances and CAS events (today ENGINE ECU runs on the
  ground or in flight) — each with *Chart*, *Add a note* and *Filter…* actions, numbered markers
  on the chart (▲ limit, ◆ CAS). Events tolerated by a filter collapse to one line per limit;
  a breach is marked *beyond your filter*; a CAS row expands to its engine context and the
  flight's runs by class.
- **Topic cards** follow a roster rule: a card is expanded when it has something to say (a fired
  insight, a mirrored OM-limit badge, a *Reference changed* / *Rule changed* marker, or a validity
  note) and is one line otherwise. Every topic has a `?` with a one-paragraph, aircraft-neutral
  explanation (`slingology_eis/help/topics.md`; CLI `explain`). A disabled topic stays as one line
  with *Enable*.
- **Rules are edited in context.** Triggers show read-only on the topic card; *Edit rules…* (or
  *Edit trigger* from an insight) opens a side panel that edits all of a topic's triggers and its
  enabled flag, previews the effect on every flight in the workspace before *Apply*, and records
  the edit in the Journal. *Reset to shipped* and *Revert* restore the exact previous values. The
  standalone rule playground page is retired.
- **Every decision control states its scope** before use — *This flight only* or *All flights in
  this workspace* — in the dialog and on its Apply button.
- **Notes** on any insight, event or ECU run; they survive re-analysis and the insight-id changes
  of 0.17.0.
- **Insights filtered by flight phase** (persisted), applying inside multi-event cards too.

### Trends — a change page (Spec 12)

- Trends asks *is my engine changing*, not *pick a metric*. A **change summary** ranks metrics by
  **shift** — the recent window (last 10 engine hours, at least 5 flights, at most 15; tunable in
  Settings) against the reference, in σ — with an OM or filter-edge crossing outranking everything
  and **bend** as a qualifier. A **shift history** keeps every past change event; the Trends nav
  item shows a count of open ones.
- **Panels** are declared per topic in `docs/specs/topics/register.json`: cylinder balance (four
  deviation lines, hottest-cylinder strip, usual-hottest chip; coupled cylinders summarise as one
  row), thermal, boost/power (takeoff-MAP residual as a new fleet metric), and a planning panel for
  fuel. **Per-limit panels** are generated for every limit that is filtered or has ever fired, and
  one per classified CAS alert: an event strip, **event frequency** as the primary change signal,
  peak excess under it, time-above behind a toggle, and the OM line with its margin. Panels are
  tiered — qualifying first, trendable next, a collapsed *Never exceeded (N)* group last — with
  per-panel detail strips and a whole-history fit line.
- **Readiness badges** (*filtered / building / no recent / no events / rare / insufficient*) on
  every strip and summary so a metric that cannot yet be trended says so where its name is.
- **Pin the baseline** per metric to the flights visible in the current zoom (or the recent
  window), with a confirmation that predicts whether unpinning changes the summary; pinned state
  is visible on every strip. Stratified metrics compare within their OAT or density-altitude band.

### Limit filters and change monitoring (Spec 09)

- 0.17.0–0.22.0 below describe the mechanism as it shipped: one insight per limit, merged events,
  per-limit baseline metrics, filters by magnitude and duration with preview, the change monitor
  (Breached / Drifting / Review due / Quiet / Collecting / Stable) against a frozen reference, and
  copying filters between same-engine workspaces. Since then:
- **WARNING limits are filterable again, with a required note** (reverses 0.20.0): a consistent
  WARNING exceedance can be a sensor or calibration artifact as easily as a real issue, and the
  engine can't tell which, so the pilot records which it is. `oil_press_min` stays unfilterable.
- **Phase-of-flight exclusion** (Phase 8, 0.30.0): a filter can list phases to exclude; an event
  lying wholly within them is suppressed (*suppressed (phase: …)*), stays in the monitor's metrics
  so growth still drives *Drifting*, and is never a breach. Not offered on `rpm_takeoff_max`,
  overboost or CAS targets. Suppression reason order is phase › magnitude › duration, so a filter
  with no phases keeps the labels it had.
- **Filters on CAS events:** a filter targets a limit or a classified CAS alert (`ENGINE ECU`);
  CAS filters are duration-only and monitored by event frequency.
- **No hidden floors; an advisory instead:** drift compares against the reference flights' actual
  spread, and a limit exceeded on fewer than 5 of the last 20 flights can still be filtered but the
  editor says it isn't advisable. Filter cards read in pilot terms (what was compared with what)
  with the statistics behind *How was this decided?*; reference flights are shaded only while the
  filter is drifting; charts show units; a limit no flight has passed says so instead of showing
  two empty charts.
- **RPM limits and overboost** (0.22.0): the OM's two RPM rules were encoded wrongly — 5,500 rpm
  continuous raised a CAUTION on every takeoff, and a short run above 5,800 rpm went unreported.
  Overboost is now the single owner of the 5-minute takeoff-power rule and is reported by
  `limit_exceedances` as an ordinary event; `rpm_continuous_max` is retired; `rpm_takeoff_max` is
  a plain ceiling.
- Engine-running gates on `fuel_press_min`, `rpm_idle_min` and `volts_min` (checked only at or
  above 1,000 rpm) and an idle-established condition on `rpm_idle_min`, removing the 0 psi / 0 rpm
  / 0 V "exceedances" a log records before start and after shutdown.

### Journal and Settings (Spec 14)

- **Journal** is a register of the decisions in force in the workspace — limit filters, rule
  edits, disabled topics, flight exclusions, pinned references, notes — one entry per decision,
  most recently changed first, with kind chips, grouping by date or flight, the decision's current
  effect computed live (*changes the verdict on N other flights*), and *Edit* / *Remove* with scope
  captions and a preview. Reversing a decision removes its entry; a decision whose basis has moved
  (a Breached or Drifting filter, a zero-effect edit) carries a notice until confirmed. Decisions
  made before the Journal existed are imported on first read. Stored in `journal.json`.
- **Reference-change markers:** when an exclusion or a rule edit moves another flight's verdict,
  that flight's card says *Reference changed* / *Rule changed*, why, and offers *Revert*.
- **Settings** has three tabs. *Engine*: the active profile and its full OM limit catalogue with
  the phase-aware suppression rules, read-only. *Reference & Models*: outlier z-threshold with
  per-metric overrides, the recent window and OM margin, pinned references, contributing flights
  with *Rebuild reference*, the takeoff-MAP model (R², n, residual SD, *Refit*), n_min per topic,
  stratification bands. *App*: data location, share a workspace (export / import), chart presets
  (rename, reorder, duplicate, delete), tail-number aliases.
- **A changed setting is a Journal decision.** Every results-affecting setting that differs from
  shipped (outlier z-threshold, recent window, OM margin, membership, frequency delta, per-metric
  overrides, log-channel assignments) is a Journal entry with its current and shipped values and a
  live effect; Settings marks it, links to the entry, and offers *Reset to shipped* for that
  setting alone. The separate settings changelog that existed on the branch is gone.
- **Engine tab → Log channels:** every raw channel seen in the workspace, which source logs it,
  its observed range, and — for general-purpose analog inputs — the registry channel the pilot
  assigns it to (e.g. *analog 7 is CO ppm*). An assignment is a changed setting, applies
  workspace-wide, and marks affected flights for re-analysis.
- **Inline help** (ⓘ, opens on click) on the settings and triggers that aren't self-explanatory,
  from one registry.
- Every user-facing "baseline" became **"reference"**; internal identifiers are unchanged.

### Analytics topics — admission and register (Spec 10)

- Every topic now has a written case for existing — admission criteria, evidence grade, and a
  per-engine status (*Admitted / Admitted (provisional) / Unverified / Research / Removed*) —
  recorded in `docs/specs/10-analytics-topic-admission.md` and the test-checked
  `docs/specs/topics/register.json`. Status is per engine profile: topics validated on the 916iS
  are *Unverified* on the 912iS/915iS until data from such an aircraft exists, and the
  Flight view says so.
- **Removed:** `oil_coolant_ratio` (no sourced mechanism; the oil–coolant balance idea is
  candidate C5), `egt4_elevation` and `flight_phase_mix`. **Moved to Research:** `climb_thermal_rate`
  (no conditioner found that makes it discriminating). **Retired:** `cylinder_rank`'s
  hot-cylinder-changed insight (`egt_cyl_deviation` always fires first; the rank stays as context).
  **Folded:** `egt_spread`'s baseline insight into the cylinder insight whenever both fire.
- **Planning numbers leave the topic set:** cruise nm/gal, cruise fuel flow and fuel burned are
  flight facts in the header, with no insight.
- **One owner for events:** `limit_exceedances` reports every OM-limit and CAS event; a topic that
  references a limit (oil peak, coolant peak, overboost, ENGINE ECU) shows a mirrored badge and
  names it in its analysis line but never emits a second insight. `oil_temp_peak` and
  `coolant_temp_peak` lose their threshold triggers accordingly.
- **Takeoff MAP tolerance comes from the model:** 2 × the leave-one-out residual SD, with a
  fitted-range guard, replacing a hard-coded 20 hPa that fired on half the flights.
- **Limit saturation is ours to fix, not the pilot's:** acceptance tests require a nominal
  synthetic flight to raise zero events on every profile and bound how many real flights any one
  limit may fire on, with a per-aircraft allowlist (`fuel_press_max`, `rpm_idle_min`,
  `rpm_takeoff_max` on N117ZS, each with its diagnosed cause) for the ones traced to the aircraft
  rather than the encoding.
- **Stratified baseline comparison:** `baseline_deviation` compares a flight against the
  leave-one-out baseline of its own weather band (OAT or density altitude) once the band has
  enough flights, and the insight text says which (*your other warm flights, n=14* vs *all your
  flights, n=23*). Removes the seasonal false positives and makes insights agree with the
  stratified Trends view.

### Log sources: G3X, Garmin Pilot and Garmin AXIS (Spec 01 §6.5)

- **Garmin AXIS exports are read** alongside G3X-direct and Garmin Pilot files. The AXIS CSV
  (three-row header, camelCase columns, ~0.83 Hz) is mapped onto the same channel registry in
  the loader, so nothing downstream changes: the ident is `tail_number`, engine hours come from
  the first `e1TachTime` row (the same meter the G3X wrote), and the frame is put on a 1-second
  grid — numerics interpolated across holes of up to 2 s, text and CAS carried forward, longer
  holes left missing, filled rows flagged and their share reported. G3X logs are never resampled.
- **General-purpose analog inputs are never mapped by assumption.** They enter raw as
  `gp_analog_<n>` and appear under a registry name only once the pilot assigns them in Settings
  (above). `onGroundState`, `flightTime` and `e1TachTime` are carried raw and not used by phase
  detection or admission, so a reference built from G3X flights stays valid for AXIS flights of
  the same aircraft.
- The flight fingerprint's second element is now the source identity (G3X `system_id`, AXIS
  product name); an unrecognised file is rejected naming all three layouts.

### ENGINE ECU and CAS events (Spec 01 §8.6, Spec 10 D18/D19)

- **Runs are classified by flight phase, not by heuristics.** Contiguous ENGINE ECU rows merge
  across gaps under 5 s and count as a run from 3 s; shorter ones are sub-threshold blips. Classes:
  GROUND_START, LANE_CHECK (in the OM run-up band — 4,000 rpm ± 500 on the 912iS/916iS, 2,500 on
  the 915iS — stationary, short), GROUND, IN_FLIGHT (needs rows in an in-flight phase *and* above
  taxi airspeed), GROUND_SHUTDOWN (the engine stops and stays stopped, whatever the phase labels
  say). The old RPM-fraction, voltage-decline and IAS heuristics, the POWERUP/SHUTDOWN names and
  the "requires investigation" text are gone.
- **Corrected finding:** the "four in-flight ENGINE ECU events" the earlier classifier reported on
  N117ZS were ground events — most of them single-row blips at engine start. On the full log set
  the result is **0 in-flight runs**, 3 ground runs (all below the lane-check band), 325 runs in
  all. `engine_ecu_inflight` is *Admitted (provisional)* in the register: mechanism sound, positive
  case never seen.
- **ENGINE ECU runs on the ground or in flight are CAS events** in the same event list as limit
  exceedances, with the reason they are not a lane check; a lane-check summary (both lanes / one
  lane / not detected) is a flight fact. The separate ECU page is removed.

### Phase detection

- Three fixes for real flights that collapsed into one TAXI or ENGINE_START phase (departure and
  arrival elevation mismatch; a takeoff-roll gate that a turbocharged iS spools through within one
  1 Hz sample; a barometric warm-up transient dominating the field-elevation estimate; a 10 kt
  ground-idle IAS ceiling several aircraft never dip under). 0.15.0, 0.16.0.
- Return to the ground after landing at a higher field (0.21.0).
- Ground-session detection uses the phase detector itself (any airborne phase) instead of a
  separate RPM/IAS heuristic.
- `notebooks/06_phase_regression.py --save/--compare` snapshots every log's phases, metrics and
  exceedances and reports exactly what a change moves; CLAUDE.md requires it before touching
  phase, limit or metric heuristics.

### Engine profiles

- **912iS is VERIFIED** against OM-912 i Series Edition 2 / Rev. 2 (September 2025): all limits
  from Chapter 2.1, with the manifold-pressure and EGT-split limits deliberately absent because the
  OM defines none for a naturally aspirated engine. 915iS (OM-915 i A/C24 Ed. 0 Rev. 4) and 916iS
  (OM-916 i/C24 Ed. 0 Rev. 1) were already verified.
- **914iS is removed.** Rotax's 914 is a carburetted turbo engine, not an iS engine; there is no
  OM for a "914iS" and the placeholder only copied 915iS values. Naming it now fails with that
  explanation instead of loading another profile; a workspace created on it can still be deleted.
- **The EGT-split check runs only where the OM defines one.** A profile without an `egt_spread`
  block (912iS) gets no split check, no split limit in the catalogue and no "OM limit" sentence;
  previously every 912iS flight was checked against the 916iS's figures. The 912iS `rpm_idle_min`
  idle-established condition dropped by the OM rewrite is restored (its gate is the 912iS's own
  1,400 rpm floor).
- Every limit has a stable `id`; profiles carry `exceedance_merge_gap_s`, per-limit `min_rpm`,
  `requires_reached_since_start`, `stratify_by`, `filter_policy` (filterable, note required,
  phases allowed, pilot-facing reason), the `cas` run-extraction block, `expected_hot_cylinder`,
  and the lane-check run-up band with its OM citation.

### CLI

- New subcommands: `flights [--show-excluded]`, `exclude FILE --reason`, `include FILE
  [--reason]`, `workspace list|create NAME [--tail-number]`, `data-location [set PATH]`,
  `explain [TOPIC]`, `export-workspace [--include-logs] [--anonymise] [--out DIR]`,
  `import-workspace PATH [--name N] [--logs FOLDER] [--yes]`, and `serve [--port]`. `--workspace`
  accepts a registered workspace name or id as well as a path. `report` applies the workspace's
  filters. `ecu --json` reflects the new run classes and skips an unreadable log with a note.
  The `export-bundle` stub is gone, replaced by workspace export.
- **Fixed:** shared options given *before* the subcommand (`--workspace X import …`) were
  silently overridden by the subcommand's defaults; they now work in either position, and the one
  nearer the subcommand wins when both are given.

### Notebooks and tests

- `notebooks/05_limit_events_report.py` (per-limit event statistics by weather band, used to
  choose the merge gap and stratification) and `06_phase_regression.py` (above). Notebooks 02/03/04
  use the new ECU classes.
- Python suite: 670 tests (unit, contract, CLI, characterization) at the last branch commit;
  those gated on the private log set skip without it. Web: 169 vitest tests. Frozen fixtures
  (`tests/characterization/golden/`, gitignored; `web/src/fixtures/`) regenerated for the grown log
  set with every regeneration confirmed additive.
- `CLAUDE.md` records how a session fetches the private `EIS-Test-Data` logs and the phase
  regression rule.

### Known at release

- `npx vitest run` reports an unhandled `scrollIntoView is not a function` from jsdom
  (`Trends.tsx`'s panel scroll) and exits non-zero although all 169 tests pass. Tracked in BACKLOG.
- The 912iS topic-help text cites an EGT-split limit the 912iS OM doesn't define (one expected
  test failure).
- AXIS is validated on one log (2026-10-14). Whether AXIS names the ECU alert `ENGINE ECU` is
  unconfirmed — that log carries none — and engine paths that count rows as seconds rely on the
  loader's 1-second grid rather than timestamps.
- `loader.log_summary()` would raise on a log that reaches cruise without a fuel-flow channel;
  no real log in the set lacks one.

### Engine version ledger, 0.12.0 → 0.30.0

Each number is what a stored flight's `engine_version` meant. Entries 0.14.0–0.22.0 are written
up in full below.

| Version | Date | Behaviour change |
|---|---|---|
| 0.12.0 | Sep 24 | Web UI and multi-workspace server. `outlier_z_threshold` resolved from one place; ECU per-run context computed for all fields (was 2 of 10); EcuAnalysis schema/types aligned. |
| 0.13.0 | Sep 26 | Pilot notes; per-channel min/max downsampling (peaks were understated); chart presets. |
| 0.14.0 | Sep 26 | Cylinder balance: learned hottest cylinder, per-cylinder deviations, `egt_rank_stable` fixed. |
| 0.15.0 | Sep 28 | Three phase-detection fixes (flights stuck in TAXI). |
| 0.16.0 | Sep 28 | ENGINE_START → WARMUP gate widened to IAS < 30 kt (7 flights stuck in ENGINE_START). |
| 0.17.0 | Sep 30 | Stable limit ids, 30 s event merging, one insight per limit, `limit_ref` thresholds. |
| 0.18.0 | Sep 30 | Per-limit baseline metrics with `stratify_by`. |
| 0.19.0 | Sep 30 | Limit filters, preview, change monitor, copy filters. |
| 0.20.0 | Oct 1 | WARNING limits unfilterable (since reversed); `fuel_press_min` gated on 1,000 rpm. |
| 0.21.0 | Oct 1 | Return to the ground after landing at a higher field; takeoff MAP from the first real departure. |
| 0.22.0 | Oct 3–4 | Overboost owns the 5-minute rule, `rpm_continuous_max` retired (Spec 09 Phase 6); `rpm_idle_min` gated on 1,000 rpm. |
| 0.23.0 | Oct 4 | Spec 10 Phase A: `oil_coolant_ratio`, `egt4_elevation`, `flight_phase_mix` removed; `climb_thermal_rate` and `cylinder_rank` disabled; planning numbers to the flight summary. |
| 0.24.0 | Oct 4 | Merge of the two 0.22/0.23 lines; no further change. |
| 0.25.0 | Oct 4 | Spec 10 Phase B: `limit_refs` and mirrored badges; cylinder deviation names the hottest-cylinder change; `egt_spread` folds into the cylinder insight. |
| 0.26.0 | Oct 5 | Spec 10 Phase C: takeoff-MAP tolerance from leave-one-out residuals with a fitted-range guard. |
| 0.27.0 | Oct 6 | Spec 10 Phase D: `register.json`; `volts_min` engine-running gate; `rpm_idle_min` idle-established condition; saturation allowlist; `oil_press_min` gate on 912iS/914iS. |
| 0.28.0 | Oct 6 | Spec 10 Phase E: topic help, unverified-on-this-engine note, mixed-aircraft notice and aliases. |
| 0.29.0 | Oct 13 | ENGINE ECU runs classified by flight phase; `cas` block in every profile. |
| 0.30.0 | Oct 15 | Filters: phase-of-flight exclusion; suppression reason order phase › magnitude › duration. |

Web-only work between those numbers (Spec 12 Trends, Spec 14 Settings/Journal, CAS events on
the Flight view, the Flight view restructure, Flights Sync) never changed a stored analysis and so
never bumped the engine; it is described above.

---

## 0.22.0 — October 4, 2026

**Idle RPM minimum no longer fires with the engine stopped.** It is now checked only at or
above 1,000 rpm, the same gate fuel pressure minimum has had since 0.20.0. A log that records
0 rpm for a while before the engine starts counted that as an idle exceedance 1,800 rpm deep,
which also squashed the filter chart for this limit.

- **Effect on the N117ZS logs** (all 107, checked before and after): 2 logs change. Two 0 rpm
  events before engine start are gone (log_20260706_160502, log_20260718_141654). On
  log_20260718_141654, the 35 s of idle below 1,800 rpm right after start is now reported on
  its own, worst 1,080 rpm (the first second of spool-up).
- **Filter charts:** a limit none of your flights has gone past (e.g. fuel pressure minimum)
  shows "nothing to chart" instead of two empty charts. The charts' Y axes show units, and the
  filter row's "from flight" link is gone (Edit works in place).
- **Reference flights are shaded only while a filter is drifting**, with a line under the drift
  reason saying what the shaded area is. Otherwise every flight is one colour (red if beyond
  the filter).
- Existing workspaces re-analyse their flights on the next scan (engine version change).

**Limit filters: no hidden floors; a plain "not advisable" note instead.**

- **Filter editor:** filtering a limit that was exceeded on fewer than 5 of your last 20 flights
  is still allowed, but the editor says it isn't advisable and why. Filters are for exceedances
  that happen regularly, and an occasional one is usually worth looking at each time.
- **Drifting** compares recent flights with your reference flights as they are, without a
  minimum spread. If the reference flights never went past the limit, time past it on 2
  flights in a row reads "…; your reference flights never did." (The z-mode filter band keeps
  its minimum spread.)
- `propose_limit_filter` returns `advisory`; `FilterHealth.drift_details` drops `std_floor`,
  and its `z` is `null` against a zero-spread reference. Analysis results are unchanged, so no
  re-analysis.

## 0.21.0 — October 1, 2026

**Phase detection: landing somewhere higher than you took off.** The flight phases measured
height above the *departure* airport for the whole log, and the airborne phases only returned
to the ground through that height test. After landing at a higher airport the test never
passed, so the flight stayed "descent" or "approach" through rollout, taxi and shutdown
(11 of the N117ZS logs), and a log with several legs couldn't see its next takeoff (5 logs).

- **New ground test:** airspeed below 30 kt with RPM below 2,000 for 10 seconds means the
  aircraft is on the ground — impossible in flight (it stalls well above 30 kt, and an
  engine-out glide keeps airspeed up). Phase detection then switches to taxi and re-measures
  the field elevation there, so later takeoffs and approaches are judged against the airport
  the aircraft is actually at.
- **Takeoff MAP** uses the first real departure only (a takeoff roll followed by a climb), not
  every takeoff roll in the log pooled together, and no longer counts a high-power runup.
- **Effect on the N117ZS logs** (all 107, checked before and after): 18 logs change, all as
  intended — tails relabelled taxi/shutdown, second-leg takeoffs detected, descent minutes no
  longer including ground time, one takeoff MAP no longer blended with a runup. No exceedance
  changes; no log changes between flight and ground session.
- **New tool:** `notebooks/06_phase_regression.py --save NAME` / `--compare NAME` snapshots
  every log's phases, metrics and exceedances and reports exactly what a code change moves.
- Existing workspaces re-analyse their flights on the next scan (engine version change).

---

## 0.20.0 — October 1, 2026

- **WARNING limits can never be filtered.** They are the Operators Manual red lines: a reading
  past one is either real or a sensor fault to fix, never something to hide. The engine refuses
  such a filter whatever the profile says, and the Flight view's limit card offers "Why can't I
  filter this?" instead. The placeholder caps shipped in 0.19.0 are removed. Overboost, treated
  as WARNING, is locked too. CAUTION limits (e.g. fuel pressure maximum, max continuous RPM, bus
  voltage) stay filterable.
- **Fuel pressure minimum no longer fires with the engine stopped.** It is checked only at or
  above 1,000 rpm (new per-limit `min_rpm`). On the N117ZS logs this removes 102 false WARNING
  events — one or two on every flight, all readings near 0 psi before start or at shutdown —
  and no real ones. A phase list couldn't do it: some logs label post-shutdown rows as descent
  or approach.
- Existing workspaces re-analyse their flights on the next scan (engine version change).

---

## 0.19.0 — September 30, 2026

**Limit filters and change monitoring (Spec 09 Phases 3–5).** Silence a known, consistent
exceedance without losing it, and still be told when that behaviour changes.

- **Filter this limit…** on any limit card in the Flight view opens an inline editor,
  pre-filled with this aircraft's typical and worst excess and a suggested band. Two separate
  conditions, and an event needs only one to be tolerated: **magnitude** (absolute, % of the
  limit, or z against the filter's reference flights) and **duration** (events up to N s).
  **Preview** shows how many events on how many flights the filter would hide, and how many
  flights would still breach it, before you save.
- **Suppressed, not deleted:** a filtered limit's tolerated events collapse into one quiet
  insight (info for CAUTION limits, watch for WARNING) that still expands to every event;
  anything beyond the filter is reported at the limit's normal severity, marked "beyond your
  filter". Topic thresholds (oil/coolant peak, overboost) follow the same filter; baseline
  deviation and trend insights are never filtered.
- **Guardrails, enforced in the engine:** WARNING limits are filterable only up to caps the
  engine profile declares, never in z mode, and only with a note. `oil_press_min` is never
  filterable. The 916iS ships **PLACEHOLDER caps** (e.g. oil and coolant temperature 5°F / 10 s,
  EGT 20°F / 10 s, MAP 0.5 inHg / 5 s, fuel pressure minimum 1 psi / 10 s, overboost +30 s) —
  review them. Other profiles have no caps, so their WARNING limits aren't filterable yet. An
  invalid or hand-edited filter is ignored with a diagnostic; the limit reports unfiltered.
- **Overboost:** a band moves both the effective limit and the close call.
- **Change monitor:** every filter is watched against a frozen reference (the 20 most recent
  flights when it was set). Its status is **Breached** (an event beyond it since the last
  review), **Drifting** (peak excess or time past the limit above the reference on 2 flights
  running, at the metric's own outlier z; or events on 30 points more of the last 10 flights
  than in the reference), **Review due** (50 engine hours for CAUTION limits, 25 for WARNING),
  **Quiet** (no events in 10 flights), **Collecting** or **Stable**. Stratified limits compare
  within the flight's weather band once it has 10 reference flights.
- **Notes page:** a *Limit filters* section with a card per filter: status and reasons, two
  charts over flights (peak excess with the band drawn, and time past the limit; reference
  flights shaded, breaching flights red), last breach, hours since review, and **Edit**,
  **Re-baseline**, **Mark reviewed**, **History**, **Remove**. Plus a short explanation of how
  filters differ from baselines.
- **Copy filters from…** another workspace with the same engine model (Notes page). Copies
  get a fresh reference from this workspace's own flights; limits already filtered here are
  skipped. A different engine model is refused.
- **Attention:** the Notes nav item shows a badge, and the Flights page a one-line banner,
  when a filter is Breached or Drifting.
- **Rule playground:** a *Limit filter drift* group sets the per-limit metrics'
  `outlier_z_threshold` overrides — one number for both the Trends outliers and drift.
- **Storage:** `filters.json` in the workspace, with each filter's history. The CLI `report`
  command applies the workspace's filters too.
- **Contract:** `evaluate_insights(…, filters=)`; `InsightSet.filters_hash`; new operations
  `validate_limit_filter`, `propose_limit_filter`, `preview_limit_filter`,
  `evaluate_filter_health`; server ops `list_filters`, `propose_filter`, `preview_filter`,
  `save_filter`, `delete_filter`, `filter_health`, `review_filter`, `rebaseline_filter`,
  `copy_filters`.
- Existing workspaces re-analyse their flights on the next scan (engine version change), so
  each flight carries the new filter policies.

---

## 0.18.0 — September 30, 2026

**Per-limit baseline metrics (Spec 09 Phase 2).** Groundwork for limit filters: each limit's
behaviour is now tracked per flight and baselined like every other metric.

- **New per-flight metrics** for every limit checked for exceedances:
  `lim_<limit_id>_peak_excess` (largest excess of any event; missing when the flight had none)
  and `lim_<limit_id>_time_above_pct` (time past the limit as a share of engine-running time,
  PRE_START and SHUTDOWN excluded). Overboost gets `lim_overboost_block_s` instead.
- **Fleet:** `update_fleet` baselines them as `limit_<limit_id>_…`, with trend, outliers at the
  metric's own `outlier_z_threshold`, and weather bands from the limit's new `stratify_by`
  (temperatures and EGT split by OAT, MAP and overboost by density altitude, others none).
  Their definitions are generated from the engine profile, not hand-listed. No insight rules
  use them and the Trends view doesn't list them yet.
- **Fuel pressure maximum is OAT-stratified** (916iS, 915iS): its peak excess varies with OAT
  on the N117ZS log set (cold +4.1 psi vs mild +3.3 psi); `notebooks/05_limit_events_report.py`
  now prints each limit metric's variation by band.
- Existing workspaces re-analyse their flights on the next scan (engine version change).

---

## 0.17.0 — September 30, 2026

**Limit exceedances, one card per limit (Spec 09 Phase 1).** Fixes the fragmentation and
duplication that made the limits topic easy to skim past. Filters come in a later phase.

- **Stable limit ids:** every limit in all four engine profiles has an `id` (e.g.
  `fuel_press_max`), plus `egt_split_high_flow`, `egt_split_low_flow` and `overboost` for the
  computed limits. A profile with a missing or duplicate id no longer loads.
- **Event merging:** a reading that dips back within a limit for less than
  `exceedance_merge_gap_s` (30 s) no longer ends the event; duration rules apply to the merged
  event. Chosen from the N117ZS log set (`notebooks/05_limit_events_report.py`): fuel pressure
  maximum drops from 573 to 158 events. `rpm_idle_min` keeps a 0 s gap (per-limit override),
  since merging would join brief governor dips into long events.
- **Fixed:** a phase-filtered limit no longer joins exceedances either side of an excluded
  phase into one event.
- **One insight per limit per flight:** `limit_exceedances` shows a count, the worst reading
  and the total time past the limit; the card expands to its events, each zooming the chart.
  Insight ids no longer depend on the message text, so notes stay attached. Notes on the old
  per-event insights move to the new per-limit insight when the flight is re-analysed.
- **Topic thresholds follow the engine profile:** `oil_temp_peak`, `coolant_temp_peak` and
  `overboost_time` reference a limit (`limit_ref`) instead of a hard-coded 248°F / 300 s, and
  fire only when the flight has an event for that limit. Fixes the 915iS (266°F oil limit).
  Rules go to v1.3; a workspace's older rule copy is read as `limit_ref`. The overboost
  close call now comes from the profile (`close_call_margin_s`, 60 s).
- **Contract:** exceedances gain `limit_id`, `event_id`, `excess`; `FlightAnalysis.limits`
  carries the profile's limit catalogue; limit insights carry `limit_id` and `events`.
- Existing workspaces re-analyse their flights on the next scan (engine version change).

---

## 0.14.0 — September 26, 2026

**Cylinder balance (Spec 08).** The toolkit no longer assumes cylinder 4 is the hottest. It
learns each aircraft's usual hottest cylinder from its own flights and flags when that changes.

- **New per-flight metrics:** `egt1..4_deviation_f` (each cylinder's cruise EGT minus the
  mean of the others), `egt_hottest_cyl`, `egt_hottest_margin_f`, `egt_rank_order`.
  `egt4_elevation_f` remains as a deprecated alias of `egt4_deviation_f`.
- **Fixed:** `egt_rank_stable` now means "the same cylinder was hottest for ≥ 80% of cruise".
  It used to test only whether the most common hottest cylinder was unique.
- **Fleet:** four new baselined metrics (`egt1..4_deviation`, OAT-stratified) and
  `FleetAnalysis.cylinder_balance`: per-flight hottest cylinder plus the aircraft's usual one
  (learned after 10 clear flights at ≥ 70% agreement, else the engine profile's new
  `expected_hot_cylinder`: 4 for the 916iS/915iS, none for the 912iS/914iS).
- **Insights:** `cylinder_rank` is wired. It warns when a different cylinder runs hottest by
  ≥ 15°F for 2 consecutive flights; it is informational only when the aircraft's own pattern
  isn't learned yet. New `egt_cyl_deviation` watches each cylinder's balance against its own
  baseline and trend in either direction. The `egt4_elevation` rule now ships disabled.
- **Rules:** `applies_to` (one rule block for several metrics) and trend `"direction": "either"`.
- **Web UI:** Trends → EGT → *cylinder balance*: four deviation lines, a hottest-cylinder strip
  and the usual-hottest chip. The rule playground edits the new rule parameters.
- Existing workspaces re-analyse their flights on the next scan (engine version change), which
  fills in the new metrics.

---

## 0.11.0 — September 23, 2026

**The engine contract refactor (Stages 0–4a) and the new `slingology-eis` CLI.** The
per-flight/fleet analysis logic that used to live only in `notebooks/` scripts now lives in
a pure, stateless library (`slingology_eis/operations.py`) behind a typed contract, driven
by `docs/specs/01-engine-contract.md` (through v0.6) and `docs/specs/02-results-bundle-and-workspace.md`.
The goal: the same engine a future browser UI runs unmodified via Pyodide (`docs/specs/04-runtime-adapters-and-pyodide-spike.md`
reached a GO decision this cycle — numpy+pandas only, no SciPy/Matplotlib/Jupyter needed at runtime).

- **New: `slingology-eis` command-line interface** (`slingology_eis/cli.py`, installed via
  `pyproject.toml`). Subcommands: `engines`, `flight`, `ecu`, `fleet`, `report`, `import`,
  `rules check`, `rules try`; `export-bundle` and `serve` are present but intentionally stubbed
  (exit 2) pending Spec 02's bundle format and the Stage 4b local-server adapter. Global
  options `--logs`/`--workspace`/`--engine`/`--json`/`--anonymize`/`--quiet`; exit codes
  0/1/2. `--json` output validates against the new JSON Schemas in `contract/schema/`.
  See the README's Command-line interface section for the full reference.
- **New: the engine contract.** Four operations — `analyze_flight`, `analyze_ecu`,
  `update_fleet`, `evaluate_insights` — each returning a typed, `.to_dict()`-serializable
  result object (`FlightAnalysis`, `EcuAnalysis`, `FleetAnalysis`, `InsightSet`) with a
  shared `Provenance`/`Diagnostic` envelope (`slingology_eis/contract.py`). Every result
  validates against a hand-authored JSON Schema in `contract/schema/`. Missing metrics
  always carry a reason code (`NO_PHASE`, `CHANNEL_MISSING`, `INSUFFICIENT_DATA`,
  `NOT_APPLICABLE`, `EXCLUDED`) instead of a bare `null`.
- **New: minimal workspace persistence.** `fleet`/`import`/`report`/`rules try` cache
  results under `<workspace>/flights/<flight_id>/analysis.json` and
  `<workspace>/fleet/analysis.json` — a deliberately minimal subset of Spec 02's eventual
  layout, just enough to avoid recomputing the fleet baseline from every log on every call.
- **New: `slingology_eis/rules.py`** — `validate_rules()` (schema/semantic checks on an
  `insight_rules.json`-shaped file) and `what_if_rules()` (diffs the insights a candidate
  rule set would produce against the currently-shipped one, for one flight). Backs the new
  `rules check`/`rules try` subcommands.
- **New: `slingology_eis/baselines.py` and `topics.py`**, extracted from the notebook
  scripts (Stage 2) — the personal-baseline computation and all 14 analytics topics are now
  importable library functions, not print statements. `notebooks/03` and `04` call into
  them but still own their own orchestration/rendering (see "Known duplication" below).
- **New: `tests/` suite** — 119 tests across `characterization/` (locks legacy notebook
  behaviour against frozen goldens), `unit/`, `contract/` (schema validation + purity checks
  against real and synthetic flights), and `cli/` (18 tests: schema validation, exit codes,
  `--anonymize`, rules check/try, gated real-data subcommands).
- **Packaging: `pyproject.toml` replaces `requirements.txt`.** Install with
  `pip install -e .`; core runtime deps are just `pandas` and `numpy` — nothing else is
  actually imported anywhere in `slingology_eis/` or `notebooks/`. `pytest`/`jsonschema` are
  now a `dev` extra; `jupyter`/`jupytext`/`matplotlib` are a `notebooks` extra.
  `requirements.txt` (which overstated the dependency list, including an unused `scipy`
  pin) is removed.
- **Fixed: a 2.5-month-old bug that silenced all limit checking.**
  `engine_limits_from_config()` built each `Limit` inside a shadowed local list that was
  discarded every loop iteration, so `check_exceedances()` silently returned zero events for
  every engine, for every flight, since commit `a7af9ad` (July 3). One-line fix, plus
  regression tests (`tests/unit/test_limits.py`) asserting a non-empty limit list. This
  surfaced real exceedances (mostly fuel-pressure related) in the golden fixtures that were
  previously hidden — root-causing which are genuine versus sensor/CAN-dropout artifacts is
  deliberately deferred until after this release.
  Characterization tests didn't catch it because they skip when no private log data is
  present, so a silent-empty-result regression like this produced no test failure.
- **Fixed: duplicate oil-temperature insight** — `topics.oil_temp_peak()` had its
  threshold/baseline-deviation insight loop duplicated, firing the same insight twice.
  Dormant in every golden report until now; fixed with a unit test asserting single-insight
  behaviour.
- **Fixed: `overboost_time()` crash on a log missing `power_pct`**, `update_fleet([])`
  crash on an empty flight list, and a bare `NaN` (instead of `None`) surviving into
  `FlightMetrics` JSON output — all caught via contract-layer testing against synthetic
  logs, none previously exercised by the notebook path.
- **Known duplication, tracked for cleanup:** `notebooks/03`'s `write_baselines()` and
  `notebooks/04`'s report loop still duplicate orchestration/rendering logic that
  `operations.py` + `cli.py`'s `render_report`/`render_fleet_summary` now do independently
  — the two aren't byte-identical. Kept through this release as the characterization tests'
  independent oracle; slated for retirement or simplification to thin plotting wrappers
  once the CLI has a track record post-release. See `BACKLOG.md`.
- **Engine coverage:** `engines/915iS.json` is now fully **VERIFIED** against
  OM-915 i A/C24, Edition 0/Rev. 4 (previously a placeholder). 912iS and 914iS remain
  placeholders.

This release is the agreed milestone before UI work (Spec 03/05) begins — a released,
documented, conformance-checked CLI to build the browser UI against, per the refactor's own
"characterize before you change it" pattern.

---

## 0.10.0 — July 7, 2026

**New script: `04_flight_report.py`** — per-flight pilot report with two-layer Analysis/Insight format. Accepts a log filename alone (resolved against `data/logs/`) or a full path, matching script 01 behaviour. Report header shows flight date, time, airport (from filename where available), engine hours start→end, airborne duration, max altitude, max IAS, and FADEC fuel used. Saves report to `data/reports/report_<logname>.txt`.

**Two-layer Analysis/Insight format (A1 complete).** Every analytics topic produces an Analysis line (always present, descriptive) and a conditional Insight line (only when something is worth flagging). Trigger rules defined in `insight_rules.json` at the toolkit root — three trigger types: `threshold`, `baseline_deviation`, `trend`. Adding or adjusting triggers requires only editing the JSON file, no code changes.

**`insight_rules.json`** — new file at toolkit root. Defines trigger rules for all 14 analytics topics. Three trigger types: `threshold` (hard limit check), `baseline_deviation` (z-score vs personal average), `trend` (R²-gated directional trend). Same z-score threshold across all stratification bands.

**`reports/baselines.json`** — written by script 03 after every run. Contains per-metric mean, std, n, confidence label, stratified sub-baselines by DA/OAT band, trend coefficients (R²-gated), and raw per-flight data points for future visualisation. Read by script 04 for all baseline comparisons without reloading all logs.

**`reports/models.json`** — written by script 03 alongside baselines. Contains empirical regression models. Currently holds the `takeoff_map` model: linear regression MAP = f(pressure_alt_ft, oat_c), RPM ≥ 5,500 capture threshold during TAKEOFF_ROLL phase. Confidence thresholds: n<5 = "still collecting data", n 5–14 = LOW, n≥15 = MODERATE. Current model: n=15, MODERATE, R²=0.71. Extensible for future models (A5 fuel flow, etc.).

**All 14 A2 analytics topics implemented in script 04:**
- EGT spread — baseline deviation + trend triggers; cruise mean vs personal average vs OM 392°F limit
- EGT4 elevation — baseline deviation; EGT4 vs cylinders 1–3 vs personal average
- Cylinder rank stability — which cylinder is consistently hottest; fleet stable count context; insight if rank unstable during cruise
- Oil temperature — threshold (OM 248°F) + baseline deviation; personal average comparison
- Coolant temperature — threshold (OM 248°F) + baseline deviation; personal average comparison
- Oil/coolant ratio — baseline deviation; personal average comparison
- Overboost time — threshold trigger (300s OM limit) with close-call flag at 240–300s
- Cruise efficiency — DA-stratified baseline deviation; DA context note added
- Cruise fuel flow — baseline deviation; cruise DA vs fleet average DA context; note if this flight significantly above average DA
- MAP at takeoff — empirical linear regression model; shows "still collecting data (n=X)" until n≥5; 1.5 inHg deviation threshold for insight
- ENGINE ECU — uses `extract_engine_ecu_runs()` classifier from `cas.py`; per-event detail for IN_FLIGHT events including co-active alerts; OIL PRESS specifically flagged
- Operating limit exceedances — phase-filtered, duration-thresholded; `report_in_exceedances` flag suppresses guidance bands
- Climb thermal rate — baseline deviation; oil temp rise rate °F/min during climb
- Flight phase mix — DROPPED as standalone; replaced with "no cruise detected" header warning when cruise data is missing

**Fleet Insights section added to script 03.** Appears at end of output and saved as `reports/fleet_insights.txt`. Tight summary of major findings only — no noise. `⚠` lines for: hard OM limit exceedances, IN-FLIGHT ENGINE ECU events, confirmed trends (R²≥0.5, n≥10), outliers (z≥2.5). `✓` lines only for safety-critical clean checks (no limit exceedances, no IN-FLIGHT ENGINE ECU events).

**`cas.py` — ENGINE ECU classifier refactored into library.**
- `classify_engine_ecu_run()` and `extract_engine_ecu_runs()` moved from `02_engine_ecu_correlation.py` into `cas.py` as importable library functions
- Script 02 and script 04 both import from `cas.py` — single source of truth, no code duplication
- Lane check pairing logic included in `extract_engine_ecu_runs()` — LANE_CHECK events within `_LANE_CHECK_PAIR_WINDOW_S` seconds of each other are marked as paired
- Classifier constants (`_RPM_RUNNING`, `_VOLTAGE_DECLINE_THRESHOLD`, `_LANE_CHECK_MAX_IAS_KT`, `_LANE_CHECK_PAIR_WINDOW_S`) are signal-processing heuristics that live in code; engine-specific thresholds (lane check RPM band, max duration) are read from engine config
- Additional SHUTDOWN gate added: low IAS + low-medium RPM + duration >30s → SHUTDOWN, preventing long taxi/shutdown sequences from being misclassified as IN_FLIGHT

**`limits.py` — phase filtering and duration thresholds.**
- `Limit` dataclass extended with four new fields: `phases` (list of flight phases where limit applies), `min_duration_s` (flat minimum duration), `min_duration_by_phase` (per-phase duration dict, `null` = suppress entirely), `report_in_exceedances` (bool, default true)
- `check_exceedances()` honours all new fields — phase filtering applied before checking, duration filtering applied per event
- Eliminates false positives from sensor noise, pre-flight readings, and expected transient events

**`engines/916iS.json` — phase-aware exceedance suppression.**
- Fuel pressure maximum: `min_duration_by_phase` — suppressed entirely during TAXI/TAKEOFF_ROLL/LANDING (pump test and tank switching transients), 10s minimum during CLIMB/DESCENT, 30s minimum during CRUISE (covers full tank switching sequence)
- Fuel pressure minimum: `min_duration_s: 10` — filters brief sensor transients
- Idle RPM minimum: `min_duration_s: 30` — filters normal governor variation (1780–1790 rpm is within normal range)
- Oil temp optimal band: `report_in_exceedances: false` — guidance band reported in oil temp analysis section, not exceedances
- Oil temp min (takeoff): `phases: ["TAKEOFF_ROLL", "CLIMB", "CRUISE"]` — excludes pre-flight readings
- Oil pressure min (>3500 rpm): `phases: ["CLIMB", "CRUISE", "DESCENT"]` — excludes engine start and taxi

**`fleet.py` — new `FlightMetrics` fields.**
- `takeoff_map_inhg` — median MAP during TAKEOFF_ROLL with RPM ≥ 5,500
- `takeoff_pressure_alt_ft` — median pressure altitude during same window
- `takeoff_oat_c` — median OAT during same window
- `inflight_ecu_count` — count of genuine IN_FLIGHT ENGINE ECU events per flight using `cas.py` classifier (replaces unreliable `cas_inflight_anomaly_count` for fleet-level reporting)
- `cruise_da_ft` added to `baselines.json` metric definitions for DA context in cruise fuel flow section

**`loader.py` — datetime parsing fix.** Explicit `format="%Y-%m-%d %H:%M:%S"` added to `pd.to_datetime()` call, eliminating per-element dateutil fallback warning on every log load.

**Aircraft registration corrected** — N5512E → N117ZS throughout research paper and all scripts.

**Fleet count clarified** — 23 real flights (50 total log files, 27 ground sessions filtered at loader level). All analytics, baselines, and insights correctly use 23 flights.

**`__version__` bumped to `0.10.0`** in `slingology_eis/__init__.py`.

---

## 0.9.0 — June 23, 2026

**Multi-engine support via external config files.** All operating limits previously hardcoded in `limits.py` are now loaded from JSON engine config files in the `engines/` directory. Engine selection resolves in priority order: explicit argument → `SLINGOLOGY_ENGINE` environment variable → `config.json` in the toolkit root → default (916iS).

**Engine configs:**
- `engines/916iS.json` — fully sourced from OM-916 i/C24, Edition 0 / Rev. 1. Status: `VERIFIED`.
- `engines/915iS.json`, `engines/914iS.json`, `engines/912iS.json` — placeholder configs with estimated values from published specs. Status: `PLACEHOLDER`. Attempting to use these fires a `UserWarning` reminding you to verify against the official OM before operational use.

**`config.json`** added to toolkit root — set `"engine": "916iS"` (or another engine name) once, and all scripts pick it up automatically. No per-run argument needed.

**All hardcoded engine-specific thresholds replaced:**
- `limits.py` — all `Limit` objects and EGT spread conditional thresholds now read from the engine config
- `phases.py` — `overboost_time()` reads RPM threshold, power threshold, and time limit from the engine config's `overboost` block
- `02_engine_ecu_correlation.py` — LANE_CHECK RPM band and max duration read from the engine config's `phase_detection` block
- `03_multi_flight_insights.py` — overboost section uses config-driven limit values; engine name shown in report header

**`limits_report()` now shows engine name** and flags PLACEHOLDER configs explicitly in the output.

**Backlog item D1 completed.** Adding a new engine requires only a new JSON file sourced from its OM — no code changes.

---

## 0.8.0 — June 23, 2026

**Ground-session filtering moved to the loader.** Ground-only sessions are now excluded at `load_directory()` time by default (`skip_ground_sessions=True`). Detection: a file is excluded if estimated airborne time (rows with RPM > 3,000 AND IAS > 30kt) is under 3 minutes. Ground sessions print as `·` with an explicit "ground session — skipped" label; the summary line reports "Loaded N flight(s), skipped M ground session(s)."

`real_flights_only()` in `fleet.py` and `MIN_AIRBORNE_MIN_FOR_FLEET_STATS` removed — superseded by the loader-level filter. Pass `skip_ground_sessions=False` to `load_directory()` to examine ground sessions directly.

**Community data backlog item removed.** Fleet-level comparisons using logs from other aircraft removed as out of scope.

---

## 0.7.0 — June 20, 2026

**New module: `climb.py`** — climb-rate-correlated thermal analysis. Bins CLIMB-phase rows by VS (gentle <500fpm, normal 500–1000fpm, aggressive >1000fpm) and computes °F/min rise rate per bucket via linear fit. First real finding: oil temp rise rate roughly tripled (+4.4 → +12.8°F/min) from normal to aggressive climb rate. Wired into `01_first_flight_analysis.py` and `fleet.py`.

**DA/OAT stratification in `fleet.py`.** `FlightMetrics` now carries `cruise_da_ft`, `cruise_oat_c`, `da_band`, `oat_band`. New `baseline_stratified()` and `trend_stratified()` group by band before computing statistics. Cruise efficiency moved to DA-banded trend; EGT spread gained OAT-banded trend in script 03.

**Overboost distribution / throttle-discipline view.** Script 03 now reports exceeded/close-call/comfortable buckets across all flights plus a trend.

**Script 02 text report** now includes the IN-FLIGHT interpretation section that was previously console-only.

**Validated against 50-flight dataset** — 23 real flights, 27 ground sessions. Found 1 genuine IN_FLIGHT ENGINE ECU event (KSFF, OIL PRESS co-active) and one real overboost exceedance (confirmed ATC-workload-related, 381s).

---

## 0.6.0 — June 20, 2026

**Fuel-flow calibration (K_fuel) deliberately descoped.** For full-to-full refuelling, gallons added at the pump already equals true consumption directly. Removed: `FillEvent`, `save_fills`, `load_fills`, `fadec_gallons_for_window`, `import_fills_csv`, `import_and_save_fills`, `compute_k_fuel`, `scripts/import_fills.py`. See research paper §6.2.

**Script 03 reorganized** from 6 sections to 5 — "Maintenance" section was a mislabel; metrics redistributed to Trends and Operational.

**Changelog split** from README into this file.

---

## 0.5.0 — June 19, 2026

Fuel CSV import multi-flight gap handling — `fadec_gallons` summed across all flights in the window between consecutive fills. *(Superseded by 0.6.0 — entire feature removed.)*

---

## 0.4.0 — June 19, 2026

Fuel fill-up CSV import (`scripts/import_fills.py`). Version tracking added to README and `__version__`. *(Superseded by 0.6.0 — entire feature removed.)*

---

## 0.3.0 — June 19, 2026

Duplicate flight detection (`find_duplicate_flights`, `deduplicate_flights`) wired into scripts 02 and 03. Catches same flight exported twice (SD-card + Garmin Pilot).

---

## 0.2.0 — June 16, 2026

`03_multi_flight_insights.py` and `fleet.py` added: baselines, trends, outliers, operational/data-quality summaries. Phase detection fixes: auto field-elevation estimation per flight; hysteresis added to CRUISE/CLIMB/DESCENT transitions. `01_first_flight_analysis.py` takes a filename argument.

---

## 0.1.x — June 16, 2026

Initial toolkit: `loader`, `limits`, `phases`, `egt`, `fuel`, `cas` modules. `02_engine_ecu_correlation.py` with POWERUP/LANE_CHECK/SHUTDOWN/IN_FLIGHT classification. Dual-format log loading (G3X-direct + Garmin Pilot). Case-insensitive directory glob.