"""B1 (issue #2 review round): a SkyView recording's identity doesn't move
as its download grows. The GPS start is rounded from the median of a
session's later GPS rows, so it can shift by a second between a partial and
a complete download; it stays in the digest (which proves identity) but not
in the lookup head. Synthetic logs only."""
from __future__ import annotations

import json

import pytest

from slingology_eis import host, loader as L, workspace as ws

from .test_dynon_loader import RUNNING, NAME, _csv, _session
from slingology_eis.log_sources import DiskLogSource, DiskSources

from .test_server import _flying_log_bytes, _flying_rows, isolated_packaged_home  # noqa: F401

LATER = NAME.replace("12-12", "12-13")


def _flight_4hz() -> list[str]:
    """A flight that clears the airborne gate and the short-flight rule,
    logged at 4 Hz as the SkyView can."""
    prof = _flying_rows(n_cruise=700) + [(2000, 10, 100.0, 0)] * 30 + [(0, 0, 100.0, 0)] * 5

    def values(_i, st):
        rpm, ias, alt, vs = prof[min(int(st), len(prof) - 1)]
        return {"TACH (CAN)": rpm, "RPM L": rpm, "Indicated Airspeed (knots)": ias, "Pressure Altitude (ft)": alt,
                "Vertical Speed (ft/min)": vs, "FLOW (CAN)": 6.5 if rpm else 0}
    return _session(4 * len(prof), anchor="2026-12-11 14:00:00", cadence=0.25, st0=0.10, values=values)


# Before B1 this cut's head differed from the complete download's (the
# GPS start rounded a second apart), so the two were never compared.
PARTIAL = 2571


@pytest.mark.parametrize("cadence,n", [(0.25, 1200), (0.5, 800), (1.0, 600), (5.0, 300)])
def test_the_lookup_head_and_prefix_check_hold_at_every_length(cadence, n):
    rows = _session(n, anchor="2026-12-11 14:00:00", cadence=cadence, st0=0.10)
    whole = _csv(rows)
    full = L.dynon_version(whole, NAME)
    assert full["session"] != full["digest"] and full["v"] == L.RECORDING_VERSION
    for k in range(40, n, max(1, n // 100)):
        part = L.dynon_version(_csv(rows[:k]), NAME)
        assert part["session"] == full["session"], k
        assert L.dynon_version(whole, NAME, count=k)["digest"] == part["digest"], k


def test_a_whole_download_s_digest_is_unchanged():
    # Stored digests (sources.json, exclusions, Drive manifests) stay valid:
    # this is the digest the loader before B1 gave the same bytes.
    # The engine running, as the fixture's rows were when the digest was taken.
    rows = _session(300, anchor="2026-12-11 14:00:00", cadence=0.25, st0=0.10, values=lambda i, st: RUNNING)
    assert L.dynon_version(_csv(rows), NAME)["digest"] == \
        "afb47aebb2d439c9713b10df2ded6781cf9cc332ed43b01bc1ffc404d3ba3cfa"


def test_different_recordings_still_get_different_heads():
    a = L.dynon_version(_csv(_session(200, anchor="2026-12-11 14:00:00", cadence=0.25)), NAME)
    b = L.dynon_version(_csv(_session(200, anchor="2026-12-11 15:00:00", cadence=0.25)), NAME)
    assert a["session"] != b["session"]


def test_a_continuation_still_has_no_lookup_head():
    v = L.dynon_version(_csv(_session(200, anchor="2026-12-11 14:00:00", st0=632.0)), NAME)
    assert v["session"] == v["digest"]


@pytest.fixture
def folder(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    reg, root = tmp_path / "registry.json", tmp_path / "workspaces"
    d = root / ws.create_workspace(reg, root, "test", "912iS").id
    ws.add_log_folder(d, str(logs), reg)
    return d, reg, logs


def test_a_4hz_partial_then_complete_download_is_one_flight(folder):
    d, reg, logs = folder
    rows = _flight_4hz()
    (logs / NAME).write_bytes(_csv(rows[:PARTIAL]))
    fid, = ws.scan_workspace(d, reg).new_flight_ids
    (logs / LATER).write_bytes(_csv(rows))
    result = ws.scan_workspace(d, reg)
    assert result.new_flight_ids == [] and ws.list_flight_ids(d) == [fid]
    assert ws.analysed_import(ws.load_sources(d, fid)).filename == LATER     # promoted to the complete one


def _stale(d, fid):
    """Make a flight's stored versions look as a workspace from before B1
    left them: no "v", and a lookup head this loader doesn't compute."""
    p = d / "flights" / fid / "sources.json"
    doc = json.loads(p.read_text())
    for imp in doc["imports"]:
        imp["recording"].pop("v")
        imp["recording"]["session"] = "0" * 64
    p.write_text(json.dumps(doc))


def test_a_workspace_from_before_b1_reads_and_refreshes_on_the_next_scan(folder):
    d, reg, logs = folder
    rows = _flight_4hz()
    (logs / NAME).write_bytes(_csv(rows[:PARTIAL]))
    fid, = ws.scan_workspace(d, reg).new_flight_ids
    _stale(d, fid)
    src = ws.load_sources(d, fid)
    assert ws.read_source_bytes(d, src) is not None                          # still verifies: same digest
    assert ws.pending_work(d) == ([], [])
    result = ws.scan_workspace(d, reg)
    assert result.new_flight_ids == [] and result.rematched_flight_ids == []
    rec = ws.load_sources(d, fid).imports[0].recording
    assert ws.head_is_current(rec) and rec["session"] != "0" * 64
    (logs / LATER).write_bytes(_csv(rows))
    assert ws.scan_workspace(d, reg).new_flight_ids == [] and ws.list_flight_ids(d) == [fid]


def test_a_stale_head_is_refreshed_when_a_longer_download_is_uploaded(isolated_packaged_home):  # noqa: F811
    ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "B1", "engine_model": "912iS"}, ctx)
    rows = _flight_4hz()
    first = host.dispatch("import_files", {"files": [{"content": _csv(rows[:PARTIAL]), "filename": NAME}]}, ctx)
    fid = first["results"][0]["flight_id"]
    _stale(ctx["workspace_dir"], fid)
    second = host.dispatch("import_files", {"files": [{"content": _csv(rows), "filename": LATER}]}, ctx)
    assert [(r["classification"], r["flight_id"]) for r in second["results"]] == [("updated", fid)]
    assert ws.head_is_current(ws.analysed_import(ws.load_sources(ctx["workspace_dir"], fid)).recording)


def test_copies_of_one_recording_stay_together_while_one_head_is_stale(folder):
    # The same recording in two downloads (the second also holds a later
    # power cycle) is one flight with two imports. A workspace mid-upgrade
    # can hold one import's record refreshed and the other's not.
    d, reg, logs = folder
    rows = _flight_4hz()[:PARTIAL]
    (logs / NAME).write_bytes(_csv(rows))
    (logs / LATER).write_bytes(_csv(rows, _session(60, anchor="2026-12-11 18:00:00")))
    fid, = ws.scan_workspace(d, reg).new_flight_ids
    p = d / "flights" / fid / "sources.json"
    doc = json.loads(p.read_text())
    assert len({i["source_key"] for i in doc["imports"]}) == 2
    doc["imports"][1]["recording"].pop("v")
    doc["imports"][1]["recording"]["session"] = "0" * 64
    p.write_text(json.dumps(doc))
    assert len(ws.selected_imports(ws.load_sources(d, fid))) == 2


def test_an_uploaded_analysed_import_with_a_stale_head_still_yields_to_a_longer_folder_copy(
        isolated_packaged_home, tmp_path):  # noqa: F811
    # An older workspace: the analysed import is an uploaded partial download
    # (never read by the folder walk), the complete one sits in a watched
    # folder as an alternate, and both records predate B1. The full-sync
    # reconciliation refreshes the uploaded head and promotes the folder copy.
    ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "B1", "engine_model": "912iS"}, ctx)
    d = ctx["workspace_dir"]
    rows = _flight_4hz()
    fid = host.dispatch("import_files", {"files": [{"content": _csv(rows[:PARTIAL]), "filename": NAME}]},
                        ctx)["results"][0]["flight_id"]
    partial_analysis = (d / "flights" / fid / "analysis.json").read_bytes()
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / LATER).write_bytes(_csv(rows))
    host.dispatch("add_log_folder", {"path": str(logs)}, ctx)
    host.dispatch("scan_workspace", {}, ctx)
    src = ws.load_sources(d, fid)
    partial = next(i for i in src.imports if i.log_folder_path == ws.UPLOADED_SOURCE)
    assert ws.analysed_import(src).filename == LATER and len(src.imports) == 2
    # Back to how such a workspace was left: analysis on the uploaded partial.
    (d / "flights" / fid / "analysis.json").write_bytes(partial_analysis)
    p = d / "flights" / fid / "sources.json"
    doc = json.loads(p.read_text())
    for imp in doc["imports"]:
        imp["recording"].pop("v")
        imp["recording"]["session"] = "0" * 64
    p.write_text(json.dumps(doc))
    assert ws.analysed_import(ws.load_sources(d, fid)).source_key == partial.source_key

    host.dispatch("scan_workspace", {}, ctx)
    src = ws.load_sources(d, fid)
    assert ws.analysed_import(src).filename == LATER and ws.list_flight_ids(d) == [fid]
    assert all(ws.head_is_current(i.recording) for i in src.imports)


class _Costly(DiskLogSource):
    """A folder read like Drive: a read is a download, so the scan settles
    an unchanged file from its inventory. Counts the files it reads."""
    costly_reads = True
    reads: list = []

    async def aread(self, relative_path):
        _Costly.reads.append(relative_path)
        return await super().aread(relative_path)


class _CostlySources(DiskSources):
    def __call__(self, folder):
        return _Costly(folder.path)


def test_a_stale_longer_copy_on_a_costly_source_is_refreshed_for_reconciliation(isolated_packaged_home, tmp_path):  # noqa: F811
    # As the test above, but the complete download is on a source the scan
    # doesn't read when its inventory says it's unchanged (Drive): the
    # reconciliation refreshes that head too, reading only what it compares.
    ctx = host.new_context(log_sources=_CostlySources(), emit_progress=lambda s, u: None,
                           deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "B1", "engine_model": "912iS"}, ctx)
    d = ctx["workspace_dir"]
    rows = _flight_4hz()
    fid = host.dispatch("import_files", {"files": [{"content": _csv(rows[:PARTIAL]), "filename": NAME}]},
                        ctx)["results"][0]["flight_id"]
    partial_analysis = (d / "flights" / fid / "analysis.json").read_bytes()
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / LATER).write_bytes(_csv(rows))
    (logs / "log_20260101_120000_TEST.csv").write_bytes(_flying_log_bytes())     # another flight, unrelated
    host.dispatch("add_log_folder", {"path": str(logs)}, ctx)
    host.dispatch("scan_workspace", {}, ctx)
    assert ws.analysed_import(ws.load_sources(d, fid)).filename == LATER
    (d / "flights" / fid / "analysis.json").write_bytes(partial_analysis)
    p = d / "flights" / fid / "sources.json"
    doc = json.loads(p.read_text())
    for imp in doc["imports"]:
        imp["recording"].pop("v")
        imp["recording"]["session"] = "0" * 64
    p.write_text(json.dumps(doc))

    _Costly.reads = []
    host.dispatch("scan_workspace", {}, ctx)
    src = ws.load_sources(d, fid)
    assert ws.analysed_import(src).filename == LATER and all(ws.head_is_current(i.recording) for i in src.imports)
    assert "log_20260101_120000_TEST.csv" not in _Costly.reads                 # nothing unrelated downloaded
