# ROTAX 91XiS ENGINE DATA ANALYTICS
## A Research Foundation for FADEC-Native Engine Monitoring

**Slingology EIS Project  |  N117ZS Sling TSi  |  KAWO**

Living Document — Edition 0.5 (draft for review)  |  December 2026

---

## Abstract

This paper documents a research programme to build open-source, FADEC-native engine health analytics for Rotax iS-powered aircraft, and records what the first 65 flights of one Rotax 916iS have shown. General-purpose platforms such as Savvy Aviation and FlySto are built around pilot-controlled mixture management; their signature diagnostics (rich-of-peak / lean-of-peak analysis, exhaust-valve detection from leaning behaviour) do not apply to an engine whose dual-lane ECU sets fuel, spark and operating mode itself. SlingologyEIS starts instead from what the iS engine actually controls and what its Garmin engine log actually contains.

SlingologyEIS 1.2.4 (December 2026) now asks three questions of the logs. *Did anything go outside the Rotax Operators Manual limits* (events). *Is this flight, or this engine, changing* (insights against a reference learned from the aircraft's own history, and a Trends page over a longer horizon). And, new since Edition 0.4, *does the shape of what the engine does look right* — a question neither of the first two can answer when a behaviour has been present, unchanged, since the first flight. The third question is worked through Investigations: the owner's own AI assistant investigates with the application's measuring tools and writes each investigation as a notebook. This edition reports what eight such notebooks found, including where three of the first five were wrong.

The dataset is 128 logs from N117ZS (April–December 2026, engine hours 28.2 → 134.7): 65 flights, 81.6 airborne hours, on two avionics generations (Garmin G3X to 5 October, Garmin AXIS from 14 October).

What the logs show about the engine itself is set out in the section that follows this abstract: a healthy engine at 135 hours, how its boost and power behave with engine speed, what the last few percent of throttle cost in fuel, why fuel pressure sits where it does, and how cool the oil runs. What was learned about the logs and the method — that the two avionics log manifold pressure differently, that the take-off MAP model mostly measures engine speed, and how far AI-written investigations can be trusted — is in §2.5, §7.5, §10 and §11.

The long-term goal is unchanged: free, FADEC-native engine monitoring for the Rotax iS community, validated beyond a single aircraft.

---

## What the Logs Show About the 916iS

Eleven things 65 flights say about one Rotax 916iS between 28 and 135 engine hours, each with what it suggests to an owner. *Basis* says where each stands: **OM** is the Rotax Operators Manual (916 i A/C24, Ed. 0 Rev. 1), **logs** is what this aircraft's Garmin logs show, **inference** is this paper's reading of them. This is one aircraft, and nothing here is operating advice: where a point raises a question, the answer belongs to Rotax, a Rotax-trained mechanic or the aircraft's flight manual.

**1. The engine is healthy at 135 hours.** No temperature, pressure or EGT limit has been approached, the ENGINE ECU alert has never appeared in flight, and the one limit event in 65 flights is a take-off power setting held for 389 s against the manual's 300 s, which was pilot workload (§7.3, §7.4, §8).
*What it suggests:* an owner with similar numbers has a reference for what normal looks like on this engine. *Basis:* logs against OM limits.

**2. Boost is flat, then rises with engine speed.** At full throttle, manifold pressure holds at about 43.4 inHg up to about 5,540 rpm and then climbs about 2.6 inHg per 100 rpm (§7.5, Figure 4). The manual's own target pressures say the same: 43.7 inHg at 5,500 rpm and 49.9 inHg at 5,800 rpm.
*What it suggests:* below the knee, full throttle gives the same boost whatever the rpm, so a full-throttle climb at 5,400 rpm asks the same manifold pressure of the turbocharger as one at 5,500. The extra boost comes only in the take-off band. *Basis:* logs, consistent with OM.

**3. Take-off power depends steeply on engine speed.** The ECU's power figure rises about 7 points per 100 rpm above the knee against 1.6 below it; the last 160 rpm to a 5,700 rpm setpoint are worth about 11.5 points (§7.5).
*What it suggests:* a propeller that holds 100 rpm low at take-off gives up about 7 points of power, and one that wanders about its setpoint takes manifold pressure and power with it (§12). How precisely the propeller holds its setpoint matters more on this engine than on one whose boost does not change with rpm. *Basis:* inference from logs.

**4. The turbocharger holds its boost across conditions.** Full-throttle manifold pressure changes by less than 0.1 inHg per 1,000 ft of pressure altitude and per °C of outside air temperature (§7.5).
*What it suggests:* take-off manifold pressure should be nearly the same on a hot day or at a high field as at home. A clearly lower figure at the same engine speed points to the air path — turbocharger, wastegate, an intake leak — and not to the weather. *Basis:* logs, from eight flights in October and November 2026; a hot season and high fields are not yet in the fit.

**5. The last few percent of throttle cost a lot of fuel.** Between 96 % and 98 % throttle position, fuel flow per unit of power steps up by about a quarter and EGT falls about 55 °F, where the manual puts the change from the ECO to the POWER map. At the same engine speed, 95 % throttle gives 76 % power on 6.6 gal/h and full throttle 93 % on 10.2 gal/h (§4, Figure 2).
*What it suggests:* in a long climb, a throttle just below the threshold uses about a third less fuel for 17 points less power. Enrichment at high power is generally there to protect the engine, so which to use and when is the manual's call, not this paper's. *Basis:* logs on five flights; OM for the threshold.

**6. Fuel pressure sits at the manual's 46 psi figure by design.** The logged value barely moves from idle to full power, which is how a pressure regulated relative to the manifold behaves. Readings between the manual's 46 and 51 psi figures occur on every flight; none goes beyond 51 (§7.6, Figure 6).
*What it suggests:* an owner who sees 47 or 48 psi is looking at normal regulation, not a failing pump or regulator. The readings that would mean something are beyond 51 psi or under 42. *Basis:* OM for the figures; inference for the explanation.

**7. The oil runs cool.** The manual warns that operating below 90–110 °C (194–230 °F) can let condensation water form in the oil system, and requires 100 °C (212 °F) to be reached at least once a day to evaporate it. On this aircraft oil is below 194 °F for 92 % of flight time; peak oil temperature reached 212 °F on 12 of 65 flights and on 9 of 47 flying days, and on none of the 19 flights under 20 minutes (§7.3). Two laboratory oil analyses from the aircraft's maintenance records, at 73 and 118 engine hours after 50 and 45 hours on the oil, each reported 0 % water.
*What it suggests:* as flown, this installation rarely meets the manual's once-a-day figure, least of all on short flights and in cold air, and so far the oil shows no sign that water is accumulating. Whether the cool oil calls for longer flights, a change to oil cooling in winter or a shorter oil-change interval is a question for Rotax or a mechanic; continuing the oil analyses is the direct check. *Basis:* OM and logs; the oil analyses are from the owner's records.

**8. Cylinder 4 is always the hottest.** It leads by about 40 °F on every flight, the hot-to-cold order of the four cylinders has been stable, and the spread between them is 60 °F against a 392 °F limit, widening by about 0.1 °F per engine hour (§7.2, Figure 3).
*What it suggests:* a fixed pattern is the engine's signature, so the thing to watch is a change in the pattern. Swapping EGT probes between cylinders at an inspection would say whether the slow widening is the probe or the cylinder. *Basis:* logs.

**9. Idle settles near 1,780 rpm.** That is about 20 rpm under the manual's 1,800 rpm minimum, as a steady floor and not a hunt, on both avionics and all season (§7.6).
*What it suggests:* an idle adjustment for a mechanic to look at, not a fault developing. *Basis:* OM and logs.

**10. The ENGINE ECU alert at start, during the lane check and at shutdown is normal.** Those account for 257 of 258 occurrences; the other was half of a lane check (§8).
*What it suggests:* the alert on the ground in those three situations needs no action. In flight it has never appeared, and there it would be a real event. *Basis:* logs.

**11. Cruise uses about 6.4 gal/h for 18.9 nm per gallon.** Overall the engine has burned 6.6 gal per airborne hour (§7.7).
*What it suggests:* planning figures for this airframe at its usual cruise; nm per gallon moves with wind, so it is not an engine-health measure. *Basis:* logs (ECU-computed fuel flow).

---

## 1. Introduction and Motivation

The Rotax 916iS is a turbocharged, intercooled, liquid-cooled-head, FADEC-controlled four-cylinder engine: 160 hp (119 kW) at takeoff, 2,000-hour TBO, the highest-performance engine in the Rotax light-aviation line. The 915iS (139 hp, turbocharged) and 912iS (100 hp, normally aspirated) share its control architecture. All three differ from the Lycoming and Continental engines that dominate general-aviation analytics tooling in three ways that matter for engine monitoring:

- **No pilot mixture control.** A dual-redundant ECU (Lane A / Lane B) reads throttle position, manifold pressure and air temperature and from them sets injection, ignition timing and — above roughly 97 % throttle — the ECO/POWER mode transition. The pilot has one input, the throttle.
- **Liquid-cooled cylinder heads, air-cooled barrels.** The cooling-health observables are coolant temperature and EGT, not cylinder-head temperature in the traditional sense.
- **FADEC-calculated fuel flow.** There is no physical flow sensor. Fuel flow is a model-based value with a manufacturer-stated tolerance of about ±10 %.

Existing platforms do not account for this. Savvy Aviation's FEVA exhaust-valve analytics and ROP/LOP diagnostics depend on the mixture being varied by hand; on a FADEC engine they either cannot run or produce noise. FlySto replays flights and graphs any channel but has no engine-health model for an iS engine. Rotax's own B.U.D.S. software reads the ECU fault log directly but needs a hardware interface and is used at maintenance, not after every flight. A pilot with a Rotax iS engine and a modern glass panel has therefore been collecting a rich engine log on every flight with nothing designed to read it.

The question this programme asks is: with the mixture fixed by the computer, which engine-health questions can a flight log answer, and how should they be answered so that a pilot can trust them? The answers so far are the subject of this paper.

**What changed since Edition 0.4.** Edition 0.4 (October 2026) described SlingologyEIS 1.0.1 and a 58-flight dataset. Since then: the dataset has grown to 65 flights, twelve of them on the AXIS; a fourth log source, the AXIS aircraft log, carries throttle position and the engine start; limits for which the Operators Manual prints two figures are now held as two levels, so a reading between them is no longer called an exceedance; an Events page shows every occurrence of a rule across flights; and a third kind of analysis, Investigations, was added after a behaviour of this aircraft — a steady rpm and manifold-pressure cycle at take-off power — turned out to be invisible to both limits and trends. That case, and what it taught about the engine and about the logs, changes several of Edition 0.4's readings; each is marked where it occurs.

---

## 2. Data Architecture

### 2.1 Garmin EIS log sources

The engine reads Garmin engine logs from four export paths. All four normalise, inside the loader, to one channel registry; nothing downstream knows which path produced a frame.

| Source | Identification | Layout | Sampling | Notes |
|---|---|---|---|---|
| **G3X direct** (GDU 460 + GEA-24) | Row 1 `#airframe_info … product="GDU 4xx"` | metadata row · column header · 1 Hz rows | 1 Hz (verified: all inter-row deltas 1.000 s, N = 16,198) | Primary source April–October 2026. File name `log_YYYYMMDD_HHMMSS_ICAO.csv`; 111 columns. |
| **Garmin Pilot export** | As above with row 2 prefixed `#` | same | 1 Hz | Same columns; any file name. A flight exported both ways appears twice and collapses to one (§2.4). |
| **Garmin AXIS** | Row 1 `Product="AXIS"`; row 2 a `#` units row; row 3 camelCase column names | metadata · units · column names · rows | ≈ 0.83 Hz | Since October 2026 on N117ZS. **Variable column set** — 102 columns on one log, 117 on the next; mapping is by name only. |
| **AXIS aircraft log** (via Garmin Pilot / flyGarmin) | ISO timestamp column; its own header | metadata · column names · rows | ≈ 0.83 Hz | Since November 2026. Records the engine start and shutdown and **throttle position**. When this log and the SD-card log cover the same flight, the aircraft log is analysed and the SD-card file kept as a second import. |

The G3X metadata row carries aircraft ident, software version, system ID, airframe hours and engine hours. The AXIS carries the ident as `tail_number`, no system ID and no hours fields; engine hours are taken from the first row's `e1TachTime` channel — on N117ZS the same hour meter the G3X wrote (119.6 h on 14 October 2026, continuous with the G3X series), so baselines and trends carry straight across the avionics change with no user input.

**AXIS sampling.** The AXIS writes roughly five samples every six seconds (a repeating pattern of four 1,000 ms steps and one 2,000 ms step), so about one row in six is missing. Several engine paths count rows as seconds. The loader therefore reindexes AXIS frames onto a 1-second grid: numeric channels are linearly interpolated across holes of at most 2 s, text and CAS channels carry the previous value forward, longer holes stay missing, filled rows are flagged, and every AXIS analysis carries an informational diagnostic with the filled share (≈ 17 %). G3X logs are never resampled. G3X and AXIS frames are therefore sample-for-sample comparable, and phase detection, limits and topics produce the same classes on either. A time-based engine (elapsed-second arithmetic throughout) is the honest long-term fix and is on the backlog as hardening.

**AXIS differences handled in the loader.** CAS alert tokens are normalised to the G3X wording through a per-source alias table (*EFIS ON BACKUP* → *EFIS ON BKUP*, *NAV ON BACKUP* → *NAV ON BKUP*), so events, filters and Journal entries use one name per alert; AXIS names the ECU alert `ENGINE ECU` as the G3X does (confirmed on the 18 October log). General-purpose analog inputs (`engine1GeneralPurposeAnalog<n>`) carry whatever the installation wired to them and are **never mapped by assumption**: they enter under a raw id and appear under a registry name (CO ppm on N117ZS) only when the pilot assigns them in the app's settings. AXIS-only channels (`onGroundState`, `flightTime`, `e1TachTime`) are carried raw and are not used by phase detection, so a reference built from G3X flights stays valid for AXIS flights of the same aircraft. The first AXIS logs examined opened with the engine already running, one to two minutes after boot; of the five now in the set, two do record the engine start, three carry a complete two-lane check, and all five name the alert `ENGINE ECU` (§8) — so the ECU classifier works unchanged on AXIS, and a log that opens mid-run is treated as normal for the source rather than as a mid-log power cycle.

### 2.2 Engine parameters available from the FADEC CAN bus

The GEA-24 (and the AXIS engine interface) receives the following from the 916iS over the Rotax display CAN bus (Garmin G3X Installation Manual §24.2.2.3; Rotax OM communication-interfaces section):

| Channel | Source | Notes |
|---|---|---|
| RPM | FADEC CAN | Engine (crankshaft) speed; the propeller turns at this divided by the 2.54:1 gearbox ratio |
| Engine power (%) | FADEC CAN | ECU-computed share of rated power; can exceed 100 % at takeoff |
| Manifold pressure (inHg) | FADEC CAN | Plenum pressure; the turbocharger health observable |
| Oil pressure (psi), oil temperature (°F) | FADEC CAN | |
| Coolant temperature (°F) | FADEC CAN | Cylinder-head liquid cooling |
| Fuel flow (gal/h) | FADEC calculated | Model-based; no physical sensor; ±10 % |
| Fuel pressure (psi) | Separate sensor | Rail pressure relative to manifold pressure |
| EGT1–4 (°F) | FADEC CAN | Per-cylinder exhaust gas temperature |
| Main volts, battery amps | GEA-24 / AXIS | Bus voltage and battery current |
| CAS alert string | Avionics | Composite annunciation of all active alerts (`ENGINE ECU`, `FUEL PRESS`, `OIL PRESS`, …) |

Plus the flight data the analytics need to know what the aircraft was doing: indicated and true airspeed, ground speed, barometric and GPS altitude, vertical speed, outside air temperature, density altitude, position.

### 2.3 Parameters not available in the log

The following exist in the ECU but do not appear in the logs. They are accessible only through B.U.D.S. at maintenance:

- Lane A / Lane B individual fault codes and status
- Injector pulse width per cylinder; ignition advance angle
- Wastegate (boost-control valve) position
- Manifold air temperature (on the CAN bus, not in the standard column set)
- The ECU's internal fault history

Throttle position — the quantity that determines ECO vs POWER mode — was on this list through Edition 0.4. It is still absent from G3X and AXIS SD-card logs, but the AXIS aircraft log carries it (§4).

This gap is a design constraint, not a footnote. The topic-admission criteria (§7.1) exclude any topic that needs one of these channels, and the app never infers them.

### 2.4 The dataset

| | |
|---|---|
| Aircraft | N117ZS, Sling TSi, Rotax 916iS, constant-speed propeller with an electronic governor (take-off setpoint 5,700 rpm) |
| Avionics | Garmin G3X Touch (GDU 460, GEA-24) to 5 October 2026; Garmin AXIS from 14 October 2026 |
| Logs | 128 files; 69 imported into 65 flights (4 flights carry a second import of the same flight); 59 not admitted (ground sessions and other skipped logs) |
| Flights by source | 50 G3X SD card, 3 Garmin Pilot export, 9 AXIS SD card, 3 AXIS aircraft log |
| Period | 8 April – 6 December 2026; engine hours 28.2 → 134.7 at the start of the last flight |
| Time | 101.7 h recorded, **81.6 h airborne**; median flight 48 min airborne, longest 293 min; 19 flights under 20 min airborne, 29 over an hour |
| Departures | 100 take-offs from 17 airports; home field KAWO (38 departures); a July cross-country to Oshkosh |
| Conditions | cruise OAT 1.6–24.1 °C (OAT bands: 52 mild, 8 cold, 1 warm, 0 hot; 4 flights with no cruise); cruise density altitude 421–15,506 ft (DA bands: 14 low, 32 moderate, 7 high, 8 very high); maximum altitude 15,066 ft |
| Fuel | 542 gal FADEC-integrated, 6.6 gal per airborne hour overall |
| Configuration events | Avionics changed between the flights of 5 and 14 October 2026. Propeller-controller configuration changed between the flights of 4 and 11 November, and again between those of 2 and 6 December |

Every figure in this paper comes from the stored analyses of these 65 flights, produced by the released engine (1.2.4) with its shipped defaults and **no filters applied**, or from one of three notebooks written for this edition in the owner's workspace (§11.3), which carry the code and the tables behind each number.

**Configuration events are a dimension of the data.** Full-power behaviour differs across the propeller-controller changes, and several channels differ across the avionics change (§2.5). This paper does not evaluate the controller changes. It treats them, like the avionics change, as dates: an analysis of full-power behaviour states which period it covers, and data from different configurations is not pooled without saying so. Unless stated otherwise, full-power results below are for flights to 4 November 2026.

**Single-aircraft caveat.** Every empirical number in this paper comes from one 916iS in one airframe. The topic register records every such finding as *E3 (916iS, 1 aircraft)*, and every topic is *Unverified* on the 912iS and 915iS until data from such an aircraft exists (§7.1).

### 2.5 What a logged channel is

A column in a log is a measurement that has passed through the avionics, and two avionics can log the same sensor differently. On this aircraft the difference is large for manifold pressure and it was found only because the same engine was logged by both.

In full-power segments to 4 November, rpm swings by the same amount on both sources (a median 180 rpm on 84 G3X segments, 175 rpm on 15 AXIS segments), so the engine's behaviour did not change with the avionics. Manifold pressure, for that same rpm swing, is reported very differently:

| Source | Segments | Median rpm swing | Median MAP swing | rpm–MAP correlation at zero lag | Best lag |
|---|---|---|---|---|---|
| G3X | 84 | 180 rpm | 1.7 inHg | 0.03 | 1 s |
| AXIS | 15 | 175 rpm | 5.0 inHg | 0.94 | 0 s |

![Manifold pressure at full power on G3X and AXIS logs](https://alchemygeek.github.io/Rotax9iSEIS/assets/paper/map-by-log-source.png)

*Figure 1. Manifold pressure at full power as each avionics logs it, flights to 4 November 2026. (a) Forty seconds of one segment from each source, chosen as the segment whose MAP swing is closest to that source's median (G3X 11 August, AXIS 16 October); MAP is shown about its median. (b) MAP swing against rpm swing for all 99 segments; the outlined markers are the medians of the table above.*

The AXIS logs a manifold pressure that moves with engine speed second by second. The G3X logs a smoothed, delayed version of it: about a third of the swing, one second late. The ECU's own power figure, which reaches both avionics over the same CAN bus, is the same at a given rpm on both; and a relation fitted between power, MAP and rpm on AXIS data (§7.5) fits G3X data to 1.35 points below 5,500 rpm, where the engine is steady, and to only 4.2 points in the take-off band, where it is not. What filtering the G3X applies is not known from the logs.

Three consequences follow, and they recur through this paper. A metric built on manifold pressure is not comparable across the avionics change without accounting for the source (§7.5). A comparison of "recent flights against the reference" that straddles a change of source can report a change in the engine that is a change in the logger (§10). And the logs are sampled at about 1 Hz, which limits what can be said about anything that cycles every few seconds: the period of the take-off cycle in §12 is what a 1 Hz log resolves, not a measurement of the true period.

Oil and coolant temperature do not show a source difference: in stable cruise within eight weeks either side of the avionics change, with OAT, power and airspeed accounted for, AXIS minus G3X is +1.2 ± 1.6 °F for oil and −0.8 ± 1.0 °F for coolant (28 cruise segments, 14 flights).

---

## 3. Operating Limits and How They Become Events

### 3.1 Engine profiles

Limits come from each engine's Rotax Operators Manual and live in an engine profile (`engines/<model>.json`) with the edition cited. The OM text is never stored in the repository.

| Profile | Source | Status |
|---|---|---|
| 916iS | OM-916 i/C24, Edition 0 / Rev. 1, December 2023 | VERIFIED |
| 915iS | OM-915 i A/C24, Edition 0 / Rev. 4, September 2022 | VERIFIED |
| 912iS | OM-912 i Series, Edition 2 / Rev. 2, September 2025 | VERIFIED — no manifold-pressure or EGT-split limit, as the OM defines none |

A "914iS" placeholder that existed earlier was removed: the Rotax 914 is a carburetted turbo engine, not an iS engine, and no such OM exists.

### 3.2 The 916iS limits (OM Chapter 2.1)

**Engine speed**

| Condition | Minimum | Maximum | Notes |
|---|---|---|---|
| Idle | 1,800 rpm | — | |
| Normal continuous | — | 5,500 rpm | |
| Takeoff (max 5 min) | — | 5,800 rpm | Time-limited |
| Boost pressure peak | — | 6,500 rpm | Max 1,990 hPa for 3 s only |

**Temperatures**

| Parameter | Min | Max | Notes |
|---|---|---|---|
| Oil temp — takeoff minimum | 50 °C / 122 °F | — | Must be reached before takeoff |
| Oil temp — normal | 50 °C / 122 °F | 120 °C / 248 °F | |
| Oil temp — optimal | 90–110 °C / 194–230 °F | | Below this risks condensation in the sump |
| Coolant temp | — | 120 °C / 248 °F | |
| EGT, per cylinder | — | 950 °C / 1,742 °F | |
| EGT split, fuel flow > 3 L/h | — | 200 °C / 392 °F | The cylinder-balance limit |
| EGT split, fuel flow < 3 L/h | — | 500 °C / 932 °F | Idle only |
| Manifold air temp | — | 50 °C normal, 80 °C extended | Not logged |

**Pressures**

| Parameter | Min | Max | Notes |
|---|---|---|---|
| Oil pressure, > 3,500 rpm | 2.0 bar / 29 psi | 5.0 bar / 72.5 psi | Outer figure 7.0 bar / 101.5 psi at cold start and warming up |
| Oil pressure, < 3,500 rpm | 0.8 bar / 11.6 psi | — | |
| Manifold / boost pressure | — | 1,800 hPa / 53.15 inHg | Peak 1,990 hPa for 3 s |
| Fuel pressure (rail, relative to MAP) | 2.9 bar / 42 psi | 3.2 bar / 46 psi | Outer figures 2.5 bar / 36 psi and 3.5 bar / 51 psi, acceptable for max 3 s after a power setting change |

**Other:** negative G −0.5 G for 5 s; critical altitude 15,000 ft; max operating altitude 23,000 ft; ECO/POWER threshold ≈ 97 % throttle position; single-lane operation always POWER mode.

The 915iS and 912iS profiles differ in a few values (912iS idle minimum 1,400 rpm; 915iS/912iS oil maximum 266 °F; 912iS oil-pressure minimum 12 psi below 3,500 rpm; MAP maximum 51.09 inHg on the 915iS, none on the 912iS). The app also checks bus voltage (11.5–14.5 V), which is not an OM limit: it is a 12 V installation check included because a charging fault shows there first.

### 3.3 From a reading to an event

A reading past a limit for one second is not an event. The 916iS profile's limits are checked under four rules that were found necessary on real data:

1. **Some excursions must last.** Idle minimum must persist 30 s (a brief dip during a throttle change is normal); the fuel-pressure figures 10 s at the minimum.
2. **Some limits are checked only when they make sense.** Low oil pressure, low and high fuel pressure and low voltage are not checked with the engine stopped (an engine-running gate at 1,000 rpm). Oil-pressure minimum is checked only once airborne; the oil-temperature-before-takeoff minimum from the takeoff roll on. Idle minimum is checked only after idle rpm has been reached once since engine start.
3. **Nearby excursions are one event.** An event ends only after the reading has stayed inside the limit for 30 s (the *merge gap*). A value that bounces across the line for two minutes is one two-minute event, not forty.
4. **Where the OM prints two figures, there are two levels.** For fuel pressure the OM gives 46 psi and, as acceptable for at most 3 s after a power setting change, 51 psi; for oil pressure 72.5 psi and, at cold start and warming up, 101.5 psi. A reading between the two figures is a **normal-range** event: reported at *info*, with both figures and the OM's own words, and never called an exceedance. Only a reading past the outer figure is an event at the limit's severity. An excursion into the band of 3 s or less raises nothing. This replaced, in engine 1.2.0, a set of per-phase minimum durations for fuel pressure that Edition 0.4 described: those had been tuned to hide readings the OM itself tolerates, and they under-reported on flights with frequent phase changes — a pattern-work flight with nine landings showed 0 % of its time above 46 psi while its raw samples sat at 46–49 psi throughout.

What remains is an event: time, phase, limit, level, duration and excess. Each limit carries the OM's own WARNING or CAUTION label; the labels help read the table and nothing else — the app never hides a caution, escalates a warning or decides on the pilot's behalf which deserves action (a program principle recorded in October 2026: the OM is the only predefined rule; the pilot overrides it through operations such as filters; the system's job is to say when something in those operations changed).

**These labels are the application's, not the cockpit's.** A CAUTION in SlingologyEIS is a label attached after the flight by comparing a logged channel with the OM's text. It does not mean the aircraft's crew-alerting system showed anything. The idle minimum is the clearest case: the application marks it on 28 of 65 flights, and the avionics on this aircraft have no rpm-related alert at all. An investigation into why the owner had never seen the "caution" found exactly this.

Why this matters: before phase awareness the low-voltage limit "fired" on half the flights — the fastest way to teach a pilot to ignore every alert. The limits are unchanged; what changed is knowing when a reading is *expected* to be out of range.

**Time at takeoff power.** The OM's two rpm rules were encoded wrongly in earlier toolkit versions: 5,500 rpm "continuous" raised a caution on every takeoff because it had no time allowance. Now a single rule owns the five-minute allowance: the longest continuous block above 5,500 rpm or 100 % power (with the same 30 s merge), an event past 300 s, a *close call* within 60 s of it. The rule is named by the engine profile — *Overboost* on the turbocharged engines, *Take-off power time limit* on the 912iS. The 5,800 rpm ceiling is a separate hard limit with no time allowance.

---

## 4. ECO / POWER Mode — Observed Once Throttle Position Is Logged

The 916iS FADEC runs two fuel/ignition maps: POWER (at and above about 97 % throttle position: enrichment, maximum performance, takeoff and climb) and ECO (below it: lean mapping, best economy, cruise and descent; available only with both lanes operating). The threshold is a *throttle-position* percentage, not an engine-power percentage. The G3X and AXIS SD-card logs carry engine power, not throttle position, and through Edition 0.4 the mode was therefore not detectable.

The AXIS aircraft log (§2.1) carries throttle position. Five flights have it (4, 11 and 17 November, 2 and 6 December 2026). Holding engine speed to one band, 5,350–5,500 rpm, and grouping samples by throttle position:

| Throttle position | Samples | ECU power | Fuel flow | Fuel flow per 100 points of power | Mean EGT |
|---|---|---|---|---|---|
| below 95 % | 27 | 73 % | 6.5 gal/h | 8.9 gal/h | 1,569 °F |
| 95 % | 953 | 76 % | 6.6 | 8.7 | 1,552 |
| 96 % | 39 | 84 % | 7.5 | 8.9 | 1,592 |
| 97 % | 40 | 86 % | 8.0 | 9.3 | 1,577 |
| 98 % | 21 | 87 % | 9.4 | 10.9 | 1,544 |
| 99 % | 85 | 89 % | 9.8 | 11.0 | 1,535 |
| 100 % | 1,422 | 93 % | 10.2 | 11.0 | 1,551 |

![Fuel flow per unit of ECU power against throttle position](https://alchemygeek.github.io/Rotax9iSEIS/assets/paper/eco-power-step.png)

*Figure 2. ECU fuel flow per 100 points of ECU power against throttle position, at 5,350–5,500 rpm, on the five flights with a throttle channel (2,587 samples). Dots are band medians, bars the interquartile range, n the samples in each band. The shaded band is the Operators Manual's stated ECO/POWER threshold.*

Fuel flow per unit of power is flat up to 96 % throttle while power rises from 73 to 84 %, so the ratio is not simply following power. Between 96 % and 98 % it steps up by about a quarter (8.8 to about 11.0 gal/h per 100 points), and mean EGT falls by about 55 °F between 96 % and 99 %. Both are the direction enrichment gives, and the step straddles the OM's stated threshold. The 97 % and 98 % bands hold 40 and 21 samples, so where exactly the step falls is not resolved; each band draws on four or five flights. Fuel flow here is the ECU's computed value, not a measured flow.

The same table shows what part throttle does to manifold pressure near full power: at 5,350–5,500 rpm, MAP falls from 42.8 inHg at 100 % throttle to 41.3 at 99 %, 40.0 at 98 % and 38.7 at 97 % — about 1.3 to 1.5 inHg per percent.

What this does not yet give is mode detection on a log without a throttle channel, which is most logs. If fuel flow per unit of power separates the two maps on its own, the mode could be inferred from channels every log has, and the cruise fuel-flow comparison that was retired as a topic (§7.7) could return on a sound footing. That is untested and is an open question (§15).

---

## 5. Automatic Flight Phase Detection and Log Admission

Manual phase labelling is excluded by design: the pilot never annotates a log. Everything else in the system — which part of a flight feeds which topic, when a limit is checked, whether an ENGINE ECU alert is expected — depends on the phase detector, so it is described here as built.

### 5.1 The detector

A state machine runs over smoothed signals (rpm, IAS, vertical speed, barometric altitude, power; 5–11-sample moving means so that one noisy reading cannot flip a phase), with dwell times before committing to a new phase.

| Phase | Entered when | Notes |
|---|---|---|
| PRE_START | log start | Avionics on, engine not running |
| ENGINE_START | rpm > 500 | |
| WARMUP | rpm 1,500–3,000 and IAS < 30 kt | A generous IAS ceiling: several real flights show a 10–25 kt IAS floor while parked (wind, pitot noise), and ENGINE_START has no other exit |
| TAXI | IAS > 5 kt from WARMUP | A run-up that drops back to idle without leaving the ground stays in TAXI |
| TAKEOFF_ROLL | rpm > 4,500, IAS < 60 kt, height above field < 50 ft | A turbocharged iS can spool from idle to full power within one 1 Hz sample; the gate is wide for that reason. A gusty run-up falls back to TAXI |
| CLIMB | IAS > 50 kt and VS > 200 fpm | The only gate that confirms lift-off |
| CRUISE | \|VS\| < 200 fpm sustained 60 s (45 s from DESCENT) | Exit at ±300 fpm held 3 s (hysteresis) |
| DESCENT | VS < −300 fpm | |
| APPROACH | low (< 500–1,500 ft above field, depending on the phase left) and slowing | Reachable from CLIMB only after climbing 800 ft clear of the pattern |
| LANDING_ROLL | rpm < 2,000, IAS < 30 kt, near the ground | |
| SHUTDOWN | rpm < 500 | Can return to ENGINE_START (a restart) |

**Field elevation** is estimated from barometric altitude while stationary before takeoff — no user entry — and re-anchored wherever the aircraft is next detected on the ground (sustained IAS < 30 kt with rpm < 2,000 for 10 s, which cannot happen in flight). Without that, flights landing at a higher field than they left (eleven in this set, 107–3,422 ft higher) stayed in DESCENT or APPROACH through roll-out, taxi and shutdown, and multi-leg logs could not detect the next takeoff.

Three further fixes came from real flights that had collapsed into one TAXI or ENGINE_START phase; each was made under a regression rule (snapshot every log's phases, metrics and exceedances before the change, compare after, confirm every difference is intended) that is now mandatory for any change to a detection heuristic.

**Known limitation** (backlog S2): LANDING_ROLL exits only to TAXI or SHUTDOWN, so a touch-and-go misclassifies every later circuit (stop-and-goes and go-arounds are handled). A second limitation described in Edition 0.4 — an airborne phase label running on through the taxi-in after landing — was fixed in engine 1.2.3: an airborne phase or the landing roll now ends on indicated airspeed and GPS ground speed, not on rpm, and an engine stop from an airborne state goes straight to shutdown.

### 5.2 Which phases feed what

- Cylinder balance (spread and per-cylinder deviation): **cruise only**, where the engine is settled and the cylinders can be compared fairly.
- Turbo boost at takeoff: **takeoff roll** at ≥ 5,500 rpm.
- Time at takeoff power: every second above the threshold, any phase.
- Oil and coolant peaks: the whole flight.
- ENGINE ECU runs: sorted by phase into expected (start, lane check, shutdown) and not expected (ground with the engine running, in flight).
- Phase-aware limit checks: §3.3.

A short flight, a pattern session or a flight that never settled may have no cruise; the cruise-based cards then say *unavailable: no cruise detected* rather than reporting a number from a few seconds of level flight (4 of the 65 flights).

### 5.3 Log admission

Every discovered file is classified once, when first seen, by one classifier shared by the CLI loader, the folder scan and drag-and-drop import, so the three cannot disagree:

1. **Ground session** — no row lands in an airborne phase (CLIMB, CRUISE, DESCENT, APPROACH, LANDING_ROLL). TAKEOFF_ROLL deliberately does not count: TAXI → TAKEOFF_ROLL fires on rpm alone, and only CLIMB's altitude-gain gate confirms lift-off. The case that proved it was a ground run-up on 6 July that pushed rpm past 4,500 with the altitude flat. This rule replaced an earlier proxy (rpm > 3,000 and IAS > 30 kt for ≥ 3 min); on the 54 files then available the two agreed exactly.
2. **Short flight** — total airborne time under 10 minutes (configurable). Aimed at three-minute circuits, not at a twelve-minute hop. No log in the current set trips it.
3. **Corrupt log** — a time gap of more than 5 minutes inside one session, evaluated on the 1-second grid so AXIS's routine 2 s holes never count.

Skipped logs are recorded with the reason, listed under *Skipped* in the app with a read-only preview, and can be included by the pilot; the override is permanent and survives rescans. Duplicate exports of the same flight (the same G3X session copied from the SD card and exported from Garmin Pilot) are identified by a content fingerprint and collapse to one. A file the loader cannot read is listed as *Unreadable* with the reason and never stops the other logs. On the current set: 128 files, 69 imported into 65 flights, 59 not admitted.

A separate, pilot-only tier keeps an admitted flight out of the *reference* (§6) without removing it from the workspace — for a flight after maintenance, a known bad probe, a ferry flight flown very differently from the norm. Exclusion needs a reason and is a Journal decision.

---

## 6. Two Layers: What Rotax Says and What Is Normal for This Aircraft

The analysis is built in two layers, and keeping them apart is the design's central decision.

**Layer 1 — the engine profile: what Rotax says.** One per engine type, from that engine's OM, every limit cited. It answers *did anything go outside the manufacturer's limits* and is the same for every aircraft with that engine (§3).

**Layer 2 — the aircraft model: what is normal for *this* aircraft.** Learned only from that aircraft's own flights: baselines, trends, the takeoff-MAP model, the usual hottest cylinder. It answers *is this flight different from how this engine usually behaves*. No number learned from one aircraft is applied to another. Two 916iS engines in two Sling TSis will not run the same oil temperature on the same day — cowling, baffling, oil cooler, probe placement, the individual engine shift the numbers by more than the changes the system is trying to detect — so a fleet-wide "normal" would hide exactly the changes that matter.
**A third anchor.** Besides the OM and the aircraft's own history, this edition uses a third kind of reference: a physical relation measured on the aircraft, such as full-throttle manifold pressure against engine speed (§7.5). It differs from a baseline in an important way. A baseline learns whatever the aircraft does and calls it normal; a behaviour that has been present since the first flight is, to a baseline, the reference. A physical relation can say that a pattern is there at all.

### 6.1 The reference

For each tracked metric the reference is the mean and standard deviation across the aircraft's **other** flights. "Other" is literal: a flight is left out of its own reference (leave-one-out), so one unusual flight cannot make itself look normal. On the 23-flight dataset of Edition 0.3, self-inclusion changed four borderline results (z between 1.8 and 2.1, always damped).

A flight is flagged when a metric sits more than **z = 2.0** standard deviations from its reference (the *outlier z-threshold*, roughly the outer 5 % of the aircraft's own history), once at least **n_min = 10** other comparable flights exist; below that the card shows the number with *still building*. One number, two consumers: the same threshold rings outlier points on Trends charts and fires the baseline-deviation insight, so "unusual" means the same thing everywhere.

**Minimum detectable change.** The practical consequence of a baseline anchor is that the smallest change a trigger can separate from flight-to-flight noise is about 2 SD of the metric. This *MDC* is now an admission criterion (§7.1): a topic whose mechanism implies a change smaller than its MDC needs conditioning before it is shown.

### 6.2 Stratification by conditions

Every cross-flight comparison assumes the flights are comparable. They are not by default: density altitude and outside air temperature both affect engine behaviour independently of anything mechanical, and they affect different things.

- **Density altitude** is the right single normaliser for *performance* quantities — power at a throttle setting, manifold pressure, true airspeed from indicated: two flights at the same DA present the engine with the same oxygen.
- **Outside air temperature** is separately needed for *thermal* quantities — EGT, oil and coolant temperatures — because the ambient air is simultaneously the cooling medium for the intercooler, oil cooler and radiator. A hot-and-high flight and a cold-and-low flight can share a DA and have different cooling margins.
- **Stratification is preferred over invented correction formulas** where no OM reference exists.

Bands as implemented: OAT cold < 5 °C, mild 5–20, warm 20–30, hot > 30; DA low < 2,000 ft, moderate 2,000–5,000, high 5,000–9,000, very high > 9,000. Thermal metrics (spread, per-cylinder deviations, oil and coolant peaks) use the OAT band; cruise fuel figures and the takeoff-MAP limit metric use the DA band; event counts and climb rates are not stratified.

Since engine 0.25.0 stratification is no longer display-only: the baseline-deviation insight compares a flight against the leave-one-out reference of its **own band** when that band has at least n_min other flights, falling back to all flights otherwise, and the message says which (*2.1 std devs above your other mild flights, n = 47* vs *above all your flights, n = 57*). This removed seasonal false positives — a hot-day oil peak standing out against a reference that included winter flights — and made the insights agree with the stratified Trends view. The cost, accepted deliberately, is that per-band samples are smaller: on this dataset 52 of 61 cruise flights are *mild*, so the cold, warm and hot bands fall back to the unstratified reference.

### 6.3 Trends over engine hours

Besides *is this flight unusual*, the reference answers *is this metric drifting*. A straight line is fitted to each metric against engine hours across all flights; a trend is reported — and a trend insight fires — only when the line explains at least half the variation (**R² ≥ 0.5**) and there are at least ten flights. Below that gate no line is drawn and no insight fires; a weak trend is not reported as if it were strong. The gate has not yet been cleared by any metric on N117ZS (§7.2).

---

## 7. Analytics Topics

### 7.1 Admission: why these topics and not others

Edition 0.3 listed fourteen "agreed topics" that had grown bottom-up as modules were built where gaps were found. In October 2026 the set was audited against seven written criteria (Spec 10), and each topic now has a written case for existing, an evidence grade, and a status per engine. The criteria:

| # | Criterion | Test |
|---|---|---|
| A1 | Observable | Every input channel is in the standard log and the phases it needs occur on a typical flight (rules out anything needing throttle position, lane status, injector data) |
| A2 | FADEC-relevant | The question still means something when the ECU controls mixture, injection and ignition (rules out ROP/LOP, peak-EGT, FEVA) |
| A3 | Anchored | At least one anchor — OM limit, personal baseline, empirical model, or classification rule — and the analysis line states it |
| A4 | Mechanism | Names what it detects and grades the evidence: E1 manufacturer, E2 established engineering practice, E3 observed in this project's data (always with engine type and aircraft count), E4 hypothesis. **Admission needs E1 or E2**; E3 alone shows a pattern exists, not what it means |
| A5 | Actionable | A pilot or mechanic does something different when it fires; "interesting" is not an action |
| A6 | Distinct | No other topic or limit fires on the same signal; two cards for one event is a defect |
| A7 | Discriminating | For baseline and model anchors, the measured MDC is below the change the mechanism implies, within the comparison scope actually used |

Two consequences of A6 shape what the pilot sees. **Every event is reported once**, by the *Operators Manual limits* topic, whatever its source (an OM limit or a classified CAS alert); a topic that references a limit — oil peak, coolant peak, time at takeoff power, ENGINE ECU — states it in its analysis line and mirrors the badge but never emits a second insight. And **planning numbers are not topics**: cruise nm/gal, cruise fuel flow and fuel burned are mostly wind, weight and the pilot's choice of power, so they appear as *flight facts* in the flight header (alongside the lane-check result) with no insight and no trend.

The register as of this edition, for the 916iS:

| Topic | Question | Anchor | Status | Trends panel |
|---|---|---|---|---|
| Cylinder balance (EGT spread) | Are my cylinders burning evenly? | OM split limit · baseline · trend | Admitted | Cylinder balance |
| Cylinder EGT deviation | Is any one cylinder drifting from the others? | baseline · trend, per cylinder | Admitted (Spec 08) | Cylinder balance |
| Hottest cylinder (rank) | Has the usually-hottest cylinder changed? | classification | Admitted — insight retired, rank kept as context | — |
| Oil temperature peak | Did oil get hotter than usual? | OM limit (referenced) · baseline | Admitted | Thermal |
| Coolant temperature peak | Did coolant get hotter than usual? | OM limit (referenced) · baseline | Admitted | Thermal |
| Time at takeoff power | Did I stay at takeoff power too long? | OM limit (referenced) · close-call margin | Admitted | Boost / power |
| Turbo boost at takeoff | Is the turbo making expected boost? | empirical model | Admitted (not on the 912iS) | Boost / power |
| Engine computer alerts in flight | Did the FADEC report a fault in flight? | classification | Admitted (provisional) | per-alert event panel |
| Operators Manual limits | Did anything go outside an OM limit? | all OM limits | Admitted — owner of events | per-limit event panels |
| Climb thermal rate | — | baseline | **Research** (fails A7) | context strip |
| Oil/coolant ratio, EGT4 elevation, flight-phase mix, cruise efficiency, cruise fuel flow | — | — | **Removed** | — |

On the 912iS and 915iS every applicable topic is *Unverified*: the same analysis runs, the card says it has not yet been validated on that engine, and it becomes Admitted when data from such an aircraft passes A7. The whole register is re-audited when the flight count doubles, before each edition of this paper, and whenever data from a new aircraft or engine type arrives.

### 7.2 Cylinder balance

On a FADEC engine the four cylinders should behave as a matched set: the ECU gives each the fuel and spark it intends, so a cylinder that drifts from its neighbours is reporting on an injector, plug, coil or probe — not on how the engine was leaned. Two measurements, both in cruise:

- **Spread** — hottest minus coolest cruise EGT — the one-number summary and the OM-limited quantity (392 °F above 3 L/h fuel flow).
- **Deviation** — each cylinder's cruise EGT minus the mean of the other three — the diagnostic version: which cylinder moved, which way. The four deviations sum to zero, so when one moves the others appear to move the other way; the insight names the cylinder whose change is largest. Admission evidence E2 (lean cylinder runs hot → injector; cooler → ignition or plug; erratic → probe), with Spec 08 as the topic spec.

The earlier toolkit assumed cylinder 4 is hottest ("typical for the 916iS — turbo exhaust proximity"). That assumption is not universal (installation, individual engine, probe insertion all shift it), so the app now **learns** the usual hottest cylinder per aircraft — one cylinder winning ≥ 70 % of ten or more flights by a clear margin — with the engine profile's expectation (cylinder 4 on the turbo engines, none on the 912iS) as a prior until then.

**Findings, Edition 0.5 (n = 65):**

| Metric | Mean ± SD | Range | MDC (2 SD) |
|---|---|---|---|
| EGT spread, cruise mean | **60.6 ± 5.5 °F** | 45.3–70.2 | 11.0 °F |
| Cyl 1 deviation | −31.5 ± 5.3 °F | −40.8 to −14.0 | 10.6 |
| Cyl 2 deviation | −9.6 ± 6.0 °F | −25.5 to +10.2 | 11.9 |
| Cyl 3 deviation | −6.7 ± 3.9 °F | −16.9 to +0.6 | 7.9 |
| Cyl 4 deviation | **+47.8 ± 5.2 °F** | +28.9 to +58.2 | 10.5 |

- **Hottest cylinder: cylinder 4 on 65 of 65 flights**, by a margin over the next cylinder of 14.0–50.4 °F (mean 39.5). Rank order 4-3-2-1 on 36 flights, 4-2-3-1 on 27, 4-3-1-2 on two; the hottest-cylinder-changed condition has never fired.
- **Spread trend: +0.105 °F per engine hour, R² 0.39** over 65 flights (Edition 0.4: +0.118 °F/h, R² 0.42, n = 58; Edition 0.3: +0.22 °F/h, R² 0.30, n = 23). The direction has been consistent through four editions; R² has not cleared the 0.5 reporting gate, so no trend insight has fired.
- **A slow drift, not a recent step.** Edition 0.4 reported the spread's recent window as 5 °F wider than its reference and called it "the one to watch". An investigation in November (§11.3) put that in context: monthly means rise from 54.6 °F in April to about 65 °F in October and November; the G3X-only trend, extrapolated to the AXIS flights' hours, predicts their mean within 1.4 °F (66.0 predicted, 64.6 observed), so the avionics change does not explain it; the hot-to-cold order has not changed; and the widening is carried by cylinder 4 (+0.07 °F/h) moving away from cylinders 1 and 2. Trends' shift flag for the spread then **cleared on 7 December**, at 134.7 hours, while the drift continues. That is not a contradiction. A shift detector compares a short recent window with a reference that keeps rolling forward; a steady drift is absorbed into the reference and the flag clears. The trend line and the shift detector are different instruments, and a slow change needs the first.
- **Cylinder 2 now carries the recent shift** in Trends: its deviation averages −14.1 °F over the last seven flights against −9.1 °F for the reference (z = −2.3).
- No EGT maximum or EGT split limit has ever been approached (highest spread 70 °F against 392 °F).

![Cruise EGT spread against engine hours](https://alchemygeek.github.io/Rotax9iSEIS/assets/paper/egt-spread-trend.png)

*Figure 3. Cruise-mean EGT spread per flight against engine hours, 65 flights, by log source. The line is the least-squares trend over all flights (+0.105 °F per engine hour, R² 0.39); the dotted line marks the change of avionics.*

### 7.3 Oil and coolant temperature peaks

OM limit 248 °F for both (E1). Each topic compares the flight's peak with the aircraft's usual peak in the same OAT band; the limit itself belongs to the limits topic (§7.1).

**Findings, Edition 0.5 (n = 65):**

| Metric | Mean ± SD | Range | OM limit | Exceedances | r with airborne time | r with cruise OAT |
|---|---|---|---|---|---|---|
| Oil peak | **199.3 ± 12.8 °F** | 169–225 | 248 °F | 0 | 0.63 | 0.09 |
| Coolant peak | **179.2 ± 8.4 °F** | 161–198 | 248 °F | 0 | 0.36 | 0.45 |

- The headroom is large: the hottest oil peak (225 °F) sits 23 °F under the limit, the hottest coolant peak (198 °F) 50 °F under it.
- **The two peaks follow different things.** The oil peak goes with how long the flight was (r = 0.63 with airborne time) and hardly at all with outside air temperature (r = 0.09). The coolant peak goes with outside air temperature (r = 0.45) more than with flight length (r = 0.36). 19 of 65 flights are under 20 minutes airborne and never reach thermal equilibrium.
- **The lower peaks since October.** Trends ranks both peaks as lower in the recent window (§10): coolant 165.6 °F against 180.8 °F, oil 184.6 °F against 201.1 °F. Edition 0.4 put an earlier, smaller version of this down to shorter flights. Three investigations since have separated the two. For coolant, outside air temperature accounts for it: across full-power climb segments coolant temperature rises 1.68 °F per °C of OAT, and with that relation fitted on earlier flights the recent ones sit 2.2 °F below it, inside its scatter. For oil, OAT does not account for the drop in climb (6.1 °F below the same kind of relation). One notebook attributed the oil difference to the change of avionics. A direct check does not support that: in stable cruise either side of the change, with OAT, power and airspeed accounted for, the two sources agree to +1.2 ± 1.6 °F (§2.5). The recent flights were also flown at higher cruise airspeed and power than the autumn G3X flights, which has not been tested as the cause. The oil-peak change is therefore unexplained rather than explained away, and it is in the direction of more margin.
- **The optimal band is rarely reached.** The OM gives 90–110 °C (194–230 °F) as the range below which condensation water can form in the lubrication system, and requires 100 °C (212 °F) to be reached at least once a day (OM page 2-5). Peak oil temperature reached 212 °F on 12 of 65 flights and on 9 of 47 flying days: 9 of the 29 flights over an hour, none of the 19 under 20 minutes. The aircraft's maintenance records hold two laboratory oil analyses, at 73 and 118 engine hours (50 and 45 hours on the oil); each reported 0 % water, so there is no sign so far that condensation is accumulating. On N117ZS oil temperature is below 194 °F for **91.6 ± 12.3 %** of flight time, and the share is higher on colder days (r = −0.54 with cruise OAT). The metric is computed but has no topic yet; it is candidate C1 in the register.

**Oil/coolant ratio — removed.** Edition 0.3 reported an oil/coolant peak ratio of 1.10 ± 0.04 as "a signature of thermal health". It was dropped under the audit for two reasons: a ratio of two temperatures on an interval scale has no physical meaning (the same flight gives a different ratio in °C, and an equal rise in both moves it), and the mechanism was unsourced. Its very low CV reflected the ratio compressing the data, not a stable signal. A better form — the cruise-phase mean of the simultaneous oil − coolant difference, 19.9 ± 2.6 °F over 47 flights, MDC 5.1 °F — is discriminating and physically interpretable (oil-cooler effectiveness vs radiator effectiveness), but whether the oil–coolant relationship is an established health indicator in Rotax or engine-monitoring practice is unknown, and admitting it ahead of that answer would repeat the original mistake with a better number. It is candidate C5, Proposed, with the measurements above as its starting data.

### 7.4 Time at takeoff power

Operational class; the OM's five-minute allowance at takeoff power (E1); the action is throttle discipline — reduce to climb power once safely airborne.

**Findings, Edition 0.5 (n = 65):**

- **One exceedance:** 23 April (KTOA → KACV), longest block **389 s** against 300 s. Confirmed cause: ATC workload before the throttle was reduced.
- **One close call:** 27 May (KSFF departure), 274 s — 26 s under the limit.
- 63 of 65 flights ≤ 240 s. Mean longest block 67 s, median 57 s.
- The exceedance is an ordinary event owned by the limits topic; the *Time at takeoff power* card references it and keeps what only it can report — the close call and the time-in-regime context.

### 7.5 Turbo boost at takeoff — the model, and what it is fitting

Under-boost at full power points to the turbo, wastegate or an intake leak (E1: OM reference MAP and air-supply guidance); over-boost is usually worth a sensor check. Rather than a single OM reference point, the app fits the aircraft's own takeoffs: rows with phase TAKEOFF_ROLL and rpm ≥ 5,500 on the first real departure of a flight; the median manifold pressure of those rows; features pressure altitude and OAT; ordinary least squares. The tolerance is twice the leave-one-out residual spread, and a fitted-range guard withholds the judgement when a takeoff lies outside anything the model was fitted on.

That is the topic as built, and this edition does not change it. What follows is an analysis of what the model is fitting, done for this edition from the Garmin logs alone.

**The boost ramp.** At full throttle, manifold pressure on this engine is not one value across the take-off band. Fitted on AXIS samples from 14 October to 4 November 2026 (951 samples from 8 flights; full throttle taken as throttle position ≥ 99.5 % where it is logged, and as rpm ≥ 5,550 elsewhere):

| Quantity | Value | Fit uncertainty |
|---|---|---|
| Plateau MAP at sea level, 15 °C | 43.40 inHg | ± 0.11 |
| Knee | 5,539 rpm | ± 5 |
| Slope above the knee | 2.59 inHg per 100 rpm | ± 0.05 |
| Altitude term | +0.081 inHg per 1,000 ft | ± 0.034 |
| OAT term | +0.084 inHg per °C | ± 0.008 |
| Residual | 0.63 inHg rms | |

Below about 5,540 rpm, full-throttle MAP is flat; above it MAP rises with engine speed across the take-off band. The relation holds on data it was not fitted on: 1,007 full-throttle samples below the knee from three later flights sit within 0.23 inHg rms of it. The uncertainties are those of the fit and are optimistic, since consecutive 1 Hz samples are not independent. Where the ramp stops rising is not fitted. The Operators Manual gives target manifold pressures, for 25–35 °C, of 1,480 mbar (43.7 inHg) at 5,500 rpm and 1,690 mbar (49.9 inHg) at 5,800 rpm (OM page 2-4): flat-then-rising is the documented behaviour, and the fitted plateau is within about 1 inHg of the manual's 5,500 rpm figure, on a different temperature basis.

![Full-throttle manifold pressure against engine speed](https://alchemygeek.github.io/Rotax9iSEIS/assets/paper/boost-ramp.png)

*Figure 4. Full-throttle manifold pressure against engine speed on AXIS logs, 14 October to 4 November 2026, moved to sea level and 15 °C with the fitted altitude and OAT terms. The fit uses 951 samples from 8 flights; the 597 at or below the 5,700 rpm take-off setpoint are drawn. Open markers are full-throttle samples at 5,350–5,500 rpm from three later flights, not used in the fit.*

**A power relation.** On AXIS samples at 5,300 rpm and above (5,407 samples, 12 flights), the ECU's power figure follows

power % = −86.24 + 2.139 × MAP (inHg) + 0.01584 × rpm − 0.216 × (OAT − 15 °C) − 0.103 × pressure altitude (1,000 ft)

to 1.13 points rms, and 1.27 points when each flight is predicted from the others. Together with the ramp this says how steeply power rises with engine speed: about 1.6 points per 100 rpm below the knee and about 7.1 points per 100 rpm above it. From the knee to the propeller's 5,700 rpm setpoint, full-throttle MAP rises about 4.2 inHg and power about 11.5 points.

**What the model is fitting.** The capture is a median over a short window that begins as rpm passes 5,500 — below the knee — and ends at lift-off with rpm at or near the setpoint, on the ramp. Where the median rpm of that window falls decides how much of the ramp the captured MAP includes. Across the 58 flights with a capture (51 G3X, 7 AXIS):

| Model of take-off MAP | R² | Residual SD | Added term |
|---|---|---|---|
| As built: pressure altitude + OAT | 0.64 | 0.83 inHg | |
| + median rpm of the capture | 0.84 | 0.56 inHg | 1.74 ± 0.21 inHg per 100 rpm |
| + log source | 0.71 | 0.75 inHg | AXIS +1.10 ± 0.31 inHg |
| + median rpm + log source | 0.90 | 0.45 inHg | 1.72 ± 0.17 per 100 rpm; AXIS +1.04 ± 0.19 inHg |

The as-built row reproduces Edition 0.4 (R² 0.64, residual 0.84 inHg), and the capture itself is reproduced exactly from the samples. More than half of what the model leaves unexplained is where engine speed sat during the capture. With that accounted for, flights logged by the AXIS read about 1 inHg higher than flights logged by the G3X, which is the direction §2.5 predicts: the G3X's smoothed, delayed MAP is still catching up during a capture that lasts a median 14 seconds.

![Captured take-off MAP against model predictions](https://alchemygeek.github.io/Rotax9iSEIS/assets/paper/takeoff-map-model.png)

*Figure 5. Captured take-off manifold pressure against what a model predicts, 58 flights (51 G3X, 7 AXIS). (a) The topic as built: pressure altitude and OAT. (b) With the median engine speed of the capture window and the log source added. The grey line is equality.*

A static propeller does not explain the scatter. On take-off rolls to 4 November, rpm first reaches 5,500 at a median indicated airspeed of 27 kt, and from the 20–30 kt band on its median is at or near the 5,700 rpm setpoint: the capture samples a governing propeller.

**Reading the topic in the light of this.**

- *Edition 0.4's top-ranked Trends change is largely a change of logger.* It reported recent takeoffs making about 0.8 inHg more boost than the model predicts. The window in which Trends now reports that shift (−0.91 inHg against a reference of +0.12; a negative residual means more boost than predicted) begins at the first AXIS flight, and the source term above is about the same size. It is not purely the logger: the last three September flights, all G3X, already sit at −0.8 to −1.3 inHg. Seven AXIS captures, all from October and November, cannot separate source from season with certainty.
- *A single-flight insight from this topic is weak evidence about the turbocharger.* A takeoff whose capture window sat high on the ramp reads as over-boost, and one that sat low as under-boost, with nothing changed in the engine.
- *The topic produces no value on some flights.* Five of the last seven flights have no capture. On the most recent, the take-off roll stayed below the 5,500 rpm the capture requires.

Candidate forms of a better turbo-health observable are listed as open questions (§15). Whether to change the topic is a design decision outside this paper.

### 7.6 Operators Manual limits — events and what recurs

The limits topic owns every event. On the 65 flights, with no filters:

| Rule | Level | Events | Flights | Excess (median / max) | Duration (median / max) | Reading |
|---|---|---|---|---|---|---|
| Fuel pressure, 46 psi with outer figure 51 psi | normal range (info) | 397 | **65 / 65** | 1.2 / 4.6 psi | 108 s / 2 h 35 min | A manifold-referenced reading regulated to about the 46 psi figure (below) |
| Fuel pressure beyond 51 psi | limit | 0 | 0 | | | |
| Idle rpm 1,800 min | limit | 47 | **28 / 65** | 40 / 110 rpm | 49 / 188 s | A steady idle floor near 1,780 rpm (below) |
| Take-off power time limit (300 s) | limit | 1 | 1 / 65 | 89 s | 389 s | Real (§7.4) |
| Bus voltage 11.5 V min (not an OM limit) | limit | 2 | 2 / 65 | | 13 / 24 s | Start and shutdown signature (below) |
| Temperatures, EGT maxima and split, MAP, oil pressure, fuel-pressure minimum, voltage maximum | | 0 | 0 | | | |

The engine-speed maximum is not tabulated in this edition; take-off rpm behaviour is treated in §12.

A limit that fires on nearly every flight tells the pilot nothing about *this* flight, whatever its OM basis. Edition 0.4 described how each such limit was classified by its fingerprint in the data: encoded wrongly (ours to fix in the profile), a phase or artefact gap (ours to fix with a gate), a persistent and stable property of the aircraft (the pilot's to handle with a filter, watched by the change monitor), or unexplained (research). Two principles from that work still hold and are enforced by tests: a nominal synthetic flight following OM procedures must raise **zero** events on every profile, and **a limit fix must trace to the OM, Rotax documentation or sensor physics — never to clearing a test**. A limit is never removed or demoted for firing often.

Three of Edition 0.4's readings have since been investigated and changed.

**Fuel pressure is a manifold-referenced reading, not a sender that reads high.** Edition 0.4 counted 175 fuel-pressure "exceedances" on 48 of 58 flights and attributed them to a sender offset of 0.9–1.6 psi. Two things have changed. First, the OM prints two figures (§3.3), and every one of these readings lies between them: with the two-level rule there are 397 normal-range readings on 65 of 65 flights and none beyond 51 psi. Second, the logged value does not behave like an absolute rail pressure. Across 561 segments in four conditions:

| Condition | Segments | Median MAP | Median fuel pressure |
|---|---|---|---|
| Idle (taxi, rpm < 2,200) | 245 | 19.5 inHg | 47.2 psi |
| Stable cruise | 114 | 37.5 | 45.5 |
| Governed climb | 101 | 43.5 | 46.3 |
| Full power | 101 | 48.0 | 46.4 |

![Fuel pressure against manifold pressure](https://alchemygeek.github.io/Rotax9iSEIS/assets/paper/fuel-pressure-vs-map.png)

*Figure 6. Segment-median fuel pressure against segment-median manifold pressure, 561 segments from four conditions on 65 flights (segment counts in the key). Solid line: least-squares fit, −0.053 psi per inHg. Dashed line: what an absolute rail-pressure reading would show with a regulator holding a fixed pressure above the manifold, drawn from the idle median. Dotted lines: the Operators Manual's 46 and 51 psi figures.*

Manifold pressure ranges over about 28 inHg (about 14 psi) and fuel pressure over less than 2 psi: −0.05 psi per inHg of MAP, where a gauge reading absolute rail pressure with a regulator holding a fixed pressure above the manifold would show +0.49. The reading is the same on both avionics. The logged value behaves as the pressure *above* manifold pressure, regulated to about the OM's 46 psi figure — so it sits on that figure by design and crosses it constantly. An investigation of the owner's question about these readings reached the same place by another route: 99.9 % of engine-running time lies inside the 42–50 psi band the cockpit gauge is configured to show as normal. Confidence is moderate, because the logs carry no absolute pressure to compare with; what the channel measures is a question for the avionics installer.

**The idle minimum is a steady floor.** Rpm is below 1,800 for 30 s or more on 28 of 65 flights. An investigation found a stable plateau, not a hunt: a median idle minimum of 1,790 rpm on both avionics, moving with power at zero lag, with a prominent cycle in 5 of 166 idle segments, unchanged across the season. It is consistent with an idle setting slightly below the OM figure, which is a question for a mechanic; the logs cannot show the adjustment history.

**The low-voltage events are the start and shutdown signature.** Edition 0.4 listed two low-voltage events as "artefacts to confirm". An investigation found the same signature on 25 of 63 flights then on file, always at engine start or shutdown and never in flight; only two became events because the limit is gated at 1,000 rpm and on those two rpm was briefly above it while voltage was still rising or already falling.

### 7.7 Flight facts

Shown in the flight header, never judged: fuel burned (FADEC-integrated), cruise nm/gal, mean cruise fuel flow, lane-check result, and — since engine 1.1.0 — the route resolved from GPS, local times, and take-offs and landings. On the dataset: 542 gal over 81.6 airborne hours; cruise efficiency 18.9 ± 1.5 nm/gal (n = 51, 15.5–22.7); cruise fuel flow 6.4 ± 0.5 gal/h (5.5–7.5).

**Why these are not topics** (Spec 10 §4.2): nm/gal integrates ground speed, so a headwind looks like an efficiency loss — the dominant term is wind, not the engine; and at a given power and DA the FADEC sets fuel flow from its own map, so a blended comparison mostly reports the pilot's choice of power, and may mix the ECO and POWER maps (§4). Both were topics in Edition 0.3 (cruise efficiency "decreasing — worth watching" at the time, a trend the data could not support). A power-% × DA fuel-flow model (backlog A7) is the route back, entered as research — with the caveat that on a FADEC engine it may mostly reflect the ECU's map and be more useful for ECO/POWER inference than as a wear indicator.

**Fuel quantity sensors.** The Sling TSi's float-type tank senders are attitude-sensitive; instantaneous quantity readings are not usable for consumption. FADEC flow integration is the consumption signal, used directly and uncalibrated; tank deltas serve only as a plausibility check. Calibrating FADEC flow against pump receipts was built in an early version and deliberately removed: for an aircraft fuelled full-to-full, gallons added at the pump already equal true consumption since the previous fill, and no log-dependent step is needed.

### 7.8 Topics removed or sent to research

- **Climb thermal rate** (Edition 0.3 §6.7) — Research. The mechanism is sound (cooling capacity at high power and low airspeed, E2) and the physical effect is confirmed: oil-temperature rise rate climbs from +0.1 °F/min in gentle climbs (200–500 fpm) through +2.2 (500–1,000 fpm) to +6.2 °F/min in aggressive climbs (≥ 1,000 fpm). But within-bucket noise exceeds the effect (aggressive-climb MDC 14.8 °F/min); start-of-climb oil temperature explains almost nothing (r = −0.18). On the full set the overall rate is 1.4 ± 3.9 °F/min (n = 65, MDC 7.8). The metrics are still computed (CLI, notebooks, a context strip on the Thermal panel), no card is shown, and re-admission needs a predictor this data does not yet have — climb duration, power, OAT, or a rate over a fixed altitude band.
- **Hottest-cylinder-changed insight** — retired (D4): with cylinder 4 leading by a median 40 °F, another cylinder can only overtake it after a relative movement of ~55 °F, by which point the per-cylinder deviation insight (MDC ~10 °F) has long fired. The rank stays as context on Trends and is named in the deviation insight when it changes.
- **EGT4 elevation** — removed as redundant with the cylinder-4 deviation (D3). **Flight-phase mix** — removed; it described the mission, not the engine. **Oil/coolant ratio** — removed (§7.3). **Cruise efficiency and cruise fuel flow** — flight facts (§7.7).

---

## 8. ENGINE ECU — Classification and a Corrected Finding

The string `ENGINE ECU` appears in the CAS column of every log from the first row, before engine start, and recurs through the session. Edition 0.3 reported, after a correlation study across 23 flights, "four genuine in-flight ENGINE ECU events … consistent with intermittent CAN communication", one of them with `OIL PRESS` co-active, and recommended a B.U.D.S. fault-log read and a wiring check. **That finding is withdrawn.** The classifier behind it labelled a run IN_FLIGHT whenever it was not power-up, shutdown or a lane check; it never tested for flight. Reviewed against the raw logs, the four runs were a 1 s blip 2.5 minutes after power-on at 1,720 rpm, a 1 s blip on the ground at 1,770 rpm, a 1 s blip at 510 rpm with 2 psi oil pressure — the engine catching, which is where the `OIL PRESS` co-activity came from — and a 5 s run that was the log ending as the engine was cut. Four single-aircraft maintenance recommendations were built on a classifier defect; the register now grades the topic's E3 evidence as absent, and the help text carries no aircraft-specific wiring guidance.

### 8.1 Classification as built (Spec 01 §8.6)

Contiguous `ENGINE ECU` rows form a run; runs closer than 5 s merge; runs shorter than 3 s after merging are **sub-threshold blips**, counted for data quality but never events — at 1 Hz a single-row token is indistinguishable from a sampling artefact. Classification is by the flight phase the run overlaps, with no private rpm, IAS or voltage heuristics:

| Class | Phases | Meaning |
|---|---|---|
| GROUND_START | PRE_START, ENGINE_START, WARMUP | Avionics boot, RS-232 fallback, the engine catching. Expected. |
| LANE_CHECK | WARMUP or TAXI with the lane-check signature: rpm in the OM run-up band (4,000 ± 500 rpm on the 916iS/912iS, 2,500 on the 915iS), stationary, short, paired within 90 s | The deliberate single-lane run-up. Expected; reported as a flight fact (*both lanes ✓* / *one lane only* / *not detected*). |
| GROUND | TAXI (not a lane check), or LANDING_ROLL after stopping | Engine running on the ground, not starting, not a lane check. **An event**, with the reason it is not a lane check. |
| IN_FLIGHT | TAKEOFF_ROLL to LANDING_ROLL, **and** IAS above the taxi ceiling during the overlap | **The event that matters.** |
| GROUND_SHUTDOWN | SHUTDOWN | Expected. |

Two rules guard the phase detector's known lag at the engine cut: a run during which rpm falls below the running threshold and stays there is GROUND_SHUTDOWN whatever its phase labels say, and a run whose rows all precede the first running rpm is GROUND_START. A run in an UNKNOWN phase takes the nearest preceding phase and is flagged *phase uncertain*; and when takeoff was not detected on a flight, a GROUND run with IAS above the taxi ceiling is reported as IN_FLIGHT, uncertain, rather than silently downgraded.

### 8.2 Findings, Edition 0.5

On the 65 flights (Edition 0.4 also counted runs in logs that were not admitted as flights; this edition counts flights only):

| | 65 flights |
|---|---|
| GROUND_START runs | 85 |
| LANE_CHECK runs | 109 |
| GROUND_SHUTDOWN runs | 63 |
| GROUND events | **1** |
| IN_FLIGHT events | **0** |
| Sub-threshold blips | 24 |
| Lane check: both / one lane / not detected | 50 / 9 / 6 |

The one GROUND event is 20 May (11 s, TAXI, about 3,400 rpm) — the first half of a paired lane check in which rpm fell while the lane was off, pulling the run's mean below the lane-check band. It is not a fault.

Zero in-flight events means the topic's positive case has never been observed. It is therefore still **Admitted (provisional)**: mechanism sound (E1 for the alert's meaning), noise test passed trivially, closed by the first true positive or a deliberate injected-excerpt test. What remains in the app is per-event context (rpm, IAS, co-active alerts, oil-pressure dropout) on each GROUND or IN_FLIGHT event, which is a CAS event in the same list as the limit events, filterable by duration, with its own event-frequency panel on Trends and its own card on the Events page.

**Lane-check adherence** — whether the pilot performed the two-lane check — is pilot procedure, not an engine signal, and is deliberately not a topic (candidate C6). **Other CAS alerts** (`FUEL PRESS`, `OIL PRESS`, `CO PPM`, the avionics backup and fail annunciations) are recorded per flight but not yet classified.

---

## 9. Limit Filters and the Change Monitor

Some limits are crossed on many flights of N117ZS for stable, understood reasons (§7.6). The design problem is to let the pilot silence a known, consistent reading without the system slowly accepting a problem that is getting worse — and without the pilot learning to skim the limits card.

**A filter** is the pilot's own statement about one limit: "on my aircraft this limit is exceeded in a way I understand and accept." It is set from a limit insight, requires a note on WARNING-severity limits, and never changes the displayed limit. It carries any combination of three independent conditions, each a distinct pilot intention — an event needs only one reason to be fine:

- **magnitude** — "a little high is fine": an absolute band, a percentage, or z against the filter's frozen reference of peak excess;
- **duration** — "brief spikes are fine": a maximum event length;
- **phase** — "this happens on the ground, and that's fine": an event lying wholly within listed phases is suppressed; one that touches any other phase is judged by the other conditions. Per limit only — a workspace-wide phase exclusion would hide an oil-pressure loss while taxiing.

Filtered events are suppressed, not deleted: they collapse into one informational line per limit, expandable to the events. A breach — an event no condition tolerates — is reported at the limit's normal severity, marked *beyond your filter*. The oil-pressure minimum stays unfilterable. Filters apply retroactively to every flight and travel with a workspace export.

**The change monitor** is what makes a filter safe. Every filter freezes a reference — the membership of the most recent included flights at creation, its statistics recomputed from current analyses — and watches the limit's per-flight metrics (peak excess, time above the limit as a share of engine-running time, share of flights with an event) on every later flight, excluded-phase events included. Statuses in priority order: **Breached**, **Drifting** (two consecutive flights more than z above the frozen mean in the worsening direction, or the share of flights with events up by 30 points over the last ten), **Review due** (engine hours since the last review exceed the limit's interval), **Quiet** (no events on recent flights — the filter may no longer be needed), **Collecting**, **Stable**. The pilot's own baseline keeps learning as the engine ages; the filter's reference does not, because a filter that kept learning would accept a worsening problem.

The baseline and the filter answer different questions and work together: a filter hides known exceedances; it does not switch off the baseline. A pilot who filters fuel-pressure maximum because the sender reads high still gets a *watch* insight on a flight whose pressure is unusual *for this engine*.

**Two levels, one filter.** For a limit with two OM figures (§3.3) one filter covers both levels, measured from the normal figure; the editor shows both figures with the OM wording and previews the effect at each level.

**Events across flights.** A filter decision is easier to make, and to revisit, with every occurrence in view. The Events page (1.2.1) shows one card per rule that has occurred — a limit at one level, or a classified CAS alert — with one point per occurrence at the reading it reached, against engine hours, the OM figures drawn as lines, and occurrences inside a filter drawn hollow with the filter's edge as a line. It draws no trend line and gives no verdict; that is Trends' job.

---

## 10. Trends — Is My Engine Changing?

The Flight view asks whether one flight was unusual; a single unusual flight can be weather, a long taxi, a short hop. A metric that has *shifted* — whose recent average sits somewhere different from where it used to — is a change in the engine or its installation, and can be small enough that no single flight was ever flagged. Trends was rebuilt in October 2026 from a metric picker into a change page (Spec 12) that finds the second kind.

**The change statistic.** The **recent window** is the newest flights spanning at least 10 engine hours with at least 5 flights, capped at 15 (wear tracks hours; statistical power tracks flight count; 10 h is about a month for an active private pilot). For each metric, **shift** is the recent window's mean against the reference, in standard errors — stratified per band where the metric has one, with the same n_min fallback as the insights — and a metric enters the summary when |shift z| ≥ 2.0, the same number as everywhere else. **Bend** (the recent slope differs from the reference slope by more than two standard errors, in the worsening direction) is a qualifier, never a ranking key. A **level crossing** — the recent mean has used up three quarters of the headroom to an OM limit, or crossed the edge of a filter band — outranks every shift. For limit and CAS panels **event frequency** (share of flights with an event, recent vs reference, qualifying at +30 points) is the primary signal, because peak excess exists only on flights that went over and cannot say "this used to happen once a year and now it is every flight".

**Reference: rolling or pinned.** The reference rolls by default. A pilot can pin a metric's reference to the flights in the current zoom — the twenty flights before an injector change — and every later flight is compared with that set until unpinned; pins are visible on every strip, listed in the Journal, and unpinning never rewrites the shift history.

**The change summary on N117ZS, 11 December 2026** (65 flights; rolling reference):

| Rank | Metric | Recent window | Recent vs reference | Shift z | Reading |
|---|---|---|---|---|---|
| 1 | Coolant temperature peak | 7 flights, 124.4–134.7 h | 165.6 vs 180.8 °F | −5.7 | §7.3 — colder air |
| 2 | Take-off MAP model residual | 7 flights, 118.7–128.9 h | −0.91 vs +0.12 inHg (more boost than predicted) | −3.7 | §7.5 — begins at the avionics change; largely the log source |
| 3 | Oil temperature peak | 7 flights, 124.4–134.7 h | 184.6 vs 201.1 °F | −3.6 | §7.3 — not OAT, not the logger; unexplained |
| 4 | Cylinder 2 deviation | 7 flights, 124.4–134.7 h | −14.1 vs −9.1 °F | −2.3 | §7.2 — part of the slow widening of the spread |

Nothing has crossed an OM margin line; no limit's event frequency has qualified. The EGT-spread shift that Edition 0.4 ranked second was flagged again in late November and cleared on 7 December (§7.2).

The lesson of this summary is sharper than in Edition 0.4. Two of the four rows begin at a known boundary that has nothing to do with the engine: the season, and the change of avionics. A change page that compares recent flights with a reference will report such boundaries as changes unless it knows about them. Three things follow for the design, none of them built yet. Comparisons should be made within a log source where the channel is source-dependent; the application's own research scan already declines to compare AXIS flights against a G3X reference, and Trends does not. Known events — a change of avionics, of a controller's configuration, a maintenance action — should be drawn on the time axis; the maintenance records the application can now read (§11.2) are the source for them. And a condition strip showing OAT and flight length under each panel, planned since Edition 0.4, would let a reader see row 1 for what it is at a glance.

---

## 11. Investigations — the Third Question

### 11.1 Why a third kind of analysis

Limits ask about level: did a value cross a line. Trends ask about drift: has this metric moved from where it used to be. Both are blind to a behaviour that has been present, at the same size, since the first logged flight. To a limit it is invisible unless it crosses a line; to a self-referenced baseline it *is* the reference. The case in §12 was such a behaviour. It was found because the pilot felt it, and it was understood by looking at the shape of signals within a flight — whether a channel is steady or swings and repeats, whether two channels move together and which leads — and then by counting how many flights showed the same shape.

Edition 0.4 reserved a "Research mode" for this. It was built first as a manual workbench (slices of flights, descriptors of each slice, four statistical questions), and then rebuilt around a different division of labour after the owner's own experience of doing such an investigation with an AI assistant.

### 11.2 Claude investigates, EIS measures

The application exposes its measuring instrument as tools to the owner's own AI assistant (an extension for Claude Desktop that carries the engine and a tool server; 36 tools at release 1.2.1). The project offers no service and stores no data on anyone's behalf: the assistant is the owner's, the logs stay on the owner's computer, and what reaches the assistant is what the tools return. The casual user needs none of this; the browser application is unchanged.

- **The instrument.** A *slice* is a piece of a flight selected by a rule (a preset such as full power or stable cruise, a flight phase, or channel conditions with a minimum duration). Each slice carries descriptors — level, swing, period and its prominence, coupling and lag between channels. Four tests work on sets of slices: is a channel steady or cycling; do two channels move together and which leads; do two groups differ; which slices stand out. Every result is a sentence with a count ("in 94 of 99 slices"), a magnitude beside a visible reference, and its caveats. No result is a verdict, and no threshold outside the OM is shipped.
- **The notebook.** Every investigation is a Jupyter notebook with a fixed shape: the question as asked with its scope; the answer, as a few sentences with numbers and a statement of what it means as a hypothesis with a confidence; proposed actions, each with who would act and what it would settle; numbered findings, each one sentence with one piece of evidence (a table, a figure, or a view of the log the reader can open in the flight chart); how it was done and what was ruled out; dated follow-ups; and the exploratory working, folded away. Code runs on a sandboxed bench against the same library the tools use, so a notebook's number is the tool's number. The notebook is the record; the conversation is scratch.
- **The inbox.** A deterministic scan raises recurring patterns for attention once they are established across several flights, and the owner can mark any window of a flight chart with a note and a question. The scan found the take-off rpm cycle unprompted (in 7 of the last 9 full-power segments when last run).
- **Documents and records.** The assistant can read the owner's manuals and service bulletins, and maintenance and equipment records kept as spreadsheets, in place from the owner's folders. They are how an investigation learns what changed and when.

### 11.3 What eight notebooks found

Five notebooks were written in November 2026 from the owner's questions and marks; three were written for this edition.

| Notebook | Question | What it found | Used in |
|---|---|---|---|
| Fuel pressure exceedances | Are the high fuel-pressure readings the second fuel pump? | No: the reading is near the 46 psi figure in every phase, highest at idle; 99.9 % of running time is inside the gauge's configured band | §3.3, §7.6 |
| Idle rpm below 1,800 | Why have I never seen this caution? | A steady idle floor near 1,780 rpm; the "caution" is the application's label, not a cockpit alert | §3.3, §7.6 |
| Low voltage | What are these two events? | The start and shutdown signature, on 25 of 63 flights, never in flight | §7.6 |
| Coolant peak 10 °F cooler | Weather, or something else? | Coolant: outside air temperature. Oil: not OAT | §7.3 |
| EGT spread trending wider | Is this real, and what does it mean? | A slow drift since April, not a recent step, not the avionics change | §7.2 |
| Engine relations at full power | How does MAP depend on rpm, altitude and OAT? | The boost ramp, the power relation, and what the take-off MAP model fits | §7.5 |
| Paper checks | Four checks for this edition | The G3X smooths MAP; ECO/POWER is visible with logged throttle; no logger offset in oil or coolant; static rpm does not explain the capture | §2.5, §4, §7.3, §7.5, §12 |
| The paper's figures | Re-derive this edition's numbers | The dataset and topic figures; fuel pressure as a manifold-referenced reading | §2.4, §7, §8 |

A fourth notebook written for this edition draws the six figures from the same selections and fits as these tables and adds no finding. Engine speed in the figures is drawn no higher than the 5,700 rpm take-off setpoint.

### 11.4 How far to trust an AI-written investigation

A reader should ask of this section what the paper asks of every topic: what is the evidence, and how often is it wrong. The preparation of this edition re-derived the central claims of the five November notebooks. Three of the five contained an error of interpretation.

- **A wrong table.** The fuel-pressure notebook's first breakdown by flight phase reported the approach phase as above 46 psi for 4 % of its time. The figure had been computed by hand from slice durations and silently dropped every slice that crossed a phase boundary; measured second by second it is 92 %. The error was caught two days later when the notebook was re-finished under the stricter notebook shape, and it is recorded in the notebook as a dated correction. The overall conclusion survived; the phase ranking did not.
- **A wrong sign.** The coolant notebook read the take-off MAP residual as "lower manifold pressure, so less power and less heat" and linked it to the lower oil temperature. The residual is defined as prediction minus observation; a lower value means *more* boost than predicted. The link runs the wrong way and is not used in this paper. The application contributed: its Trends card labels the direction "lower" with nothing to say what lower means for that metric.
- **An unsupported attribution.** The EGT notebook, noting that oil and coolant peaks dropped at the change of avionics, called this a measurement step in the logger. A direct comparison in cruise does not support it (§2.5).

No error was found in the other two November notebooks, which were not re-derived in full. The three notebooks written for this edition have not been independently reviewed; one preliminary result from them was corrected during the work, when the take-off capture was first approximated and then reproduced exactly (59 flights became 58, with small changes to every coefficient).

What caught the errors, and what did not:

- *Evidence beside every finding.* Each of the three errors was found by reading the notebook's own table or definition against its sentence. A finding that is one sentence with one piece of evidence can be checked; a paragraph of narrative cannot.
- *Computing with the instrument, not by hand.* The wrong table came from hand-rolled arithmetic on slice durations. The library now has a function for time-in-phase shares, and the guide the assistant reads tells it to check each finding against its evidence.
- *Stating scope.* Three of the five notebooks were written with no documents and no aircraft record loaded, and said so in their scope. The limits they could cite were the profile's values only.
- *Context kept out of findings.* Forum reports and other owners' experience appear in the notebooks, labelled as context and kept out of the findings and the answer.
- *What did not catch them: the author.* In each case the notebook read as sound analysis. The sign error and the unsupported attribution stood for eleven days until a second pass re-derived them. An AI-written investigation is a draft by a fast, well-read colleague who has not been checked.

The practical rule this paper adopts: a number from an investigation enters the paper only after it has been reproduced from the stored analyses or the samples, and a mechanism from an investigation enters only as a hypothesis with what would change it.

---

## 12. Case Study — the Take-off RPM and Manifold-Pressure Cycle

This section is about what the logs show and why the application's first two questions could not see it. It is not an evaluation of the propeller or its controller. Unless stated, it covers flights to 4 November 2026, one propeller-controller configuration.

**What the logs show.** With the propeller at its take-off setpoint of 5,700 rpm and the throttle fully open, engine speed does not hold steady. It swings about the setpoint: a median 180 rpm peak to peak, repeating about every 3.8 s as a 1 Hz log resolves it, with manifold pressure and the ECU's power figure rising and falling in step. The cycle is present in 94 of 99 full-power segments (rpm ≥ 5,550 for at least 15 s), on 60 flights. It is the same on the G3X logs of April to October as on the AXIS logs of October and November (180 and 175 rpm). The owner reports that it stops when a lower propeller setpoint is selected with the throttle untouched, which is what a flat MAP below the knee (§7.5) would lead one to expect.

It is smaller at altitude:

| Density altitude | Segments | With a prominent cycle | Median rpm swing |
|---|---|---|---|
| below 1,000 ft | 59 | 57 | 180 rpm |
| 1,000–2,000 ft | 30 | 30 | 180 |
| 2,000–3,000 ft | 4 | 4 | 190 |
| 3,000–5,000 ft | 4 | 3 | 130 |
| above 5,000 ft | 2 | 0 | 75 |

Only six segments lie above 3,000 ft, so this is an observation, not a fitted relation, and the logs do not show why.

**Why it happens, as far as the logs go.** The setpoint sits on the boost ramp of §7.5. Below about 5,540 rpm, full-throttle power rises about 1.6 points per 100 rpm; above it, about 7.1 points per 100 rpm, because manifold pressure itself rises with engine speed. A 180 rpm swing on the ramp corresponds to about 4.7 inHg of manifold pressure and about 13 points of power, which matches what the AXIS logs record (a median 5.0 inHg). An engine whose power climbs this steeply with speed has little tendency of its own to settle at a speed inside the ramp, and a governor holding a setpoint there has more to do than one holding a setpoint on the flat part below the knee. That is a hypothesis about the mechanism from the engine side only; the propeller's side of it is not in these logs.

**Why limits and trends were blind.** The cycle was in the first logged flights and did not change over the season. A baseline learned from those flights takes it as normal. Trends, which looks for a shift between recent and reference flights, had nothing to find. Limits saw only its edge, and the design response in October — before the cycle was recognised — was a filter to tolerate small readings past a limit as "setpoint jitter". The application saw a symptom and was built to silence it.

Two things made it visible. The pilot felt a fore-aft surge in calm air on 24 October and went looking. And the G3X had been hiding half of it: on G3X logs manifold pressure at take-off looks nearly steady (a 1.7 inHg swing, uncorrelated with rpm), and only on the AXIS, from October, does the log show manifold pressure and power moving with engine speed (§2.5).

**What changed in the application because of it.** The slice descriptors and the cycling test (§11.2) were built with this case as their acceptance test, and the deterministic scan now raises it without being asked. The take-off MAP topic was re-read in its light (§7.5). The comparison of log sources became a section of this paper (§2.5). And the paper's caveat about self-referenced baselines moved from a footnote to the reason for a third kind of analysis (§6, §11.1).

**After the configuration changes.** Flights since 11 November are few (four), flown partly at a lower take-off setpoint, and under two further configurations. They are not analysed here.

---

## 13. The Software — SlingologyEIS 1.2.4

The application is described here only as far as it bears on the research: how the analysis is run, where the data lives, and what is reproducible.

**One engine, four hosts.** The analysis engine (`slingology_eis`, pure Python on pandas and numpy) is stateless — bytes in, typed results out, validated against JSON schemas. Around it sit a command-line interface; a local HTTP server with a web UI (`slingology-eis serve`, listening only on 127.0.0.1); a browser host, in which the same Python engine runs inside the browser under Pyodide from a static site, with the workspace in the browser's origin-private file system and the logs read from a folder the pilot points at; and, since 1.1.0, a Claude Desktop extension that carries the engine and a tool server for Investigations (§11). A label in the page header says which host is running.

**Workspaces.** Logs stay in the pilot's own folders and are never copied or uploaded by the application; a workspace holds derived results only (per-flight analyses, the reference, rules, filters, notes, the Journal, notebooks) and references its log folders, re-matching renamed or moved logs by fingerprint. The engine model is fixed per workspace, which is what guarantees a filter can never apply to the wrong engine. One aircraft per workspace is the recommendation until fleet workspaces (engine-type insights across many aircraft) are designed. Since 1.2.4 a workspace can, if the owner turns it on, be mirrored to the owner's own Google Drive so that it opens on another of their computers; the application sees only the files it creates there, and never needs the mirror to work.

**The aircraft record.** Airframe, engine serial, propeller, controller and avionics, the owner's notes, and folders of documents and records belong to the aircraft and are read by Investigations.

**Decisions are first-class.** Everything a pilot decides — a filter, a rule edit, a disabled topic, a flight excluded from the reference, a pinned reference, a changed setting, a note, a research finding — is a Journal entry with its scope, its live effect, and a notice when its basis has moved.

**Reproducibility.** The private log set is the test oracle: characterization goldens, contract tests that assert on the set's counts, and the nominal-flight and saturation tests of §7.6. Every stored analysis carries the engine version that produced it; when the engine changes in a way that could change a stored result, the application offers to re-analyse. The figures in this edition were produced from analyses stamped 1.2.4, and the three notebooks of §11.3 that hold them can be re-run in the owner's workspace.

**Where things are.** Repository: https://github.com/AlchemyGeek/Rotax9iSEIS (MIT). Hosted in-browser app: https://alchemygeek.github.io/Rotax9iSEIS/app/. Pilot documentation: https://alchemygeek.github.io/Rotax9iSEIS/. Design: specifications 01–17 under `docs/specs/`, one per behaviour, each with its revision history; the topic register at `docs/specs/topics/register.json`; engine profiles under `engines/`. `CHANGELOG.md` records every engine version and what a stored analysis's `engine_version` meant.

---

## 14. Competitive Landscape

| Platform | Strengths | Gaps for a Rotax iS |
|---|---|---|
| Savvy Aviation | Largest GA engine dataset, human analysts, FEVA exhaust-valve detection, ML research | Built for pilot-mixture engines; FEVA and ROP/LOP inapplicable to FADEC; no Rotax-specific models; subscription |
| FlySto | Excellent Garmin import, 3D replay, approach scoring, free tier | Raw engine graphs only; no engine-health model, no FADEC analytics, no trend detection |
| B.U.D.S. (Rotax) | Full ECU fault access, both lanes, injector and ignition data | Hardware interface, maintenance-interval use, no flight-log integration, no trends |
| SlingologyEIS 1.2.4 | FADEC-native topics with written admission criteria; OM limits with phase awareness and two-figure levels; per-aircraft reference with stratification; filters with a change monitor; Events and Trends pages; investigations by the owner's own AI assistant, written as notebooks, reading the owner's manuals and maintenance records; four Garmin log formats; runs in the browser with no upload; free, open source, documented | Validated on one aircraft; comparisons not yet aware of log source or configuration events; no borescope integration; no human analyst; ECO/POWER not yet detectable without a throttle channel |

---

## 15. Open Questions and Research Agenda

### 15.1 Engine and FADEC behaviour

- **A better turbo-health observable.** Full-throttle manifold pressure below the knee is steady to 0.23 inHg rms on flights not used in the fit, against 0.83 inHg for the take-off model (§7.5). It is a candidate for what the take-off MAP topic is trying to measure, but it needs a way to know the throttle is fully open on logs without a throttle channel. Adding engine speed and log source to the existing model is the other candidate. Neither is endorsed here; both are things to test.
- **Where the boost ramp ends**, and how the ramp moves with altitude: not fitted (§7.5).
- **Why the take-off cycle is smaller at altitude** (§12): six segments above 3,000 ft.
- **ECO/POWER without a throttle channel.** Does fuel flow per unit of ECU power separate the two maps on every log (§4)? If so, cruise fuel-flow comparisons could be made within a mode.
- **Where the ECO/POWER step falls** between 96 % and 98 % throttle: needs more throttle-logged flights.
- **Throttle position as a channel**: what part-throttle operation looks like across the envelope; five flights so far.
- **What the ECU's 100 % power denotes.**
- **The oil-temperature peak since October** — lower, not explained by OAT in climb, not a logger difference in cruise (§7.3).
- **EGT spread** — a slow widening carried by cylinder 4 (§7.2). A probe swap between cylinders at the next inspection would say whether it is the probe or the cylinder.
- **Oil below the optimal band 92 % of the time** — a candidate topic with an E1 basis (C1).
- **What the fuel-pressure channel measures** — a question for the avionics installer (§7.6).
- **Climb thermal rate; peak temperature against flight length; oil–coolant balance (C5)** — as in Edition 0.4.

### 15.2 Logs and avionics

- **What filtering the G3X applies to manifold pressure**, and whether other G3X channels are smoothed in the same way (§2.5).
- **Source-aware and event-aware comparison** in Trends and in the reference (§10).
- **ENGINE ECU in flight** — positive case never seen; a deliberate injected-excerpt test would close the provisional status.
- **Other CAS alerts** — recorded but unclassified.
- **AXIS** — whether `onGroundState` should feed phase detection.

### 15.3 Method

- **Single-aircraft evidence.** Every E3 grade rests on N117ZS, and so does every relation in §7.5. The boost ramp is a property of the engine's control and should appear on another 916iS; confirming that needs another owner's AXIS logs. The practical path is workspace export and import, and notebooks that another owner can run on their own flights.
- **Reliability of AI-written investigations** (§11.4): three of five notebooks contained an error. Whether the safeguards added since bring that down is an empirical question for the next edition.
- **Standard errors on sample-level fits** treat consecutive 1 Hz samples as independent and are optimistic; a segment-level resampling would give honest ones.
- **Trends v2; engine hours as the x-axis; band granularity** — as in Edition 0.4 (52 of 61 cruise flights now fall in one OAT band).

---

## 16. Revision History

| Version | Date | Changes |
|---|---|---|
| 0.1 | June 2026 | Initial edition. Operating limits from OM. Data architecture documented. Analytics modules defined. First flight log analysed (N117ZS, 18 May 2026). ENGINE ECU investigation initiated. |
| 0.2 | June 2026 | ENGINE ECU classified as expected behaviour (POWERUP/LANE_CHECK/SHUTDOWN). Second log format (Garmin Pilot export). Fuel-flow calibration explored, built, then descoped. Climb-rate-correlated thermal analysis and DA/OAT normalisation approach added. `fleet.py` baselines/trends/outliers. |
| 0.3 | July 2026 | Registration corrected to N117ZS. 23 flights from 50 logs. EGT findings (spread 56.4 ± 5.1 °F, EGT4 +44.7 °F), one overboost exceedance (381 s), empirical MAP model (n = 15, R² 0.71), climb thermal findings, "four in-flight ENGINE ECU events", DA/OAT implementation status, toolkit v0.10.0 (script 04, two-layer format, insight rules). |
| 0.4 | October 2026 | **Dataset:** 58 flights from 120 logs (59 ground sessions skipped at admission, 3 duplicates collapsed), 28.2–122.2 engine hours, 76 airborne hours; Garmin AXIS added as a third log source with 1-second resampling (§2). **Corrections:** §8 — Edition 0.3's four in-flight ENGINE ECU events withdrawn as a classifier defect; the phase-based classifier finds 0 in-flight and 3 ground events in 117 logs. **Topics (§7):** written admission criteria and the register; oil/coolant ratio, EGT4 elevation, flight-phase mix removed; climb thermal rate to research; cruise efficiency and cruise fuel flow to flight facts; hottest-cylinder-changed insight retired; learned hottest cylinder. **Limits (§3, §7.6):** phase-aware event rules, the 30 s merge gap, overboost as single owner of the five-minute rule, the saturation diagnosis and per-aircraft allowlist, the "fixes trace to the OM" principle. **Reference (§6):** leave-one-out, n_min, one z-threshold, stratified insight comparison. **New sections:** limit filters and the change monitor (§9), Trends as a change page with the current change summary (§10), the application and its reproducibility (§11). **Findings updated:** spread 60.3 ± 5.5 °F rising 0.12 °F/h (R² 0.42) with a +5 °F recent shift carried by cylinder 4; cylinder 4 hottest 58/58; oil 201 ± 12 °F and coolant 181 ± 7 °F peaks, duration-driven (r = 0.66), no exceedances; overboost 389 s and one close call; MAP model n = 56, R² 0.64, tolerance from leave-one-out residuals, recent residual shift; two saturating limits diagnosed as aircraft-specific. Open questions rewritten against the 1.0.1 backlog. |
| 0.4a | December 2026 | §7.6 and the abstract: the engine-speed maximum is withdrawn from the limit table and the saturation diagnosis pending the next edition, which treats take-off rpm behaviour separately. No other change. |
| 0.5 | December 2026 | **Dataset:** 65 flights from 128 logs, 28.2–134.7 engine hours, 81.6 airborne hours; AXIS aircraft log as a fourth source; configuration events as a dimension of the data (§2.4). **New:** what a logged channel is — the G3X smooths and delays manifold pressure (§2.5); Investigations as a third kind of analysis, eight notebooks, and how often AI-written investigations were wrong (§11); the take-off rpm and manifold-pressure cycle as a case study (§12). **Changed readings:** ECO/POWER observed on throttle-logged flights (§4); the take-off MAP model fits a boost ramp, and Edition 0.4's top Trends change was largely the log source (§7.5); fuel pressure is a manifold-referenced reading, with OM two-figure levels replacing "exceedances" (§3.3, §7.6); EGT spread is a slow drift, its shift flag cleared (§7.2); coolant and oil peaks separated (§7.3); idle and low-voltage readings explained by investigations (§7.6). **Findings updated** throughout from engine 1.2.4. The engine-speed maximum is not tabulated. **Engine insights:** a section after the abstract states what the logs show about the engine and what each point suggests, with the OM's target manifold pressures and once-a-day oil temperature read from the manual, and two oil analyses from the maintenance records. **Figures:** six, the first in any edition, drawn in the owner's workspace from the same data as the tables. |

---

*Slingology EIS Research  •  N117ZS  •  KAWO  •  Living document — update with each analytical finding*

*Edition 0.5 — December 2026 — draft for review*
