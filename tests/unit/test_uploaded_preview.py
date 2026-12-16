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


def _ground_only():
    return _csv(_session(120, anchor="2026-11-28 18:00:00"))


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
    with pytest.raises(RpcError, match="keeps no copy"):
        host.dispatch("preview_excluded_log", {"filename": e["filename"]}, ctx)
