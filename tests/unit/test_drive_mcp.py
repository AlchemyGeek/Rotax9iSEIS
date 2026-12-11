"""
Spec 17 §16.7 (Session C) — the Claude Desktop extension's tools with Drive:
a pull when the tools open a synced workspace (and again after
PULL_EVERY_S), a debounced push after a tool writes, pending pushes sent
when Desktop closes the connection, and Drive documents listed and fetched
by the document tools. All against the stand-in Drive.
"""
from __future__ import annotations

from pathlib import Path

from slingology_eis import host
from slingology_eis import workspace as ws
from slingology_eis.investigations import mcp_server as M

from .test_drive_source import Machine, drive, machines  # noqa: F401
from .test_drive_sync import _a_with_flights, _logs_folder


def _notes(m: Machine) -> list:
    """The flight notes, as the other computer would see them."""
    return sorted(a["note"] for a in m.call("list_annotations", {"flight_id": ws.list_flight_ids(m.ws_dir)[0]})
                  ["annotations"])


def _studies(d: Path) -> dict:
    s = d / "studies"
    return {str(p.relative_to(s)): p.read_bytes() for p in sorted(s.rglob("*")) if p.is_file()} if s.is_dir() else {}


class Tools:
    """The extension's MCP server running as computer `m`."""

    def __init__(self, m: Machine):
        self.m = m
        with m.active():
            self.server = M.Server()
        self.server.ctx["drive_push_delay_s"] = 3600

    def call(self, tool: str, args: dict | None = None) -> dict:
        with self.m.active():
            out = self.server.call_tool(tool, args or {})
        assert not out.get("isError"), out
        return out["structuredContent"]

    def close(self) -> None:
        with self.m.active():
            host.drive_on_close(self.server.ctx)


def _pair(drive, machines, tmp_path):
    a = machines("a")
    wid = _a_with_flights(a, _logs_folder(tmp_path))
    a.call("drive_link_workspace")
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": wid})
    return a, b, wid


def _annotate(m: Machine, note: str) -> None:
    m.call("save_annotation", {"flight_id": ws.list_flight_ids(m.ws_dir)[0], "ref": {"kind": "flight"}, "note": note})
    m.flush()


def test_the_extension_has_drive_on(drive, machines, tmp_path):
    a, b, _wid = _pair(drive, machines, tmp_path)
    t = Tools(b)
    assert t.server.ctx.get("drive") is True and t.server.ctx["drive_written_by"] == "extension"


def test_the_tools_pull_when_they_open_a_synced_workspace(drive, machines, tmp_path):
    a, b, wid = _pair(drive, machines, tmp_path)
    t = Tools(b)
    _annotate(a, "seen on the hangar laptop")
    t.call("flights_list", {"limit": 1})                    # first call: pulls
    assert _notes(b) == ["seen on the hangar laptop"]


def test_the_tools_pull_again_only_after_the_interval(drive, machines, tmp_path, monkeypatch):
    a, b, wid = _pair(drive, machines, tmp_path)
    t = Tools(b)
    t.call("flights_list", {"limit": 1})
    _annotate(a, "a second change")
    t.call("flights_list", {"limit": 1})                    # within the interval: no Drive round trip
    assert _notes(b) == []
    monkeypatch.setattr(M, "PULL_EVERY_S", 0.0)
    t.call("flights_list", {"limit": 1})                    # the interval has passed: pulls
    assert _notes(b) == ["a second change"]


def test_a_tool_write_is_pushed_and_reaches_the_other_computer(drive, machines, tmp_path):
    a, b, wid = _pair(drive, machines, tmp_path)
    t = Tools(b)
    t.call("study_create", {"name": "Oil temperature on climb"})
    assert b.call("drive_status")["workspace"]["pending_changes"]     # waiting for its debounced push
    t.close()                                                         # Desktop closing: pushed now
    assert b.call("drive_status")["workspace"]["pending_changes"] == []
    a.call("drive_sync_workspace")
    assert _studies(a.ws_dir) and _studies(a.ws_dir) == _studies(b.ws_dir)


def test_an_unlinked_workspace_never_touches_drive(drive, machines, tmp_path):
    a = machines("a")
    _a_with_flights(a, _logs_folder(tmp_path))
    t = Tools(a)
    t.call("study_create", {"name": "Local only"})
    t.close()
    from slingology_eis.drive import sync as ds
    assert ds.layout(drive, create=False) is None or drive.list_children(ds.layout(drive).workspaces_id) == []


def test_document_tools_list_and_fetch_drive_documents(drive, machines, tmp_path):
    docs = tmp_path / "docs"
    (docs / "Bulletins").mkdir(parents=True)
    (docs / "Bulletins" / "sb-1.md").write_text("# SB 1\nCheck the carburettor sync.\n")
    a = machines("a")
    wid = _a_with_flights(a, _logs_folder(tmp_path))
    a.call("aircraft_set", {"aircraft": {"documents_dirs": [str(docs)]}})
    a.call("drive_link_workspace")
    a.call("drive_aircraft_documents", {"enabled": True})
    b = machines("b")
    b.call("drive_discover_workspaces")
    b.call("switch_workspace", {"workspace_id": wid})
    t = Tools(b)
    listed = t.call("documents_list")["result"]
    entry = next(d for d in listed["documents"] if d["name"].endswith("sb-1.md"))
    assert entry.get("in_drive") is True
    read = t.call("document_read", {"name": entry["name"], "find": "carburettor"})
    assert "carburettor" in str(read)
    again = next(d for d in t.call("documents_list")["result"]["documents"] if d["name"] == entry["name"])
    assert not again.get("in_drive")                                 # fetched: now on this computer
