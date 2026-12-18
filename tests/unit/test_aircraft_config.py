"""Spec 19 — synthetic exports only."""
import base64
import json
from types import SimpleNamespace

import pytest

from slingology_eis import aircraft_config as ac
from slingology_eis.limits import load_engine_config
from slingology_eis.operations import analyze_flight
from .test_dynon_loader import NAME, _csv, _flight, _session, _gap_psi, _throttle
from .test_server import _node_host, isolated_packaged_home, registry_server, rpc  # noqa: F401


def pair(flag="", alarm="OFF", slot="c37_p8", cal=0):
    dfg = f"""version=17.6.2
ems1={{
{slot}={{
valid=1
name=PRIVATE
id=PRIVATE
alarm_type={alarm}
}}
can_map={{
valid=1
id=MAP (CAN)
}}
}}
ems_user_cal={{
valid={cal}
}}
"""
    sfg = f"""sensor={{
id=PRIVATE
function=PRESSURE
name=PRIVATE
name=OIL
name=FUEL
{flag}
}}
sensor={{
id=MAP (CAN)
function=PRESSURE
name=MAP
}}
"""
    return dfg.encode(), sfg.encode()


def test_identity_and_privacy():
    a, x = ac.parse(*pair())
    b, y = ac.parse(*pair(alarm="SELF-CLEAR"))
    assert a == b and x["observation_id"] != y["observation_id"]
    assert "PRIVATE" not in json.dumps([a, x])
    assert a == ac.parse(*pair("differential=0"))[0]
    assert a["config_id"] != ac.parse(*pair("differential=1"))[0]["config_id"]
    blocked, _ = ac.parse(*pair(cal=1))
    assert blocked["config_id"] != a["config_id"] and not ac.sender(blocked)[0]
    dfg, sfg = pair()
    for files in [(dfg, b""), (b"", sfg), (b"broken", sfg), (dfg, b"sensor={")]:
        with pytest.raises(ValueError):
            ac.parse(*files)
    missing, _ = ac.parse(dfg.replace(b"PRIVATE", b"OTHER"), sfg)
    assert "UNKNOWN_SENSOR_ID" in missing["problems"] and not ac.sender(missing)[0]
    duplicate, _ = ac.parse(dfg + dfg.replace(b"version=17.6.2", b""), sfg)
    assert "DUPLICATE_SLOT" in duplicate["problems"]
    mirror, _ = ac.parse(dfg + dfg[dfg.index(b"ems1"):].replace(b"ems1", b"ems2"), sfg)
    assert not mirror["problems"] and not ac.sender(mirror)[0]


@pytest.mark.parametrize("order", [1, -1])
def test_adjacent_brackets(order):
    t = {"start_recorded": True, "time_source": "gps", "start_utc": "2025-01-01T10:15Z",
         "end_utc": "2025-01-01T10:20Z"}
    def check(points, chosen=None):
        obs = [{"config_id": key, "exported_at": f"2025-01-01T10:{m:02d}Z"} for m, key in points[::order]]
        group = {"observations": obs, "assignments": [{"config_id": chosen, "flight_ids": ["f"]}] if chosen else []}
        return ac.applicable(group, "f", t)
    same = [(0, "A"), (30, "A")]
    assert check(same) == ("bracketed", "A")
    assert check(same, "B") == ("conflicting", None)
    assert check(same + [(10, "B")], "A") == ("confirmed", "A")
    for extra in [[(10, "B")], [(10, "B"), (10, "A")], [(18, "A")]]:
        assert check(same + extra) == ("unknown", None)
    assert check(same[:1]) == check(same[1:]) == ("unknown", None)
    t["start_recorded"] = False
    assert check(same) == ("unknown", None)


@pytest.mark.parametrize("inference", ["outside_air", "manifold", "unknown"])
@pytest.mark.parametrize("flag", ["", "0", "1", "invalid"])
def test_resolution_and_warnings(flag, inference):
    d, _ = ac.parse(*pair("differential=" + flag if flag else "", slot="c37_p12"))
    group = {"aircraft_idents": ["sample"], "configurations": [d], "observations": [],
             "assignments": [{"config_id": d["config_id"], "flight_ids": ["f"]}]}
    ref = {"inference": inference, "requires_manifold": True, "has_readings": True}
    fa = SimpleNamespace(header={"aircraft": {"ident": "sample"}, "skyview_pressure": ref},
                         quality=[], flight_id="f")
    ac.evaluate(fa, {"groups": [group]})
    plain = flag in ("", "0")
    assert bool(fa.quality) == plain
    expected = "Plain entry" if plain else "Qualified"
    if flag == "invalid":
        expected = "Unverified"
    elif inference == ("manifold" if plain else "outside_air"):
        expected = "Conflicting — unverified"
    assert ref["assessment"]["state"] == expected
    d["assignments"] = [a for a in d["assignments"] if a["slot"] != "can_map"]
    ac.evaluate(fa, {"groups": [group]})
    assert ref["assessment"]["state"] == "Unverified" and bool(fa.quality) == plain
    ac.evaluate(fa, {"groups": []})
    assert not fa.quality and "assessment" not in ref


@pytest.mark.parametrize("engine", ["912iS", "915iS", "916iS"])
def test_warning_depends_on_profile(engine):
    cfg = load_engine_config(engine)
    assert cfg["fuel_press_reference"] == "manifold"
    data = _csv(_session(240, values=_throttle(lambda m: 43.5 - _gap_psi(m))))
    warn = analyze_flight(data, NAME, cfg, engine)
    cfg = dict(cfg)
    del cfg["fuel_press_reference"]
    info = analyze_flight(data, NAME, cfg, engine)
    assert any(q["code"] == "FUEL_PRESS_NOT_MANIFOLD_REFERENCED" for q in warn.quality)
    assert any(q["code"] == "FUEL_PRESS_REFERENCED_TO_MAP" for q in info.quality)
    assert info.exceedances == warn.exceedances and info.metrics == warn.metrics


def test_config_roundtrip(registry_server):
    def call(op, **params):
        reply = rpc(registry_server, op, params)
        assert reply["ok"], reply
        return reply["result"]

    def upload(name, content):
        return {"filename": name, "content_base64": base64.b64encode(content).decode()}

    call("create_workspace", name="Synthetic", engine_model="912iS")
    assert call("aircraft_config")["groups"] == []
    fid = call("import_files", files=[upload(NAME, _csv(_flight()))])["results"][0]["flight_id"]
    ids = call("aircraft_config")["groups"][0]["aircraft_idents"]
    def change(action, **params):
        return call("aircraft_config", action=action, aircraft_idents=ids, **params)["groups"][0]
    for day, alarm in [(10, "OFF"), (14, "SELF-CLEAR")]:
        d, s = pair(alarm=alarm)
        result = change("import", files=[upload("x.dfg", d), upload("y.sfg", s)],
                        exported_at=f"2026-12-{day}T15:00Z")
    assert len(result["configurations"]) == 1 and len(result["observations"]) == 2
    assert result["recordings"][0]["pressure"]["assessment"]["applicability"] == "bracketed"
    key = result["configurations"][0]["config_id"]
    result = change("assign", config_id=key, flight_ids=[fid])
    assert result["recordings"][0]["pressure"]["assessment"]["applicability"] == "confirmed"
    fa = call("get_flight", flight_id=fid)["flight_analysis"]
    assert fa["header"]["skyview_pressure"]["assessment"]["state"] == "Plain entry"
    assert sum(q["code"] == ac.PLAIN for q in fa["quality"]) == 1
    assert call("get_fleet")["pressure_counts"] == {"Plain entry": 1}
    assert "pressure_counts" not in call("get_fleet", include_pressure_counts=False)
    assert call("get_trends_panels")["pressure_counts"] == {"Plain entry": 1}
    setting = next(s for s in call("list_changed_settings")["settings"] if s["ref_id"].startswith("aircraft_config:"))
    assert setting["entry_id"]
    call("reset_setting", ref_id=setting["ref_id"])
    assert not call("aircraft_config")["groups"][0]["assignments"]
    assert not change("remove", config_id=key)["configurations"]


def test_history_export_rollback_and_removal(tmp_path, monkeypatch):
    from slingology_eis import workspace as ws, workspace_export as wx
    reg = tmp_path / "registry.json"
    root = tmp_path / "workspaces"
    d = root / ws.create_workspace(reg, root, "Synthetic", "912iS").id
    logs = tmp_path / "logs"
    logs.mkdir()
    ws.add_log_folder(d, str(logs), reg)
    (logs / NAME).write_bytes(_csv(_flight()))
    ws.scan_workspace(d, reg)
    fid, = ws.list_flight_ids(d)
    ids = ac.settings(d, {})["groups"][0]["aircraft_idents"]
    def change(action, **params):
        return ac.settings(d, dict(action=action, aircraft_idents=ids, **params))["groups"][0]

    def add(day, flag):
        dfg, sfg = pair(flag, alarm=str(day))
        return change("import", files=[dict(filename="x.dfg", content=dfg), dict(filename="x.sfg", content=sfg)],
                      exported_at=f"2026-12-{day}T00:00Z")
    for day in (14, 10, 13, 11):
        group = add(day, "differential=1" if day > 12 else "")
    assert len(group["configurations"]) == 2 and len(group["observations"]) == 4
    assert group["recordings"][0]["pressure"]["assessment"]["applicability"] == "unknown"
    key = group["configurations"][0]["config_id"]
    before = ac.read(d)
    original = ws.save_flight_analysis
    def fail(*args):
        original(*args)
        raise OSError("test failure")
    with monkeypatch.context() as m:
        m.setattr(ws, "save_flight_analysis", fail)
        with pytest.raises(OSError):
            change("assign", config_id=key, flight_ids=[fid])
    assert ac.read(d) == before
    assert ws.load_flight_analysis(d, fid).header["skyview_pressure"]["assessment"]["applicability"] == "unknown"
    change("assign", config_id=key, flight_ids=[fid])
    ws.save_annotation(d, fid, {"kind": "flight"}, "keep")
    ws.exclude_flight(d, fid, "keep")
    obs = group["observations"][2]
    changed = change("date", observation_id=obs["observation_id"], exported_at="2026-12-11T20:00Z")
    assert changed["recordings"][0]["pressure"]["assessment"]["applicability"] == "confirmed"
    assert ws.annotations_for_flight(d, fid) and ws.load_selection(d).excluded
    out = tmp_path / "out"
    out.mkdir()
    exported = wx.export_workspace(d, out)
    other = root / wx.import_workspace(reg, root, wx.read_export(exported.path)).id
    assert ac.read(other) == ac.read(d)
    assert ws.remove_flight(d, fid)
    assert not ac.read(d)["groups"][0]["assignments"]


def test_pressure_state_only_on_fuel_events():
    from .test_rule_occurrences import _fa, _lim_event, list_rule_occurrences, ENGINE
    events = [_lim_event(k, "2026-01-01T12:30:00", 1800, 60) for k in ("fuel_press_max", "volts_min")]
    fa = _fa("a", "2026-01-01", events)
    fa.header["skyview_pressure"] = {"assessment": {"state": "Plain entry"}}
    rules = list_rule_occurrences([fa], [], ENGINE)["rules"]
    assert len(rules) == 2
    for rule in rules:
        occurrence, = rule["occurrences"]
        assert occurrence.get("pressure_state") == ("Plain entry" if rule["rule_id"].startswith("fuel_press") else None)


def test_calibration_flags_control_resolution():
    dfg, sfg = pair()
    def parse(fields):
        return ac.parse(dfg.replace(b"valid=0", fields), sfg)[0]
    assert parse(b"valid=0\nname=DEFAULT\nnum_points=3") == ac.parse(dfg, sfg)[0]
    for bad in (b"", b"valid=?", b"valid=0\nvalid=1"):
        definition = parse(bad)
        assert "MALFORMED_BLOCK" in definition["problems"]
        assert not ac.sender(definition)[0]


def test_configuration_change_repairs_missing_warning(tmp_path):
    from slingology_eis import workspace as ws
    from .test_dynon_loader import _analysed
    fa = _analysed(_csv(_flight()))
    ws.save_flight_analysis(tmp_path, fa)
    ids = [fa.header["aircraft"]["ident"]]
    dfg, sfg = pair()
    result = ac.settings(tmp_path, dict(action="import", aircraft_idents=ids,
        files=[dict(filename="x.dfg", content=dfg), dict(filename="x.sfg", content=sfg)]))
    group = result["groups"][0]
    params = dict(action="assign", aircraft_idents=ids, flight_ids=[fa.flight_id],
                  config_id=group["configurations"][0]["config_id"])
    ac.settings(tmp_path, params)
    path = tmp_path / "flights" / fa.flight_id / "analysis.json"
    saved = json.loads(path.read_text())
    saved["quality"] = [q for q in saved["quality"] if q["code"] != ac.PLAIN]
    path.write_text(json.dumps(saved))
    ac.settings(tmp_path, params)
    repaired = ws.load_flight_analysis(tmp_path, fa.flight_id)
    assert repaired.header == saved["header"]
    assert sum(q["code"] == ac.PLAIN for q in repaired.quality) == 1


def test_empty_configuration_skips_flight_reads(tmp_path, monkeypatch):
    from slingology_eis import host, workspace as ws
    (tmp_path / ac.DOCUMENT).write_text('{"groups":[]}')
    monkeypatch.setattr(ws, "load_flight_analysis", lambda *_: pytest.fail("unexpected read"))
    assert host._pressure_counts({"workspace_dir": tmp_path}, SimpleNamespace(flight_ids=["f"])) == {}
