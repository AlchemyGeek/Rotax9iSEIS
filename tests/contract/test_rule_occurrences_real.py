"""
Spec 09 v0.24 §12.5 (Phase 10) on the real logs — private data, skips
without it. Acceptance 38 (every rule's occurrences and flights equal the
Flight view's rows, suppressed ones included, under filters shaped like the
owner's), 39 (KACV's fuel-pressure band occurrences) and 45 (each CAS
alert's ticks). The counts are printed for the Phase 10 notes (-s).
"""
from collections import Counter, defaultdict

import pytest

from slingology_eis.limits import load_engine_config
from slingology_eis.occurrences import list_rule_occurrences, rule_id_of
from slingology_eis.operations import evaluate_insights

from ..conftest import requires_flight_logs

pytestmark = requires_flight_logs

# Filters of the shape the reference workspace carries (Spec 09 §16 Phase 9 notes).
FILTERS = [
    {"id": "f_takeoff", "target": {"kind": "limit", "limit_id": "rpm_takeoff_max"},
     "magnitude": {"mode": "absolute", "value": 30}, "note": "takeoff setpoint jitter"},
    {"id": "f_idle", "target": {"kind": "limit", "limit_id": "rpm_idle_min"},
     "magnitude": {"mode": "absolute", "value": 100}, "note": "idle set low"},
]


def _flight_view(fas, fleet, rules):
    """Per rule: (rows, flights, suppressed rows) as the Flight view shows them."""
    rows, flights, sup = Counter(), defaultdict(set), Counter()
    for fa in fas:
        iset = evaluate_insights(fa, fleet, rules, filters=FILTERS).to_dict()
        state = {ev["event_id"]: ev.get("suppressed_by") for t in iset["topics"] if t["topic_id"] == "limit_exceedances"
                 for i in t["insights"] for ev in i.get("events") or []}
        for e in fa.exceedances:
            rid = rule_id_of(e)
            rows[rid] += 1
            flights[rid].add(fa.flight_id)
            sup[rid] += 1 if state.get(e["event_id"]) else 0
    return {rid: (rows[rid], len(flights[rid]), sup[rid]) for rid in rows}


def test_acceptance_38_same_events_as_the_flight_view(real_flight_analyses, real_fleet_analysis, rules):
    if not real_flight_analyses:
        pytest.skip("needs the private logs")
    res = list_rule_occurrences(real_flight_analyses, FILTERS, load_engine_config(), fleet=real_fleet_analysis)
    page = {r["rule_id"]: (r["occurrence_count"], r["flight_count"], r["suppressed_count"]) for r in res["rules"]}
    print(f"\nacceptance 38 on {res['flights_total']} flights (rule: occurrences, flights, suppressed):")
    for r in res["rules"]:
        print(f"  {r['group']:8} {r['rule_id']:32} {page[r['rule_id']]}  unplaced {r['unplaced_count']}")
    assert page == _flight_view(real_flight_analyses, real_fleet_analysis, rules)
    # Q17: every flight of the set has engine hours, so every occurrence is placed.
    assert all(r["unplaced_count"] == 0 for r in res["rules"])
    # §12.5.3: groups in order.
    order = ["WARNING", "CAUTION", "ADVISORY", "info"]
    groups = [r["group"] for r in res["rules"]]
    assert groups == sorted(groups, key=order.index)


def test_acceptance_39_kacv(real_flight_analyses, real_fleet_analysis):
    kacv = [fa for fa in real_flight_analyses if fa.header.get("airport_hint") == "KACV"
            and fa.header.get("start_utc", "").startswith("2026-04-23T20:06")]
    if not kacv:
        pytest.skip("needs the private KACV log")
    res = list_rule_occurrences(kacv, [], load_engine_config(), fleet=real_fleet_analysis)
    by = {r["rule_id"]: r for r in res["rules"]}
    band = by["fuel_press_max/normal_range"]
    h0, h1 = kacv[0].header["engine_hours_start"], kacv[0].header["engine_hours_end"]
    assert all(h0 <= o["tach_h"] <= h1 for o in band["occurrences"])
    assert 50.4 in [o["peak"] for o in band["occurrences"]]
    assert band["normal_value"] < 50.4 < band["outer_value"]
    assert (band["normal_value"], band["outer_value"]) == (46.0, 51.0)
    assert "fuel_press_max/limit" not in by


def test_acceptance_45_cas_ticks(real_flight_analyses, real_fleet_analysis):
    if not real_flight_analyses:
        pytest.skip("needs the private logs")
    res = list_rule_occurrences(real_flight_analyses, [], load_engine_config(), fleet=real_fleet_analysis)
    cas = Counter(e["cas_id"] for fa in real_flight_analyses for e in fa.exceedances if e.get("source") == "cas")
    got = {r["cas_id"]: r for r in res["rules"] if r["kind"] == "cas"}
    assert {k: r["occurrence_count"] for k, r in got.items()} == dict(cas)
    for r in got.values():
        assert all(o["classification"] for o in r["occurrences"])
        print(f"\n{r['cas_id']}: {r['occurrence_count']} ticks, class {r['cas_class']}, group {r['group']}")
