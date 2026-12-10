"""
phases.py — Automatic flight phase detection for 916iS G3X logs.

No manual labelling required. Uses a state machine with hysteresis
to segment each flight into named phases.

Phases
------
  PRE_START      Engine not yet running, avionics on
  ENGINE_START   RPM transitioning from 0 to idle
  WARMUP         Idle RPM, oil/coolant temps rising, aircraft stationary
  TAXI           Low RPM, low speed, stable altitude
  TAKEOFF_ROLL   High RPM, accelerating, on ground
  CLIMB          Climbing, RPM high, power high
  CRUISE         Level flight, stable speed
  DESCENT        Descending, power reducing
  APPROACH       Low altitude, variable VS, speed reducing
  LANDING_ROLL   Speed decelerating through Vr toward zero
  SHUTDOWN       RPM zero, flight complete
  UNKNOWN        Transition / ambiguous

Usage
-----
    from slingology_eis.phases import detect_phases

    df = detect_phases(df, field_elev_ft=347)   # KPAE field elevation
    print(df["phase"].value_counts())
"""

from __future__ import annotations

from enum import Enum
from typing import Optional
import numpy as np
import pandas as pd


class Phase(str, Enum):
    PRE_START    = "PRE_START"
    ENGINE_START = "ENGINE_START"
    WARMUP       = "WARMUP"
    TAXI         = "TAXI"
    TAKEOFF_ROLL = "TAKEOFF_ROLL"
    CLIMB        = "CLIMB"
    CRUISE       = "CRUISE"
    DESCENT      = "DESCENT"
    APPROACH     = "APPROACH"
    LANDING_ROLL = "LANDING_ROLL"
    SHUTDOWN     = "SHUTDOWN"
    UNKNOWN      = "UNKNOWN"


# Phases where the aircraft is off the ground. A file with no row in any of
# these is a ground session (Spec 02 §5.11.2) — the engine
# ran, it may have taxied or even run up to full power, but it never flew.
# Exported so callers outside this module (loader.py's ground-session check)
# don't hardcode the same phase list a second time.
#
# Deliberately excludes TAKEOFF_ROLL, unlike the spec's first draft — it's
# still a ground-roll phase by definition, and unlike CLIMB/CRUISE/DESCENT/
# APPROACH/LANDING_ROLL (all reachable only via TAKEOFF_ROLL -> CLIMB's real
# altitude-gain gate, `v>50 and s>200`), TAXI -> TAKEOFF_ROLL fires on RPM
# alone with a documented fallback straight back to TAXI if the aircraft
# never actually leaves the ground. A real fleet flight (a ground run-up
# that spiked RPM past 4500 with altitude flat at 158-168 ft the whole
# time) hit exactly this: 42 rows labeled TAKEOFF_ROLL, zero of them
# airborne. Including TAKEOFF_ROLL here would have kept that ground
# session in the flight list.
AIRBORNE_PHASES = frozenset({
    Phase.CLIMB, Phase.CRUISE, Phase.DESCENT, Phase.APPROACH, Phase.LANDING_ROLL,
})


# ── Smoothing helper ──────────────────────────────────────────────────────────

def _smooth(series: pd.Series, window: int = 5) -> pd.Series:
    """Median-smooth a series to reduce noise at phase boundaries."""
    return series.rolling(window, center=True, min_periods=1).median()


def _estimate_field_elevation(df: pd.DataFrame) -> float:
    """
    Estimate departure field elevation (ft MSL) directly from the log,
    using the barometric altitude while the engine is at idle/ground RPM
    and the aircraft is stationary, before the first takeoff roll.

    This makes phase detection self-calibrating per flight rather than
    relying on a single hardcoded home-field elevation — important for
    cross-country flights that depart from or land at fields with very
    different elevations (e.g. a Pacific Northwest home field vs. a
    high-elevation destination airport).

    Note: this reflects INDICATED altitude under whatever altimeter
    setting (baro_inhg) was dialed in at the time, not the airport's
    true surveyed elevation — those can differ by 100+ ft depending on
    local pressure. That's fine for our purposes here: AGL is computed
    as a delta from this same baseline, so the offset cancels out even
    though the absolute number won't match charted field elevation.
    """
    if "baro_alt_ft" not in df.columns or "rpm" not in df.columns:
        return 0.0

    ias = df["ias_kt"] if "ias_kt" in df.columns else pd.Series(0, index=df.index)

    # Restrict the search to before the flight's first climb-out. Without
    # this, a short departure taxi (few matching "on the ground" rows)
    # lets .iloc[:60] below reach past it into a later ground segment —
    # taxi-in after landing, a fuel stop — which can be at a completely
    # different field elevation and silently dominates the median,
    # corrupting AGL for the whole flight (a real case: 14 genuine
    # departure-taxi rows at ~630 ft MSL plus 46 landing/taxi-in rows at
    # ~137 ft MSL from the destination produced a 137 ft "field
    # elevation" — AGL never cleared the 50 ft takeoff-roll gate again).
    # 50 kt mirrors the TAKEOFF_ROLL -> CLIMB transition's own "clearly
    # airborne" threshold below, so this and the main state machine agree
    # on what counts as having left the ground.
    airborne = np.flatnonzero(ias.fillna(0).to_numpy() > 50)
    departure_window = df.iloc[:airborne[0]] if len(airborne) else df
    departure_ias = ias.iloc[:airborne[0]] if len(airborne) else ias

    # Widen progressively if the strict ground filter doesn't yield enough
    # valid (non-NaN) altitude samples — e.g. a brief sensor dropout right
    # at engine start can leave the first few "ground" rows all NaN.
    #
    # The median is taken over every matching row in the departure
    # window, not just the first N — a real log (log_20260613_193731_
    # KAWO.csv) had its baro altimeter read a physically-impossible
    # ~-330 ft for the first ~170 seconds after power-on before settling
    # on the real ~131 ft field elevation; capping the window to the
    # first 60 matching rows caught only the glitch (it alone was over
    # 60 rows long) and never reached the ~150 stable rows that followed
    # in the same departure window. The full-window median instead lets
    # the majority (the real, stable reading) win outright.
    for rpm_ceiling, ias_ceiling, min_valid in [
        (2500, 5,  10),    # strict: clearly stationary, engine idling
        (3000, 15, 10),    # looser: still clearly on the ground
        (4500, 30, 5),     # taxi-speed fallback
    ]:
        candidate = departure_window[
            (departure_window["rpm"].fillna(9999) < rpm_ceiling) &
            (departure_ias.fillna(99) < ias_ceiling)
        ]["baro_alt_ft"].dropna()
        if len(candidate) >= min_valid:
            return float(candidate.median())

    # Last resort: first non-NaN altitude before climb-out, else anywhere in the log
    first_valid = departure_window["baro_alt_ft"].dropna()
    if len(first_valid):
        return float(first_valid.iloc[0])
    first_valid = df["baro_alt_ft"].dropna()
    return float(first_valid.iloc[0]) if len(first_valid) else 0.0


# ── Main detector ─────────────────────────────────────────────────────────────

# Altitude-independent "back on the ground" test (detect_phases).
_AIRBORNE_STATES = {Phase.CLIMB, Phase.CRUISE, Phase.DESCENT, Phase.APPROACH}
_ON_GROUND_IAS_KT = 30
_ON_GROUND_RPM = 2000        # only without a ground-speed reading (BACKLOG S1)
_ON_GROUND_GS_KT = 35        # GPS ground speed: guards a pitot dropout in flight
_ON_GROUND_DWELL_S = 10
# LANDING_ROLL ends at taxi speed by GPS ground speed, held this long.
_TAXI_GS_KT = 20
_TAXI_GS_DWELL_S = 5


def detect_phases(
    df: pd.DataFrame,
    field_elev_ft: Optional[float] = None,
    warmup_oil_target_f: float = 122.0,   # 50°C — OM takeoff minimum
    min_cruise_vs_fpm: float = 200,        # VS must be below this for cruise (entry)
    cruise_exit_vs_fpm: Optional[float] = None,  # VS to LEAVE cruise (exit, wider band)
    min_cruise_duration_s: float = 60,     # Must hold cruise for 60s
    verbose: bool = False,
) -> pd.DataFrame:
    """
    Add a 'phase' column to df with automatic phase labels.

    Parameters
    ----------
    df : pd.DataFrame
        Loaded and normalised log (from loader.load_log).
    field_elev_ft : float, optional
        Departure field elevation in feet MSL, for AGL approximation.
        If None (default), this is AUTO-ESTIMATED from the log itself —
        the median barometric altitude while on the ground before the
        first takeoff. Pass an explicit value only if you need to override
        this (e.g. a log that starts mid-flight with no ground segment).
    warmup_oil_target_f : float
        Oil temp target marking end of warmup (default 50°C / 122°F, OM min).
    min_cruise_vs_fpm : float
        Max absolute vertical speed to ENTER cruise from climb/descent (fpm).
    cruise_exit_vs_fpm : float, optional
        Vertical speed threshold to LEAVE cruise for climb/descent (fpm).
        Default: 1.5x min_cruise_vs_fpm. Deliberately wider than the entry
        threshold (hysteresis) so ordinary VS noise while nominally level
        doesn't cause rapid CRUISE/CLIMB/DESCENT flicker.
    min_cruise_duration_s : float
        Minimum seconds of stable VS to enter CRUISE phase.
    verbose : bool
        Print phase transition log.

    Returns
    -------
    df : pd.DataFrame
        Same DataFrame with 'phase' (str) and 'phase_changed' (bool) columns added.
    """
    df = df.copy()
    n = len(df)

    if cruise_exit_vs_fpm is None:
        cruise_exit_vs_fpm = min_cruise_vs_fpm * 1.5

    if field_elev_ft is None:
        field_elev_ft = _estimate_field_elevation(df)
        if field_elev_ft is None or (isinstance(field_elev_ft, float) and pd.isna(field_elev_ft)):
            field_elev_ft = 0.0
        if verbose:
            print(f"  (auto-estimated field elevation: {field_elev_ft:.0f} ft MSL)")

    # ── Smoothed working signals ──────────────────────────────────────────────
    rpm    = _smooth(df["rpm"].fillna(0),         window=5)
    ias    = _smooth(df["ias_kt"].fillna(0),      window=5) if "ias_kt" in df.columns else pd.Series(np.zeros(n))
    vs     = _smooth(df["vs_fpm"].fillna(0),      window=7) if "vs_fpm" in df.columns else pd.Series(np.zeros(n))
    baro   = _smooth(df["baro_alt_ft"].fillna(0), window=5) if "baro_alt_ft" in df.columns else pd.Series(np.zeros(n))
    power  = _smooth(df["power_pct"].fillna(0),   window=5) if "power_pct" in df.columns else pd.Series(np.zeros(n))
    oil_t  = _smooth(df["oil_temp_f"].fillna(0),  window=11) if "oil_temp_f" in df.columns else pd.Series(np.zeros(n))
    # GPS ground speed, NaN kept: a row without a fix falls back to the rpm test.
    gnd_s  = _smooth(df["gnd_spd_kt"], window=5) if "gnd_spd_kt" in df.columns else pd.Series(np.full(n, np.nan))

    # AGL approximation (baro alt − field elevation). The field reference
    # starts at the departure field and moves to wherever the aircraft is
    # next detected back on the ground (see the on-ground test below), so a
    # multi-leg log measures height above the airport it's actually at.
    field_ref = field_elev_ft

    # ── State machine ─────────────────────────────────────────────────────────
    phases = [Phase.UNKNOWN] * n
    state  = Phase.PRE_START
    dwell  = 0   # seconds in current candidate state
    # Seconds in a row an airborne state has seen ground-only readings
    # (see _ON_GROUND_* below). Separate from `dwell`, which the airborne
    # states already use for their own entry/exit timing.
    on_ground_s = 0
    # Seconds in a row LANDING_ROLL has been at taxi speed (ground speed).
    roll_slow_s = 0

    def transition(new_state, i):
        nonlocal state, dwell
        if verbose and new_state != state:
            t = df["datetime"].iloc[i] if "datetime" in df.columns else i
            print(f"  {t}  {state.value} → {new_state.value}")
        state = new_state
        dwell = 0

    for i in range(n):
        r = rpm.iloc[i]
        v = ias.iloc[i]
        s = vs.iloc[i]
        a = baro.iloc[i] - field_ref
        p = power.iloc[i]
        o = oil_t.iloc[i]
        g = gnd_s.iloc[i]
        has_gs = not pd.isna(g)
        dwell += 1

        # Back on the ground, whatever AGL says. The airborne states reach
        # the ground states only through AGL tests, and AGL is measured from
        # the departure field — which never pass after landing somewhere
        # higher: those flights stayed DESCENT/APPROACH through rollout, taxi
        # and shutdown (11 of the N117ZS logs, landing 107-3,422 ft above
        # their departure field), and multi-leg logs couldn't detect the next
        # takeoff. Sustained IAS below 30 kt with RPM below 2,000 can't happen
        # in flight (the aircraft stalls well above 30 kt, and an engine-out
        # glide keeps IAS up), so it means on the ground: the rollout is over,
        # so TAXI (whose exits handle takeoff and shutdown), and the field
        # reference resets to here so later AGL tests use this airport.
        #
        # S1: the rpm test missed a taxi-in at taxi power (about 2,500 rpm,
        # above 2,000), so DESCENT/APPROACH ran on until shutdown. With a GPS
        # ground speed the test is IAS and ground speed instead: below 30 kt
        # indicated an aircraft can't be flying, and a ground speed under
        # 35 kt rules out a pitot dropout in flight. Without a ground-speed
        # reading the old rpm test still applies. An engine stopped on the
        # ground (rpm < 500, same test) goes straight to SHUTDOWN instead of
        # waiting out the dwell.
        slow_on_ground = v < _ON_GROUND_IAS_KT and (g < _ON_GROUND_GS_KT if has_gs else r < _ON_GROUND_RPM)
        if state in _AIRBORNE_STATES and slow_on_ground and r < 500:
            on_ground_s = 0
            field_ref = baro.iloc[i]
            transition(Phase.SHUTDOWN, i)
            phases[i] = state
            continue
        if state in _AIRBORNE_STATES and slow_on_ground:
            on_ground_s += 1
            if on_ground_s >= _ON_GROUND_DWELL_S:
                field_ref = baro.iloc[i]
                transition(Phase.TAXI, i)
                on_ground_s = 0
                phases[i] = state
                continue
        else:
            on_ground_s = 0

        if state == Phase.PRE_START:
            if r > 500:
                transition(Phase.ENGINE_START, i)

        elif state == Phase.ENGINE_START:
            # v's ceiling is deliberately generous, not a tight "still
            # motionless" gate — several real flights (one over 5 hours
            # long) have a genuine ground/idle IAS baseline of 10-25 kt
            # while parked (a breezy ramp, or just this pitot/static
            # system's noise floor), well above a 10 kt ceiling. Unlike
            # every other phase here, ENGINE_START has no fallback path
            # at all if this gate never opens — every flight passes
            # through it, so this was the single most consequential of
            # the phase-detection gates being too tight for this fleet's
            # real sensor behavior.
            if r > 1500 and r < 3000 and v < 30:
                transition(Phase.WARMUP, i)

        elif state == Phase.WARMUP:
            # Exit warmup when: oil is warm enough OR aircraft starts moving
            if v > 5:
                transition(Phase.TAXI, i)
            elif o >= warmup_oil_target_f and r > 1500 and v < 5:
                # Still on ground, warmed up — stay warmup until we taxi
                pass
            elif r < 500:
                transition(Phase.SHUTDOWN, i)

        elif state == Phase.TAXI:
            # v's ceiling is deliberately generous, not a tight "just
            # starting to roll" gate: a turbocharged Rotax iS can spool
            # from idle to full power within a single 1 Hz sample, so on
            # a real flight (log_20260408_141810_KTOA.csv, and the KACV
            # fixture flight) IAS was already well past a 35 kt ceiling
            # by the very first row where RPM cleared 4500 — the
            # transition's own gate never opened, and TAXI never
            # recovers once missed (unlike every other phase here, which
            # can at least fall back to SHUTDOWN or WARMUP). AGL < 50 ft
            # is still what actually distinguishes this from being
            # airborne; a brief high-power/high-IAS ground event that
            # isn't a real takeoff (a gusty runup) just falls back out to
            # TAXI again below, same as before.
            if r > 4500 and v < 60 and a < 50:
                transition(Phase.TAKEOFF_ROLL, i)
            elif r < 500:
                transition(Phase.SHUTDOWN, i)
            elif r < 2000 and v < 5:
                transition(Phase.WARMUP, i)

        elif state == Phase.TAKEOFF_ROLL:
            if v > 50 and s > 200:
                transition(Phase.CLIMB, i)
            elif r < 3000 and v < 20:
                transition(Phase.TAXI, i)

        elif state == Phase.CLIMB:
            # Require meaningful altitude gain above the departure field
            # before APPROACH becomes reachable — right after rotation,
            # AGL is still low by definition and should not be read as
            # "returning to land."
            climbed_clear_of_pattern = a > 800

            if s < min_cruise_vs_fpm and s > -min_cruise_vs_fpm and v > 60:
                dwell += 1
                if dwell >= min_cruise_duration_s:
                    transition(Phase.CRUISE, i)
            elif s < -cruise_exit_vs_fpm:
                transition(Phase.DESCENT, i)
            elif r < 2000 and v < 20:
                transition(Phase.LANDING_ROLL, i)
            elif climbed_clear_of_pattern and a < 500 and v < 90:
                transition(Phase.APPROACH, i)
            else:
                dwell = 0

        elif state == Phase.CRUISE:
            # Exit thresholds are wider than the entry threshold (hysteresis)
            # so ordinary VS noise around min_cruise_vs_fpm doesn't cause
            # rapid CRUISE/CLIMB/DESCENT flicker. A brief excursion must
            # also persist for a couple seconds, not just touch the line once.
            if s > cruise_exit_vs_fpm:
                dwell += 1
                if dwell >= 3:
                    transition(Phase.CLIMB, i)
            elif s < -cruise_exit_vs_fpm:
                dwell += 1
                if dwell >= 3:
                    transition(Phase.DESCENT, i)
            else:
                dwell = 0
            if a < 1000 and v < 85:
                transition(Phase.APPROACH, i)

        elif state == Phase.DESCENT:
            if s > cruise_exit_vs_fpm:
                transition(Phase.CLIMB, i)
            elif s > -min_cruise_vs_fpm / 2 and s < min_cruise_vs_fpm and v > 60:
                dwell += 1
                if dwell >= 45:
                    transition(Phase.CRUISE, i)
            elif a < 1500 and v < 100:
                transition(Phase.APPROACH, i)
            elif r < 2000 and v < 30 and a < 100:
                transition(Phase.LANDING_ROLL, i)
            else:
                dwell = 0

        elif state == Phase.APPROACH:
            if r < 2000 and v < 30 and a < 50:
                transition(Phase.LANDING_ROLL, i)
            elif s > 400:
                transition(Phase.CLIMB, i)
            elif s < -min_cruise_vs_fpm and a > 2000:
                transition(Phase.DESCENT, i)

        elif state == Phase.LANDING_ROLL:
            # S1: the roll ends at taxi speed. IAS < 5 kt (with rpm < 2,500)
            # never shows on many logs while the aircraft is still moving,
            # so a ground speed held below taxi speed ends it too.
            roll_slow_s = roll_slow_s + 1 if has_gs and g < _TAXI_GS_KT else 0
            if r < 500:
                transition(Phase.SHUTDOWN, i)
            elif (v < 5 and r < 2500) or roll_slow_s >= _TAXI_GS_DWELL_S:
                roll_slow_s = 0
                transition(Phase.TAXI, i)

        elif state == Phase.SHUTDOWN:
            if r > 500:
                transition(Phase.ENGINE_START, i)

        phases[i] = state

    df["phase"] = [p.value for p in phases]

    # Mark rows where phase changes
    phase_s = pd.Series(df["phase"].values, index=df.index)
    df["phase_changed"] = phase_s != phase_s.shift(1)

    return df


# ── Phase summary ─────────────────────────────────────────────────────────────

def phase_segments(df: pd.DataFrame) -> list[dict]:
    """
    Contiguous phase segments as [start,end) on elapsed_s (Spec 01 §8.3):
    [{"phase": str, "start_s": float, "end_s": float}, ...].

    Lighter than phase_summary() — no per-phase engine-parameter stats,
    just the timeline FlightAnalysis needs.
    """
    if "phase" not in df.columns:
        raise ValueError("Run detect_phases() first.")

    segments = []
    groups = df.groupby((df["phase"] != df["phase"].shift()).cumsum())
    for _, g in groups:
        segments.append({
            "phase": g["phase"].iloc[0],
            "start_s": float(g["elapsed_s"].iloc[0]),
            "end_s": float(g["elapsed_s"].iloc[-1]) + 1,
        })
    return segments


def phase_summary(df: pd.DataFrame) -> pd.DataFrame:
    """
    Return a summary table of phases: start time, end time, duration,
    and key engine stats per phase.
    """
    if "phase" not in df.columns:
        raise ValueError("Run detect_phases() first.")

    records = []
    groups = df.groupby((df["phase"] != df["phase"].shift()).cumsum())
    for _, g in groups:
        phase_name = g["phase"].iloc[0]
        t_start    = g["datetime"].iloc[0]
        t_end      = g["datetime"].iloc[-1]
        dur_s      = (t_end - t_start).total_seconds() + 1

        rec = {
            "phase":      phase_name,
            "start":      t_start,
            "end":        t_end,
            "duration_s": dur_s,
            "rows":       len(g),
        }

        for col, stat, label in [
            ("rpm",           "mean", "rpm_mean"),
            ("rpm",           "max",  "rpm_max"),
            ("power_pct",     "mean", "power_pct_mean"),
            ("power_pct",     "max",  "power_pct_max"),
            ("ias_kt",        "mean", "ias_kt_mean"),
            ("fuel_flow_gph", "mean", "fuel_flow_gph_mean"),
            ("oil_temp_f",    "max",  "oil_temp_f_max"),
            ("coolant_temp_f","max",  "coolant_temp_f_max"),
            ("egt_max_f",     "max",  "egt_max_f"),
            ("egt_spread_f",  "max",  "egt_spread_f_max"),
        ]:
            if col in g.columns:
                val = getattr(g[col].dropna(), stat)()
                rec[label] = round(float(val), 1) if not pd.isna(val) else None

        records.append(rec)

    return pd.DataFrame(records)


def overboost_time(
    df: pd.DataFrame,
    engine_config: Optional[dict] = None,
) -> dict:
    """
    Return overboost statistics for a flight.
    Thresholds read from engine config (overboost block) so the same
    function works correctly for any Rotax iS engine.

    `overboost_max_block_s` is the longest *merged* block (Spec 09 §6.4,
    v0.12) — the same `limits.overboost_blocks()` that
    `limits.check_exceedances()` uses to build `limit_exceedances` events,
    so the fleet metric and the events can never disagree about block
    boundaries. `overboost_total_s` is unaffected by merging (a plain row
    count of time in the regime).
    """
    if "rpm" not in df.columns:
        return {}

    if engine_config is None:
        from .limits import load_engine_config
        engine_config = load_engine_config()
    from .limits import exceedance_merge_gap_s, overboost_blocks

    ob_cfg        = engine_config.get("overboost", {})
    rpm_threshold = ob_cfg.get("rpm_threshold", 5500)
    pwr_threshold = ob_cfg.get("power_pct_threshold", 100)
    limit_s       = ob_cfg.get("limit_s", 300)

    power_pct = df["power_pct"].fillna(0) if "power_pct" in df.columns else 0
    ob_mask = (df["rpm"] > rpm_threshold) | (power_pct > pwr_threshold)
    ob_rows = int(ob_mask.sum())

    gap_s = exceedance_merge_gap_s(engine_config)
    blocks = overboost_blocks(df, ob_cfg, gap_s)
    max_block = max((b["duration_s"] for b in blocks), default=0)

    return {
        "overboost_total_s":    ob_rows,
        "overboost_max_block_s": int(max_block),
        "overboost_limit_s":    limit_s,
        "overboost_exceeded":   max_block > limit_s,
    }
