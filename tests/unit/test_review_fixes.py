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
