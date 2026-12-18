# Spec 19 — Aircraft Configuration and Sensor Resolution

**Project:** SlingologyEIS web platform
**Status:** v0.8 — implementation candidate, engine 1.3.8. Issue #7.
**Builds on:** Spec 01 (§6.4 channel registry, §6.5 log sources, §8.2 missingness), Spec 02 (§6
workspace documents, §7 export), Spec 14 (§5 Settings, §6 Journal).
**Evidence:** read-only inventory of one SkyView installation's exports (EIS-Engineering
`workstreams/issue-007/config-inventory.md`; aggregates only).

## Revision history

| Rev | Change |
|---|---|
| 0.8 | **Astra r2** (I007 follow-up CF-006, CF-007, CF-008 and the id-privacy note, 2026-12-17). `config_id` covers everything that decides resolution (calibration present, blocking problems, sensor function, allow-listed name, normalised `differential`); `differential` defined once (absent in a library entry = 0; anything but 0/1 unresolved); a tie of different configurations is a barrier to bracketing, not dropped; sensor ids kept only when on the app's list of Dynon library ids, else as a digest. |
| 0.7 | **Fourth review** (Claude I007-CL3-001…006, Gemini R5-01/02, 2026-12-17). Exception to principle 2 stated (the warning replaces today's info diagnostic, with or without a configuration); warnings SkyView-only; profile field defined in Spec 01 §6.3 with OM citation; *Plain entry* never qualified and shown as such on fuel-pressure results; library `name` allow-listed; accepted risk of the MAP precondition recorded; implementation of §5 gated on the Dynon recording-time and identity fixes. |
| 0.6 | **Fuel-pressure reference warnings** (owner, 2026-12-17). Required on Rotax iS profiles, absent elsewhere (UL Power), not silenceable by limit filters. §6.3: a warning when the data shows fuel pressure was not logged relative to manifold pressure (with or without a configuration), and when the configuration's fuel sender uses the plain entry. Values unchanged. |
| 0.5 | **Third review** (Claude I007-CL2-001…007, Gemini r4; owner decisions 2026-12-17). **A:** FUEL-1 can be qualified on any SkyView installation whose configuration shows exactly one analog fuel-pressure sender and a manifold-pressure source, found by sensor type, not pin. **B:** configuration never changes a fuel-pressure value: older plain-entry flights stay as they are today, and a plain entry is reported as such, because those flights are how the owner found the misconfigured sender. The owner's sender on `c37_p8` confirmed. Prerequisites on recording time and identity recorded; before/after counts required; `exported_at` editable on an existing observation. |
| 0.4 | **Second review** (Claude I007-CL-001…009, Gemini R2/R3, 2026-12-17). No free text stored (labels and sensor names dropped; unknown ids not kept). Time basis: recorded UTC start only; file-name dates give *unknown*. The unverified marking appears only in a workspace that has a configuration; without one, SkyView results are exactly as today. Observation identity and tie rule. Aircraft group chosen at import in a mixed workspace. Canonical `config_id`. FUEL-1 evidence stated as owner-accepted, not independent. Stale text fixed. |
| 0.3 | **FUEL-1 qualified** (owner, 2026-12-17). The DIFF entry subtracts manifold pressure (owner; agrees with the data and with the installation, whose only manifold-pressure input is CAN MAP). §6.1: a plain entry is corrected against manifold pressure, a DIFF entry is already relative to it; *qualified* when a configuration applies and the data does not contradict it. §6.2: the fuel-pressure column binding accepted for qualification by the owner. Q2 closed. |
| 0.2 | **First review** (Astra I007-CF-001…005, Gemini I007-GEM-01…05, 2026-12-17). §3: a configuration (definition) is separate from its **observations** (one per export), so repeated exports can bracket; slots are qualified by EMS block; `firmware` and alarms are outside `config_id`; the two files are imported together; non-empty `ems_user_cal` is a problem; problems are codes, never file text. §5: applicability from adjacent observations only; *unknown* vs *conflicting* made consistent; undated observations never bracket; pilot ranges are frozen sets of recordings. §6: column binding — a logged column resolves only through a documented binding to one input; the SkyView fuel-pressure binding is provisional (§6.2). §8: cases for each. |
| 0.1 | **First draft** (owner approval, 2026-12-17). Acceptance case 9 from the owner's own sensor correction; alarm settings independent of limits (§2). Import the engine/sensor subset of SkyView `USER_CONFIG.dfg` and `SENSOR_CONFIG.sfg`; remember configurations per workspace with the recordings they are known to apply to; resolve a logged channel to its configured sensor; FUEL-1 fail-closed (qualified in v0.3). Spec 01 v0.37, Spec 02 v0.32, Spec 14 v0.29. |

## 1. Purpose and scope

Some analysis depends on how the aircraft is wired, not on the avionics format or the engine
model: which sensor sits on which input, its units and range, and whether SkyView subtracts a
reference pressure before logging. This spec defines how the app learns that from the
installation's own configuration files, remembers it, and uses it — and how it says so when it
doesn't know.

In scope: Dynon SkyView configuration exports. Out of scope: configuration of any Garmin source
(none is required or read), UL Power (a later revision), editing a configuration, and any
judgement of the installation's correctness.

## 2. Principles

1. **Independent of source and engine.** Aircraft configuration is its own object. It is not part
   of the EFIS source format (Spec 01 §6.5) and not part of the engine profile (Spec 01 §6.3). A
   SkyView aircraft need not have a Rotax; an engine profile never assumes a sender.
2. **Optional.** No workflow requires a configuration. Garmin imports never ask for one. In a
   workspace with no configuration, every value and limit result is exactly as today, with no
   new marking — with one exception (§6.3): on a SkyView recording with a Rotax iS profile, the
   existing info diagnostic `FUEL_PRESS_REFERENCED_TO_MAP` becomes the warning
   `FUEL_PRESS_NOT_MANIFOLD_REFERENCED`. That changes the stored diagnostics of those recordings
   (covered by the engine bump and re-analysis); a warning-level diagnostic changes no count,
   admission or status that the info one did not, beyond being shown as a warning.
3. **Only the engine and sensor subset** is read and stored (§3). Everything else in the files —
   transponder codes, waypoints, network, serial numbers, user settings — is never stored,
   displayed or exported.
4. **Evidence, not inference.** An export shows the configuration at export time. Its date is not
   proof of when an assignment changed, and the newest export is never applied to earlier
   recordings by assumption (§5).
5. **Fail closed.** In a workspace that has a configuration, a recording it does not resolve
   (unknown or conflicting applicability, unresolved assignment) has its configuration-dependent
   assessments marked unverified — never reported as normal and never
   as a qualified exceedance. Recorded values are always shown as logged.
6. **Avionics alarms are not engine limits.** SkyView's own alarm settings (`alarm_type`,
   colour ranges) are the display's alerting. They are not imported and never change, enable or
   suppress the application's engine-limit analysis, which comes from the engine profile alone.
7. **History is kept.** A recording keeps the configuration that applied when it was made; a
   later correction never rewrites earlier recordings (§5).
8. **Recorded values are kept.** Resolution adds interpreted channels; it never overwrites the
   logged reading (Spec 01 §6.4 already keeps `fuel_press_logged_psi`).

## 3. What is imported

The two files are text: `key=value` lines, `;` comments, nested `key={ … }` blocks.

| File | Read | Ignored |
|---|---|---|
| `SENSOR_CONFIG.sfg` | Only the `sensor={}` definitions referenced by an imported assignment: `id`, `function`, `name`, `min_val`, `max_val`, `resolution`, `round`, polynomial and resistance fields, `differential` | All other definitions; comments |
| `USER_CONFIG.dfg` | `ems1`, `ems2`: per input slot `valid`, `id`, `name` (slots with `valid=1` only); the file's firmware/version line | Everything else, including colour ranges, alarms, meters and all non-EMS settings |

The stored records — a **definition** of the engine/sensor subset, and one **observation**
per export of it:

```ts
interface AircraftConfiguration {        // the definition; immutable
  config_id: string;                     // sha-256 of the canonical subset (below)
  source: "skyview";
  assignments: Array<{
    block: "ems1" | "ems2";
    slot: string;                        // "c37_p8", "can_gen_fuelp", …
    sensor_id?: string;                  // the .sfg id, only when it matches a library entry AND is on the
                                         // app's list of known Dynon library ids (shipped with the app)
    sensor_digest?: string;              // otherwise: sha-256 of the id text, never the text
    sensor?: SensorDefinition;           // that entry: function, library name only if in the allow-list
                                         // (FUEL, MAP, OIL, COOLNT, VOLTS, AMPS — else dropped),
                                         // min/max, resolution, round, polynomial and resistance fields,
                                         // differential: 0 | 1, normalised (below)
  }>;
  problems: ProblemCode[];               // codes only, never text from the files
}

interface ConfigObservation {            // one per distinct export imported
  observation_id: string;                // sha-256 of the two files' bytes: re-importing the same export is a no-op
  config_id: string;
  exported_at?: string;                  // UTC, minute precision; stated in the file, or entered/confirmed by the pilot (local time + zone converted to UTC); else absent
  exported_at_source?: "file" | "pilot";
  imported_at: string;
  firmware?: string;                     // major.minor, informational
}

type ProblemCode = "UNKNOWN_SENSOR_ID" | "DUPLICATE_SLOT" | "MALFORMED_BLOCK" | "USER_CAL_PRESENT";
```

`config_id` is the sha-256 of a canonical text that contains **everything that decides
resolution** and nothing else: a header line with the sorted blocking problem codes
(`USER_CAL_PRESENT`, `MALFORMED_BLOCK`, `DUPLICATE_SLOT`; `-` when none), then one line per
assignment, sorted by (`block`, `slot`), giving `block`, `slot`, `sensor_id` (or its digest, or
`-` when it matches no library entry), the sensor's `function`, its allow-listed library name
(or `-`), the normalised `differential`, and the numeric fields, each number in its shortest
exact decimal form. Labels, user calibration contents, firmware, alarms, colour ranges and
meters are outside it: renaming a gauge or editing an alarm keeps the `config_id` (a new
observation), while adding a user calibration, or anything that changes whether an
assignment resolves, makes a new definition. Two exports of the same subset are one definition
with two observations.

**`differential`, defined once.** In a library entry, the field absent means **0** (plain): the
Dynon library writes `differential=1` only on DIFF entries (inventory: every plain entry omits
it). `0` and `1` are taken as written. Any other value makes the assignment unresolved
(`MALFORMED_BLOCK`). §6.1 and §6.3 read only this normalised value.

`exported_at` is never inferred from a file name or the file's modification time. The import
dialog may offer the modification time as an editable default that the pilot confirms; until
then the observation has no `exported_at`. The pilot can add or correct `exported_at` on an
existing observation in Settings at any time (re-importing the same bytes does not replace it).

**Importing.** The `.dfg` and `.sfg` of one export are imported **together**; a file alone is
refused with a message asking for its companion, and nothing is kept. A file that isn't a
SkyView `.dfg`/`.sfg` is refused. An assignment naming a sensor missing from the `.sfg` is kept
with `UNKNOWN_SENSOR_ID` and resolves nothing. An `ems_user_cal` slot with a single `valid=0` is unused even if it retains defaults. A missing, repeated or invalid flag blocks resolution as `MALFORMED_BLOCK`. A `.dfg` with any active (`valid=1`) calibration slot
gets `USER_CAL_PRESENT`: user calibrations are not read in this revision, so every assignment
of that configuration is treated as unresolved (fail closed).

**Privacy.** Only the fields above are stored: no labels, names or other free text, and a
sensor id only when it matches a library entry **and** is on the app's shipped list of known
Dynon library ids; any other id is kept only as a digest (matching two supplied files cannot
show that a string is a manufacturer's part name). An unmatched id is `UNKNOWN_SENSOR_ID`.
Problems are codes. A test seeds marker text into labels, unknown ids, the same invented id in
both files, ignored settings and malformed blocks and checks that none appears in stored records, diagnostics or an anonymised
workspace export.

## 4. Where it lives

Per workspace (Spec 02 §6.9, `aircraft_config.json`): the list of configurations and the
applicability evidence (§5). A workspace's recordings are one aircraft in practice; a mixed
workspace (Spec 02 §5.6) keeps one list per `aircraft_ident` group; the files carry no aircraft
identity, so the import asks which group when there is more than one. Configurations travel with
a workspace export (Spec 02 §7); they hold no free text (§3), and the privacy test checks it.

The original files are not stored.

## 5. Which recordings a configuration applies to

Observations of one aircraft group are ordered by `exported_at` (UTC). Observations without it
take no part in automatic ordering. Two observations with the same `exported_at` count as one
point if their `config_id`s are equal. If they differ, that minute is a **barrier**: it stays in
the ordering as a point whose configuration is disputed, so no recording is bracketed across it
(A at 0, A and B at 10, A at 30: a recording at 15–20 is *unknown*, not bracketed by the outer
A's) until an undisputed adjacent pair exists or the pilot assigns it.

A recording is placed by its start and end in UTC from its **recorded** timestamps (Spec 01
§6.5). **Prerequisites** (Dynon recording time and identity): a SkyView start time counts as
recorded only when its clock basis and zone are known (GPS time, or system time with a known
zone), never a file-name date labelled as recorded; and a frozen set needs `flight_id`s that do
not collide between partial and complete downloads of one recording. Until both hold for a
recording, it is not placed and not added to a frozen set automatically. A recording whose date comes only from its file name or download is not placed: its
applicability is *unknown* unless the pilot assigns it.

For each recording, using only the **adjacent** dated observations before and after it:

| Applicability | When |
|---|---|
| **Bracketed** | Both neighbours exist and have the same `config_id` |
| **Unknown** | No neighbour on one side, neighbours with different `config_id`s (a change between them), or the recording spans a neighbour's `exported_at` |
| **Confirmed** | The pilot assigned a configuration to a set of recordings that includes it, and it is not bracketed by a different `config_id` |
| **Conflicting** | The pilot's assignment differs from the `config_id` of an equal bracketing pair |

Only *bracketed* and *confirmed* recordings use a configuration; *conflicting* uses none until
the pilot changes the assignment. Non-adjacent observations never bracket (A, B, A: the
recordings between the first A and B, and between B and the second A, are unknown).

Importing a first configuration makes every recording before its first dated export *unknown*
(so unverified, values as before) until the pilot assigns it; the Aircraft page says so (§7).

A pilot assignment is a **frozen set** of recordings (`flight_id`s chosen in Settings, shown as a
range): a recording added later between them is not included by assumption. A flight removed
from the workspace drops out of the set; `flight_id`s are stable (Spec 02 §5.7).

Adding, removing or reassigning a configuration marks the affected flights stale (Spec 02 §8)
and re-analyses them; flight identity (Spec 02 §5.7) does not change.

## 6. Sensor resolution and configuration-dependent assessments

A logged column resolves to an assignment only through a **binding**: a documented rule that a
given SkyView CSV column is written from one (`block`, `slot`) input. Bindings are listed in
this spec with their evidence (§6.2). A column with no binding, a binding to an unassigned slot,
or a normalised channel filled from more than one column that do not all bind to the same input
does not resolve. Resolution supplies units, range and, for pressure senders, the `differential`
flag. It never changes a logged value or what is plotted today; any interpreted value is a
separate channel.

A **configuration-dependent assessment** is one whose meaning depends on the sender or its
reference. Each is declared with the evidence it needs. The first is FUEL-1.

### 6.1 FUEL-1 — fuel pressure reference (v0.5)

The Rotax iS regulator holds fuel pressure a fixed amount above airbox (manifold) pressure; the
OM limits are that difference. SkyView logs fuel pressure either as read against outside air
(plain sensor entry) or with manifold pressure subtracted (`differential=1`, a "DIFF" entry). The
loader already infers which from the data per session (`fuel_press_reference`: `outside_air`,
`manifold`, `unknown`) and corrects only `outside_air` sessions.

**Owner evidence (v0.3, v0.5).** The DIFF entry subtracts manifold pressure: with it the logged
fuel pressure is steady, without it it moves with throttle. On the owner's aircraft the sender is
on `c37_p8` (confirmed) and the only manifold-pressure input is CAN MAP. One installation and one
change; the data agreement is not independent of the binding, so the qualification rests on the
owner's statement.

**Configuration never changes a value (owner, v0.5).** FUEL-1 adds a state and its evidence. The
fuel-pressure values and limit results are exactly those of today's loader, for every recording.
A plain entry is not corrected beyond what today's data inference already does: older flights
logged with the wrong entry stay as they are, because they are the record of how the
misconfiguration was found.

**Preconditions for a qualified state**, from the applicable configuration (§5). Accepted risk
(owner, v0.5): the second precondition shows that a manifold-pressure source exists, not that the
DIFF entry subtracts that source; the owner's evidence is that it does on his installation.
- exactly one analog (not CAN) assignment whose library sensor is a fuel-pressure sender
  (`function=PRESSURE`, library name `FUEL`), found by sensor type, not by pin; and
- at least one assignment whose library sensor or CAN channel is manifold pressure (library
  name `MAP`, or the CAN MAP channel).

| Configuration (applies, preconditions met) | Data inference | FUEL-1 state |
|---|---|---|
| DIFF entry | `manifold` or `unknown` | **Qualified** — logged relative to manifold pressure |
| Plain entry | `outside_air` or `unknown` | **Plain entry** — logged against outside air; the sender's DIFF entry is the documented setting. Values as today (corrected only where today's inference is `outside_air`) |
| Either | the other one | **Conflicting — unverified** |

| Otherwise | FUEL-1 state |
|---|---|
| Configuration applies but a precondition fails, or the assignment is unresolved (`USER_CAL_PRESENT`, unknown sensor, malformed `differential`) | **Unverified** |
| Workspace has a configuration; applicability unknown or conflicting | **Unverified** |
| Workspace has no configuration | none — no marking (§2) |

*Unverified* and *Plain entry* are shown on the flight's fuel-pressure results with their
evidence; *Qualified* shows normally with the evidence available. *Plain entry* is never
*Qualified*: where today's inference is `unknown`, its values are logged against outside air but
checked against manifold-relative OM limits, so a pass under it is not evidence of compliance.
Its fuel-pressure exceedances and passes carry the *Plain entry* label wherever they are listed,
and in fleet and trend roll-ups such recordings are counted and labelled with their state. The logged value is always kept
as `fuel_press_logged_psi`. Because states and diagnostics are part of a stored analysis, the
implementing release bumps the engine version; fuel-pressure values do not change.

### 6.2 Bindings

| CSV column | Input | Evidence | Status |
|---|---|---|---|
| `Fuel Pressure (PSI)` and `FUEL PRESSURE (PSI)` | The single analog fuel-pressure sender of the applicable configuration (§6.1 preconditions) | Owner's aircraft: sender on `ems1`/`c37_p8` (owner-confirmed); the two columns identical wherever both are written; the inferred reference changed with that sender's entry | **Accepted** (owner, v0.3/v0.5); other installations through the §6.1 preconditions |

The CAN fuel-pressure channel is a separate input; no SkyView column has been shown to carry it
(Q3). A new binding is accepted the same way: documentation, a controlled check, or owner
evidence consistent with the data, recorded here.

### 6.3 Warnings (v0.6)

Two warnings tell the pilot the fuel-pressure sender may be set up wrongly. They apply only to
**SkyView recordings** and only when the engine profile declares fuel pressure referenced to
manifold pressure (`fuel_press_reference`, Spec 01 §6.3), and never change a value or a limit
result. `FUEL_SENSOR_ENTRY_PLAIN` needs the configuration to resolve the fuel sender (the first
§6.1 precondition) but not the MAP-source one: a plain entry is a plain entry whatever else is
installed.

| Code | Severity | When | Message (gist) |
|---|---|---|---|
| `FUEL_PRESS_NOT_MANIFOLD_REFERENCED` | warning | The data inference for the recording is `outside_air` — with or without a configuration (replaces today's info-level `FUEL_PRESS_REFERENCED_TO_MAP`) | Fuel pressure moves with manifold pressure, so it was logged against outside air, not manifold pressure. The SkyView sensor entry is probably the plain one; the DIFF entry is the documented setting for this engine. Shown here corrected to manifold reference; the logged value is kept. |
| `FUEL_SENSOR_ENTRY_PLAIN` | warning | The applicable configuration's fuel sender (§6.1) uses a plain entry (normalised `differential` = 0, §3) | The aircraft's configuration uses the plain entry for the fuel-pressure sender, so fuel pressure is logged against outside air. The DIFF entry is the documented setting for this engine. |

**Not hidden for a Rotax iS, not invented for others.** The engine profile field
(`fuel_press_reference: "manifold"`) is required in the 912iS, 915iS and 916iS profiles, and a
test fails if any of them lacks it. A profile without the field (UL Power, other engines) gets
no warning; its data inference is still reported as information, never as a fault. The
warnings are data-quality diagnostics, not limit events, so limit filters (Spec 09) cannot
silence them.

Both appear in the flight's data-quality diagnostics and beside the fuel-pressure results; the
second also appears on the configuration in Settings → Aircraft. A recording where both apply
shows both. The warning is per recording: once the sender entry is corrected, later recordings
stop showing it and earlier ones keep it, as their record (§2, principle 7).

## 7. User interface (Spec 14 §5.4)

Settings → Aircraft: import the `.dfg` and `.sfg` of one export together (asking for the aircraft
group in a mixed workspace), the list of configurations with their observations (`exported_at`)
and changed assignments since the previous one; one line explains that recordings before the
first dated export stay *unknown* until assigned; and the applicability table for
recordings (assign a configuration to a range; clear an assignment). The Dynon import dialog
offers *Add configuration…* when the workspace has a configuration and a new recording is not
resolved by it; it is a separate choice from the CSV list and can be skipped. Garmin
imports show nothing new.

## 8. Acceptance

1. Garmin: no change in any workflow, result or test; no prompt.
2. Parsing: synthetic fixtures (valid; malformed; `.dfg` or `.sfg` alone, refused; unknown sensor
   id; mirrored `ems1`/`ems2` slots, no duplicate problem; duplicate slot within a block;
   non-empty `ems_user_cal`) give the stated records and problem codes.
3. Privacy: seeded marker text (in labels, unknown ids, ignored settings, malformed blocks and the
   `.sfg` `name` field) never reaches stored records, diagnostics or an anonymised export.
4. `config_id`: equal for exports differing only outside the subset (alarm, meters, firmware);
   different when an assignment or its sensor definition changes.
5. Observations: import A, A, B, B (also in reverse order, and after a workspace export and
   reopen) gives two definitions, four observations and the expected brackets. Re-importing one
   export is a no-op. Equal `exported_at` with equal and with different `config_id`s follows §5.
   A gauge rename alone gives the same `config_id`.
6. Applicability: bracketed; before-only; after-only; change between neighbours; A, B, A; tied
   and missing `exported_at`; a recording spanning an export; a recording dated only by its file
   name; pilot assignment (frozen set, and a flight removed from it) and conflict — each gives
   the §5 state. A disputed tie (A at 0, A and B at 10, A at 30; recording at 15–20) is
   *unknown*, in both import orders; an equal-`config_id` tie collapses to one point.
6a. A workspace without a configuration: every SkyView value and limit result identical to the
   current release, no marking; the only diagnostic change is §6.3's warning on Rotax iS
   `outside_air` recordings.
6b. Definitions: the same assignments with and without a non-empty user calibration give two
   `config_id`s (both import orders, and after reopening); no automatic bracket across the change;
   the calibrated observation resolves nothing. A gauge rename or alarm edit keeps the `config_id`.
6c. `differential`: absent, 0, 1 and an invalid value, each against §6.1 and §6.3 on a supported
   profile — absent and 0 give *Plain entry* and its warning, 1 *Qualified*, invalid
   *Unverified*; fuel-pressure values unchanged.
7. Binding: a resolved column; an unbound column; a fallback between two columns bound to the
   same input (resolves — the owner's logs have such rows: the second fuel column alone);
   a fallback between columns bound to different inputs (does not resolve); an unknown sender.
   Plotted data unchanged.
8. FUEL-1: every row of both §6.1 tables, including a second analog fuel sender, no
   manifold-pressure source, and a sender on a pin other than `c37_p8`. Numeric check: on
   synthetic recordings for each state, fuel-pressure values and limit results are identical to
   the current release; only the state and its evidence differ.
8a. Warnings (§6.3): synthetic recordings with inference `outside_air`, `manifold` and `unknown`,
   each with and without a configuration, plain and DIFF entries, a non-Rotax-iS profile (information only), and each Rotax iS profile declaring the field:
   each warning appears exactly when §6.3 says; values unchanged.
9. Re-analysis on configuration change; flight identity, notes and exclusions preserved.
10. Same results through Python, HTTP and the browser host (Spec 04).
11. Owner's private dataset (workspace copy): aggregate table of applicability states and,
    separately, FUEL-1 states; and the count of fuel-pressure limit results that differ before
    and after, by state — expected zero — reported in the implementing commit.
12. **Practical case: an owner's sensor correction.** The owner reviewed recorded data, found
   the fuel-pressure sender configured with the plain entry (`KAV V2 150PSI`), and changed it
   to the DIFF entry; in the same period the SkyView fuel-pressure alarm went from OFF to
   SELF-CLEAR. With the exports before and after imported: (a) the two configurations are
   distinct (`config_id` differs on the sensor entry only; the alarm change creates no new
   configuration); (b) recordings bracketed by plain-entry exports resolve to the plain entry,
   those bracketed by DIFF exports to DIFF, and those between the last plain and first DIFF
   export are unknown until the pilot assigns them; (c) no earlier recording takes the current
   DIFF entry; (d) plain-entry recordings show *Plain entry* and DIFF recordings *Qualified*, with
   no *Conflicting* (inventory: no contradiction) and fuel-pressure values unchanged; (e) limit results are identical whatever the alarm setting.

**Sequencing (§5).** Applicability needs the Dynon recording-time and recording-identity fixes
(§5 prerequisites). Until they land, every recording in a workspace with a configuration is
*unknown*; §5 is implemented after them.

### 8.1 Implementation notes for 1.3.8

The shared `aircraft_config` operation reads the active workspace. A change names the aircraft group and one action (`import`, `date`, `assign`, or `remove`). An empty configuration choice clears a frozen selection. The browser sends paired files through its upload registry. The server accepts the usual file envelope. Dates entered in Settings use the displayed local zone and are converted to UTC.

A library entry can have several allowed names. Preserve the sorted set in the canonical assignment. Each SkyView analysis stores the inference, profile requirement and availability of readings under `header.skyview_pressure`. Configuration edits synchronously re-evaluate that assessment from the stored evidence, updating only affected analyses. No source-file reread is needed. Legacy analyses require Sync. Pressure occurrence labels and fleet totals are derived on read. An undated export alone cannot date a recording.

## 9. Open questions

- Q1. Does any SkyView export state its own export time inside the file? (Inventory: not found;
  `exported_at` is the pilot's entry until it is.)
- ~~Q2~~ Closed v0.3: the DIFF entry subtracts manifold pressure (owner; §6.1).
- Q3. Whether any SkyView column carries the CAN fuel-pressure channel (§6.2). Not needed for
  FUEL-1.
