"""
Spec 16 acceptance 27 (D21): records from another server. A records server
stub shaped per Spec 18 sits beside EIS in a Desktop-shaped harness — two
MCP servers, one client that lists both and routes each call to its server,
as Claude Desktop does. A scripted, Claude-shaped *Before/after* for "the SB"
(no date given) finds the date in the records, cites the record in the
question's *Scope* and under *How this was done*, appends one *Timeline*
line to the aircraft's notes with the record as its source, and puts no
record into *Findings*. `aircraft_note_append` without `source` is refused,
and `aircraft_get` shows the line. EIS itself never calls the stub.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from slingology_eis.investigations import mcp_server as M
from tests.unit.records_stub import RecordsStub
from tests.unit.test_mcp import ws  # noqa: F401 — fixture
from tests.unit.test_server import isolated_packaged_home  # noqa: F401 — fixture

CITATION = "2026-01-04 · APL-SB-23 Rev 6 completed; governor firmware 2.4 loaded (SlingologyMX record 142)"


class Desktop:
    """Claude Desktop, reduced to what acceptance 27 needs: each server
    initialised and listed, tools addressed as (server, tool)."""

    def __init__(self, **servers):
        self.servers, self.tools, self._id = servers, {}, 0
        for name, s in servers.items():
            assert self._rpc(name, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})["serverInfo"]
            self.tools[name] = {t["name"]: t for t in self._rpc(name, "tools/list")["tools"]}

    def _rpc(self, server, method, params=None):
        self._id += 1
        out = self.servers[server].handle({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})
        assert "error" not in out, out
        return out["result"]

    def call(self, server, tool, args=None, error=False):
        assert tool in self.tools[server], (server, tool)
        r = self._rpc(server, "tools/call", {"name": tool, "arguments": args or {}})
        if error:
            assert r["isError"], r
            return r["content"][0]["text"]
        assert not r["isError"], r["content"][0]["text"]
        body = r["structuredContent"]
        return body["result"] if server == "eis" else body

    def prompt(self, server, name, arguments):
        return self._rpc(server, "prompts/get", {"name": name, "arguments": arguments})["messages"][0]["content"]["text"]


def _by_section(cells: list) -> dict:
    """study_read's cells grouped under the D19 section they sit in."""
    out, cur = {}, None
    for c in cells:
        if c.get("role") == "section":
            cur = c["section"]
            out.setdefault(cur, []).append(c)
            continue
        out.setdefault(cur, []).append(c)
    return out


def _text(cells: list) -> str:
    return json.dumps(cells, ensure_ascii=False)


def test_acceptance_27_records_from_another_server(ws):  # noqa: F811
    pytest.importorskip("matplotlib")
    pytest.importorskip("scipy")
    _h, _ids, _sid, _ws_id, _home = ws
    mx = RecordsStub()
    eis = M.Server()
    d = Desktop(eis=eis, mx=mx)
    assert all(t["annotations"]["readOnlyHint"] for t in d.tools["mx"].values())        # Spec 18 §1

    # The owner picks Before / after and types "the SB" — no date.
    text = d.prompt("eis", "before-after", {"change": "the SB"})
    assert "the SB" in text and "records server" in text and "aircraft_note_append" in text
    guide = d.call("eis", "guide")
    gtext = guide if isinstance(guide, str) else json.dumps(guide, ensure_ascii=False)
    assert "Other servers the owner may have connected" in gtext and "record_types" in gtext

    # Claude asks the records server: types first (Spec 18 v0.2), then a search for the bulletin.
    ac = d.call("mx", "aircraft_list")["aircraft"][0]["id"]
    types = {t["type"] for t in d.call("mx", "record_types", {"aircraft_id": ac})["types"]}
    assert {"maintenance", "directives", "equipment"} <= types
    hits = d.call("mx", "records_search", {"aircraft_id": ac, "text": "SB-23"})["records"]
    rec = next(r for r in hits if r["type"] == "maintenance")
    assert (rec["id"], rec["date"]) == ("142", "2026-01-04")
    date = rec["date"]

    # The notebook: plan and the record under How this was done; the measurement under Findings.
    st = d.call("eis", "study_create", {"name": "Before / after the SB",
                                        "question": "Did rpm at full power change after the SB?"})["study_id"]
    d.call("eis", "cell_append", {"study_id": st, "kind": "markdown", "section": 5, "source":
                                  f"The change and its date come from the owner's maintenance records: {CITATION}. "
                                  f"Full-power slices are split at {date} and rpm swing compared."})
    ev = d.call("eis", "code_run", {"study_id": st, "role": "evidence", "source":
                                    f"r = eis.groups('full_power', 'rpm.swing', by='date', date='{date}')\n"
                                    "eis.table(r.rows, caption='rpm swing at full power, before and after')"})
    assert ev["status"] == "ok", ev
    d.call("eis", "cell_append", {"study_id": st, "kind": "markdown",
                                  "source": "rpm swing at full power is about the same before and after (table above)."})

    # The fact goes into the notes — refused without its source, then written with it.
    refused = d.call("eis", "aircraft_note_append", {"date": date, "text": "APL-SB-23 Rev 6 completed"}, error=True)
    assert "source" in refused
    blank = d.call("eis", "aircraft_note_append", {"date": date, "text": "APL-SB-23 Rev 6 completed", "source": " "},
                   error=True)
    assert "source" in blank
    note = d.call("eis", "aircraft_note_append", {"date": date, "text": "APL-SB-23 Rev 6 completed; governor "
                                                  "firmware 2.4 loaded", "source": "SlingologyMX record 142"})
    assert note["added"] and note["timeline"] == [note["line"]] and "notes" not in note

    d.call("eis", "study_finish", {"study_id": st,
                                   "question_scope": f"- The change: {CITATION}.\n- Seven synthetic flights.",
                                   "shows": ["rpm swing at full power is about the same before and after (Table 1)."],
                                   "means": "The bulletin did not move full-power rpm swing on these flights.",
                                   "actions_none": "Nothing changed that needs a check."})

    cells = _by_section(d.call("eis", "study_read", {"study_id": st})["cells"])
    assert "SlingologyMX record 142" in _text(cells[1])                 # The question → Scope and qualifications
    assert "SlingologyMX record 142" in _text(cells[5])                 # How this was done
    findings = _text(cells[4])
    assert "rpm swing" in findings and "SlingologyMX" not in findings and "record 142" not in findings

    notes = d.call("eis", "aircraft_get")["notes"]
    assert "## Timeline" in notes and notes.count("SlingologyMX record 142") == 1
    assert "- 2026-01-04 — APL-SB-23 Rev 6 completed; governor firmware 2.4 loaded (SlingologyMX record 142)" in notes

    # Claude used only the record server's read tools; EIS called nothing outside itself.
    assert [c[0] for c in mx.calls] == ["aircraft_list", "record_types", "records_search"]


def test_records_stub_is_an_mcp_server_over_stdio():
    """The stub runs as Desktop would start it: a subprocess on stdio."""
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "timeline", "arguments": {"aircraft_id": "mx-ac-1", "date_from": "2026-01-01",
                                                          "date_to": "2026-01-31"}}}]
    root = Path(__file__).resolve().parents[2]
    p = subprocess.run([sys.executable, "-m", "tests.unit.records_stub"], cwd=root, capture_output=True, text=True,
                       input="".join(json.dumps(m) + "\n" for m in msgs), timeout=60,
                       env={**os.environ, "PYTHONPATH": str(root)})
    lines = [json.loads(x) for x in p.stdout.splitlines()]
    assert [m["id"] for m in lines] == [1, 2, 3], p.stderr
    assert {t["name"] for t in lines[1]["result"]["tools"]} == {
        "aircraft_list", "record_types", "records_list", "record_get", "records_search", "timeline", "guide"}
    tl = lines[2]["result"]["structuredContent"]
    assert [r["id"] for r in tl["records"]] == ["142", "141"] and tl["total"] == 2 and tl["next_offset"] is None
