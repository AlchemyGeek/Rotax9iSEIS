# Spec 19 — Aircraft Configuration and Sensor Resolution

**Project:** SlingologyEIS web platform
**Status:** Draft v0.1 — for review. Not implemented. Issue #7.
**Builds on:** Spec 01 (§6.4 channel registry, §6.5 log sources, §8.2 missingness), Spec 02 (§6
workspace documents, §7 export), Spec 14 (§5 Settings, §6 Journal).
**Evidence:** read-only inventory of one SkyView installation's exports (EIS-Engineering
`workstreams/issue-007/config-inventory.md`; aggregates only).

## Revision history

| Rev | Change |
|---|---|
| 0.1 | **First draft** (owner approval, 2026-12-17). Acceptance case 9 from the owner's own sensor correction; alarm settings independent of limits (§2). Import the engine/sensor subset of SkyView `USER_CONFIG.dfg` and `SENSOR_CONFIG.sfg`; remember configurations per workspace with the recordings they are known to apply to; resolve a logged channel to its configured sensor; FUEL-1 stays fail-closed until the differential-pressure semantics are validated. Spec 01 v0.37, Spec 02 v0.32, Spec 14 v0.29. |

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

The stored record (`AircraftConfiguration`):

```ts
interface AircraftConfiguration {
  config_id: string;               // sha-256 of the canonical subset (below): same subset, same id
  source: "skyview";
  firmware?: string;               // major.minor only, e.g. "17.6"
  imported_at: string;             // when the pilot imported it (UTC)
  exported_at?: string;            // from the file when stated; else the pilot's entry; never inferred from a file name
  assignments: Array<{
    slot: string;                  // "c37_p8", "can_gen_fuelp", …
    label: string;                 // the logged/displayed name, e.g. "FUEL"
    sensor_id: string;             // the .sfg id, e.g. "KAV V2 150PSI DIFF103757-000/503851-000"
    sensor?: SensorDefinition;     // the matching .sfg entry, subset above; absent if not found
  }>;
  problems: string[];              // malformed block, unknown sensor id, duplicate slot, …
}
```

`config_id` is the hash of the assignments sorted by slot, with their sensor definitions: two
exports with the same engine/sensor subset are one configuration, however many times exported.
Meter readings and other changing settings are outside the subset, so they don't create new
configurations.

**Malformed or unsupported files.** A file that isn't a SkyView `.dfg`/`.sfg` is rejected with
a message. A `.dfg` whose assignment names a sensor missing from the `.sfg` is imported with
that problem listed; that assignment resolves nothing. A `.dfg` imported without its `.sfg` is
accepted, with every assignment unresolved until a `.sfg` is added.

## 4. Where it lives

Per workspace (Spec 02 §6.9, `aircraft_config.json`): the list of configurations and the
applicability evidence (§5). A workspace's recordings are one aircraft in practice; a mixed
workspace (Spec 02 §5.6) keeps one list per `aircraft_ident` group. Configurations travel with
a workspace export (Spec 02 §7) — they contain no identifying data by construction (§3).

The original files are not stored.

## 5. Which recordings a configuration applies to

For each recording, one of:

| Applicability | When |
|---|---|
| **Confirmed by the pilot** | The pilot assigned a configuration to a range of recordings in Settings (Spec 14 §5.4) |
| **Bracketed** | Exports with the **same** `config_id` exist from before and after the recording |
| **Unknown** | Anything else, including a recording only before, or only after, every export of a configuration |
| **Conflicting** | The pilot's assignment and the bracketing disagree, or a recording lies between two exports with different `config_id`s and the pilot hasn't said which applies |

Only *confirmed* and *bracketed* recordings use the configuration. The recorded `exported_at`
values bound a change; they don't place it. A change between two exports leaves the recordings
between them **unknown** until the pilot assigns them.

Adding, removing or reassigning a configuration marks the affected flights stale (Spec 02 §8)
and re-analyses them; flight identity (Spec 02 §5.7) does not change.

## 6. Sensor resolution and configuration-dependent assessments

A logged column resolves to an assignment by its label and slot (Spec 01 §6.5, v0.37). Resolution supplies units, range and, for pressure senders, the
`differential` flag. It never changes a logged value; any interpreted value is a separate
channel.

A **configuration-dependent assessment** is one whose meaning depends on the sender or its
reference. Each is declared with the evidence it needs. The first is FUEL-1.

### 6.1 FUEL-1 — fuel pressure reference (fail-closed)

The Rotax iS regulator holds fuel pressure a fixed amount above airbox (manifold) pressure; the
OM limits are that difference. SkyView logs fuel pressure either as read against outside air
(plain sensor entry) or with a reference subtracted (`differential=1`, a "DIFF" entry). The
loader already infers which from the data per session (`fuel_press_reference`: `outside_air`,
`manifold`, `unknown`).

| Configuration evidence | Data inference | FUEL-1 state |
|---|---|---|
| Applies (§5), plain entry | `outside_air` | **Agrees — unqualified** |
| Applies, DIFF entry | `manifold` | **Agrees — unqualified** |
| Applies | the other one | **Conflicting** |
| Applies | `unknown` | **Configuration only — unqualified** |
| None or unknown | any | **As today** (data inference only), **unqualified** |

In every state the fuel-pressure limit results are shown as **unverified**, with the state and
its evidence. No state is **qualified** in this revision: what the DIFF entry subtracts (CAN
MAP, another source) and how it is logged is not stated in the files and must be validated from
Dynon documentation or controlled evidence first. Qualification is a later revision of this
section with that evidence cited.

FUEL-1 does not change how fuel pressure is displayed or corrected today (Spec 01 §6.5); it adds
the evidence state and the unverified marking.

## 7. User interface (Spec 14 §5.4)

Settings → Aircraft: import `.dfg`/`.sfg` (one or both), the list of configurations with their
`exported_at` and changed assignments since the previous one, and the applicability table for
recordings (assign a configuration to a range; clear an assignment). The Dynon import dialog
offers *Add configuration…* when a recording has a configuration-dependent assessment and no
applicable configuration; it is a separate choice from the CSV list and can be skipped. Garmin
imports show nothing new.

## 8. Acceptance

1. Garmin: no change in any workflow, result or test; no prompt.
2. Parsing: synthetic `.dfg`/`.sfg` fixtures (valid, malformed, missing `.sfg`, unknown sensor id,
   duplicate slot) give the stated records and problems; nothing outside §3 is stored.
3. `config_id` equal for exports differing only outside the subset; different when an
   assignment or its sensor definition changes.
4. Applicability: bracketed, before-only, after-only, change-between-exports, pilot assignment
   and conflict each give the §5 state.
5. FUEL-1: every row of the §6.1 table; no state reports qualified; limit results carry the
   unverified marking; logged values unchanged.
6. Re-analysis on configuration change; flight identity, notes and exclusions preserved.
7. Same results through Python, HTTP and the browser host (Spec 04).
8. Owner's private dataset: aggregate agreement table (sessions by FUEL-1 state) reported in the
   implementing commit, as in the inventory.

9. **Practical case: an owner's sensor correction.** The owner reviewed recorded data, found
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
- Q2. The DIFF entry's reference and logging (FUEL-1 qualification). Owner to obtain Dynon
  documentation or run a controlled check.
