"""
Spec 09 v0.24 §11.2 / §12.5: `list_rule_occurrences` — every occurrence of
each rule across the workspace's flights, for the Events page and the MCP
`events_list` tool.

A *rule* is a target at one level (§4): a limit at `limit` or
`normal_range`, or a classified CAS alert (no level). An *occurrence* is
exactly one entry of a flight's `exceedances` list, the same object as a
row of the Flight view's Events section: this module forms no event,
raises no insight and judges nothing. It reads stored analyses and the
workspace's filters; nothing is re-analysed and `analysis_key` does not
change.

Suppression is decided by `operations.classify_flight_events`, the helper
`evaluate_insights` uses, so a point's hollow/solid state is the Flight
view row's state.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable, Optional

from . import filters as _filters
from .cas import ALERT_SEVERITY

# §12.5.3: groups, most severe first. ADVISORY (no classified alert has it
# today) follows CAUTION; a `normal_range` rule is `info`.
GROUP_ORDER = ("WARNING", "CAUTION", "ADVISORY", "info")


def rule_id_of(event: dict) -> str:
    """'fuel_press_max/normal_range', 'rpm_idle_min/limit', 'cas:ENGINE ECU'."""
    if event.get("source") == "cas":
        return _filters.cas_target_key(event["cas_id"])
    return f"{_filters.event_target_key(event)}/{event.get('level', 'limit')}"


def _matches(rule: Optional[str], rid: str, target: str, cas_id: Optional[str]) -> bool:
    """A `rule` argument selects a rule id, every level of a limit id, or a CAS alert by name."""
    if not rule:
        return True
    return rule in (rid, target) or (cas_id is not None and rule == cas_id)


def tach_at(header: dict, metrics: dict, phases: list[dict], elapsed_s: Optional[float]) -> Optional[float]:
    """§12.5.4 / Q17: Tach time at `elapsed_s` — its position between the
    flight's engine hours at start and at end, in proportion to the log's
    duration. None when the flight carries no engine-hours figure."""
    h0, h1 = header.get("engine_hours_start"), header.get("engine_hours_end")
    if h0 is None:
        return None
    if h1 is None or elapsed_s is None:
        return round(float(h0), 4)
    dur_min = ((metrics or {}).get("duration_min") or {}).get("value")
    dur_s = float(dur_min) * 60 if dur_min else (max((p["end_s"] for p in phases), default=0.0) if phases else 0.0)
    frac = min(max(float(elapsed_s) / dur_s, 0.0), 1.0) if dur_s > 0 else 0.0
    return round(float(h0) + (float(h1) - float(h0)) * frac, 4)


def _local_start(ident: Optional[dict], header: dict, start_utc: Optional[str], elapsed_s: Optional[float]) -> Optional[str]:
    """'2026-11-11 12:55:22 PST' from the flight's identification; else the
    UTC start, marked UTC."""
    if ident and ident.get("start_local") and elapsed_s is not None:
        at = datetime.fromisoformat(ident["start_local"][:19]) + timedelta(seconds=float(elapsed_s))
        return f"{at:%Y-%m-%d %H:%M:%S} {ident.get('tz_abbrev') or ''}".strip()
    if start_utc:
        return f"{start_utc[:19].replace('T', ' ')} UTC"
    return None


def _catalogue_entry(target: str, catalogue: dict, event: dict) -> dict:
    lim = catalogue.get(target)
    if lim is not None:
        return lim
    # Not in the current profile (an older analysis): what the event carries.
    return {"id": target, "param": event.get("param"), "label": event.get("label", target), "unit": event.get("unit", ""),
            "limit_type": event.get("limit_type"), "limit_value": event.get("limit_value"),
            "severity": event.get("severity", "CAUTION"), "outer_value": event.get("outer_value"),
            "outer_note": event.get("outer_note")}


def _band_edge(flt: Optional[dict], lim: dict, fleet) -> Optional[float]:
    """§12.5.5: the reading at the filter's magnitude band — the limit plus
    the band (below it for a MIN limit). None without a magnitude condition."""
    if not flt or not flt.get("magnitude") or lim.get("limit_value") is None:
        return None
    frozen = None
    if flt["magnitude"].get("mode") == "z" and fleet is not None:
        frozen = _filters.frozen_baseline(fleet, _filters._magnitude_metric(lim),
                                          (flt.get("reference") or {}).get("flight_ids", []))
    band = _filters.resolved_band(flt, lim, frozen)
    if band is None:
        return None
    return round(lim["limit_value"] - band if lim.get("limit_type") == "MIN" else lim["limit_value"] + band, 4)


def list_rule_occurrences(
    flight_analyses: Iterable,
    filters: Optional[list[dict]],
    engine_config: Optional[dict],
    rule: Optional[str] = None,
    fleet=None,
    idents: Optional[dict] = None,
    names: Optional[dict] = None,
) -> dict:
    """
    Spec 09 §11.2. `flight_analyses`: the workspace's analysed flights
    (excluded ones included, §12.5.2 / Q20). `filters`: the workspace's
    `LimitFilter[]`. `engine_config`: the workspace's profile, for each
    limit's label, bounds and help sentence. `rule`: one rule id, a
    limit id (both its levels) or a CAS alert name. `fleet`: needed only
    for a z filter's frozen baseline. `idents` / `names`: per flight id,
    its identification (route, local start) and the pilot's name — facts
    the host holds, used for the points' local time and label.

    Returns {flights_total, rules: [...], flights: {id: {...}}}; rules in
    page order (§12.5.3), each with its occurrences in time order.
    """
    from .limits import limit_catalog
    from .operations import _event_id, classify_flight_events

    catalogue = {lim["id"]: lim for lim in limit_catalog(engine_config)} if engine_config else {}
    idents, names = idents or {}, names or {}
    rules: dict[str, dict] = {}
    flights_meta: dict[str, dict] = {}
    fas = list(flight_analyses)

    for fa in fas:
        cls = classify_flight_events(fa, fleet, filters)
        valid_filters, suppressed_by = cls["valid_filters"], cls["suppressed_by"]
        ident = idents.get(fa.flight_id)
        for target, evs in cls["events_by_limit"].items():
            for e in evs:
                is_cas = e.get("source") == "cas"
                rid = rule_id_of(e)
                cas_id = e.get("cas_id") if is_cas else None
                if not _matches(rule, rid, target, cas_id):
                    continue
                r = rules.get(rid)
                if r is None:
                    r = rules[rid] = _new_rule(rid, target, e, catalogue, valid_filters.get(target), fleet)
                elif r.get("filter") is None and valid_filters.get(target) is not None:
                    r["filter"] = _filter_info(valid_filters[target], r, catalogue, e, fleet)
                eid = _event_id(e)
                sup = suppressed_by.get(eid)
                elapsed = e.get("elapsed_s")
                occ = {
                    "flight_id": fa.flight_id,
                    "event_id": eid,
                    "start_s": elapsed,
                    "end_s": (elapsed + e["duration_s"]) if elapsed is not None else None,
                    "start_utc": e.get("start_utc"),
                    "local_start": _local_start(ident, fa.header, e.get("start_utc"), elapsed),
                    "tach_h": tach_at(fa.header, fa.metrics, fa.phases, elapsed),
                    "duration_s": e["duration_s"],
                    "suppressed": sup is not None,
                    "suppressed_by": sup,
                }
                if is_cas:
                    occ["phases"] = [e.get("phase")] if e.get("phase") else ["UNKNOWN"]
                    occ["classification"] = e.get("classification")
                    if e.get("not_lane_check_reason"):
                        occ["not_lane_check_reason"] = e["not_lane_check_reason"]
                    if e.get("lane_check_band"):
                        occ["lane_check_band"] = e["lane_check_band"]
                else:
                    occ["phases"] = e.get("phases") or ["UNKNOWN"]
                    if e.get("param") == "fuel_press_psi":
                        evidence = fa.header.get("skyview_pressure", {}).get("assessment")
                        if evidence:
                            occ["pressure_state"] = evidence["state"]
                    occ["peak"] = e.get("observed_value")
                    occ["excess"] = e.get("excess") if e.get("excess") is not None else (
                        None if e.get("limit_value") is None or e.get("observed_value") is None
                        else round(e["observed_value"] - e["limit_value"] if e.get("limit_type") == "MAX"
                                   else e["limit_value"] - e["observed_value"], 4))
                r["occurrences"].append(occ)
                if fa.flight_id not in flights_meta:
                    named = names.get(fa.flight_id) or {}
                    flights_meta[fa.flight_id] = {
                        "date": (ident or {}).get("local_date") or fa.header.get("date"),
                        "route": "–".join((ident or {}).get("route") or []) or None,
                        "name": named.get("name") or None,
                        "airport": fa.header.get("airport_hint"),
                    }

    out_rules = []
    for r in rules.values():
        occs = sorted(r["occurrences"], key=lambda o: (o["start_utc"] or "", o["flight_id"], o["start_s"] or 0))
        r["occurrences"] = occs
        r["occurrence_count"] = len(occs)
        r["flight_count"] = len({o["flight_id"] for o in occs})
        r["suppressed_count"] = sum(1 for o in occs if o["suppressed"])
        r["unplaced_count"] = sum(1 for o in occs if o["tach_h"] is None)
        last = occs[-1] if occs else None
        r["last_start_utc"] = last["start_utc"] if last else None
        r["last_date"] = (flights_meta.get(last["flight_id"], {}).get("date") if last else None)
        out_rules.append(r)
    out_rules.sort(key=_order_key)
    return {"flights_total": len(fas), "rules": out_rules, "flights": flights_meta}


def _order_key(r: dict):
    """§12.5.3: group, then rule frequency (highest first), ties by the most
    recent occurrence, then the rule id so the order is total."""
    g = GROUP_ORDER.index(r["group"]) if r["group"] in GROUP_ORDER else len(GROUP_ORDER)
    last = r["last_start_utc"] or ""
    # Descending by last: invert the string's characters' order via a tuple of negated code points.
    return (g, -r["occurrence_count"], tuple(-ord(c) for c in last), r["rule_id"])


def _filter_info(flt: dict, r: dict, catalogue: dict, event: dict, fleet) -> dict:
    target = r["target"]
    if r["kind"] == "cas":
        lim = _filters.cas_pseudo_limit(r["cas_id"])
    else:
        lim = _catalogue_entry(target, catalogue, event)
    return {
        "filter_id": flt.get("id"),
        "band_edge": None if r["kind"] == "cas" else _band_edge(flt, lim, fleet),
        "text": _filters.band_text(flt, lim),
    }


def _new_rule(rid: str, target: str, e: dict, catalogue: dict, flt: Optional[dict], fleet) -> dict:
    if e.get("source") == "cas":
        cas_id = e["cas_id"]
        cls = ALERT_SEVERITY.get(cas_id, "ADVISORY")
        r = {
            "rule_id": rid, "kind": "cas", "target": target, "cas_id": cas_id, "level": None,
            "label": cas_id, "cas_class": cls, "group": cls if cls in GROUP_ORDER else "ADVISORY",
            "occurrences": [],
        }
    else:
        lim = _catalogue_entry(target, catalogue, e)
        level = e.get("level", "limit")
        r = {
            "rule_id": rid, "kind": "limit", "target": target, "limit_id": target, "level": level,
            "label": lim.get("label") or e.get("label"), "param": lim.get("param") or e.get("param"),
            "unit": lim.get("unit") or e.get("unit"), "limit_type": lim.get("limit_type") or e.get("limit_type"),
            "severity": lim.get("severity") or e.get("severity"),
            "group": "info" if level == "normal_range" else (lim.get("severity") or e.get("severity") or "CAUTION"),
            "normal_value": lim.get("limit_value") if lim.get("limit_value") is not None else e.get("limit_value"),
            "outer_value": lim.get("outer_value") if lim.get("outer_value") is not None else e.get("outer_value"),
            "outer_note": lim.get("outer_note") or e.get("outer_note"),
            "help": lim.get("help"),
            "occurrences": [],
        }
    r["filter"] = _filter_info(flt, r, catalogue, e, fleet) if flt is not None else None
    return r
