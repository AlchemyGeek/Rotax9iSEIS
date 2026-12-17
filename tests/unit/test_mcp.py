"""
Spec 16 §4.1–§4.2: the MCP server, a façade over the host.

- Parity: each tool's result equals its operation's JSON — fetched
  independently through the host — after the tool's documented trim
  (investigations/mcp_tools.py), and the tool calls exactly the
  operations it declares.
- Every result carries the engine version and the workspace id; writing
  tools are annotated as such; with no workspace every tool answers
  "no workspace yet".
- The stdio transport (a real subprocess), and acceptance 8: every tool
  runs from the CLI with byte-identical JSON.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from slingology_eis import __version__, serialize
from slingology_eis.investigations import mcp_server as M
from slingology_eis.investigations import mcp_tools as T
from tests.unit.test_research_ops import FULL_POWER, FP_START, _import, _ok
from tests.unit.test_server import InProcess, isolated_packaged_home, rpc  # noqa: F401 — fixture

WRITING = {"code_run", "study_create", "cell_append", "study_rerun", "study_accept", "study_discard", "study_finish",
           "inbox_resolve", "question_resolve", "workspace_use", "study_followup", "cell_edit", "aircraft_note_append"}
TOOL_COUNT = 37


@pytest.fixture
def ws(isolated_packaged_home):
    h = InProcess()
    _ok(rpc(h, "create_workspace", {"name": "MCP", "engine_model": "916iS"}))
    ids = [_import(h, f"2026-01-0{n}") for n in range(1, 8)]
    docs = isolated_packaged_home.parent / "mcp-docs"
    docs.mkdir(exist_ok=True)
    (docs / "om.md").write_text("# Engine\n\n## Boost\n\nFive minutes.\n")
    from tests.unit.test_investigations_ops import _records_folder
    _records_folder(docs)          # D20: a CSV and a three-sheet workbook beside the manual
    _ok(rpc(h, "aircraft_set", {"aircraft": {"documents_dirs": [str(docs)]}}))
    sid = _ok(rpc(h, "study_create", {"name": "S", "question": "Does rpm cycle at full power?"}))["study_id"]
    _ok(rpc(h, "study_cells_append", {"study_id": sid, "cell": {"kind": "markdown", "source": "One flight first."}}))
    _ok(rpc(h, "inbox_scan", {}))
    ws_id = _ok(rpc(h, "get_active_workspace", {}))["registry_entry"]["id"]
    return h, ids, sid, ws_id, isolated_packaged_home


def _norm(x):
    return json.loads(serialize.dumps(x))


def _recording(server):
    seen = []

    def call(op, params):
        out = server.call_op(op, params)
        seen.append((op, json.loads(json.dumps(params))))
        return out
    return call, seen


def _tool(server, name, args, error=False):
    """Run a tool with a recording `call`; returns (result, the (op, params) it made)
    — or, with error=True, (the error text, the calls)."""
    call, seen = _recording(server)
    out = T.call_tool(name, args, call, engine_version=__version__, workspace_id=server._refresh())
    if error:
        assert out["isError"], out
        return out["content"][0]["text"], seen
    assert not out["isError"], out["content"][0]["text"]
    body = out["structuredContent"]
    assert body["engine_version"] == __version__ and body["workspace_id"] == server._refresh()
    assert json.loads(out["content"][0]["text"]) == body
    return body["result"], seen


def _read_cases(ids, sid):
    fp = [FULL_POWER]
    return [
        ("guide", {}, None),
        ("flights_list", {"date_from": "2026-01-02", "limit": 3, "offset": 1}, T.shape_flights),
        ("flights_find", {"description": "January 3"}, None),
        ("flight_get", {"flight_id": ids[0]}, T.shape_flight),
        ("series_get", {"flight_id": ids[0], "channels": ["rpm", "map_inhg"], "start_s": FP_START, "end_s": FP_START + 60},
         None),
        ("series_get", {"flight_id": ids[0], "channels": ["rpm"], "start_s": 0, "end_s": 750}, None),
        ("fleet_metrics", {"limit": 4}, T.shape_fleet_metrics),
        ("trends_summary", {}, T.shape_trends),
        ("presets_list", {}, None),
        ("slices_build", {"slice_rules": fp, "channels": ["rpm"], "limit": 3}, T.shape_slices),
        ("samples_get", {"slice_rules": fp, "channels": ["rpm"], "flights": ids[:2]}, T.shape_samples),
        ("question_run", {"test_id": "cycling", "slice_rules": fp, "channels": ["rpm"], "limit": 2}, T.shape_question),
        ("signal_analyze", {"flight_id": ids[0], "start_s": FP_START, "end_s": FP_START + 60}, T.shape_signal),
        ("rows_compare", {"slice_rules": fp, "channels": ["rpm"], "limit": 2}, T.shape_compare),
        ("profile_get", {}, None),
        ("aircraft_get", {}, None),
        ("documents_list", {}, None),
        ("document_read", {"name": "om.md", "page": 2}, None),
        ("document_read", {"name": "mx.xlsx", "sheet": "Log", "page": 2, "pages": 2}, None),
        ("document_read", {"name": "oil-log.csv"}, None),
        ("journal_list", {}, T.shape_journal),
        # Spec 16 v1.12: the Events page's rules, then one rule's occurrences, paged.
        ("events_list", {}, T.shape_events),
        ("events_list", {"rule": "rpm_takeoff_max", "limit": 2, "offset": 1}, T.shape_events),
        ("studies_list", {}, T.shape_studies),
        ("study_read", {"study_id": sid}, T.shape_study),
        ("inbox_list", {}, None),
        ("pins_list", {}, None),
    ]


def test_every_read_tool_is_its_operation_trimmed(ws):
    h, ids, sid, _ws_id, _home = ws
    server = M.Server()
    cases = _read_cases(ids, sid)
    assert {c[0] for c in cases} | WRITING | set(T.SESSION_TOOLS) == set(T.BY_NAME)
    for name, args, shape in cases:
        got, seen = _tool(server, name, args)
        assert tuple(op for op, _ in seen) == T.BY_NAME[name].ops, name
        (op, params), = seen
        raw = _ok(rpc(h, op, params))            # the operation's JSON, fetched independently
        if name == "series_get":
            expected = T.shape_series(args, raw, params)
        else:
            expected = shape(args, raw) if shape else raw
        assert got == _norm(T.local_only(expected)), name       # §4.7: local times only
        assert "start_utc" not in json.dumps(got), name
    # §4.7: slices and windows carry the local time with the zone and the offset into the flight.
    sl, _ = _tool(server, "slices_build", {"slice_rules": [FULL_POWER], "channels": ["rpm"], "limit": 2})
    assert all(s["when"].endswith("into the flight)") and "start_time" not in s["context"] for s in sl["slices"]), sl
    q, _ = _tool(server, "question_run", {"test_id": "cycling", "slice_rules": [FULL_POWER], "channels": ["rpm"]})
    assert "start_local" in q["columns"] and all("start_local" in r and "when" in r for r in q["rows"])
    sig, _ = _tool(server, "signal_analyze", {"flight_id": ids[0], "start_s": FP_START, "end_s": FP_START + 60})
    assert sig["window"]["when"].endswith("into the flight)")
    # Spec 16 §3.2 F1/F4: the shorthand split and skip_onset_s reach the operation as given.
    sk, seen = _tool(server, "signal_analyze", {"flight_id": ids[0], "start_s": FP_START - 15, "end_s": FP_START + 60,
                                                "skip_onset_s": 16, "strips": False})
    assert seen[0][1]["skip_onset_s"] == 16 and sk["window"]["skip_onset_s"] == 16 and sk["window"]["caveats"]
    err, _ = _tool(server, "question_run", {"test_id": "groups", "slice_rules": [FULL_POWER],
                                            "params": {"descriptor": "rpm.swing", "split": "colour"}}, error=True)
    assert err.startswith("BAD_PARAMS") and all(f in err for f in ("source", "date", "da_band", "flights"))
    # every tool that takes more than an id or a page shows an example of its parameters
    formed = [t for t in T.TOOLS if set(t.properties) - {"study_id", "offset", "limit"}]
    assert [t.name for t in formed if "xample" not in t.description] == []


def test_caps_refuse_and_say_why(ws):
    h, ids, _sid, ws_id, _home = ws
    server = M.Server()
    r = server.call_tool("series_get", {"flight_id": ids[0], "channels": ["rpm"]})
    assert r["isError"] and "start_s and end_s" in r["content"][0]["text"]
    r = server.call_tool("series_get", {"flight_id": ids[0], "channels": [f"c{i}" for i in range(7)], "start_s": 0, "end_s": 9})
    assert r["isError"] and "At most 6 channels" in r["content"][0]["text"]
    wide = server.call_tool("series_get", {"flight_id": ids[0], "channels": ["rpm"], "start_s": 0, "end_s": 750})
    res = wide["structuredContent"]["result"]
    assert res["decimated"] and len(res["channels"]["rpm"]["t_s"]) <= T.SERIES_MAX_POINTS
    r = server.call_tool("samples_get", {"slice_rules": [{"rule_id": "cruise", "min_duration_s": 15, "merge_gap_s": 3,
                                                          "conditions": [{"channel": "rpm", "op": ">=", "value": 4900}]}],
                                         "channels": ["rpm", "map_inhg"]})
    assert r["isError"] and "the cap is 6000" in r["content"][0]["text"]
    page = server.call_tool("flights_list", {"limit": 500})["structuredContent"]["result"]
    assert len(page["flights"]) <= T.PAGE_ROWS
    r = server.call_tool("flight_get", {})
    assert r["isError"] and "needs flight_id" in r["content"][0]["text"]
    r = server.call_tool("flight_get", {"flight_id": "nope"})
    assert r["isError"] and r["content"][0]["text"].startswith("NOT_FOUND")


def test_writing_tools(ws):
    pytest.importorskip("matplotlib")
    h, ids, _sid, _ws_id, _home = ws
    server = M.Server()
    made, seen = _tool(server, "study_create", {"name": "Why", "question": "Why does rpm cycle?"})
    assert [op for op, _ in seen] == ["study_create"]
    st = made["study_id"]
    app, _ = _tool(server, "cell_append", {"study_id": st, "kind": "code",
                                           "source": "r = eis.cycling('full_power', 'rpm')\nprint(r.finding)"})
    tool_finding = _tool(server, "question_run", {"test_id": "cycling", "slice_rules": ["full_power"],
                                                  "channels": ["rpm"]})[0]["finding"]
    assert app["outputs"][0]["text"].strip() == tool_finding        # acceptance 12
    raw_seen = []

    def call(op, params):
        out = server.call_op(op, params)
        raw_seen.append(out)
        return out
    out = T.call_tool("code_run", {"study_id": st, "source": "import matplotlib.pyplot as plt\n"
                                   "fig, ax = plt.subplots(); ax.plot([1, 2]); print('hi' * 5000)"},
                      call, engine_version=__version__, workspace_id=server._refresh())
    res = out["structuredContent"]["result"]
    assert res == _norm(T.shape_code_run({}, raw_seen[0]))
    assert res["status"] == "ok" and res["outputs"][0]["clipped"] and len(res["outputs"][0]["text"]) < 8100
    images = [c for c in out["content"] if c["type"] == "image"]
    assert len(images) == 1 and images[0]["mimeType"] == "image/png"
    stored = next(c for c in _ok(rpc(h, "load_study", {"study_id": st}))["notebook"]["cells"]
                  if c["id"] == res["cell_id"])
    assert len(stored["outputs"][0]["text"]) == 10001          # the notebook keeps it whole (with the newline)
    refused, _ = _tool(server, "study_finish", {"study_id": st, "summary": "x"}, error=True)
    assert "FLOOR_RULE" in refused and stored["id"] in refused
    _tool(server, "cell_append", {"study_id": st, "kind": "markdown", "source": "The figure above is a line."})
    rr, _ = _tool(server, "study_rerun", {"study_id": st})
    assert rr["study"]["pending"] == 0 and all(c["identical"] for c in rr["cells"])
    assert _tool(server, "study_accept", {"study_id": st})[0]["cells"] == []
    read, _ = _tool(server, "study_read", {"study_id": st})
    # setup first; D19's sections s1–s4, the cells under Findings, then s5–s7
    assert [c["kind"] for c in read["cells"]] == ["code"] + ["markdown"] * 4 + ["code", "code", "markdown"] + ["markdown"] * 3
    assert [c.get("role") for c in read["cells"][5:8]] == ["support", "support", "narrative"]
    assert read["cells"][6]["outputs"][-1] == {"text": "<Figure>", "figure": True}
    cand = _ok(rpc(h, "inbox_list", {}))["candidates"]
    fin, _ = _tool(server, "study_finish", {"study_id": st, "summary": "It cycles.", "journal": True,
                                            **({"inbox_candidate": cand[0]["id"], "resolution": "watch"} if cand else {})})
    assert fin["journal_entry"]["kind"] == "study_finding"
    if cand:
        assert fin["inbox_candidate"]["status"] == "watch"
        res, _ = _tool(server, "inbox_resolve", {"candidate_id": cand[0]["id"], "status": "nothing-here"})
        assert res["candidate"]["status"] == "nothing-here"

    # D16: the owner's marks reach Claude — study_create with the question opens with them, and
    # study_finish naming it resolves it and its pins; question_resolve sets it directly.
    q = _ok(rpc(h, "flight_pin", {"flight_id": ids[0], "start_s": FP_START, "end_s": FP_START + 40,
                                  "channels": ["rpm"], "note": "rpm wanders", "question": {"title": "rough climbs"}}))["question"]
    listed, seen = _tool(server, "pins_list", {"status": "new"})
    assert seen == [("pins_list", {"status": "new"})] and listed["newest_open"] == q["id"]
    made, seen = _tool(server, "study_create", {"name": "Rough climbs", "question_id": q["id"]})
    assert seen == [("study_create", {"name": "Rough climbs", "author": "claude", "question_id": q["id"]})]
    assert made["question_id"] == q["id"] and made["question"] == "rough climbs"
    assert [c["kind"] for c in made["cells"]] == ["markdown", "code"] and "> rpm wanders" in made["cells"][0]["source"]
    fin, _ = _tool(server, "study_finish", {"study_id": made["study_id"], "summary": "It wanders.", "question": q["id"]})
    assert fin["question"]["status"] == "watch" and fin["question"]["study_id"] == made["study_id"]
    res, seen = _tool(server, "question_resolve", {"question_id": q["id"], "status": "acted", "note": "prop balanced"})
    assert seen == [("question_resolve", {"question_id": q["id"], "status": "acted", "note": "prop balanced"})]
    assert res["question"]["status"] == "acted"



def test_aircraft_note_append_is_its_operation_trimmed(ws):
    """D21: the tool's result is the operation's JSON with the trim
    re-applied (the line, added, the Timeline section — not notes.md
    whole); the tool calls exactly its operation; no source, no call."""
    h, _ids, _sid, _ws_id, _home = ws
    server = M.Server()
    args = {"date": "2026-11-09", "text": "APL-SB-23 Rev 6 completed", "source": "SlingologyMX record 142"}
    got, seen = _tool(server, "aircraft_note_append", args)
    assert seen == [("aircraft_note_append", args)]
    raw = _ok(rpc(h, "aircraft_note_append", args))      # the same line again: written once
    assert not raw["added"] and got["added"]
    assert {**got, "added": False} == _norm(T.shape_note_append(args, raw)) and "notes" not in got
    for bad in ({k: v for k, v in args.items() if k != "source"}, {**args, "source": "  "}):
        err, seen = _tool(server, "aircraft_note_append", bad, error=True)
        assert "source" in err and seen == []
    assert _tool(server, "aircraft_get", {})[0]["notes"].count(got["line"]) == 1

def test_spec16_d19_the_shape_through_the_tools(ws):
    """D19: cell_append and code_run take role and section; cell_edit and
    study_followup call their operations; study_finish carries the
    structured top; each trim is the operation's JSON re-applied."""
    pytest.importorskip("matplotlib")
    h, ids, _sid, _ws_id, _home = ws
    server = M.Server()
    st = _tool(server, "study_create", {"name": "Shape", "question": "Does rpm cycle?"})[0]["study_id"]
    plan, seen = _tool(server, "cell_append", {"study_id": st, "kind": "markdown", "source": "Plan.", "section": 5})
    assert seen == [("study_cells_append", {"study_id": st, "cell": {"kind": "markdown", "source": "Plan.", "section": 5}})]
    assert plan["role"] == "narrative"
    raw = []

    def call(op, params):
        out = server.call_op(op, params)
        raw.append(out)
        return out
    out = T.call_tool("code_run", {"study_id": st, "role": "evidence", "source":
                                   "eis.table(eis.flights()[['flight_id']], caption='The flights')"},
                      call, engine_version=__version__, workspace_id=server._refresh())
    res = out["structuredContent"]["result"]
    assert res == _norm(T.shape_code_run({}, raw[0])) and res["role"] == "evidence"
    assert res["outputs"][-1]["evidence"] == {"kind": "table", "caption": "The flights"}
    scratch, _ = _tool(server, "code_run", {"study_id": st, "source": "1", "role": "scratch"})
    edited, seen = _tool(server, "cell_edit", {"study_id": st, "cell_id": scratch["cell_id"], "role": "support",
                                               "section": 5})
    assert seen == [("study_cell_edit", {"study_id": st, "cell_id": scratch["cell_id"], "role": "support", "section": 5})]
    raw_edit = server.call_op("load_study", {"study_id": st})
    assert edited == _norm(T.shape_cell_edit({}, {"study_id": st, "cell": next(
        c for c in raw_edit["notebook"]["cells"] if c["id"] == scratch["cell_id"]), "section": 5}))
    assert edited["section"] == 5 and edited["role"] == "support"
    _tool(server, "cell_append", {"study_id": st, "kind": "markdown", "source": "That is the count.", "section": 5})
    read, _ = _tool(server, "study_read", {"study_id": st})
    assert [c.get("section") for c in read["cells"] if c.get("role") == "section"] == [1, 2, 3, 4, 5, 6, 7]
    top = {"question_scope": "- 7 flights", "shows": ["Seven flights (Table 1)."], "means": "It's a test.",
           "actions": [{"what": "Nothing to check", "who": "owner", "settles": "nothing"}]}
    fin, seen = _tool(server, "study_finish", {"study_id": st, **top, "journal": True})
    assert seen == [("study_finish", {"study_id": st, **top, "journal": True})]
    assert fin["journal_entry"]["what"] == "Seven flights (Table 1)." and fin["study"]["card"]["actions"] == 1
    fu, seen = _tool(server, "study_followup", {"study_id": st, "date": "2026-11-27", "title": "More"})
    assert seen == [("study_followup", {"study_id": st, "date": "2026-11-27", "title": "More"})]
    assert fu["status"] == "open" and fu["cell"]["metadata"]["slingology"]["role"] == "followup"
    refused, _ = _tool(server, "study_finish", {"study_id": st, **top}, error=True)
    assert "changed" in refused


def test_annotations_mark_writing_tools():
    for t in T.TOOLS:
        a = t.definition()["annotations"]
        assert a["readOnlyHint"] is (t.name not in WRITING), t.name
        assert a["openWorldHint"] is False and a["destructiveHint"] is False
        assert t.definition()["inputSchema"]["type"] == "object"
    assert len(T.TOOLS) == TOOL_COUNT


def test_no_workspace_yet(isolated_packaged_home):
    server = M.Server()
    for t in T.TOOLS:
        r = server.call_tool(t.name, {})
        assert r["isError"] and r["content"][0]["text"] == T.NO_WORKSPACE, t.name
    assert not (isolated_packaged_home / "registry.json").exists()


def test_jsonrpc_methods(ws):
    server = M.Server()
    init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                          "params": {"protocolVersion": "2025-06-18", "capabilities": {}}})["result"]
    assert init["protocolVersion"] == "2025-06-18" and init["serverInfo"]["version"] == __version__
    assert init["capabilities"] == {"tools": {"listChanged": False}, "prompts": {"listChanged": False}}
    assert "Call `guide` first" in init["instructions"] and "notebook" in init["instructions"]
    tools = server.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/list"})["result"]["tools"]
    assert tools[0]["name"] == "guide"                                  # D13: listed first
    prompts = server.handle({"jsonrpc": "2.0", "id": 10, "method": "prompts/list"})["result"]["prompts"]
    assert [p["name"] for p in prompts] == ["investigate", "inbox-item", "before-after", "review-new-flights"]
    assert prompts[0]["arguments"] == [{"name": "question", "description": prompts[0]["arguments"][0]["description"],
                                        "required": False}]                # F15: optional
    got = server.handle({"jsonrpc": "2.0", "id": 11, "method": "prompts/get",
                         "params": {"name": "investigate", "arguments": {"question": "Does rpm hunt at takeoff?"}}})
    text = got["result"]["messages"][0]["content"]["text"]
    assert "> Does rpm hunt at takeoff?" in text and "Call `guide` first" in text and "{{" not in text
    for p in prompts[1:]:
        args = {a["name"]: "x" for a in p["arguments"]}
        assert server.handle({"jsonrpc": "2.0", "id": 12, "method": "prompts/get",
                              "params": {"name": p["name"], "arguments": args}})["result"]["messages"]
    bare = server.handle({"jsonrpc": "2.0", "id": 13, "method": "prompts/get", "params": {"name": "investigate"}})
    text = bare["result"]["messages"][0]["content"]["text"]                 # no question: guide, then ask
    assert "If the question above is empty" in text and "ask me what to investigate" in text and "{{" not in text
    # Spec 16 v1.13: the inbox prompt takes the item's title, or nothing — never an id the page doesn't show.
    inbox_p = next(p for p in prompts if p["name"] == "inbox-item")
    assert inbox_p["arguments"] == [{"name": "item", "description": inbox_p["arguments"][0]["description"], "required": False}]
    bare_inbox = server.handle({"jsonrpc": "2.0", "id": 14, "method": "prompts/get", "params": {"name": "inbox-item"}})
    text = bare_inbox["result"]["messages"][0]["content"]["text"]
    assert "If the item above is empty" in text and "Never ask me for an id" in text and "{{" not in text
    named = server.handle({"jsonrpc": "2.0", "id": 15, "method": "prompts/get",
                           "params": {"name": "inbox-item", "arguments": {"item": "Takeoff RPM hunting"}}})
    assert "inbox for me: Takeoff RPM hunting" in named["result"]["messages"][0]["content"]["text"]
    newer = server.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2099-01-01"}})
    assert newer["result"]["protocolVersion"] == M.LATEST
    assert server.handle({"jsonrpc": "2.0", "id": 3, "method": "server/discover"})["error"]["code"] == -32601
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert server.handle({"jsonrpc": "2.0", "id": 4, "method": "ping"})["result"] == {}
    bad = server.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "rm_rf"}})
    assert bad["error"]["code"] == -32602


def test_stdio_subprocess(ws):
    h, ids, _sid, ws_id, home = ws
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "flight_get",
                                                                           "arguments": {"flight_id": ids[0]}}}]
    env = {**os.environ, "SLINGOLOGY_EIS_HOME": str(home), "PYTHONPATH": str(Path(__file__).resolve().parents[2])}
    p = subprocess.run([sys.executable, "-m", "slingology_eis.cli", "mcp"], input="".join(json.dumps(m) + "\n" for m in msgs),
                       capture_output=True, text=True, env=env, timeout=120)
    lines = [json.loads(x) for x in p.stdout.splitlines()]   # nothing but protocol on stdout
    assert [m["id"] for m in lines] == [1, 2, 3], p.stderr
    assert len(lines[1]["result"]["tools"]) == TOOL_COUNT
    body = lines[2]["result"]["structuredContent"]
    assert body["workspace_id"] == ws_id and body["result"]["flight_id"] == ids[0]


def test_cli_parity_byte_identical(ws, capsys):
    """Acceptance 8: every tool runs from the CLI with byte-identical JSON."""
    from slingology_eis import cli
    h, ids, sid, _ws_id, _home = ws
    server = M.Server()
    for name, args, _shape in _read_cases(ids, sid):
        expected = server.call_tool(name, args)["content"][0]["text"]
        assert cli.main(["mcp", "call", name, json.dumps(args)]) == 0, name
        assert capsys.readouterr().out.rstrip("\n") == expected, name
    # Writing tools run from the CLI too.
    assert cli.main(["mcp", "call", "study_create", json.dumps({"name": "From the CLI"})]) == 0
    made = json.loads(capsys.readouterr().out)["result"]
    assert cli.main(["mcp", "call", "cell_append", json.dumps({"study_id": made["study_id"], "kind": "markdown",
                                                              "source": "x"})]) == 0
    assert cli.main(["mcp", "call", "flight_get", "{}"]) == 1
    assert "needs flight_id" in capsys.readouterr().err


# ── Spec 09 v0.22 §11.1: levels on the MCP surfaces ──────────────────────────

def test_flight_get_keeps_an_events_level_and_both_figures():
    ev = {"event_id": "fuel_press_max@x", "source": "limit", "limit_id": "fuel_press_max", "label": "Fuel pressure maximum",
          "param": "fuel_press_psi", "unit": "psi", "severity": "CAUTION", "level": "normal_range", "limit_type": "MAX",
          "limit_value": 46.0, "outer_value": 51.0, "outer_note": "OM: acceptable for max. 3 s after a power setting change",
          "observed_value": 47.6, "excess": 1.6, "elapsed_s": 100.0, "duration_s": 720.0, "outer_s": 0.0,
          "text": "Fuel pressure 47.6 psi for 12 min — above the 46 psi normal maximum, below 51 psi."}
    ins = {"id": "i1", "severity": "info", "level": "normal_range", "message": {"text": "t"}}
    g = {"flight_analysis": {"flight_id": "f1", "header": {}, "phases": [], "exceedances": [ev]},
         "insight_set": {"topics": [{"topic_id": "limit_exceedances", "insights": [ins]}]}}
    out = T.shape_flight({}, g)
    got = out["events"][0]
    for k in ("level", "limit_value", "outer_value", "outer_note", "outer_s", "text"):
        assert got[k] == ev[k], k
    assert out["topics"][0]["insights"][0]["level"] == "normal_range"


def test_profile_get_returns_both_figures(ws):
    h, *_ = ws
    server = M.Server()
    res, _ = _tool(server, "profile_get", {})
    fp = next(l for l in res["limits"] if l["id"] == "fuel_press_max")
    assert (fp["limit_value"], fp["outer_value"], fp["band_allowance_s"]) == (46.0, 51.0, 3)
    assert fp["outer_note"].startswith("OM:") and "51 psi" in fp["help"]


def test_events_list_is_the_events_page_trimmed(isolated_packaged_home):
    """Spec 16 v1.12 / Spec 09 v0.24 §11.2 (acceptance 46): events_list on flights that have events is
    list_rule_occurrences — the same JSON the Events page reads — under its trim: the rules without
    their occurrences, then one rule's occurrences paged with the flights they are on."""
    from tests.unit.test_rule_occurrences import _import as _import_events
    from tests.unit.test_server import _FLYING_PREAMBLE_LEN as start
    h = InProcess()
    _ok(rpc(h, "create_workspace", {"name": "Events", "engine_model": "916iS"}))
    for day in (1, 2, 3):
        _import_events(h, day, lambda i, d=day: ",47.5" if start + 100 + 50 * d <= i < start + 160 + 50 * d
                       or start + 400 <= i < start + 450 else ",44.0", ",Fuel Press (PSI)")
    server = M.Server()
    raw = _ok(rpc(h, "list_rule_occurrences", {}))
    assert raw["rules"] and raw["rules"][0]["rule_id"] == "fuel_press_max/normal_range"
    got, seen = _tool(server, "events_list", {})
    assert seen == [("list_rule_occurrences", {})]
    assert got == _norm(T.local_only(T.shape_events({}, raw)))
    assert got["rules"][0]["occurrence_count"] == 6 and "occurrences" not in got["rules"][0]
    args = {"rule": "fuel_press_max/normal_range", "limit": 4, "offset": 1}
    got, seen = _tool(server, "events_list", args)
    one = _ok(rpc(h, "list_rule_occurrences", {"rule": args["rule"]}))
    assert seen == [("list_rule_occurrences", {"rule": args["rule"]})]
    assert got == _norm(T.local_only(T.shape_events(args, one)))
    pg = got["rules"][0]["occurrences_page"]
    assert (pg["total"], pg["offset"], len(pg["occurrences"]), pg["next_offset"]) == (6, 1, 4, 5)
    assert set(got["flights"]) == {o["flight_id"] for o in pg["occurrences"]}
    assert all("local_start" in o and o["tach_h"] is not None for o in pg["occurrences"])


def test_bench_reads_a_sheet_as_the_tool_does(ws):
    """D20: eis.document(name, sheet=…) on the bench gives the rows
    document_read gives — the same page, the same cells, as found."""
    pytest.importorskip("openpyxl")
    server = M.Server()
    st = _tool(server, "study_create", {"name": "Records", "question": "When was the oil changed?"})[0]["study_id"]
    src = ("import json\nd = eis.document('mx.xlsx', sheet='Log')\n"
           "print(json.dumps({'columns': d.columns, 'page2': d.page(2), 'n': len(d.rows())}))")
    out, _ = _tool(server, "code_run", {"study_id": st, "role": "scratch", "source": src})
    assert out["status"] == "ok", out
    bench = json.loads(out["outputs"][0]["text"])
    tool, _ = _tool(server, "document_read", {"name": "mx.xlsx", "sheet": "Log", "page": 2})
    assert bench["columns"] == tool["columns"] and bench["page2"] == tool["pages"][0]["rows"]
    assert bench["n"] == tool["row_count"] == 120
