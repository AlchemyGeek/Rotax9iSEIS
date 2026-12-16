"""
The take-off power time limit's user-facing name comes from the engine
profile. Its id stays `overboost` on every engine (filters, journal
entries, pins and shift history key on it); the 912iS is not
turbocharged, so nothing a pilot reads about this limit on a 912iS may say
"boost". The 915iS/916iS keep "Overboost" and their wording unchanged.
"""
import dataclasses
import json
import re

import pytest

from slingology_eis import help as _help
from slingology_eis.limits import limit_catalog, load_engine_config, overboost_wording
from slingology_eis.operations import analyze_flight, build_trends_panels, evaluate_insights, update_fleet
from slingology_eis.resources import resource

ENGINES = ("912iS", "915iS", "916iS")
_RULES = json.loads(resource("insight_rules.json").read_text())

_META = (
    'aircraft_ident="N999XX", product="GDU 460", system_id="123456789", '
    'unit="1", airframe_hours="10.5", engine_hours="20.1", log_version="7"\n'
)
_HEADER = "Date (yyyy-mm-dd),Time (hh:mm:ss),RPM,Oil Temp (deg F)\n"


def _rpm(i: int) -> int:
    # Idle, then 420 s at take-off power (past the 300 s limit), then cruise.
    if i < 60:
        return 1800
    if i < 480:
        return 5600
    return 5000


_LOG = (_META + _HEADER + "".join(
    f"2026-01-01,{12 + i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d},{_rpm(i)},200\n" for i in range(900)
)).encode()

# An identifier (an id, a metric key, a panel key) may contain "overboost";
# only text a pilot reads may not.
_IDENT = re.compile(r"^[a-z0-9_:/.]+(@[0-9T:.+-]+)?$")  # event ids: <limit_id>@<start>


def _strings(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)
    elif isinstance(obj, str):
        yield obj


def _boost_wording(obj) -> list[str]:
    return [s for s in _strings(obj) if "boost" in s.lower() and not _IDENT.match(s)]


@pytest.mark.parametrize("engine", ENGINES)
def test_the_catalogue_names_the_limit_from_the_profile(engine):
    cfg = load_engine_config(engine)
    ob = cfg["overboost"]
    entry = next(e for e in limit_catalog(cfg) if e["param"] == "overboost")
    assert entry["id"] == "overboost"  # the id never changes
    assert entry["label"] == f"{ob['label']} (max continuous block)"
    assert entry["note"] == ob["description"]
    assert entry["wording"] == {"label": ob["label"], "block": ob["wording"]["block"], "time": ob["wording"]["time"]}


def test_the_912is_has_no_boost_wording_and_the_turbo_engines_keep_overboost():
    w912 = overboost_wording(load_engine_config("912iS"))
    assert w912["label"] == "Take-off power time limit"
    assert "5 minutes" in w912["description"] and "take-off power" in w912["description"].lower()
    assert not _boost_wording(w912)
    for engine in ("915iS", "916iS"):
        cfg = load_engine_config(engine)
        w = overboost_wording(cfg)
        assert w["label"] == "Overboost"
        # The wording these engines always had.
        assert w["description"] == "Above 5,500 rpm or 100 % power for more than 5 minutes"
        assert next(e for e in limit_catalog(cfg) if e["param"] == "overboost")["label"] == \
            "Overboost (max continuous block)"


def test_a_profile_without_wording_reads_as_before():
    cfg = load_engine_config("916iS")
    for k in ("label", "description", "wording"):
        cfg["overboost"].pop(k)
    w = overboost_wording(cfg)
    assert w["label"] == "Overboost" and w["block"] == "overboost block" and w["time"] == "time over boost"


def _analysed(engine):
    cfg = load_engine_config(engine)
    fa = analyze_flight(_LOG, "log_20260101_120000_TEST.csv", cfg, engine)
    # The log has RPM and MAP only, so phase detection never sees it
    # airborne: a ground run, which the fleet leaves out (Spec 02 v0.30).
    # This test is about wording, so it stands in for a flight there.
    as_flight = dataclasses.replace(fa, phases=[{"phase": "CRUISE", "start_s": 0.0, "end_s": 900.0}])
    fleet = update_fleet([as_flight], engine_config=cfg)
    insights = evaluate_insights(fa, fleet, _RULES).to_dict()
    register = _help.load_register() or {"topics": []}
    panels = build_trends_panels(fleet, register, set(), engine_config=cfg)
    return cfg, fa, insights, panels


def test_a_912is_flight_says_nothing_about_boost():
    cfg, fa, insights, panels = _analysed("912iS")
    events = [e for e in fa.exceedances if e.get("limit_id") == "overboost"]
    assert events, "the synthetic flight should exceed the take-off power time limit"
    assert events[0]["label"] == "Take-off power time limit (max continuous block)"
    assert not _boost_wording(fa.exceedances)
    assert not _boost_wording(fa.limits)
    assert not _boost_wording(insights)
    # Trends: this limit's panel, and the overboost_time metric wherever it
    # sits. (Other topics' wording — map_at_takeoff — is not this limit's.)
    ours = [p for p in panels if p.get("limit_id") == "overboost"] + \
        [m for p in panels for m in p["metrics"] if m["metric_id"] == "overboost_time"]
    assert ours and not _boost_wording(ours)
    ob_panel = next(p for p in panels if p["panel"] == "limit:overboost")
    assert ob_panel["label"] == "Take-off power time limit (max continuous block)"
    # Help: the topic and every placeholder it resolves.
    entry = _help.load_help_entries()["overboost_time"]
    _, text, unresolved = _help.resolve_template(entry.template, engine_config=cfg, rules=_RULES, baseline_config={})
    assert not unresolved
    assert "boost" not in (entry.title + " " + text).lower()


def test_a_916is_flight_still_says_overboost():
    _, fa, _, panels = _analysed("916iS")
    events = [e for e in fa.exceedances if e.get("limit_id") == "overboost"]
    assert events[0]["label"] == "Overboost (max continuous block)"
    assert events[0]["note"] == "Above 5,500 rpm or 100 % power for more than 5 minutes"
    time_metric = next((m for p in panels for m in p["metrics"] if m["metric_id"] == "overboost_time"), None)
    if time_metric is not None:
        assert time_metric["phrasing"]["higher"] == "spending more time over boost than it used to"
