# Spec 19 — Aircraft Configuration and Sensor Resolution

**Project:** SlingologyEIS web platform
**Status:** Draft v0.3 — for review. Not implemented. Issue #7.
**Builds on:** Spec 01 (§6.4 channel registry, §6.5 log sources, §8.2 missingness), Spec 02 (§6
workspace documents, §7 export), Spec 14 (§5 Settings, §6 Journal).
**Evidence:** read-only inventory of one SkyView installation's exports (EIS-Engineering
`workstreams/issue-007/config-inventory.md`; aggregates only).

## Revision history

| Rev | Change |
|---|---|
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
2. **Optional.** No workflow requires a configuration. Garmin imports never ask for one. A Dynon
   recording without one is analysed exactly as today; only configuration-dependent assessments
   (§6) say they are unverified.
3. **Only the engine and sensor subset** is read and stored (§3). Everything else in the files —
   transponder codes, waypoints, network, serial numbers, user settings — is never stored,
   displayed or exported.
4. **Evidence, not inference.** An export shows the configuration at export time. Its date is not
   proof of when an assignment changed, and the newest export is never applied to earlier
   recordings by assumption (§5).
5. **Fail closed.** Where configuration is absent, inconclusive or conflicting, a
   configuration-dependent assessment is marked unverified — never reported as normal and never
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
    label: string;                       // the configured display name, e.g. "FUEL"
    sensor_id: string;                   // the .sfg id
    sensor?: SensorDefinition;           // the matching .sfg entry (§3 subset); absent if not found
  }>;
  problems: ProblemCode[];               // codes only, never text from the files
}

interface ConfigObservation {            // one per export imported
  config_id: string;
  exported_at?: string;                  // stated in the file, or entered/confirmed by the pilot; else absent
  exported_at_source?: "file" | "pilot";
  imported_at: string;
  firmware?: string;                     // major.minor, informational
}

type ProblemCode = "UNKNOWN_SENSOR_ID" | "DUPLICATE_SLOT" | "MALFORMED_BLOCK" | "USER_CAL_PRESENT";
```

`config_id` is the hash of the assignments sorted by (`block`, `slot`) with their sensor
definitions. Firmware, alarms, colour ranges, meters and every other setting are outside it, so
an alarm-only or meter-only change is the same configuration: a new observation, not a new
definition. Two exports of the same subset are one definition with two observations.

`exported_at` is never inferred from a file name or the file's modification time. The import
dialog may offer the modification time as an editable default that the pilot confirms; until
then the observation has no `exported_at`.

**Importing.** The `.dfg` and `.sfg` of one export are imported **together**; a file alone is
refused with a message asking for its companion, and nothing is kept. A file that isn't a
SkyView `.dfg`/`.sfg` is refused. An assignment naming a sensor missing from the `.sfg` is kept
with `UNKNOWN_SENSOR_ID` and resolves nothing. A `.dfg` with any non-empty `ems_user_cal` slot
gets `USER_CAL_PRESENT`: user calibrations are not read in this revision, so every assignment
of that configuration is treated as unresolved (fail closed).

**Privacy.** Only the fields above are stored. Labels are kept only as the slot's configured
name; problems are codes. A test seeds marker text into labels, unknown ids, ignored settings and
malformed blocks and checks that none appears in stored records, diagnostics or an anonymised
workspace export.

## 4. Where it lives

Per workspace (Spec 02 §6.9, `aircraft_config.json`): the list of configurations and the
applicability evidence (§5). A workspace's recordings are one aircraft in practice; a mixed
workspace (Spec 02 §5.6) keeps one list per `aircraft_ident` group. Configurations travel with
a workspace export (Spec 02 §7) — they contain no identifying data by construction (§3).

The original files are not stored.

## 5. Which recordings a configuration applies to

Observations of one aircraft group are ordered by `exported_at`. Observations without it, or
with the same `exported_at` as another, take no part in automatic ordering (pilot assignment
only). A recording is placed by its start time.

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

A pilot assignment is a **frozen set** of recordings (`flight_id`s chosen in Settings, shown as a
range): a recording added later between them is not included by assumption.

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

### 6.1 FUEL-1 — fuel pressure reference (v0.3: qualified)

The Rotax iS regulator holds fuel pressure a fixed amount above airbox (manifold) pressure; the
OM limits are that difference. SkyView logs fuel pressure either as read against outside air
(plain sensor entry) or with a reference subtracted (`differential=1`, a "DIFF" entry). The
loader already infers which from the data per session (`fuel_press_reference`: `outside_air`,
`manifold`, `unknown`).

**Owner evidence (v0.3).** The DIFF entry subtracts manifold pressure: with it the logged fuel
pressure is steady, without it it moves with throttle. The data agrees (reference inferred as
`manifold` after the owner's change, `outside_air` before), and the installation's only
manifold-pressure input is the CAN MAP channel.

| Configuration evidence | Data inference | Fuel pressure used for limits | FUEL-1 state |
|---|---|---|---|
| Applies (§5), plain entry | `outside_air` or `unknown` | Logged value corrected to manifold reference (as today's `outside_air` correction) | **Qualified** |
| Applies, DIFF entry | `manifold` or `unknown` | Logged value, already relative to manifold | **Qualified** |
| Applies | the other one | Logged value as today | **Conflicting — unverified** |
| Applies, assignment unresolved (§3, §6) | any | As today | **Unverified** |
| None, unknown or conflicting applicability | any | As today (data inference only) | **Unverified** |

Qualified results are shown normally, with the FUEL-1 state and evidence available on the flight.
Unverified results are shown with the unverified marking. The logged value is always kept as
`fuel_press_logged_psi`.

Without an applicable configuration, fuel pressure is handled exactly as today (Spec 01 §6.5).

### 6.2 Bindings

| CSV column | Input | Evidence | Status |
|---|---|---|---|
| `Fuel Pressure (PSI)` and `FUEL PRESSURE (PSI)` | `ems1`/`c37_p8` (analog fuel pressure) | On the owner's logs the two columns are identical wherever both are written; the data-inferred reference changed exactly when the `c37_p8` sensor entry changed, which a CAN-sourced value would not do. The CAN fuel-pressure slot (`can_gen_fuelp`) is assigned but no column has been shown to carry it | **Accepted for FUEL-1** (owner, v0.3) on this evidence; revisited if a log shows the two columns differ or a CAN fuel-pressure column appears |

A new binding is accepted the same way: documentation, a controlled check, or owner evidence
consistent with the data, recorded here.

## 7. User interface (Spec 14 §5.4)

Settings → Aircraft: import `.dfg`/`.sfg` (one or both), the list of configurations with their
`exported_at` and changed assignments since the previous one, and the applicability table for
recordings (assign a configuration to a range; clear an assignment). The Dynon import dialog
offers *Add configuration…* when a recording has a configuration-dependent assessment and no
applicable configuration; it is a separate choice from the CSV list and can be skipped. Garmin
imports show nothing new.

## 8. Acceptance

1. Garmin: no change in any workflow, result or test; no prompt.
2. Parsing: synthetic fixtures (valid; malformed; `.dfg` or `.sfg` alone, refused; unknown sensor
   id; mirrored `ems1`/`ems2` slots, no duplicate problem; duplicate slot within a block;
   non-empty `ems_user_cal`) give the stated records and problem codes.
3. Privacy: seeded marker text never reaches stored records, diagnostics or an anonymised export.
4. `config_id`: equal for exports differing only outside the subset (alarm, meters, firmware);
   different when an assignment or its sensor definition changes.
5. Observations: import A, A, B, B (also in reverse order, and after a workspace export and
   reopen) gives two definitions, four observations and the expected brackets.
6. Applicability: bracketed; before-only; after-only; change between neighbours; A, B, A; tied
   and missing `exported_at`; a recording spanning an export; pilot assignment (frozen set) and
   conflict — each gives the §5 state.
7. Binding: a resolved column, an unbound column, a mixed fallback from two columns, and an
   unknown sender each resolve or not as §6 states; plotted data unchanged.
8. FUEL-1: every row of the §6.1 table, including absent or unresolved assignments: the
   qualified rows use the stated value and show no unverified marking; the others are marked
   unverified; logged values unchanged.
9. Re-analysis on configuration change; flight identity, notes and exclusions preserved.
10. Same results through Python, HTTP and the browser host (Spec 04).
11. Owner's private dataset: aggregate table of applicability states and, separately, FUEL-1
    states, reported in the implementing commit.
12. **Practical case: an owner's sensor correction.: an owner's sensor correction.** The owner reviewed recorded data, found
   the fuel-pressure sender configured with the plain entry (`KAV V2 150PSI`), and changed it
   to the DIFF entry; in the same period the SkyView fuel-pressure alarm went from OFF to
   SELF-CLEAR. With the exports before and after imported: (a) the two configurations are
   distinct (`config_id` differs on the sensor entry only; the alarm change creates no new
   configuration); (b) recordings bracketed by plain-entry exports resolve to the plain entry,
   those bracketed by DIFF exports to DIFF, and those between the last plain and first DIFF
   export are unknown until the pilot assigns them; (c) no earlier recording takes the current
   DIFF entry; (d) FUEL-1 states agree with the data inference where it has evidence (inventory:
   no contradiction); (e) limit results are identical whatever the alarm setting.

## 9. Open questions

- Q1. Does any SkyView export state its own export time inside the file? (Inventory: not found;
  `exported_at` is the pilot's entry until it is.)
- ~~Q2~~ Closed v0.3: the DIFF entry subtracts manifold pressure (owner; §6.1).
- Q3. Whether any SkyView column carries the CAN fuel-pressure slot (§6.2). Not needed for
  FUEL-1 on the current evidence.
