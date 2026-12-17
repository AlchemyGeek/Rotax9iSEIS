"""
Spec 16 acceptances 27 and 28 (D21; Spec 18 v0.3): records from another
server. A records server stub sits beside EIS in a Desktop-shaped harness —
two MCP servers, one client that lists both and routes each call to its
server, as Claude Desktop does. A scripted, Claude-shaped *Before/after* for
"the SB" (no date given) reads the records server's tool descriptions, as the
guide says, and uses whatever describes record types (when offered), searches
text and fetches by id. It finds the date, cites the record in the question's
*Scope* and under *How this was done*, appends one *Timeline* line to the
aircraft's notes with the server and record as its source, and puts no record
into *Findings*. `aircraft_note_append` without `source` is refused, and
`aircraft_get` shows the line. EIS itself never calls the stub.

27: the reference shape (Spec 18 §2, SlingologyMX's tools). 28: a logbook
app's server — `list_entries`, `get_entry`, `find_entries`, other field
names, no description of record types — to the same notebook and line.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from slingology_eis.investigations import mcp_server as M
from tests.unit.records_stub import LogbookStub, RecordsStub
from tests.unit.test_mcp import ws  # noqa: F401 — fixture
from tests.unit.test_server import isolated_packaged_home  # noqa: F401 — fixture

# What the guide tells Claude to look for in a records server's tool descriptions (Spec 16 v1.29).
CAPABILITIES = {"types": r"\bdescribes?\b.*\btypes?\b", "search": r"\bsearch", "fetch": r"\bby (its )?id\b",
                "range": r"\bdate range\b"}
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Desktop:
    """Claude Desktop, reduced to what acceptances 27–28 need: each server
    initialised and listed, tools addressed as (server, tool)."""

    def __init__(self, **servers):
        self.servers, self.tools, self.names, self._id = servers, {}, {}, 0
        for name, s in servers.items():
            info = self._rpc(name, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})["serverInfo"]
            self.names[name] = info["name"]
            self.tools[name] = {t["name"]: t for t in self._rpc(name, "tools/list")["tools"]}

    def capable(self, server, capability):
        """The one tool whose description offers `capability`, or None — by
        description, never by name (the guide's *Other servers*)."""
        found = [n for n, t in self.tools[server].items()
                 if re.search(CAPABILITIES[capability], t.get("description") or "", re.I)]
        assert len(found) <= 1, (server, capability, found)
        return found[0] if found else None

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


def _args(d, server, tool, aircraft=None, **values):
    """Fill a tool's required arguments from its schema: an aircraft-ish one
    with `aircraft`, the rest by the value whose name it contains."""
    out = {}
    for name in d.tools[server][tool]["inputSchema"].get("required", []):
        if "aircraft" in name:
            out[name] = aircraft
        else:
            out[name] = next(v for k, v in values.items() if k in name)
    return out


def _unwrap(x):
    """A record, wherever the server puts it: `{"entry": {...}}` → `{...}`."""
    return next(iter(x.values())) if isinstance(x, dict) and len(x) == 1 and isinstance(next(iter(x.values())), dict) else x


def _first_list(body: dict) -> list:
    return next(v for v in body.values() if isinstance(v, list))


def _before_after_the_sb(d, server, noun, aircraft=None):
    """The scripted *Before/after* "the SB" against whichever records server
    is beside EIS. Returns (source, date, text) as used."""
    text = d.prompt("eis", "before-after", {"change": "the SB"})
    assert "the SB" in text and "records server" in text and "aircraft_note_append" in text
    gtext = " ".join(d.call("eis", "guide")["document"].replace("**", "").split())
    assert "Other servers the owner may have connected" in gtext
    assert all(w in gtext for w in ("lists records by date range", "fetches one record by id", "searches text"))

    # Types first when the server describes them; then a text search; then the record in full.
    types = d.capable(server, "types")
    if types:
        assert d.call(server, types, _args(d, server, types, aircraft))
    search, fetch = d.capable(server, "search"), d.capable(server, "fetch")
    assert search and fetch and d.capable(server, "range")
    hits = _first_list(d.call(server, search, _args(d, server, search, aircraft, text="SB-23")))
    hit = next(h for h in hits if "completed" in json.dumps(h))
    rid = next(v for k, v in hit.items() if k == "id" or k.endswith("_id"))
    rec = _unwrap(d.call(server, fetch, _args(d, server, fetch, aircraft, id=rid)))
    date = next(v for v in rec.values() if isinstance(v, str) and ISO_DATE.match(v))
    what = next(rec[k] for k in ("description", "summary") if k in rec)
    source = f"{d.names[server]} {noun} {rid}"
    citation = f"{date} · {what} ({source})"

    # The notebook: plan and the record under How this was done; the measurement under Findings.
    st = d.call("eis", "study_create", {"name": "Before / after the SB",
                                        "question": "Did rpm at full power change after the SB?"})["study_id"]
    d.call("eis", "cell_append", {"study_id": st, "kind": "markdown", "section": 5, "source":
                                  f"The change and its date come from the owner's maintenance records: {citation}. "
                                  f"Full-power slices are split at {date} and rpm swing compared."})
    ev = d.call("eis", "code_run", {"study_id": st, "role": "evidence", "source":
                                    f"r = eis.groups('full_power', 'rpm.swing', by='date', date='{date}')\n"
                                    "eis.table(r.rows, caption='rpm swing at full power, before and after')"})
    assert ev["status"] == "ok", ev
    d.call("eis", "cell_append", {"study_id": st, "kind": "markdown",
                                  "source": "rpm swing at full power is about the same before and after (table above)."})

    # The fact goes into the notes — refused without its source, then written with it.
    for bad in ({"date": date, "text": what}, {"date": date, "text": what, "source": " "}):
        assert "source" in d.call("eis", "aircraft_note_append", bad, error=True)
    note = d.call("eis", "aircraft_note_append", {"date": date, "text": what, "source": source})
    assert note["added"] and note["timeline"] == [note["line"]] and "notes" not in note

    d.call("eis", "study_finish", {"study_id": st,
                                   "question_scope": f"- The change: {citation}.\n- Seven synthetic flights.",
                                   "shows": ["rpm swing at full power is about the same before and after (Table 1)."],
                                   "means": "The bulletin did not move full-power rpm swing on these flights.",
                                   "actions_none": "Nothing changed that needs a check."})

    cells = _by_section(d.call("eis", "study_read", {"study_id": st})["cells"])
    assert source in _text(cells[1])                    # The question → Scope and qualifications
    assert source in _text(cells[5])                    # How this was done
    findings = _text(cells[4])
    assert "rpm swing" in findings and d.names[server] not in findings and str(rid) not in findings

    notes = d.call("eis", "aircraft_get")["notes"]
    assert "## Timeline" in notes and notes.count(source) == 1 and f"- {date} — {what} ({source})" in notes
    return source, date, what


def test_acceptance_27_records_from_another_server(ws):  # noqa: F811
    pytest.importorskip("matplotlib")
    pytest.importorskip("scipy")
    mx = RecordsStub()
    d = Desktop(eis=M.Server(), mx=mx)
    assert all(t["annotations"]["readOnlyHint"] for t in d.tools["mx"].values())        # Spec 18 §1
    ac = d.call("mx", "aircraft_list")["aircraft"][0]["id"]
    source, date, what = _before_after_the_sb(d, "mx", "record", aircraft=ac)
    assert (source, date) == ("SlingologyMX record 142", "2026-01-04")
    assert what == "APL-SB-23 Rev 6 completed; governor firmware 2.4 loaded"
    # Claude used only the records server's read tools; EIS called nothing outside itself.
    assert [c[0] for c in mx.calls] == ["aircraft_list", "record_types", "records_search", "record_get"]


def test_acceptance_28_any_records_server(ws):  # noqa: F811
    """Spec 18 v0.3: other tool names, other field names, no type
    description — the same run, the same placement, the same kind of line."""
    pytest.importorskip("matplotlib")
    pytest.importorskip("scipy")
    lb = LogbookStub()
    d = Desktop(eis=M.Server(), logbook=lb)
    assert set(d.tools["logbook"]) == {"list_entries", "get_entry", "find_entries"} and not d.capable("logbook", "types")
    source, date, what = _before_after_the_sb(d, "logbook", "entry")
    assert (source, date) == ("Hangar Logbook entry LB-0031", "2026-01-04")
    assert what == "Service bulletin APL-SB-23 Rev 6 completed; governor firmware 2.4 loaded"
    assert [c[0] for c in lb.calls] == ["find_entries", "get_entry"]


def test_records_stubs_are_mcp_servers_over_stdio():
    """Both stubs run as Desktop would start them: a subprocess on stdio."""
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
    p = subprocess.run([sys.executable, "-m", "tests.unit.records_stub", "--logbook"], cwd=root, capture_output=True,
                       text=True, timeout=60, env={**os.environ, "PYTHONPATH": str(root)},
                       input="".join(json.dumps(m) + "\n" for m in msgs[:3]))
    lines = [json.loads(x) for x in p.stdout.splitlines()]
    assert lines[0]["result"]["serverInfo"]["name"] == "Hangar Logbook", p.stderr
    assert {t["name"] for t in lines[1]["result"]["tools"]} == {"list_entries", "get_entry", "find_entries"}
