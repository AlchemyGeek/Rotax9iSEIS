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


# ── The aircraft's documents (Spec 17 §15.2–§15.3) ──────────────────────────

from slingology_eis.drive import documents_sync as DD  # noqa: E402


def _docs(tmp_path, name="Manuals"):
    d = tmp_path / name
    (d / "sub").mkdir(parents=True, exist_ok=True)
    (d / "pom.md").write_text("# Limits\nMax oil 130 C.\n# Procedures\nWarm up first.\n")
    (d / "sub" / "sb-001.txt").write_text("Service bulletin one: check the hose.\n")
    return d


def _docs_pair(drive, machines, tmp_path):
    a = machines("a")
    wid = _a_with_flights(a, _logs_folder(tmp_path))
    docs = _docs(tmp_path)
    a.call("aircraft_set", {"aircraft": {"documents_dirs": [str(docs)]}})
    a.call("drive_link_workspace")
    on = a.call("drive_aircraft_documents", {"enabled": True})
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": wid})
    return a, b, docs, on


def _names(m):
    return [d["name"] for d in m.call("documents_list")["documents"]]


def test_the_switch_needs_a_synced_workspace_and_shows_what_would_go(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    a.call("aircraft_set", {"aircraft": {"documents_dirs": [str(_docs(tmp_path))]}})
    st = a.call("drive_aircraft_documents")
    assert st["enabled"] is False and st["preview"]["documents"] == 2 and st["preview"]["bytes"] > 0
    assert a.reply("drive_aircraft_documents", {"enabled": True})["error"]["code"] == "DRIVE_NOT_LINKED"


def test_documents_list_on_another_computer_before_any_is_fetched(drive, machines, tmp_path):
    a, b, docs, on = _docs_pair(drive, machines, tmp_path)
    assert on["enabled"] is True and on["in_drive"] == 2
    assert _aircraft(b).get("documents_sync") is True                       # the switch travelled
    got = b.call("documents_list")["documents"]
    assert [d["name"] for d in got] == _names(a) == ["pom.md", "sub/sb-001.txt"]
    assert all(d["in_drive"] for d in got) and [d["pages"] for d in got] == [2, 1]   # pages came with them
    owned = DD.owned_root(b.root, _aircraft(b)["id"])
    assert not [p for p in owned.rglob("*") if p.is_file()]                  # nothing fetched yet


def test_reading_a_document_fetches_it_once(drive, machines, tmp_path):
    a, b, docs, on = _docs_pair(drive, machines, tmp_path)
    before = len(drive.downloads)
    page = b.call("document_read", {"name": "pom.md", "find": "oil"})
    assert page["name"] == "pom.md" and page["page_count"] == 2
    fetched = len(drive.downloads) - before
    assert fetched == 1
    b.call("document_read", {"name": "pom.md", "page": 2})
    b.call("drive_sync_workspace")
    assert len(drive.downloads) - before == fetched                          # kept, not fetched again
    listed = {d["name"]: d for d in b.call("documents_list")["documents"]}
    assert "in_drive" not in listed["pom.md"] and listed["sub/sb-001.txt"]["in_drive"] is True


def test_a_change_at_the_source_reaches_a_fetched_copy(drive, machines, tmp_path):
    a, b, docs, on = _docs_pair(drive, machines, tmp_path)
    b.call("document_read", {"name": "pom.md"})
    (docs / "pom.md").write_text("# Limits\nMax oil 125 C.\n")
    a.call("drive_sync_workspace")
    got = b.call("drive_sync_workspace")
    assert "Manuals/pom.md" in got["sync"]["pull"]["documents"]["pulled"]
    assert "125" in b.call("document_read", {"name": "pom.md"})["pages"][0]["text"]


def test_eis_never_writes_the_pilots_own_folder(drive, machines, tmp_path):
    a, b, docs, on = _docs_pair(drive, machines, tmp_path)
    folder = DD._folder(drive, _aircraft(a)["id"])
    f = D.remote_files(drive, folder.id)["Manuals/pom.md"]
    drive.update_file(f.id, b"# Changed elsewhere\n")                     # changed in Drive by someone else
    got = a.call("drive_sync_workspace")
    assert "documents/Manuals/pom.md" in got["conflicts"]
    assert (docs / "pom.md").read_text().startswith("# Limits")              # the pilot's file stays
    st = a.call("drive_status")["aircraft"]["documents"]
    assert [c["path"] for c in st["conflicts"]] == ["documents/Manuals/pom.md"]


def test_a_source_deletion_removes_the_fetched_copy_but_never_a_pilot_file(drive, machines, tmp_path):
    a, b, docs, on = _docs_pair(drive, machines, tmp_path)
    b.call("document_read", {"name": "pom.md"})
    (docs / "pom.md").unlink()
    got = a.call("drive_sync_workspace")
    assert got["conflicts"] == []
    b.call("drive_sync_workspace")
    assert _names(b) == ["sub/sb-001.txt"]
    # A's own remaining file, gone from Drive by hand, is not deleted at A: it goes up again.
    folder = DD._folder(drive, _aircraft(a)["id"])
    drive.trash(D.remote_files(drive, folder.id)["Manuals/sub/sb-001.txt"].id)
    a.call("drive_sync_workspace")
    assert (docs / "sub" / "sb-001.txt").is_file()
    a.call("drive_sync_workspace")
    assert "Manuals/sub/sb-001.txt" in D.remote_files(drive, folder.id)


def test_deleting_the_documents_from_drive_turns_the_switch_off_everywhere(drive, machines, tmp_path):
    a, b, docs, on = _docs_pair(drive, machines, tmp_path)
    b.call("document_read", {"name": "pom.md"})
    plan = a.call("drive_delete_aircraft_documents")
    assert plan["deleted"] is False and plan["documents"] == 2
    done = a.call("drive_delete_aircraft_documents", {"confirm": True})
    assert done["deleted"] is True
    assert a.call("drive_aircraft_documents")["enabled"] is False
    assert (docs / "pom.md").is_file()                                       # nothing local deleted
    b.call("drive_sync_workspace")
    assert b.call("drive_aircraft_documents")["enabled"] is False
    assert _names(b) == ["pom.md"]                                           # what B fetched stays readable
