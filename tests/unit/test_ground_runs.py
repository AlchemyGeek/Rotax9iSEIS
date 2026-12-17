"""#8, Spec 02 v0.30 §5.11.2: a session with no airborne phase in which
the engine ran is a flight — a ground run, status *Ground session*,
never fleet data; one in which it never ran is still skipped. Existing
skipped ground runs are reopened once. Synthetic logs only."""
from __future__ import annotations

import json

from slingology_eis import exclusions as X, host, workspace as ws
from slingology_eis.limits import load_engine_config
from slingology_eis.operations import analyze_flight, update_fleet

from .test_dynon_loader import NAME, RUNNING, _csv, _session
from .test_hour_meters import _skyview
from .test_server import _flying_log_bytes, isolated_packaged_home  # noqa: F401
from .test_uploaded_preview import ENGINE_OFF, _ctx


def _run(anchor="2026-11-28 18:00:00", n=600):
    return _csv(_session(n, anchor=anchor, values=lambda i, st: RUNNING))   # idling on the ground


def _off(anchor="2026-11-28 19:00:00"):
    return _csv(_session(120, anchor=anchor, values=lambda i, st: ENGINE_OFF))


def _one_file(*sessions: bytes) -> bytes:
    head, *rest = sessions
    return (head.decode().rstrip("\n") + "".join("\n" + s.decode().split("\n", 1)[1].rstrip("\n") for s in rest) + "\n").encode()


def _rows(ctx):
    return [r for r in host.dispatch("list_flights_with_status", {}, ctx)["rows"] if r["flight_id"]]


def test_a_ground_run_is_a_flight_shown_as_a_ground_session(isolated_packaged_home):  # noqa: F811
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "gr", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview(), _run(), _off()), "filename": NAME}]}, ctx)
    rows = _rows(ctx)
    run, = [r for r in rows if r["status"] == "ground_session"]
    flight, = [r for r in rows if r["status"] == "analyzed"]
    assert (run["in_baselines"], flight["in_baselines"]) == (None, True)
    assert run["duration_min"] and run["insight_count"] is not None
    fleet = host.dispatch("get_fleet", {}, ctx)
    fleet = fleet.get("fleet", fleet)
    assert run["flight_id"] not in fleet["flight_ids"] and flight["flight_id"] in fleet["flight_ids"]
    skipped, = host.dispatch("list_exclusions", {}, ctx)["entries"]          # the engine-off session only
    assert skipped["reason"] == "no airborne phase detected; engine not running (RPM never above 500)"


def test_the_fleet_never_holds_a_ground_run():
    cfg = load_engine_config("912iS")
    fa_run = analyze_flight(_run(), NAME, cfg, "912iS")
    fa_flight = analyze_flight(_skyview(), NAME, cfg, "912iS")
    assert X.is_ground_run(fa_run) and not X.is_ground_run(fa_flight)
    assert update_fleet([fa_run, fa_flight], engine_config=cfg).flight_ids == [fa_flight.flight_id]


def test_g3x_ground_run_and_engine_off_session():
    """Every format: a G3X log that never leaves the ground is a ground run
    when the engine ran, a skipped ground session when it didn't."""
    import pandas as pd
    from slingology_eis.loader import load_log_bytes
    from slingology_eis.phases import detect_phases
    on_ground = _flying_log_bytes(n_cruise=0).split(b"\n")
    ground = b"\n".join(on_ground[:1 + 25]) + b"\n"              # header + start, warm-up, taxi: before takeoff
    df = detect_phases(load_log_bytes(ground, "log_20260101_120000_TEST.csv")[0], verbose=False)
    assert X.engine_ran(df)
    assert X.classify_for_auto_exclusion(df, 10) == (None, None)
    df_off = df.assign(rpm=0.0)
    assert X.classify_for_auto_exclusion(df_off, 10)[0] == "ground_session"
    assert not X.engine_ran(pd.DataFrame({"ias_kt": [0, 0]}))     # no RPM at all: avionics only


def test_skipped_ground_runs_are_reopened_once(isolated_packaged_home):  # noqa: F811
    """A workspace from before v0.30 has its uploaded ground run skipped;
    Sync files it as a flight from the kept copy, leaves the engine-off
    session skipped, and marks the review done."""
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "gr", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview(), _run(), _off()), "filename": NAME}]}, ctx)
    d = ctx["workspace_dir"]
    run = next(r for r in _rows(ctx) if r["status"] == "ground_session")
    # Back to how a pre-v0.30 workspace stored it: no flight, an auto entry.
    ws.remove_flight(d, run["flight_id"])
    data = X.load_exclusions(d)
    data["entries"].append({**data["entries"][0], "filename": run["filename"], "reason": "no airborne phase detected",
                            "source_key": None})
    data.pop(ws.GROUND_RUNS_REVIEWED, None)
    X.save_exclusions(d, data)
    assert [r["status"] for r in _rows(ctx)] == ["analyzed"]

    host.dispatch("scan_workspace", {"analyze": False}, ctx)
    assert sorted(r["status"] for r in _rows(ctx)) == ["analyzed", "ground_session"]
    after = X.load_exclusions(d)
    assert after[ws.GROUND_RUNS_REVIEWED] is True
    assert [e["reason"] for e in after["entries"]] == ["no airborne phase detected; engine not running (RPM never above 500)"]
    assert ws.reopen_ground_runs(d) == []                         # once only
    json.dumps(after)


def test_uploading_a_skipped_ground_run_again_files_it_and_clears_the_entry(isolated_packaged_home):  # noqa: F811
    """No copy was kept (none of the file's sessions was a flight), so the
    reopening can't file it; uploading it again does, and the old Skipped
    entry goes with it."""
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "gr", "engine_model": "912iS"}, ctx)
    d = ctx["workspace_dir"]
    X.add_auto_exclusion(d, NAME, "ground_session", "no airborne phase detected")      # as before v0.30
    r, = host.dispatch("import_files", {"files": [{"content": _run(), "filename": NAME}]}, ctx)["results"]
    assert r["classification"] == "new"
    assert [x["status"] for x in _rows(ctx)] == ["ground_session"]
    assert host.dispatch("list_exclusions", {}, ctx)["entries"] == []


# ── Short flights (Spec 02 v0.30 rule 2: ordinary flights) ─────────────────────────────────────

def _short():
    """A SkyView flight airborne about 5 minutes: under the 10-minute minimum."""
    return _skyview_n(n_cruise=200)


def _skyview_n(n_cruise):
    from .test_hour_meters import _skyview as base  # noqa: F401  (same builder, shorter cruise)
    from .test_server import _flying_rows
    from .test_dynon_loader import _csv as csv_, _session as session_
    prof = _flying_rows(n_cruise=n_cruise) + [(2000, 10, 100.0, 0)] * 30 + [(0, 0, 100.0, 0)] * 5

    def values(i, _st):
        rpm, ias, alt, vs = prof[i]
        return {"TACH (CAN)": rpm, "RPM L": rpm, "Indicated Airspeed (knots)": ias, "Pressure Altitude (ft)": alt,
                "Vertical Speed (ft/min)": vs, "FLOW (CAN)": 6.5 if rpm else 0}
    return csv_(session_(len(prof), anchor="2026-12-08 17:00:10", values=values))


def test_a_short_flight_is_an_ordinary_flight_in_reference(isolated_packaged_home):  # noqa: F811
    """Owner: short flights are flown for analysis (a prop pitch test)."""
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "sf", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _short(), "filename": NAME}]}, ctx)
    row, = _rows(ctx)
    assert (row["status"], row["in_baselines"], row["excluded_reason"]) == ("short_flight", True, None)
    assert host.dispatch("list_exclusions", {}, ctx)["entries"] == []
    fleet = host.dispatch("get_fleet", {}, ctx)
    assert row["flight_id"] in fleet.get("fleet", fleet)["flight_ids"]


def test_a_skipped_short_flight_is_reopened(isolated_packaged_home):  # noqa: F811
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "sf", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview(), _short()), "filename": NAME}]}, ctx)
    d = ctx["workspace_dir"]
    short = next(r for r in _rows(ctx) if r["status"] == "short_flight")
    ws.remove_flight(d, short["flight_id"])
    data = X.load_exclusions(d)
    data["entries"].append({"filename": short["filename"], "source": "auto", "category": "short_flight",
                            "reason": "below minimum flight duration (5 min < 10 min)", "excluded_at": "", "user_override": False})
    data.pop(ws.GROUND_RUNS_REVIEWED, None)
    X.save_exclusions(d, data)
    host.dispatch("scan_workspace", {"analyze": False}, ctx)
    statuses = sorted(r["status"] for r in _rows(ctx))
    assert statuses == ["analyzed", "short_flight"]
    assert X.load_exclusions(d)["entries"] == []


def test_a_ground_session_row_says_how_long_the_engine_ran(isolated_packaged_home):  # noqa: F811
    """An engine run, and an engine-off session the pilot included: both
    Ground session rows; the row says which (#8)."""
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "gr", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview(), _run(), _off()), "filename": NAME}]}, ctx)
    off, = host.dispatch("list_exclusions", {}, ctx)["entries"]
    host.dispatch("include_excluded_log", {"filename": off["filename"]}, ctx)
    rows = {r["filename"]: r for r in _rows(ctx)}
    runs = sorted(r["engine_run_min"] for r in rows.values() if r["status"] == "ground_session")
    assert runs[0] == 0 and runs[1] > 5
    assert all(r["engine_run_min"] is None for r in rows.values() if r["status"] != "ground_session")
