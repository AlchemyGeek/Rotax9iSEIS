"""
Spec 09 v0.24 §11.2 / §12.5 (Phase 10): `list_rule_occurrences`, every
occurrence of each rule across the workspace's flights.

Synthetic only (no private logs): the engine function on hand-built
analyses (rule identity, order and its tie, Tach time, band edge, CAS
class, the `rule` argument, nothing empty), and the host operation the
three ways every operation runs (in process, over HTTP, under Pyodide in
Node.js), checked against the Flight view's rows (acceptance 38) with and
without a filter. The real-log checks of acceptance 38–39 and 45 are in
tests/contract/test_rule_occurrences_real.py.
"""
import base64

from slingology_eis.limits import limit_catalog, load_engine_config
from slingology_eis.occurrences import list_rule_occurrences, tach_at
from slingology_eis.operations import FlightAnalysis

from tests.unit.test_server import (  # noqa: F401 — fixtures
    _FLYING_PREAMBLE_LEN, _flying_log_bytes, _node_host, isolated_packaged_home, registry_server, rpc,
)

ENGINE = load_engine_config("916iS")
CATALOGUE = limit_catalog(ENGINE)


def _lim_event(limit_id, start_utc, elapsed, peak, level="limit", duration=10.0):
    lim = next(entry for entry in CATALOGUE if entry["id"] == limit_id)
    excess = peak - lim["limit_value"] if lim["limit_type"] == "MAX" else lim["limit_value"] - peak
    e = {"source": "limit", "limit_id": limit_id, "event_id": f"{limit_id}@{start_utc}", "param": lim["param"],
         "label": lim["label"], "unit": lim["unit"], "severity": lim["severity"], "limit_type": lim["limit_type"],
         "limit_value": lim["limit_value"], "observed_value": peak, "excess": round(excess, 4),
         "start_utc": start_utc, "elapsed_s": elapsed, "duration_s": duration, "level": level}
    if lim.get("outer_value") is not None:
        e["outer_value"], e["outer_note"] = lim["outer_value"], lim["outer_note"]
    return e


def _cas_event(start_utc, elapsed, classification="GROUND", reason=None):
    e = {"source": "cas", "cas_id": "ENGINE ECU", "event_id": f"cas:ENGINE ECU@{start_utc}", "start_utc": start_utc,
         "elapsed_s": elapsed, "duration_s": 12.0, "classification": classification, "phase": "WARMUP",
         "phase_uncertain": False, "context": {"rpm": 2500}}
    if reason:
        e["not_lane_check_reason"] = reason
    return e


def _fa(fid, date, events, hours=(100.0, 101.0), duration_min=60.0):
    return FlightAnalysis(
        flight_id=fid, analysis_key=f"k-{fid}", source_keys=[f"s-{fid}"],
        header={"date": date, "start_utc": f"{date}T12:00:00", "engine_hours_start": hours[0],
                "engine_hours_end": hours[1], "airport_hint": None},
        phases=[{"phase": "CRUISE", "start_s": 0.0, "end_s": duration_min * 60}],
        metrics={"duration_min": {"id": "duration_min", "value": duration_min, "unit": "min"}},
        exceedances=events, limits=CATALOGUE,
    )


def _ids(res):
    return [r["rule_id"] for r in res["rules"]]


def test_rules_are_a_target_at_one_level_and_grouped_by_severity():
    fas = [
        _fa("a", "2026-01-01", [_lim_event("fuel_press_max", "2026-01-01T12:01:00", 60, 47.0, "normal_range"),
                                _lim_event("fuel_press_max", "2026-01-01T12:05:00", 300, 52.0, "limit"),
                                _lim_event("rpm_idle_min", "2026-01-01T12:10:00", 600, 1750.0)]),
        _fa("b", "2026-01-02", [_lim_event("fuel_press_max", "2026-01-02T12:01:00", 60, 48.0, "normal_range"),
                                _lim_event("overboost", "2026-01-02T12:02:00", 120, 320.0),
                                _cas_event("2026-01-02T12:00:30", 30)]),
    ]
    res = list_rule_occurrences(fas, [], ENGINE)
    # WARNING (overboost, ENGINE ECU — the alert table's class), CAUTION, info.
    assert [r["group"] for r in res["rules"]] == ["WARNING", "WARNING", "CAUTION", "CAUTION", "info"]
    by = {r["rule_id"]: r for r in res["rules"]}
    assert set(by) == {"overboost/limit", "cas:ENGINE ECU", "fuel_press_max/limit", "rpm_idle_min/limit",
                       "fuel_press_max/normal_range"}
    band = by["fuel_press_max/normal_range"]
    assert (band["occurrence_count"], band["flight_count"]) == (2, 2)
    # Both figures on both of the limit's cards (acceptance 40); one on a limit without an outer bound.
    for rid in ("fuel_press_max/normal_range", "fuel_press_max/limit"):
        assert (by[rid]["normal_value"], by[rid]["outer_value"]) == (46.0, 51.0)
        assert by[rid]["outer_note"] and by[rid]["help"]
    assert by["rpm_idle_min/limit"]["outer_value"] is None
    ecu = by["cas:ENGINE ECU"]
    assert ecu["kind"] == "cas" and ecu["cas_class"] == "WARNING" and ecu["occurrences"][0]["classification"] == "GROUND"
    assert res["flights_total"] == 2


def test_order_within_a_group_is_frequency_then_most_recent():
    # Synthetic for acceptance 41: two CAUTION rules of equal frequency.
    fas = [
        _fa("a", "2026-01-01", [_lim_event("rpm_idle_min", "2026-01-01T12:10:00", 600, 1750.0),
                                _lim_event("volts_min", "2026-01-01T12:11:00", 660, 11.0)]),
        _fa("b", "2026-01-05", [_lim_event("volts_min", "2026-01-05T12:11:00", 660, 11.2)]),
        _fa("c", "2026-01-03", [_lim_event("rpm_idle_min", "2026-01-03T12:10:00", 600, 1740.0)]),
    ]
    res = list_rule_occurrences(fas, [], ENGINE)
    assert _ids(res) == ["volts_min/limit", "rpm_idle_min/limit"]   # 2 each; volts' last is 01-05
    fas.append(_fa("d", "2026-01-04", [_lim_event("rpm_idle_min", "2026-01-04T12:10:00", 600, 1760.0)]))
    assert _ids(list_rule_occurrences(fas, [], ENGINE)) == ["rpm_idle_min/limit", "volts_min/limit"]


def test_nothing_empty():
    # Acceptance 42: a limit with no occurrence has no rule; no events, no rules.
    fas = [_fa("a", "2026-01-01", [])]
    res = list_rule_occurrences(fas, [], ENGINE)
    assert res["rules"] == [] and res["flights_total"] == 1
    res = list_rule_occurrences([_fa("a", "2026-01-01", [_lim_event("volts_min", "2026-01-01T12:11:00", 660, 11.0)])],
                                [], ENGINE)
    assert _ids(res) == ["volts_min/limit"]


def test_tach_time_is_the_position_between_start_and_end_hours():
    fa = _fa("a", "2026-01-01", [_lim_event("volts_min", "2026-01-01T12:30:00", 1800, 11.0)], hours=(100.0, 101.0))
    occ = list_rule_occurrences([fa], [], ENGINE)["rules"][0]["occurrences"][0]
    assert occ["tach_h"] == 100.5
    assert tach_at({"engine_hours_start": None}, {}, [], 10) is None
    unplaced = _fa("b", "2026-01-02", [_lim_event("volts_min", "2026-01-02T12:30:00", 1800, 11.0)], hours=(None, None))
    r = list_rule_occurrences([fa, unplaced], [], ENGINE)["rules"][0]
    assert r["unplaced_count"] == 1 and r["occurrence_count"] == 2


def test_occurrence_fields_and_local_time():
    fa = _fa("a", "2026-01-01", [_lim_event("rpm_idle_min", "2026-01-01T12:10:00", 600, 1750.0, duration=40.0)])
    ident = {"start_local": "2026-01-01T04:00:00-08:00", "tz_abbrev": "PST", "route": ["KAAA", "KBBB"],
             "local_date": "2026-01-01"}
    res = list_rule_occurrences([fa], [], ENGINE, idents={"a": ident}, names={"a": {"name": "Hop"}})
    occ = res["rules"][0]["occurrences"][0]
    assert occ["local_start"] == "2026-01-01 04:10:00 PST"
    assert (occ["start_s"], occ["end_s"], occ["duration_s"], occ["peak"], occ["excess"]) == (600, 640.0, 40.0, 1750.0, 50.0)
    assert occ["phases"] == ["CRUISE"] and occ["suppressed"] is False and occ["suppressed_by"] is None
    assert res["flights"]["a"] == {"date": "2026-01-01", "route": "KAAA–KBBB", "name": "Hop", "airport": None}
    # Without an identification: the UTC start, marked UTC.
    occ = list_rule_occurrences([fa], [], ENGINE)["rules"][0]["occurrences"][0]
    assert occ["local_start"] == "2026-01-01 12:10:00 UTC"


def test_filters_suppress_as_the_flight_view_does_and_give_the_band_edge():
    fas = [_fa("a", "2026-01-01", [_lim_event("rpm_idle_min", "2026-01-01T12:10:00", 600, 1750.0),
                                   _lim_event("rpm_idle_min", "2026-01-01T12:20:00", 1200, 1650.0),
                                   _cas_event("2026-01-01T12:00:30", 30)])]
    filters = [{"id": "f1", "target": {"kind": "limit", "limit_id": "rpm_idle_min"},
                "magnitude": {"mode": "absolute", "value": 100}, "note": "idle set low"},
               {"id": "f2", "target": {"kind": "cas", "cas_id": "ENGINE ECU"}, "duration": {"max_event_s": 20},
                "note": "lane check"}]
    res = list_rule_occurrences(fas, filters, ENGINE)
    by = {r["rule_id"]: r for r in res["rules"]}
    idle = by["rpm_idle_min/limit"]
    assert idle["filter"] == {"filter_id": "f1", "band_edge": 1700.0, "text": "up to -100 rpm"}
    assert [o["suppressed_by"] for o in idle["occurrences"]] == ["magnitude", None]
    assert idle["suppressed_count"] == 1
    ecu = by["cas:ENGINE ECU"]
    assert ecu["filter"]["band_edge"] is None and ecu["occurrences"][0]["suppressed_by"] == "duration"
    assert ecu["suppressed_count"] == ecu["occurrence_count"] == 1


def test_rule_argument_selects_a_rule_a_limit_or_an_alert():
    fas = [_fa("a", "2026-01-01", [_lim_event("fuel_press_max", "2026-01-01T12:01:00", 60, 47.0, "normal_range"),
                                   _lim_event("fuel_press_max", "2026-01-01T12:05:00", 300, 52.0, "limit"),
                                   _cas_event("2026-01-01T12:00:30", 30)])]
    assert _ids(list_rule_occurrences(fas, [], ENGINE, rule="fuel_press_max/normal_range")) == ["fuel_press_max/normal_range"]
    assert set(_ids(list_rule_occurrences(fas, [], ENGINE, rule="fuel_press_max"))) == {
        "fuel_press_max/normal_range", "fuel_press_max/limit"}
    assert _ids(list_rule_occurrences(fas, [], ENGINE, rule="ENGINE ECU")) == ["cas:ENGINE ECU"]
    assert _ids(list_rule_occurrences(fas, [], ENGINE, rule="no_such_rule")) == []


# ── The host operation, three ways ─────────────────────────────────────────

def _ok(d):
    assert d["ok"], d
    return d["result"]


def _import(h, day: int, row_extra_fn, extra_header: str) -> str:
    log = _flying_log_bytes(date=f"2026-01-{day:02d}", extra_header=extra_header, row_extra_fn=row_extra_fn)
    imp = _ok(rpc(h, "import_files", {"files": [{"content_base64": base64.b64encode(log).decode(),
                                                  "filename": f"log_202601{day:02d}_120000_TEST.csv"}]}))
    return imp["results"][0]["flight_id"]


def _flight_view_rows(h, flight_ids):
    """Per rule: (rows, flights, suppressed rows) as the Flight view shows them."""
    out: dict = {}
    for fid in flight_ids:
        got = _ok(rpc(h, "get_flight", {"flight_id": fid}))
        state = {ev["event_id"]: ev.get("suppressed_by") for t in got["insight_set"]["topics"]
                 if t["topic_id"] == "limit_exceedances" for i in t["insights"] for ev in i.get("events") or []}
        for e in got["flight_analysis"]["exceedances"]:
            rid = f"cas:{e['cas_id']}" if e.get("source") == "cas" else f"{e['limit_id']}/{e.get('level', 'limit')}"
            n, fl, s = out.get(rid, (0, set(), 0))
            out[rid] = (n + 1, fl | {fid}, s + (1 if state.get(e["event_id"]) else 0))
    return {k: (n, len(fl), s) for k, (n, fl, s) in out.items()}


def test_list_rule_occurrences_matches_the_flight_view(registry_server):
    h = registry_server
    _ok(rpc(h, "create_workspace", {"name": "Events", "engine_model": "916iS"}))
    assert _ok(rpc(h, "list_rule_occurrences", {})) == {"flights_total": 0, "rules": [], "flights": {}}
    start = _FLYING_PREAMBLE_LEN
    ids = [
        # Fuel pressure in the band for a minute, then past the outer figure for 5 s.
        _import(h, 1, lambda i: ",52.0" if start + 400 <= i < start + 405 else (",47.0" if start + 100 <= i < start + 160 else ",44.0"),
                ",Fuel Press (PSI)"),
        _import(h, 2, lambda i: ",47.5" if start + 200 <= i < start + 300 else ",44.0", ",Fuel Press (PSI)"),
        # An ENGINE ECU alert in cruise.
        _import(h, 3, lambda i: f",2.0,{'ENGINE ECU / OIL PRESS' if start + 5 <= i < start + 25 else ''}",
                ",Oil Press (PSI),CAS Alert"),
    ]
    res = _ok(rpc(h, "list_rule_occurrences", {}))
    page = {r["rule_id"]: (r["occurrence_count"], r["flight_count"], r["suppressed_count"]) for r in res["rules"]}
    assert page == _flight_view_rows(h, ids)
    assert {"fuel_press_max/normal_range", "fuel_press_max/limit", "cas:ENGINE ECU"} <= set(page)
    assert res["flights_total"] == 3
    assert all(o["tach_h"] is not None for r in res["rules"] for o in r["occurrences"])
    groups = [r["group"] for r in res["rules"]]
    assert groups == sorted(groups, key=["WARNING", "CAUTION", "ADVISORY", "info"].index)

    # A filter on the band: suppressed occurrences are marked, counts unchanged, order unchanged.
    _ok(rpc(h, "save_filter", {"filter": {"target": {"kind": "limit", "limit_id": "fuel_press_max"},
                                          "magnitude": {"mode": "absolute", "value": 2.0}, "note": "sender reads high"}}))
    after = _ok(rpc(h, "list_rule_occurrences", {}))
    assert [r["rule_id"] for r in after["rules"]] == [r["rule_id"] for r in res["rules"]]
    page = {r["rule_id"]: (r["occurrence_count"], r["flight_count"], r["suppressed_count"]) for r in after["rules"]}
    assert page == _flight_view_rows(h, ids)
    band = next(r for r in after["rules"] if r["rule_id"] == "fuel_press_max/normal_range")
    assert band["filter"]["band_edge"] == 48.0 and band["suppressed_count"] == band["occurrence_count"]

    # Q20 / §12.5.2: a flight excluded from baselines keeps its occurrences.
    _ok(rpc(h, "exclude_flight", {"flight_id": ids[2], "reason": "test"}))
    excluded = _ok(rpc(h, "list_rule_occurrences", {}))
    assert [(r["rule_id"], r["occurrence_count"]) for r in excluded["rules"]] == [
        (r["rule_id"], r["occurrence_count"]) for r in after["rules"]]

    one = _ok(rpc(h, "list_rule_occurrences", {"rule": "ENGINE ECU"}))
    assert [r["rule_id"] for r in one["rules"]] == ["cas:ENGINE ECU"]
