"""
Spec 09 v0.22 §6.9.6 — the Phase 9 profile changes (acceptance 36) and the
monitoring-continuity synthetic case (acceptance 35), on the bundled
profiles. No log data.
"""
import json

import pytest

from slingology_eis.limits import engine_limits_from_config, load_engine_config, parse_engine_config

from .test_normal_range import FP_MAX, FUEL_NOTE


# ── Acceptance 36: profiles ───────────────────────────────────────────────────

@pytest.mark.parametrize("engine", ["916iS", "915iS", "912iS"])
def test_profiles_load_with_the_phase_9_changes(engine):
    cfg = load_engine_config(engine)
    by_id = {l.id: l for l in engine_limits_from_config(cfg)}
    assert "oil_press_cold_max" not in by_id
    assert "oil_press_min_low_rpm" in by_id
    assert by_id["fuel_press_max"].outer_val == 51.0 and by_id["fuel_press_max"].band_allowance_s == 3
    assert by_id["fuel_press_max"].min_duration_by_phase is None
    assert by_id["fuel_press_max"].min_rpm == 1000
    assert by_id["fuel_press_min"].outer_val == 36.0 and by_id["fuel_press_min"].band_allowance_s == 3
    assert by_id["oil_press_max"].outer_val == (102.0 if engine == "912iS" else 101.5)
    assert by_id["oil_press_max"].band_allowance_s is None
    for lid in ("fuel_press_max", "fuel_press_min", "oil_press_max"):
        lim = by_id[lid]
        assert lim.outer_note.startswith("OM:")
        assert lim.outer_note not in lim.note        # the note doesn't repeat the OM qualifier


@pytest.mark.parametrize("engine", ["916iS", "915iS"])
def test_916_915_low_rpm_oil_minimum(engine):
    lim = next(l for l in engine_limits_from_config(load_engine_config(engine)) if l.id == "oil_press_min_low_rpm")
    assert (lim.min_val, lim.severity, lim.min_rpm, lim.min_duration_s) == (11.6, "WARNING", 1000, 10)
    assert lim.filter_policy["filterable"] is False and lim.outer_val is None


def test_916is_bus_voltage_notes_say_not_an_om_limit():
    by_id = {l.id: l for l in engine_limits_from_config(load_engine_config("916iS"))}
    for lid in ("volts_min", "volts_max"):
        assert by_id[lid].note.startswith("Not an OM limit — 12 V airframe bus heuristic.")


def _profile(**over):
    return json.dumps({"limits": [{**FP_MAX, **over}]})


@pytest.mark.parametrize("over", [
    {"outer_val": 45.0},                                   # wrong side of a maximum
    {"outer_val": 46.0},                                   # not beyond it
    {"max_val": None, "min_val": 42.0, "outer_val": 44.0},  # wrong side of a minimum
    {"min_val": 30.0},                                     # two-sided limit
    {"outer_note": ""},                                    # no OM qualifier
    {"band_allowance_s": -1},
])
def test_an_outer_bound_on_the_wrong_side_fails_to_load(over):
    cfg = parse_engine_config(_profile(**over))
    with pytest.raises(ValueError, match="6.9.1"):
        engine_limits_from_config(cfg)


def test_allowance_or_note_without_outer_bound_fails_to_load():
    lim = {k: v for k, v in FP_MAX.items() if k != "outer_val"}
    with pytest.raises(ValueError, match="without 'outer_val'"):
        engine_limits_from_config({"limits": [lim]})


def test_time_limit_s_stays_rejected():
    with pytest.raises(ValueError, match="time_limit_s"):
        engine_limits_from_config({"limits": [{**FP_MAX, "time_limit_s": 3}]})


def test_a_filter_on_the_retired_cold_start_limit_is_unknown():
    from slingology_eis.filters import validate_limit_filter
    flt = {"id": "f", "target": {"kind": "limit", "limit_id": "oil_press_cold_max"},
           "magnitude": {"mode": "absolute", "value": 5}, "note": "x"}
    codes = [d["code"] for d in validate_limit_filter(flt, load_engine_config("916iS"))]
    assert "FILTER_UNKNOWN_LIMIT" in codes


# ── Acceptance 35: monitoring continuity (synthetic part) ────────────────────

def test_growing_band_events_make_the_filter_drifting():
    """A fuel_press_max filter whose band events grow over the 2 most recent
    monitored flights is Drifting, and a band event inside the filter is
    never a breach (§8.1)."""
    from slingology_eis.filters import evaluate_filter_health
    from .test_phase_filters import CFG, _filter, _monitor, _segments
    typical = [1.0 + 0.1 * (i % 3) for i in range(12)]
    fas, fleet = _monitor(typical + [2.9, 2.9], _segments(("CRUISE", 0, 300)))
    for fa in fas:   # band events: in the band, below the 51 psi outer bound
        fa.exceedances = [{**e, "level": "normal_range", "outer_value": 51.0, "outer_note": FUEL_NOTE}
                          for e in fa.exceedances]
    flt = _filter("fuel_press_max", {"mode": "absolute", "value": 4.0},
                  reference=[f"m{i:03d}" for i in range(12)], created_engine_hours=112.0)
    h = evaluate_filter_health(fas, fleet, [flt], CFG)[0]
    assert h["valid"] is True
    assert h["status"] == "drifting"
    assert all(s["breaches"] == 0 for s in h["series"])


# ── Acceptance 29–30: KACV (private log) ─────────────────────────────────────

def _kacv():
    from slingology_eis.operations import analyze_flight
    from ..conftest import LOGS_DIR
    p = LOGS_DIR / "log_20260423_200615_KACV.csv"
    if not p.exists():
        pytest.skip("needs the private KACV log")
    return analyze_flight(p.read_bytes(), p.name, load_engine_config("916iS"), "916iS")


def _fuel_insights(fa, filters):
    from slingology_eis.operations import evaluate_insights, update_fleet
    from .test_limit_filters import RULES, _limit_topic
    return [i for i in _limit_topic(evaluate_insights(fa, update_fleet([]), RULES, filters=filters))["insights"]
            if i["limit_id"] == "fuel_press_max"]


def test_acceptance_29_kacv_fuel_pressure_is_info_and_the_filter_breach_too():
    from .test_limit_filters import _filter
    fa = _kacv()
    fuel = [e for e in fa.exceedances if e.get("limit_id") == "fuel_press_max"]
    assert fuel and {e["level"] for e in fuel} == {"normal_range"}
    assert max(e["observed_value"] for e in fuel) == 50.4
    ins = _fuel_insights(fa, [])
    assert [(i["severity"], i.get("level")) for i in ins] == [("info", "normal_range")]
    flt = _filter("fuel_press_max", {"mode": "absolute", "value": 2.5}, note="sender reads high")
    ins = _fuel_insights(fa, [flt])
    breach = [i for i in ins if i["filter"]["outcome"] == "breach"]
    assert [e["observed_value"] for i in breach for e in i["events"]] == [50.4]
    assert {i["severity"] for i in ins} == {"info"}


def test_acceptance_30_kacv_start_and_shutdown_raise_nothing():
    fa = _kacv()
    quiet = {"fuel_press_min", "oil_press_min_low_rpm", "oil_press_max", "oil_press_min"}
    assert [e for e in fa.exceedances if e.get("limit_id") in quiet] == []
