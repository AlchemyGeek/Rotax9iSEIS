# Spec 09 — Limit Filters and Change Monitoring

**Project:** SlingologyEIS
**Status:** v0.27 — the take-off power time limit is named by the engine profile, no boost wording on the 912iS (§6.4, Q9), engine 1.2.4; v0.26 — Phase 10 (Events page, §12.5) implemented, engine unchanged at 1.2.0 (§16, Phase 10 notes); v0.25 — the filter charts give the reading and the time beside the excess and the share (owner, Nov 29 2026); v0.24 — Events page (§12.5) proposed, Phase 10 (§16); v0.23 — Phase 9 (normal range and outer bound, §6.9) implemented, engine 1.2.0 (§16, Phase 9 notes); v0.21: Phase 8 (phase-of-flight exclusion, §7.5) implemented (commit f92c55c), with v0.21's reason-order amendment pending, to ship as engine 0.30.0; Phases 1–6 implemented (engine 0.22.0); Phase 7 topic limit references implemented (Spec 10 Phase B, engine 0.25.0); Phase 7's D6 limit fixes (§6.8) proposed, not implemented (§16); Q5 resolved by Spec 12 §8.2 (Session B); §5/§8.2 cross-references to Spec 12 Phase 6's event frequency (Session C)
**Suggested repo path:** `docs/specs/09-limit-filters.md`
**Builds on:** Spec 01 (engine contract, baselines §8.4, insight rules, annotations R3), Spec 02 (workspace files, `FleetSelection`), Spec 03 (Flight view, Baselines & models, Notes page), Spec 08 (persistence pattern for consecutive-flight insights)
**Baseline reviewed:** branch `webui` at commit `3f71549` (2026-09-29), engine 0.14.0

**Revision history**

| Version | Change |
|---|---|
| 0.1 | Initial spec from the design discussion of 2026-09-29. |
| 0.2 | Filters are built on the baseline machinery instead of a parallel statistics stack. Per-limit monitor metrics are registered as ordinary baseline metrics for every limit. A filter's reference is a **frozen baseline**: a fixed set of flights, evaluated with the existing baseline functions, honouring excluded flights and OAT/DA stratification. `drift_z` is removed in favour of the metric's `outlier_z_threshold`. The filter editor gains a "what would this hide?" preview reusing the rule playground's diff. New §2: plain-language comparison of baselines and filters. |
| 0.3 | Q8 resolved: `baseline_deviation` moves to stratified comparison as well (Spec 01 v0.13, R8). Filters and baseline insights now share one rule for choosing comparable flights: same band if it has `n_min` points, otherwise all flights. §7.1 and §8.2 reference that rule instead of restating it. |
| 0.4 | Phase 1 implemented. Q3 and Q6 resolved from the log-set report (§6.2, §15). KACV counts corrected: the "77 events" of §1 predate the current checker; before merging it finds 38 on that log. `FlightAnalysis.limits` added (§11.1). Runs split where phase filtering leaves a time gap (§6.2). New §16: phased implementation plan and status. |
| 0.5 | Phase 2 implemented. Q7 resolved: `fuel_press_max` is OAT-stratified (§6.5). Engine-running time and the per-limit metric naming pinned down (§5). |
| 0.6 | Phase 3 implemented, including z mode and the frozen baseline (moved up from Phase 4, since z needs them). Q1 and Q2 adopted as proposed, with 916iS placeholder caps listed in §6.3. Where the computed limits' policies live (§6.3); notes follow a limit across filtered/breach insights (§10.1). |
| 0.7 | Phase 4 implemented. A std floor for `time_above_pct` added to §13; the effective reference, invalid filters and the Drifting windows pinned down (§8, §16). |
| 0.8 | Phase 5 implemented: copy filters between same-model workspaces (§9). |
| 0.9 | WARNING limits are never filterable; placeholder caps removed (§6.3, Q2). New `min_rpm` gate (§6.6); `fuel_press_min` checked only at ≥ 1,000 rpm. |
| 0.10 | No std floors in the drift checks; a zero-spread reference means any increase counts (§13, Phase 4 notes). Filtering a limit exceeded on fewer than 5 reference flights is allowed but flagged "not advisable" (`propose_limit_filter` advisory, §11.2, §12). |
| 0.11 | **Reopened: WARNING limits are filterable again, with a required note (§6.3).** A consistent WARNING exceedance can be a real issue or an artifact of sensor/calibration drift, and the engine can't tell the two apart — the v0.9 blanket block traded that judgment call for an always-safe default, but a note lets the pilot record which it is and why, same mechanism as a CAUTION limit's optional note, just mandatory. `oil_press_min` keeps its own explicit `filterable: false` override (§15 Q1) — unaffected, since it's a profile-level lock, not the severity rule. No new caps reinstated; the placeholder caps removed in v0.9 stay removed. |
| 0.12 | **RPM limits and overboost (Q4 resolved, Phase 6 proposed).** The profiles encoded the OM's two RPM rules (5,500 rpm max continuous; 5,800 rpm for at most 5 minutes) wrongly: `rpm_continuous_max` had no time allowance, so every takeoff at T.O. power raised a CAUTION, and `rpm_takeoff_max` reported a run above 5,800 rpm only if it lasted over 300 s, so a short overspeed went unreported. Overboost becomes the single owner of the 5-minute rule and is reported by `limit_exceedances` as an ordinary event, built with the 30 s merge gap (§6.4); `rpm_continuous_max` is retired; `rpm_takeoff_max` becomes a plain ceiling with no time limit, and `time_limit_s` leaves the profile schema (§6.7). Two new optional `filter_policy` fields, `magnitude_modes` and `duration_allowed`, let a profile restrict a limit's filter (§6.3); they replace overboost's hard-coded special case. The 5,800 rpm ceiling declares absolute mode only, no duration condition and a 30 rpm band cap, so a pilot can filter takeoff-setpoint jitter (e.g. +20 rpm) without being able to hide an overspeed. `overboost_time` no longer emits a threshold insight (§10.2, §10.3; Spec 10 §4.1). Applied to all four profiles. |
| 0.13 | **Spec 10 alignment (Phase 7 proposed).** Spec 10 §4.1 now applies to the oil and coolant topics too: `oil_temp_peak` and `coolant_temp_peak` lose their `threshold` triggers. All three topics that reference a limit declare it in a new rule-level **`limit_refs`** field, which drives the mirrored badge and the analysis line but never emits an insight (§10.2, §10.3, §12.1); rules version bumped. Limit saturation (Spec 10 D6) is handled by tests on our side, not by pilots: profile and phase-rule changes must keep Spec 10 acceptance 8–10 green (§14, items 21–22). |
| 0.14 | Rules versions for Phase 7 no longer hard-coded: Phases 6 and 7 and Spec 10's Phase A each bump `insight_rules.json` to the next version at implementation, in the order they land. **Spec 10 D6 diagnosis applied (§6.8).** D14: `volts_min` gets the engine-running gate (`min_rpm`), removing shutdown 0.0 V readings. D15: `fuel_press_max` keeps the OM 46 psi; its steady offset on N117ZS is cause 3a (pilot filter; Spec 10 allowlist). D16: `rpm_idle_min` to be re-encoded from the OM's exact idle wording, plus an engine-running gate for the pre-start artifact — pending the OM lookup. D17: `rpm_takeoff_max` keeps v0.12's hard ceiling and pilot magnitude filter (prop-governor overshoot treated as cause 3a), plus a resolution tolerance if rpm is quantized — pending the OM transient-overspeed check; the six flights above 5,830 rpm reviewed individually (acceptance 18). `fuel_press_min`'s saturation was already fixed by the §6.6 gate. Phase 7 extended. |
| 0.15 | **D16 and D17 decided (§6.8).** `rpm_idle_min`: the OM states 1,800 rpm as a true minimum; the `min_rpm: 1000` gate (commit b6fbaba) stays; a new **idle-established** condition removes start-up spool-up; N117ZS's steady 20–30 rpm low idle is cause 3a (allowlist); the profile note's "normal governor variation" replaced by the actual rationale for `min_duration_s`. `rpm_takeoff_max`: no OM transient allowance and no resolution tolerance (10 rpm steps mean any reading above 5,800 is a real exceedance); hard ceiling, pilot filter ≤ +30 rpm, allowlist entry citing the Maintenance Manual Line. Mirrored-badge wording aligned with the contract: the mirrored outcome is `suppressed` or `breach` (§10.2, §12.1, acceptance 21). |
| 0.16 | **Q5 resolved (Spec 12 §8.2).** The per-limit metrics get Trends panels after all — generated per limit (filtered, or at least one exceedance), not declared per topic, so limits that have never fired produce no panel. |
| 0.17 | **Spec 12 Phase 6.** §5: the stale "hidden from the Trends view until the follow-up" note corrected now that Spec 12 §8.4 draws them; overboost's "has an event" rule (`block_s > limit_value`, not `> 0`) written down, since `block_s` is a continuous block length present on nearly every flight. §8.2: `frequency_delta` is confirmed shared with Spec 12 §5.8's event frequency (same constant and "has an event" rule, different recent/reference windows — Notes' fixed `frequency_window` vs. Trends' own recent window). |
| 0.18 | **Filters on CAS events** (Spec 01 v0.21, Spec 10 D19). A filter attaches to a *target*: a limit (as before) or a classified CAS alert (`cas_id`, today only `ENGINE ECU`). CAS targets offer the duration condition only — there is no excess, so no magnitude condition and no z reference; the §8 change monitor runs on event frequency alone (Spec 12 §5.8). §4, §7.3, §9, §10.1, §11 updated; `limit_id` becomes `target` in storage (migration: existing records are `{kind: "limit"}`). Phase-scoped suppression for a target, decided 2026-10-11 (per-limit phase exclusion), is specified separately when it lands and applies to CAS targets the same way. |
| 0.19 | §12.1 reworded for Spec 03 v0.16: events are a first-class **Events** section on the Flight view (one chronological table, limit and CAS), not cards inside the limits topic. Filter actions, pre-fill, preview and the mirrored topic badges are unchanged; only where the rows render. |
| 0.20 | **Phase-of-flight exclusion (§7.5, Phase 8 proposed).** A filter on a limit can list flight phases to exclude. An event lying **wholly** within the excluded phases is suppressed (`suppressed_by: "phase"`); an event touching any phase not excluded, or UNKNOWN, is judged by the filter's other conditions as before. Phase is a third intention alongside magnitude and duration: any condition that tolerates an event suppresses it, and a filter may carry phases alone. Excluded-phase events stay in the change monitor's metrics, so growth in them makes the filter Drifting, and they are never a breach (§8.1). New policy field `phases_allowed` (default true, §6.3); `rpm_takeoff_max` and `overboost` declare `false`, because a phase exclusion would bypass the ceiling's 30 rpm cap and the 5-minute rule (§6.4, §6.7). CAS targets get no phase condition: their ground/in-flight split already belongs to the classifier (Q12). Phase *scope* — a band applying only within chosen phases — is deferred (Q10). Acceptance 24–28. |
| 0.21 | **From the Phase 8 implementation (f92c55c).** Reason order changed to `phase`, then `magnitude`, then `duration` (§11.3): magnitude-before-duration is the order the code used before v0.20, so a flight with no phase filter keeps exactly the labels it had, as acceptance 28 requires; v0.20's "simplest reason" ordering would have relabelled events that both a band and a duration tolerate. §7.5 records where an event's phases come from (evaluation time, from the stored phase segments; uncovered rows are UNKNOWN) and that rows the profile dropped inside an event still count toward its phases. Q11 resolved: excluding every phase is allowed, with the preview warning. Engine 0.30.0 for Phase 8, accepting that the Sync rules (Spec 03 v0.17) mark every flight for re-analysis on the bump. |
| 0.22 | **Normal range and outer bound (§6.9, Phase 9 proposed).** A limit may carry the OM's second, wider figure as an outer bound. An event between the bounds is reported at `info`, with both figures and the OM's qualifier, and is never called an exceedance; an event beyond the outer bound is reported at the limit's severity. Inside the band a continuous excursion of 3 s or less raises nothing where the OM gives that allowance; power change is not detected. Applied to `fuel_press_max`, `fuel_press_min` and `oil_press_max` in all three profiles; `oil_press_cold_max` is retired; `min_duration_by_phase` leaves `fuel_press_max`; 916iS and 915iS gain `oil_press_min_low_rpm`; the 916iS bus-voltage notes say they are not OM limits. Filters are unchanged and apply to both levels (§7.6). One insight per limit per level (§10.1). Spec 10 D15 revised (D21): saturation counts outer-bound events only and the `fuel_press_max` allowlist entry is retired. Decided in chat 2026-11-28. Acceptance 29–37; Q13–Q15. |
| 0.23 | **Phase 9 implemented** (engine 1.2.0, 2026-11-28). Two owner decisions taken with the data change §6.9.6: `fuel_press_max` gains `min_rpm: 1000` (with the engine stopped, the sender reads 46–51 psi for minutes in PRE_START), and `oil_press_min_low_rpm` has `min_duration_s: 10`, not 5 (at start, with rpm ≥ 1,000, oil pressure reads below 11.6 psi for 1–5 s on 65 of the 126 logs while it builds; two of those readings last 5 s and would raise a WARNING at 5) — both this project's choices, not OM figures. As built (§16 Phase 9 notes): a band event's peak is its highest in-band reading and `outer_s` counts its seconds beyond the outer bound; `time_above_pct` is the union of event time, so the two levels are not double-counted; profiles may carry a `help_note`. Acceptance 29–37 pass; the reports of 31–33 are recorded in §16. Q13 confirmed by the data; Q14 unchanged (Spec 12 Q6); Q16 opened from report 31 and resolved by the owner: the allowance stays unconditional (§6.9.3). Acceptance 12's replay expectation changes: no Drifting (§16). |
| 0.24 | **Events page (§12.5, Phase 10 proposed; owner's decisions of 2026-11-29 and 2026-11-30).** A top-level page lists every rule (a limit at one level, or a classified CAS alert) that has at least one occurrence in the workspace, grouped by severity and ordered by frequency within it. Each limit rule is a chart of one point per occurrence, peak value against Tach time, with the normal bound and, where the limit has one, the outer bound drawn as lines. Suppressed occurrences are hollow and can be hidden. A point opens its flight at the occurrence's window. CAS alerts are tick strips, grouped by their CAS class. Trends keeps its event panels (Spec 12 §8.4). One new read-only operation (§11.2); no change to event formation, filters, the change monitor or insights. Concepts in §4; acceptance 38–46; Q17–Q20. |
| 0.25 | **The reading beside the excess** (owner, 2026-11-29). §12.2: a filter's charts showed only how far past the limit a flight went and the share of engine time, so a pilot had to work out that 20 rpm under the 1800 rpm idle minimum is 1780 rpm. The peak chart gains a right-hand axis in the reading itself and its tooltip gives both; the time chart's tooltip gives the seconds beside the %. §11.3's `FilterHealth.series` gains `peak_value` (limit ± `peak_excess`) and `time_above_s` (the union of the flight's event spans for the limit, the seconds `time_above_pct` divides). Derived when health is evaluated; no engine version change. |
| 0.26 | **Phase 10 implemented** (2026-11-30; engine 1.2.0 unchanged, nothing stored changes). `list_rule_occurrences` on both hosts and as the MCP tool `events_list`; the Events page (§12.5) with its two ways in. As built and the decisions the build took: §16, Phase 10 notes. No spec text disagreed with the repo; Q17–Q20 carry the as-built answers. |
| 0.27 | **The take-off power time limit is named by the profile (Q9 answered).** Engine 1.2.4 (Dec 2026): stored exceedance events carry the limit's label and note, so stored flights are marked for re-analysis. The limit is keyed `overboost` in every profile; the name is right for the turbocharged 915iS/916iS and wrong for the normally aspirated 912iS. The id stays `overboost` (filters, Journal entries, pins and shift history reference it); only what a pilot reads changes. The `overboost` block gains `label`, `description` and `wording: {block, time}` (§6.4): the 912iS says *Take-off power time limit*, the 915iS/916iS keep *Overboost* and their wording. The catalogue entry, the exceedance event (label and note), the `overboost_time` analysis line, the filter Drifting text, the Trends limit panel and the `overboost_time` change phrasing take the name from there. The 912iS note on `rpm_takeoff_max` no longer calls the 5-minute rule "the overboost limit". OM numbers unchanged. Stored filters and Journal entries need no migration: both are titled on read from the catalogue. |

**Note on numbering:** Number 06 stays reserved for the tabled research mode.

---

## 1. Problem

Limit insights compare every flight against the engine profile's OM limits. On a real aircraft, some parameters sit consistently a little past a limit because of instrumentation, sensor accuracy, or the individual engine. The same exceedance then fires on every flight. The pilot learns to skim past the limits topic, which defeats its purpose.

The KACV log (`log_20260423_200615_KACV.csv`) shows the problem at full scale:

- **Fuel pressure maximum (46.0 psi, CAUTION):** 77 events, 3 h 26 min above the limit in a 4 h 27 min window. (Counted before the current `min_duration_by_phase` rules; the engine 0.16 checker finds 38 events on this log.) Peaks are mostly 46.1–46.4 psi, sometimes 47–48.2 psi, and once 50.4 psi for 33 min.
- **Fragmentation:** most gaps between those 77 events are 3–30 s. The reading dips to 46.0 psi for a second and the checker starts a new event. Each event becomes its own insight.
- **Duplication:** an oil or coolant temperature exceedance fires twice, once in `limit_exceedances` (from the engine profile) and once in `oil_temp_peak` / `coolant_temp_peak` (from a hard-coded `"limit": 248` in `insight_rules.json`).

The pilot needs to silence known, consistent exceedances and still be told when that behaviour changes.

## 2. Baselines and filters in plain language

This section is written for pilots, not developers. It can be reused in the README user manual.

**Your baseline** is the tool's memory of what is normal for your engine. It learns automatically from your flights and keeps learning. It tells you when a flight is unusual *for your aircraft*, even if nothing went past an OM limit.

**A filter** is your own statement about one OM limit: "on my aircraft, this limit is exceeded in a way I understand and accept." You set it, you explain why, and the tool keeps quietly watching that limit for you. If the exceedance gets bigger, longer, or more frequent than when you set the filter, you are told.

| | Baseline | Filter |
|---|---|---|
| **Question it answers** | "Is this flight normal for my engine?" | "Is this limit exceedance one I already know about?" |
| **Who creates it** | The tool, automatically | You, from a limit insight |
| **What it covers** | Engine measurements such as EGT spread, oil and coolant peaks, fuel flow | Only OM limits (the red and yellow lines in the Operators Manual) |
| **What it compares against** | Your own past flights | The OM limit, plus how your engine behaved around it when you set the filter |
| **Over time** | Keeps learning from every new flight | Stays as you set it. Its "normal" is frozen until you choose to re-baseline |
| **Why the difference** | Tracks your engine as it ages | A filter that kept learning would slowly accept a problem that is getting worse |
| **When something is off** | A "watch" insight: unusual for your engine | "Beyond your filter" at the limit's normal severity; everything else is collapsed into one quiet line |
| **How it reports change** | Trends on the Trends page | A status on the Notes page (Stable, Drifting, Breached, Review due) and a badge on Notes |
| **Weather** | Compares flights in similar outside temperature or density altitude where it matters, and falls back to all flights until there are enough similar ones | Same rule |
| **Flights you excluded** | Ignored | Ignored |
| **Where you manage it** | Baselines & models page | Notes page |
| **Risk if misused** | Low: it only adds information. A bad flight can skew it, so exclude that flight | Higher: a filter can hide a real problem. That is why it requires a reason, has limits on red-line parameters, and asks you to review it periodically |

**They work together.** A filter hides known exceedances; it does not switch off the baseline. If you filter oil temperature because your gauge reads a few degrees high, a flight that is unusually hot *for your engine* still gets a "watch" insight from the baseline.

**Example.** Your fuel pressure reads 46.1–46.4 psi against a 46.0 psi maximum on almost every flight. You set a filter: "up to 2.5 psi over is fine; the sender reads high, confirmed by my mechanic." From then on each flight shows one quiet line, "fuel pressure: 17 readings within your filter." A reading of 50.4 psi would still show as a caution, marked "beyond your filter." If, over the next flights, the pressure spends more and more of each flight above 46.0, the Notes page marks the filter **Drifting**, even though no single reading broke your 2.5 psi margin.

## 3. Goals

1. Let the pilot set a workspace-wide **filter** on any OM limit, starting from an exceedance insight, and manage it on the Notes page.
2. Independent filter conditions, matching distinct pilot intentions: **magnitude** ("a little high is fine"), **duration** ("brief spikes are fine") and, since v0.20, **phase** ("this happens on the ground, and that's fine"), so a limit can be quieted in the phases where its events are known and accepted without silencing it elsewhere.
3. Filtered exceedances are **suppressed, not deleted**. They collapse into one informational insight that expands to the individual events.
4. A **change monitor** on every filter reports breaches, drift inside the band, and filters that are overdue for review.
5. **Guardrails** for WARNING-severity limits.
6. Fix fragmentation (one insight per limit per flight, and jitter-tolerant event detection) and duplication (topic threshold insights follow the profile limit).
7. **Reuse the baseline machinery** for all statistics: one set of functions, one exclusion list, one z threshold per metric, the same stratification.
8. (v0.22) Report a reading that is outside the OM's normal range but inside the OM's outer figure as what it is, at `info`, without calling it an exceedance and without hiding it (§6.9).
9. (v0.24) Show every occurrence of one rule across the workspace's flights against the figure that triggers it, without aggregating by flight and without judging it (§12.5).

**Non-goals:**

- Filtering `baseline_deviation` or `trend` insights. They are measured against the aircraft's own history, so a constant bias doesn't make them repeat; their tuning belongs to the rule playground and per-metric overrides.
- New insights from the per-limit baseline metrics (§5). They are baselined and charted, but no rule in `insight_rules.json` triggers on them. Their only consumer in this spec is the filter monitor.
- Changing OM limit values. `engine_overrides.json` (Spec 02) remains a separate, undesigned idea. A filter never changes the displayed limit.
- Shutdown artifacts (e.g. KACV's −0.6 psi fuel pressure and 0.0 V bus at 00:35). These are a phase-suppression gap to be investigated separately, not something to filter.
- A Trends-view group for the per-limit metrics — built in Spec 12 (§8.4's limit panels), not here.

## 4. Concepts

**Limit.** One entry in an engine profile's `limits` list, plus the two computed EGT split limits and the overboost limit. Identified by a new stable `limit_id` (§6.1).

**Target (v0.18).** What a filter attaches to: a limit (`limit_id`, §6.1) or a classified CAS alert (`cas_id`, Spec 01 §8.6 — today `ENGINE ECU`). CAS events have a duration and a phase but no excess.

**Filter.** A per-workspace record attached to exactly one target. For a limit it holds any combination of a magnitude, a duration and (v0.20) a phase condition, at least one; for a CAS target, a duration condition only. The UI presents the conditions as separate toggles. At most one filter per target per workspace.

**Excess.** How far an event went past the limit, in engine units (Spec 01 §6.4): `observed − limit` for MAX, `limit − observed` for MIN. Always positive for a real exceedance.

**Suppression rule (either-filter).** An event is suppressed if **any** condition present tolerates it: magnitude, duration or (v0.20) phase. Each condition says "this kind of exceedance is fine"; an event needs only one reason to be fine.

**Breach.** An event on a filtered limit that no condition tolerates. It is reported at the limit's normal severity, marked "beyond your filter".

**Live baseline.** The existing all-flights baseline from `update_fleet` (Spec 01 §8.4): every included flight, recomputed on "Rebuild baselines".

**Frozen baseline.** A baseline over a fixed list of flight IDs chosen when a filter is created or re-baselined, computed with the same functions (`baseline`, `baseline_stratified`) as the live baseline. The **membership** is frozen; the numbers are recomputed from the current flight analyses, so they stay correct after an engine upgrade re-analyses the flights, and a flight later excluded from baselines drops out of the frozen baseline as well.

**Normal bound, outer bound, band (v0.22).** The normal bound is a limit's `min_val` or `max_val`. The outer bound is an optional second figure on the same side, further from normal, printed by the OM for the same parameter. The band is the readings between them (§6.9).

**Level (v0.22).** Every event has one: `normal_range` if its peak lies in the band, `limit` if its peak is beyond the outer bound. An event on a limit with no outer bound is always `limit`. Excess is measured from the normal bound at either level.

**Occurrence (v0.24).** One event as §6.2 and §6.9.2 form it (after merging and the band allowance): the same object as a row of the Flight view's Events section. The Events page (§12.5) forms nothing of its own.

**Rule (v0.24).** What an occurrence is an occurrence *of*: a target at one level. For a limit target that is `limit_id` + `level`, so a limit without an outer bound is one rule and a limit with one is two. A CAS target (`cas_id`, today `ENGINE ECU`) has no level and is one rule.

**Rule frequency (v0.24).** The number of a rule's occurrences in the workspace, suppressed ones included.

## 5. Per-limit baseline metrics

Every limit in the workspace's engine profile gets two per-flight metrics, filtered or not:

| Metric id | Flight metric column | Definition |
|---|---|---|
| `limit_<limit_id>_peak_excess` | `lim_<limit_id>_peak_excess` | Largest excess of any (merged) event on the flight. Missing (NaN) if the flight had no event. |
| `limit_<limit_id>_time_above_pct` | `lim_<limit_id>_time_above_pct` | Total duration of the limit's events ÷ engine-running time, in %. 0 if no events. |

For `overboost`, `peak_excess` is replaced by `limit_overboost_block_s`, the longest continuous block (`ob_max`), and `time_above_pct` is not produced.

- Computed in `analyze_flight` from `FlightAnalysis.exceedances` after merging (§6.2). Engine-running time uses phase detection (engine start to shutdown), so the metric doesn't depend on flight length. Implemented as the span of rows not labelled `PRE_START` or `SHUTDOWN` (`limits.engine_running_s`).
- Limits never checked for events (`report_in_exceedances: false`, e.g. `oil_temp_optimal_low`) get no metrics. `peak_excess` is missing with reason `NOT_APPLICABLE` on a flight without events, and both are `CHANNEL_MISSING` when the log lacks the limit's channel.
- The overboost metric is `lim_overboost_block_s` on the flight and `limit_overboost_block_s` in the fleet.
- `BASELINE_LOW_N` fleet diagnostics are not emitted for these metrics; the filter monitor reports its own (`FILTER_REFERENCE_LOW_N`).
- Registered in the metric registry and added to `BASELINE_METRIC_DEFS`, generated from the engine profile rather than hand-listed. Their stratification band comes from the limit's `stratify_by` (§6.5).
- `update_fleet` baselines them exactly like every other metric: points, trend over engine hours, outliers at `resolve_outlier_z_threshold(metric_id)`, and stratified baselines.
- They have no insight rules (§3 non-goals). Spec 12 §8.4 draws them on the Trends view, in a generated panel per limit — not a hand-maintained group here.
- **Share of flights with events** is derived from the `time_above_pct` points (value > 0); it is not a separate metric. For `overboost`, whose `block_s` is a continuous block length present on nearly every flight rather than a sparse exceedance value, "has an event" is `block_s > limit_value` instead. Spec 12 §5.8's event frequency (the Trends page's per-limit change signal) reuses this exact "has an event" rule and the `FREQUENCY_DELTA` constant below (§8.2), computed over Trends' own recent window rather than this spec's fixed `frequency_window` monitored flights — two different windows for two different pages, not a second, competing definition of an event.
- **Limits with an outer bound (v0.22, §6.9).** `peak_excess` and `time_above_pct` keep their definitions and are measured from the normal bound, so they cover events at both levels. Such a limit gets a third metric, `limit_<limit_id>_time_beyond_outer_pct` (flight column `lim_<limit_id>_time_beyond_outer_pct`): total duration of its `limit`-level events ÷ engine-running time, in %, 0 if none; baselined and stratified like the other two. "Has an event" is computed per level for these limits.

## 6. Engine profile changes

### 6.1 Stable limit IDs

Add `id` to every entry in `limits` in all four `engines/*.json`. `param` plus side is not unique today: `rpm` has three limits and `oil_press_psi` has two MAX limits.

Proposed IDs for the 916iS:

| Label | `id` |
|---|---|
| Idle RPM minimum | `rpm_idle_min` |
| ~~Max continuous RPM~~ | ~~`rpm_continuous_max`~~ — retired in v0.12 (§6.7) |
| Takeoff RPM (5-min limit) | `rpm_takeoff_max` |
| Oil pressure min (>3500 rpm) | `oil_press_min` |
| Oil pressure min (<3500 rpm) | `oil_press_min_low_rpm` — 912iS since its OM verification; 916iS and 915iS from v0.22 (§6.9) |
| Oil pressure max (>3500 rpm) | `oil_press_max` |
| ~~Oil pressure max (cold start)~~ | ~~`oil_press_cold_max`~~ — retired in v0.22 (§6.9); its figure is `oil_press_max`'s outer bound |
| Oil temp minimum (takeoff) | `oil_temp_takeoff_min` |
| Oil temp maximum | `oil_temp_max` |
| Oil temp optimal band (low) | `oil_temp_optimal_low` |
| Coolant temp maximum | `coolant_temp_max` |
| EGT1–4 maximum | `egt1_max` … `egt4_max` |
| Manifold pressure maximum | `map_max` |
| Fuel pressure minimum | `fuel_press_min` |
| Fuel pressure maximum | `fuel_press_max` |
| Bus voltage minimum | `volts_min` |
| Bus voltage maximum | `volts_max` |

The two computed EGT split limits get fixed IDs `egt_split_high_flow` and `egt_split_low_flow`, declared in the profile's `egt_spread` section. The overboost limit gets `overboost` in the `overboost` section. A retired ID is never reused for a different limit. The same ID means the same limit across engine models. `limits.py` fails loudly on a missing or duplicate ID.

### 6.2 Exceedance merge gap

New profile-level field:

```json
"exceedance_merge_gap_s": 30
```

An event ends only when the reading has stayed within the limit for at least this many seconds. Shorter dips are absorbed into the event. The gap is measured in **time** (`datetime`), not rows, because phase filtering (`lim.phases`) makes rows non-contiguous. Merging happens **before** the `min_duration_s` and `min_duration_by_phase` checks, so those apply to the merged event (`time_limit_s`, also applied after merging until v0.12, is removed in §6.7). Value is a placeholder to be tuned on the full log set (§14).

On KACV, fuel pressure max goes from 38 events to 33 at a 5 s gap, 7 at 30 s, and 3 at 120 s.

**Chosen value (Phase 1, from `notebooks/05_limit_events_report.py` on the N117ZS log set, 107 logs):** 30 s. Across the log set fuel pressure max drops from 573 events to 158 at 30 s (138 at 60 s); 82% of its within-limit gaps between raw runs are ≤ 30 s, and the curve flattens past 30 s. No limit gains a time-limit (5-minute rule) event from merging.

**Per-limit override** `exceedance_merge_gap_s` on a limit entry replaces the profile value for that limit (Q3). `rpm_idle_min` ships with 0: its `min_duration_s: 30` exists to ignore brief governor dips, and merging joins those dips into events that then pass the 30 s rule (54 → 100 events at a 30 s gap, 10–18 flights with idle events that had none).

**Runs split at time gaps.** Phase filtering drops rows, so two exceeding stretches either side of an excluded phase were adjacent in the filtered frame and read as one run. A run now breaks wherever consecutive rows are more than 1.5× the median sample period apart; merging then decides, in time, whether to re-join them. This also applied before Spec 09 and is fixed regardless of the gap.

### 6.3 Filter policy

New optional per-limit field:

```json
"filter_policy": {
  "filterable": true,
  "magnitude_modes": ["absolute", "percent"],
  "duration_allowed": true,
  "max_band_abs": 35.0,
  "max_duration_s": 10,
  "review_interval_h": 25
}
```

Defaults, when the field is absent:

| Profile severity | `filterable` | Magnitude modes | Band cap | Duration cap | Note | Review interval |
|---|---|---|---|---|---|---|
| CAUTION | true | absolute, percent, z | none | none | optional | 50 h |
| WARNING | true | absolute, percent, z | none | none | **required** | 25 h |

**Restricting a limit's filter (v0.12).** Two optional fields narrow what a filter on one limit
may use. Both default to the table above when absent.

- `magnitude_modes`: the subset of `absolute`, `percent`, `z` this limit allows. A cap on the band
  is enforced in absolute and percent mode only (§7.3), so a limit with a band cap that must not be
  bypassed declares the modes the cap covers.
- `duration_allowed`: `false` removes the duration condition (§7.2) for this limit; `max_duration_s`
  is then ignored.
- `phases_allowed` (v0.20, default `true`): whether a filter on this limit may carry a phase
  condition (§7.5). Two limits declare `false` in all four profiles, because a phase exclusion
  would defeat a guardrail they rely on:
  - `rpm_takeoff_max`: excluding TAKEOFF_ROLL and CLIMB would hide an overspeed of any size
    there, bypassing the 30 rpm band cap (§6.7);
  - `overboost`: it measures time in a regime, so excluding phases would remove part of the
    5-minute rule (§6.4).

  Every other filterable limit allows it, WARNING limits included: their required note, the
  fleet-wide preview (§12.1) and the change monitor (§8.1) are the safeguards.

These replace the hard-coded overboost case (`is_overboost` in the policy code): overboost now
declares its restrictions in its profile section like any other limit (§6.4). The 5,800 rpm
ceiling uses them (§6.7).

`filterable: false` (with a pilot-facing `reason`) makes a limit non-filterable regardless of
severity — it is the only way a limit stops being filterable; `oil_press_min` is the shipped
example (Q1), locked the same way whether its severity is WARNING or anything else.

**Superseded in v0.9, reopened in v0.11.** v0.9 made WARNING limits never filterable: a WARNING
limit is an OM red line, so the reading was treated as either real or a sensor fault to fix at the
source, never something to tolerate. v0.11 reopens this: a consistent exceedance on a real
aircraft can equally be an artifact of sensor calibration or another systemic quirk, not a true
WARNING-worthy condition, and the engine has no way to tell the two apart from the data alone.
Rather than force every such case into "never filterable," a WARNING limit is filterable like any
other, but `note_required` defaults to true for WARNING severity (unlike CAUTION, where it stays
optional unless the profile asks for it) — the pilot's note is the record of which case applies,
checked at review time the same way a CAUTION filter's optional note is. The v0.9 placeholder caps
(`max_band_abs`/`max_duration_s` tied to WARNING) stay removed — nothing in the log set motivated
reinstating them, and a band/duration cap is still available to any limit via an explicit
`filter_policy` override regardless of severity. Overboost, treated as WARNING (§6.4), is
filterable under the same WARNING default as any other WARNING limit, with no profile override
singling it out; its band mechanics work the same way they do for a CAUTION limit that uses them.

### 6.6 RPM gate

New optional per-limit field `min_rpm`: the limit is checked only on rows where RPM is at least
this (a missing RPM reading counts as stopped). It exists for limits that mean nothing with the
engine stopped, where phase labels can't be trusted: on 10 N117ZS flights, post-shutdown rows
(RPM gone, airspeed ~15 kt) are labelled DESCENT or APPROACH, so a phase list (e.g.
CLIMB/CRUISE/DESCENT) would still let 5 false events through. `fuel_press_min` (915iS, 916iS)
ships with `min_rpm: 1000`, below the 1,800 rpm idle minimum: 102 events on 53 flights → 0, with
no sub-42 psi stretch of 10 s or more at or above 1,000 rpm in any log.

### 6.8 Limit fixes from the Spec 10 D6 diagnosis (v0.14)

The diagnosis (`reports/spec10_d6_limit_diagnosis_2026-10-03.md`, whole log set, no filters) classified each saturating limit by Spec 10 D6's fingerprints. Every fix below must trace to the OM, Rotax documentation or a physical fact about the sensor — never to clearing Spec 10 acceptance 9's bar, which detects problems and is not a target.

| Limit | Rate | Cause | Fix | Status |
|---|---|---|---|---|
| `fuel_press_min` | 0/50 after §6.6 | 2 (engine-stopped readings) | `min_rpm: 1000` (§6.6) | Done, commit 2632d01 |
| `volts_min` | 23/50 | 2 — 88 % of events are 0.0 V at SHUTDOWN (master/avionics off) | **D14:** `min_rpm: 1000`, as `fuel_press_min`. A phase list won't do, for the §6.6 reason. Acceptance 23 checks that low-voltage events with the engine running still fire. | Decided |
| `fuel_press_max` | 40/50 | 3a — steady +0.9–1.6 psi offset through CLIMB/CRUISE/DESCENT, consistent flight to flight, plausible values | **D15 (v0.14):** no profile change; pilot filter with a note; Spec 10 allowlist entry. **Revised in v0.22 (Spec 10 D21):** the offset lies inside the OM's 46–51 psi band and is reported as a `normal_range` event at `info` (§6.9). The allowlist entry is retired; its mechanic note ("confirm sender calibration vs regulator pressure with a mechanic") moves to the limit's help text. | Revision proposed (Phase 9) |
| `rpm_idle_min` | 25/50 | 3a — 43 events are steady low idle: per-flight ground idle 1,772 ± 16 rpm (1,710–1,790), every event median within 50 rpm of 1,800; plus 2 — one start-up spool-up (KFCM, 1,080 rpm rising to 1,800 over 35 s) | **D16:** the 915 i A OM lists engine speed at idle as a **minimum** of 1,800 rpm (no band, no duration), matching the research paper's OM-916 table, so the limit stays a minimum at 1,800. The `min_rpm: 1000` gate (commit b6fbaba) stays — a running FADEC engine sustaining under 1,000 rpm would be near stall and evident otherwise. New **idle-established condition:** the limit applies only after rpm has reached 1,800 at least once since engine start — the OM's minimum is about the engine at idle, and during spool-up it isn't there yet (a phase exclusion can't do this: most of the spool-up falls in WARMUP, and excluding WARMUP would hide a low warm-up idle). The steady offset is cause 3a: pilot filter, and a Spec 10 allowlist entry ("N117ZS ground idle consistently ~1,770–1,780 rpm, 20–30 rpm below the OM minimum; worth checking the idle throttle-position setting with a Rotax service centre"). The profile note's "Short dips are normal governor variation" (our assumption, not Rotax's) becomes the rationale for `min_duration_s: 30`: it absorbs momentary dips during throttle changes, which the 10 rpm reporting resolution can't resolve reliably. | Decided |
| `rpm_takeoff_max` | 47/50 (Phase 6 definition) | 3a — small overshoot at full-power application (78 % ≤ 20 rpm), brief, on 94 % of flights; propeller-governor lag on this constant-speed installation. The six flights peaking above 5,830 rpm (to 5,890) are each a 1 s power-application transient — the same pattern's tail | **D17:** hard 5,800 rpm ceiling kept; pilot magnitude filter capped at +30 rpm (§6.7); Spec 10 allowlist entry ("prop-governor overshoot on power application; every reading above 5,800 rpm is formally an exceedance of the maximum rpm limit, and whether action is required is for the Maintenance Manual Line to say; a 40–90 rpm power-up overshoot is worth mentioning to whoever maintains the propeller governor"). **No OM transient allowance** exists in the 5,800–5,900 rpm band (the 6,500 rpm / 3 s figure is the overload-clutch slipping case, a maintenance event). **No resolution tolerance:** rpm is logged in 10 rpm steps, so a reading of 5,810 means at least 5,805 rpm — resolution justifies none. Peaks above 5,830 stay visible even with the filter, correctly. | Decided |

D16 and D17 rest on the published 915 i A OM table and the research paper's OM-916 table (secondary), plus Rotax's overload-clutch service bulletin; the 916iS OM itself should be checked when the profile's OM citations are added (Spec 10 §8.2 re-audit). OM text is consulted at the source and never stored in the repo.

### 6.4 Overboost

`overboost` gains `close_call_margin_s: 60`, replacing the hard-coded 240 s in `topics.overboost()`. The overboost limit is a time (300 s maximum continuous block), so:

- Its filter supports magnitude only (absolute or percent, in seconds). No duration condition.
- It is treated as WARNING (it is the same OM 5-minute rule as takeoff RPM).
- With a band `b`, the effective limit is `300 + b` and the close-call threshold is `300 + b − close_call_margin_s`. A pilot whose normal procedure produces 250 s blocks can set +20 s: the effective limit becomes 320 s, the close call starts at 260 s, and 250 s is silent.

**v0.12: single owner of the 5-minute rule, reported as a limit event.** The OM allows takeoff performance (above 5,500 rpm max continuous, up to 5,800 rpm) for at most 5 minutes. Overboost is the one rule that enforces this; `rpm_continuous_max` is retired (§6.7). Overboost keeps its definition — a row is in the regime when `rpm > rpm_threshold` **or** `power_pct > power_pct_threshold` — because the OM limit applies to takeoff power, not RPM alone. On KACV the two conditions agree: the longest block is 61 s by RPM alone, 57 s by power alone and 61 s for either.

- **Blocks use the merge gap.** A block ends only when the engine has stayed out of the regime for at least the profile's `exceedance_merge_gap_s` (30 s, §6.2), measured in time. A takeoff that dips below 5,500 rpm for a few seconds and goes back up stays one block; before v0.12 the dip reset the clock. Merging is the conservative choice for a time limit, and it matches how every other event is built. `overboost_total_s` (rows in the regime) is unchanged; `overboost_max_block_s` and `limit_overboost_block_s` become the longest **merged** block, so the fleet metric and the event always agree.
- **Reported by `limit_exceedances`.** The catalogue entry changes to `report_in_exceedances: true`. A block longer than the effective limit is an ordinary exceedance event (§11.1): `limit_id: "overboost"`, `param: "overboost"`, unit `s`, `limit_type: "MAX"`, `limit_value` 300, `observed_value` the block length, `excess` = block − 300, `start_utc` / `elapsed_s` the block's start, `duration_s` the block length. One event per block past the limit; a flight with two long blocks gets two events under one insight (§10.1).
- **Filter policy in the profile.** The `overboost` section declares `filter_policy: {"magnitude_modes": ["absolute", "percent"], "duration_allowed": false}`, replacing the hard-coded case. A band works as described above.
- **Close call stays with the topic.** A block within `close_call_margin_s` of the effective limit is not an OM exceedance, so `limit_exceedances` never reports it. `overboost_time` keeps its close-call insight (§10.3).

**v0.27: the name a pilot reads comes from the profile.** `overboost` is an internal key and stays the id on every engine. The `overboost` block declares the user-facing wording:

| Field | 912iS | 915iS, 916iS |
|---|---|---|
| `label` | Take-off power time limit | Overboost |
| `description` | Take-off power, above 5,500 rpm or 100 % power, for more than 5 minutes | Above 5,500 rpm or 100 % power for more than 5 minutes |
| `wording.block` | block at take-off power | overboost block |
| `wording.time` | time at take-off power | time over boost |

The catalogue entry's `label` is `<label> (max continuous block)`, its `note` the description, and it carries `wording` for the pages. The exceedance event takes the same label and the description as its note. Every place that names the limit reads it from there: the Flight view's events and insights, the Events page, the Trends limit panel and the `overboost_time` metric (label and change phrasing), the filter editor and list, the filter charts, Journal entries and the CLI. A profile without the fields reads as the 915iS/916iS do. Help topics already said *Time at takeoff power*.

### 6.5 Stratification

New optional per-limit field `stratify_by: "oat_band" | "da_band" | null`, used for the §5 metrics. Defaults follow the research paper §9 convention already used by `BASELINE_METRIC_DEFS`:

| Limits | Default |
|---|---|
| Oil temp, coolant temp, EGT1–4, EGT split | `oat_band` |
| MAP, overboost | `da_band` |
| Everything else (fuel pressure, oil pressure, RPM, volts) | none |

Whether fuel pressure depends on OAT (fuel temperature) is an open question (Q7); the log-set report in §14.2 should show whether any unstratified limit metric clearly varies by band.

**From the log-set report (Phase 2, 53 flights):** `fuel_press_max` peak excess varies with OAT band (eta² 0.18; cold +4.1 psi, mild +3.3 psi), so the 916iS and 915iS profiles set `stratify_by: "oat_band"` on it; its time-above share does not (eta² 0.07). The large density-altitude effects on the `time_above_pct` of `fuel_press_min` and `rpm_continuous_max` (eta² 0.40; `rpm_continuous_max` retired in v0.12, §6.7) follow flight profile (short low-DA flights with more takeoffs and pattern work), not weather, so those stay unstratified. The other stratified limits (temperatures, EGT, MAP, overboost) have too few events on this aircraft to test.

### 6.7 RPM limits (v0.12)

The OM (916iS Chapter 2.1; 915iS the same structure) has two RPM rules that work together: 5,500 rpm is the maximum continuous speed, and up to 5,800 rpm is permitted for at most 5 minutes. Anything between 5,500 and 5,800 rpm is legal for up to 5 minutes; anything above 5,800 rpm is never permitted. The profiles encoded them as two independent limits with the time allowance on the wrong one:

| Limit | Before v0.12 | Effect |
|---|---|---|
| `rpm_continuous_max` | max 5,500, CAUTION, no time limit | Any run above 5,500 rpm was an event, so every takeoff at T.O. power raised a CAUTION (KACV: 67 s, peak 5,810 rpm). |
| `rpm_takeoff_max` | max 5,800, WARNING, `time_limit_s: 300` | A run above 5,800 rpm was reported only if it lasted over 300 s; a short overspeed was never reported. |

Changes:

1. **`rpm_continuous_max` is retired** from all four profiles. Its rule — time above 5,500 rpm — is the overboost rule, which now owns it (§6.4). Its §5 metrics stop being produced; existing filters on it become `FILTER_UNKNOWN_LIMIT` (§11.4) and are listed on the Notes page for removal. Notes attached to its insights stay on their flights as orphaned annotations, visible on the Notes page.
2. **`rpm_takeoff_max` is a plain ceiling.** It loses `time_limit_s`: any reading above 5,800 rpm is an event, of any duration, and stays WARNING.
3. **`time_limit_s` leaves the profile schema.** No limit uses it after change 2. The check in `limits._add_event` and the field in `FlightAnalysis.limits` (§11.1) are removed; a profile that still declares it fails to load, so a stale profile can't silently keep the old meaning.
4. **The ceiling's filter policy.** The G3X logs RPM in 10 rpm steps, and the takeoff setpoint sits at the ceiling, so readings of 5,810–5,820 rpm appear at takeoff and occasionally in cruise (KACV: 2 samples, 5,810 at takeoff and 5,820 in cruise). Where takeoff RPM settles depends on the individual aircraft (prop and governing), so this is a per-aircraft tolerance, handled by a filter:

```json
"filter_policy": {
  "magnitude_modes": ["absolute"],
  "duration_allowed": false,
  "max_band_abs": 30
}
```

A pilot sets, for example, absolute +20 rpm with a note ("takeoff-setpoint jitter"). The cap allows three display steps and makes any reading of 5,840 rpm or more unfilterable. Absolute only, because percent is meaningless at this scale and z would bypass the cap (§7.3). No duration condition, because a tolerated short duration would hide a short overspeed of any size. The 30 rpm value comes from the G3X display step, not from the engine, so it is the same in every profile; it is confirmed on the full log set before release (§14, item 18).

The filter on the ceiling and the 5-minute rule on overboost are independent: a 6-minute takeoff at 5,810 rpm is suppressed on the ceiling by a +20 filter but still reported by overboost.

5. **All four profiles.** 916iS and 915iS (both VERIFIED) and 912iS and 914iS (PLACEHOLDER) get changes 1–4. The 912iS and 914iS values keep their `PLACEHOLDER` markers; only the structure changes, so verifying them against their OMs later means editing numbers.
6. **Profile corrections made in the same change.** The `overboost` note in the 916iS and 915iS profiles reads "at or above 5,800 rpm / 100% power"; it becomes "above 5,500 rpm or 100 % power for more than 5 minutes", matching `rpm_threshold`. The 912iS profile declares `turbocharged: true`; the 912iS is normally aspirated, so it becomes `false`. The 5-minute rule still applies to the 912iS, so its `overboost` section stays (the name is a misnomer on a non-turbo engine; renaming is out of scope, Q9).

### 6.9 Normal range and outer bound (v0.22)

Where the OM prints two figures for one parameter, the profile holds both. The limit's `min_val` / `max_val` is the **normal bound**; an optional **outer bound** is the OM's second, wider figure on the same side. EIS never invents an outer bound.

What the OM gives (Chapter 2.1 of each manual; figures only):

| Engine | Parameter | Normal bound | Outer bound | What the OM says about the outer figure |
|---|---|---|---|---|
| 916iS, 915iS | Fuel pressure max | 46 psi (3.2 bar) | 51 psi (3.5 bar) | Acceptable for max. 3 s, only after a power setting change |
| 916iS, 915iS | Fuel pressure min | 42 psi (2.9 bar) | 36 psi (2.5 bar) | Same |
| 912iS | Fuel pressure max | 46.41 psi (3.2 bar) | 51 psi (3.5 bar) | Same |
| 912iS | Fuel pressure min | 40.61 psi (2.8 bar) | 36 psi (2.5 bar) | Same |
| 916iS, 915iS | Oil pressure max | 72.5 psi (5.0 bar) | 101.5 psi (7.0 bar) | At cold start and warming up |
| 912iS | Oil pressure max | 73 psi (5.0 bar) | 102 psi (7 bar) | For a short period at cold start |

**Stated plainly.** For oil pressure the two levels are what the OM says. For fuel pressure, classing a *sustained* reading between 46 and 51 psi as `info` is this project's reading: the OM's 51 psi is a three-second allowance, not a standing limit. The event text therefore always carries the OM's own qualifier (6.9.5), and the reading stays measured and monitored (§8.1). This revises Spec 10 D15 (§6.8).

**6.9.1 Profile fields.** Optional, on a limit entry (names are proposals; the behaviour is the spec):

```json
{ "id": "fuel_press_max", "max_val": 46.0, "outer_val": 51.0, "band_allowance_s": 3,
  "outer_note": "OM: acceptable for max. 3 s after a power setting change", "severity": "CAUTION" }
```

- `outer_val`: the outer bound. It must lie beyond the normal bound on the limit's side; a profile where it does not fails to load.
- `band_allowance_s`: a continuous excursion into the band lasting this long or less raises nothing. Set only where the OM gives a duration.
- `outer_note`: what the OM says about the outer figure, in one line, shown with every `normal_range` event.
- `severity` keeps its meaning and applies to `limit`-level events. `normal_range` events are always `info`.

`band_allowance_s` is not the retired `time_limit_s` (§6.7), which suppressed events *beyond* a limit. A profile declaring `time_limit_s` still fails to load.

**6.9.2 Event formation.** For a limit with an outer bound, two event series are formed under the one `limit_id`:

- **Band events** (level `normal_range`): from rows beyond the normal bound. A continuous excursion of `band_allowance_s` or less is dropped **before** merging and takes no part in merging (§6.2). The rest merge with the usual gap.
- **Outer events** (level `limit`): from rows beyond the outer bound, merged with the usual gap. `band_allowance_s` never applies to them.

A band event that contains an outer event says so in its text; the outer event is reported on its own at the limit's severity. The limit's existing gates (`phases`, `min_rpm`, `min_duration_s`, the idle-established condition) apply to both series (Q13). A limit with no outer bound behaves exactly as before, and all its events are level `limit`.

**6.9.3 Power change is not detected.** The OM ties the fuel-pressure allowance to a power setting change. EIS applies the 3 s allowance to any short excursion in the band (decided 2026-11-28). Phase 9 reports how many short excursions on the log set do not follow a power change; if the number is not small, this is reopened.

**6.9.4 `min_duration_by_phase` leaves `fuel_press_max`.** Its values (CLIMB 10 s, CRUISE 30 s, DESCENT 10 s, other phases unchecked) were neither OM nor physics. Taxi, takeoff and landing are checked again. The field stays in the schema for any other limit that uses it.

**6.9.5 Event text.** Built from profile values, never hard-coded (Spec 01 §8.8). A `normal_range` event reads, for example: *"Fuel pressure 47.6 psi for 12 min — above the 46 psi normal maximum, below 51 psi. OM: acceptable for max. 3 s after a power setting change."* The word "exceedance", and "normal" as a verdict, are not used for a `normal_range` event.

**6.9.6 Profile changes (916iS, 915iS, 912iS).**

| Limit | Change |
|---|---|
| `fuel_press_max` | Outer bound 51 psi; `band_allowance_s: 3`; `min_duration_by_phase` removed. Normal bound unchanged (46; 46.41 on the 912iS). CAUTION. **`min_rpm: 1000` added (v0.23, owner):** with the engine stopped the fuel pump alone holds the rail at 46–51 psi, which put 4 band events in PRE_START. |
| `fuel_press_min` | Outer bound 36 psi; `band_allowance_s: 3`. Normal bound unchanged (42; 40.61 on the 912iS). WARNING. `min_rpm: 1000` and `min_duration_s: 10` kept (Q13). |
| `oil_press_max` | Outer bound 101.5 psi (102 on the 912iS); no `band_allowance_s` (the OM gives no duration). Normal bound unchanged (72.5; 73). CAUTION. |
| `oil_press_cold_max` | **Retired.** Its figure is now `oil_press_max`'s outer bound. Handled as §6.7 handled `rpm_continuous_max`: its metrics stop, an existing filter on it becomes `FILTER_UNKNOWN_LIMIT`, notes stay on their flights. |
| `oil_press_min_low_rpm` | **Added to 916iS and 915iS** at 11.6 psi (0.8 bar, the OM's minimum below 3,500 rpm), with the 912iS entry's structure (WARNING, not filterable, `min_rpm: 1000`). No outer bound. **`min_duration_s: 10` (v0.23, owner),** not the 912iS's 5: at start, with rpm ≥ 1,000, oil pressure reads below 11.6 psi for 1–5 s on 65 of the 126 logs while it builds, sometimes past ENGINE_START; at 5 s two of them (5 s each) raise a WARNING. This project's choice, not an OM figure. |
| `volts_min`, `volts_max` (916iS only) | **Wording only.** The notes gain "Not an OM limit — 12 V airframe bus heuristic", as the 915iS and 912iS notes already say (Q15). |

Each changed limit's `note` is trimmed so it does not repeat the `outer_note`.

Not changed: `oil_temp_optimal_low` stays `report_in_exceedances: false` and is reported by the oil temperature topic. Every flight passes through that band while warming up, so an `info` event there would appear on every flight.

## 7. Filter semantics

### 7.1 Magnitude condition

| Mode | Stored value | Tolerated when |
|---|---|---|
| `absolute` | `value` in engine units | `excess ≤ value` |
| `percent` | `value` in % | `excess ≤ |limit| × value / 100` (computed in engine units) |
| `z` | `value` (z) | `(excess − ref.mean) / ref.std ≤ value`, where `ref` is the filter's frozen baseline of `peak_excess` |

For percent and z, the UI always shows the resolved band in display units next to the setting ("3% → up to 47.4 psi"). Percent is computed in engine units, so switching the display between imperial and metric doesn't change what is filtered.

**z reference.** The frozen baseline of `limit_<id>_peak_excess` over the filter's reference flights (§8.1), choosing the comparison set by the same rule `baseline_deviation` uses (Spec 01 §8.4, R8): the event's flight band if the limit is stratified and the reference has at least `n_min` flights with events in that band, otherwise the unstratified frozen baseline. `n_min` is the same value used by `baseline_deviation` (10). Below it, the z mode is not offered, and an existing z filter becomes invalid (§11.4). A `std` floor (§13) prevents a near-constant reference from making every event a breach.

### 7.2 Duration condition

`max_event_s`: an event is tolerated if its (merged) duration is at most this. Measured per event, after merging. When the limit's policy declares `max_duration_s`, `max_event_s ≤ max_duration_s`. Not available when the policy sets `duration_allowed: false` (§6.3).

### 7.3 Validation

The engine validates filters, not only the UI:

- the target exists: a `limit_id` in the workspace's engine profile with a filterable limit, or a `cas_id` the engine classifies (Spec 01 §8.6); a CAS target carries no magnitude condition.
- The mode is in the limit's `magnitude_modes`, and a duration condition is present only if `duration_allowed`; band and duration are within caps.
- `phases` (v0.20): present only on a limit target whose policy has `phases_allowed`; every entry is a phase the detector emits, other than UNKNOWN; no duplicates.
- At least one condition is present: `magnitude`, `duration` or `phases`.
- A note is present for WARNING limits.
- A z reference has `n ≥ n_min`.

An invalid filter is ignored (the limit reports as unfiltered) and produces a diagnostic (§11.4). Filters are per workspace and the workspace's engine model is fixed by construction (Spec 02 §5.6), so a filter can't silently apply to the wrong engine.

### 7.4 Scope in time

Filters apply retroactively to every flight in the workspace. A flight's insights always reflect the current filters, not the filters that existed when it was first analysed.

### 7.5 Phase condition (v0.20)

`phases`: a list of flight phases, by the names the phase detector emits (Spec 01 §8.3), other than UNKNOWN. An event is **tolerated by phase** if every row of the event lies in a listed phase. An event that touches any phase not listed — including UNKNOWN — is not tolerated by phase, and is judged by the filter's other conditions, if any.

- **Whole-event rule.** "Wholly within" is deliberately conservative. An idle dip running from LANDING_ROLL into TAXI is tolerated when both are excluded; one reaching back into APPROACH is not, when APPROACH isn't excluded. When in doubt, the event stays visible.
- **One more intention, same rule.** Magnitude (§7.1), duration (§7.2) and phase are independent; an event is suppressed if any condition present tolerates it (§4). A filter may carry a phase condition alone. Examples: "ignore `rpm_idle_min` in TAXI and LANDING_ROLL" is phase-only; "tolerate `fuel_press_max` up to +2 psi, and ignore it in WARMUP" combines magnitude and phase.
- **Limits only.** A phase condition is available on limit targets whose policy has `phases_allowed` (§6.3). CAS targets don't carry one: whether a CAS event happened on the ground or in flight is the classifier's job (Spec 01 §8.6), and a mislabelled phase could hide an in-flight ENGINE ECU event (Q12).
- **Per limit.** A phase condition applies to its filter's one limit. There is no workspace-wide phase exclusion: excluding TAXI for every limit would also hide an oil-pressure loss or an overheat while taxiing.
- **After the engine profile.** The profile's own phase rules and gates (`phases`, `min_duration_by_phase`, `min_rpm` §6.6, the idle-established condition §6.8) are fixed rules from the OM or physics, applied for everyone before events are formed. A phase filter is the pilot's choice, applied afterwards to the events that remain. It is never the fix for a rule defect; those belong in the profile (Spec 10 D6, causes 1 and 2).
- **Where an event's phases come from (v0.21).** They are derived when insights are evaluated, from the phase segments every stored flight analysis already carries, so existing analyses need no new data. A row that no segment covers counts as UNKNOWN. An event's phases are taken over its whole time span, including rows the profile's own rules dropped inside it (§6.2): a phase those rows were in still counts, which errs toward keeping the event visible.
- **Phase labels can be wrong**, for example post-shutdown rows labelled DESCENT (§6.6). A phase filter inherits that. Two safeguards: the editor previews, across the whole workspace, exactly which events the condition would suppress and in which phases (§12.1); and excluded-phase events stay monitored (§8.1). Because filters apply retroactively (§7.4), a change in phase detection in a new engine version re-applies the condition to every flight, and the change monitor shows any resulting shift.

### 7.6 Limits with an outer bound (v0.22)

A filter on a limit with an outer bound (§6.9) applies to that limit's events at both levels. The band is measured from the normal bound, as before, so a filter can suppress a `normal_range` event or a `limit`-level one. Existing `filters.json` records keep their meaning; there is no migration.

## 8. Change monitor

Every valid filter is monitored. Computation is stateless and reads the per-limit metrics from the `FleetAnalysis` (§11.2).

### 8.1 Reference and monitored flights

- **Reference flights:** the `reference_n` most recent **included** flights (by flight date) when the filter was created or last re-baselined. Only the flight IDs are stored. If fewer than `reference_min_n` exist, the reference extends forward over the next included flights until it reaches `reference_min_n`; status is **Collecting** until then.
- **Frozen baseline:** the §5 metrics' points from `FleetAnalysis` restricted to the reference flight IDs, run through `baseline` / `baseline_stratified`. Because `FleetAnalysis` points already omit excluded flights, a reference flight the pilot later excludes drops out automatically.
- **Monitored flights:** included flights dated after the last reference flight. A log imported later but dated earlier appears on the chart and is not used for drift.
- **Excluded-phase events are monitored like any others (v0.20).** The per-limit metrics the monitor reads (`peak_excess`, `time_above_pct`, share of flights with events) are computed over **all** of the limit's events, including those suppressed by phase. If idle dips in an excluded TAXI get deeper, longer or more frequent, the filter goes **Drifting**. A phase-suppressed event is never a **Breach**, since a breach is an event no condition tolerates.
- **`normal_range` events are monitored like any others (v0.22).** They feed `peak_excess` and `time_above_pct`, filtered or not. Removing `min_duration_by_phase` from `fuel_press_max` (§6.9.4) changes its metrics on every flight; because frozen baselines are recomputed from the re-analysed flights (§4), this must not by itself make a filter Drifting (acceptance 35).
- **Editing the band, duration or excluded phases** resets the reference to the current most recent flights and adds a history entry (§9).
- **Timing matches baselines.** Like `evaluate_insights`, the monitor uses the exclusion list and `baseline_config` carried in the `FleetAnalysis` provenance. Toggling an exclusion takes effect on the next "Rebuild baselines", consistent with Spec 03 §5.5.

### 8.2 Statuses

Evaluated in priority order; the first match wins.

| Status | Condition |
|---|---|
| **Breached** | At least one breach (magnitude or duration) on a monitored flight since the filter was last reviewed. |
| **Drifting** | On each of the 2 most recent monitored flights, `peak_excess` or `time_above_pct` sits more than *z* above the frozen baseline mean (worsening direction only), where *z* = `resolve_outlier_z_threshold(metric_id)`. Stratified limits choose the comparison set by the Spec 01 R8 rule: the flight's own band where the band has `n_min` reference points, else the unstratified frozen baseline. **Or**: over the last `frequency_window` monitored flights, the share with events exceeds the reference share by at least `frequency_delta`. |
| **Review due** | Engine hours since creation or last review exceed the limit's `review_interval_h`. |
| **Quiet** | No events on the last `quiet_window` monitored flights. Informational: the filter may no longer be needed. |
| **Collecting** | Reference not yet at `reference_min_n`. |
| **Stable** | None of the above. |

Using the metric's own `outlier_z_threshold` keeps Spec 01's "one threshold, two consumers" principle: the same number marks a point as an outlier on the chart and decides drift. Adjusting it in the rule playground changes both. The 2-flight persistence reuses the Spec 08 `cylinder_rank` pattern.

**`frequency_delta` is shared with Spec 12 §5.8, its window is not.** Trends' own event frequency reuses this exact constant (`filters.FREQUENCY_DELTA`, 0.30) and the §5 "has an event" rule, so Notes' Drifting status and Trends' frequency signal can't quietly disagree about what counts as a 30% rise — but each computes its own recent/reference split: this spec's fixed `frequency_window` (10 monitored flights) for Notes, Spec 12's hours-and-flight-count-gated recent window for Trends. The two pages ask the question over different spans on purpose (a filter's own review cadence vs. Trends' general change window), not by oversight.

**Mark reviewed** records the time and engine hours. It clears Breached and Review due. It does not clear Drifting, which clears only when the condition stops holding or the pilot re-baselines.

## 9. Storage — `filters.json`

New workspace file, next to `annotations.json` (Spec 02 §6):

```ts
interface LimitFilterStore {
  version: "1";
  filters: LimitFilter[];
}

interface LimitFilter {
  id: string;                          // stable, e.g. uuid
  target: { kind: "limit"; limit_id: string }      // §6.1
        | { kind: "cas"; cas_id: string };         // v0.18; magnitude not allowed
  magnitude?: {
    mode: "absolute" | "percent" | "z";
    value: number;                     // engine units / % / z
  };
  duration?: { max_event_s: number };
  phases?: string[];                   // v0.20, §7.5: excluded flight phases, detector names, not UNKNOWN; limit targets only
  note: string;                        // required for WARNING limits
  created_from?: { flight_id: string; insight_id: string };
  reference: { flight_ids: string[]; set_at: string };   // frozen membership only; stats are recomputed
  created_at: string;
  updated_at?: string;
  reviewed_at?: string;
  reviewed_engine_hours?: number;
  history: {
    at: string;
    action: "created" | "edited" | "rebaselined" | "reviewed";
    before?: Partial<LimitFilter>;
    after?: Partial<LimitFilter>;
  }[];
}
```

At least one of `magnitude`, `duration` or `phases` must be present. Editing `phases` is an edit: it resets the reference and adds a history entry, as for band and duration (§8.1). Copying between workspaces copies `phases` unchanged. A `filters.json` written before v0.20 has no `phases` and loads unchanged. Removing a filter deletes the record; history is not kept after removal.

**Copying between workspaces:** a "Copy filters from…" action on the Notes page copies filters from another workspace **with the same engine model**. Copies get new IDs and a fresh reference from the target workspace's flights. If the target has too few flights for a z filter, the copy is flagged invalid. Nothing is copied automatically.

## 10. Insights

### 10.1 One insight per target per flight

`limit_exceedances` changes from one insight per event to one insight per limit per flight — and, from v0.18, one per CAS target per flight (Spec 10 §4.1: it owns every event, limit or CAS). This applies whether or not a filter exists. Each insight carries its events; the UI expands to them. A CAS insight's text names the class and, when set, `not_lane_check_reason` ("ENGINE ECU during TAXI, 7 s, 2,550 rpm — below the lane-check band"). Severity for CAS events is the display label from `insight_rules.json` (`watch` default); no policy branches on it.

| Situation | Insights for that limit on the flight |
|---|---|
| No filter | One insight at the rule's severity: event count, worst peak, total time above. |
| Filter, all events suppressed | One `filtered` insight: `info` for CAUTION limits, `watch` for WARNING limits. "N events within your filter." |
| Filter, some events breach | One breach insight at the rule's severity ("beyond your filter"), listing only the breaching events. Plus one `filtered` insight for the suppressed rest, if any. |

**Per level (v0.22).** For a limit with an outer bound (§6.9) the rule is one insight per limit **per level** per flight, so it can raise two on one flight: one at `info` for its `normal_range` events (kind `normal_range`: event count, worst peak, total time in the band, both figures and the `outer_note`) and one at the rule's severity for its `limit`-level events. With a filter, suppressed events of both levels are counted in the one `filtered` insight, and a breach is reported at its own level's severity. `kind` gains `normal_range`.

Insight IDs become `content_hash({flight_id, topic_id, limit_id, kind})`, where `kind` is `exceedance | filtered | breach`. That makes them stable across wording changes, which also fixes the note-orphaning edge noted in `evaluate_insights` for this topic.

Because `kind` is part of the id, adding a filter (or a flight gaining its first breach) changes which id a limit's insight has. A note keyed to one kind of a limit's insight is therefore also shown on that limit's first insight when its own kind has none, rather than disappearing from view (Phase 3).

### 10.2 Topic threshold insights follow the limit

`threshold` triggers in `insight_rules.json` stop carrying a number and reference a profile limit:

```json
{ "type": "threshold", "limit_ref": "oil_temp_max", "severity": "limit" }
```

Applies to `oil_temp_peak` (`oil_temp_max`) and `coolant_temp_peak` (`coolant_temp_max`); until v0.12 also `overboost_time` (`overboost`), which no longer has a threshold trigger (§10.3). A topic threshold insight fires only if the flight has at least one **unsuppressed** event for that limit. Filters therefore work on topics automatically, including duration filters, and the two places can't disagree.

Spec 10 §4.1 goes further: a topic that references a limit shows its `limit_exceedances` insight (analysis line, link, mirrored badge) instead of emitting its own. v0.12 applied that to overboost (§10.3); **v0.13 applies it to the oil and coolant topics** (Phase 7):

- `oil_temp_peak` and `coolant_temp_peak` **remove** their `threshold` triggers. Their `baseline_deviation` triggers stay.
- Every topic that references a limit declares it at rule level, not as a trigger:

```json
"oil_temp_peak": {
  "enabled": true,
  "limit_refs": ["oil_temp_max"],
  "triggers": [ { "type": "baseline_deviation", "n_min": 10, "severity": "watch" } ]
}
```

  Likewise `coolant_temp_peak` → `["coolant_temp_max"]` and `overboost_time` → `["overboost"]`. `limit_refs` never emits an insight. It tells the engine which `limit_exceedances` insight to reference in the topic's analysis line ("Exceeded OM limit … — see Operators Manual limits"), and tells the UI which badge to mirror on the topic's card (Spec 03 §5.2). Because the referenced insight is the one `limit_exceedances` produces, filters apply to it exactly once and the badge always matches it — a limit whose events are all within the pilot's filter mirrors as `suppressed`, a breach as `breach` (the contract's mirror outcomes).
- A `limit_refs` entry that doesn't resolve is a rules-load error, as for `limit_ref` (Phase 1 notes). `insight_rules.json` version goes to the next number at implementation; an older workspace's `rules/active.json` is upgraded by moving each topic's `threshold` + `limit_ref` trigger into `limit_refs` (the same pattern as `workspace.upgrade_limit_refs`).
- The `threshold` trigger with `limit_ref` stays valid in the schema for future topics, but none of the current rules uses it.

The topics' `baseline_deviation` triggers are unaffected: a filter never suppresses them (§2, "They work together").

This is a behaviour change even without filters: a peak above 248°F that the profile's own phase or minimum-duration rules exclude no longer fires the topic threshold insight. `insight_rules.json` version goes to 1.3. A `limit_ref` that doesn't resolve is a rules-load error.

### 10.3 Overboost

~~The overboost topic applies the filter band to `ob_max` and shifts the close call with it (§6.4). A filtered overboost produces the `filtered` insight at `watch`; the close call follows the effective limit.~~ Superseded in v0.12.

Overboost events are `limit_exceedances` events (§6.4). The filter band applies there like any other limit's: one insight per flight for `overboost`, with `filtered` (at `watch`, since overboost is WARNING) and breach insights per §10.1. `overboost_time` removes its threshold trigger and declares `"limit_refs": ["overboost"]` (§10.2, v0.13); its card mirrors the `limit_exceedances` insight for `overboost` as Spec 10 §4.1 describes. It keeps its close-call insight, computed against the effective limit (`300 + b − close_call_margin_s`), so the close call still moves with the band. Across the log set, every flight has at most one insight that reports an overboost block past the limit (§14, item 19).

### 10.4 Where the change monitor surfaces

- **Notes page:** the home for filter health (§12.2).
- **Nav badge on Notes:** count of filters that are Breached or Drifting.
- **Flight view:** breach insights only (§10.1). Drift is a fleet-level fact and is **not** repeated as a per-flight insight.
- **Flights view (landing):** one-line banner when any filter is Breached or Drifting, linking to Notes. This replaces the old `fleet_insights.txt` line; the web UI has no separate fleet-summary view.

## 11. Engine contract changes (Spec 01)

### 11.1 Exceedances and flight metrics

`FlightAnalysis.exceedances[]` gains:

- `limit_id: string`
- `event_id: string` — `limit_id` + start UTC; stable reference for annotations and drill-down
- `excess: number`
- merged durations (§6.2)
- v0.12: overboost blocks past the limit, in the same shape (§6.4)
- v0.22: `level: "normal_range" | "limit"` (§6.9)

`FlightAnalysis.metrics` gains the §5 columns. `analysis_key` changes, because event detection and metrics change.

`FlightAnalysis.limits` (added in Phase 1): the engine profile's limit catalogue this flight was checked against, one entry per limit side: `{id, param, label, unit, limit_type, limit_value, severity, report_in_exceedances, stratify_by, filter_policy?, close_call_margin_s?}` (`time_limit_s` removed in v0.12, §6.7). It lets `evaluate_insights` resolve a `limit_ref` and a filter's limit without taking the engine profile as a new argument, and it is covered by `analysis_key` through the profile hash. Empty for analyses written before engine 0.17; those fall back to the legacy numeric thresholds until re-analysed.

v0.22: a catalogue entry for a limit with an outer bound also carries `outer_value`, `band_allowance_s?` and `outer_note`. `analysis_key` changes with Phase 9 (event detection and metrics change), so every flight is re-analysed on the engine bump. The MCP tools return what the pages show: events carry `level`, and `profile_get` returns both bounds (Spec 16 §4.2).

### 11.2 Operations

| Operation | Change |
|---|---|
| `update_fleet` | Baselines the §5 metrics like every other metric, from the generated `BASELINE_METRIC_DEFS`. No new arguments. |
| `evaluate_insights(fa, fleet, rules, annotations?, filters?)` | New `filters` argument (the workspace's `LimitFilter[]`). Applies §7 and §10. z-mode filters read their frozen baseline from `fleet`. `InsightSet` gains `filters_hash`; the host's insight cache key includes it. `analysis_key` and `fleet_key` do not depend on filters. |
| `evaluate_filter_health(flight_analyses, fleet, filters, engine_config)` | **New.** Returns `FilterHealth[]` (§11.3). Frozen and live baselines come from `fleet`; breach detection reads the flights' events. |
| `propose_limit_filter(flight_analyses, fleet, limit_id, engine_config)` | **New.** Returns a pre-filled draft: the limit, its policy (allowed modes, caps, note requirement), the live baseline of this limit's `peak_excess` and `time_above_pct`, a suggested absolute band (the live baseline's max excess, rounded up), the proposed reference flight IDs, whether z is available, and an `advisory` (`advisable`, `flights_exceeded`, `flights_considered`, `message`): a limit exceeded on fewer than 5 of the reference flights (for overboost, blocks past the limit) can still be filtered, but the editor shows the message saying it is not advisable and why. |
| `preview_limit_filter(flight_analyses, fleet, rules, filters, draft)` | **New.** Re-runs `evaluate_insights` over every included flight with and without the draft and returns the per-flight diff: events newly suppressed, breaches, topic insights removed. Same diff shape as the rule playground (Spec 03 §5.5). |
| `validate_limit_filter(filter, engine_config, fleet?)` | **New.** Returns diagnostics; used by the host before saving and internally by the operations above. `fleet` is needed only to check a z reference's `n`. |
| `list_rule_occurrences(flight_analyses, filters, engine_config, rule?)` | **New (v0.24, proposed; the name is a proposal).** Read-only, from stored analyses: nothing is re-analysed and `analysis_key` does not change. Per rule: its identity, level and severity (for a CAS target, its CAS class), both bounds and the `outer_note` where they exist, the filter band edge where a filter is in force, the occurrence count and the count of flights with one. Per occurrence: flight, `event_id`, start and end within the flight, local start time, Tach time at its start, phase(s), duration, peak value and excess (limits), classification and `not_lane_check_reason` (CAS), `suppressed` and its reason. Available on both hosts and through the MCP server with the same result (Spec 16 §4.2). |

### 11.3 Types

```ts
interface Insight {
  // …existing fields
  limit_id?: string;
  filter?: { filter_id: string; outcome: "suppressed" | "breach" };
  events?: {
    event_id: string;
    elapsed_s: number; duration_s: number;
    observed_value: number; excess: number;
    suppressed_by: "magnitude" | "duration" | "phase" | null;   // "phase" v0.20; precedence phase > magnitude > duration (v0.21)
    phases: string[];                      // v0.20: the phases the event's rows lie in, in order
    level: "normal_range" | "limit";      // v0.22 (§6.9); "limit" for every event on a limit without an outer bound
  }[];
}

interface FilterHealth {
  filter_id: string; limit_id: string;
  valid: boolean;
  status: "breached" | "drifting" | "review_due" | "quiet" | "collecting" | "stable";
  reasons: string[];                       // e.g. "time above limit rose on the last 2 flights"
  resolved_band?: { value: number; unit: string };
  frozen_baseline: {                       // same Baseline shape as FleetMetric.baseline / by_band
    peak_excess: Baseline & { by_band?: Record<string, Baseline> };
    time_above_pct?: Baseline & { by_band?: Record<string, Baseline> };
    share_with_events: number;
  };
  series: { flight_id: string; date: string; engine_hours: number; band?: string;
            in_reference: boolean; peak_excess?: number; time_above_pct?: number;
            events: number; suppressed: number; breaches: number;
            suppressed_by_phase: number;          // v0.20
            peak_value?: number;                  // v0.25: limit ± peak_excess, the reading itself
            time_above_s?: number }[];            // v0.25: the seconds behind time_above_pct
  last_breach?: { flight_id: string; event_id: string };
  hours_since_review: number;
  diagnostics: Diagnostic[];
}
```

When several conditions tolerate one event, `suppressed_by` names one of them in this order: `phase`, then `magnitude`, then `duration` (v0.21; v0.20 had duration before magnitude). Phase comes first because it is the plainest reason to show; magnitude before duration is the order used before v0.20, so a flight without a phase filter keeps its labels.

### 11.4 Diagnostics

| Code | Level | When |
|---|---|---|
| `FILTER_UNKNOWN_LIMIT` | warn | `limit_id` not in the engine profile |
| `FILTER_UNKNOWN_CAS` | warn | `cas_id` not a classified CAS alert (v0.18) |
| `FILTER_CAS_MAGNITUDE` | warn | magnitude condition on a CAS target; ignored (v0.18) |
| `FILTER_NOT_ALLOWED` | warn | Limit not filterable, mode not allowed, cap exceeded, or (v0.20) `phases` on a limit without `phases_allowed` or on a CAS target |
| `FILTER_PHASE_INVALID` | warn | `phases` lists UNKNOWN, a name the detector doesn't emit, or a duplicate (v0.20) |
| `FILTER_NOTE_REQUIRED` | warn | WARNING limit filter without a note |
| `FILTER_REFERENCE_LOW_N` | warn | z reference below `n_min`, including after exclusions removed reference flights |
| `FILTER_MULTIPLE_FOR_LIMIT` | warn | More than one filter for the same limit; all but the newest ignored |

### 11.5 Host / server

`server.py` gains ops mirroring annotations: `list_filters`, `propose_filter`, `preview_filter`, `save_filter` (validates first), `delete_filter`, `review_filter`, `rebaseline_filter`, `filter_health`, `copy_filters`. `workspace.py` gains load/save for `filters.json`. Saving or deleting a filter invalidates cached insight sets for the workspace, not flight or fleet analyses.

## 12. UI (Spec 03)

### 12.1 Flight view — Events section (v0.19)

- Events render in the Flight view's **Events** section (Spec 03 §5.2), one chronological table for every event on the flight, `source: limit` and `source: cas` alike. Each row: time, phase, target (limit label with OM value, or alert name), duration, excess (limits), reason (CAS), severity label; click-to-zoom evidence as before.
- Events suppressed by a filter collapse to **one line per target** — *"17 FUEL PRESS events within your filter: up to +2.5 psi"* — expandable to the rows. A breach is an ordinary row marked *beyond your filter*, with the band.
- Every row has **Filter this limit…** / **Filter this alert…** next to **Add a note**. It opens the filter editor, pre-filled from `propose_limit_filter` (limit and OM value, this flight's peak, the aircraft's typical and worst excess, suggested band; for a CAS target, this event's duration). Magnitude, duration and (v0.20) phase are separate toggles; only allowed modes are shown; caps enforced; note required where applicable. With an existing filter the action reads **Edit filter…**.
- **Phase chips (v0.20).** Shown only when the limit's policy has `phases_allowed`. One chip per detector phase except UNKNOWN, in the order a flight runs: PRE_START, ENGINE_START, WARMUP, TAXI, TAKEOFF_ROLL, CLIMB, CRUISE, DESCENT, APPROACH, LANDING_ROLL, SHUTDOWN. Ticking a chip excludes that phase. Opened from an event, the event's phases are pre-selected only on request ("exclude this event's phases"), never by default.
- **Preview before saving** shows the `preview_limit_filter` result: "This would hide 412 events on 38 flights; 2 flights would still show a breach," with the affected flights. For a phase condition (v0.20) it also lists how many events and flights it would suppress, broken down by phase, and how many events of this limit would stay visible, with their phases, so the pilot sees what stays visible as well as what goes quiet.
- A phase-suppressed event's row reads *suppressed (phase: TAXI)*, with its phases (v0.20).
- **Level (v0.22).** A `normal_range` event's row carries the `info` token and the §6.9.5 text, in time order with the other events. The limit's help text states both figures and the `outer_note` (and, for `fuel_press_max`, the mechanic note from §6.8). The filter editor and its preview show each event's level. The Investigations guide (`investigations/guide.md`) says a `normal_range` event is described with both figures and never written up as an exceedance.
- **All occurrences (v0.24).** An event row's actions gain *All occurrences →*, which opens the Events page at that rule's card (§12.5.9).
- **Topic cards mirror the events (v0.13, unchanged).** A topic whose rule lists the limit in `limit_refs` (§10.2) shows the event's badge and links to the row; it never shows a separate limit insight. The `limit_exceedances` card itself carries only its analysis sentence and badges (Spec 03 §5.2).

### 12.2 Notes page

A new **Limit filters** section above the existing notes list, with a short link to the §2 explanation ("How filters differ from baselines"). One card per filter:

- Status badge (§8.2) and the reasons.
- Limit, OM value, resolved band and duration, excluded phases ("Excluded phases: TAXI, LANDING_ROLL", v0.20), and the note.
- Two small charts over flights: `peak_excess` and `time_above_pct`, with the reference flights shaded and the band drawn on the peak chart. Breaching flights marked. The peak chart also reads as the reading itself: a right-hand axis gives the value at each tick (the limit plus the excess, below it for a MIN limit — 20 rpm under an 1800 rpm minimum is 1780 rpm), and a point's tooltip gives both, *20 rpm past the limit · reading 1780 rpm (min 1800 rpm)*. A point on the time chart gives the share and the time, *2.2% of engine time · 32 s* (v0.25). A per-flight count of phase-suppressed events (v0.20). For stratified limits, points are coloured by band, matching the Trends view's stratified style.
- Last breach (links to the flight), hours since review.
- Actions: **Edit**, **Re-baseline**, **Mark reviewed**, **Remove**, and a collapsible history.
- Section-level action: **Copy filters from…** (§9).

The Flight view editor saves into the same store, and the new filter appears here.

### 12.3 Nav and Flights view

The Notes nav item shows a badge with the number of filters that are Breached or Drifting. The Flights view shows the one-line banner from §10.4.

**Events (v0.24)** is the second nav item (Spec 03 §4). It carries no badge: the change monitor's notices stay where §10.4 puts them.

### 12.4 Baselines & models

No new controls. The per-limit metrics' `outlier_z_threshold` overrides appear in the rule playground's per-metric list like any other metric, so the pilot has one place to tune how sensitive drift detection is.

### 12.5 Events page (v0.24)

**12.5.1 Place.** A top-level destination, **Events**, between Flights and Trends (Spec 03 §4, §5.11). It reads stored results only.

**12.5.2 What is listed.** One card per rule that has at least one occurrence on the workspace's analysed flights. A rule with none is not listed, and the page does not name it. Flights excluded from baselines still contribute their occurrences: an exclusion is a decision about references, not about what happened (Q20).

**12.5.3 Order.** Groups by severity, most severe first: WARNING, then CAUTION, then `info`. A `limit`-level rule sits in the group of its limit's severity; a `normal_range` rule is `info`. A CAS alert sits in the group of its **CAS class** as the engine's alert table gives it (Q18): `ENGINE ECU` is WARNING. An alert classed ADVISORY, should one ever be classified, follows CAUTION. Within a group, by rule frequency, highest first; ties by the most recent occurrence. Each group has a heading with its count of rules. The order does not change when suppressed occurrences are hidden.

**12.5.4 A limit rule's card.**

- **Header:** the limit's name, the level token used in the Flight view, and the counts in words: *"212 occurrences on 58 of 63 flights · last 2026-11-17"*.
- **Chart:** one point per occurrence. **x** is Tach time at the occurrence's start, the engine-hours axis Trends uses (Q17); **y** is the occurrence's peak value in the channel's display unit (the highest reading for a high-side limit, the lowest for a low-side one). The axes follow the Trends panels' conventions (Spec 12 §8.3), so the two pages read alike.
- **Lines:** the normal bound and, where the limit has one, the outer bound, each labelled with its figure. Both are drawn on both of the limit's cards. No reference band, mean, trend line, recent window or shift card: this is not a trend.
- **Point:** hover or tap gives local date and time, the flight's route or name, phase, duration and peak. Selecting it opens the Flight view on that flight, zoomed to the occurrence's window with the limit's channel shown (Spec 03 §5.2).
- **Help:** the limit's help sentence, and for a `normal_range` rule the `outer_note`, as §12.1 shows them.

**12.5.5 Suppressed occurrences.** An occurrence suppressed by a filter (§7) is drawn hollow, and the filter's band edge is drawn as a further line where the filter has a magnitude condition. One control for the page, **Show filtered**, on by default and remembered per workspace, hides the hollow points and the band edge. A card whose occurrences are all suppressed stays listed when they are hidden, with one line: *"all 14 occurrences are hidden by your filter"*.

**12.5.6 A CAS alert's card.** The same header. In place of the chart, a strip on the same Tach-time axis with one tick per occurrence; no value axis and no line. A tick's tooltip adds the class (`GROUND` / `IN_FLIGHT`) and, when set, the `not_lane_check_reason` in words, as the Trends CAS panel does (Spec 12 §8.4). A CAS filter has a duration condition only, so there is no band edge. Hollow ticks and selection as above.

**12.5.7 Wording.** No verdict words. A `normal_range` card and its points never use "exceed" in any form (§6.9.5). Counts are given as counts.

**12.5.8 Empty state.** One sentence: *"No limit or CAS events on the N flights in this workspace."*

**12.5.9 Ways in.** The Flight view's event row gains *All occurrences →*, opening the page at that rule's card (§12.1). A Trends event panel, limit or CAS, gains *Every occurrence →* (Spec 12 §8.4; a link only).

## 13. Constants

All values are initial placeholders, to be tuned on the full log set.

| Constant | Value | Where |
|---|---|---|
| `exceedance_merge_gap_s` | 30 s | engine profile |
| `n_min` for z reference and band comparison | 10 | shared with `baseline_deviation` |
| Drift z | the metric's `outlier_z_threshold` (default 2.0) | `BaselineConfig`, shared |
| z `std` floor | 5% of the limit value, min 0.1 engine units | engine |
| ~~`time_above_pct` drift `std` floor~~ | removed in v0.10: drift checks use the reference spread as is | — |
| "Not advisable" below | 5 reference flights with the limit exceeded (`ADVISABLE_MIN_FLIGHTS`) | engine |
| `reference_n` | 20 flights | engine |
| `reference_min_n` | 5 flights | engine |
| `frequency_window` | 10 monitored flights | engine |
| `frequency_delta` | 0.30 | engine |
| `quiet_window` | 10 monitored flights | engine |
| `review_interval_h` | 50 h CAUTION, 25 h WARNING | profile default |
| `close_call_margin_s` | 60 s | profile `overboost` |
| ~~WARNING caps~~ | removed in v0.9; v0.11 reopened WARNING filtering with a required note and no default caps — a cap is set per limit in `filter_policy` | — |
| `max_band_abs` (`rpm_takeoff_max`) | 30 rpm, absolute mode only, no duration condition | profile, all four (§6.7) |
| Overboost block merge gap | the profile's `exceedance_merge_gap_s` (30 s) | profile (§6.4) |
| `min_rpm` (`fuel_press_min`) | 1,000 rpm | profile |
| `stratify_by` | per §6.5 | profile |
| `phases_allowed` | true; false on `rpm_takeoff_max` and `overboost` | profile, all four (§6.3) |
| `outer_val` | 51 / 36 psi (fuel pressure); 101.5 psi, 102 on the 912iS (oil pressure) | profile, OM figures (§6.9) |
| `band_allowance_s` | 3 s on `fuel_press_max` and `fuel_press_min`; none on `oil_press_max` | profile, OM figure (§6.9) |

## 14. Acceptance

All tests run in Claude Code against the full log set (100+ logs), plus KACV as the reference case.

1. **Limit IDs:** every limit in all four profiles has a unique `id`; the loader rejects a missing or duplicate ID.
2. **Merge gap and metrics report:** event counts per limit across the log set before and after merging, with the gap distribution, to support the chosen value. For each limit, the §5 metrics by OAT and DA band, to support the `stratify_by` defaults. KACV fuel pressure max drops from 77 events. No merged event spans a gap longer than `exceedance_merge_gap_s`.
3. **Per-limit baselines:** `update_fleet` produces baselines, trends, outliers and (where configured) stratified baselines for every limit's §5 metrics, using the same functions as existing metrics. Excluded flights are absent from their points.
4. **One insight per limit:** without filters, each flight has at most one `limit_exceedances` insight per limit, and its events match `FlightAnalysis.exceedances`. Characterization goldens are updated deliberately, with the diff reviewed.
5. **Topic parity:** across the log set, `oil_temp_peak` and `coolant_temp_peak` threshold insights fire exactly when there is an unsuppressed event for the referenced limit. No `"limit": <number>` remains in threshold triggers. A filter on `oil_temp_max` never removes an `oil_temp_peak` `baseline_deviation` insight.
6. **Magnitude filter:** KACV with `fuel_press_max` absolute +2.5 psi: the 50.4 psi event is the only breach; all others are suppressed; one `filtered` insight and one breach insight.
7. **Duration filter and either-filter:** an event within the duration condition but beyond the band is suppressed; an event outside both is a breach.
8. **Guardrails enforced in the engine:** a mode not in the limit's `magnitude_modes`, a duration condition where `duration_allowed` is false, a band or duration over the cap, a missing note, or a non-filterable limit all produce a diagnostic and leave the limit unfiltered, even if `filters.json` is hand-edited.
9. **Overboost:** band shifts both the effective limit and the close call; duration condition rejected.
10. **Frozen baseline:** the frozen baseline equals `baseline()` over the reference flights' points. Excluding a reference flight and rebuilding baselines removes it from the frozen baseline; if that drops a z reference below `n_min`, the filter becomes invalid with `FILTER_REFERENCE_LOW_N`.
11. **One threshold:** changing a per-limit metric's `outlier_z_threshold` override changes both its chart outliers and the filter's drift decision.
12. **Change monitor on real data:** replay the log set chronologically, create a filter at flight *k*, and check the status sequence against a hand-verified expectation for at least fuel pressure max. Unit tests with synthetic series cover each status transition, the 2-flight persistence, and the stratified comparison (a filter set in cold weather does not report Drifting on a stratified limit when warmer flights sit within their own band's reference).
13. **Preview:** `preview_limit_filter` counts match the insights produced after saving the same filter.
14. **Caching:** changing a filter changes `filters_hash` and the insight cache key, not `analysis_key` or `fleet_key`.
15. **Retroactivity:** after a filter is saved, reopening an older flight shows its exceedances filtered.
16. **Copy:** copying to a workspace with a different engine model is refused; copying to a same-model workspace selects a fresh reference.
17. **RPM limits (v0.12), log set:** no profile contains `rpm_continuous_max` or `time_limit_s`, and a profile declaring `time_limit_s` fails to load. On KACV, the 67 s takeoff produces no RPM CAUTION and no overboost event; without a filter, `rpm_takeoff_max` raises one WARNING insight with two events (5,810 rpm at takeoff, 5,820 rpm in cruise); with absolute +20 rpm, both are suppressed and one `filtered` insight at `watch` remains. Across the log set, the count of flights with an RPM CAUTION goes to zero, and every reading above 5,800 rpm appears as a `rpm_takeoff_max` event regardless of duration.
18. **Ceiling cap from data:** the per-flight peak excess of `rpm_takeoff_max` across the log set is reported. If any flight peaks above 5,830 rpm, it is reviewed before the 30 rpm cap is fixed. A filter of +40 rpm, a z-mode filter, a percent filter or a duration filter on `rpm_takeoff_max` each produce `FILTER_NOT_ALLOWED`.
19. **Overboost as a limit event:** the 381 s flight (`log_20260423_135821_KTOA.csv`, ATC delay) produces exactly one `overboost` event in `limit_exceedances` with the block's start and duration, one WARNING insight, and no insight from `overboost_time` for the same block. A synthetic flight with a takeoff block that dips below 5,500 rpm for 10 s and resumes forms one merged block; a dip longer than 30 s forms two. `overboost_max_block_s` equals the longest merged block on every flight, and the fleet values are regenerated with the diff reviewed.
20. **Other profiles:** 915iS, 912iS and 914iS load with the v0.12 structure; unit tests on synthetic series check the ceiling, the filter policy and the overboost event for each. Real-log coverage is 916iS only.
21. **Topic limit references (v0.13):** with the Phase 7 rules version, a synthetic flight with one oil-temperature exceedance and one coolant-temperature exceedance produces exactly one insight per limit, both from `limit_exceedances`; `oil_temp_peak` and `coolant_temp_peak` emit no limit insight, their analysis lines name the exceedance, and their `TopicResult` carries the reference to the `limit_exceedances` insight for the mirrored badge. With a filter suppressing every oil event, the mirrored outcome is `suppressed`. Across the log set no flight has more than one insight per limit (Spec 10 acceptance 3). An older `rules/active.json` with `threshold` + `limit_ref` triggers on these topics loads upgraded to `limit_refs`.
22. **Saturation stays fixed (Spec 10 D6):** any change to a profile's limits, phase rules, gates or merge gap keeps Spec 10 acceptance 8–10 green — the nominal-flight test raises no limit events, no limit fires on more than half the log set without an allowlist entry, and every fingerprint regression test passes.
23. **`volts_min` gate (v0.14, D14):** across the log set, no `volts_min` event remains at 0.0 V with the engine stopped; every low-voltage stretch of at least the minimum duration with RPM ≥ 1,000 still produces an event (report the count of such events — the 12 % of pre-gate events not at SHUTDOWN — and whether each survives). A synthetic flight with an in-flight bus drop to 11.0 V for 60 s raises one `volts_min` event.
24. **Phase-only filter on real data (v0.20).** On the full log set, a filter on `rpm_idle_min` excluding TAXI and LANDING_ROLL suppresses every event lying wholly within those phases, leaves every other event visible, and changes no other limit and no other topic, flight by flight. Report the before/after counts by phase. (The 2026-10-04 diagnosis had 6 events outside the ground phases — 5 APPROACH, 1 DESCENT — before D16's idle-established condition; the count is re-measured, not assumed.)
25. **Whole-event rule (synthetic):** an event spanning LANDING_ROLL → TAXI with both excluded is suppressed; one spanning APPROACH → LANDING_ROLL with only LANDING_ROLL excluded is not; one touching UNKNOWN is not.
26. **Combined intentions (synthetic):** with magnitude + phase, an event in an excluded phase beyond the band is suppressed by phase; the same event in a phase not excluded is a breach; `suppressed_by` follows §11.3's precedence.
27. **Monitoring:** on a synthetic fleet where excluded-phase events grow in `peak_excess` over the 2 most recent monitored flights, the filter is **Drifting**. No phase-suppressed event is ever counted as a breach.
28. **Validation and storage:** an unknown phase name, UNKNOWN, a duplicate, `phases` on `rpm_takeoff_max` or `overboost`, or `phases` on a CAS target each produce a diagnostic and leave the target unfiltered; a filter with `phases` only is valid; an existing `filters.json` without `phases` loads unchanged; with no filter carrying `phases`, every flight's insights are identical to before.
29. **KACV, fuel pressure max (v0.22).** KACV raises one `info` insight for `fuel_press_max` and no CAUTION for it. No event is at `limit` level (peak 50.4 psi). With an absolute +2.5 psi filter, the 50.4 psi event is the only breach and is reported at `info` (this replaces acceptance 6's expectation once Phase 9 lands).
30. **Start and shutdown stay quiet.** On KACV, fuel pressure passes through 22–35 psi for 2 s at engine start and 31 psi for 1 s at shutdown with rpm ≥ 1,000, and oil pressure reads 6 psi for 1 s at start; none raises an event at either level. Across the log set, no `fuel_press_min`, `oil_press_min_low_rpm` or `oil_press_max` event lies wholly within engine start or shutdown (Spec 10 acceptance 10).
31. **Short excursions.** Report, per limit, the number of continuous band excursions of 3 s or less, and how many do not follow a power change (stating the definition of "power change" used for the report). No such excursion raises an event.
32. **Level changes.** Report every event whose level or severity differs from the engine before this change: former `fuel_press_max` CAUTION events now `info`; former `oil_press_max` and `oil_press_cold_max` events; any new `limit`-level event (above 51 psi, below 36 psi, above 101.5 psi). Each new `limit`-level event is reviewed individually before release.
33. **Taxi, takeoff and landing are checked.** `fuel_press_max` band events appear in the phases `min_duration_by_phase` left unchecked; report the per-phase counts and time.
34. **Levels (synthetic):** 47 psi for 60 s → one `normal_range` event; 47 psi for 3 s → none; 52 psi for 1 s → one `limit` event at CAUTION; 47 psi for 10 min with 52 psi for 1 s inside → one of each. Oil pressure 80 psi for 1 s → one `normal_range` event (no allowance); 105 psi → `limit`.
35. **Monitoring continuity.** With the reference workspace's existing filters, no filter changes status solely because of this change; on a synthetic fleet whose band events grow over the 2 most recent monitored flights, the filter is Drifting.
36. **Profiles.** All three profiles load; `outer_val` on the wrong side of the normal bound fails to load; no profile contains `oil_press_cold_max`; 916iS and 915iS contain `oil_press_min_low_rpm`; a filter on `oil_press_cold_max` produces `FILTER_UNKNOWN_LIMIT`.
37. **Wording.** No `normal_range` event or insight text contains "exceed" in any form; every one contains both figures and the `outer_note` (a rendering test, as Spec 06 acceptance 9).
38. **Same events (v0.24).** For every rule, the Events card's occurrence count equals the number of that rule's rows in the Flight view's Events sections summed over the workspace's flights, and the flight count equals the flights that have one. Reported per rule.
39. **KACV.** The occurrences of `fuel_press_max` at `normal_range` on `log_20260423_200615_KACV.csv` appear as points at that flight's Tach time, each at its own peak; the 50.4 psi occurrence lies between the 46 and 51 psi lines. No point for that flight lies on a `limit`-level card for `fuel_press_max`.
40. **Both lines.** Every card of a limit with an outer bound draws both figures; a card of a limit without one draws one.
41. **Order.** Groups appear WARNING, CAUTION, `info`; the `ENGINE ECU` card is in the WARNING group; within a group, cards are in descending rule frequency. Synthetic: two rules of equal frequency are ordered by most recent occurrence.
42. **Nothing empty.** A limit with no occurrence in the workspace has no card. A workspace with no events shows the §12.5.8 sentence.
43. **Filtered.** With the reference workspace's existing filters, suppressed occurrences are hollow and the band edge is drawn; with *Show filtered* off they are gone, the order of cards is unchanged, and a fully suppressed rule shows the §12.5.5 line.
44. **Click-through.** Selecting a point opens its flight zoomed to the occurrence's start and end, with the limit's channel on the chart. Checked on three rules, one of them the CAS alert.
45. **CAS.** Each classified CAS alert with an occurrence has a tick-strip card whose tick count matches acceptance 38's count.
46. **Wording and parity.** No `normal_range` card contains "exceed" in any form (a rendering test, as acceptance 37). `list_rule_occurrences` returns the same result from both hosts and through the MCP server.

## 15. Open questions

| # | Question | Proposed answer |
|---|---|---|
| Q1 | Should `oil_press_min` (>3500 rpm) be non-filterable? It is the most direct sign of lubrication failure. | **Adopted as proposed (Phase 3):** `filterable: false` in all profiles. Reversible in the profile. |
| Q2 | ~~Where do the WARNING caps come from?~~ **Superseded (v0.9): WARNING limits are never filterable (§6.3).** | Rotax FADEC sensor accuracy and Garmin display resolution, if published; otherwise placeholders that you set from your own data. **Phase 3:** 916iS ships the placeholder caps in §6.3, marked `PLACEHOLDER`; still to be replaced with sourced values. |
| Q3 | One global merge gap, or per limit? | **Resolved (Phase 1).** Global 30 s, with a per-limit override; `rpm_idle_min` uses 0 s (§6.2). |
| Q4 | Overboost and `rpm_takeoff_max` both encode the 5-minute rule with different thresholds. Should they be unified? | **Resolved (v0.12).** Overboost is the single owner of the 5-minute rule, reported by `limit_exceedances` with the 30 s merge gap (§6.4). `rpm_continuous_max` is retired; `rpm_takeoff_max` is a plain 5,800 rpm ceiling with a capped, absolute-only filter for takeoff-setpoint jitter (§6.7). |
| Q5 | ~~Should the per-limit metrics get a Trends-view group? They are already baselined, so this is UI only.~~ | **Resolved (Spec 12 §8.2).** One generated "Limit: `<name>`" panel per limit that has a filter or at least one exceedance on an eligible flight — not declared per topic (per-limit metrics have no register entry, R3.2), derived from the engine's own limit catalogue and filter state. |
| Q6 | Existing annotations attached to per-event `limit_exceedances` insights will be orphaned by the new insight IDs. Migrate them? | **Resolved (Phase 1).** On re-analysis, each note on an old per-event insight moves to the new per-limit insight for the same flight and limit; several notes on one limit are joined (`workspace.migrate_limit_annotations`). |
| Q7 | Does fuel pressure vary with OAT enough to need stratification? | **Resolved (Phase 2).** Peak excess does, time above doesn't; `fuel_press_max` is OAT-stratified (§6.5). |
| Q8 | ~~Filters compare within the flight's band, but `baseline_deviation` compares against all flights. Align them?~~ | **Resolved (option B).** `baseline_deviation` moves to stratified leave-one-out comparison with an unstratified fallback below `n_min`: Spec 01 v0.13, R8; Spec 03 v0.11 §5.3 for the Trends outlier rings. Implemented as its own change, not part of Spec 09, but Spec 09's frozen-baseline comparison calls the same helper. |
| Q9 | "Overboost" is a misnomer for the 5-minute rule on the normally aspirated 912iS. Rename the limit (e.g. `takeoff_power_time`)? | **Answered v0.27.** The id stays `overboost` (no migration); the name a pilot reads comes from the profile, *Take-off power time limit* on the 912iS (§6.4). |
| Q10 | **Phase scope:** should a magnitude or duration band be able to apply only within chosen phases ("tolerate +2 psi, but only in CRUISE")? | Deferred, by decision (2026-10-11). Exclusion first; revisit once phase filters have been used. Scope makes every filter a combination of conditions, and exclusion covers the cases seen so far. |
| Q11 | Should a filter be allowed to exclude every phase, which in effect turns the limit off? | **Resolved (Phase 8):** allowed; the preview states plainly that no event of this limit will be shown. Turning a limit off on purpose belongs with the silencing levels (Spec 11), so this may be revisited there. |
| Q12 | Should CAS targets accept a phase condition? | No, for now (decided 2026-10-15). The classifier already separates ground and in-flight ENGINE ECU events (Spec 10 D18/D19), and a mislabelled phase could hide an in-flight one. Revisit once phase filters on limits have been used. |
| Q13 | **Low-side gates (v0.22).** Should an event beyond the outer bound be raised at any duration? On KACV that would raise a WARNING at every engine start and shutdown (fuel pressure below 36 psi for 1–2 s with rpm ≥ 1,000). | **Applied as: the limit's existing `min_rpm` and `min_duration_s` apply to both levels**, so `fuel_press_min` keeps its 10 s minimum at 36 psi as at 42 psi; "any duration" holds on the high side only. No reading reported before goes unreported. **Confirmed by the data (v0.23):** across the 126 logs, `fuel_press_min` raises one `limit`-level event, the same one as before the change (an engine restart), and none lies wholly within engine start or shutdown. Without the 10 s minimum at 36 psi, KACV alone would add a WARNING at start (2 s) and at shutdown (1 s). |
| Q14 | **Trends level crossing (Spec 12 §5.5)** for a limit with an outer bound: is the OM line the normal bound or the outer bound? | Leaning: the outer bound, with the normal bound drawn as a second, lighter line. Decided in Spec 12 (its Q6). **As built (v0.23):** the line stays the normal bound until Q6 is decided; the `peak_excess` strip draws the outer bound as a second, dotted line. On the log set the choice matters: per-flight `fuel_press_max` peaks run from 46.3 to 50.6 psi (88 flights), past the normal bound and never at the outer, so a level-crossing line at the outer bound would never be crossed. |
| Q15 | The 916iS `volts_min` / `volts_max` notes did not say "Not an OM limit", as the 915iS and 912iS notes do. | **Resolved (owner, 2026-11-28):** wording aligned in Phase 9 (§6.9.6). Whether a non-OM bus-voltage rule belongs in a profile at all is a separate decision under the Oct 4 principles, not taken here. |
| Q16 | **Short excursions that don't follow a power change (v0.23, report 31).** 274 of 469 short `fuel_press_max` band excursions and 68 of 148 `fuel_press_min` ones have no rpm or power change in the 10 s before them. §6.9.3 applies the 3 s allowance to all of them. Keep it, or apply it only after a power change? | **Resolved (owner, 2026-11-28): keep as built.** The allowance applies to every band excursion of 3 s or less, with or without a power change. Applying it only after a power change would add only `info` events, would need a power-change heuristic of its own, and concerns excursions under 3 s, below what the 1 Hz log measures reliably. |
| Q17 | **Tach time (v0.24).** Is the Events page's x-axis the figure Trends plots against? | **Settled by Spec 01 and Spec 12:** yes. Trends' x-axis is `engine_hours` from the log (Spec 12 §5.1), and on AXIS logs that figure is read from the tach-time channel (Spec 01 §6.5). An occurrence's x is its position between the flight's `engine_hours_start` and `engine_hours_end`. A flight with no such figure is not plotted and is counted in one line under the card. Left for the owner: whether the axis label reads *Tach time* on Events while Trends says *engine hours*. **As built (v0.26):** the axis is named *Tach time*, its ticks read *40h* as Trends' do, and a point's tooltip ends *Tach 40.09 h*; Trends' axis carries no name and its tooltip says *engine hrs*. No flight on the reference workspace or the G3X contract set lacks the figure, so none is unplaced. |
| Q18 | **Where a CAS alert sits (v0.24).** Limits carry WARNING or CAUTION. A CAS event's badge is the rule set's display label, not a severity (Spec 03 §5.4). | **Resolved (owner, 2026-11-30):** by the alert's CAS class from the engine's alert table, as the cockpit annunciates it (§12.5.3). EIS holds three values for `ENGINE ECU` today: WARNING in the alert table, `watch` as the event's display label, CAUTION as a filter target. Phase 10 reports the table and this mismatch; the owner checks the table against the AXIS annunciations. The Flight view's badge is not changed in this phase. **Reported (v0.26):** see Phase 10 notes, *Report Q18*. |
| Q19 | **Dense rules (v0.24).** Phase 9's report 32 counted 439 `normal_range` events of `fuel_press_max` on the 126 logs, 110 of `rpm_takeoff_max` and 57 of `rpm_idle_min`. | Leaning: plot every occurrence as decided, with the Trends panels' zoom. Phase 10 reports the per-rule counts on the reference workspace; if a card is unreadable, the owner decides between a per-flight grouping of points and a density rendering. No aggregation is built before that report. **Reported (v0.26):** see Phase 10 notes, *Report Q19*. |
| Q20 | **Excluded flights (v0.24).** Do occurrences on flights excluded from baselines appear on the Events page? | Leaning: yes (§12.5.2), drawn as any other point. **As built (v0.26):** yes, drawn and counted as any other; the reference workspace has no excluded flight, so this is checked synthetically (an excluded flight's occurrences and the counts are unchanged). |

## 16. Implementation plan and status

Built in phases, each shippable on its own.

| Phase | Scope | Status |
|---|---|---|
| 1 | Limit ids (§6.1), merge gap (§6.2), overboost `close_call_margin_s` (§6.4), one insight per limit without filters (§10.1), topic thresholds via `limit_ref` (§10.2), exceedance fields and `FlightAnalysis.limits` (§11.1), log-set report, note migration (Q6) | Done, engine 0.17.0 |
| 2 | Per-limit baseline metrics (§5) and `stratify_by` (§6.5) | Done, engine 0.18.0 |
| 3 | Filters: `filter_policy` (§6.3), magnitude (absolute, percent, z) and duration semantics and validation (§7), frozen baseline and reference selection (§8.1), `filters.json` (§9), filtered and breach insights (§10.1, §10.3), `evaluate_insights(filters=)`, propose/preview/validate operations and server ops (§11), Flight view editor (§12.1), basic Notes list | Done, engine 0.19.0 |
| 4 | Change monitor (§8.2), `evaluate_filter_health`, review and re-baseline, Notes page filter cards with charts, nav badge and Flights banner (§10.4, §12.2–12.3), per-limit z overrides in the rule playground (§12.4) | Done, engine 0.19.0 |
| 5 | Copy filters between workspaces (§9) | Done, engine 0.19.0 |
| 6 | RPM limits and overboost (v0.12): `magnitude_modes` / `duration_allowed` in `filter_policy` replacing the overboost special case (§6.3); overboost blocks merged and reported by `limit_exceedances`, `overboost_time` threshold trigger removed (§6.4, §10.3); `rpm_continuous_max` retired, `rpm_takeoff_max` ceiling with its filter policy, `time_limit_s` removed, profile corrections, all four profiles (§6.7); `insight_rules.json` version bump; characterization goldens and fleet values regenerated; acceptance 17–20 | Proposed |
| 7 | Topic limit references (v0.13) — **done** in Spec 10 Phase B (commit 2358bf5). Remaining: the Spec 10 D6 limit fixes (§6.8) — D14 `volts_min` gate, D15/D16/D17 allowlist entries, D16 idle-established condition and profile note; acceptance 22–23 — delivered with Spec 10 Phase D | Partly done |
| 8 | Phase-of-flight exclusion (v0.20): `phases_allowed` in `filter_policy`, false on `rpm_takeoff_max` and `overboost` in all four profiles (§6.3); `phases` on `LimitFilter` with validation (§7.3, §9); whole-event tolerance and `suppressed_by: "phase"` with event phases (§7.5, §11.3); excluded-phase events kept in the monitor's metrics (§8.1); editor chips, fleet-wide preview by phase, filter card and event-row display (§12); acceptance 24–28 | Done (f92c55c); v0.21 reason order pending; engine 0.30.0 |
| 9 | Normal range and outer bound (v0.22, §6.9): profile fields and loader checks; two event series per limit with `level`; band allowance before merging; `time_beyond_outer_pct` (§5); one insight per level (§10.1); profile changes of §6.9.6 in all three engines; event and help text (§12.1); MCP surfaces (§11.1); Spec 10 D21 and the saturation change; acceptance 29–37, with the reports of 31–33 recorded here | Done, engine 1.2.0 |
| 10 | Events page (v0.24, §12.5): `list_rule_occurrences` on both hosts and through the MCP server (§11.2); the page with severity groups, frequency order, limit charts with both bounds, CAS strips, *Show filtered*, click-through; the two ways in (§12.5.9); acceptance 38–46, with the per-rule counts of 38, the Q19 report and the Q18 alert-table report recorded in this spec | Done, engine 1.2.0 unchanged |

**Phase 10 notes (v0.26).** Engine 1.2.0 unchanged: `list_rule_occurrences` reads the stored
analyses and the workspace's filters, re-analyses nothing and changes no `analysis_key`; the only stored
addition is the page setting `events_show_filtered` in the workspace's `settings.json`.

*Acceptance.*

| # | Status | Where |
|---|---|---|
| 38 | Pass | Reference workspace (a copy, 63 flights) and the G3X contract set (53 flights): every rule's occurrence, flight and suppressed counts equal the Flight view's rows (`tests/contract/test_rule_occurrences_real.py`, synthetic three ways in `tests/unit/test_rule_occurrences.py`). Counts below. |
| 39 | Pass | KACV: 10 `normal_range` occurrences of `fuel_press_max` between 38.23 h and 40.09 h, each at its own peak; the 50.4 psi one between the 46 and 51 psi lines; none on a `limit`-level card (there is none for `fuel_press_max`). Contract test and on the page. |
| 40 | Pass | `fuel_press_max` draws *OM normal max 46 psi* and *OM outer figure 51 psi*; every other card one figure (vitest, page). |
| 41 | Pass | Reference workspace: WARNING (`rpm_takeoff_max` 106, ENGINE ECU 1, overboost 1), CAUTION (`rpm_idle_min` 47, `volts_min` 2), `info` (`fuel_press_max` 385). ENGINE ECU (last 2026-05-20) stands before overboost (last 2026-04-23) on the tie; synthetic tie test both ways. |
| 42 | Pass | Synthetic: a limit with no occurrence has no card; an empty workspace shows the §12.5.8 sentence. |
| 43 | Pass | Reference workspace: 97 of `rpm_takeoff_max`'s and 46 of `rpm_idle_min`'s occurrences are hollow, with the band edges at 5830 and 1700 rpm; with *Show filtered* off they and the edges are gone, the order is unchanged, and the setting survives a reload. No rule there is wholly suppressed (`rpm_idle_min` keeps one breach), so the §12.5.5 line is checked synthetically. |
| 44 | Pass | Three rules on the page in headless Chrome — ENGINE ECU (a tick), `volts_min` and `fuel_press_max` (points): each opens its flight with the event's row marked and the chart zoomed to the row's own evidence window (see *As built*), the limit's channel shown. |
| 45 | Pass | One classified alert, ENGINE ECU: 1 tick on the reference workspace and on the contract set, equal to 38's count. |
| 46 | Pass | No "exceed" on a `normal_range` card, its tooltips or its lines (vitest); `list_rule_occurrences` identical in process, over HTTP and under Pyodide (operations tests), through the MCP server (`events_list` parity, `tests/unit/test_mcp.py`), and from both hosts on the real logs (`spike/browser-host/run_parity.py` now compares it: 126 logs, 63 of 63 analyses and the 6 rules identical). |

*Report 38 — occurrences per rule* (occurrences, flights, suppressed). Reference workspace, 63 flights,
with its two filters (`rpm_takeoff_max` +30 rpm, `rpm_idle_min` −100 rpm): `rpm_takeoff_max` 106, 58, 97;
ENGINE ECU 1, 1, 0; overboost 1, 1, 0; `rpm_idle_min` 47, 28, 46; `volts_min` 2, 2, 0;
`fuel_press_max` `normal_range` 385, 63, 0. G3X contract set, 53 flights, filters of the same shape:
91, 50, 85; 1, 1, 0; 1, 1, 0; 43, 24, 42; 1, 1, 0; 320, 53, 0. Every Flight view count is equal.

*Report Q18 — the CAS alert table.* `cas.ALERT_SEVERITY`, as it stands: WARNING — ENGINE ECU, OIL PRESS,
ALT FAIL, EARTH X FAIL; CAUTION — FUEL PRESS, CHECK FUEL, FPCM FAULT, EFIS ON BKUP, NAV ON BKUP, ARM BKUP,
RAGL FAIL, CO PPM; ADVISORY — TRAFFIC FAIL, SET BARO; an alert not in the table is ADVISORY. Only
ENGINE ECU is classified (`CLASSIFIED_CAS_IDS`). Where EIS holds a different class or severity for
ENGINE ECU: (1) the table, WARNING — also copied onto each raw `cas_events` record's `severity`; (2) the
event's display label, `watch` (`insight_rules.json` `limit_exceedances.cas.severity`), and `info` when a
filter suppresses it; (3) the filter target's pseudo catalogue entry, CAUTION (`filters.cas_pseudo_limit`),
whose policy is duration-only with no note required. No other place holds one. The Events page groups by
(1); nothing was changed.

*Report Q19 — points per card on the reference workspace.* `fuel_press_max` `normal_range` 385 points on
63 flights (up to 18 on one flight); `rpm_takeoff_max` 106 on 58 (up to 8); `rpm_idle_min` 47 on 28 (up
to 5); `volts_min` 2; overboost 1; ENGINE ECU 1 tick. At the default zoom (the whole history, ~100 h across
a 1,000 px card) a point is about 7 px: counting points of the same reading within 0.8 h of another,
75 of the 385 `fuel_press_max` points and 36 of the 106 `rpm_takeoff_max` points lie on top of another
(rpm is logged in 10 rpm steps, so `rpm_takeoff_max` sits on seven rows, 5810–5900); `rpm_idle_min` has 1.
The fuel card reads as a band of readings between the two lines, every point visible but not countable
by eye where a flight has many; the takeoff card's rows hide how many occurrences one flight had. Zoom
(wheel or pinch, as on Trends) separates both. No aggregation built; the owner decides.

*As built.*

- *Rules and order.* A rule's id is `<limit_id>/<level>` or `cas:<cas_id>`. The engine returns the rules
  in page order: group (WARNING, CAUTION, ADVISORY, `info`), occurrence count, most recent occurrence, id.
- *Tach time.* An occurrence's x is `engine_hours_start + (engine_hours_end − engine_hours_start) ×
  elapsed_s / duration`, the duration being the flight's `duration_min` (its phases' end without it),
  clamped to the flight. Every card shares one Tach-time extent, so the cards line up.
- *The engine's suppression.* `classify_flight_events`, factored out of `evaluate_insights` unchanged, gives
  both the Flight view and this page each event's filter state. The fleet is read only when a z filter
  needs its frozen baseline for the band edge.
- *Operation.* `list_rule_occurrences(flight_analyses, filters, engine_config, rule?, fleet?, idents?,
  names?)`; the host supplies the flights' identification and names, for a point's local time and label
  (a flight without an identification shows its UTC start, marked UTC). `rule` takes a rule id, a limit id
  (both levels) or an alert name. Result: `{flights_total, rules, flights}`.
- *MCP.* `events_list` (§11.2, Spec 16 §4.2): without `rule`, the rules without their occurrences, paged;
  with `rule`, each matching rule with an `occurrences_page` (50 per page) and the flights on that page.

*Decisions the build took, for the owner.*

1. **Header token.** A limit card shows the Flight view's unfiltered token for its level — LIMIT, or INFO
   with *normal range*. A CAS card shows *CAS alert · WARNING* (its class), not the Flight view's `watch`
   label (Q18).
2. **Filter in the header.** A card with a filter adds *· your filter: up to +30 rpm (97 within it)*.
3. **Lines.** Normal bound solid, outer bound dotted, both in the limit colour; the band edge dashed in the
   watch colour. Labels: *OM max 300 s* / *OM min 1800 rpm* for a limit with one figure, *OM normal max 46
   psi* and *OM outer figure 51 psi* for one with two, *your filter 5830 rpm*.
4. **Points.** Limit-level points in the chart data colour, `normal_range` points in the `info` colour;
   hollow points are rings of the same colour. Every point and tick has an invisible 24 px tap target
   that carries its tooltip and its click.
5. **Tooltip.** Local date and time · the flight's name, else its route, else its airport; phases (up to
   three in order, else each once), duration, peak; *within your filter (magnitude)* when hidden; the Tach
   time. CAS: class and phase, duration, and the lane-check reason, worded as the Trends CAS panel words them.
6. **Click-through.** `/flights/<id>?event=<event_id>`; the Flight view opens that row as its own *Chart*
   action does: the row's evidence window (the occurrence with 15 s or half its duration either side), its
   channel, the worst-moment marker, the row marked. Not the bare start–end, so a 2 s occurrence is not
   zoomed to 2 s.
7. **Help.** The limit's help sentence under the chart. For every limit with an outer bound the sentence
   already carries the `outer_note`, so the qualifier line is shown only where it doesn't.
8. ***Show filtered*.** A checkbox at the page's top right, shown whenever there is a card, with *(no filter
   hides any)* when none does; stored as `events_show_filtered` in the workspace's settings.
9. **Ways in.** *All occurrences →* sits after the row's other actions and opens the page at that row's
   rule; *Every occurrence →* sits in a Trends event panel's header and opens at the limit (both its cards)
   or the alert. The page scrolls to the first matching card and outlines the matching cards.
10. **Other states.** No workspace: one line, as Journal's; host unreachable: one line, no sample data.
11. **Page sentence.** Under the title: *Every occurrence of each limit and alert across your flights, at
    the reading against the OM figure. Trends shows what is changing; this page only shows where each one
    happened.*

**Phase 9 notes (v0.23).** Engine 1.2.0: every stored flight's analysis differs, so Sync re-analyses.

*Acceptance.* 29–37 pass: synthetic levels, profiles, wording and the per-level preview in
`tests/unit/test_normal_range.py`; profile loading, the drifting case of 35 and KACV (29, 30) in
`tests/unit/test_normal_range_profiles.py`; Spec 10 acceptance 3 and 8–10 in
`tests/contract/test_limit_saturation.py`. Acceptance 6's KACV expectation holds with the breach at
`info`. On the reference workspace (a copy, re-analysed), both filters stay *Stable*
(`rpm_takeoff_max` +30 rpm; `fuel_press_max` +5 psi, which now holds 385 suppressed band events
across 63 flights, 0 breaches); limit insights change only in `fuel_press_max` — 51 flights with
a suppressed insight become 63, all `info` (acceptance 35).

*Report 31 — short excursions.* Continuous band excursions of 3 s or less, which raise nothing,
across the 126 logs: `fuel_press_max` 469 on 45 logs, `fuel_press_min` 148 on 85 logs. Power
change was taken as rpm moving ≥ 100 rpm or `power_pct` ≥ 5 points in the 10 s before the
excursion; by that definition 274 of the `fuel_press_max` and 68 of the `fuel_press_min`
excursions do not follow one. Not small, so §6.9.3 was reopened (Q16); the owner kept it as built.

*Report 32 — level and severity changes.* `fuel_press_max`: 207 CAUTION events on 55 logs before;
0 `limit`-level and 439 `normal_range` events on 88 logs after (more flights, because taxi,
takeoff and landing are checked again and the band allowance replaces the per-phase durations).
No reading above 51 psi. `fuel_press_min`: 1 event before and after (above). `oil_press_max` and
`oil_press_cold_max`: none before; `oil_press_max` none at either level after;
`oil_press_min_low_rpm`: none. **No new `limit`-level event.** Every other limit is unchanged
(`overboost` 1, `rpm_idle_min` 57, `rpm_takeoff_max` 110, `volts_min` 2).

*Report 33 — `fuel_press_max` band events by phase.* Events touching each phase and minutes in it
(before, as CAUTION events): TAXI 118 / 939.0 min (19), CRUISE 198 / 538.7 (95), CLIMB 165 /
408.3 (83), DESCENT 182 / 371.9 (152), APPROACH 99 / 340.0 (71), LANDING_ROLL 63 / 217.8 (34),
TAKEOFF_ROLL 74 / 17.2 (7), WARMUP 31 / 2.2 (2), ENGINE_START 9 / 0.6 (0). None in PRE_START or
SHUTDOWN, and none wholly in ENGINE_START.

*As built.*

- *Two series.* A band event's `observed_value` is its highest reading **inside the band**; when
  it contains seconds beyond the outer bound, `outer_s` counts them and its text says so, and
  those seconds are reported as their own `limit`-level event. A merged band event with no row
  in the band is not raised. `excess` is measured from the normal bound at both levels.
- *Metrics.* `time_above_pct` is the union of the limit's event time, so a band event and the
  outer event inside it count once; `time_beyond_outer_pct` sums `limit`-level time.
- *Insights.* Unfiltered: kind `normal_range` (`info`, `level: "normal_range"`) and the usual kind
  for `limit`-level events. Filtered: a band breach is kind `normal_range` with
  `filter.outcome: "breach"`, still `info`; suppressed events of both levels go to the one
  `filtered` insight, which is `info` when all of them are band events.
- *Monitor and Trends.* The filter monitor counts a flight with an event at either level, as
  before. Trends computes frequency per level (Spec 12 §5.8): `frequency` is the `normal_range`
  one, `frequency.outer` the `limit`-level one, and each event tick carries its level.
- *Profiles.* An optional `help_note` is appended to a limit's help sentence (the `fuel_press_max`
  one suggests checking the sender's calibration if fuel pressure sits in the band on most
  flights). `oil_press_max`'s label "(>3500 rpm)" predates this phase and is left as is.
- *Filter preview.* For a limit with an outer bound, `preview_filter` adds `levels`: events
  hidden and left visible at each level.
- *Acceptance 12.* The replay of the full log set no longer reaches Drifting: with taxi and
  takeoff checked again, every replayed flight has band events, reference and monitored flights
  alike, so the frequency test has no change to find. The expectation is now Stable until
  50 h, then Review due, never Drifting or Breached.

**Phase 8 notes.** On the full log set, `rpm_idle_min` excluding TAXI and LANDING_ROLL suppresses 42 of 52 events (35 TAXI, 7 LANDING_ROLL); 10 stay visible, each reaching APPROACH, DESCENT or WARMUP. Four of those are TAXI → WARMUP → TAXI: the whole-event rule working as written, but a WARMUP segment mid-taxi is likely a stop while taxiing labelled WARMUP — a phase-detection question, kept out of this spec. "Exclude this event's phases" is offered from an event only, not from an insight card (follow-up if wanted).

**Phase 1 notes.** Rules v1.3 drop the numeric `limit` on threshold triggers; a workspace's
older `rules/active.json` is read with `limit_ref` substituted (`workspace.upgrade_limit_refs`),
and the rule playground shows these triggers as "follows OM limit". A `limit_ref` that doesn't
resolve is an error in `validate_rules(rules, limit_ids)` and, at evaluation time, a
`RULES_LIMIT_REF_UNRESOLVED` header warning with the threshold insight left out.

**Phase 3 notes.** Server ops: `list_filters` (each filter with its limit, policy, whether it
currently applies and a band summary), `propose_filter`, `preview_filter`, `save_filter`
(validates first and refuses an invalid filter with `INVALID_FILTER`; a second filter on the
same limit is `ALREADY_EXISTS` — edit the existing one), `delete_filter`. A new filter, and an
edit to its band or duration, takes the `REFERENCE_N` most recent flights with the limit's
channel as its reference; a note-only edit keeps it. `created_engine_hours` is stored for the
review interval (Phase 4). The CLI `report` command reads the workspace's `filters.json`.

**Phase 4 notes.**

- *No floor in the drift checks (v0.10).* Phase 4 floored the reference std (1 percentage point
  for `time_above_pct`, the z-mode floor for peak excess, 1 s for overboost blocks) so a rarely
  exceeded limit wouldn't read as Drifting on its first event. The floors were a rule pilots
  couldn't see; v0.10 removes them. Drift means "higher than your reference flights" with their
  actual spread, and with a zero spread (e.g. never past the limit) any increase on 2 flights in a
  row counts, worded "…; your reference flights never did." Filtering such a limit is instead
  flagged up front as not advisable (§11.2). The z-mode band keeps its floor (§13).
- *Effective reference* is computed, not stored: the stored reference flights still included,
  extended forward chronologically until `reference_min_n`. Monitored flights are those after the
  last reference flight in that order.
- *Drifting windows.* The two-flight persistence needs at least 2 monitored flights; the
  frequency test needs a full `frequency_window` (10) of monitored flights, and Quiet a full
  `quiet_window`. The frequency test compares the share of monitored flights with events against
  the share of reference flights with events (for overboost, blocks past the limit).
- *Breached* counts breaches on monitored flights whose start is after `reviewed_engine_hours`
  (all monitored flights if never reviewed). `created_engine_hours` / `reviewed_engine_hours`
  are the workspace's latest engine hours when the filter was saved / reviewed.
- *An invalid filter* is still monitored for drift, review and quiet, but never reported as
  Breached (it hides nothing); its first reason says it is not applied and why.
- *Operations and ops.* `evaluate_filter_health` returns, per filter, the §11.3 fields plus
  `summary`, `reference` (effective ids, collecting) and `series[].monitored`. Server ops
  `filter_health` (with `attention_count`, the Breached + Drifting count behind the Notes badge
  and Flights banner), `review_filter`, `rebaseline_filter`.
- *Acceptance 12* runs as `tests/contract/test_fleet_analysis.py::test_filter_monitor_replay_fuel_pressure`
  on the N117ZS logs: filter at flight 20, +4.0 psi — Stable until 50 h have passed, then
  Review due, Drifting once (10 of 10 monitored flights with events vs 70% of the reference),
  never Breached.

**Plain-language monitor (after Phase 5).** Statuses explain themselves without statistics,
and say what each flight was compared with, so weather grouping (§6.5) is visible without
being a setting. Drifting reads e.g. "Fuel pressure maximum went further past the limit than
usual on your last 2 flights: 4.6 and 4.8 psi over the limit, against a typical 3.1 psi for
your reference flights on cold days (12 flights)" — or "…for all your reference flights" when
the band has fewer than `n_min`. The z-scores, spread and comparison set move to
`FilterHealth.drift_details`, shown behind a "How was this decided?" tooltip. The Notes charts
default to reference / flights since / beyond your filter with a legend; colouring by weather
band is an opt-in toggle on stratified limits, breaches keeping a red ring. The explainer and
the filter editor say the same in pilot terms.

**Phase 5 notes.** Server op `copy_filters(source_workspace_id)` into the active workspace:
refused with `ENGINE_MISMATCH` across engine models (and `BAD_PARAMS` from a workspace into
itself). Each copy keeps the source's magnitude, duration and note, gets a new id, a fresh
`REFERENCE_N` reference from the target's flights and `copied_from: {workspace_id, filter_id}`.
A limit the target already filters is skipped and reported rather than overwritten. A copy that
doesn't validate in the target (e.g. a z filter whose new reference has too few flights with
events) is still copied, reported as not valid, and shows as *not applied* on the Notes page.

**Still open.** The private
characterization goldens (§14.4, "updated deliberately") must be regenerated and their diff
reviewed wherever they are kept, since limit insights and exceedances changed shape. (Q5 resolved — Spec 12 §8.2.)

