"""
Drive sync, Parts 3–4 (Spec 17 §4–§10): sync between two machines against
a folder that stands in for Google Drive — link, discovery, lazy logs, the
scan's fast path, flights added and removed, the debounced push, offline,
conflicts refused, derived documents last-writer-wins, settings without
last_view; opt-in only; turning sync off leaves the Drive copy; the
operations through in-process and HTTP. No Google credentials anywhere.
"""
import json
import threading
import time
from pathlib import Path

import pytest

from slingology_eis import data_location, host
from slingology_eis import workspace as ws
from slingology_eis import workspace_export as wx
from slingology_eis.drive import connect, oauth
from slingology_eis.drive import sync as ds
from slingology_eis.drive.source import APP_SOURCE_KEY, DRIVE_FOLDER_NAME
from slingology_eis.log_sources import DISK

from .test_drive_source import Machine, drive, machines  # noqa: F401
from .test_log_sources import _flight
from .test_server import _serve, rpc  # noqa: F401


def _logs_folder(tmp_path: Path, days=(1, 2, 3)) -> Path:
    folder = tmp_path / "pilot-logs"
    folder.mkdir(parents=True, exist_ok=True)
    for d in days:
        (folder / f"log_202601{d:02d}_120000_TEST.csv").write_bytes(_flight(d))
    return folder


def _pool_file_ids(b, lay) -> set[str]:
    return {f.id for f in b.list_children(lay.logs_id)}


def _a_with_flights(a: Machine, folder: Path) -> str:
    wid = a.call("create_workspace", {"name": "N1", "engine_model": "916iS"})["id"]
    a.call("add_log_folder", {"path": str(folder)})
    a.call("scan_workspace", {})
    return wid


# ── Opt-in (Spec 17 §4) ─────────────────────────────────────────────────────

def test_nothing_syncs_unless_the_pilot_links_it(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("save_annotation", {"flight_id": ws.list_flight_ids(a.ws_dir)[0], "ref": {"kind": "flight"}, "note": "x"})
    a.flush()
    assert ds.layout(drive, create=False) is None or drive.list_children(ds.layout(drive).workspaces_id) == []
    st = a.call("drive_status")
    assert st["workspace"]["linked"] is False and st["workspace"]["pending_changes"] == []
    entry = a.call("list_workspaces")[0]
    assert "drive_sync" not in entry


def test_an_imported_workspace_is_not_synced(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    with a.active():
        res = wx.export_workspace(a.ws_dir, tmp_path / "out", include_logs=False, sources=a.ctx["log_sources"])
    contents = wx.read_export(res.path)
    assert ds.STATE_FILE not in contents.documents            # the sync record never travels
    b = machines("b")
    with b.active():
        new = wx.import_workspace(b.ctx["registry_path"], b.ctx["workspaces_root"], contents)
    wid = new["workspace_id"] if isinstance(new, dict) else new.id
    assert ds.is_linked(b.ctx["workspaces_root"] / wid) is False
    assert "drive_sync" not in next(e for e in b.call("list_workspaces") if e["id"] == wid)


# ── Link, discover, lazy logs (Spec 17 §5, §10) ─────────────────────────────

def test_link_pushes_the_pool_documents_and_manifest(drive, machines, tmp_path):
    a = machines("a")
    wid = _a_with_flights(a, _logs_folder(tmp_path))
    out = a.call("drive_link_workspace")
    assert out["status"]["linked"] is True and out["sync"]["push"]["logs_uploaded"] == 3
    lay = ds.layout(drive)
    [folder] = drive.list_children(lay.workspaces_id)
    assert folder.name == wid
    names = {f.name for f in drive.list_children(folder.id)}
    assert {"manifest.json", "settings.json", "fleet/selection.json", "fleet/analysis.json"} <= names
    assert sum(n.endswith("/analysis.json") and n.startswith("flights/") for n in names) == 3
    assert not any(n.endswith("sources.json") or n == ds.STATE_FILE for n in names)
    man = json.loads(drive.download(next(f.id for f in drive.list_children(folder.id) if f.name == "manifest.json")))
    assert man["workspace"]["id"] == wid and len(man["flights"]) == 3
    assert {i["source_key"] for f in man["flights"] for i in f["imports"]} == \
        {f.app_properties[APP_SOURCE_KEY] for f in drive.list_children(lay.logs_id)}
    entry = a.call("list_workspaces")[0]
    assert entry["drive_sync"]["folder_id"] == folder.id
    # Linking again finds the same folder and pushes nothing new.
    again = a.call("drive_link_workspace")
    assert again["sync"]["push"]["pushed"] == [] and len(drive.list_children(lay.workspaces_id)) == 1


def test_a_new_machine_discovers_the_workspace_and_fetches_logs_only_when_opened(drive, machines, tmp_path):
    a = machines("a")
    wid = _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    lay = ds.layout(drive)
    pool = _pool_file_ids(drive, lay)

    b = machines("b")
    found = b.call("drive_discover_workspaces")["workspaces"]
    assert [(w["workspace_id"], w["status"]) for w in found] == [(wid, "added")]
    assert not (pool & set(drive.downloads))                             # no log fetched
    b.call("switch_workspace", {"workspace_id": wid})
    rows = b.call("list_flights_with_status")["rows"]
    assert len(rows) == 3
    fids = ws.list_flight_ids(b.ws_dir)
    assert fids == ws.list_flight_ids(a.ws_dir)
    for fid in fids:                                                     # the same analyses, no log read
        assert (b.ws_dir / "flights" / fid / "analysis.json").read_bytes() == \
            (a.ws_dir / "flights" / fid / "analysis.json").read_bytes()
    assert not (pool & set(drive.downloads))
    folders = b.call("get_active_workspace")["manifest"]["log_folders"]
    assert folders == [{"folder_id": f"drive:{wid}", "path": DRIVE_FOLDER_NAME, "reachable": True}]

    # A scan recognises every log by its listing (fast path): nothing read,
    # nothing new, nothing missing.
    scan = b.call("scan_workspace", {})
    assert scan["new_flight_ids"] == [] and scan["now_missing_flight_ids"] == []
    assert not (pool & set(drive.downloads))

    # Opening a flight fetches that one log, once.
    series = b.call("get_flight_series", {"flight_id": fids[0], "channels": ["rpm"]})
    assert series
    assert len(pool & set(drive.downloads)) == 1
    b.call("get_flight_series", {"flight_id": fids[0], "channels": ["rpm"]})
    assert len([d for d in drive.downloads if d in pool]) == 1
    assert len(list((b.root / "cache" / "drive_logs").glob("*.csv"))) == 1
    # The machine that linked it is told it's already here.
    assert a.call("drive_discover_workspaces")["workspaces"][0]["status"] == "linked"


def test_a_flight_added_on_one_machine_appears_on_the_other_and_a_removal_follows(drive, machines, tmp_path):
    a = machines("a")
    folder = _logs_folder(tmp_path)
    wid = _a_with_flights(a, folder)
    a.call("drive_link_workspace")
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": wid})

    (folder / "log_20260104_120000_TEST.csv").write_bytes(_flight(4))
    new = a.call("scan_workspace", {})["new_flight_ids"]
    a.call("drive_sync_workspace")
    got = b.call("drive_sync_workspace")["sync"]["pull"]
    assert got["flights_added"] == new
    assert set(ws.list_flight_ids(b.ws_dir)) == set(ws.list_flight_ids(a.ws_dir))

    # A flight that leaves one machine's workspace leaves the other's. (The
    # remove_flights operation rescans, and a flight whose log is still
    # reachable — on disk, or in the pool — comes straight back, as remove
    # always has, Spec 02 §5.5; this is the removal itself.)
    gone = ws.list_flight_ids(b.ws_dir)[0]
    with b.active():
        ws.remove_flight(b.ws_dir, gone)
    b.call("drive_sync_workspace")
    got = a.call("drive_sync_workspace")["sync"]["pull"]
    assert got["flights_removed"] == [gone] and gone not in ws.list_flight_ids(a.ws_dir)


def test_offline_changes_wait_and_go_when_drive_is_back(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    with a.active():
        ws.save_filter(a.ws_dir, {"target": {"kind": "limit", "limit_id": "oil_temp_max"},
                                  "magnitude": {"mode": "absolute", "value": 2}})
    drive.offline = True
    assert a.reply("drive_sync_workspace")["error"]["code"] == "DRIVE_UNAVAILABLE"
    st = a.call("drive_status")["workspace"]
    assert st["last_error"]["kind"] == "DriveUnavailable" and "filters.json" in st["pending_changes"]
    assert a.call("list_flights_with_status")["rows"]                    # the workspace stays usable
    drive.offline = False
    pushed = a.call("drive_sync_workspace")["sync"]["push"]["pushed"]
    assert "filters.json" in pushed and a.call("drive_status")["workspace"]["pending_changes"] == []


def test_a_write_is_pushed_after_a_quiet_moment(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    a.ctx["drive_push_delay_s"] = 0.2
    fid = ws.list_flight_ids(a.ws_dir)[0]
    a.call("save_annotation", {"flight_id": fid, "ref": {"kind": "flight"}, "note": "first"})
    a.call("save_annotation", {"flight_id": fid, "ref": {"kind": "flight"}, "note": "second"})
    assert "annotations.json" in a.call("drive_status")["workspace"]["pending_changes"]
    deadline = time.time() + 10
    while time.time() < deadline and a.call("drive_status")["workspace"]["pending_changes"]:
        time.sleep(0.1)
    assert a.call("drive_status")["workspace"]["pending_changes"] == []
    folder = drive.list_children(ds.layout(drive).workspaces_id)[0]
    ann = next(f for f in drive.list_children(folder.id) if f.name == "annotations.json")
    assert b"second" in drive.download(ann.id)


def test_settings_travel_without_this_machines_last_view(drive, machines, tmp_path):
    a = machines("a")
    wid = _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": wid})
    for m, view in ((a, "flights"), (b, "trends")):
        with m.active():
            s = ws.load_workspace_settings(m.ws_dir)
            s.last_view = {"tab": view}
            ws.save_workspace_settings(m.ws_dir, s)
    assert "settings.json" not in a.call("drive_status")["workspace"]["pending_changes"]
    with a.active():
        s = ws.load_workspace_settings(a.ws_dir)
        s.research_sensitivity = "curious"
        ws.save_workspace_settings(a.ws_dir, s)
    a.call("drive_sync_workspace")
    assert b.call("drive_sync_workspace")["conflicts"] == []
    with b.active():
        got = ws.load_workspace_settings(b.ws_dir)
    assert got.research_sensitivity == "curious" and got.last_view == {"tab": "trends"}


# ── Conflicts (Spec 17 §9) ──────────────────────────────────────────────────

def test_moving_the_data_location_sends_what_drive_is_owed_first_and_counts_the_links(drive, machines, tmp_path):
    """Spec 17 v0.11: pending pushes go before the data is copied; the move
    reports how many workspaces sync (the old copy keeps the same links)."""
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    fid = ws.list_flight_ids(a.ws_dir)[0]
    a.call("save_annotation", {"flight_id": fid, "ref": {"kind": "flight"}, "note": "before the move"})
    assert "annotations.json" in a.call("drive_status")["workspace"]["pending_changes"]
    got = a.call("change_data_location", {"path": str(tmp_path / "moved")})
    assert got["action"] == "move" and got["drive_synced"] == 1
    assert a.ws_dir.is_relative_to(tmp_path / "moved")
    st = a.call("drive_status")["workspace"]
    assert st["linked"] and st["pending_changes"] == []                 # sent before the copy, not owed by it
    folder = drive.list_children(ds.layout(drive).workspaces_id)[0]
    ann = next(f for f in drive.list_children(folder.id) if f.name == "annotations.json")
    assert b"before the move" in drive.download(ann.id)


def _filter(m: Machine, value: int) -> None:
    with m.active():
        store = ws.load_filters(m.ws_dir)
        for f in list(store.get("filters", {}).values()) if isinstance(store.get("filters"), dict) else []:
            ws.delete_filter(m.ws_dir, f["id"])
        ws.save_filter(m.ws_dir, {"target": {"kind": "limit", "limit_id": "oil_temp_max"},
                                  "magnitude": {"mode": "absolute", "value": value}})


def test_two_machines_writing_the_same_artifact_the_second_is_refused(drive, machines, tmp_path):
    a = machines("a")
    wid = _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": wid})

    _filter(a, 2)
    _filter(b, 7)
    assert "filters.json" in a.call("drive_sync_workspace")["sync"]["push"]["pushed"]
    a_copy = (a.ws_dir / "filters.json").read_bytes()

    # B pushes without pulling first: Drive's version moved, the write is refused.
    with b.active():
        refused = ds.push(b.ws_dir, drive, b.ctx["log_sources"], b.ctx["registry_path"])
    assert refused["conflicts"] == ["filters.json"] and "filters.json" not in refused["pushed"]
    folder = drive.list_children(ds.layout(drive).workspaces_id)[0]
    in_drive = next(f for f in drive.list_children(folder.id) if f.name == "filters.json")
    assert drive.download(in_drive.id) == a_copy                        # A's edit stands
    assert b'"value": 7' in (b.ws_dir / "filters.json").read_bytes()    # B's isn't lost either

    # Sync now reports it, and keeps refusing, until B reloads Drive's copy.
    st = b.call("drive_sync_workspace")
    assert st["conflicts"] == ["filters.json"]
    assert [c["path"] for c in st["status"]["conflicts"]] == ["filters.json"]
    st = b.call("drive_sync_workspace", {"take_drive": ["filters.json"]})
    assert st["conflicts"] == [] and (b.ws_dir / "filters.json").read_bytes() == a_copy


def test_a_pull_never_overwrites_a_local_change(drive, machines, tmp_path):
    a = machines("a")
    wid = _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": wid})
    _filter(a, 2)
    a.call("drive_sync_workspace")
    _filter(b, 7)
    with b.active():
        got = ds.pull(b.ws_dir, drive, b.ctx["registry_path"])
    assert got["conflicts"] == ["filters.json"] and "filters.json" not in got["pulled"]
    assert b'"value": 7' in (b.ws_dir / "filters.json").read_bytes()


def test_derived_documents_never_conflict(drive, machines, tmp_path):
    a = machines("a")
    wid = _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": wid})
    for m, tag in ((a, b"A"), (b, b"B")):
        p = m.ws_dir / "fleet" / "analysis.json"
        p.write_bytes(p.read_bytes().rstrip() + b"\n" + b" " * (1 if tag == b"A" else 2) + b"\n")
    a.call("drive_sync_workspace")
    st = b.call("drive_sync_workspace")
    assert st["conflicts"] == [] and "fleet/analysis.json" in st["sync"]["push"]["pushed"]


# ── Turning sync off (Spec 17 Q2) ───────────────────────────────────────────

def test_unlink_stops_syncing_and_leaves_the_drive_copy(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    folder = drive.list_children(ds.layout(drive).workspaces_id)[0]
    before = {f.name for f in drive.list_children(folder.id)}
    out = a.call("drive_unlink_workspace")
    assert out["linked"] is False and out["drive_copy"] == "left in place"
    assert {f.name for f in drive.list_children(folder.id)} == before
    assert "drive_sync" not in a.call("list_workspaces")[0]
    assert a.reply("drive_sync_workspace")["error"]["code"] == "DRIVE_NOT_LINKED"
    # Back on: the same folder, resumed.
    a.call("drive_link_workspace")
    assert len(drive.list_children(ds.layout(drive).workspaces_id)) == 1


# ── Revoked access turns sync off (Spec 17 Q3, v0.3) ────────────────────────

def test_revoked_access_turns_sync_off_everywhere_on_this_computer(drive, machines, tmp_path):
    a = machines("a")
    first = _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    second = a.call("create_workspace", {"name": "N2", "engine_model": "916iS"})["id"]
    a.call("add_log_folder", {"path": str(_logs_folder(tmp_path / "two", (4,)))})
    a.call("scan_workspace", {})
    a.call("drive_link_workspace")
    with a.active():
        oauth.TokenStore().save({"refresh_token": "r", "access_token": "x", "client_id": "c"})
    in_drive = {f.name for f in drive.list_children(ds.layout(drive).workspaces_id)}

    drive.revoked = True
    got = a.reply("drive_sync_workspace")
    assert got["error"]["code"] == "DRIVE_ACCESS_REVOKED" and "drive-auth" in got["error"]["message"]
    for wid in (first, second):
        st = a.call("drive_status", {"workspace_id": wid})["workspace"]
        assert st["linked"] is False and st["unlinked"]["reason"] == "access_revoked"
    assert all("drive_sync" not in w for w in a.call("list_workspaces"))
    with a.active():
        assert oauth.TokenStore().load() is None                     # the dead token is gone
    drive.revoked = False
    assert {f.name for f in drive.list_children(ds.layout(drive).workspaces_id)} == in_drive   # nothing deleted

    # Signed in again, the pilot turns sync on per workspace: the same folder, resumed.
    on = a.call("drive_link_workspace", {"workspace_id": first})
    assert on["status"]["linked"] is True and on["status"]["unlinked"] is None
    assert len(drive.list_children(ds.layout(drive).workspaces_id)) == 2


def test_a_background_push_that_finds_access_revoked_turns_sync_off(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    _filter(a, 3)                                            # a change waiting to be pushed
    drive.revoked = True
    a.ctx["drive_pusher"].touch(a.ws_dir)
    a.flush()
    st = a.call("drive_status")["workspace"]
    assert st["linked"] is False and st["unlinked"]["reason"] == "access_revoked"
    assert st["last_error"]["kind"] == "DriveAccessRevoked"


def test_no_token_or_offline_is_not_revocation(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    drive.offline = True
    assert a.reply("drive_sync_workspace")["error"]["code"] == "DRIVE_UNAVAILABLE"
    drive.offline = False
    from slingology_eis.drive.backend import DriveNotAuthorized

    def unsigned():
        raise DriveNotAuthorized("This machine isn't signed in to Google Drive; run `slingology-eis drive-auth`.")
    connect.set_backend_factory(unsigned)
    try:
        assert a.reply("drive_sync_workspace")["error"]["code"] == "DRIVE_NOT_SIGNED_IN"
    finally:
        connect.set_backend_factory(lambda: drive)
    assert a.call("drive_status")["workspace"]["linked"] is True


# ── Delete from Google Drive (Spec 17 Q2, v0.3) ─────────────────────────────

def test_delete_from_drive_shows_first_then_trashes_only_what_no_other_workspace_uses(drive, machines, tmp_path):
    a = machines("a")
    logs = _logs_folder(tmp_path)
    first = _a_with_flights(a, logs)
    a.call("drive_link_workspace")
    # A second synced workspace shares one of the logs.
    other = tmp_path / "other-logs"
    other.mkdir()
    (other / "log_20260101_120000_TEST.csv").write_bytes((logs / "log_20260101_120000_TEST.csv").read_bytes())
    second = a.call("create_workspace", {"name": "N2", "engine_model": "916iS"})["id"]
    a.call("add_log_folder", {"path": str(other)})
    a.call("scan_workspace", {})
    a.call("drive_link_workspace")
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": first})
    lay = ds.layout(drive)
    pool_before = _pool_file_ids(drive, lay)
    assert len(pool_before) == 3

    # B reads this workspace's logs from Drive: deleting there is refused.
    refused = b.reply("drive_delete_workspace", {"confirm": True})
    assert refused["error"]["code"] == "DRIVE_DELETE_REFUSED"

    plan = a.call("drive_delete_workspace", {"workspace_id": first})
    assert plan["deleted"] is False and plan["in_drive"] is True
    assert plan["logs_to_trash"] == 2 and plan["logs_kept_shared"] == 1 and plan["documents"] > 0
    assert _pool_file_ids(drive, lay) == pool_before                       # nothing changed yet
    assert a.call("drive_status", {"workspace_id": first})["workspace"]["linked"] is True

    done = a.call("drive_delete_workspace", {"workspace_id": first, "confirm": True})
    assert done["deleted"] is True and done["status"]["unlinked"]["reason"] == "deleted_from_here"
    assert len(_pool_file_ids(drive, lay)) == 1
    names = [w["workspace_id"] for w in a.call("drive_discover_workspaces")["workspaces"]]
    assert names == [second]
    a.call("switch_workspace", {"workspace_id": first})
    assert len(a.call("list_flights_with_status")["rows"]) == 3              # this computer's copy untouched

    # B, still syncing it, stops at its next sync and keeps everything.
    flights_b = sorted(ws.list_flight_ids(b.ws_dir))
    docs_b = {p.name for p in b.ws_dir.rglob("*") if p.is_file()}
    got = b.call("drive_sync_workspace")
    assert got["sync"]["drive_copy_deleted"] is True
    assert got["status"]["linked"] is False and got["status"]["unlinked"]["reason"] == "deleted_in_drive"
    assert sorted(ws.list_flight_ids(b.ws_dir)) == flights_b
    assert {p.name for p in b.ws_dir.rglob("*") if p.is_file()} == docs_b

    # Turning sync on again on A makes a fresh Drive copy.
    again = a.call("drive_link_workspace", {"workspace_id": first})
    assert again["sync"]["push"]["logs_uploaded"] == 2 and again["status"]["linked"] is True


def test_a_push_never_writes_into_a_deleted_workspace_folder(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    folder = drive.list_children(ds.layout(drive).workspaces_id)[0]
    drive.trash(folder.id)                                  # deleted by hand in Drive
    _filter(a, 5)
    with a.active():
        out = ds.push(a.ws_dir, drive, a.ctx["log_sources"], a.ctx["registry_path"])
    assert out["drive_copy_deleted"] is True and out["pushed"] == []
    assert a.call("drive_status")["workspace"]["unlinked"]["reason"] == "deleted_in_drive"


# ── Capabilities and the operations through each transport ─────────────────

@pytest.fixture(params=["in_process", "http"])
def drive_server(request, isolated_packaged_home, drive):
    yield from _serve(request, None, data_root=isolated_packaged_home)


@pytest.fixture
def isolated_packaged_home(tmp_path, monkeypatch):
    home = tmp_path / "SlingologyEIS"
    home.mkdir()
    monkeypatch.setattr(data_location, "_PACKAGED_HOME", home)
    return home


def test_drive_operations_through_each_transport(drive_server, tmp_path):
    caps = rpc(drive_server, "get_capabilities", {})["result"]["features"]
    assert caps["drive_sync"] is True
    status = rpc(drive_server, "drive_status", {})["result"]
    assert status["auth"]["signed_in"] is True and status["workspace"] is None
    assert rpc(drive_server, "drive_link_workspace", {})["error"]["code"] == "NO_ACTIVE_WORKSPACE"
    wid = rpc(drive_server, "create_workspace", {"name": "T", "engine_model": "916iS"})["result"]["id"]
    rpc(drive_server, "add_log_folder", {"path": str(_logs_folder(tmp_path, (1, 2)))})
    rpc(drive_server, "scan_workspace", {})
    linked = rpc(drive_server, "drive_link_workspace", {})["result"]
    assert linked["status"]["linked"] is True and linked["sync"]["push"]["logs_uploaded"] == 2
    synced = rpc(drive_server, "drive_sync_workspace", {"workspace_id": wid})["result"]
    assert synced["conflicts"] == [] and synced["sync"]["push"]["pushed"] == []
    found = rpc(drive_server, "drive_discover_workspaces", {})["result"]["workspaces"]
    assert [(w["workspace_id"], w["status"]) for w in found] == [(wid, "linked")]
    assert rpc(drive_server, "drive_unlink_workspace", {})["result"]["linked"] is False
    assert rpc(drive_server, "drive_sync_workspace", {"workspace_id": "ws_nope"})["error"]["code"] == "NOT_FOUND"


def test_not_signed_in_is_a_clear_error(isolated_packaged_home, monkeypatch, tmp_path):
    connect.set_backend_factory(None)
    monkeypatch.delenv(connect.ENV_FIXTURE, raising=False)
    monkeypatch.setenv(oauth.ENV_CLIENT_ID, "cid.apps")
    ctx = host.new_context(log_sources=DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "T", "engine_model": "916iS"}, ctx)
    got = host.reply({"op": "drive_link_workspace", "params": {}}, ctx)
    assert got["error"]["code"] == "DRIVE_NOT_SIGNED_IN" and "drive-auth" in got["error"]["message"]
    assert host.dispatch("drive_status", {}, ctx)["auth"] == {
        "backend": "google", "configured": True, "signed_in": False, "account": None,
        "token_file": str(oauth.token_path())}
    monkeypatch.delenv(oauth.ENV_CLIENT_ID)
    monkeypatch.setattr(oauth, "_PACKAGED_CLIENT", tmp_path / "absent.json")
    assert host.reply({"op": "drive_link_workspace", "params": {}}, ctx)["error"]["code"] == "DRIVE_NOT_CONFIGURED"


def test_the_browser_host_without_a_web_client_has_no_drive_sync(isolated_packaged_home):
    from slingology_eis.log_sources import SuppliedSources
    ctx = host.new_context(log_sources=SuppliedSources(), host="browser", emit_progress=lambda s, u: None,
                           deliver_file=lambda p, n: str(p), drive=False)
    feats = host.dispatch("get_capabilities", {}, ctx)["features"]
    assert feats["drive_sync"] is False and feats["drive_browser_sign_in"] is True
    assert host.reply({"op": "drive_link_workspace", "params": {}}, ctx)["error"]["code"] in (
        "NO_ACTIVE_WORKSPACE", "DRIVE_NOT_SIGNED_IN", "DRIVE_ERROR", "NOT_FOUND")


def test_the_browser_host_with_a_web_client_syncs_through_the_page(isolated_packaged_home, drive, tmp_path):
    """Spec 17 Session D: Drive on in the browser host; the page's token op; the page-run push."""
    from slingology_eis.drive import browser as br
    from slingology_eis.log_sources import SuppliedSources
    ctx = host.new_context(log_sources=SuppliedSources(), host="browser", emit_progress=lambda s, u: None,
                           deliver_file=lambda p, n: str(p))
    assert host.dispatch("get_capabilities", {}, ctx)["features"]["drive_sync"] is True
    assert ctx["drive_written_by"] == "browser" and isinstance(ctx["drive_pusher"], host._PagePusher) is False
    out = host.dispatch("drive_browser_token", {"configured": True, "access_token": "t0k", "expires_in": 3600,
                                                "account": "pilot@example.invalid"}, ctx)
    assert out["auth"]["account"] == "pilot@example.invalid"
    assert host.dispatch("drive_push_pending", {}, ctx) == {"pushed": 0, "pending": 0}
    host.dispatch("drive_browser_token", {"forget": True}, ctx)
    assert br.status()["signed_in"] is False
    # The token op is the browser's alone.
    sctx = host.new_context(log_sources=SuppliedSources(), host="server", emit_progress=lambda s, u: None,
                            deliver_file=lambda p, n: str(p))
    assert host.reply({"op": "drive_browser_token", "params": {}}, sctx)["error"]["code"] == "UNSUPPORTED_IN_HOST"


def test_the_page_pusher_pushes_after_the_delay(isolated_packaged_home, monkeypatch):
    pushed = []
    monkeypatch.setattr(host, "_drive_push_quietly", lambda ctx, d: pushed.append(d.name))
    ref = {"ctx": {"drive_push_delay_s": 0.0}}
    p = host._PagePusher(ref)
    p.touch(Path("/x/ws_a"))
    p.touch(Path("/x/ws_b"))
    p.cancel(Path("/x/ws_b"))
    assert p.run_due() == {"pushed": 1, "pending": 0} and pushed == ["ws_a"]
    ref["ctx"]["drive_push_delay_s"] = 3600.0
    p.touch(Path("/x/ws_c"))
    assert p.run_due() == {"pushed": 0, "pending": 1}
    p.flush()
    assert pushed == ["ws_a", "ws_c"]


# ── Sign-in from the page (Spec 17 §7, Session B) ───────────────────────────

def test_sign_in_from_the_page_and_sign_out(isolated_packaged_home, monkeypatch, tmp_path):
    import urllib.parse
    import urllib.request
    connect.set_backend_factory(None)
    monkeypatch.delenv(connect.ENV_FIXTURE, raising=False)
    monkeypatch.setenv(oauth.ENV_CLIENT_ID, "cid.apps")
    monkeypatch.setenv(oauth.ENV_CLIENT_SECRET, "secret")
    import functools
    monkeypatch.setattr(oauth, "authorize", functools.partial(oauth.authorize, post=lambda url, fields: {
        "access_token": "a", "refresh_token": "r", "expires_in": 3600, "scope": oauth.SCOPE}))
    ctx = host.new_context(log_sources=DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))

    def browser(url):          # the pilot approving: Google redirects to the loopback
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        urllib.request.urlopen(f"{q['redirect_uri']}/?code=c&state={q['state']}", timeout=5).read()
    ctx["drive_open_browser"] = lambda url: threading.Thread(target=browser, args=(url,), daemon=True).start()

    started = host.dispatch("drive_sign_in", {"timeout_s": 10}, ctx)
    assert started["state"] in ("waiting", "done") and started["url"].startswith(oauth.AUTH_URL)
    deadline = time.time() + 10
    while host.dispatch("drive_sign_in_status", {}, ctx)["state"] == "waiting" and time.time() < deadline:
        time.sleep(0.05)
    st = host.dispatch("drive_sign_in_status", {}, ctx)
    assert st["state"] == "done" and st["auth"]["signed_in"] is True
    assert host.dispatch("drive_sign_out", {}, ctx)["signed_out"] is True
    assert host.dispatch("drive_sign_in_status", {}, ctx)["auth"]["signed_in"] is False


def test_dynon_upload_folder_and_second_machine(drive, machines, tmp_path):
    from .test_dynon_loader import NAME, _csv, _flight
    a = machines("a")
    wid = a.call("create_workspace", {"name": "test", "engine_model": "912iS"})["id"]
    data = _csv(_flight("2026-12-12 10:00:00"), _flight(n_cruise=900))
    results = a.call("import_files", {"files": [{"filename": NAME, "content": data}]})["results"]
    folder = tmp_path / "watched"
    folder.mkdir()
    (folder / NAME).write_bytes(data)
    a.call("add_log_folder", {"path": str(folder)})
    a.call("scan_workspace", {})

    def ends(machine):
        return [machine.call("get_flight_series", {"flight_id": r["flight_id"], "channels": ["rpm"]})
                ["rpm"][-1][0] for r in results]

    assert ends(a) == [789, 989]
    a.call("drive_link_workspace")
    assert len(_pool_file_ids(drive, ds.layout(drive))) == 1
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": wid})
    assert ends(b) == ends(a)
    # A different climb/descent is not an extension. Append stationary rows instead.
    prefix = _flight("2026-12-12 10:00:00")
    from .test_dynon_loader import _session
    longer = _csv(prefix + _session(30, anchor="2026-12-12 10:00:00", st0=len(prefix) + 0.06))
    answer = a.call("import_files", {"files": [{"filename": NAME, "content": longer}]})
    assert answer["results"][0]["classification"] == "updated"
    a.call("drive_sync_workspace")
    got = b.call("drive_sync_workspace")
    assert ends(b) == ends(a) == [819, 989]
    # The second computer is told which flight another computer extended.
    assert got["sync"]["pull"]["flights_updated"] == [results[0]["flight_id"]]
    assert got["sync"]["pull"]["flights_added"] == []
    assert len(_pool_file_ids(drive, ds.layout(drive))) == 2
