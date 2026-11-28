"""
Spec 09 v0.22 §6.9 — normal range and outer bound (Phase 9).

Synthetic cases (acceptance 34), wording (37), the per-level insight rule
(§10.1) and the per-limit metrics (§5), on synthetic limits. The bundled
profiles' changes are in test_normal_range_profiles.py. No log data.
"""
import json
import re

import pandas as pd
import pytest

from slingology_eis.limits import check_exceedances, limit_catalog, per_limit_metrics
from slingology_eis.operations import _serialize_exceedance

FUEL_NOTE = "OM: acceptable for max. 3 s after a power setting change"
FP_MAX = {"id": "fuel_press_max", "param": "fuel_press_psi", "label": "Fuel pressure maximum", "unit": "psi",
          "max_val": 46.0, "outer_val": 51.0, "band_allowance_s": 3, "outer_note": FUEL_NOTE, "severity": "CAUTION"}
FP_MIN = {"id": "fuel_press_min", "param": "fuel_press_psi", "label": "Fuel pressure minimum", "unit": "psi",
          "min_val": 42.0, "outer_val": 36.0, "band_allowance_s": 3, "outer_note": FUEL_NOTE, "severity": "WARNING",
          "min_rpm": 1000, "min_duration_s": 10}
OIL_MAX = {"id": "oil_press_max", "param": "oil_press_psi", "label": "Oil pressure max (>3500 rpm)", "unit": "psi",
           "max_val": 72.5, "outer_val": 101.5, "outer_note": "OM: acceptable at cold start and while warming up",
           "severity": "CAUTION"}
EXCEED = re.compile(r"exceed", re.IGNORECASE)


def _frame(param, values, rpm=2000.0, phase="CRUISE"):
    n = len(values)
    return pd.DataFrame({
        "datetime": pd.date_range("2026-11-28 10:00:00", periods=n, freq="1s"),
        "phase": [phase] * n, "rpm": [rpm] * n, param: values,
    })


def _events(lim, values, gap_s=30, **kw):
    return check_exceedances(_frame(lim["param"], values, **kw), {"exceedance_merge_gap_s": gap_s, "limits": [lim]})


def _levels(events):
    return sorted((e.level, e.severity if e.level == "limit" else "info") for e in events)


# ── Acceptance 34: levels on synthetic flights ───────────────────────────────

def test_47_psi_for_60_s_is_one_normal_range_event():
    evs = _events(FP_MAX, [44.0] * 10 + [47.0] * 60 + [44.0] * 10)
    assert _levels(evs) == [("normal_range", "info")]
    assert evs[0].duration_s == 60 and evs[0].observed_value == 47.0
    assert evs[0].excess == pytest.approx(1.0)       # measured from the normal bound


def test_47_psi_for_3_s_raises_nothing():
    assert _events(FP_MAX, [44.0] * 10 + [47.0] * 3 + [44.0] * 10) == []


def test_47_psi_for_4_s_is_past_the_allowance():
    assert _levels(_events(FP_MAX, [44.0] * 10 + [47.0] * 4 + [44.0] * 10)) == [("normal_range", "info")]


def test_52_psi_for_1_s_is_one_limit_event_at_caution():
    evs = _events(FP_MAX, [44.0] * 10 + [52.0] + [44.0] * 10)
    assert _levels(evs) == [("limit", "CAUTION")]
    assert evs[0].excess == pytest.approx(6.0)       # from 46, not from 51


def test_47_psi_for_10_min_with_52_psi_inside_is_one_of_each():
    evs = _events(FP_MAX, [44.0] * 10 + [47.0] * 300 + [52.0] + [47.0] * 299 + [44.0] * 10)
    assert _levels(evs) == [("limit", "CAUTION"), ("normal_range", "info")]
    band = next(e for e in evs if e.level == "normal_range")
    assert band.observed_value == 47.0               # the band event's peak stays inside the band
    assert band.outer_s == 1.0                       # and it says a second lay beyond the outer bound
    assert band.duration_s == 600


def test_oil_80_psi_for_1_s_is_normal_range_no_allowance():
    assert _levels(_events(OIL_MAX, [60.0] * 10 + [80.0] + [60.0] * 10)) == [("normal_range", "info")]


def test_oil_105_psi_is_a_limit_event():
    assert _levels(_events(OIL_MAX, [60.0] * 10 + [105.0] * 5 + [60.0] * 10)) == [("limit", "CAUTION")]


def test_short_excursions_are_dropped_before_merging():
    # Two 3 s excursions 10 s apart: each within the allowance, so neither
    # takes part in merging, even though the merge gap would join them.
    assert _events(FP_MAX, [44.0] * 5 + [47.0] * 3 + [44.0] * 10 + [47.0] * 3 + [44.0] * 5) == []
    # A 3 s and a 5 s excursion: only the 5 s one survives, on its own.
    evs = _events(FP_MAX, [44.0] * 5 + [47.0] * 3 + [44.0] * 10 + [47.0] * 5 + [44.0] * 5)
    assert len(evs) == 1 and evs[0].duration_s == 5


def test_allowance_never_applies_beyond_the_outer_bound():
    evs = _events(FP_MAX, [44.0] * 5 + [52.0] * 2 + [44.0] * 5)
    assert _levels(evs) == [("limit", "CAUTION")]


def test_low_side_gates_apply_at_both_levels():
    # Q13: fuel_press_min keeps its 10 s minimum and rpm gate at 36 psi too.
    assert _events(FP_MIN, [44.0] * 5 + [30.0] * 5 + [44.0] * 5) == []
    assert _events(FP_MIN, [44.0] * 5 + [30.0] * 20 + [44.0] * 5, rpm=500.0) == []
    assert _levels(_events(FP_MIN, [44.0] * 5 + [30.0] * 20 + [44.0] * 5)) == [("limit", "WARNING")]
    assert _levels(_events(FP_MIN, [44.0] * 5 + [40.0] * 20 + [44.0] * 5)) == [("normal_range", "info")]


def test_limit_without_outer_bound_is_unchanged():
    lim = {k: v for k, v in FP_MAX.items() if k not in ("outer_val", "band_allowance_s", "outer_note")}
    evs = _events(lim, [44.0] * 10 + [47.0] * 3 + [44.0] * 10)
    assert [(e.level, e.severity, e.duration_s) for e in evs] == [("limit", "CAUTION", 3)]
    assert evs[0].outer_value is None


# ── §5 metrics, §11.1 catalogue ───────────────────────────────────────────────

def _serialized(lim, values, **kw):
    df = _frame(lim["param"], values, **kw)
    return [_serialize_exceedance(e, df["datetime"].iloc[0])
            for e in check_exceedances(df, {"exceedance_merge_gap_s": 30, "limits": [lim]})]


def test_metrics_cover_both_levels_and_add_time_beyond_outer():
    cfg = {"exceedance_merge_gap_s": 30, "limits": [FP_MAX]}
    cat = limit_catalog(cfg)
    assert cat[0]["outer_value"] == 51.0 and cat[0]["band_allowance_s"] == 3 and cat[0]["outer_note"] == FUEL_NOTE
    evs = _serialized(FP_MAX, [44.0] * 10 + [47.0] * 300 + [52.0] * 2 + [47.0] * 298 + [44.0] * 90)
    m = per_limit_metrics(evs, cat, running_s=1000.0, channels_present={"fuel_press_psi"})
    assert m["lim_fuel_press_max_peak_excess"]["value"] == pytest.approx(6.0)
    # The band event and the outer event inside it are the same seconds: 600 s, not 602.
    assert m["lim_fuel_press_max_time_above_pct"]["value"] == pytest.approx(60.0)
    assert m["lim_fuel_press_max_time_beyond_outer_pct"]["value"] == pytest.approx(0.2)


def test_limit_without_outer_bound_gets_two_metrics():
    lim = {k: v for k, v in FP_MAX.items() if k not in ("outer_val", "band_allowance_s", "outer_note")}
    cat = limit_catalog({"limits": [lim]})
    m = per_limit_metrics([], cat, running_s=100.0, channels_present={"fuel_press_psi"})
    assert set(m) == {"lim_fuel_press_max_peak_excess", "lim_fuel_press_max_time_above_pct"}


# ── Acceptance 37: wording ────────────────────────────────────────────────────

def test_normal_range_event_text_has_both_figures_and_the_om_note():
    evs = _serialized(FP_MAX, [44.0] * 10 + [47.6] * 720 + [44.0] * 10)
    assert len(evs) == 1 and evs[0]["level"] == "normal_range"
    assert evs[0]["text"] == ("Fuel pressure 47.6 psi for 12 min — above the 46 psi normal maximum, below 51 psi. "
                              "OM: acceptable for max. 3 s after a power setting change.")


def _limit_topic(evs, cat):
    from pathlib import Path
    from slingology_eis.operations import FlightAnalysis, evaluate_insights, update_fleet
    rules = json.loads((Path(__file__).resolve().parents[2] / "insight_rules.json").read_text())
    fa = FlightAnalysis(flight_id="f1", analysis_key="k", source_keys=["s"],
                        header={"date": "2026-11-28", "start_utc": "2026-11-28T10:00:00", "engine_hours_start": 10.0},
                        metrics={}, exceedances=evs, provenance={}, limits=cat)
    return next(t for t in evaluate_insights(fa, update_fleet([]), rules).to_dict()["topics"]
                if t["topic_id"] == "limit_exceedances")


def test_no_normal_range_text_says_exceed_and_every_one_has_both_figures():
    cases = [(FP_MAX, [44.0] * 10 + [47.6] * 60 + [52.0] + [47.0] * 30 + [44.0] * 10),
             (FP_MIN, [44.0] * 10 + [40.0] * 60 + [44.0] * 10),
             (OIL_MAX, [60.0] * 10 + [80.0] * 30 + [60.0] * 10)]
    for lim, values in cases:
        evs = _serialized(lim, values)
        band = [e for e in evs if e["level"] == "normal_range"]
        assert band, lim["id"]
        figures = [f"{lim.get('max_val', lim.get('min_val')):g} psi", f"{lim['outer_val']:g} psi"]
        for e in band:
            assert not EXCEED.search(e["text"]), e["text"]
            assert all(f in e["text"] for f in figures) and lim["outer_note"] in e["text"]
        topic = _limit_topic(evs, limit_catalog({"limits": [lim]}))
        insights = [i for i in topic["insights"] if i.get("level") == "normal_range"]
        assert len(insights) == 1 and insights[0]["severity"] == "info"
        text = insights[0]["message"]["text"]
        assert not EXCEED.search(text), text
        assert all(f in text for f in figures) and lim["outer_note"] in text
        for ev in insights[0]["events"]:
            assert ev["level"] == "normal_range" and not EXCEED.search(ev["text"])


def test_one_insight_per_level_per_flight():
    evs = _serialized(FP_MAX, [44.0] * 10 + [47.0] * 60 + [44.0] * 40 + [47.0] * 60 + [44.0] * 40
                      + [52.0] * 2 + [44.0] * 10)
    topic = _limit_topic(evs, limit_catalog({"limits": [FP_MAX]}))
    by_level = {(i.get("level") or "limit"): i for i in topic["insights"]}
    assert set(by_level) == {"normal_range", "limit"}
    assert len(by_level["normal_range"]["events"]) == 2 and by_level["normal_range"]["severity"] == "info"
    assert len(by_level["limit"]["events"]) == 1 and by_level["limit"]["severity"] != "info"
    assert by_level["normal_range"]["id"] != by_level["limit"]["id"]


# ── §12.1 filter preview by level ─────────────────────────────────────────────

def test_filter_preview_counts_each_level():
    from pathlib import Path
    from slingology_eis.filters import preview_limit_filter
    from slingology_eis.operations import FleetAnalysis, FlightAnalysis
    rules = json.loads((Path(__file__).resolve().parents[2] / "insight_rules.json").read_text())
    fleet = FleetAnalysis(fleet_key="fk", flight_ids=["f1"], metrics={}, provenance={})
    cat = limit_catalog({"limits": [FP_MAX]})
    evs = _serialized(FP_MAX, [44.0] * 10 + [47.0] * 60 + [44.0] * 40 + [49.0] * 60 + [44.0] * 40
                      + [52.0] * 2 + [44.0] * 10)
    fa = FlightAnalysis(flight_id="f1", analysis_key="k", source_keys=["s"],
                        header={"date": "2026-11-28", "start_utc": "2026-11-28T10:00:00", "engine_hours_start": 10.0},
                        metrics={}, exceedances=evs, provenance={}, limits=cat)
    draft = {"target": {"kind": "limit", "limit_id": "fuel_press_max"},
             "magnitude": {"mode": "absolute", "value": 2.0}, "note": "sender reads high"}
    out = preview_limit_filter([fa], fleet, rules, [], draft)
    assert out["levels"] == {"suppressed": {"normal_range": 1, "limit": 0},
                             "visible": {"normal_range": 1, "limit": 1}}
    plain = {k: v for k, v in FP_MAX.items() if k not in ("outer_val", "band_allowance_s", "outer_note")}
    fa.limits = limit_catalog({"limits": [plain]})
    assert preview_limit_filter([fa], fleet, rules, [], draft)["levels"] is None


def test_report_topic_counts_band_readings_apart_from_hard_limits():
    from slingology_eis.topics import limit_exceedances
    evs = _events(FP_MAX, [44.0] * 10 + [47.0] * 60 + [44.0] * 40 + [52.0] * 2 + [44.0] * 10)
    out = limit_exceedances(evs)
    assert out["analysis"] == ("1 OM hard-limit exceedance(s) this flight; "
                               "1 reading(s) between the OM's normal and outer figures:")
    band = [i["text"] for i in out["insights"] if i["text"].startswith("·")]
    assert len(band) == 1 and not EXCEED.search(band[0]) and "51 psi" in band[0]
    only_band = limit_exceedances(_events(FP_MAX, [44.0] * 10 + [47.0] * 60 + [44.0] * 10))
    assert only_band["analysis"].startswith("No OM hard-limit exceedances this flight; 1 reading(s)")
