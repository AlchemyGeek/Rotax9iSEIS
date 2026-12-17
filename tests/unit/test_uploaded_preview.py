"""A skipped session of an uploaded SkyView file can be previewed: the
workspace keeps the file's copy with a sibling session's flight (Spec 02
§5.11.5). Before, the preview looked only in watched folders, so every
skipped session of an uploaded file failed to load. Synthetic logs only."""
from __future__ import annotations

import pytest

from slingology_eis import host, workspace as ws
from slingology_eis.host import RpcError

from .test_dynon_loader import NAME, _csv, _session
from .test_hour_meters import _skyview
from .test_server import isolated_packaged_home  # noqa: F401


def _ctx():
    return host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))


ENGINE_OFF = {"TACH (CAN)": 0, "RPM L": 0, "RPM R": 0, "FLOW (CAN)": 0, "Total Fuel Flow (gal/hr)": 0}


def _ground_only(engine_off=True):
    """Avionics on, engine off: still a skipped ground session (Spec 02
    v0.30); with the engine running it would be a ground run, a flight."""
    return _csv(_session(120, anchor="2026-11-28 18:00:00", values=(lambda i, st: ENGINE_OFF) if engine_off else None))


def test_a_skipped_session_of_an_uploaded_file_previews(isolated_packaged_home):  # noqa: F811
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "up", "engine_model": "912iS"}, ctx)
    flight = _skyview().decode()
    ground = _ground_only().decode().split("\n", 1)[1]          # a second power cycle, same file
    host.dispatch("import_files", {"files": [{"content": (flight.rstrip("\n") + "\n" + ground).encode(),
                                              "filename": NAME}]}, ctx)
    skipped = host.dispatch("list_exclusions", {}, ctx)["entries"]
    assert skipped and all("#s" in e["filename"] for e in skipped)
    for e in skipped:
        r = host.dispatch("preview_excluded_log", {"filename": e["filename"]}, ctx)
        assert r["source_format"] == "dynon"
        assert host.dispatch("get_excluded_log_series", {"filename": e["filename"], "channels": ["rpm"]}, ctx)


def test_an_uploaded_file_with_no_flight_says_why(isolated_packaged_home):  # noqa: F811
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "up", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _ground_only(), "filename": NAME}]}, ctx)
    e, = host.dispatch("list_exclusions", {}, ctx)["entries"]
    with pytest.raises(RpcError, match="keeps no copy") as err:
        host.dispatch("preview_excluded_log", {"filename": e["filename"]}, ctx)
    assert err.value.code == "NO_KEPT_COPY"            # told apart from a connection failure (#8)


def _upload_flight_and_ground(ctx):
    host.dispatch("create_workspace", {"name": "up", "engine_model": "912iS"}, ctx)
    flight = _skyview().decode()
    ground = _ground_only().decode().split("\n", 1)[1]
    host.dispatch("import_files", {"files": [{"content": (flight.rstrip("\n") + "\n" + ground).encode(),
                                              "filename": NAME}]}, ctx)


def test_the_skipped_list_describes_an_uploaded_session(isolated_packaged_home):  # noqa: F811
    """Date, duration and airborne minutes — dashes before, for any
    uploaded workspace — and whether the engine ran (#8 ground runs)."""
    ctx = _ctx()
    _upload_flight_and_ground(ctx)
    e, = host.dispatch("list_exclusions", {"enrich": True}, ctx)["entries"]
    assert e["date"] == "2026-11-28" and e["duration_min"] == 2 and e["airborne_min"] == 0
    assert (e["engine_data"], e["engine_ran"], e["max_rpm"]) == (True, False, 0)


def test_include_files_a_skipped_session_from_the_kept_copy(isolated_packaged_home):  # noqa: F811
    """Include did nothing on an uploaded workspace (it only rescanned
    folders); it now files the session as a flight from the kept copy."""
    ctx = _ctx()
    _upload_flight_and_ground(ctx)
    before = {r["flight_id"] for r in host.dispatch("list_flights_with_status", {}, ctx)["rows"] if r["flight_id"]}
    e, = host.dispatch("list_exclusions", {}, ctx)["entries"]
    r = host.dispatch("include_excluded_log", {"filename": e["filename"]}, ctx)
    after = {r["flight_id"] for r in host.dispatch("list_flights_with_status", {}, ctx)["rows"] if r["flight_id"]}
    assert r["flight_id"] and after == before | {r["flight_id"]}
    assert host.dispatch("list_exclusions", {}, ctx)["entries"] == []


def test_include_without_a_kept_copy_asks_for_the_file(isolated_packaged_home):  # noqa: F811
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "up", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _ground_only(), "filename": NAME}]}, ctx)
    e, = host.dispatch("list_exclusions", {}, ctx)["entries"]
    assert host.dispatch("include_excluded_log", {"filename": e["filename"]}, ctx)["outcome"] == "needs_upload"
