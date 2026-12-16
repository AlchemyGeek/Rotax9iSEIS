"""
A records server stub shaped per Spec 18 (Records servers), for Spec 16
acceptance 27: a read-only MCP server a maintenance-records application
might offer beside EIS in Claude Desktop. EIS never calls it — the
Desktop-shaped harness in test_records_server.py does, as Claude would.

Synthetic records only (no tail number, no airports). Runs in process
(`RecordsStub().handle(msg)`) or over stdio (`python -m tests.unit.records_stub`).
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
    ("record_types", "Every type of record held, with fields and counts", {"aircraft_id": _S}, ("aircraft_id",)),
    ("records_list", "Records of one type, newest first, paginated",
     {"aircraft_id": _S, "type": _S, "date_from": _S, "date_to": _S, "text": _S,
      "limit": {"type": "integer", "maximum": 100}, "offset": {"type": "integer"}}, ("aircraft_id", "type")),
    ("record_get", "One record in full, attachments by name", {"id": _S}, ("id",)),
    ("records_search", "Matches across all types, newest first, paginated",
     {"aircraft_id": _S, "text": _S, "date_from": _S, "date_to": _S, "limit": {"type": "integer", "maximum": 100}},
     ("aircraft_id", "text")),
    ("timeline", "Every record in a date range, newest first, paginated",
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


class RecordsStub:
    def __init__(self):
        self.calls: list = []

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

    def handle(self, msg: dict) -> Optional[dict]:
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:
            return None
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "records-stub", "version": "0.0.0"}}
        elif method == "tools/list":
            result = {"tools": [{"name": n, "description": d, "annotations": {"readOnlyHint": True},
                                 "inputSchema": {"type": "object", "properties": p, "required": list(req)}}
                                for n, d, p, req in TOOLS]}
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


def main() -> None:
    stub = RecordsStub()
    for line in sys.stdin:
        if line.strip():
            out = stub.handle(json.loads(line))
            if out is not None:
                sys.stdout.write(json.dumps(out) + "\n")
                sys.stdout.flush()


if __name__ == "__main__":
    main()
