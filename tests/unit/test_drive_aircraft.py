"""
Drive sync, Session B Part 1 (Spec 17 §15.1): the aircraft record travels
with its synced workspaces — same id on every computer, its local paths
(`documents_dirs`) and workspace list never travel, an edit made on two
computers is a conflict. Against the stand-in Drive; no credentials.
"""
import json

from slingology_eis import aircraft as AC
from slingology_eis.drive import aircraft_sync as AS
from slingology_eis.drive import docset as D
from slingology_eis.drive import layout as L

from .test_drive_source import Machine, drive, machines  # noqa: F401
from .test_drive_sync import _a_with_flights, _logs_folder


def _aircraft(m: Machine) -> dict:
    return m.call("aircraft_get")["aircraft"]


def _drive_record(b, aircraft_id: str) -> dict:
    root = AS._aircraft_root(b)
    folder = next(f for f in b.list_children(root, folders_only=True) if f.name == aircraft_id)
    files = D.remote_files(b, folder.id)
    return {rel: b.download(f.id) for rel, f in files.items()}


def _linked_pair(drive, machines, tmp_path):
    a = machines("a")
    wid = _a_with_flights(a, _logs_folder(tmp_path))
    a.call("aircraft_set", {"aircraft": {"airframe": "Kit, serial 1", "documents_dirs": [str(tmp_path / "docs")]},
                            "notes": "Prop overhauled last spring.\n"})
    a.call("drive_link_workspace")
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": wid})
    return a, b, wid


def test_the_aircraft_travels_with_its_synced_workspace(drive, machines, tmp_path):
    a, b, wid = _linked_pair(drive, machines, tmp_path)
    ac_a, ac_b = _aircraft(a), _aircraft(b)
    assert ac_b["id"] == ac_a["id"] and ac_b["airframe"] == "Kit, serial 1" and ac_b["name"] == ac_a["name"]
    assert ac_b["documents_dirs"] == [] and ac_b["workspaces"] == [wid]
    assert b.call("aircraft_get")["notes"] == "Prop overhauled last spring.\n"
    in_drive = _drive_record(drive, ac_a["id"])
    assert set(in_drive) == {"aircraft.json", "notes.md"}
    rec = json.loads(in_drive["aircraft.json"])
    assert "documents_dirs" not in rec and "workspaces" not in rec       # this computer's, never travel
    # Exactly one aircraft on B: discovery didn't invent another.
    assert [x["id"] for x in AC.list_aircraft(b.root)] == [ac_a["id"]]


def test_an_aircraft_edit_reaches_the_other_computer_and_local_paths_stay(drive, machines, tmp_path):
    a, b, wid = _linked_pair(drive, machines, tmp_path)
    b.call("aircraft_set", {"aircraft": {"documents_dirs": [str(tmp_path / "b-docs")]}})
    a.call("aircraft_set", {"aircraft": {"propeller": "Three blades"}})
    a.call("drive_sync_workspace")
    got = b.call("drive_sync_workspace")
    assert got["conflicts"] == [] and "aircraft.json" in got["sync"]["pull"]["aircraft"]["pulled"]
    ac_b = _aircraft(b)
    assert ac_b["propeller"] == "Three blades"
    assert ac_b["documents_dirs"] == [str(tmp_path / "b-docs")]          # B's own, untouched
    assert _aircraft(a)["documents_dirs"] == [str(tmp_path / "docs")]


def test_the_same_aircraft_edit_on_two_computers_is_a_conflict(drive, machines, tmp_path):
    a, b, wid = _linked_pair(drive, machines, tmp_path)
    a.call("aircraft_set", {"notes": "A's notes\n"})
    b.call("aircraft_set", {"notes": "B's notes\n"})
    a.call("drive_sync_workspace")
    got = b.call("drive_sync_workspace")
    assert got["conflicts"] == ["aircraft/notes.md"]
    assert b.call("aircraft_get")["notes"] == "B's notes\n"                # B's kept
    assert _drive_record(drive, _aircraft(a)["id"])["notes.md"] == b"A's notes\n"   # A's stands
    st = b.call("drive_status")
    assert [c["path"] for c in st["aircraft"]["conflicts"]] == ["aircraft/notes.md"]
    done = b.call("drive_sync_workspace", {"take_drive": ["aircraft/notes.md"]})
    assert done["conflicts"] == [] and b.call("aircraft_get")["notes"] == "A's notes\n"


def test_no_synced_workspace_no_aircraft_in_drive(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("aircraft_set", {"notes": "x\n"})
    a.call("scan_workspace", {})
    lay = L.layout(drive, create=False)
    assert lay is None or not drive.list_children(lay.app_id, name=AS.AIRCRAFT_FOLDER)
    assert a.call("drive_status")["aircraft"] is None


def test_a_deleted_aircraft_folder_is_made_anew_and_nothing_local_goes(drive, machines, tmp_path):
    a, b, wid = _linked_pair(drive, machines, tmp_path)
    aid = _aircraft(a)["id"]
    folder = next(f for f in drive.list_children(AS._aircraft_root(drive), folders_only=True) if f.name == aid)
    drive.trash(folder.id)
    b.call("drive_sync_workspace")
    assert b.call("aircraft_get")["notes"] == "Prop overhauled last spring.\n"
    assert set(_drive_record(drive, aid)) == {"aircraft.json", "notes.md"}  # pushed again, fresh
