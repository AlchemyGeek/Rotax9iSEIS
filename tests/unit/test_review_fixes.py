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
