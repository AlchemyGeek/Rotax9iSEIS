"""Regressions for the Codex review of a97cded (R01–R07). Synthetic logs only."""
from __future__ import annotations

from slingology_eis import host, workspace as ws

from .test_server import _flying_log_bytes, isolated_packaged_home  # noqa: F401
from .test_uploaded_preview import _ctx


def _g3x(day: int) -> dict:
    return {"content": _flying_log_bytes(date=f"2026-01-{day:02d}"), "filename": f"log_202601{day:02d}_120000_TEST.csv"}


# ── R01: the reference after include, and without a fleet cache ─────────────

def test_a_missing_fleet_cache_is_rebuilt_with_the_workspace_s_exclusions(isolated_packaged_home):  # noqa: F811
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "r01", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [_g3x(1), _g3x(2), _g3x(3)]}, ctx)
    fids = sorted(host.dispatch("get_fleet", {}, ctx)["flight_ids"])
    host.dispatch("exclude_flight", {"flight_id": fids[0], "reason": "test"}, ctx)
    cached = host.dispatch("get_fleet", {}, ctx)
    (ctx["workspace_dir"] / "fleet" / "analysis.json").unlink()
    rebuilt = host.dispatch("get_fleet", {}, ctx)
    assert sorted(rebuilt["flight_ids"]) == fids[1:]
    assert rebuilt["metrics"] == cached["metrics"]
    assert not (ctx["workspace_dir"] / "fleet" / "analysis.json").exists()     # reading writes nothing


# ── R07: a ground run is never reference data, and says so ────────────────

def test_a_ground_run_is_not_reference_data_and_a_short_flight_is(isolated_packaged_home):  # noqa: F811
    from .test_dynon_loader import NAME
    from .test_ground_runs import _one_file, _run, _rows
    from .test_hour_meters import _skyview
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "r07", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview(), _run()), "filename": NAME}]}, ctx)
    run = next(r for r in _rows(ctx) if r["status"] == "ground_session")
    flight = next(r for r in _rows(ctx) if r["status"] != "ground_session")
    # Even an exclusion recorded for it (an older Include) changes nothing shown.
    ws.exclude_flight(ctx["workspace_dir"], run["flight_id"], "older")
    run = next(r for r in _rows(ctx) if r["flight_id"] == run["flight_id"])
    assert (run["reference_eligible"], run["in_baselines"], run["excluded_reason"]) == (False, None, None)
    state = host.dispatch("get_flight", {"flight_id": run["flight_id"]}, ctx)["reference_state"]
    assert state["eligible"] is False and "never reference data" in state["ineligible_reason"]
    fstate = host.dispatch("get_flight", {"flight_id": flight["flight_id"]}, ctx)["reference_state"]
    assert (fstate["eligible"], fstate["excluded"], flight["reference_eligible"]) == (True, False, True)


# ── R02: Include resolves the recording it was asked for ───────────────────

def _upload_flight_and_engine_off(ctx):
    from .test_dynon_loader import NAME
    from .test_ground_runs import _off, _one_file
    from .test_hour_meters import _skyview
    host.dispatch("create_workspace", {"name": "r02", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview(), _off()), "filename": NAME}]}, ctx)
    entry, = host.dispatch("list_exclusions", {}, ctx)["entries"]
    return entry


def _holder_keys(ctx, fid):
    return {imp.source_key for imp in ws.load_sources(ctx["workspace_dir"], fid).imports}


def test_include_is_not_fooled_by_an_unrelated_new_folder_log(isolated_packaged_home, tmp_path):  # noqa: F811
    """A retained upload's skipped session, and a watched folder holding an
    unrelated new flight: the scan files that flight first, but Include
    returns — and files — the requested recording."""
    ctx = _ctx()
    entry = _upload_flight_and_engine_off(ctx)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / _g3x(5)["filename"]).write_bytes(_g3x(5)["content"])
    host.dispatch("add_log_folder", {"path": str(logs)}, ctx)
    r = host.dispatch("include_excluded_log", {"filename": entry["filename"]}, ctx)
    assert r["outcome"] == "filed" and r["flight_id"]
    assert entry["source_key"] in _holder_keys(ctx, r["flight_id"])
    assert r["flight_id"] not in [f for f in r["scan_result"]["new_flight_ids"] if entry["source_key"] not in _holder_keys(ctx, f)]


def test_include_without_retained_bytes_says_so(isolated_packaged_home):  # noqa: F811
    from .test_dynon_loader import NAME
    from .test_ground_runs import _off
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "r02", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _off(), "filename": NAME}]}, ctx)
    entry, = host.dispatch("list_exclusions", {}, ctx)["entries"]
    r = host.dispatch("include_excluded_log", {"filename": entry["filename"]}, ctx)
    assert (r["outcome"], r["flight_id"]) == ("needs_upload", None)


def test_include_of_a_changed_recording_files_nothing_wrong(isolated_packaged_home, tmp_path):  # noqa: F811
    """The name in a watched folder now holds a different recording (a
    rolling SkyView name, or two files of one name): Include files the
    requested one from the kept copy, never the other."""
    from .test_dynon_loader import NAME
    from .test_ground_runs import _off
    ctx = _ctx()
    entry = _upload_flight_and_engine_off(ctx)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / NAME).write_bytes(_off(anchor="2026-12-20 10:00:00"))          # same name, another recording
    host.dispatch("add_log_folder", {"path": str(logs)}, ctx)
    before = set(ws.list_flight_ids(ctx["workspace_dir"]))
    r = host.dispatch("include_excluded_log", {"filename": entry["filename"]}, ctx)
    # Filed from the kept copy, which is still the requested recording —
    # not the folder's different one.
    assert r["outcome"] == "filed" and entry["source_key"] in _holder_keys(ctx, r["flight_id"])
    assert len(set(ws.list_flight_ids(ctx["workspace_dir"])) - before) == 1


def test_include_of_a_recording_already_filed_returns_that_flight(isolated_packaged_home):  # noqa: F811
    """An existing duplicate: the recording is already a flight; Include
    names it and files no second copy."""
    from slingology_eis import exclusions as X
    ctx = _ctx()
    entry = _upload_flight_and_engine_off(ctx)
    first = host.dispatch("include_excluded_log", {"filename": entry["filename"]}, ctx)
    X.set_user_override(ctx["workspace_dir"], entry["filename"], False)       # skipped again, flight still there
    n = len(ws.list_flight_ids(ctx["workspace_dir"]))
    again = host.dispatch("include_excluded_log", {"filename": entry["filename"]}, ctx)
    assert (again["outcome"], again["flight_id"]) == ("filed", first["flight_id"])
    assert len(ws.list_flight_ids(ctx["workspace_dir"])) == n


# ── R04 / R05: the reopening is recoverable ─────────────────────────────────

def _as_before_v030(ctx, fid, filename):
    """Put a ground run back as a pre-v0.30 workspace stored it: no flight,
    an automatic ground_session entry bound to the recording."""
    from slingology_eis import exclusions as X
    d = ctx["workspace_dir"]
    key = next(i.source_key for i in ws.load_sources(d, fid).imports if i.filename == filename)
    ws.remove_flight(d, fid)
    data = X.load_exclusions(d)
    data["entries"] = [e for e in data.get("entries", []) if e["filename"] != filename]
    data["entries"].append({"filename": filename, "source": "auto", "category": "ground_session", "source_key": key,
                            "reason": "no airborne phase detected", "excluded_at": "", "user_override": False})
    data.pop(ws.GROUND_RUNS_REVIEWED, None)
    X.save_exclusions(d, data)
    return key


def _ground_runs(ctx):
    from .test_ground_runs import _rows
    return [r for r in _rows(ctx) if r["status"] == "ground_session"]


def test_a_failed_filing_leaves_the_entry_for_the_next_sync(isolated_packaged_home, monkeypatch):  # noqa: F811
    from slingology_eis import exclusions as X
    from .test_dynon_loader import NAME
    from .test_ground_runs import _one_file, _run
    from .test_hour_meters import _skyview
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "r04", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview(), _run()), "filename": NAME}]}, ctx)
    run, = _ground_runs(ctx)
    key = _as_before_v030(ctx, run["flight_id"], run["filename"])
    d = ctx["workspace_dir"]
    n = len(ws.list_flight_ids(d))

    real = host.op_import_files

    async def broken(params, c):
        raise OSError("disk full")
    monkeypatch.setattr(host, "op_import_files", broken)
    host.dispatch("scan_workspace", {"analyze": False}, ctx)
    data = X.load_exclusions(d)
    assert not data.get(ws.GROUND_RUNS_REVIEWED)                                  # not marked done …
    assert [e["source_key"] for e in data["entries"] if e["category"] == "ground_session"] == [key]   # … entry kept
    assert _ground_runs(ctx) == []

    monkeypatch.setattr(host, "op_import_files", real)
    host.dispatch("scan_workspace", {"analyze": False}, ctx)                      # the next Sync recovers it
    assert len(_ground_runs(ctx)) == 1 and len(ws.list_flight_ids(d)) == n + 1
    data = X.load_exclusions(d)
    assert data[ws.GROUND_RUNS_REVIEWED] is True and data["entries"] == []
    host.dispatch("scan_workspace", {"analyze": False}, ctx)                      # idempotent
    assert len(ws.list_flight_ids(d)) == n + 1


def test_two_kept_files_of_one_name_are_both_reopened(isolated_packaged_home):  # noqa: F811
    """Different downloads sharing a file name are kept apart; grouping the
    filing by name filed only the first."""
    from .test_dynon_loader import NAME
    from .test_ground_runs import _off, _one_file, _run
    from .test_hour_meters import _skyview
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "r04b", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview(), _run()), "filename": NAME}]}, ctx)
    # A later download under the same name: its own flight (so it is kept)
    # and its own ground run.
    from .test_ground_runs import _skyview_n
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview_n(n_cruise=900), _off(),
                                                                   _run(anchor="2026-11-29 18:00:00")),
                                              "filename": NAME}]}, ctx)
    runs = _ground_runs(ctx)
    assert sorted(r["filename"] for r in runs) == [f"{NAME}#s02", f"{NAME}#s03"]
    for r in runs:
        _as_before_v030(ctx, r["flight_id"], r["filename"])
    host.dispatch("scan_workspace", {"analyze": False}, ctx)
    assert sorted(r["filename"] for r in _ground_runs(ctx)) == [f"{NAME}#s02", f"{NAME}#s03"]


def test_an_unreachable_folder_keeps_the_reopening_open(isolated_packaged_home, tmp_path):  # noqa: F811
    from slingology_eis import exclusions as X
    from .test_dynon_loader import NAME
    from .test_ground_runs import _one_file, _run
    from .test_hour_meters import _skyview
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "r05", "engine_model": "912iS"}, ctx)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / NAME).write_bytes(_one_file(_skyview(), _run()))
    host.dispatch("add_log_folder", {"path": str(logs)}, ctx)
    host.dispatch("scan_workspace", {}, ctx)
    run, = _ground_runs(ctx)
    _as_before_v030(ctx, run["flight_id"], run["filename"])
    d = ctx["workspace_dir"]
    X.add_user_exclusion(d, "someone_elses.csv", "the pilot's own")             # must survive
    logs.rename(tmp_path / "away")                                              # unplugged
    host.dispatch("scan_workspace", {"analyze": False}, ctx)
    data = X.load_exclusions(d)
    assert not data.get(ws.GROUND_RUNS_REVIEWED)
    assert {e["filename"] for e in data["entries"]} == {run["filename"], "someone_elses.csv"}
    (tmp_path / "away").rename(logs)                                            # plugged back in
    host.dispatch("scan_workspace", {}, ctx)
    assert [r["filename"] for r in _ground_runs(ctx)] == [run["filename"]]
    data = X.load_exclusions(d)
    assert data[ws.GROUND_RUNS_REVIEWED] is True
    assert [e["filename"] for e in data["entries"]] == ["someone_elses.csv"]


# ── R06: engine running time from RPM evidence ──────────────────────────────

def _frame(rpm, step_s=1.0, gaps=None):
    import pandas as pd
    t = [0.0]
    for i in range(1, len(rpm)):
        t.append(t[-1] + (gaps or {}).get(i, step_s))
    return pd.DataFrame({"datetime": pd.to_datetime("2026-12-08 16:00:00") + pd.to_timedelta(t, unit="s"), "rpm": rpm})


def test_running_time_is_what_rpm_shows_not_the_phase_span():
    """The review's case: 900 rpm for 60 s, then 540 s stopped. Below the
    warm-up threshold the phase stays ENGINE_START to the end, which read
    as 10 minutes; RPM shows one."""
    from slingology_eis.exclusions import engine_running_minutes
    assert engine_running_minutes(_frame([900] * 60 + [0] * 540)) == 1.0


def test_running_time_cases():
    from slingology_eis.exclusions import engine_running_minutes as m
    assert m(_frame([0] * 600)) == 0.0                                    # seen stopped throughout
    assert m(_frame([None] * 600)) is None                                # no RPM evidence
    import pandas as pd
    assert m(pd.DataFrame({"datetime": pd.to_datetime(["2026-12-08 16:00"]), "ias_kt": [0]})) is None   # no channel
    assert m(_frame([2000] * 60 + [0] * 60 + [2000] * 120)) == 3.0        # two starts add up
    assert m(_frame([2000] * 6 + [0] * 600)) == 0.1                       # a short run
    assert m(_frame([400] * 600)) == 0.0                                  # cranking/noise below 500: not running
    # A 30-minute hole in the log while "running" counts as one interval.
    assert m(_frame([2000] * 120, gaps={60: 1800.0})) == 2.0
    assert m(_frame([2000] * 24, step_s=5.0)) == 2.0                      # a 5 s SkyView cadence


def test_a_ground_session_row_reports_rpm_running_time_or_no_rpm(isolated_packaged_home):  # noqa: F811
    from .test_dynon_loader import NAME
    from .test_ground_runs import _one_file, _run, _rows
    from .test_hour_meters import _skyview
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "r06", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview(), _run()), "filename": NAME}]}, ctx)
    run, = [r for r in _rows(ctx) if r["status"] == "ground_session"]
    assert (run["engine_data"], run["engine_run_min"]) == (True, 10.0)    # 600 s at idle
    fa = ws.load_flight_analysis(ctx["workspace_dir"], run["flight_id"])
    assert fa.metrics["engine_run_min"] == {"id": "engine_run_min", "value": 10.0, "unit": "min"}


# ── Second review ────────────────────────────────────────────────────────────

def test_f01_include_keeps_the_recording_it_was_asked_for(isolated_packaged_home, tmp_path):  # noqa: F811
    """Two multi-session files share both the name and the session number:
    an uploaded one, its #s02 skipped (engine off), and a watched folder's,
    whose #s02 is another engine-off recording. The scan rebinds the #s02
    entry to the folder's; Include must still file the uploaded #s02 — and
    the folder's #s02 keeps its own skip."""
    from slingology_eis import exclusions as X
    from .test_dynon_loader import NAME
    from .test_ground_runs import _off, _one_file, _run
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "f01", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_run(), _off()), "filename": NAME}]}, ctx)
    entry, = host.dispatch("list_exclusions", {}, ctx)["entries"]
    assert entry["filename"] == f"{NAME}#s02"
    original = entry["source_key"]
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / NAME).write_bytes(_one_file(_run(anchor="2026-12-20 10:00:00"), _off(anchor="2026-12-20 12:00:00")))
    host.dispatch("add_log_folder", {"path": str(logs)}, ctx)

    r = host.dispatch("include_excluded_log", {"filename": entry["filename"]}, ctx)
    assert r["outcome"] == "filed" and original in _holder_keys(ctx, r["flight_id"])

    host.dispatch("scan_workspace", {}, ctx)                                    # the replacement's own decision
    data = X.load_exclusions(ctx["workspace_dir"])
    live, = [e for e in data["entries"] if e["filename"] == entry["filename"]]
    assert live["source_key"] != original and not live.get("user_override")
    held = {k for f in ws.list_flight_ids(ctx["workspace_dir"]) for k in _holder_keys(ctx, f)}
    assert original in held and live["source_key"] not in held


def test_f02_an_interrupted_filing_loses_nothing(isolated_packaged_home, monkeypatch):  # noqa: F811
    """Cancelled after classification, before the flight is filed: the
    cancellation propagates, the skip entry is still there, nothing is
    marked done, and a fresh Sync files exactly one flight for it."""
    import asyncio
    import pytest
    from slingology_eis import exclusions as X
    from .test_dynon_loader import NAME
    from .test_ground_runs import _one_file, _run
    from .test_hour_meters import _skyview
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "f02", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _one_file(_skyview(), _run()), "filename": NAME}]}, ctx)
    run, = _ground_runs(ctx)
    key = _as_before_v030(ctx, run["flight_id"], run["filename"])
    d = ctx["workspace_dir"]

    real = ws.file_uploaded

    def interrupted(*a, **k):
        raise asyncio.CancelledError()
    monkeypatch.setattr(ws, "file_uploaded", interrupted)
    with pytest.raises(asyncio.CancelledError):
        host.dispatch("scan_workspace", {"analyze": False}, ctx)
    data = X.load_exclusions(d)
    assert [e["source_key"] for e in data["entries"]] == [key]
    assert not data.get(ws.GROUND_RUNS_REVIEWED) and ws.flight_holding(d, run["filename"], key) is None

    monkeypatch.setattr(ws, "file_uploaded", real)
    host.dispatch("scan_workspace", {"analyze": False}, ctx)
    holders = [f for f in ws.list_flight_ids(d) if key in _holder_keys(ctx, f)]
    assert len(holders) == 1 and len(_ground_runs(ctx)) == 1
    data = X.load_exclusions(d)
    assert data[ws.GROUND_RUNS_REVIEWED] is True and data["entries"] == []


def test_r03_a_recording_excluded_by_identity_stays_out_until_included(isolated_packaged_home):  # noqa: F811
    """Host-level R03 with the recording's verified identity: excluded,
    uploaded again — still excluded, no flight; Included, uploaded again —
    exactly one flight."""
    from slingology_eis import exclusions as X
    from slingology_eis.loader import dynon_version, unit_source_key
    from .test_dynon_loader import NAME
    from .test_hour_meters import _skyview
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "r03b", "engine_model": "912iS"}, ctx)
    content = _skyview()
    d = ctx["workspace_dir"]
    X.add_user_exclusion(d, NAME, "a maintenance test", key=unit_source_key(content, NAME),
                         recording=dynon_version(content, NAME))
    r, = host.dispatch("import_files", {"files": [{"content": content, "filename": NAME}]}, ctx)["results"]
    assert r["classification"] == "user_defined" and ws.list_flight_ids(d) == []
    r = host.dispatch("include_excluded_log", {"filename": NAME}, ctx)
    host.dispatch("import_files", {"files": [{"content": content, "filename": NAME}]}, ctx)
    assert len(ws.list_flight_ids(d)) == 1


def test_f03_a_few_seconds_of_running_is_not_zero():
    """1, 2 and 3 s at 2,000 rpm: a positive stored time, which the row
    must not round to 0 (it read "engine off")."""
    from slingology_eis.exclusions import engine_running_minutes
    for s in (1, 2, 3):
        v = engine_running_minutes(_frame([2000] * s + [0] * 300))
        assert v == round(s / 60, 2) and v > 0


def test_f03_the_row_keeps_the_unrounded_time():
    class FA:
        metrics = {"engine_run_min": {"id": "engine_run_min", "value": 0.03, "unit": "min"}}
    assert host._engine_run_fields(FA(), "ground_session") == {"engine_run_min": 0.03, "engine_data": True}


def test_f04_no_rpm_is_not_engine_not_running():
    import pandas as pd
    from slingology_eis import exclusions as X
    base = {"datetime": pd.date_range("2026-12-08 16:00", periods=5, freq="s"), "phase": ["PRE_START"] * 5}
    zero = pd.DataFrame({**base, "rpm": [0] * 5})
    none = pd.DataFrame(base)
    blank = pd.DataFrame({**base, "rpm": [None] * 5})
    assert X.classify_for_auto_exclusion(zero, 10)[1] == "no airborne phase detected; engine not running (RPM never above 500)"
    assert X.classify_for_auto_exclusion(none, 10)[1] == "no airborne phase detected; no RPM recorded"
    assert X.classify_for_auto_exclusion(blank, 10)[1] == "no airborne phase detected; no RPM recorded"
