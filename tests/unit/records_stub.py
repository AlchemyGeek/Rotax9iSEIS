"""
A records server stub shaped per Spec 18 (Records servers), for Spec 16
acceptance 27: a read-only MCP server a maintenance-records application
might offer beside EIS in Claude Desktop. EIS never calls it — the
Desktop-shaped harness in test_records_server.py does, as Claude would.

Synthetic records only (no tail number, no airports). Two shapes: `RecordsStub`, Spec 18 §2's reference
(SlingologyMX's tools), and `LogbookStub`, a different vendor's tools with no
type description (acceptance 28). Runs in process (`.handle(msg)`) or over stdio
(`python -m tests.unit.records_stub [--logbook]`).
"""
from __future__ import annotations

import json
import sys
from typing import Any, Optional

AIRCRAFT = [{"id": "mx-ac-1", "registration": "N0TEST", "make_model": "Test Sling TSi", "engine_model": "916iS",
             "engine_serial": "TEST-0001", "hours_airframe": 120.4, "hours_engine": 120.4}]

TYPES = [
    {"type": "maintenance", "label": "Maintenance", "description": "Work done on the aircraft, inspections and oil "
     "changes included", "fields": [{"name": "description", "type": "string", "description": "What was done"},
                                    {"name": "performed_by", "type": "string", "description": "Who did it"}]},
    {"type": "directives", "label": "Directives", "description": "Service bulletins and ADs and their compliance",
     "fields": [{"name": "reference", "type": "string", "description": "Bulletin or AD number"},
                {"name": "status", "type": "string", "description": "complied, open, not applicable"}]},
    {"type": "equipment", "label": "Equipment", "description": "Installed equipment with its current software "
     "version — what is installed now, not a dated history",
     "fields": [{"name": "name", "type": "string", "description": "Equipment"},
                {"name": "software_version", "type": "string", "description": "Current version"}]},
]

RECORDS = [
    {"id": "142", "type": "maintenance", "date": "2026-01-04", "hours_engine": 104.2,
     "description": "APL-SB-23 Rev 6 completed; governor firmware 2.4 loaded", "performed_by": "owner",
     "attachments": ["sb23-signoff.pdf"]},
    {"id": "141", "type": "directives", "date": "2026-01-04", "reference": "APL-SB-23 Rev 6", "status": "complied"},
    {"id": "120", "type": "maintenance", "date": "2025-12-20", "description": "Oil and filter changed",
     "performed_by": "owner"},
    {"id": "eq-7", "type": "equipment", "date": "2026-02-01", "name": "Propeller governor", "software_version": "2.5"},
]

_S = {"type": "string"}
TOOLS = [
    ("aircraft_list", "The owner's aircraft", {}, ()),
    ("record_types", "Describes every type of record held, with its fields and count", {"aircraft_id": _S}, ("aircraft_id",)),
    ("records_list", "Records of one type, newest first, paginated",
     {"aircraft_id": _S, "type": _S, "date_from": _S, "date_to": _S, "text": _S,
      "limit": {"type": "integer", "maximum": 100}, "offset": {"type": "integer"}}, ("aircraft_id", "type")),
    ("record_get", "Fetches one record in full by its id, attachments by name", {"id": _S}, ("id",)),
    ("records_search", "Searches records of every type for text, newest first, paginated",
     {"aircraft_id": _S, "text": _S, "date_from": _S, "date_to": _S, "limit": {"type": "integer", "maximum": 100}},
     ("aircraft_id", "text")),
    ("timeline", "Every record of every type in a date range, newest first, paginated",
     {"aircraft_id": _S, "date_from": _S, "date_to": _S}, ("aircraft_id", "date_from", "date_to")),
    ("guide", "What this server is: read-only records, the tools, the fields", {}, ()),
]


def _page(rows: list, args: dict) -> dict:
    offset, limit = int(args.get("offset") or 0), min(100, int(args.get("limit") or 100))
    out = rows[offset:offset + limit]
    nxt = offset + limit if offset + limit < len(rows) else None
    return {"records": out, "total": len(rows), "next_offset": nxt}


def _in_range(r: dict, args: dict) -> bool:
    return (not args.get("date_from") or r["date"] >= args["date_from"]) and \
           (not args.get("date_to") or r["date"] <= args["date_to"])


def _text(r: dict, text: str) -> bool:
    return text.lower() in json.dumps(r).lower()


class _Stub:
    """A read-only MCP server over JSON-RPC: `TOOLS` and `tool()` per subclass."""
    NAME = "stub"
    TOOLS: list = []

    def __init__(self):
        self.calls: list = []

    def tool(self, name: str, args: dict) -> Any:
        raise NotImplementedError

    def handle(self, msg: dict) -> Optional[dict]:
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:
            return None
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": self.NAME, "version": "0.0.0"}}
        elif method == "tools/list":
            result = {"tools": [{"name": n, "description": d, "annotations": {"readOnlyHint": True},
                                 "inputSchema": {"type": "object", "properties": p, "required": list(req)}}
                                for n, d, p, req in self.TOOLS]}
        elif method == "tools/call":
            try:
                body = self.tool(params["name"], params.get("arguments") or {})
                result = {"content": [{"type": "text", "text": json.dumps(body)}], "structuredContent": body,
                          "isError": False}
            except ValueError as e:
                result = {"content": [{"type": "text", "text": str(e)}], "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}


class RecordsStub(_Stub):
    """Spec 18 §2's reference shape (SlingologyMX's tools)."""
    NAME = "SlingologyMX"
    TOOLS = TOOLS

    def tool(self, name: str, args: dict) -> Any:
        self.calls.append((name, args))
        newest = sorted(RECORDS, key=lambda r: r["date"], reverse=True)
        if name == "aircraft_list":
            return {"aircraft": AIRCRAFT}
        if name == "guide":
            return {"text": "Read-only maintenance records for the signed-in owner's aircraft. Call record_types "
                            "first. Dates are ISO; hours are those at the time, absent when unknown."}
        if args.get("aircraft_id") not in (None, AIRCRAFT[0]["id"]) and name != "record_get":
            raise ValueError(f"No aircraft {args.get('aircraft_id')!r} for this owner.")
        if name == "record_types":
            return {"types": [{**t, "count": sum(r["type"] == t["type"] for r in RECORDS)} for t in TYPES]}
        if name == "records_list":
            return _page([r for r in newest if r["type"] == args["type"] and _in_range(r, args)
                          and (not args.get("text") or _text(r, args["text"]))], args)
        if name == "records_search":
            return _page([r for r in newest if _in_range(r, args) and _text(r, args["text"])], args)
        if name == "timeline":
            return _page([r for r in newest if _in_range(r, args)], args)
        if name == "record_get":
            r = next((r for r in RECORDS if r["id"] == args["id"]), None)
            if r is None:
                raise ValueError(f"No record {args['id']!r}.")
            return r
        raise ValueError(f"No tool {name!r}.")


# ── A second, differently shaped server (Spec 18 v0.3; Spec 16 acceptance 28) ──

LOGBOOK = [
    {"entry_id": "LB-0031", "when": "2026-01-04", "tach": 104.2,
     "summary": "Service bulletin APL-SB-23 Rev 6 completed; governor firmware 2.4 loaded", "signed": "owner"},
    {"entry_id": "LB-0030", "when": "2025-12-20", "tach": 101.0, "summary": "Oil and filter changed", "signed": "owner"},
    {"entry_id": "LB-0029", "when": "2025-11-02", "tach": 96.5, "summary": "Condition inspection", "signed": "A&P"},
]

LOGBOOK_TOOLS = [
    ("list_entries", "Logbook entries for an aircraft between two dates (a date range), newest first, at most 50",
     {"aircraft": _S, "start": _S, "end": _S}, ("aircraft", "start", "end")),
    ("get_entry", "Fetch one logbook entry by its id", {"id": _S}, ("id",)),
    ("find_entries", "Search the logbook's entries for text, newest first, at most 50", {"text": _S}, ("text",)),
]


class LogbookStub(_Stub):
    """A logbook app's server: other tool names, other field names, no
    description of record types — what Spec 18 v0.3 says the guide must
    still be able to use."""
    NAME = "Hangar Logbook"
    TOOLS = LOGBOOK_TOOLS

    def tool(self, name: str, args: dict) -> Any:
        self.calls.append((name, args))
        newest = sorted(LOGBOOK, key=lambda e: e["when"], reverse=True)
        if name == "list_entries":
            return {"entries": [e for e in newest if args["start"] <= e["when"] <= args["end"]][:50]}
        if name == "find_entries":
            return {"entries": [e for e in newest if args["text"].lower() in e["summary"].lower()][:50]}
        if name == "get_entry":
            e = next((e for e in LOGBOOK if e["entry_id"] == args["id"]), None)
            if e is None:
                raise ValueError(f"No entry {args['id']!r}.")
            return {"entry": e}
        raise ValueError(f"No tool {name!r}.")


def main() -> None:
    stub = LogbookStub() if "--logbook" in sys.argv else RecordsStub()
    for line in sys.stdin:
        if line.strip():
            out = stub.handle(json.loads(line))
            if out is not None:
                sys.stdout.write(json.dumps(out) + "\n")
                sys.stdout.flush()


if __name__ == "__main__":
    main()
