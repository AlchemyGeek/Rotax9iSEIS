"""SkyView configuration evidence (Spec 19). No raw exports in the workspace."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

LOCK = threading.RLock()
DOCUMENT = "aircraft_config.json"
KNOWN = {"KAV V2 150PSI (103757-000/503851-000)", "KAV V2 150PSI DIFF103757-000/503851-000", "MAP (CAN)"}
LABELS = {"FUEL", "MAP", "OIL", "COOLNT", "VOLTS", "AMPS"}
FUNCTIONS = set("PERCENT UNUSED AMPS TEMPERATURE RPM FLOW PRESSURE POSITION CONTACT LEVEL VOLTS".split())
NUMBERS = ("min_val", "max_val", "resolution", "round", "is_piecewise", "low2high_cross", "high2low_cross")
BLOCKING = {"MALFORMED_BLOCK", "DUPLICATE_SLOT", "USER_CAL_PRESENT"}


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _blocks(data):
    if not data or len(data) > 4_194_304:
        raise ValueError("Choose a SkyView DFG and SFG together (up to 4 MiB each).")
    stack = [{}]
    for line in data.decode("latin1").splitlines():
        line = line.partition(";")[0].strip()
        if not line:
            continue
        if line == "}" and len(stack) > 1:
            stack.pop()
            continue
        key, sep, value = line.partition("=")
        if not sep or len(stack) > 32:
            raise ValueError("Malformed SkyView configuration block.")
        key, value = key.strip(), value.strip()
        child = {} if value == "{" else value
        stack[-1].setdefault(key, []).append(child)
        if isinstance(child, dict):
            stack.append(child)
    if len(stack) != 1:
        raise ValueError("Incomplete SkyView configuration.")
    return stack[0]


def _one(block, key, default=""):
    values = block.get(key, [default])
    if len(values) != 1 or not isinstance(values[0], str):
        raise ValueError
    return values[0]


def _number(value):
    n = Decimal(value)
    if not n.is_finite() or len(value) > 80 or abs(n.as_tuple().exponent) > 80:
        raise ValueError
    if not n:
        return "0"
    text = format(n, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _sensor(entry):
    flag = _one(entry, "differential", "0")
    kind = _one(entry, "function")
    if flag not in ("0", "1") or kind not in FUNCTIONS:
        raise ValueError
    sensor = {"function": kind, "names": sorted(LABELS.intersection(entry.get("name", []))),
              "differential": int(flag)}
    for key in NUMBERS:
        if key in entry:
            sensor[key] = _number(_one(entry, key))
    for side in ("low", "high"):
        key = side + "_coeff"
        if key in entry:
            block, = entry[key]
            sensor[key] = [_number(_one(block, f"c_x{i}")) for i in range(5)]
        key = side + "_resistance"
        if key in entry:
            value = _one(entry, key)
            if not re.fullmatch(r"NONE|PULL_(?:UP|DN)_\d{1,5}K?", value):
                raise ValueError
            sensor[key] = value
    return sensor


def parse(dfg, sfg):
    installation, library = _blocks(dfg), _blocks(sfg)
    if not {"ems1", "ems2"}.intersection(installation) or not library.get("sensor"):
        raise ValueError("Choose USER_CONFIG.dfg and SENSOR_CONFIG.sfg from one SkyView export.")
    problems, sensors, slots = set(), {}, {}
    for entry in library["sensor"]:
        if not isinstance(entry, dict):
            raise ValueError("Malformed sensor library.")
        key = _one(entry, "id")
        if key:
            sensors[key] = entry if key not in sensors else None
    if not sensors:
        raise ValueError("No SkyView sensor definitions.")
    for cal in installation.get("ems_user_cal", []):
        # Disabled slots can retain labels and point counts. Only an explicit
        # single valid=0 is safe to ignore.
        valid = cal.get("valid") if isinstance(cal, dict) else None
        if valid == ["1"]:
            problems.add("USER_CAL_PRESENT")
        elif valid != ["0"]:
            problems.add("MALFORMED_BLOCK")
    found_slot = False
    for block in ("ems1", "ems2"):
        for ems in installation.get(block, []):
            if not isinstance(ems, dict):
                raise ValueError("Malformed EMS block.")
            for slot, inputs in ems.items():
                if not re.fullmatch(r"c37_p[1-9]\d?|can_[a-z0-9_]{1,32}", slot):
                    continue
                found_slot = True
                for item in inputs:
                    try:
                        if _one(item, "valid") == "0":
                            continue
                        if _one(item, "valid") != "1":
                            raise ValueError
                        if (block, slot) in slots:
                            problems.add("DUPLICATE_SLOT")
                            continue
                        key = _one(item, "id")
                        row = slots[block, slot] = {"block": block, "slot": slot}
                        if key in KNOWN and key in sensors:
                            row["sensor_id"] = key
                        else:
                            row["sensor_digest"] = _hash(key.encode())
                        if key not in sensors:
                            problems.add("UNKNOWN_SENSOR_ID")
                        elif sensors[key] is None:
                            problems.add("MALFORMED_BLOCK")
                        else:
                            row["sensor"] = _sensor(sensors[key])
                    except (ValueError, InvalidOperation, TypeError, AttributeError):
                        problems.add("MALFORMED_BLOCK")
    if not found_slot:
        raise ValueError("No supported SkyView inputs.")
    rows = [slots[k] for k in sorted(slots)]
    lines = [",".join(sorted(problems & BLOCKING)) or "-"]
    for row in rows:
        identity = {k: v for k, v in row.items() if k != "sensor_digest" or "sensor" in row}
        lines.append(json.dumps(identity, sort_keys=True, separators=(",", ":")))
    definition = {"config_id": _hash("\n".join(lines).encode()), "assignments": rows, "problems": sorted(problems)}
    observation = {"observation_id": _hash(len(dfg).to_bytes(8, "big") + dfg + sfg),
                   "config_id": definition["config_id"], "imported_at": datetime.now(timezone.utc).isoformat()}
    version = re.match(r"(\d{1,3}\.\d{1,3})\b", _one(installation, "version"))
    if version:
        observation["firmware"] = version[1]
    return definition, observation


def read(root):
    path = root / DOCUMENT
    return json.loads(path.read_text()) if path.exists() else {"groups": []}


def group_for(doc, ident):
    matches = [g for g in doc["groups"] if ident in g["aircraft_idents"]]
    return matches[0] if len(matches) == 1 else None


def _utc(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Confirm the time zone of the export.")
    return dt.astimezone(timezone.utc)


def _bracket(group, timing):
    if not timing.get("start_recorded") or timing.get("time_source") != "gps":
        return None
    start, end = (_utc(timing[k]) for k in ("start_utc", "end_utc"))
    if end < start:
        return None
    points = {}
    for obs in group["observations"]:
        if obs.get("exported_at"):
            points.setdefault(_utc(obs["exported_at"]), set()).add(obs["config_id"])
    before = None
    for minute, keys in sorted(points.items()):
        if minute < start:
            before = keys
        elif minute <= end:
            return None
        else:
            return next(iter(keys)) if len(keys) == 1 and keys == before else None
    return None


def applicable(group, fid, timing):
    bracket = _bracket(group, timing)
    chosen = {a["config_id"] for a in group["assignments"] if fid in a["flight_ids"]}
    if len(chosen) > 1 or (chosen and bracket and bracket not in chosen):
        return "conflicting", None
    if chosen:
        return "confirmed", next(iter(chosen))
    return ("bracketed", bracket) if bracket else ("unknown", None)


def sender(definition):
    """Return one unambiguous analog input and presence of a MAP source."""
    if not definition or BLOCKING.intersection(definition["problems"]):
        return None, False
    candidates, manifold = [], False
    for row in definition["assignments"]:
        sensor = row.get("sensor", {})
        names = sensor.get("names", [])
        if (row["slot"] == "can_map" and sensor) or ("MAP" in names and sensor.get("function") == "PRESSURE"):
            manifold = True
        if row["slot"].startswith("c37_") and "FUEL" in names and sensor.get("function") == "PRESSURE":
            candidates.append(row)
    return candidates[0] if len(candidates) == 1 else None, manifold


PLAIN = "FUEL_SENSOR_ENTRY_PLAIN"


def evaluate(fa, doc):
    """Re-evaluate only the configuration-dependent assessment. Never change measurements."""
    header = fa.header
    ref = header.get("skyview_pressure")
    if ref is None:
        return
    fa.quality = [q for q in fa.quality if q["code"] != PLAIN]
    ref.pop("assessment", None)
    group = group_for(doc, header["aircraft"].get("ident") or "")
    if not doc["groups"]:
        return
    if not group:
        ref["assessment"] = {"applicability": "unknown", "config_id": None, "state": "Unverified",
                             "map_present": False}
        return
    status, key = applicable(group, fa.flight_id, header.get("recording_time", {}))
    definition = next((d for d in group["configurations"] if d["config_id"] == key), None)
    row, manifold = sender(definition)
    result = ref["assessment"] = {"applicability": status, "config_id": key, "state": "Unverified",
                                  "map_present": manifold}
    if not row:
        return
    diff = row["sensor"]["differential"]
    result.update(slot=row["block"] + "/" + row["slot"], differential=diff)
    if not diff and ref["requires_manifold"]:
        fa.quality.append({"code": PLAIN, "scope": "file", "severity": "warn",
                           "message": "SkyView uses a plain fuel-pressure entry. This engine requires a manifold reference. Check the DIFF setting."})
    if not manifold or not ref["has_readings"] or not ref["requires_manifold"]:
        return
    expected = "manifold" if diff else "outside_air"
    if ref["inference"] not in ("unknown", expected):
        result["state"] = "Conflicting — unverified"
    else:
        result["state"] = "Qualified" if diff else "Plain entry"


def _date(obs, value):
    if value:
        obs.update(exported_at=_utc(value).isoformat(timespec="minutes"), exported_at_source="pilot")
    else:
        obs.pop("exported_at", None)
        obs.pop("exported_at_source", None)


def _clear(group, ids):
    for a in group["assignments"]:
        a["flight_ids"] = sorted(set(a["flight_ids"]) - ids)
    group["assignments"] = [a for a in group["assignments"] if a["flight_ids"]]


def _save(root, doc):
    path = root / DOCUMENT
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(doc, sort_keys=True))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def forget(root, ids):
    with LOCK:
        if (root / DOCUMENT).exists():
            doc = read(root)
            for group in doc["groups"]:
                _clear(group, ids)
            _save(root, doc)


def decisions(root):
    for group in read(root)["groups"]:
        for a in group["assignments"]:
            key = a["config_id"]
            ref = "aircraft_config:" + _hash(json.dumps([group["aircraft_idents"], key]).encode())
            yield ref, f"Aircraft configuration — {key[:10]} applies to {len(a['flight_ids'])} recording(s)", a


def _change(group, params, known):
    action = params["action"]
    defs, observations = group["configurations"], group["observations"]
    key = params.get("config_id")
    if action == "import":
        files = params["files"]
        pair = {f["filename"].lower().rsplit(".", 1)[-1]: f["content"] for f in files}
        if len(files) != 2 or set(pair) != {"dfg", "sfg"}:
            raise ValueError("Choose a DFG and SFG together.")
        definition, obs = parse(pair["dfg"], pair["sfg"])
        if any(o["observation_id"] == obs["observation_id"] for o in observations):
            return
        _date(obs, params.get("exported_at"))
        if not any(d["config_id"] == definition["config_id"] for d in defs):
            defs.append(definition)
        observations.append(obs)
    elif action == "date":
        obs = next(o for o in observations if o["observation_id"] == params["observation_id"])
        _date(obs, params.get("exported_at"))
    elif action == "assign":
        ids = set(params["flight_ids"])
        if not ids or not ids <= known or (key and not any(d["config_id"] == key for d in defs)):
            raise ValueError("Select current recordings and a configuration for this aircraft.")
        _clear(group, ids)
        if key:
            for a in group["assignments"]:
                if a["config_id"] == key:
                    a["flight_ids"] = sorted(ids.union(a["flight_ids"]))
                    break
            else:
                group["assignments"].append({"config_id": key, "flight_ids": sorted(ids)})
    elif action == "remove":
        defs[:] = [d for d in defs if d["config_id"] != key]
        observations[:] = [o for o in observations if o["config_id"] != key]
        group["assignments"] = [a for a in group["assignments"] if a["config_id"] != key]
    else:
        raise ValueError("Unsupported configuration action.")


def _publish(root, doc, updates):
    """Restore affected analyses and the previous definition set on write failure."""
    from . import workspace as ws
    path = root / DOCUMENT
    before = path.read_bytes() if path.exists() else None
    with tempfile.TemporaryDirectory() as tmp:
        saved = []
        try:
            _save(root, doc)
            for fa in updates:
                target = root / "flights" / fa.flight_id / "analysis.json"
                backup = shutil.copyfile(target, tmp + "/" + fa.flight_id)
                saved.append((target, backup))
                ws.save_flight_analysis(root, fa)
        except Exception:
            for target, backup in saved:
                shutil.copyfile(backup, target)
            if before is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(before)
            raise


def settings(root, params):
    """Apply a single change and refresh only assessments whose evidence changed."""
    from . import workspace as ws

    doc = read(root)
    aliases = ws.load_workspace_settings(root).aircraft_aliases
    groups = {tuple(g["aircraft_idents"]): g for g in doc["groups"]}
    flights = {}
    for fa in ws.load_all_flight_analyses(root):
        if "recording_time" not in fa.header:
            imp = ws.analysed_import(ws.load_sources(root, fa.flight_id))
            if not imp or imp.via != "dynon":
                continue
        ident = fa.header["aircraft"].get("ident") or ""
        group = group_for(doc, ident)
        ids = tuple(group["aircraft_idents"]) if group else next(
            (tuple(sorted(a)) for a in aliases if ident in a), (ident,))
        groups.setdefault(ids, {"aircraft_idents": list(ids), "configurations": [],
                                "observations": [], "assignments": []})
        flights.setdefault(ids, {})[fa.flight_id] = fa
    if params.get("action"):
        ids = tuple(params["aircraft_idents"])
        if ids not in groups:
            raise ValueError("Select an aircraft in this workspace.")
        group = groups[ids]
        eligible = {fid for fid, fa in flights.get(ids, {}).items() if "skyview_pressure" in fa.header}
        _change(group, params, eligible)
        doc["groups"] = [g for g in groups.values() if g["configurations"]]
    updates = []
    result = []
    for ids, group in groups.items():
        recordings = []
        for fid, fa in flights.get(ids, {}).items():
            # evaluate replaces assessment and quality, leaving the old objects intact.
            before = (fa.header.get("skyview_pressure") or {}).get("assessment")
            old_quality = fa.quality
            evaluate(fa, doc)
            pressure = fa.header.get("skyview_pressure")
            if params.get("action") and (before != (pressure or {}).get("assessment") or old_quality != fa.quality):
                updates.append(fa)
            recordings.append({"flight_id": fid, "date": fa.header["start_utc"],
                               "recorded": fa.header.get("recording_time", {}).get("start_recorded", False),
                               "pressure": pressure})
        result.append({**group, "recordings": sorted(recordings, key=lambda r: r["date"])})
    if params.get("action") and (updates or doc != read(root)):
        _publish(root, doc, updates)
    return {"groups": result}
