"""
host.py — the transport-neutral host (Spec 04 v0.4 §9.1).

Every operation of the Spec 01 §7 envelope, the operation table, the
dispatcher, the active-workspace context and data-root opening. A
transport (the HTTP server today, a Web Worker later, the tests in
process) converts its wire format to and from `dispatch(op, params, ctx)`
and supplies, through ctx, what the host cannot know on its own:

- `emit_progress(stream, update)` — progress of a long operation;
  `stream` is "scan" or "data_location". The HTTP transport stores it where
  get_scan_progress / get_data_location_progress read it.
- `deliver_file(path, filename)` — hand a file the host wrote (a workspace
  export) to the user; returns what the operation reports back (HTTP: a
  one-shot /download/<token> URL).
- `uploads` — files the transport received outside the envelope, by id.

Log and export bytes arrive as `content` (bytes); encodings such as base64
belong to the transport. Nothing here knows about requests, sockets or URLs.

Registry/multi-workspace awareness (Spec 02 v0.5): `ctx["workspace_dir"]`
is the *active* workspace and can change at runtime via
`switch_workspace`/`create_workspace`. With no workspace ever created via
the registry, the pre-registry single-workspace layout is used exactly as
before (`ctx["active_workspace_id"] is None`).

All analysis logic stays in operations.py.
"""
from __future__ import annotations

import inspect
import sys
import threading
import time
import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
import pandas as pd

from . import __version__
from . import exclusions as _exclusions
from . import serialize as _json_serialize
from . import data_location
from . import workspace as ws
from .channels import CHANNEL_REGISTRY, MAX_CHART_SLOTS, SLOT_GROUPS
from .cli import _REPO_ROOT, _write_workspace, resolve_logs_dir, resolve_workspace_dir
from .presets import validate_chart_preset
from .contract import content_hash
from .fleet import DA_BANDS, OAT_BANDS
from .limits import _resolve_engine_name, limit_catalog, load_engine_config, resolve_min_flight_duration_min
from .loader import (
    assignment_ignore_value, assignment_target, flight_fingerprint, flight_id as _compute_flight_id, load_log_bytes,
)
from .loader import source_key as _source_key, log_units, split_session_name, unit_source_key, dynon_version, is_dynon_header
from .log_sources import LogRef, LogUnavailable, run_now, unsupported_log_reason
from .source_formats import FORMATS, VIA_FORMAT, source_label
from .operations import (
    NO_CARD_TOPICS,
    EcuAnalysis,
    FlightAnalysis,
    FleetAnalysis,
    InsightSet,
    analyze_ecu,
    analyze_flight,
    build_trends_panels,
    evaluate_insights,
    get_topic_help,
    update_fleet,
    with_flight_id,
)
from .phases import AIRBORNE_PHASES, detect_phases, phase_summary
from .rules import validate_rules
from . import filters as _filters
from .resources import is_checkout, resource

_DEFAULT_RULES_PATH = resource("insight_rules.json")
_CHART_PRESETS_PATH = resource("chart_presets.json")

_SEVERITY_RANK = {"limit": 0, "warning": 1, "watch": 2, "info": 3}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class RpcError(Exception):
    """The one error type an operation raises: a code from ERROR_CODES (or
    an operation-specific code) and a message for the user. Each transport
    maps it to its wire shape (HTTP: the ok:false envelope)."""
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# The codes the dispatcher itself produces. Operations add their own
# (NOT_FOUND, BAD_PARAMS, EXPORT_FAILED, …) through the same RpcError.
ERROR_CODES = {
    "UNKNOWN_OP": "no such operation",
    "NO_ACTIVE_WORKSPACE": "the operation needs an active workspace",
    "DATA_LOCATION_MISSING": "the data location can't be reached",
    "BUSY": "refused while the data location is being moved",
    # Spec 04 §9.5: a mode-specific operation called in a host that doesn't
    # support it. Reserved; nothing produces it yet.
    "UNSUPPORTED_IN_HOST": "the operation isn't available in this host",
    "INTERNAL_ERROR": "an unexpected error inside an operation",
    # Spec 06 §10.2: a study imported without any of its flights holds the
    # sender's results and can't be run or edited (Run this on my flights).
    "READ_ONLY": "the study is read-only",
}


def _log_content(params: dict, ctx: dict) -> tuple[bytes, str]:
    """A log passed to an operation: its bytes and file name — either in the
    request (`content`, which an HTTP client sends base64-encoded) or a file
    the transport received outside the envelope (`upload_id`, Spec 04
    v0.5 §9.1's uploads registry)."""
    if params.get("upload_id"):
        up = ctx.get("uploads", {}).get(str(params["upload_id"]))
        if up is None:
            raise RpcError("NOT_FOUND", "That upload is gone; choose the file again.")
        return Path(up["path"]).read_bytes(), str(params.get("filename") or up["filename"])
    if not isinstance(params.get("content"), (bytes, bytearray)) or "filename" not in params:
        raise RpcError("BAD_PARAMS", "expected content and filename")
    return bytes(params["content"]), params["filename"]


def _emit(ctx: dict, stream: str, update: dict) -> None:
    """Progress of a long operation: the host's own busy state, then the
    transport's emit_progress (Spec 04 D5)."""
    ctx.setdefault("running", set())
    if update.get("active"):
        ctx["running"].add(stream)
    else:
        ctx["running"].discard(stream)
    emit = ctx.get("emit_progress")
    if emit is not None:
        emit(stream, update)


def _is_running(ctx: dict, stream: str) -> bool:
    return stream in ctx.get("running", ())


def _dataclass_from_dict(cls, d: dict):
    # Every contract result dataclass's fields are already flat
    # dicts/lists/strings (see their .to_dict() — an identity mapping), so
    # this is a safe, generic inverse as long as the dict came from the
    # matching .to_dict() in the first place.
    return cls(**d)


def _default_rules() -> dict:
    return json.loads(_DEFAULT_RULES_PATH.read_text())


def _resolve_rules(ctx: dict) -> dict:
    """The rules actually governing insight evaluation right now — the
    workspace's rules/active.json if a pilot has edited one, else the
    shipped defaults. Distinct from _default_rules()/get_default_rules,
    which is always "what's shipped" (needed as the rule playground's
    comparison baseline for "reset to shipped defaults")."""
    if ctx.get("active_workspace_id"):
        return ws.load_workspace_rules(ctx["workspace_dir"], _default_rules())
    return _default_rules()


def _current_engine(ctx: dict) -> tuple[dict, str]:
    """
    The active workspace's locked engine_model (Spec 02 §5.6) — applied
    unconditionally, never per-log. In legacy (no active registry
    workspace) mode there's no lock to read, so this falls back to the
    same --engine/env/config.json/default precedence every other
    standalone operation already uses.
    """
    if ctx.get("active_workspace_id"):
        manifest = ws.load_manifest(ctx["workspace_dir"])
        return load_engine_config(manifest.engine_model), manifest.engine_model
    engine_name = _resolve_engine_name(None)
    return load_engine_config(engine_name), engine_name


def _sources(ctx: dict):
    """The log-source factory the transport installed (Spec 04 §9.3): the
    host never lists or opens a log folder itself."""
    return ctx["log_sources"]


def _require_active(ctx: dict) -> None:
    if not ctx.get("active_workspace_id"):
        raise RpcError(
            "NO_ACTIVE_WORKSPACE",
            "no active workspace — create one first (workspace.create_workspace / the + New workspace action)",
        )


async def _classify_ingest(content: bytes, filename: str, workspace_dir: Path, sources) -> dict:
    """
    Classify one uploaded file before it becomes a flight (Spec 01 §7
    import_and_update, browser drag-and-drop path). Ground session /
    short flight / corrupt log auto-exclusions are recorded to
    exclusions.json here too, via the same shared classifier
    scan_workspace() (folder-scan) and load_directory() (CLI) use — this
    used to be a hand-rolled RPM/IAS heuristic that could silently
    disagree with the other two ingestion paths on what counts as a
    flight (Spec 02 §5.11.2).
    """
    reason = unsupported_log_reason(filename, content[:4096].decode("utf-8-sig", errors="replace").split("\n", 1)[0])
    if reason:
        return {"classification": "unsupported", "filename": filename, "reason": reason}
    df, info = load_log_bytes(content, filename)
    version = info.raw.get("recording")
    key = unit_source_key(content, filename)
    if version:
        _exclusions.bind_recording(workspace_dir, filename, key, version)
    df = detect_phases(df, verbose=False)
    min_flight_duration_min = resolve_min_flight_duration_min()
    category, reason = _exclusions.classify_for_auto_exclusion(df, min_flight_duration_min)
    if category is not None:
        _exclusions.add_auto_exclusion(workspace_dir, filename, category, reason, key=key, recording=version)
        if _exclusions.is_excluded(filename, _exclusions.load_exclusions(workspace_dir), key):
            return {"classification": category, "filename": filename, "reason": reason}
        # else: this exact filename was already overridden -> falls through, becomes a flight below.
    else:
        # Review R03: an exclusion in force — the pilot's own, or any entry
        # bound to this recording — applies to an upload as it does to the
        # folder scan and the CLI (which check before analysing), whatever
        # the classifier says now. is_excluded honours overrides, recording
        # binding and rolling SkyView names. The one exception: the app's own
        # pre-v0.30 ground-session / short-flight entry, which the classifier
        # now admits (Spec 02 v0.30); it is removed only once the flight is
        # filed (op_import_files), so an interruption loses nothing (F02).
        data = _exclusions.load_exclusions(workspace_dir)
        if _exclusions.is_excluded(filename, data, key) and not _exclusions.reopenable(data, filename, key):
            entry = _exclusions._find_entry(data, filename) or {}
            return {"classification": entry.get("category") or "user_defined", "filename": filename,
                    "reason": entry.get("reason")}

    fid = _compute_flight_id(flight_fingerprint(df, info))
    if version:
        # Placed as the scan and the CLI place a recording (B2); shorter
        # downloads it makes ambiguous are flagged once it is filed.
        ambiguous: list = []
        incoming = _uploaded_import(content, filename, key, "dynon")
        fid, placed = await ws.place_recording(workspace_dir, sources, content, incoming, fid, ambiguous)
        if placed == "updated":
            return {"classification": "updated", "filename": filename, "flight_id": fid, "source_format": "dynon",
                    "_ambiguous": ambiguous}
        if placed == "new":
            return {"classification": "new", "filename": filename, "flight_id": fid, "source_format": "dynon",
                    "_ambiguous": ambiguous}
    if (workspace_dir / "flights" / fid / "analysis.json").exists():
        return {"classification": "duplicate", "filename": filename, "flight_id": fid}
    # Spec 02 v0.16 §5.7: the other AXIS log of a flight already here (the
    # SD-card log of an aircraft-log flight, or the reverse) joins it.
    partner = ws.find_cross_format_flight(
        workspace_dir, info.aircraft_ident, (df["datetime"].iloc[0], df["datetime"].iloc[-1]), info.source_format,
    ) if len(df) else None
    if partner is not None:
        return {"classification": "merged", "filename": filename, "flight_id": partner,
                "source_format": info.source_format}
    return {"classification": "new", "filename": filename, "flight_id": fid, "source_format": info.source_format}


def _load_workspace_flights(workspace_dir: Path) -> list[FlightAnalysis]:
    flights_dir = workspace_dir / "flights"
    if not flights_dir.is_dir():
        return []
    out = []
    for d in sorted(flights_dir.iterdir()):
        f = d / "analysis.json"
        if f.exists():
            out.append(_dataclass_from_dict(FlightAnalysis, json.loads(f.read_text())))
    return out


def _downsample_series(content: bytes, filename: str, channels: list[str], n_buckets: int = 400,
                       assignments: Optional[dict] = None,
                       window: Optional[tuple[float, float]] = None) -> dict:
    """
    Each channel is downsampled independently, with its own min/max
    envelope per bucket (Spec 07 §11.2) — not all channels sampled at one
    reference channel's row indices, which silently dropped other
    channels' real extremes (finding 6: a CO spike and an overboost MAP
    peak both vanished behind RPM's envelope). Bucket edges depend only
    on row count, never on any channel's values, so channels fetched at
    different times under lazy fetch (§11.1) still land on identical
    bucket boundaries as if fetched together (§13.5). NaN rows are
    excluded from a bucket's argmin/argmax so a channel with scattered
    gaps doesn't have its true peak edged out by comparing against NaN.

    The synced-cursor readout no longer assumes every active channel has
    a point at the exact cursor x — the frontend does its own
    nearest-point lookup per series instead (§11.2).
    """
    df, _info = load_log_bytes(content, filename, channel_assignments=assignments)
    if window is not None:
        # Spec 07 §11.3: one stretch of the flight, for a zoomed chart or an
        # event's worst moment — every row when it fits in 2 × n_buckets
        # points, else the same envelope over that stretch alone.
        start_s, end_s = window
        df = df[(df["elapsed_s"] >= start_s) & (df["elapsed_s"] <= end_s)].reset_index(drop=True)
    t = df["elapsed_s"].to_numpy()
    present = [c for c in channels if c in df.columns]
    if not present:
        return {}
    if window is not None and len(df) <= 2 * n_buckets:
        return {col: [[round(float(ts), 1), None if v != v else round(float(v), 1)]
                      for ts, v in zip(t, df[col].to_numpy(dtype=float))] for col in present}

    edges = [int(round(i * len(df) / n_buckets)) for i in range(n_buckets + 1)]

    out: dict[str, list[list[Optional[float]]]] = {}
    for col in present:
        vals = df[col].to_numpy(dtype=float)
        indices: set[int] = set()
        for i in range(n_buckets):
            lo, hi = edges[i], edges[i + 1]
            if hi <= lo:
                continue
            seg = vals[lo:hi]
            finite = np.flatnonzero(~np.isnan(seg))
            if len(finite) == 0:
                continue
            indices.add(lo + int(finite[np.argmin(seg[finite])]))
            indices.add(lo + int(finite[np.argmax(seg[finite])]))

        points = []
        for idx in sorted(indices):
            v = vals[idx]
            points.append([round(float(t[idx]), 1), None if v != v else round(float(v), 1)])
        out[col] = points
    return out


# ── op handlers ───────────────────────────────────────────────────────────
# Each handler: (params: dict, ctx: dict) -> JSON-serializable result.
# ctx carries the resolved logs_dir/workspace_dir for this server instance,
# plus registry_path/workspaces_root/active_workspace_id (Spec 02 v0.5).

def op_get_default_rules(params: dict, ctx: dict) -> Any:
    return _default_rules()


def op_get_workspace_rules(params: dict, ctx: dict) -> Any:
    """The rule playground's opening state — resolved rules (active.json
    if edited, else shipped) plus the shipped defaults alongside, so the
    UI can show "shipped default: X" next to an edited value without a
    second round trip. card_topic_ids (Spec 14 §5.1 v0.6): the topics that
    have a Flight view card — enabled or not — so Settings can list a
    disabled topic as disabled without also listing the ones the engine
    never surfaces."""
    _require_active(ctx)
    rules = _resolve_rules(ctx)
    return {
        "rules": rules, "shipped_rules": _default_rules(),
        "card_topic_ids": [t for t in rules["rules"] if t not in NO_CARD_TOPICS],
    }


def op_save_workspace_rules(params: dict, ctx: dict) -> Any:
    _require_active(ctx)
    ws.save_workspace_rules(ctx["workspace_dir"], params["rules"])
    return {"rules": params["rules"]}


def op_reset_workspace_rules(params: dict, ctx: dict) -> Any:
    _require_active(ctx)
    ws.reset_workspace_rules(ctx["workspace_dir"])
    return {"rules": _resolve_rules(ctx)}


def op_save_baseline_config(params: dict, ctx: dict) -> Any:
    """The rule playground's other document (Spec 01 §8.4 v0.8): unlike
    rules/active.json, outlier_z_threshold feeds update_fleet's
    outliers() too, not just evaluate_insights — so this rebuilds the
    fleet rather than just persisting, same as save_workspace_rules would
    if rules affected FleetMetric (they don't)."""
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    before = ws.load_selection(workspace_dir).baseline_config or {}
    # Pinned references are their own decisions (set_reference /
    # clear_reference, Journal reference_pin), not settings: a settings
    # save keeps them as stored. The page edits the fleet's provenance
    # copy, which doesn't carry them — saving it used to delete every pin.
    after = {k: v for k, v in params["baseline_config"].items() if k != "pinned_references"}
    if before.get("pinned_references"):
        after["pinned_references"] = before["pinned_references"]
    ws.update_baseline_config(workspace_dir, after)
    fleet = ws.rebuild_fleet(workspace_dir)
    _sync_setting_entries(workspace_dir, before, after)
    return fleet.to_dict()


def _sync_setting_entries(workspace_dir: Path, before: dict, after: dict) -> None:
    """Spec 14 v0.13 §6.1: a setting edited away from shipped has its
    Journal entry (updated in place when edited again); one back at
    shipped has none."""
    was = {d["ref_id"]: d for d in ws.setting_decisions(before)}
    now = {d["ref_id"]: d for d in ws.setting_decisions(after)}
    for ref_id, d in now.items():
        if was.get(ref_id, {}).get("current") != d["current"]:
            ws.upsert_journal_entry(workspace_dir, kind="changed_setting", ref_id=ref_id, what=f"Setting: {d['label']}",
                                    where={"setting": ref_id, "tab": "reference"})
    for ref_id in was.keys() - now.keys():
        ws.remove_journal_entry(workspace_dir, kind="changed_setting", ref_id=ref_id)


def _num(v: Any) -> str:
    """A setting's number as Settings shows it: 2.0, 0.25, 15."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, float):
        return f"{v:.1f}" if v.is_integer() else f"{v:g}"
    return str(v)


def _setting_value(d: dict, key: str) -> str:
    """One setting's value as the pilot reads it."""
    v = d[key]
    if v is None:
        return "follows the global value" if d["field"] == "outlier_z_threshold_overrides" else "the profile's own"
    if d["field"]:
        return _num(v[d["field"]][d["metric_id"]])
    if d["ref_id"] == "recent_window":
        return (f"{_num(v['recent_window_hours'])} h, {_num(v['recent_window_min_flights'])}–"
                f"{_num(v['recent_window_max_flights'])} flights")
    (val,) = v.values()
    return _num(val)


def _setting_text(d: dict) -> str:
    return f"{_setting_value(d, 'current')} (shipped: {_setting_value(d, 'shipped')})"


def op_aircraft_config(params: dict, ctx: dict) -> dict:
    from . import aircraft_config
    _require_active(ctx)
    root = ctx["workspace_dir"]
    try:
        if params.get("action") and _is_running(ctx, "scan"):
            raise RpcError("BUSY", "Wait for Sync to finish before changing configuration.")
        if params.get("action") == "import":
            if len(params["files"]) != 2:
                raise RpcError("BAD_PARAMS", "Choose one DFG and one SFG from the same export.")
            files = []
            for item in params["files"]:
                content, name = _log_content(item, ctx)
                files.append({"filename": name, "content": content})
            params = {**params, "files": files}
        with aircraft_config.LOCK:
            result = aircraft_config.settings(root, params)
        if params.get("action"):
            ws.reconcile_journal(root, active_rules=_resolve_rules(ctx), shipped_rules=_default_rules())
        return result
    except (KeyError, ValueError, TypeError, AttributeError, StopIteration, OverflowError) as exc:
        raise RpcError("BAD_PARAMS", "Check the aircraft, recording selection, export time and paired SkyView DFG/SFG files.") from exc


def op_list_changed_settings(params: dict, ctx: dict) -> Any:
    """Spec 14 v0.13 §5: the settings that differ from shipped, each with
    its shipped value and its Journal entry — what Settings marks. No
    effect computed (that is Journal's, on open)."""
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    ws.reconcile_journal(workspace_dir, active_rules=_resolve_rules(ctx), shipped_rules=_default_rules())
    from .aircraft_config import decisions
    entries = {e["ref_id"]: e["id"] for e in ws.load_journal(workspace_dir)["entries"] if e["kind"] == "changed_setting"}
    return {"settings": [
        {"ref_id": ref, "label": title, "current": a["config_id"][:10], "shipped": "Automatic",
         "entry_id": entries.get(ref)} for ref, title, a in decisions(workspace_dir)
    ] + [
        {"ref_id": d["ref_id"], "label": d["label"], "current": _setting_value(d, "current"),
         "shipped": _setting_value(d, "shipped"), "entry_id": entries.get(d["ref_id"])}
        for d in ws.setting_decisions(ws.load_selection(workspace_dir).baseline_config)
    ] + [
        # Spec 14 v0.14 §5.3: channel assignments are changed settings too.
        {"ref_id": f"channel_assignment:{raw}", "label": f"Log channels — {_gp_channel_label(raw)}",
         "current": _assignment_text(value), "shipped": "Not assigned",
         "entry_id": entries.get(f"channel_assignment:{raw}")}
        for raw, value in ws.load_workspace_settings(workspace_dir).channel_assignments.items()
    ]}


def op_reset_setting(params: dict, ctx: dict) -> Any:
    """*Reset to shipped* for one setting, from Settings or Journal: the
    setting goes back to shipped, everything else in baseline_config
    (other settings, pinned references) stays; the entry goes."""
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    if str(params["ref_id"]).startswith("aircraft_config:"):
        from .aircraft_config import decisions, read
        for ref, _, assignment in decisions(workspace_dir):
            if ref == params["ref_id"]:
                group = next(g for g in read(workspace_dir)["groups"] if assignment in g["assignments"])
                op_aircraft_config({"action": "assign", "aircraft_idents": group["aircraft_idents"],
                                    "flight_ids": assignment["flight_ids"]}, ctx)
                break
        return _get_or_build_fleet(workspace_dir).to_dict()
    if str(params["ref_id"]).startswith("channel_assignment:"):
        # Spec 14 v0.14 §5.3: Reset to shipped clears the assignment; the
        # affected flights become Needs re-analysis.
        raw = params["ref_id"].split(":", 1)[1]
        settings = ws.load_workspace_settings(workspace_dir)
        settings.channel_assignments.pop(raw, None)
        ws.save_workspace_settings(workspace_dir, settings)
        ws.remove_journal_entry(workspace_dir, kind="changed_setting", ref_id=params["ref_id"])
        return _get_or_build_fleet(workspace_dir).to_dict()
    before = ws.load_selection(workspace_dir).baseline_config or {}
    try:
        after = ws.baseline_config_with_setting_reset(before, params["ref_id"])
    except ValueError as e:
        raise RpcError("NOT_FOUND", str(e))
    ws.update_baseline_config(workspace_dir, after)
    fleet = ws.rebuild_fleet(workspace_dir)
    _sync_setting_entries(workspace_dir, before, after)
    return fleet.to_dict()


def op_what_if_rules(params: dict, ctx: dict) -> Any:
    """
    Spec 01 §7 `what_if_rules` / Spec 03 §5.5's live diff: for every
    flight currently in the fleet, evaluate_insights under both the
    *currently active* rules/baseline_config and a candidate (either or
    both supplied) — pure and fast, per spec, since neither input changes
    what update_fleet already computed for baselines/points. A candidate
    baseline_config only changes which side of outlier_z_threshold a
    z-score falls on, not the mean/std/points themselves, so this swaps
    fleet_analysis.provenance on an in-memory copy rather than actually
    rebuilding the fleet — the same shortcut resolve_outlier_z_threshold's
    per-metric resolution already makes real for evaluate_insights.
    Nothing here is persisted; that's save_workspace_rules/
    save_baseline_config's job once the pilot commits.
    """
    from dataclasses import replace as _dc_replace

    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    current_rules = _resolve_rules(ctx)
    current_fleet = _get_or_build_fleet(workspace_dir)

    candidate_rules = params.get("rules") or current_rules
    candidate_baseline_config = params.get("baseline_config")
    candidate_fleet = (
        _dc_replace(current_fleet, provenance={**current_fleet.provenance, "baseline_config": candidate_baseline_config})
        if candidate_baseline_config is not None else current_fleet
    )

    filters = _workspace_filters(ctx)
    out: dict[str, dict] = {}
    for fa in _load_workspace_flights(workspace_dir):
        before = evaluate_insights(fa, current_fleet, current_rules, filters=filters)
        after = evaluate_insights(fa, candidate_fleet, candidate_rules, filters=filters)
        out[fa.flight_id] = {"before": before.to_dict(), "after": after.to_dict()}
    return {"flights": out}


def _topic_insight_signature(iset, topic_id: str) -> frozenset:
    t = next((t for t in iset.to_dict()["topics"] if t["topic_id"] == topic_id), None)
    return frozenset((i["rule_id"], i["severity"]) for i in (t["insights"] if t else []))


def op_apply_card_rule_edit(params: dict, ctx: dict) -> Any:
    """Spec 14 §7.2 — the insight card's own Apply, replacing the retired
    playground's "Apply to workspace". Same mechanics as op_exclude_flight
    (§7.1): evaluate every flight's insights for the one edited topic
    before and after, so the counted effect and any "rule changed"
    markers are real, not estimated. The preview the card shows before
    this (acceptance 5) is the existing what_if_rules RPC — unchanged,
    reused as-is — so the card's preview and this apply can never
    disagree about what the edit does; there's only one evaluation path."""
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    topic_id = params["topic_id"]
    new_topic = params["topic"]
    rules = _resolve_rules(ctx)
    fleet = _get_or_build_fleet(workspace_dir)
    filters = _workspace_filters(ctx)
    flights = _load_workspace_flights(workspace_dir)

    before = {fa.flight_id: _topic_insight_signature(evaluate_insights(fa, fleet, rules, filters=filters), topic_id) for fa in flights}

    new_rules = {**rules, "rules": {**rules["rules"], topic_id: new_topic}}
    ws.save_workspace_rules(workspace_dir, new_rules)
    resolved = _resolve_rules(ctx)

    changed = [
        fa.flight_id for fa in flights
        if _topic_insight_signature(evaluate_insights(fa, fleet, resolved, filters=filters), topic_id) != before[fa.flight_id]
    ]

    # Spec 14 v0.10 §6: the topic's Journal entries follow the rule now in
    # force — a rule_edit entry while the rule differs from shipped, a
    # disabled_topic entry while the pilot has it off. A further edit
    # updates the entry; Enable, or an edit back to shipped, removes it
    # (and resolves the markers it caused).
    entries = _sync_rule_entries(workspace_dir, topic_id, resolved)
    entry = entries.get("disabled_topic") or entries.get("rule_edit")
    if entry is not None:
        reason = ("the topic was turned off" if entry["kind"] == "disabled_topic"
                  else f"a rule setting changed on {topic_id}")
        for fid in changed:
            ws.add_reference_change_marker(
                workspace_dir, flight_id=fid, cause_journal_entry_id=entry["id"], cause_kind="rule_edit",
                cause_topic_id=topic_id, reason=reason,
            )
    return {"rules": resolved, "journal_entry": entry, "changed_flight_ids": changed}


def _sync_rule_entries(workspace_dir: Path, topic_id: str, resolved: dict) -> dict:
    """Upsert or remove `topic_id`'s rule_edit / disabled_topic entries so
    they match the rule in force. Returns {kind: entry} for those in force."""
    decisions = {kind for _, kind in ws.rule_decisions(
        {"rules": {topic_id: resolved["rules"].get(topic_id, {})}}, _default_rules())}
    out = {}
    for kind in ("rule_edit", "disabled_topic"):
        if kind in decisions:
            out[kind] = ws.upsert_journal_entry(workspace_dir, kind=kind, ref_id=topic_id,
                                                what=f"Rule: {topic_id}", where={"topic_id": topic_id})
        else:
            ws.remove_journal_entry(workspace_dir, kind=kind, ref_id=topic_id)
    return out


def op_revert_rule_edit(params: dict, ctx: dict) -> Any:
    """Removes a rule decision from Journal or a "rule changed" marker
    (Spec 14 v0.10 §6): a rule_edit entry puts the topic's rule back to
    shipped (its enabled flag stays as it is); a disabled_topic entry
    turns the topic back on. The entry goes, with its markers."""
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    entry = ws.get_journal_entry(workspace_dir, entry_id=params["entry_id"])
    if entry is None or entry["kind"] not in ("rule_edit", "disabled_topic"):
        raise RpcError("NOT_FOUND", f"no rule_edit or disabled_topic journal entry {params['entry_id']}")
    topic_id = entry["ref_id"]
    rules = _resolve_rules(ctx)
    current = rules["rules"].get(topic_id, {})
    if entry["kind"] == "rule_edit":
        shipped = _default_rules()["rules"].get(topic_id, {})
        topic = {**shipped, "enabled": current.get("enabled", True)}
    else:
        topic = {**current, "enabled": True}
    ws.save_workspace_rules(workspace_dir, {**rules, "rules": {**rules["rules"], topic_id: topic}})
    resolved = _resolve_rules(ctx)
    _sync_rule_entries(workspace_dir, topic_id, resolved)
    return {"rules": resolved}


def op_list_engines(params: dict, ctx: dict) -> Any:
    engines_dir = resource("engines")
    results = []
    for p in sorted(engines_dir.glob("*.json")):
        cfg = json.loads(p.read_text())
        meta = cfg.get("_metadata", {})
        results.append({
            "id": p.stem, "engine": meta.get("engine", p.stem),
            "source_status": meta.get("source_status", "UNKNOWN"), "hash": content_hash(cfg),
        })
    return results


def op_get_engine_limits(params: dict, ctx: dict) -> Any:
    """Spec 14 §5 Engine tab — the active workspace's engine profile and
    its OM limit catalog, read-only (phase-aware suppression included
    for display; no engine-overrides support yet, Q1)."""
    engine_cfg, engine_name = _current_engine(ctx)
    meta = engine_cfg.get("_metadata", {})
    return {
        "engine": {
            "id": engine_name,
            "engine": meta.get("engine", engine_name),
            "variant": meta.get("variant"),
            "om_reference": meta.get("om_reference"),
            "source_status": meta.get("source_status", "UNKNOWN"),
        },
        "limits": limit_catalog(engine_cfg),
        # Spec 14 v0.13 §5: the engine version in effect (its What's new
        # page, Spec 13, isn't generated yet).
        "engine_version": __version__,
        # Spec 14 §5.1 Stratification panel — research-paper §6.2 constants
        # (fleet.py DA_BANDS/OAT_BANDS), read-only; not engine-specific but
        # bundled here so Settings loads them in the same round trip.
        "band_edges": {
            "da_band": [{"min": lo, "max": hi, "name": name} for lo, hi, name in DA_BANDS],
            "oat_band": [{"min": lo, "max": hi, "name": name} for lo, hi, name in OAT_BANDS],
        },
    }


def op_get_channel_registry(params: dict, ctx: dict) -> Any:
    """Spec 07 v0.2 §4/§12: the chartable set, grouped, with each
    channel's insight-evidence companions, plus slot-group membership
    and the hard slot cap — the single source of truth the UI keeps no
    parallel list of (D4)."""
    channels = [
        {
            "id": c.id, "unit": c.unit, "description": c.description, "label": c.label,
            "group": c.group, "slot_group": c.slot_group, "companions": list(c.companions),
            "unit_variant_of": c.unit_variant_of,
        }
        for c in CHANNEL_REGISTRY.values() if c.chartable
    ]
    slot_groups = [{"id": sg.id, "label": sg.label, "members": list(sg.members)} for sg in SLOT_GROUPS.values()]
    return {"channels": channels, "slot_groups": slot_groups, "max_chart_slots": MAX_CHART_SLOTS}


async def op_ingest_log(params: dict, ctx: dict) -> Any:
    content, filename = _log_content(params, ctx)
    return await _classify_ingest(content, filename, ctx["workspace_dir"], _sources(ctx))


def op_analyze_flight(params: dict, ctx: dict) -> Any:
    content, filename = _log_content(params, ctx)
    engine_name = _resolve_engine_name(params.get("engine"))
    engine_cfg = load_engine_config(engine_name)
    fa = analyze_flight(content, filename, engine_cfg, engine_name)
    return fa.to_dict()


def _expand_channels(channels: list[str]) -> list[str]:
    """Spec 07 §11.1: a slot-group id expands to its members here, so a
    caller can pass e.g. "egt_cyl" directly instead of pre-expanding it
    client-side."""
    out: list[str] = []
    for cid in channels:
        sg = SLOT_GROUPS.get(cid)
        out.extend(sg.members if sg else [cid])
    return out


def op_get_series(params: dict, ctx: dict) -> Any:
    content, filename = _log_content(params, ctx)
    channels = params.get("channels")
    if not channels:
        raise RpcError("BAD_PARAMS", "channels is required")
    return _downsample_series(content, filename, _expand_channels(channels))


def op_update_fleet(params: dict, ctx: dict) -> Any:
    fas = [_dataclass_from_dict(FlightAnalysis, d) for d in params["flight_analyses"]]
    engine_cfg = load_engine_config(_resolve_engine_name(params.get("engine")))
    fleet = update_fleet(fas, excluded=params.get("excluded"), baseline_config=params.get("baseline_config"),
                         engine_config=engine_cfg)
    return fleet.to_dict()


def op_evaluate_insights(params: dict, ctx: dict) -> Any:
    fa = _dataclass_from_dict(FlightAnalysis, params["flight_analysis"])
    fleet = _dataclass_from_dict(FleetAnalysis, params["fleet_analysis"])
    rules = params.get("rules") or _default_rules()
    return evaluate_insights(fa, fleet, rules, annotations=params.get("annotations"),
                             filters=params.get("filters")).to_dict()


def op_analyze_ecu(params: dict, ctx: dict) -> Any:
    fas = [_dataclass_from_dict(FlightAnalysis, d) for d in params["flight_analyses"]]
    return analyze_ecu(fas).to_dict()


def op_analyze_ecu_workspace(params: dict, ctx: dict) -> Any:
    """The ECU view's live data (Spec 03 §5.4): every flight already in
    the active workspace, aggregated server-side — unlike op_analyze_ecu,
    the caller doesn't round-trip each flight's full FlightAnalysis over
    the wire just to hand it straight back."""
    return analyze_ecu(_load_workspace_flights(ctx["workspace_dir"])).to_dict()


def op_validate_rules(params: dict, ctx: dict) -> Any:
    engine_cfg, _ = _current_engine(ctx)
    return validate_rules(params["rules"], limit_ids={lim["id"] for lim in limit_catalog(engine_cfg)})


def _source_filename(workspace_dir: Path, flight_id: str) -> Optional[str]:
    """The real log filename to show in the UI — not the flight_id hash,
    which op_get_flight/op_list_flights fell back to displaying whenever
    this returned None for a folder-scanned flight (same root cause as
    op_get_flight_series before: only the workspace's own persisted copy
    was ever checked, and only import_files writes one of those). A
    folder-scanned flight still has its real filename recorded in
    FlightSources.imports regardless — that's the actual source of truth
    for "what was this log called," not the workspace copy's presence."""
    return ws.source_filename(workspace_dir, flight_id)


def _flight_summary(workspace_dir: Path, fa: FlightAnalysis) -> dict:
    """Spec 16 §4.2 flights_list: the flight facts and phase summary (minutes
    per phase, from the stored phases) and which source it was analysed from."""
    phases: dict = {}
    for p in fa.phases or []:
        phases[p["phase"]] = round(phases.get(p["phase"], 0.0) + (p["end_s"] - p["start_s"]) / 60.0, 1)
    imp = ws.analysed_import(ws.load_sources(workspace_dir, fa.flight_id))
    m = fa.metrics or {}
    return {
        "source": source_label(VIA_FORMAT.get(imp.via) if imp else None),
        "facts": {k: (m.get(k) or {}).get("value")
                  # F18: the cruise density altitude and OAT, the conditions a
                  # metric is read against (eis.metrics, flights_list).
                  for k in ("duration_min", "airborne_min", "max_altitude_ft", "max_ias_kt",
                            "cruise_da_ft", "cruise_oat_c")},
        "phase_min": phases,
        "events": len(fa.exceedances or []),
    }


async def op_list_flights(params: dict, ctx: dict) -> Any:
    """Every flight's header, quality and log filename; with `summary`, the
    flight facts and phase summary (S13). Every row carries its
    identification (`ident`: route, local times, takeoffs and landings —
    Spec 16 §4.4) when it is known, and the pilot's `name` / `notes`.
    `identify: true` first fills the identification of flights lacking it
    (reads their logs once). `name` keeps flights whose name or notes
    contain it (case-insensitive)."""
    from . import flight_ident as fi
    if params.get("identify"):
        await fi.ensure_async(ctx["workspace_dir"], _sources(ctx))
    names = fi.load_names(ctx["workspace_dir"])
    want = (params.get("name") or "").strip().lower()
    out = []
    for fa in _load_workspace_flights(ctx["workspace_dir"]):
        named = names.get(fa.flight_id) or {}
        if want and want not in f"{named.get('name', '')} {named.get('notes', '')}".lower():
            continue
        row = {"flight_id": fa.flight_id, "header": fa.header, "quality": fa.quality,
               "source_filename": _source_filename(ctx["workspace_dir"], fa.flight_id)}
        ident = fi.current(ctx["workspace_dir"], fa)
        if ident is not None:
            row["ident"] = {k: v for k, v in ident.items() if k not in ("key", "version")}
        if named:
            row["name"] = named.get("name") or None
            row["notes"] = named.get("notes") or None
        if params.get("summary"):
            row["summary"] = _flight_summary(ctx["workspace_dir"], fa)
        out.append(row)
    return out


def op_flight_set_name(params: dict, ctx: dict) -> Any:
    """Spec 16 §4.4: the pilot's name and notes for a flight (both
    optional; empty clears). Carried by workspace export."""
    from . import flight_ident as fi
    _require_active(ctx)
    fid = params.get("flight_id")
    if not fid or not (ctx["workspace_dir"] / "flights" / str(fid) / "analysis.json").is_file():
        raise RpcError("NOT_FOUND", f"no flight {fid} in this workspace")
    if params.get("name") is None and params.get("notes") is None:
        raise RpcError("BAD_PARAMS", "flight_set_name needs name and/or notes")
    try:
        got = fi.set_name(ctx["workspace_dir"], fid, params.get("name"), params.get("notes"))
    except ValueError as e:
        raise RpcError("BAD_PARAMS", str(e))
    return {"flight_id": fid, "name": got.get("name"), "notes": got.get("notes")}


async def op_flights_find(params: dict, ctx: dict) -> Any:
    """Spec 16 D10: flights for a description in words — date words
    (\"Oct 24\", \"last Friday\"), airport codes and names, counts
    (\"three landings\"), name words — ≤ `limit` (10) candidates ranked,
    with what matched and what the description was understood to ask."""
    from datetime import date as _date
    from . import flight_ident as fi
    _require_active(ctx)
    text = params.get("description")
    if not isinstance(text, str) or not text.strip():
        raise RpcError("BAD_PARAMS", "flights_find needs a description, e.g. \"the Oct 24 flight with three landings\"")
    rows = await op_list_flights({"identify": True}, ctx)
    today = _date.fromisoformat(params["today"]) if params.get("today") else None
    limit = max(1, min(10, int(params.get("limit") or 10)))
    return fi.find([{"flight_id": r["flight_id"], "ident": r.get("ident"), "date": r["header"].get("date"),
                     "name": r.get("name"), "notes": r.get("notes")} for r in rows], text, today=today, limit=limit)


def op_get_flight(params: dict, ctx: dict) -> Any:
    flight_id = params["flight_id"]
    f = ctx["workspace_dir"] / "flights" / flight_id / "analysis.json"
    if not f.exists():
        raise RpcError("NOT_FOUND", f"no flight {flight_id} in this workspace")
    fa = _dataclass_from_dict(FlightAnalysis, json.loads(f.read_text()))
    fleet = _get_or_build_fleet(ctx["workspace_dir"])
    annotations = ws.annotations_for_flight(ctx["workspace_dir"], flight_id)
    iset = evaluate_insights(fa, fleet, _resolve_rules(ctx), annotations=annotations,
                             filters=_workspace_filters(ctx))
    # Live selection, not fleet.excluded — the fleet is a cache that's
    # only rebuilt explicitly (Spec 03 principle 3), but whether a flight
    # is excluded right now is simple, authoritative state that shouldn't
    # wait on a rebuild to display correctly.
    excluded_entry = next((e for e in ws.load_selection(ctx["workspace_dir"]).excluded if e["flight_id"] == flight_id), None)
    return {
        "flight_analysis": fa.to_dict(), "insight_set": iset.to_dict(),
        "source_filename": _source_filename(ctx["workspace_dir"], flight_id),
        # Spec 14 §7.1 — the Flight view header's "Contributes to
        # reference / Excluded from reference (reason)" state, and any
        # open "reference changed" markers (acceptance 8) for this flight.
        # Review R07: eligibility is separate from the pilot's exclusion — a
        # ground run is never reference data, whatever the selection says,
        # and has no include/exclude to offer.
        "reference_state": {
            "excluded": excluded_entry is not None, "reason": excluded_entry["reason"] if excluded_entry else None,
            "eligible": not _exclusions.is_ground_run(fa),
            "ineligible_reason": _exclusions.GROUND_RUN_NOT_REFERENCE if _exclusions.is_ground_run(fa) else None,
        },
        "reference_changes": ws.open_reference_changes_for_flight(ctx["workspace_dir"], flight_id),
        # Spec 16 §4.4/§4.7: the flight's identification — route, local
        # start with its zone — when it is known.
        "ident": _ident_of(ctx["workspace_dir"], fa),
    }


def _ident_of(ws_dir: Path, fa) -> Optional[dict]:
    from . import flight_ident as fi
    i = fi.current(ws_dir, fa)
    return {k: v for k, v in i.items() if k not in ("key", "version")} if i else None


def _engine_config_for(workspace_dir: Path) -> dict:
    """The workspace's locked engine profile when it has a manifest, else
    the standalone precedence (see _current_engine) — update_fleet needs
    it only for the expected-hottest-cylinder prior (Spec 08 §3)."""
    if (workspace_dir / "manifest.json").exists():
        return load_engine_config(ws.load_manifest(workspace_dir).engine_model)
    return load_engine_config(_resolve_engine_name(None))


def _get_or_build_fleet(workspace_dir: Path) -> FleetAnalysis:
    cache = workspace_dir / "fleet" / "analysis.json"
    if cache.exists():
        return _dataclass_from_dict(FleetAnalysis, json.loads(cache.read_text()))
    if (workspace_dir / "manifest.json").exists():
        # No cache yet: the workspace's own fleet — its exclusions, baseline
        # configuration, engine and filters — exactly as rebuild_fleet
        # computes it (review R01), without writing anything.
        return ws.fleet_for_exclusions(workspace_dir, ws.load_selection(workspace_dir).excluded)
    fas = _load_workspace_flights(workspace_dir)
    return update_fleet(fas, engine_config=_engine_config_for(workspace_dir))


def op_get_fleet(params: dict, ctx: dict) -> Any:
    fleet = _get_or_build_fleet(ctx["workspace_dir"])
    result = fleet.to_dict()
    if params.get("include_pressure_counts", True):
        result.update(_pressure_counts(ctx, fleet))
    return result


def _pressure_counts(ctx, fleet):
    from . import aircraft_config
    root = ctx["workspace_dir"]
    if not aircraft_config.read(root)["groups"]:
        return {}
    counts = {}
    for fid in fleet.flight_ids:
        fa = ws.load_flight_analysis(root, fid)
        result = fa and fa.header.get("skyview_pressure", {}).get("assessment")
        if result:
            state = result["state"]
            counts[state] = counts.get(state, 0) + 1
    return {"pressure_counts": counts} if counts else {}


def op_get_trends_panels(params: dict, ctx: dict) -> Any:
    """Spec 12 R3.3: panel layout for the Trends page, built from the
    topic register rather than a frontend metric list."""
    from . import help as _help

    fleet = _get_or_build_fleet(ctx["workspace_dir"])
    register = _help.load_register() or {"topics": []}
    filters = ws.load_filters(ctx["workspace_dir"])["filters"]
    filtered_limit_ids = {_filters.target_key(f) for f in filters}
    engine_cfg, _ = _current_engine(ctx)
    panels = build_trends_panels(fleet, register, filtered_limit_ids, engine_config=engine_cfg)
    # Spec 12 v0.10 G2: a CAS panel shows its duration filter as a header
    # note, not a band — the web needs the duration to say so.
    durations = {_filters.target_key(f): (f.get("duration") or {}).get("max_event_s") for f in filters}
    for p in panels:
        if p.get("cas_id") and durations.get(p["panel"]) is not None:
            p["filter_max_event_s"] = durations[p["panel"]]
    return {"panels": panels, **_pressure_counts(ctx, fleet)}


# ── Log channels (Spec 01 v0.23 §6.5, Spec 14 v0.14 §5.3) ────────────────────

def _assignments(ctx: dict) -> dict:
    if not ctx.get("active_workspace_id"):
        return {}
    return dict(ws.load_workspace_settings(ctx["workspace_dir"]).channel_assignments)


def _analysis_params(ctx: dict) -> dict:
    return ws.analysis_params(ctx["workspace_dir"]) if ctx.get("active_workspace_id") else {}


def _gp_channel_label(raw: str) -> str:
    return "analog " + raw.rsplit("_", 1)[-1]


def _assignment_text(value) -> str:
    """An assignment as Settings and the Journal state it: "CO ppm", or
    "CO ppm, 254 is not a reading" (Spec 14 v0.15 §5.3)."""
    name = _channel_name(assignment_target(value))
    ignore = assignment_ignore_value(value)
    return name if ignore is None else f"{name}, {ignore:g} is not a reading"


def _channel_name(target: str) -> str:
    cdef = CHANNEL_REGISTRY.get(target)
    if cdef is None:
        return target
    return f"{cdef.label} {cdef.unit}".strip() if cdef.unit and cdef.unit not in cdef.label else cdef.label


async def _log_channel_rows(workspace_dir: Path, sources) -> list[dict]:
    """One row per raw general-purpose channel any log in the workspace
    carries: the sources that log it, the observed range, the flights
    natively logging which registry channels (what may be assigned), and
    the current assignment."""
    assignments = ws.load_workspace_settings(workspace_dir).channel_assignments
    assigned_targets = {assignment_target(v) for v in assignments.values()}
    cache_path = workspace_dir / "channel_ranges.json"
    cache = json.loads(cache_path.read_text()) if cache_path.is_file() else {}
    rows: dict[str, dict] = {}
    for fid in ws.list_flight_ids(workspace_dir):
        fa = ws.load_flight_analysis(workspace_dir, fid)
        if fa is None:
            continue
        gp = [c for c in (fa.available_channels or []) if c.startswith("gp_analog_")]
        if not gp:
            continue
        src = ws.load_sources(workspace_dir, fid)
        fmt = VIA_FORMAT.get(ws.analysed_import(src).via, "unknown") if src and src.imports else "unknown"
        native = {c for c in (fa.available_channels or []) if not c.startswith("gp_analog_")} - assigned_targets
        skey = (fa.source_keys or [""])[0]
        ranges = cache.get(skey)
        if ranges is None and src is not None:
            found = await ws.read_source_bytes_async(workspace_dir, src, sources)
            if found is not None:
                df, _info = load_log_bytes(*found)
                ranges = {c: [float(df[c].min()), float(df[c].max())] for c in gp if c in df.columns and df[c].notna().any()}
                cache[skey] = ranges
        for raw in gp:
            r = rows.setdefault(raw, {"raw": raw, "label": _gp_channel_label(raw), "sources": set(), "flights": 0,
                                      "min": None, "max": None, "native": None})
            r["sources"].add(FORMATS[fmt].label)
            r["flights"] += 1
            lo, hi = (ranges or {}).get(raw, [None, None])
            if lo is not None:
                r["min"] = lo if r["min"] is None else min(r["min"], lo)
                r["max"] = hi if r["max"] is None else max(r["max"], hi)
            r["native"] = native if r["native"] is None else (r["native"] & native)
    if cache:
        cache_path.write_text(json.dumps(cache))
    out = []
    for raw in sorted(rows, key=lambda c: int(c.rsplit("_", 1)[-1])):
        r = rows[raw]
        native = r.pop("native") or set()
        value = assignments.get(raw)
        target = assignment_target(value)
        out.append({
            **r, "sources": sorted(r["sources"]),
            "assignment": ({"channel": target, "name": _channel_name(target),
                            "unit": (CHANNEL_REGISTRY[target].unit if target in CHANNEL_REGISTRY else None),
                            "ignore_value": assignment_ignore_value(value)} if target else None),
            # Registry channels the source doesn't log natively (Spec 14 §5.3).
            "options": [{"channel": cid, "name": _channel_name(cid), "unit": cdef.unit}
                        for cid, cdef in CHANNEL_REGISTRY.items()
                        if cdef.source == "raw" and cdef.chartable and not cid.startswith("gp_analog_")
                        and cid not in native and (cid == target or cid not in assigned_targets)],
        })
    return out


async def op_get_log_channels(params: dict, ctx: dict) -> Any:
    _require_active(ctx)
    return {"channels": await _log_channel_rows(ctx["workspace_dir"], _sources(ctx))}


async def op_set_channel_assignment(params: dict, ctx: dict) -> Any:
    """Assign (or clear, target null) a raw general-purpose channel. The
    target must be a registry channel the source lacks natively. Flights
    whose logs carry the raw channel become Needs re-analysis (Spec 02 §8);
    the assignment is a changed setting with its Journal entry."""
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    raw = str(params.get("raw") or "")
    target = params.get("target") or None
    # Spec 14 v0.15 §5.3: one value the input emits when the sensor isn't
    # reporting (an AXIS analog input reads 254 for its first seconds).
    ignore_value = params.get("ignore_value")
    if ignore_value is not None and ignore_value != "":
        try:
            ignore_value = float(ignore_value)
        except (TypeError, ValueError):
            raise RpcError("BAD_PARAMS", f"ignore_value must be a number, got {params.get('ignore_value')!r}")
        ignore_value = int(ignore_value) if ignore_value.is_integer() else ignore_value
    else:
        ignore_value = None
    rows = {r["raw"]: r for r in (await _log_channel_rows(workspace_dir, _sources(ctx)))}
    if raw not in rows:
        raise RpcError("BAD_PARAMS", f"no log in this workspace carries {raw}")
    if target is not None and target not in {o["channel"] for o in rows[raw]["options"]}:
        raise RpcError("BAD_PARAMS", f"{target} can't be assigned to {raw}: it must be a registry channel the source doesn't log itself")
    settings = ws.load_workspace_settings(workspace_dir)
    if target:
        settings.channel_assignments[raw] = ws.channel_assignment_value(target, ignore_value)
    else:
        settings.channel_assignments.pop(raw, None)
    ws.save_workspace_settings(workspace_dir, settings)
    ws.reconcile_journal(workspace_dir, active_rules=_resolve_rules(ctx), shipped_rules=_default_rules())
    ref = f"channel_assignment:{raw}"
    if target:
        ws.upsert_journal_entry(workspace_dir, kind="changed_setting", ref_id=ref,
                                what=ws.channel_assignment_title(raw, target, rows[raw]["sources"], ignore_value),
                                where={"setting": ref, "tab": "engine"})
    return {"channels": (await _log_channel_rows(workspace_dir, _sources(ctx)))}


async def op_engine_status_samples(params: dict, ctx: dict) -> dict:
    """Spec 01 §7. Experimental raw evidence only, never stored."""
    from . import engine_status
    from .contract import engine_profile_ref

    root = ctx["workspace_dir"]
    fid = params.get("flight_id")
    limit = params.get("limit", 200)
    keys = [k for k in ("cursor", "selection") if k in params and not (k == "cursor" and params[k] is None)]
    if (not isinstance(fid, str) or type(limit) is not int or not 1 <= limit <= 1000
            or len(keys) > 1 or any(not isinstance(params[k], str) or not re.fullmatch(
                r"[1-9][0-9]{0,18}\.[0-9a-f]{64}", params[k]) for k in keys)):
        raise RpcError("BAD_PARAMS", "Invalid evidence request.")
    if fid not in ws.list_flight_ids(root):
        raise RpcError("NOT_FOUND", "Recording unavailable.")
    fa = ws.load_flight_analysis(root, fid)
    if not fa or not fa.lane_check_evidence:
        return engine_status.unsupported("source")
    profile = fa.provenance.get("engine_profile") or {}
    expected = engine_profile_ref(load_engine_config("912iS"), "912iS")
    if profile.get("id") != expected.id or profile.get("hash") != expected.hash:
        return engine_status.unsupported("profile")
    found = await ws.flight_bytes_async(root, fid, _sources(ctx))
    if not found or unit_source_key(*found) not in fa.source_keys:
        raise RpcError("NOT_FOUND", "Recording changed or unavailable.")
    try:
        return engine_status.page(*found, root, fid, limit, params.get("cursor"), params.get("selection"))
    except ValueError as exc:
        raise RpcError("NOT_FOUND", "Recording or evidence selection changed.") from exc


async def op_lane_samples(params: dict, ctx: dict) -> dict:
    """A bounded page from the verified recording, never the resampled chart."""
    from .loader import dynon_lane_rows
    import math

    root = ctx["workspace_dir"]
    fid = params["flight_id"]
    if fid not in ws.list_flight_ids(root):
        raise RpcError("NOT_FOUND", "Recording unavailable.")
    fa = ws.load_flight_analysis(root, fid)
    if not fa or not fa.lane_check_evidence:
        raise RpcError("NOT_FOUND", "No SkyView evidence. Sync first.")
    offset = params.get("offset", 0)
    if (type(offset) is not int or offset < 0 or
            any(type(params.get(k)) not in (int, float) for k in ("start_s", "end_s"))):
        raise RpcError("BAD_PARAMS", "Expected numeric times and a non-negative integer offset.")
    try:
        start, end = float(params["start_s"]), float(params["end_s"])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise RpcError("BAD_PARAMS", "Invalid sample window.")
    if not (0 <= start <= end and math.isfinite(end)):
        raise RpcError("BAD_PARAMS", "Invalid sample window.")
    found = await ws.flight_bytes_async(root, fid, _sources(ctx))
    if not found or unit_source_key(*found) not in fa.source_keys:
        raise RpcError("NOT_FOUND", "Recording changed or unavailable. Reconnect and sync.")
    rows, _ = dynon_lane_rows(*found)
    window = rows[rows.elapsed_s.between(start, end)]
    page = window.iloc[offset:offset + 200]
    samples = []
    for row in page.to_dict("records"):
        sample = {key: float(row[key]) if math.isfinite(row[key]) else None
                  for key in ("elapsed_s", "rpm", "volts_a", "volts_b")}
        for lane in ("A", "B"):
            word = row.get(lane)
            sample[lane] = f"{int(word):08X}" if word is not None and math.isfinite(word) else None
        samples.append(sample)
    return {"samples": samples, "total": len(window)}


async def op_get_flight_series(params: dict, ctx: dict) -> Any:
    """The Flight view's timeline. Checks the workspace's own persisted
    copy first (fast path — every upload-imported flight has one), then
    falls back to re-reading from wherever ws.read_source_bytes can
    actually find it (a scanned flight's registered log folder) — a
    folder-scanned flight never gets a copy written into the workspace
    itself (only import_files does that), so without this fallback its
    timeline had nowhere to read from at all, regardless of whether the
    source file was still perfectly reachable on disk."""
    flight_id = params["flight_id"]
    channels = params.get("channels")
    if not channels:
        raise RpcError("BAD_PARAMS", "channels is required")
    window = None
    if params.get("start_s") is not None or params.get("end_s") is not None:
        try:
            window = (float(params.get("start_s", 0.0)), float(params.get("end_s", float("inf"))))
        except (TypeError, ValueError):
            raise RpcError("BAD_PARAMS", "start_s and end_s are seconds into the flight")
        if window[1] < window[0]:
            raise RpcError("BAD_PARAMS", "end_s is before start_s")
    workspace_dir = ctx["workspace_dir"]
    found = await ws.flight_bytes_async(workspace_dir, flight_id, _sources(ctx))
    if found is None:
        raise RpcError("NOT_FOUND", f"no source log reachable for flight {flight_id} "
                       "(recording changed or unavailable, reconnect the source and sync)")
    content, filename = found
    # `max_points` (Spec 16 §4.2's series cap): at most that many points per
    # channel — every row of a window that fits, else the min/max envelope.
    n_buckets = 400
    if params.get("max_points") is not None:
        try:
            n_buckets = max(10, int(params["max_points"]) // 2)
        except (TypeError, ValueError):
            raise RpcError("BAD_PARAMS", "max_points is a whole number")
    return _downsample_series(content, filename, _expand_channels(channels), n_buckets=n_buckets,
                              assignments=_assignments(ctx), window=window)


def op_rebuild_fleet(params: dict, ctx: dict) -> Any:
    if ctx.get("active_workspace_id"):
        return ws.rebuild_fleet(ctx["workspace_dir"]).to_dict()
    fas = _load_workspace_flights(ctx["workspace_dir"])
    fleet = update_fleet(fas, engine_config=_engine_config_for(ctx["workspace_dir"]))
    _write_workspace(ctx["workspace_dir"], fas, fleet)
    return fleet.to_dict()


_uploaded_import = ws.uploaded_import   # shared with the CLI (B2)


def _upload_order(unit) -> tuple:
    """Sort key for an upload's log units (B2): SkyView recordings longest
    first, then by digest; everything else keeps its order after them."""
    content, filename, _key = unit
    head = content[:4096].decode("utf-8-sig", errors="replace").split("\n", 1)[0]
    if not is_dynon_header(head):
        return (1, 0, "")
    try:
        v = dynon_version(content, filename)
    except Exception:  # noqa: BLE001 — reported when the unit is classified
        return (1, 0, "")
    return (0, -v["rows"], v["digest"])


def _merge_uploaded(content: bytes, filename: str, classification: dict, workspace_dir: Path,
                    engine_cfg, engine_name, unit_key: Optional[str] = None) -> None:
    """An uploaded AXIS log joining the flight its other-format log made
    (Spec 02 v0.16 §5.7): kept in the flight's folder and recorded as an
    import; the aircraft log becomes the analysed source, the flight keeps
    its id and its annotations follow."""
    fid = classification["flight_id"]
    via = ws.via_for_source_format(classification.pop("source_format", None))
    src = ws.load_sources(workspace_dir, fid)
    preferred = ws.via_rank(via) < ws.via_rank(ws.analysed_import(src).via)
    d = workspace_dir / "flights" / fid
    imp = _uploaded_import(content, filename, unit_key or _source_key(content), via)
    (d / imp.relative_path).write_bytes(content)
    src.imports.append(imp)
    ws.save_sources(workspace_dir, src)
    if preferred:
        old = ws.load_flight_analysis(workspace_dir, fid)
        fresh = with_flight_id(
            analyze_flight(content, filename, engine_cfg, engine_name, params=ws.analysis_params(workspace_dir)), fid)
        ws.save_flight_analysis(workspace_dir, fresh)
        if old is not None:
            ws.migrate_limit_annotations(workspace_dir, old, fresh)


async def op_import_files(params: dict, ctx: dict) -> Any:
    """
    Workflow (Spec 01 §7 import_and_update, scoped to explicitly-uploaded
    bytes rather than a directory scan): classify each file, analyze the
    new ones, persist source bytes alongside the analysis so `get_series`
    can re-parse them later, record provenance (Spec 02 §6.2 FlightSources)
    so the flight shows up correctly in the Flights table regardless of
    whether it arrived via this upload path or a folder scan, merge with
    whatever's already in the workspace, and rebuild the fleet once at
    the end.

    Always uses the active workspace's locked engine (Spec 02 §5.6) — a
    per-call `engine` override doesn't apply here the way it does for the
    standalone analyze_flight op; a workspace-scoped import can't put a
    flight in the workspace under a different engine than the one every
    other flight there uses.
    """
    engine_cfg, engine_name = _current_engine(ctx)
    workspace_dir = ctx["workspace_dir"]

    results = []
    new_fas = []
    # One file can hold several log units (a Dynon log's power cycles,
    # loader.log_units): each is classified and imported on its own.
    units = []
    for item in params["files"]:
        content, filename = _log_content(item, ctx)
        try:
            listed = log_units(content, filename)
        except Exception:  # noqa: BLE001 — _classify_ingest reports the unreadable file
            listed = [(filename, _source_key(content))]
        units.extend((content, name, key) for name, key in listed)
    # B2: SkyView recordings are filed longest first (then by digest), so
    # the flights a batch makes don't depend on the order of its files: a
    # short download then meets every longer one it could belong to.
    # Results are reported in the files' own order.
    order = sorted(range(len(units)), key=lambda n: _upload_order(units[n]))
    by_unit: dict[int, dict] = {}
    for n in order:
        content, filename, unit_key = units[n]
        classification = await _classify_ingest(content, filename, workspace_dir, _sources(ctx))
        if classification["classification"] == "merged":
            _merge_uploaded(content, filename, classification, workspace_dir, engine_cfg, engine_name, unit_key)
            _exclusions.drop_auto_ground_session(workspace_dir, filename, unit_key)   # held now (F02)
            by_unit[n] = classification
            continue
        if classification["classification"] == "duplicate":
            # Already a flight: a pre-v0.30 automatic skip of it goes too.
            _exclusions.drop_auto_ground_session(workspace_dir, filename, unit_key)
        if classification["classification"] not in ("new", "updated"):
            by_unit[n] = classification
            continue
        fa = analyze_flight(content, filename, engine_cfg, engine_name, params=ws.analysis_params(workspace_dir))
        # A browser upload has no real folder reference (unlike a scanned
        # log_folders entry) — log_folder_path says so plainly rather
        # than fabricating one. Spec 03 v0.22 §5.1: the format, so the
        # Source column can name it.
        imp = _uploaded_import(content, filename, unit_key,
                               ws.via_for_source_format(classification.pop("source_format", None)))
        fa = with_flight_id(fa, classification["flight_id"], dynon=bool(imp.recording))
        ambiguous = classification.pop("_ambiguous", [])
        ws.file_uploaded(workspace_dir, content, imp, fa)
        # Filed: a pre-v0.30 automatic skip of this recording goes now, not
        # before (review F02).
        _exclusions.drop_auto_ground_session(workspace_dir, filename, unit_key)
        flagged = [ws.flag_ambiguous(workspace_dir, ws.load_sources(workspace_dir, ofid), oimp, fa.flight_id, filename)
                   for ofid, oimp in ambiguous]
        assessment = fa.header.get("skyview_pressure", {}).get("assessment")
        if assessment and assessment["state"] in ("Unverified", "Conflicting — unverified"):
            classification["offer_configuration"] = True
        new_fas.append(fa)
        by_unit[n] = {**classification, "flight_id": fa.flight_id, **({"ambiguous": flagged} if flagged else {})}

    results = [by_unit[n] for n in sorted(by_unit)]

    all_fas = _load_workspace_flights(workspace_dir) + new_fas
    # de-dupe in case a file was re-imported in the same batch as an existing one
    by_id = {fa.flight_id: fa for fa in all_fas}
    if ctx.get("active_workspace_id"):
        # The fleet as a scan leaves it (R3): every flight but the ones left
        # out of the baseline, with the workspace's baseline configuration
        # and filters, and its shift history kept.
        _write_workspace(workspace_dir, list(by_id.values()), None)
        fleet = ws.rebuild_fleet(workspace_dir)
    else:
        fleet = update_fleet(list(by_id.values()), engine_config=_engine_config_for(workspace_dir))
        _write_workspace(workspace_dir, list(by_id.values()), fleet)

    if ctx.get("active_workspace_id") and new_fas:
        # A recording with no GPS fix that never took off is placed where
        # the aircraft was (Spec 16 E15): the flights around it may be new.
        from . import flight_ident as _fi
        _fi.place_on_ground(workspace_dir)
    if ctx.get("active_workspace_id"):
        manifest = ws.load_manifest(workspace_dir)
        manifest.flight_count = len(by_id)
        manifest.updated_at = _now_iso()
        ws.save_manifest(workspace_dir, manifest)

    return {"results": results, "flight_count": len(by_id), "fleet_key": fleet.fleet_key}


async def op_list_flights_with_status(params: dict, ctx: dict) -> Any:
    """
    The Spec 03 §5.1 Flights-table row shape — a host-side join of
    FlightAnalysis + FlightSources (Spec 02 §6.2) + FleetSelection (§6.3)
    that no single stored document has on its own.
    """
    workspace_dir = ctx["workspace_dir"]
    selection = ws.load_selection(workspace_dir)
    excluded = {e["flight_id"]: e["reason"] for e in selection.excluded}
    fleet = _get_or_build_fleet(workspace_dir)
    rules = _resolve_rules(ctx)
    filters = _workspace_filters(ctx)

    unreachable_folders: set[str] = set()
    if ctx.get("active_workspace_id"):
        manifest = ws.load_manifest(workspace_dir)
        unreachable_folders = {f.path for f in manifest.log_folders if not f.reachable}

    # Spec 03 v0.17 §5.1: work waiting for the pilot's go-ahead — logs found
    # in the folders but not analysed, and flights analysed by an older engine.
    pending_logs, stale_ids = (await ws.pending_work_async(workspace_dir, _sources(ctx))) if ctx.get("active_workspace_id") else ([], [])
    min_flight_min = resolve_min_flight_duration_min()
    stale = set(stale_ids)

    from . import flight_ident as fi
    names = fi.load_names(workspace_dir)
    rows = []
    for fid in ws.list_flight_ids(workspace_dir):
        fa = ws.load_flight_analysis(workspace_dir, fid)
        if fa is None:
            continue
        src = ws.load_sources(workspace_dir, fid)
        # Spec 16 §4.4 / Spec 03: the route, local start with its zone,
        # takeoffs and landings (computed on Sync), and the pilot's name.
        ident = fi.current(workspace_dir, fa) or {}
        iset = evaluate_insights(fa, fleet, rules, filters=filters)
        insights = [i for t in iset.topics for i in t.get("insights", [])]
        worst = None
        for ins in insights:
            if worst is None or _SEVERITY_RANK[ins["severity"]] < _SEVERITY_RANK[worst]:
                worst = ins["severity"]
        # Spec 03 v0.43 §5.1: the Insights column counts events by severity,
        # info left out — a limit insight counts its events, any other one 1.
        event_counts: dict = {}
        for ins in insights:
            if ins["severity"] != "info":
                event_counts[ins["severity"]] = event_counts.get(ins["severity"], 0) + (len(ins.get("events") or []) or 1)

        status = "analyzed"
        if src and src.missing:
            status = "missing"
        elif src and src.imports and all(imp.log_folder_path in unreachable_folders for imp in src.imports):
            status = "folder_unreachable"
        elif fid in stale:
            status = "needs_reanalysis"
        elif _exclusions.is_ground_run(fa):
            # #8: a ground run is a flight, shown as a ground session and
            # never in the reference set (update_fleet leaves it out).
            status = "ground_session"
        elif _exclusions.is_short_flight(fa, min_flight_min):
            # Spec 02 v0.30: an ordinary flight, in reference, labelled.
            status = "short_flight"

        h = fa.header
        # The import the analysis comes from (Spec 02 v0.16 §5.7): the
        # aircraft log of a merged AXIS pair, else the latest.
        last_import = ws.analysed_import(src)
        rows.append({
            "flight_id": fid,
            "date": h.get("date"),
            "airport": h.get("airport_hint") or "—",
            "duration_min": fa.metrics.get("duration_min", {}).get("value"),
            "engine_hours": h.get("engine_hours_end"),
            # #8: the meter engine_hours is read from, labelled (absent in an
            # analysis stored before 1.3.1).
            # The primary meter (sorted first); a recording with none shows
            # its first named meter, e.g. CAN engine time (#8 R02).
            "meter": (h.get("meters") or [None])[0],
            "insight_count": len(insights),
            "worst_severity": worst,
            "event_counts": event_counts,
            "in_baselines": None if _exclusions.is_ground_run(fa) else fid not in excluded,
            # Review R07: whether the flight can be reference data at all (a
            # ground run can't); separate from the pilot's exclusion.
            "reference_eligible": not _exclusions.is_ground_run(fa),
            "excluded_reason": None if _exclusions.is_ground_run(fa) else excluded.get(fid),
            "status": status,
            "different_tail_number": src.different_tail_number if src else None,
            "filename": last_import.filename if last_import else (_source_filename(workspace_dir, fid) or ""),
            # Spec 03 v0.22 §5.1: the Source column names the format.
            "source_format": VIA_FORMAT.get(last_import.via, "unknown") if last_import else "unknown",
            # Spec 03 v0.23 §5.1: the formats of the flight's other imports.
            "also_source_formats": sorted({
                VIA_FORMAT.get(i.via, "unknown") for i in (src.imports if src else [])
                if i is not last_import and i.via != (last_import.via if last_import else None)
            } - {"unknown"}),
            "log_folder": last_import.log_folder_path if last_import else "",
            "identified": bool(ident),
            "route": list(ident.get("route") or []),
            "start_local": ident.get("start_local"),
            "tz_abbrev": ident.get("tz_abbrev"),
            "takeoffs": ident.get("takeoffs"),
            "landings": ident.get("landings"),
            "name": (names.get(fid) or {}).get("name") or None,
            # #8: a ground session's engine running time (0: engine off),
            # from its phases; None for any other row.
            # From the stored RPM measure (review R06): None when the analysis
            # predates it or the log has no RPM; engine_data says which.
            **_engine_run_fields(fa, status),
        })
    # Spec 03 §5.1 "Unreadable": logs the scan couldn't read or analyse,
    # with the reason — not "Needs analysis", which they'd never leave.
    if ctx.get("active_workspace_id"):
        # A Drive folder (Spec 17) isn't a disk path: its logs are listed by
        # the scan, which drops the record when the log leaves the pool.
        drive_paths = {lf.path for lf in ws.load_manifest(workspace_dir).log_folders
                       if (lf.folder_id or "").startswith("drive:")}
        inventory = ws.load_unit_inventory(workspace_dir)
        for skey, u in ws.current_unreadable(workspace_dir).items():
            if u.get("log_folder") not in drive_paths and \
                    not (Path(u.get("log_folder", "")).expanduser() / u.get("relative_path", "")).is_file():
                continue   # the file is gone; nothing to show
            # D21: a SkyView session's own date where the scan recorded it,
            # else what the file name says (a SkyView download date, marked).
            stat = (u["size"], u["mtime_ms"]) if u.get("size") is not None else None
            date, basis = ws.log_date(u["filename"], ws.inventory_date(
                inventory, u.get("log_folder", ""), u.get("relative_path", ""), u["filename"], stat))
            rows.append({
                "flight_id": None, "source_key": skey, "date": date or "", "date_basis": basis,
                "airport": "—", "duration_min": None, "engine_hours": None, "insight_count": None,
                "worst_severity": None, "in_baselines": None, "excluded_reason": None, "status": "unreadable",
                "unreadable_reason": u.get("reason"), "different_tail_number": None,
                "filename": u["filename"], "log_folder": u.get("log_folder", ""),
            })
    for p in pending_logs:
        # No results yet: what the file name and folder say, nothing more.
        rows.append({
            "flight_id": None, "source_key": p["source_key"], "date": p["date"] or "",
            "date_basis": p.get("date_basis"), "airport": "—",
            "duration_min": None, "engine_hours": None, "insight_count": None, "worst_severity": None,
            "in_baselines": None, "excluded_reason": None, "status": "needs_analysis",
            "different_tail_number": None, "filename": p["filename"], "log_folder": p["log_folder"],
        })
    return {"rows": rows}


def _insight_signature(iset) -> frozenset:
    """(topic_id, rule_id, severity) per insight — the same grain
    Baselines.tsx's whatIf diff already uses client-side (added/removed/
    changed), here so exclude can tell which *other* flights' verdicts
    moved (Spec 14 §7.1, acceptance 8)."""
    return frozenset(
        (t["topic_id"], i["rule_id"], i["severity"])
        for t in iset.to_dict()["topics"] for i in t["insights"]
    )


def _other_flights_whose_verdict_changes(workspace_dir, flight_id, before_fleet, after_fleet, rules, filters) -> list[str]:
    """Flights other than `flight_id` whose insight verdict differs between
    the two fleets — what an exclusion (or its reversal) changes elsewhere.
    One computation for the exclude itself and for its preview (§7.1), so
    the preview's count and the Journal's counted effect can't disagree."""
    others = [fa for fa in _load_workspace_flights(workspace_dir) if fa.flight_id != flight_id]
    return [
        fa.flight_id for fa in others
        if _insight_signature(evaluate_insights(fa, before_fleet, rules, filters=filters))
        != _insight_signature(evaluate_insights(fa, after_fleet, rules, filters=filters))
    ]


def op_preview_reference_membership(params: dict, ctx: dict) -> Any:
    """Spec 14 §7.1 (v0.6): read-only — the other flights whose verdict
    would change if `flight_id` were excluded from the reference
    (action "exclude") or included again ("include"). Nothing is saved."""
    workspace_dir = ctx["workspace_dir"]
    flight_id = params["flight_id"]
    excluded = ws.load_selection(workspace_dir).excluded
    without = [e for e in excluded if e["flight_id"] != flight_id]
    with_it = without + [{"flight_id": flight_id, "reason": ""}]
    current = _get_or_build_fleet(workspace_dir)
    proposed = ws.fleet_for_exclusions(workspace_dir, with_it if params["action"] == "exclude" else without)
    changed = _other_flights_whose_verdict_changes(
        workspace_dir, flight_id, current, proposed, _resolve_rules(ctx), _workspace_filters(ctx),
    )
    return {"changed_flight_ids": changed}


def op_exclude_flight(params: dict, ctx: dict) -> Any:
    """Spec 14 §7.1: excluding a flight is also a Journal decision, with
    a reason, a counted effect, and a "reference changed" marker on any
    other flight whose insight verdict moved because the reference did.
    Computing that means evaluating every other flight's insights before
    and after — the one place in the app that sees both the before- and
    after-exclusion fleet, so it has to happen here rather than lazily
    at the next rebuild."""
    workspace_dir = ctx["workspace_dir"]
    flight_id = params["flight_id"]
    reason = params.get("reason", "")
    rules = _resolve_rules(ctx)
    filters = _workspace_filters(ctx)

    before_fleet = _get_or_build_fleet(workspace_dir)
    selection = ws.exclude_flight(workspace_dir, flight_id, reason)
    after_fleet = ws.rebuild_fleet(workspace_dir)
    changed = _other_flights_whose_verdict_changes(workspace_dir, flight_id, before_fleet, after_fleet, rules, filters)

    entry = ws.upsert_journal_entry(
        workspace_dir, kind="exclusion", ref_id=flight_id,
        what=_source_filename(workspace_dir, flight_id) or flight_id, where={"flight_id": flight_id}, reason=reason,
    )
    for fid in changed:
        ws.add_reference_change_marker(
            workspace_dir, flight_id=fid, cause_journal_entry_id=entry["id"], cause_kind="exclusion",
            cause_flight_id=flight_id, reason=reason,
        )
    return selection.to_dict()


def op_include_flight(params: dict, ctx: dict) -> Any:
    workspace_dir = ctx["workspace_dir"]
    flight_id = params["flight_id"]
    selection = ws.include_flight(workspace_dir, flight_id)
    ws.remove_journal_entry(workspace_dir, kind="exclusion", ref_id=flight_id)
    # The reference changed back: rebuild it, as excluding did (review R01).
    # Before, the excluded fleet stayed cached until some other rebuild.
    if ctx.get("active_workspace_id") or (workspace_dir / "manifest.json").exists():
        ws.rebuild_fleet(workspace_dir)
    return selection.to_dict()


def op_update_exclusion_reason(params: dict, ctx: dict) -> Any:
    """Spec 14 v0.10 §6.1: editing an exclusion's reason updates its entry;
    the exclusion itself (and so the reference) is unchanged."""
    workspace_dir = ctx["workspace_dir"]
    flight_id = params["flight_id"]
    selection = ws.load_selection(workspace_dir)
    hit = next((e for e in selection.excluded if e["flight_id"] == flight_id), None)
    if hit is None:
        raise RpcError("NOT_FOUND", f"{flight_id} is not excluded")
    hit["reason"] = params.get("reason", "")
    ws.save_selection(workspace_dir, selection)
    ws.upsert_journal_entry(
        workspace_dir, kind="exclusion", ref_id=flight_id,
        what=_source_filename(workspace_dir, flight_id) or flight_id, where={"flight_id": flight_id}, reason=hit["reason"],
    )
    return selection.to_dict()


def op_set_reference(params: dict, ctx: dict) -> Any:
    """Spec 12 §11.3: pin a metric's shift reference. Returns the updated
    BaselineConfig, not a rebuilt fleet — same shape as op_exclude_flight,
    since the pin only changes what the *next* update_fleet call does."""
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    metric_id = params["metric_id"]
    selection = ws.set_reference(workspace_dir, metric_id, params["flight_ids"], params.get("label"))
    # Re-pinning updates the entry (Spec 14 v0.10 §6.1).
    ws.upsert_journal_entry(
        workspace_dir, kind="reference_pin", ref_id=metric_id, what=metric_id, where={"metric_id": metric_id},
        note=params.get("label"),
    )
    return selection.baseline_config


def op_clear_reference(params: dict, ctx: dict) -> Any:
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    selection = ws.clear_reference(workspace_dir, params["metric_id"])
    ws.remove_journal_entry(workspace_dir, kind="reference_pin", ref_id=params["metric_id"])
    return selection.baseline_config


def op_preview_clear_reference(params: dict, ctx: dict) -> Any:
    """Spec 12 §5.7.1 item 5: read-only — never calls ws.clear_reference,
    so the unpin confirmation can preview the effect before the pilot
    commits to it."""
    _require_active(ctx)
    return ws.preview_clear_reference(ctx["workspace_dir"], params["metric_id"])


def op_delete_shift_event(params: dict, ctx: dict) -> Any:
    _require_active(ctx)
    return {"shift_history": ws.delete_shift_event(ctx["workspace_dir"], params["event_id"])}


# Engine running (#8 ground runs): one threshold, the classifier's.
ENGINE_RUNNING_RPM = _exclusions.ENGINE_RUNNING_RPM


async def _enrich_exclusion_entry(entry: dict, manifest: Optional["ws.WorkspaceManifest"], sources,
                                  workspace_dir: Optional[Path] = None) -> dict:
    """
    Best-effort extra context for one exclusions.json entry, for display
    (date/duration/airborne minutes/aircraft, and whether the engine ran)
    — none of this is stored in exclusions.json itself, so it means
    re-locating and re-parsing the source file: in a watched folder, or
    else the workspace's kept copy of an uploaded file (ws.uploaded_copies).
    None of the extra fields are added if neither has it or it fails to
    parse.

    engine_ran: the log has RPM and it passed ENGINE_RUNNING_RPM; False
    when the log has RPM and it never did, or has no engine data at all
    (avionics on, engine off); engine_run_min and max_rpm with it.
    """
    data = None
    log = await ws.find_log_file_by_name_async(manifest, entry["filename"], sources) if manifest is not None else None
    try:
        if log is not None:
            data = await log.aread_bytes()
            if entry.get("source_key") and entry["source_key"] != unit_source_key(data, entry["filename"]):
                return entry
        elif workspace_dir is not None:
            for path in ws.uploaded_copies(workspace_dir, entry["filename"]):
                b = path.read_bytes()
                if not entry.get("source_key") or entry["source_key"] == unit_source_key(b, entry["filename"]):
                    data = b
                    break
        if data is None:
            return entry
        df, info = load_log_bytes(data, entry["filename"])
        df = detect_phases(df, verbose=False)
        start, end = df["datetime"].iloc[0], df["datetime"].iloc[-1]
        airborne_s = sum(
            seg["duration_s"] for seg in phase_summary(df).to_dict("records")
            if seg["phase"] in AIRBORNE_PHASES
        )
        rpm = pd.to_numeric(df["rpm"], errors="coerce") if "rpm" in df.columns else pd.Series(dtype=float)
        run_min = _exclusions.engine_running_minutes(df)     # the analysed flights' measure (review R06)
        return {
            **entry,
            "date": start.strftime("%Y-%m-%d"),
            "duration_min": round((end - start).total_seconds() / 60),
            "airborne_min": round(airborne_s / 60),
            "aircraft_ident": info.aircraft_ident,
            "engine_ran": bool(run_min) if run_min is not None else False,
            "engine_run_min": run_min,                          # unrounded (review F03)
            "max_rpm": float(rpm.max()) if rpm.notna().any() else None,
            "engine_data": run_min is not None,
        }
    except Exception:
        return entry


async def op_list_exclusions(params: dict, ctx: dict) -> Any:
    """
    The Flights tab's "Skipped" list (Spec 02 §5.11.5, Spec 03 §5.1)
    — every ground_session/short_flight/
    corrupt_log/user_defined entry currently in effect (not overridden),
    for a file that never became a flight_id at all. Distinct from
    op_list_flights_with_status's excluded_reason/in_baselines, which is
    for flights that DID get analyzed and are just held out of baselines
    (FleetSelection, a different mechanism).

    params.enrich (default False): also re-locate and re-parse each
    entry's source file for date/duration/airborne-minutes/aircraft —
    real I/O per file, not something to pay for on every routine
    refresh(), so the caller opts in only when actually showing the
    list (not just its count for a chip badge).
    """
    workspace_dir = ctx["workspace_dir"]
    exclusions = _exclusions.load_exclusions(workspace_dir)
    entries = [e for e in exclusions.get("entries", []) if not e.get("user_override")]

    if params.get("enrich"):
        manifest = None
        if ctx.get("active_workspace_id"):
            try:
                manifest = ws.load_manifest(workspace_dir)
            except (FileNotFoundError, OSError):
                manifest = None
        entries = [await _enrich_exclusion_entry(e, manifest, _sources(ctx), workspace_dir) for e in entries]

    # Spec 02 v0.11 §7.5: an imported workspace's flights whose log
    # hasn't been found — no actions; they resolve when the log is added.
    from . import workspace_export as wx
    sender_missing = wx.missing_flights(workspace_dir) if ctx.get("active_workspace_id") else []
    return {"entries": entries, "summary": _exclusions.exclusion_summary(exclusions), "sender_missing": sender_missing}


def _engine_run_fields(fa, status: str) -> dict:
    """A Ground session row's engine running time (review R06): the stored
    RPM measure; None/None for any other row or an analysis that predates
    it (it is then due for re-analysis anyway); engine_data False when the
    log has no RPM evidence — not the same as an engine seen off."""
    if status != "ground_session":
        return {"engine_run_min": None, "engine_data": None}
    m = (fa.metrics or {}).get("engine_run_min")
    if m is None:
        return {"engine_run_min": None, "engine_data": None}
    if m.get("missing"):
        return {"engine_run_min": None, "engine_data": False}
    # Unrounded (review F03): 2 s running is 0.03 min, not 0 ("engine off").
    return {"engine_run_min": float(m["value"]), "engine_data": True}


_flight_holding = ws.flight_holding     # shared with the migration (review R02, R04)


async def op_include_excluded_log(params: dict, ctx: dict) -> Any:
    """
    Bring an auto/user-excluded log back — the exclusions.json
    counterpart to op_include_flight (which un-excludes an already-
    analyzed flight from baselines instead). The exclusion is overridden;
    the recording is then filed — a folder log by the scan, an uploaded
    one from the workspace's kept copy (ws.uploaded_copies, verified by
    the entry's recording key) as a re-upload would file it — and the
    result names the flight that actually holds *this* recording (review
    R02: an unrelated log the scan found is never taken for it).

    `outcome`: "filed" (flight_id: the flight holding it, new or one it
    joined as a duplicate), "needs_upload" (no readable copy anywhere —
    the override stays, so uploading it again files it), "changed" (the
    file under this name is now a different recording; Sync first) or
    "not_filed" (read, but the import filed nothing for it).
    """
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    filename = params["filename"]
    entry = _exclusions._find_entry(_exclusions.load_exclusions(workspace_dir), filename)
    if entry is None:
        raise RpcError("NOT_FOUND", f"no exclusion entry for {filename!r}")
    key = entry.get("source_key")
    try:
        _exclusions.set_user_override(workspace_dir, filename, True, params.get("reason", ""))
    except ValueError as e:
        raise RpcError("NOT_FOUND", str(e))
    scan_result = await ws.scan_workspace_async(workspace_dir, ctx["registry_path"], sources=_sources(ctx))
    if scan_result.new_flight_ids or scan_result.reanalyzed_flight_ids:
        ws.rebuild_fleet(workspace_dir)
    out = {"filename": filename, "included": True, "scan_result": scan_result.to_dict(), "flight_id": None}

    fid = _flight_holding(workspace_dir, filename, key)
    if fid is None:
        try:
            # The recording captured before the scan (review F01): the scan may
            # have bound this name's entry to a newer recording, which keeps
            # its own exclusion decision.
            data, origin = await _excluded_source(ctx, filename, key)
        except RpcError as e:
            out["outcome"] = {"RECORDING_CHANGED": "changed", "SOURCE_UNAVAILABLE": "unavailable"}.get(e.code, "needs_upload")
            return out
        if origin == "kept":
            # The kept copy holds the whole file: its other sessions are
            # already flights or still skipped; this one has the override.
            base, _ = split_session_name(filename)
            imported = await op_import_files({"files": [{"content": data, "filename": base}]}, ctx)
            out["import_results"] = [r for r in imported["results"] if r.get("filename") == filename]
            fid = _flight_holding(workspace_dir, filename, key) or next(
                (r["flight_id"] for r in out["import_results"]
                 if r.get("classification") in ("new", "updated", "duplicate", "merged") and r.get("flight_id")
                 and (workspace_dir / "flights" / r["flight_id"] / "analysis.json").exists()), None)
    out["flight_id"] = fid
    out["outcome"] = "filed" if fid else "not_filed"
    return out


_ENTRY_KEY = object()


async def _excluded_source(ctx: dict, filename: str, key=_ENTRY_KEY) -> tuple[bytes, str]:
    """A skipped recording's bytes and where they came from: "folder" (a
    watched folder's file under its name) or "kept" (the workspace's own
    copy of an uploaded file, ws.uploaded_copies). Either must be the
    recording the exclusion entry names (its key); a folder file that is
    now a different recording gives way to a kept copy that still is.
    `key`: the recording to find, when the caller captured it earlier — a
    scan may since have bound this name's entry to another recording
    (review F01); by default, the entry's key now."""
    _require_active(ctx)
    try:
        manifest = ws.load_manifest(ctx["workspace_dir"])
    except (FileNotFoundError, OSError):
        raise RpcError("NOT_FOUND", f"{filename} not found in any watched folder")
    if key is _ENTRY_KEY:
        entries = _exclusions.load_exclusions(ctx["workspace_dir"])["entries"]
        key = next((e.get("source_key") for e in entries if e["filename"] == filename), None)

    def kept() -> Optional[bytes]:
        for path in ws.uploaded_copies(ctx["workspace_dir"], filename):
            data = path.read_bytes()
            if not key or key == unit_source_key(data, filename):
                return data
        return None

    log = await ws.find_log_file_by_name_async(manifest, filename, _sources(ctx))
    if log is None:
        data = kept()
        if data is not None:
            return data, "kept"
        # #8: a reason the page can tell apart from a connection failure —
        # for a log that is skipped; a name the workspace doesn't know is
        # simply not found.
        if _exclusions._find_entry(_exclusions.load_exclusions(ctx["workspace_dir"]), filename) is None:
            raise RpcError("NOT_FOUND", f"{filename} isn't a skipped log of this workspace")
        # A watched folder that can't be listed may hold it: say so, without
        # claiming it was uploaded (review H04).
        for lf in manifest.log_folders:
            if (await _sources(ctx)(lf).alist()) is None:
                raise RpcError("SOURCE_UNAVAILABLE", f"{filename} wasn't found, and a watched folder can't be read "
                               "right now; reconnect it and try again")
        raise RpcError("NO_KEPT_COPY", f"{filename} isn't in a watched folder, and the workspace keeps no copy "
                       "of it: an uploaded file is kept only when one of its sessions became a flight")
    try:
        data = await log.aread_bytes()
    except LogUnavailable:
        data = kept()
        if data is not None:
            return data, "kept"
        raise RpcError("SOURCE_UNAVAILABLE", f"{filename} is in a watched folder that can't be read right now")
    if key and key != unit_source_key(data, filename):
        data = kept()
        if data is not None:
            return data, "kept"
        raise RpcError("RECORDING_CHANGED", "Recording changed. Sync before previewing it.")
    return data, "folder"


async def _excluded_bytes(ctx: dict, filename: str) -> bytes:
    return (await _excluded_source(ctx, filename))[0]


async def op_preview_excluded_log(params: dict, ctx: dict) -> Any:
    """
    Read-only preview of a skipped log's own data (Spec 02 §5.11.5)
    — runs analyze_flight() on it exactly like a real flight
    would, but persists nothing (no flights/<id> created, no
    exclusions.json change). The Skipped panel's "see the flight data"
    action, so a pilot can check whether a ground_session/short_flight/
    corrupt_log call was actually correct before deciding whether to
    Include it — without first having to bring it into the workspace to
    look.
    """
    content = await _excluded_bytes(ctx, params["filename"])
    engine_cfg, engine_name = _current_engine(ctx)
    fa = analyze_flight(content, params["filename"], engine_cfg, engine_name, params=_analysis_params(ctx))
    # Spec 03 v0.22 §5.9: the header names the source format and, for a
    # resampled log, the share of filled rows.
    _df, info = load_log_bytes(content, params["filename"])
    return {"flight_analysis": fa.to_dict(), "source_filename": params["filename"],
            "source_format": info.source_format, "filled_share": round(info.filled_share, 3)}


async def op_get_excluded_log_series(params: dict, ctx: dict) -> Any:
    channels = params.get("channels")
    if not channels:
        raise RpcError("BAD_PARAMS", "channels is required")
    content = await _excluded_bytes(ctx, params["filename"])
    return _downsample_series(content, params["filename"], _expand_channels(channels),
                              assignments=_assignments(ctx))


# ── Limit filters (Spec 09 §11.5) ───────────────────────────────────────────

def _workspace_filters(ctx: dict) -> list[dict]:
    return ws.load_filters(ctx["workspace_dir"])["filters"]


def _latest_engine_hours(flight_analyses: list[FlightAnalysis]) -> Optional[float]:
    hours = [fa.header.get("engine_hours_end") or fa.header.get("engine_hours_start") for fa in flight_analyses]
    hours = [h for h in hours if h is not None]
    return max(hours) if hours else None


def _target_limits(engine_cfg: dict) -> dict:
    """The engine profile's limits plus the classified CAS alerts, keyed
    by filter target key (Spec 09 v0.18 §4)."""
    return _filters.with_cas_targets({lim["id"]: lim for lim in limit_catalog(engine_cfg)})


def _target_of(params: dict) -> dict:
    """A request's filter target: {kind, ...}, or a bare limit_id."""
    if params.get("target"):
        return params["target"]
    if params.get("limit_id"):
        return {"kind": "limit", "limit_id": params["limit_id"]}
    raise RpcError("BAD_PARAMS", "a filter target (target or limit_id) is required")


def op_list_filters(params: dict, ctx: dict) -> Any:
    """The workspace's filters, each with its target's catalogue entry
    (a limit, or a CAS alert's pseudo entry), whether it currently applies
    (the engine's own validation) and a summary of its conditions."""
    engine_cfg, _ = _current_engine(ctx)
    limits = _target_limits(engine_cfg)
    fleet = _get_or_build_fleet(ctx["workspace_dir"])
    out = []
    for f in _workspace_filters(ctx):
        diags = _filters.validate_filter(f, limits, fleet)
        lim = limits.get(_filters.target_key(f))
        out.append({
            "filter": f,
            "limit": lim,
            "target_label": _filters.target_label(f["target"], lim["label"] if lim else None),
            "policy": _filters.resolve_filter_policy(lim) if lim else None,
            "valid": not [d for d in diags if d["code"] != "FILTER_CAS_MAGNITUDE"],
            "diagnostics": diags,
            "summary": _filters.band_text(f, lim) if lim else "",
        })
    return {"filters": out}


def op_propose_filter(params: dict, ctx: dict) -> Any:
    engine_cfg, _ = _current_engine(ctx)
    fleet = _get_or_build_fleet(ctx["workspace_dir"])
    target = _target_of(params)
    try:
        draft = _filters.propose_limit_filter(_load_workspace_flights(ctx["workspace_dir"]), fleet,
                                              target, engine_cfg)
    except ValueError as e:
        raise RpcError("NOT_FOUND", str(e))
    key = _filters.target_key({"target": target})
    draft["existing"] = next((f for f in _workspace_filters(ctx) if _filters.target_key(f) == key), None)
    return draft


def op_preview_filter(params: dict, ctx: dict) -> Any:
    fleet = _get_or_build_fleet(ctx["workspace_dir"])
    draft = _filters.migrate_filter(dict(params["filter"]))
    if not draft.get("reference"):
        engine_cfg, _ = _current_engine(ctx)
        lim = _target_limits(engine_cfg).get(_filters.target_key(draft))
        if lim is not None:
            draft["reference"] = {"flight_ids": _filters.select_reference(fleet, lim)}
    return _filters.preview_limit_filter(_load_workspace_flights(ctx["workspace_dir"]), fleet,
                                         _resolve_rules(ctx), _workspace_filters(ctx), draft)


def op_save_filter(params: dict, ctx: dict) -> Any:
    """Validate first (§7.3) — an invalid filter is refused, not stored —
    then save. A new filter, or an edit to its band or duration, takes a
    fresh reference of the most recent flights (§8.1). A CAS filter's
    magnitude condition is not stored (FILTER_CAS_MAGNITUDE: ignored)."""
    workspace_dir = ctx["workspace_dir"]
    engine_cfg, _ = _current_engine(ctx)
    fleet = _get_or_build_fleet(workspace_dir)
    fields = _filters.migrate_filter(dict(params["filter"]))
    if not fields.get("target"):
        raise RpcError("BAD_PARAMS", "a filter target is required")
    limits = _target_limits(engine_cfg)
    key = _filters.target_key(fields)
    lim = limits.get(key)
    if lim is not None and _filters.is_cas(lim):
        fields.pop("magnitude", None)
    existing = ws.get_filter(workspace_dir, fields["id"]) if fields.get("id") else None
    if fields.get("id") and existing is None:
        raise RpcError("NOT_FOUND", f"no filter {fields['id']}")
    if existing is None:
        other = next((f for f in _workspace_filters(ctx) if _filters.target_key(f) == key), None)
        if other is not None:
            raise RpcError("ALREADY_EXISTS", f"{_filters.target_label(fields['target'])} already has a filter; edit it instead")
    elif _filters.target_key(existing) != key:
        raise RpcError("BAD_PARAMS", "a filter's target can't be changed")

    new_reference = None
    if lim is not None and (existing is None or ws.filter_conditions_changed(existing, fields)):
        new_reference = _filters.select_reference(fleet, lim)
    candidate = {**(existing or {}), **fields,
                 "reference": {"flight_ids": new_reference} if new_reference is not None
                 else (existing or {}).get("reference", {"flight_ids": []})}
    for k in ("magnitude", "duration", "phases"):
        if not fields.get(k):
            candidate.pop(k, None)
    diags = _filters.validate_filter(candidate, limits, fleet)
    if diags:
        raise RpcError("INVALID_FILTER", " ".join(d["message"] for d in diags))
    hours = _latest_engine_hours(_load_workspace_flights(workspace_dir)) if existing is None else None
    saved = ws.save_filter(workspace_dir, fields, reference_flight_ids=new_reference, engine_hours=hours)
    # Created or edited: one entry, current values (Spec 14 v0.10 §6.1).
    ws.upsert_journal_entry(
        workspace_dir, kind="limit_filter", ref_id=saved["id"],
        what=f"Filter: {_filters.target_label(saved['target'], lim['label'] if lim else None)}",
        where={"target": saved["target"]}, note=saved.get("note"),
    )
    return saved


def op_delete_filter(params: dict, ctx: dict) -> Any:
    workspace_dir = ctx["workspace_dir"]
    flt = ws.get_filter(workspace_dir, params["id"])
    deleted = ws.delete_filter(workspace_dir, params["id"])
    if deleted and flt is not None:
        ws.remove_journal_entry(workspace_dir, kind="limit_filter", ref_id=params["id"])
    return {"deleted": deleted}


def op_filter_health(params: dict, ctx: dict) -> Any:
    """§8 / §11.2 evaluate_filter_health for every filter in the workspace,
    plus the count the Notes badge and Flights banner show (§10.4)."""
    engine_cfg, _ = _current_engine(ctx)
    fleet = _get_or_build_fleet(ctx["workspace_dir"])
    health = _filters.evaluate_filter_health(_load_workspace_flights(ctx["workspace_dir"]), fleet,
                                             _workspace_filters(ctx), engine_cfg)
    return {"health": health,
            "attention_count": sum(1 for h in health if h["status"] in ("breached", "drifting"))}


def op_list_rule_occurrences(params: dict, ctx: dict) -> Any:
    """Spec 09 v0.24 §11.2 / §12.5: every occurrence of each rule (a limit
    at one level, or a classified CAS alert) across the workspace's
    flights, excluded ones included — read from the stored analyses and
    the workspace's filters; nothing is re-analysed. `rule` narrows it to
    one rule id, a limit id (both levels) or a CAS alert name."""
    from . import flight_ident as fi
    from .occurrences import list_rule_occurrences
    _require_active(ctx)
    wd = ctx["workspace_dir"]
    engine_cfg, _ = _current_engine(ctx)
    fas = _load_workspace_flights(wd)
    filters = _workspace_filters(ctx)
    # A z filter's band edge needs its frozen baseline; the fleet is read
    # (or built) only then.
    needs_fleet = any((f.get("magnitude") or {}).get("mode") == "z" for f in filters)
    fleet = _get_or_build_fleet(wd) if needs_fleet else None
    idents = {}
    for fa in fas:
        i = fi.current(wd, fa)
        if i is not None:
            idents[fa.flight_id] = i
    return list_rule_occurrences(fas, filters, engine_cfg, rule=params.get("rule"), fleet=fleet,
                                 idents=idents, names=fi.load_names(wd))


def op_review_filter(params: dict, ctx: dict) -> Any:
    hours = _latest_engine_hours(_load_workspace_flights(ctx["workspace_dir"]))
    flt = ws.review_filter(ctx["workspace_dir"], params["id"], hours)
    if flt is None:
        raise RpcError("NOT_FOUND", f"no filter {params['id']}")
    return flt


def op_rebaseline_filter(params: dict, ctx: dict) -> Any:
    workspace_dir = ctx["workspace_dir"]
    flt = ws.get_filter(workspace_dir, params["id"])
    if flt is None:
        raise RpcError("NOT_FOUND", f"no filter {params['id']}")
    engine_cfg, _ = _current_engine(ctx)
    lim = _target_limits(engine_cfg).get(_filters.target_key(flt))
    if lim is None:
        raise RpcError("NOT_FOUND", f"no target {_filters.target_label(flt['target'])} in this engine profile")
    ref = _filters.select_reference(_get_or_build_fleet(workspace_dir), lim)
    return ws.rebaseline_filter(workspace_dir, params["id"], ref)


def op_copy_filters(params: dict, ctx: dict) -> Any:
    """
    §9 "Copy filters from…": copy another workspace's filters into the
    active one — only between workspaces with the same engine model.
    Copies get new ids and a fresh reference from this workspace's own
    flights; a target this workspace already filters is skipped, not
    overwritten. A copy that doesn't validate here (e.g. a z filter
    without enough reference flights with events) is still copied, and
    reported, so the pilot can fix or remove it. Nothing is automatic.
    """
    _require_active(ctx)
    source_id = params["source_workspace_id"]
    registry = ws.load_registry(ctx["registry_path"])
    source = next((e for e in registry.workspaces if e.id == source_id), None)
    if source is None:
        raise RpcError("NOT_FOUND", f"no workspace {source_id}")
    if source_id == ctx["active_workspace_id"]:
        raise RpcError("BAD_PARAMS", "can't copy filters from a workspace into itself")
    workspace_dir = ctx["workspace_dir"]
    target_model = ws.load_manifest(workspace_dir).engine_model
    source_dir = ctx["workspaces_root"] / source_id
    source_model = ws.load_manifest(source_dir).engine_model
    if source_model != target_model:
        raise RpcError("ENGINE_MISMATCH",
                       f"{source.name} is a {source_model} workspace; this one is {target_model} — "
                       f"filters are only copied between workspaces with the same engine model")

    engine_cfg = load_engine_config(target_model)
    limits = _target_limits(engine_cfg)
    fleet = _get_or_build_fleet(workspace_dir)
    hours = _latest_engine_hours(_load_workspace_flights(workspace_dir))
    already = {_filters.target_key(f) for f in _workspace_filters(ctx)}
    copied, skipped = [], []
    for f in ws.load_filters(source_dir)["filters"]:
        key = _filters.target_key(f)
        if key in already:
            skipped.append({"target": f["target"], "reason": "this workspace already filters this target"})
            continue
        lim = limits.get(key)
        if lim is None:
            skipped.append({"target": f["target"], "reason": "no such limit or alert in this engine profile"})
            continue
        fields = {k: f[k] for k in ("target", "magnitude", "duration", "phases", "note") if f.get(k) is not None}
        fields["copied_from"] = {"workspace_id": source_id, "filter_id": f.get("id")}
        saved = ws.save_filter(workspace_dir, fields, reference_flight_ids=_filters.select_reference(fleet, lim),
                               engine_hours=hours)
        already.add(key)
        diags = _filters.validate_filter(saved, limits, fleet)
        copied.append({"filter": saved, "valid": not diags, "diagnostics": diags})
    return {"copied": copied, "skipped": skipped}


def op_list_annotations(params: dict, ctx: dict) -> Any:
    """All annotations in the active workspace, or just one flight's
    (Spec 03 §5.6 browse view vs. a single Flight view/ECU card's own
    lookup)."""
    flight_id = params.get("flight_id")
    if flight_id:
        return {"annotations": ws.annotations_for_flight(ctx["workspace_dir"], flight_id)}
    return ws.load_annotations(ctx["workspace_dir"])


def op_save_annotation(params: dict, ctx: dict) -> Any:
    workspace_dir = ctx["workspace_dir"]
    saved = ws.save_annotation(
        workspace_dir, params["flight_id"], params["ref"], params["note"],
        annotation_id=params.get("id"),
    )
    ws.upsert_journal_entry(
        workspace_dir, kind="annotation", ref_id=saved["id"], what=saved["note"][:80],
        where={"flight_id": saved["flight_id"], "ref": saved["ref"]},
    )
    return saved


def op_delete_annotation(params: dict, ctx: dict) -> Any:
    workspace_dir = ctx["workspace_dir"]
    deleted = ws.delete_annotation(workspace_dir, params["id"])
    if deleted:
        ws.remove_journal_entry(workspace_dir, kind="annotation", ref_id=params["id"])
    return {"deleted": deleted}


def op_remove_missing_flight(params: dict, ctx: dict) -> Any:
    return {"removed": ws.remove_missing_flight(ctx["workspace_dir"], params["flight_id"])}


async def op_remove_flight(params: dict, ctx: dict) -> Any:
    """
    General remove (any status, not just Missing) — followed by the same
    scan_workspace a manual Rescan runs, so the workspace's flights/
    directory and the removed one's log_folders/fingerprint bookkeeping
    settle back into a consistent state in one round trip, and by a fleet
    rebuild since removal (unlike exclude/include) changes what's on disk,
    not just what's selected.
    """
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    removed = ws.remove_flight(workspace_dir, params["flight_id"])
    scan_result = await ws.scan_workspace_async(workspace_dir, ctx["registry_path"], sources=_sources(ctx)) if removed else None
    if removed:
        ws.rebuild_fleet(workspace_dir)
    return {"removed": removed, "scan_result": scan_result.to_dict() if scan_result else None}


async def op_remove_flights(params: dict, ctx: dict) -> Any:
    """Multi-select form of op_remove_flight — removes every requested
    flight first, then runs exactly one scan_workspace and one fleet
    rebuild for the whole batch rather than one pair per flight."""
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    removed_ids = ws.remove_flights(workspace_dir, params["flight_ids"])
    scan_result = await ws.scan_workspace_async(workspace_dir, ctx["registry_path"], sources=_sources(ctx)) if removed_ids else None
    if removed_ids:
        ws.rebuild_fleet(workspace_dir)
    return {"removed_flight_ids": removed_ids, "scan_result": scan_result.to_dict() if scan_result else None}


# ── workspace management (Spec 02 v0.5) ──────────────────────────────────

def op_list_workspaces(params: dict, ctx: dict) -> Any:
    return [e.to_dict() for e in ws.list_workspaces(ctx["registry_path"])]


def _activate_workspace(ctx: dict, workspace_id: str) -> None:
    ctx["active_workspace_id"] = workspace_id
    ctx["workspace_dir"] = ctx["workspaces_root"] / workspace_id
    (ctx["workspace_dir"] / "flights").mkdir(parents=True, exist_ok=True)

    app_settings = ws.load_app_settings(ctx["registry_path"])
    app_settings.last_active_workspace_id = workspace_id
    ws.save_app_settings(ctx["registry_path"], app_settings)

    registry = ws.load_registry(ctx["registry_path"])
    for e in registry.workspaces:
        if e.id == workspace_id:
            e.last_opened_at = _now_iso()
    ws.save_registry(ctx["registry_path"], registry)


def _record_backend(ctx: dict, manifest: "ws.WorkspaceManifest") -> "ws.WorkspaceManifest":
    """Spec 02 §6.1, Spec 04 §9.4: a workspace created in the browser host
    says it lives on OPFS — the same files, the value only says where."""
    if ctx.get("host") == "browser" and manifest.storage_backend != "opfs":
        manifest.storage_backend = "opfs"
        ws.save_manifest(ctx["workspaces_root"] / manifest.id, manifest)
    return manifest


def op_create_workspace(params: dict, ctx: dict) -> Any:
    try:
        manifest = ws.create_workspace(
            ctx["registry_path"], ctx["workspaces_root"],
            params["name"], params["engine_model"],
            primary_tail_number=params.get("tail_number"), aircraft_id=params.get("aircraft_id"),
        )
    except ValueError as e:
        raise RpcError("BAD_PARAMS", str(e))
    manifest = _record_backend(ctx, manifest)
    _activate_workspace(ctx, manifest.id)
    return manifest.to_dict()


def op_switch_workspace(params: dict, ctx: dict) -> Any:
    workspace_id = params["workspace_id"]
    registry = ws.load_registry(ctx["registry_path"])
    if not any(e.id == workspace_id for e in registry.workspaces):
        raise RpcError("NOT_FOUND", f"no workspace {workspace_id}")
    # Spec 17 §8: push the workspace being left, pull the one opened.
    if ctx.get("drive_pusher") is not None and ctx.get("active_workspace_id"):
        ctx["drive_pusher"].flush(ctx["workspace_dir"])
    _activate_workspace(ctx, workspace_id)
    _drive_pull_quietly(ctx, ctx["workspace_dir"])
    return op_get_active_workspace(params, ctx)


def op_delete_workspace(params: dict, ctx: dict) -> Any:
    """
    The confirmation itself ("type DELETE") is a UI-only gate — the RPC
    layer has no separate confirm step, matching every other destructive
    op here (remove_flights, etc.). By the time this call arrives, the
    decision has already been made client-side.
    """
    workspace_id = params["workspace_id"]
    registry = ws.load_registry(ctx["registry_path"])
    if not any(e.id == workspace_id for e in registry.workspaces):
        raise RpcError("NOT_FOUND", f"no workspace {workspace_id}")
    ws.delete_workspace(ctx["registry_path"], ctx["workspaces_root"], workspace_id)

    if ctx.get("active_workspace_id") == workspace_id:
        remaining = ws.load_registry(ctx["registry_path"]).workspaces
        if remaining:
            _activate_workspace(ctx, remaining[0].id)
        else:
            # The last workspace is gone: reopen the data root as at start-up,
            # so a configured location stays in use (Spec 02 §5.8.1).
            _open_data_root(ctx)

    return {"deleted": True, "workspace_id": workspace_id}


def op_get_active_workspace(params: dict, ctx: dict) -> Any:
    if not ctx.get("active_workspace_id"):
        return {"active": False, "workspace_dir": str(ctx["workspace_dir"])}
    manifest = ws.load_manifest(ctx["workspace_dir"])
    registry = ws.load_registry(ctx["registry_path"])
    entry = next((e for e in registry.workspaces if e.id == ctx["active_workspace_id"]), None)
    settings = ws.load_workspace_settings(ctx["workspace_dir"])
    return {
        "active": True,
        "manifest": manifest.to_dict(),
        "registry_entry": entry.to_dict() if entry else None,
        "settings": settings.to_dict(),
        "diagnostic": ws.engine_version_diagnostic(manifest),
    }


# ── Workspace export and import (Spec 02 v0.11 §7) ──────────────────────────

def _export_dir(ctx: dict) -> Path:
    import tempfile
    d = ctx.get("export_dir")
    if d is None:
        d = Path(tempfile.mkdtemp(prefix="eis-export-"))
        ctx["export_dir"] = d
    return d


async def op_export_workspace(params: dict, ctx: dict) -> Any:
    """§7.2: the whole active workspace. The file is written to a private
    temporary folder and handed to the transport's deliver_file (HTTP: a
    one-shot /download/<token>, so the browser saves it like any download)."""
    from . import workspace_export as wx
    _require_active(ctx)
    out = _export_dir(ctx) / uuid.uuid4().hex
    try:
        result = await wx.export_workspace_async(ctx["workspace_dir"], out, include_logs=bool(params.get("include_logs", True)),
                                     anonymise=bool(params.get("anonymise", False)), sources=_sources(ctx))
    except wx.ExportError as e:
        raise RpcError("EXPORT_FAILED", str(e))
    d = result.to_dict()
    d.pop("path")
    delivered = ctx["deliver_file"](result.path, result.path.name)
    return {**d, "download_url": delivered, "size": result.path.stat().st_size}


def op_preview_workspace_export(params: dict, ctx: dict) -> Any:
    """Before Export (Spec 02 v0.12): where the tail number or system ID
    appears in the sender's own text, which anonymising leaves as written."""
    from . import workspace_export as wx
    _require_active(ctx)
    return {"identity_mentions": wx.identity_mentions(ctx["workspace_dir"])}


def _export_contents(params: dict, ctx: dict):
    """An export chosen in the import flow: a path (a file, or an unzipped
    export folder) or an uploaded .eisworkspace."""
    from . import workspace_export as wx
    if params.get("upload_id"):
        # Spec 02 v0.14: the export zip (or .eisworkspace) the browser sent
        # to /upload, as is.
        up = ctx.get("uploads", {}).get(str(params["upload_id"]))
        if up is None:
            raise RpcError("NOT_FOUND", "That upload is gone; choose the file again.")
        return wx.read_export(up["path"], label=up["filename"])
    if params.get("path"):
        return wx.read_export(Path(str(params["path"])).expanduser())
    if isinstance(params.get("content"), (bytes, bytearray)):
        f = _export_dir(ctx) / f"upload-{uuid.uuid4().hex}{wx.EXPORT_SUFFIX}"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(bytes(params["content"]))
        return wx.read_export(f)
    raise RpcError("BAD_PARAMS", "choose an export file or an unzipped export folder")


def op_inspect_workspace_export(params: dict, ctx: dict) -> Any:
    """§7.4 step 1: the summary, and the engine check, before anything is created."""
    from . import workspace_export as wx
    try:
        return wx.summarize(_export_contents(params, ctx))
    except wx.ImportRefused as e:
        raise RpcError("IMPORT_REFUSED", str(e))


def op_import_workspace(params: dict, ctx: dict) -> Any:
    """§7.4 steps 2–3: a new workspace (never a merge), switched to; an
    export folder's logs/ is linked."""
    from . import workspace_export as wx
    try:
        contents = _export_contents(params, ctx)
        manifest = wx.import_workspace(ctx["registry_path"], ctx["workspaces_root"], contents, name=params.get("name"),
                                       aircraft_id=params.get("aircraft_id"))
    except wx.ImportRefused as e:
        raise RpcError("IMPORT_REFUSED", str(e))
    except ValueError as e:
        raise RpcError("BAD_PARAMS", str(e))
    manifest = _record_backend(ctx, manifest)
    _activate_workspace(ctx, manifest.id)
    return {"manifest": manifest.to_dict(), "logs_linked": bool(manifest.log_folders)}


async def op_match_import(params: dict, ctx: dict) -> Any:
    """§7.4 step 4: the folders against the sender's manifest, without analysing."""
    from . import workspace_export as wx
    _require_active(ctx)
    try:
        return await wx.match_import_async(ctx["workspace_dir"], _sources(ctx))
    except ValueError as e:
        raise RpcError("NOT_IMPORTED", str(e))


def op_get_import_info(params: dict, ctx: dict) -> Any:
    """For an imported workspace: the sender's provenance and its flight
    list (the empty state, §7.4 step 3). {imported: false} otherwise."""
    from . import workspace_export as wx
    if not ctx.get("active_workspace_id"):
        return {"imported": False}
    record = wx.load_import_record(ctx["workspace_dir"])
    if record is None:
        return {"imported": False}
    present = set(ws.list_flight_ids(ctx["workspace_dir"]))
    return {"imported": True, "provenance": record.get("provenance", {}),
            "flights": [{"flight_id": f["flight_id"], "date": f.get("date"), "airport_hint": f.get("airport_hint"),
                         "duration_min": f.get("duration_min"),
                         "sender_filename": next((x.get("filename") for x in f.get("sources", [])), None),
                         "found": f["flight_id"] in present}
                        for f in record.get("manifest", [])]}


def op_add_log_folder(params: dict, ctx: dict) -> Any:
    """Link a folder of logs. It must exist: a mistyped path used to be
    accepted silently (and shown reachable), so linking looked like it did
    nothing and later matched nothing. `~` is expanded; the folder is
    stored as given (not resolved: a symlinked logs folder stays as linked)."""
    _require_active(ctx)
    if not getattr(_sources(ctx), "add_folder_by_path", False):
        raise RpcError("UNSUPPORTED_IN_HOST", "This host can't open a folder by its path; choose the folder instead.")
    raw = str(params.get("path") or "").strip()
    if not raw:
        raise RpcError("BAD_PATH", "Enter the folder's path.")
    folder = Path(raw).expanduser()
    if not folder.is_absolute():
        raise RpcError("BAD_PATH", f"{raw} isn't a full path. Enter it from the top of the disk, e.g. /Users/you/logs.")
    if not folder.is_dir():
        raise RpcError("BAD_PATH", f"There's no folder at {folder}.")
    manifest = ws.add_log_folder(ctx["workspace_dir"], str(folder), ctx["registry_path"])
    return manifest.to_dict()


def _tree_size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.is_dir() else 0


def op_get_storage_usage(params: dict, ctx: dict) -> Any:
    """Spec 14 §5.2.1, Spec 04 v0.7 §9.4: the space the data root takes,
    measured by walking it (the browser's estimate() isn't trusted), in
    total and per workspace."""
    root = ctx["registry_path"].parent
    registry = ws.load_registry(ctx["registry_path"])
    workspaces = [{"id": e.id, "name": e.name, "bytes": _tree_size(ctx["workspaces_root"] / e.id)}
                  for e in registry.workspaces]
    total = _tree_size(root)
    return {"total_bytes": total, "workspaces": workspaces,
            "other_bytes": total - sum(w["bytes"] for w in workspaces), "workspace_count": len(workspaces)}


def op_register_log_folder(params: dict, ctx: dict) -> Any:
    """Link a folder the host can't see by path (Spec 02 §6.1, Spec 04
    §9.3): a display name and the stable `folder_id` the transport keys
    the folder's handle by. No reachability check — the next scan sets
    `reachable` from whether the folder's source could list it."""
    _require_active(ctx)
    name = str(params.get("name") or "").strip()
    folder_id = str(params.get("folder_id") or "").strip()
    if not name or not folder_id:
        raise RpcError("BAD_PARAMS", "expected the folder's name and folder_id")
    return ws.add_log_folder(ctx["workspace_dir"], name, ctx["registry_path"], folder_id=folder_id).to_dict()


async def op_scan_workspace(params: dict, ctx: dict) -> Any:
    """Finds new/missing/moved files AND re-analyzes any already-known
    flight whose stored analysis predates the running engine — one
    action covers both jobs (Spec 03 §5.1's Rescan), so the fleet only
    needs rebuilding here, once, when reanalysis actually changed a
    flight's metrics.

    Runs synchronously (unchanged contract — the caller still just gets
    the final ScanResult back) but publishes progress into
    through the transport's emit_progress as it goes, so a client that also polls
    op_get_scan_progress from a second request while this one is still
    in flight can show real "processing log X of N" instead of one
    opaque multi-minute spinner on a large initial sync.
    """
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]

    def on_progress(update: dict) -> None:
        _emit(ctx, "scan", {"active": True, **update})

    # Spec 03 v0.17 §5.1: Sync discovers first and asks before analysing.
    # analyze: false — discovery only (moved/missing/recovered bookkeeping,
    # nothing parsed or analysed; what's waiting comes back as pending_*).
    # source_keys / flight_ids — analyse just those new logs / stale
    # flights (a row's "Analyze this flight"). Omitted: everything, as before.
    analyze = params.get("analyze", True)
    new_keys = set() if not analyze else (set(params["source_keys"]) if params.get("source_keys") is not None else None)
    reanalyze_ids = set() if not analyze else (set(params["flight_ids"]) if params.get("flight_ids") is not None else None)

    # #8: ground runs skipped before they were kept as flights come back
    # once — folder logs through this scan, uploaded ones filed here.
    await _reopen_ground_runs(ctx)
    _emit(ctx, "scan", {"active": True, "phase": "starting"})
    try:
        result = await ws.scan_workspace_async(workspace_dir, ctx["registry_path"], on_progress=on_progress, sources=_sources(ctx),
                                   new_keys=new_keys, reanalyze_ids=reanalyze_ids)
    finally:
        _emit(ctx, "scan", {"active": False})
    if result.reanalyzed_flight_ids or result.new_flight_ids:
        ws.rebuild_fleet(workspace_dir)
    return result.to_dict()


async def _reopen_ground_runs(ctx: dict) -> list[str]:
    """ws.reopen_ground_runs_async, with an uploaded ground run filed as a
    re-upload of its session would be (op_import_files)."""
    if not ctx.get("active_workspace_id"):
        return []

    async def file_upload(content: bytes, filename: str) -> None:
        base, _ = split_session_name(filename)
        await op_import_files({"files": [{"content": content, "filename": base}]}, ctx)
        # The migration then checks what was actually filed.

    return await ws.reopen_ground_runs_async(ctx["workspace_dir"], _sources(ctx), file_upload)


def op_get_scan_progress(params: dict, ctx: dict) -> Any:
    return ctx.get("scan_progress", {"active": False})


async def op_reclassify_flights(params: dict, ctx: dict) -> Any:
    """
    One-time migration action for a workspace scanned before
    scan_workspace() gained ground-session/short-flight/corrupt-log
    filtering (workspace.reclassify_existing_flights's docstring has the
    full rationale) — not part of the regular Sync flow, a separate,
    explicitly-triggered op.
    """
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    reclassified = await ws.reclassify_existing_flights_async(workspace_dir, _sources(ctx))
    if reclassified:
        ws.rebuild_fleet(workspace_dir)
    return {"reclassified": reclassified}


# ── Data location (Spec 02 v0.10 §5.8.1, Spec 14 v0.12 §5.2) ─────────────────

def op_get_data_location(params: dict, ctx: dict) -> Any:
    loc = data_location.resolve()
    default = data_location.default_root()
    count = None
    if not loc.missing:
        try:
            count = data_location.workspace_count(loc.root)
        except (OSError, ValueError):
            count = None
    return {**loc.to_dict(), "workspace_count": count, "default_path": str(default),
            "env_var": data_location.ENV_VAR}


def _location_target(params: dict) -> Path:
    if params.get("default"):
        return data_location.default_root()
    return Path(str(params.get("path") or ""))


def op_assess_data_location(params: dict, ctx: dict) -> Any:
    """What choosing a folder would do, without doing it (§5.8.1 table)."""
    return data_location.assess(_location_target(params))


def op_change_data_location(params: dict, ctx: dict) -> Any:
    """Move the data root, or switch to one that already holds data, then
    reopen the app on it. Refused while a scan runs."""
    if _is_running(ctx, "scan"):
        raise RpcError("BUSY", "A sync is running. Change the data location when it has finished.")
    if _is_running(ctx, "data_location"):
        raise RpcError("BUSY", "The data location is already being changed.")

    def on_progress(update: dict) -> None:
        _emit(ctx, "data_location", {"active": True, **update})

    _emit(ctx, "data_location", {"active": True, "phase": "starting"})
    # Spec 17 v0.11: changes waiting for Drive go before the data moves, so
    # the copy carries nothing that only the old folder still owed Drive.
    drive_on_close(ctx)
    try:
        result = data_location.change(_location_target(params), on_progress=on_progress)
    except data_location.DataLocationError as e:
        raise RpcError(e.code, e.message)
    finally:
        _emit(ctx, "data_location", {"active": False})
    _open_data_root(ctx)
    result = {**result, "drive_synced": _drive_synced_count(ctx) if result.get("action") == "move" else 0}
    # …and the workspace now open pulls, as when the server starts (§8).
    if _drive_enabled(ctx) and sys.platform not in ("emscripten", "wasi"):
        threading.Thread(target=drive_on_open, args=(ctx,), daemon=True).start()
    return {**result, "location": op_get_data_location({}, ctx)}


def _drive_synced_count(ctx: dict) -> int:
    """How many workspaces in the data root sync with Drive (after a move,
    the old copy holds the same links)."""
    from .drive import sync as _ds
    try:
        return sum(1 for e in ws.load_registry(ctx["registry_path"]).workspaces
                   if _ds.is_linked(ctx["workspaces_root"] / e.id))
    except Exception:  # noqa: BLE001 — a count for a message, never a failure
        return 0


def op_get_data_location_progress(params: dict, ctx: dict) -> Any:
    return ctx.get("data_location_progress", {"active": False})


def op_retry_data_location(params: dict, ctx: dict) -> Any:
    """*Try again* on the missing-location notice."""
    _open_data_root(ctx)
    return op_get_data_location({}, ctx)


# Ops the app may call while the data location is missing or being moved.
_LOCATION_OPS = {"get_data_location", "assess_data_location", "change_data_location",
                 "get_data_location_progress", "retry_data_location",
                 # What the host can do is known whatever state the data is in.
                 "get_capabilities"}


def op_get_app_settings(params: dict, ctx: dict) -> Any:
    return ws.load_app_settings(ctx["registry_path"]).to_dict()


def op_save_app_settings(params: dict, ctx: dict) -> Any:
    # Keys the caller leaves out keep their stored value (a page that
    # predates a setting — e.g. the theme — must not reset it).
    stored = ws.load_app_settings(ctx["registry_path"]).to_dict()
    settings = ws.AppSettings.from_dict({**stored, **params["settings"]})
    ws.save_app_settings(ctx["registry_path"], settings)
    return settings.to_dict()


def op_get_chart_presets(params: dict, ctx: dict) -> Any:
    """Shipped + user chart presets (Spec 07 §6.1/§12), each run through
    validate_chart_preset — an invalid preset is skipped with a
    PRESET_INVALID diagnostic rather than breaking the whole list."""
    shipped = json.loads(_CHART_PRESETS_PATH.read_text())["presets"]
    user = ws.load_app_settings(ctx["registry_path"]).chart_presets

    presets: list[dict] = []
    diagnostics: list[dict] = []
    seen_ids: set[str] = set()
    for preset in [*shipped, *user]:
        issues = validate_chart_preset(preset, existing_ids=frozenset(seen_ids))
        if issues:
            diagnostics.extend(issues)
            continue
        seen_ids.add(preset["id"])
        presets.append(preset)

    return {"presets": presets, "diagnostics": diagnostics, "max_chart_slots": MAX_CHART_SLOTS}


def op_save_user_preset(params: dict, ctx: dict) -> Any:
    """"Save as preset…" (Spec 07 §6.5) for creation — the id gets a
    user. prefix here so it can never collide with a shipped id (§6.2) —
    or an edit-in-place when params["id"] names an existing user preset
    (§6.6's rename; also how "duplicate a shipped preset" works, since
    that's just a creation call seeded with the shipped preset's
    channels). Rejects (doesn't just diagnostic-skip) an invalid preset,
    since this is the save path validate_chart_preset exists to gate."""
    label = params["label"]
    channels = params["channels"]
    settings = ws.load_app_settings(ctx["registry_path"])

    edit_id = params.get("id")
    existing = next(
        (p for p in settings.chart_presets if isinstance(p, dict) and p.get("id") == edit_id), None
    ) if edit_id else None
    preset_id = existing["id"] if existing else f"user.{uuid.uuid4().hex[:12]}"
    preset = {"id": preset_id, "label": label, "description": params.get("description", ""), "channels": channels}

    # Excludes the preset's own id — editing it in place must not trip
    # the duplicate-id check against itself.
    existing_ids = frozenset(
        p["id"] for p in settings.chart_presets
        if isinstance(p, dict) and p.get("id") and p["id"] != preset_id
    )
    issues = validate_chart_preset(preset, existing_ids=existing_ids)
    if issues:
        raise RpcError("BAD_PARAMS", "; ".join(d["message"] for d in issues))

    if existing:
        settings.chart_presets = [preset if p is existing else p for p in settings.chart_presets]
    else:
        settings.chart_presets = [*settings.chart_presets, preset]
    ws.save_app_settings(ctx["registry_path"], settings)
    return preset


def op_delete_user_preset(params: dict, ctx: dict) -> Any:
    """Spec 07 §6.6. Deleting a preset that happens to be someone's
    flight_chart.last_preset_id is fine — the Flight view's own
    last-preset resolution already falls back to "overview" whenever
    the stored id no longer names a real preset."""
    preset_id = params["id"]
    settings = ws.load_app_settings(ctx["registry_path"])
    before = len(settings.chart_presets)
    settings.chart_presets = [p for p in settings.chart_presets if not (isinstance(p, dict) and p.get("id") == preset_id)]
    deleted = len(settings.chart_presets) != before
    if deleted:
        ws.save_app_settings(ctx["registry_path"], settings)
    return {"deleted": deleted}


def op_reorder_user_presets(params: dict, ctx: dict) -> Any:
    """Spec 07 §6.6. `order` must be exactly the current user preset ids,
    just permuted — this isn't where an add/remove/rename also happens."""
    order = params["order"]
    settings = ws.load_app_settings(ctx["registry_path"])
    by_id = {p["id"]: p for p in settings.chart_presets if isinstance(p, dict) and p.get("id")}
    if set(order) != set(by_id.keys()):
        raise RpcError("BAD_PARAMS", "order must contain exactly the current user preset ids, permuted")
    settings.chart_presets = [by_id[pid] for pid in order]
    ws.save_app_settings(ctx["registry_path"], settings)
    return {"presets": settings.chart_presets}


def op_get_topic_help(params: dict, ctx: dict) -> Any:
    """Spec 01 §8.8. Fetched once per engine profile and rule set and
    cached client-side (Spec 03 §5.2) — not a per-flight call."""
    engine_cfg, engine_name = _current_engine(ctx)
    rules = _resolve_rules(ctx) if ctx.get("active_workspace_id") else _default_rules()
    results, diagnostics = get_topic_help(
        params.get("topic_ids"), engine_name, engine_cfg, rules, params.get("baseline_config"),
    )
    return {"topics": [r.to_dict() for r in results], "diagnostics": diagnostics}


def op_get_aircraft_summary(params: dict, ctx: dict) -> Any:
    """
    Spec 02 v0.8 §5.6/§6.6: the distinct aircraft_ident values across
    admitted flights (Tier 2 — baseline membership, the scope that
    actually gets blended), grouped by the pilot's aircraft_aliases.
    `idents` is the canonical (post-alias) list the notice counts;
    `raw_idents` is pre-alias, for the "ungroup" UI to show what each
    group actually contains.
    """
    _require_active(ctx)
    settings = ws.load_workspace_settings(ctx["workspace_dir"])
    selection = ws.load_selection(ctx["workspace_dir"])
    excluded_ids = {e["flight_id"] for e in selection.excluded}
    all_fas = _load_workspace_flights(ctx["workspace_dir"])
    included = [fa for fa in all_fas if fa.flight_id not in excluded_ids]

    raw_idents = sorted({
        fa.header.get("aircraft", {}).get("ident")
        for fa in included
        if fa.header.get("aircraft", {}).get("ident")
    })
    alias_of: dict[str, str] = {}
    for group in settings.aircraft_aliases:
        canonical = group[0]
        for ident in group:
            alias_of[ident] = canonical
    canonical_idents = sorted({alias_of.get(i, i) for i in raw_idents})

    return {
        "idents": canonical_idents,
        "raw_idents": raw_idents,
        "aliases": settings.aircraft_aliases,
    }


def op_get_workspace_settings(params: dict, ctx: dict) -> Any:
    return ws.load_workspace_settings(ctx["workspace_dir"]).to_dict()


def op_get_journal(params: dict, ctx: dict) -> Any:
    """Spec 14 v0.10 §6: the register of decisions in force, each with its
    live counted effect (recomputed now, from the current analyses, by the
    same code the decision's own preview uses), its current values, and
    any change notice. Reconciles the register with the stores first."""
    _require_active(ctx)
    workspace_dir = ctx["workspace_dir"]
    rules = _resolve_rules(ctx)
    ws.reconcile_journal(workspace_dir, active_rules=rules, shipped_rules=_default_rules())
    findings = _refresh_study_findings(workspace_dir)
    live = _JournalEffects(ctx, rules)
    engine_cfg, _ = _current_engine(ctx)
    labels = {k: lim.get("label") for k, lim in _target_limits(engine_cfg).items()}
    notes = {a["id"]: a.get("note") or "" for a in ws.load_annotations(workspace_dir)["annotations"]}
    entries = []
    for e in ws.load_journal(workspace_dir)["entries"]:
        e = _journal_display(workspace_dir, e, labels)
        e = {**e, **live.describe(e)}
        e.update(_journal_title(e, notes, findings))
        entries.append(e)
    entries.sort(key=lambda e: e["updated_at"], reverse=True)
    sections = _journal_sections(entries)
    for e in entries:                        # the flight sets served the sections' totals
        if e.get("effect"):
            e["effect"].pop("flight_ids", None)
    return {"entries": entries, "sections": sections}


# Spec 14 v0.20 §6.4: the sections, in order of consequence. Research
# findings sit after the pinned reference (§6.4 doesn't place them; v0.21
# as built). A section shows only with entries.
_JOURNAL_SECTIONS = (
    ("filters", "Limit filters", ("limit_filter",), True),
    ("exclusions", "Excluded flights", ("exclusion",), True),
    ("settings", "Changed settings and rule edits", ("changed_setting", "rule_edit"), True),
    ("topics", "Disabled topics", ("disabled_topic",), True),
    ("pins", "Pinned reference", ("reference_pin",), True),
    ("findings", "Research findings", ("study_finding",), True),
    ("annotations", "Annotations", ("annotation",), False),
    ("acknowledged", "Acknowledged insights", ("acknowledged_insight",), False),
)


def _journal_sections(entries: list) -> list:
    """Each section's count and total effect in one phrase (§6.4 item 2),
    flights counted once across its entries."""
    out = []
    for key, label, kinds, open_ in _JOURNAL_SECTIONS:
        mine = [e for e in entries if e["kind"] in kinds]
        if not mine:
            continue
        n = len(mine)
        effects = [e.get("effect") or {} for e in mine]
        flights = set().union(*(set(x.get("flight_ids") or ()) for x in effects))
        f = len(flights)
        total_n = sum(int(x.get("n") or 0) for x in effects)
        if key == "filters":
            total = f"{_plural(n, 'filter')} · " + (f"hiding {_plural(total_n, 'event')} on {_plural(f, 'flight')}" if total_n else "hiding nothing")
        elif key == "exclusions":
            total = f"{_plural(n, 'flight')} · " + (f"changing the verdict on {_plural(f, 'other flight')}" if f else "changing no other flight's verdict")
        elif key == "settings":
            total = f"{n} changed · " + (f"changing insights on {_plural(f, 'flight')}" if f else "changing nothing on your flights")
        elif key == "topics":
            total = f"{_plural(n, 'topic')} off · " + (f"removing {_plural(total_n, 'insight')} on {_plural(f, 'flight')}" if total_n else "removing nothing")
        elif key == "pins":
            total = f"{_plural(n, 'metric')} pinned"
        elif key == "findings":
            total = _plural(n, "finding")
        elif key == "annotations":
            total = _plural(n, "note")
        else:
            total = _plural(n, "insight")
        out.append({"key": key, "label": label, "kinds": list(kinds), "count": n, "total": total,
                    "flights": f, "open": open_, "entry_ids": [e["id"] for e in mine]})
    if len(out) == 1:
        out[0]["open"] = True                # a Journal of one kind shows it open
    return out


def _journal_title(e: dict, notes: dict, findings: dict) -> dict:
    """§6.4: the entry's title without its kind (the section and glyph say
    the kind), computed here so the page parses nothing."""
    kind, what = e["kind"], e.get("what") or ""
    if kind == "limit_filter":
        return {"title": what.removeprefix("Filter: ")}
    if kind in ("rule_edit", "disabled_topic"):
        return {"title": _topic_title(e["ref_id"])}
    if kind == "changed_setting":
        return {"title": what.removeprefix("Setting: ")}
    if kind == "reference_pin":
        return {"title": str(e["ref_id"]).replace("_", " ").capitalize()}
    if kind == "annotation":
        note = notes.get(e["ref_id"]) or what
        return {"title": next((ln.strip() for ln in note.splitlines() if ln.strip()), note)}
    if kind == "study_finding":
        f = findings.get(e["id"]) or {}
        return {"title": f.get("title") or (e.get("where") or {}).get("study_name") or "Research finding",
                "finding": what, "summary": f.get("summary")}
    return {"title": what}


_TOPIC_TITLES: Optional[dict] = None


def _topic_title(topic_id: str) -> str:
    global _TOPIC_TITLES
    if _TOPIC_TITLES is None:
        try:
            from . import help as _help
            _TOPIC_TITLES = {k: v.title for k, v in _help.load_help_entries().items()}
        except Exception:
            _TOPIC_TITLES = {}
    return _TOPIC_TITLES.get(topic_id) or topic_id


def _refresh_study_findings(workspace_dir: Path) -> dict:
    """Spec 14 v0.20 §6.1: a research finding's line is read again from its
    notebook — the finding, else the note, else the summary's first
    sentence — so entries written before v0.20 (the whole summary as the
    title) read as the new ones do. Not dated: the decision didn't change.
    Returns {entry id: {title, summary}}."""
    entries = [e for e in ws.load_journal(workspace_dir)["entries"] if e["kind"] == "study_finding"]
    if not entries:
        return {}
    from .investigations import ipynb as NBX
    out = {}
    for e in entries:
        sid = str(e.get("ref_id") or "").split(":", 1)[0]
        try:
            m = NBX.meta(NBX.load(workspace_dir, sid))
        except Exception:
            continue                          # the notebook is gone: the entry keeps its words
        title = m.get("name") or sid
        ws.rewrite_journal_entry(workspace_dir, e["id"], what=NBX.journal_line(m, e.get("note")),
                                 where={**(e.get("where") or {}), "study_id": sid, "study_name": title})
        out[e["id"]] = {"title": title, "summary": m.get("summary")}
    return out


def op_confirm_journal_notice(params: dict, ctx: dict) -> Any:
    """Keep a decision whose change notice says it no longer does anything
    (Spec 14 §6.2); the notice clears until the decision is edited."""
    entry = ws.confirm_journal_notice(ctx["workspace_dir"], params["entry_id"], params["notice"])
    if entry is None:
        raise RpcError("NOT_FOUND", f"no journal entry {params['entry_id']}")
    return entry


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


class _JournalEffects:
    """Live counted effects for Journal entries (Spec 14 v0.10 §6.1), each
    from the computation the decision's own preview already uses:
    filters — filters.preview_limit_filter; exclusions — the reference-
    membership preview (_other_flights_whose_verdict_changes); rule edits
    and disabled topics — the what-if evaluation (evaluate_insights with
    the candidate rules, compared per topic). Evaluations are cached for
    the one request."""

    def __init__(self, ctx: dict, rules: dict):
        self.ctx = ctx
        self.workspace_dir = ctx["workspace_dir"]
        self.rules = rules
        self._flights = None
        self._fleet = None
        self._filters = None
        self._current: dict = {}
        self._health = None

    @property
    def flights(self):
        if self._flights is None:
            self._flights = _load_workspace_flights(self.workspace_dir)
        return self._flights

    @property
    def fleet(self):
        if self._fleet is None:
            self._fleet = _get_or_build_fleet(self.workspace_dir)
        return self._fleet

    @property
    def filters(self):
        if self._filters is None:
            self._filters = _workspace_filters(self.ctx)
        return self._filters

    def _topic_insights(self, fa, rules: dict, topic_id: str, cache: bool) -> list:
        if cache and fa.flight_id in self._current:
            iset = self._current[fa.flight_id]
        else:
            iset = evaluate_insights(fa, self.fleet, rules, filters=self.filters).to_dict()
            if cache:
                self._current[fa.flight_id] = iset
        t = next((t for t in iset["topics"] if t["topic_id"] == topic_id), None)
        return sorted((i["rule_id"], i["severity"]) for i in (t["insights"] if t else []))

    def _health_by_id(self) -> dict:
        if self._health is None:
            engine_cfg, _ = _current_engine(self.ctx)
            self._health = {h["filter_id"]: h for h in
                            _filters.evaluate_filter_health(self.flights, self.fleet, self.filters, engine_cfg)}
        return self._health

    def describe(self, e: dict) -> dict:
        try:
            effect, current, notices = getattr(self, f"_{e['kind']}", self._none)(e)
        except Exception as exc:  # a broken store must not take the page down
            effect, current, notices = {"text": f"couldn't compute the effect ({exc})", "zero": False}, None, []
        if effect and effect["zero"] and "no_effect" not in (e.get("confirmed") or {}):
            notices = notices + [{"kind": "no_effect", "text": _NO_EFFECT_NOTICE.get(e["kind"], "This decision currently has no effect.")}]
        return {"effect": effect, "current": current, "notices": notices}

    def _none(self, e):
        return None, None, []

    def _limit_filter(self, e):
        f = next((f for f in self.filters if f["id"] == e["ref_id"]), None)
        if f is None:
            return None, None, []
        others = [x for x in self.filters if x["id"] != f["id"]]
        p = _filters.preview_limit_filter(self.flights, self.fleet, self.rules, others, f)
        n, m = p["events_hidden"], p["flights_affected"]
        ids = [x["flight_id"] for x in p["flights"] if x["newly_suppressed"] or x["topic_insights_removed"]]
        effect = ({"text": f"suppressing {_plural(n, 'event')} on {_plural(m, 'flight')}", "zero": False,
                   "short": f"{_plural(n, 'event')} · {_plural(m, 'flight')}"} if n
                  else {"text": "currently suppresses nothing", "zero": True, "short": "hides nothing"})
        effect.update(n=n, unit="event", flights=m, flight_ids=ids)
        engine_cfg, _ = _current_engine(self.ctx)
        lim = _target_limits(engine_cfg).get(_filters.target_key(f))
        current = _filters.band_text(f, lim) if lim else None
        h = self._health_by_id().get(f["id"])
        notices = ([{"kind": h["status"], "text": (h.get("reasons") or [""])[0]}]
                   if h and h["status"] in ("breached", "drifting") else [])
        return effect, current, notices

    def _disabled_topic(self, e):
        topic_id = e["ref_id"]
        on = {**self.rules, "rules": {**self.rules["rules"], topic_id: {**self.rules["rules"][topic_id], "enabled": True}}}
        counts = [len(self._topic_insights(fa, on, topic_id, cache=False)) for fa in self.flights]
        n, m = sum(counts), sum(1 for c in counts if c)
        effect = ({"text": f"removing {_plural(n, 'insight')} on {_plural(m, 'flight')}", "zero": False,
                   "short": f"{_plural(n, 'insight')} · {_plural(m, 'flight')}"} if n
                  else {"text": "currently removes nothing", "zero": True, "short": "removes nothing"})
        effect.update(n=n, unit="insight", flights=m,
                      flight_ids=[fa.flight_id for fa, c in zip(self.flights, counts) if c])
        return effect, "off (shipped: on)", []

    def _rule_edit(self, e):
        topic_id = e["ref_id"]
        current = self.rules["rules"].get(topic_id, {})
        shipped = _default_rules()["rules"].get(topic_id, {})
        if not current.get("enabled", True):
            return ({"text": "topic is off — see its disabled entry", "zero": False, "short": "topic off"},
                    _rule_diff_text(current, shipped), [])
        cand = {**self.rules, "rules": {**self.rules["rules"], topic_id: {**shipped, "enabled": True}}}
        added = removed = fa_add = fa_rem = 0
        ids: list = []
        for fa in self.flights:
            now = self._topic_insights(fa, self.rules, topic_id, cache=True)
            base = self._topic_insights(fa, cand, topic_id, cache=False)
            a = len([x for x in now if x not in base])
            r = len([x for x in base if x not in now])
            added, removed = added + a, removed + r
            fa_add, fa_rem = fa_add + bool(a), fa_rem + bool(r)
            if a or r:
                ids.append(fa.flight_id)
        parts = []
        if added:
            parts.append(f"adds {_plural(added, 'insight')} on {_plural(fa_add, 'flight')}")
        if removed:
            parts.append(f"removes {_plural(removed, 'insight')} on {_plural(fa_rem, 'flight')}")
        effect = ({"text": "; ".join(parts) + " compared with shipped", "zero": False} if parts
                  else {"text": "currently changes nothing compared with shipped", "zero": True})
        effect.update(_insight_delta(added, removed, ids))
        return effect, _rule_diff_text(current, shipped), []

    def _exclusion(self, e):
        fid = e["ref_id"]
        excluded = ws.load_selection(self.workspace_dir).excluded
        without = [x for x in excluded if x["flight_id"] != fid]
        proposed = ws.fleet_for_exclusions(self.workspace_dir, without)
        changed = _other_flights_whose_verdict_changes(self.workspace_dir, fid, self.fleet, proposed, self.rules, self.filters)
        n = len(changed)
        effect = ({"text": f"changes {_plural(n, 'verdict')} on other flights", "zero": False,
                   "short": f"changes {_plural(n, 'verdict')}"} if n
                  else {"text": "currently changes no other flight's verdict", "zero": True, "short": "changes no verdict"})
        effect.update(n=n, unit="verdict", flights=n, flight_ids=list(changed))
        return effect, None, []

    def _all_insights(self, fa, fleet, cache: bool) -> list:
        """Every insight on the flight, as (topic, rule, severity)."""
        if cache and fa.flight_id in self._current:
            iset = self._current[fa.flight_id]
        else:
            iset = evaluate_insights(fa, fleet, self.rules, filters=self.filters).to_dict()
            if cache:
                self._current[fa.flight_id] = iset
        return sorted((t["topic_id"], i["rule_id"], i["severity"]) for t in iset["topics"] for i in t["insights"])

    def _changed_setting(self, e):
        """Spec 14 v0.13: the setting against shipped — the fleet rebuilt
        with only this setting back at shipped, every flight's insights
        compared, and the Trends change summary compared."""
        if str(e["ref_id"]).startswith("channel_assignment:"):
            return self._channel_assignment(e)
        selection = ws.load_selection(self.workspace_dir)
        d = next((d for d in ws.setting_decisions(selection.baseline_config) if d["ref_id"] == e["ref_id"]), None)
        if d is None:
            return None, None, []
        shipped_cfg = ws.baseline_config_with_setting_reset(selection.baseline_config, e["ref_id"])
        shipped_fleet = ws.fleet_for_exclusions(self.workspace_dir, selection.excluded, baseline_config=shipped_cfg)
        added = removed = fa_add = fa_rem = 0
        ids: list = []
        for fa in self.flights:
            now = self._all_insights(fa, self.fleet, cache=True)
            base = self._all_insights(fa, shipped_fleet, cache=False)
            a = len([x for x in now if x not in base])
            r = len([x for x in base if x not in now])
            added, removed = added + a, removed + r
            fa_add, fa_rem = fa_add + bool(a), fa_rem + bool(r)
            if a or r:
                ids.append(fa.flight_id)
        listed = {c["metric_id"] for c in self.fleet.change_summary}
        listed_shipped = {c["metric_id"] for c in shipped_fleet.change_summary}
        trends = len(listed ^ listed_shipped)
        parts = []
        if added:
            parts.append(f"adds {_plural(added, 'insight')} on {_plural(fa_add, 'flight')}")
        if removed:
            parts.append(f"removes {_plural(removed, 'insight')} on {_plural(fa_rem, 'flight')}")
        if trends:
            parts.append(f"changes {_plural(trends, 'metric')} in the Trends change list")
        effect = ({"text": "; ".join(parts) + " compared with shipped", "zero": False} if parts
                  else {"text": "currently changes nothing compared with shipped", "zero": True})
        effect.update(_insight_delta(added, removed, ids, trends))
        return effect, _setting_text(d), []

    def _channel_assignment(self, e):
        """The flights whose logs carry the raw channel now show it under
        its assigned name; those analysed before the assignment wait for
        re-analysis (Spec 14 v0.14 §5.3)."""
        raw = e["ref_id"].split(":", 1)[1]
        value = ws.load_workspace_settings(self.workspace_dir).channel_assignments.get(raw)
        target = assignment_target(value)
        if target is None:
            return None, None, []
        carrying = [fa for fa in self.flights if raw in (fa.available_channels or [])]
        pending = [fa for fa in carrying if (fa.provenance.get("channel_assignments") or {}).get(raw) != value]
        n = len(carrying)
        applied = n - len(pending)
        named = f"names {_gp_channel_label(raw)} {_channel_name(target)}"
        if applied == 0 and pending:
            text = f"{named} on {_plural(n, 'flight')} once re-analysed"
        else:
            text = (f"{named} on {_plural(applied, 'flight')}"
                    + (f"; {_plural(len(pending), 'more flight')} waiting for re-analysis" if pending else ""))
        effect = {"text": text, "zero": n == 0, "short": f"{_plural(n, 'flight')}" + (f" · {len(pending)} waiting" if pending else ""),
                  "n": n, "unit": "flight", "flights": n, "flight_ids": [fa.flight_id for fa in carrying]}
        return effect, f"{_assignment_text(value)} (shipped: not assigned)", []

    def _reference_pin(self, e):
        pinned = (ws.load_selection(self.workspace_dir).baseline_config or {}).get("pinned_references") or {}
        ref = pinned.get(e["ref_id"])
        if ref is None:
            return None, None, []
        n = len(ref.get("flight_ids", []))
        when = (ref.get("set_at") or "")[:10]
        return ({"text": f"reference of {_plural(n, 'flight')}" + (f", pinned {when}" if when else ""), "zero": False,
                 "short": f"{_plural(n, 'flight')}" + (f" · pinned {when}" if when else ""), "n": n, "unit": "flight"},
                ref.get("label"), [])


def _insight_delta(added: int, removed: int, ids: list, trends: int = 0) -> dict:
    """A rule edit's or setting's effect as one short phrase (§6.4):
    '+2 −3 insights · 4 flights'."""
    parts = []
    if added or removed:
        signed = " ".join(x for x in ((f"+{added}" if added else ""), (f"−{removed}" if removed else "")) if x)
        parts.append(f"{signed} insight{'' if added + removed == 1 else 's'} · {_plural(len(ids), 'flight')}")
    if trends:
        parts.append(f"{_plural(trends, 'Trends metric')}")
    return {"short": " · ".join(parts) or "no change", "n": added + removed, "unit": "insight",
            "flights": len(ids), "flight_ids": ids}


_NO_EFFECT_NOTICE = {
    "limit_filter": "This filter currently hides nothing.",
    "exclusion": "This exclusion no longer changes any other flight's verdict.",
    "rule_edit": "This rule edit currently changes nothing compared with shipped.",
    "disabled_topic": "This topic would raise nothing even if it were on.",
    "changed_setting": "This setting currently changes nothing compared with shipped.",
}


def _rule_diff_text(current: dict, shipped: dict) -> Optional[str]:
    """The rule now against the shipped default, field by field:
    "trend.r2_min 0.3 (shipped 0.5)"."""
    parts = []
    current, shipped = ws.strip_rule_comments(current), ws.strip_rule_comments(shipped)
    ct, st = current.get("triggers") or [], shipped.get("triggers") or []
    if len(ct) != len(st):
        parts.append(f"{len(ct)} trigger(s) (shipped {len(st)})")
    for c, b in zip(ct, st):
        for k in sorted(set(c) | set(b)):
            if k != "type" and c.get(k) != b.get(k):
                parts.append(f"{c.get('type')}.{k} {c.get(k)} (shipped {b.get(k)})")
    for k in sorted(set(current) | set(shipped)):
        if k not in ("triggers", "enabled") and not k.startswith("_") and current.get(k) != shipped.get(k):
            parts.append(f"{k} {current.get(k)} (shipped {shipped.get(k)})")
    return ", ".join(parts) or None


def _journal_display(workspace_dir: Path, entry: dict, limit_labels: Optional[dict] = None) -> dict:
    """Titles computed on read, so entries written by older code read the
    same as new ones: an exclusion by its log's current file name (not the
    flight id, and not a name stored when the entry was made — after an
    import or a rename that is another machine's or an old name), a filter
    by its limit's label (not the limit id). A flight not in the workspace
    (a dormant decision) keeps its stored label."""
    if entry.get("kind") == "exclusion":
        name = _source_filename(workspace_dir, entry["ref_id"])
        if name:
            return {**entry, "what": name}
    if entry.get("kind") == "limit_filter" and limit_labels is not None:
        # Entries written before Spec 09 v0.18 say where with a bare limit_id.
        target = _filters.migrate_filter(dict(entry.get("where") or {})).get("target")
        if target:
            label = limit_labels.get(_filters.target_key({"target": target}))
            return {**entry, "what": f"Filter: {_filters.target_label(target, label)}", "where": {"target": target}}
    return entry


def op_save_workspace_settings(params: dict, ctx: dict) -> Any:
    settings = ws.WorkspaceSettings.from_dict(params["settings"])
    ws.save_workspace_settings(ctx["workspace_dir"], settings)
    return settings.to_dict()


# ── Research (Spec 06 §11) ────────────────────────────────────────────────
# Every Research action is one operation (goal 6): the page, the CLI and a
# future agent call the same ones. Slices are built over the workspace's
# LogSources as a resumable coroutine (Spec 04 D11) with progress on the
# "research" stream; nothing is computed only in the page.

def _research_call(fn):
    """Map the research package's errors onto the envelope."""
    from .research.rules import RuleError

    async def wrapped(params: dict, ctx: dict) -> Any:
        try:
            out = fn(params, ctx)
            if inspect.iscoroutine(out):
                out = await out
            return out
        except RuleError as e:
            raise RpcError("BAD_PARAMS", str(e))
    wrapped.__name__ = fn.__name__
    wrapped.__doc__ = fn.__doc__
    return wrapped


def _research_rules(ctx: dict, rules: Optional[list]) -> list[dict]:
    """Slice rules as given, a preset named by its id standing for the
    preset's rule (e.g. "full_power")."""
    from .research import presets as rp
    from .research.rules import RuleError
    engine_cfg, engine_name = _current_engine(ctx)
    out = []
    for r in rules or []:
        if isinstance(r, str):
            if r.startswith("phase:"):
                from .research.rules import phase_rule
                out.append(phase_rule(r.split(":", 1)[1]))
                continue
            p = rp.preset(r, engine_name, engine_cfg)
            if p is None:
                raise RuleError(f"no preset {r!r} for {engine_name}")
            out.append(p)
        else:
            out.append(r)
    return out


def _research_progress(ctx: dict):
    def on_progress(update: dict) -> None:
        _emit(ctx, "research", {"active": True, **update})
    return on_progress


async def _build(ctx: dict, params: dict, *, cache=None, keep_samples: bool = False, only_slices=None):
    from .research.slices import build_slice_set
    _emit(ctx, "research", {"active": True, "phase": "starting"})
    try:
        return await build_slice_set(
            ctx["workspace_dir"], _sources(ctx), selection=params.get("selection"),
            rules=_research_rules(ctx, params.get("slice_rules")), hand_slices=params.get("hand_slices"),
            channels=params.get("channels"), reference=params.get("reference") or "rpm",
            windows=params.get("windows"), prominence_min=float(params.get("prominence_min", 0.2)),
            assignments=_assignments(ctx), cache=cache, keep_samples=keep_samples,
            on_progress=_research_progress(ctx), only_slices=only_slices)
    finally:
        _emit(ctx, "research", {"active": False})


def op_list_slice_presets(params: dict, ctx: dict) -> Any:
    """§5.2/§5.3: the shipped slice rules for an engine profile (default:
    the active workspace's), and the phase rules."""
    from .research import presets as rp
    if params.get("engine"):
        name = _resolve_engine_name(params["engine"])
        cfg = load_engine_config(name)
    else:
        cfg, name = _current_engine(ctx)
    return rp.list_presets(name, cfg)


async def op_build_slices(params: dict, ctx: dict) -> Any:
    """§5.5: the slices a selection, slice rules and hand slices make, with
    each slice's context and §6 descriptors and the resolved §7.0 windows."""
    _require_active(ctx)
    ss = await _build(ctx, params, cache=None)
    out = ss.to_dict()
    out["selection"] = params.get("selection") or {"mode": "all"}
    return out


def _anchor_index(s, anchor: str, samples: dict) -> int:
    """D6 anchors, as seconds into the slice: the rule's crossing (default;
    a hand slice's start), slice start, slice end, a channel's peak, or a
    phase boundary ("phase:CLIMB")."""
    if anchor in (None, "", "crossing"):
        return s.anchor_s - s.start_s
    if anchor == "start":
        return 0
    if anchor == "end":
        return s.end_s - s.start_s
    if anchor.startswith("peak:"):
        y = samples.get(anchor.split(":", 1)[1])
        if y is None or not np.isfinite(y).any():
            return 0
        return int(np.nanargmax(y))
    if anchor.startswith("phase:"):
        # The first phase boundary into the named phase inside the slice.
        return 0
    from .research.rules import RuleError
    raise RuleError(f"unknown anchor {anchor!r}; one of crossing, start, end, peak:<channel>, phase:<PHASE>")


async def op_get_slice_samples(params: dict, ctx: dict) -> Any:
    """§11: aligned samples of chosen slices for the views — x in seconds
    from the anchor (D6), plus each hand slice's stored offset."""
    _require_active(ctx)
    channels = params.get("channels") or ["rpm"]
    ids = set(params.get("slice_ids") or [])
    build = {**params, "channels": channels}
    if ids:
        # Session B: the view asks for a few slices at a time; read only
        # their flights (a slice id starts with its flight_id, §3.2) rather
        # than the whole selection — the aligned view would otherwise pay a
        # full workspace pass on every anchor or channel change.
        flights = sorted({i.split(":", 1)[0] for i in ids})
        sel = dict(params.get("selection") or {"mode": "all"})
        if sel.get("mode") == "flights":
            flights = [f for f in flights if f in set(sel.get("flights") or [])]
        build["selection"] = {"mode": "flights", "flights": flights, "split": sel.get("split")}
    ss = await _build(ctx, build, keep_samples=True, only_slices=ids or None)
    anchor = params.get("anchor") or "crossing"
    out = []
    for s in ss.slices:
        samples = s.samples or {}
        a = _anchor_index(s, anchor, samples)
        if anchor.startswith("phase:"):
            want = anchor.split(":", 1)[1].upper()
            fa = ws.load_flight_analysis(ctx["workspace_dir"], s.flight)
            starts = [int(p["start_s"]) for p in (fa.phases if fa else []) if p["phase"] == want
                      and s.start_s <= p["start_s"] < s.end_s]
            a = (starts[0] - s.start_s) if starts else 0
        n = s.end_s - s.start_s
        x = [round(float(i - a + s.offset_s), 1) for i in range(n)]
        out.append({"slice_id": s.slice_id, "flight": s.flight, "label": s.label, "context": s.context,
                    "anchor_offset_s": a, "t": x,
                    "channels": {ch: [None if not np.isfinite(v) else round(float(v), 2) for v in samples.get(ch, [])]
                                 for ch in channels if ch in samples}})
    return {"anchor": anchor, "channels": channels, "slices": out}


async def op_run_test(params: dict, ctx: dict) -> Any:
    """§11: one test (§7.1–7.4) on a slice set, returning the §8 result.
    The set is given as selection + slice_rules + hand_slices."""
    _require_active(ctx)
    test_id = params.get("test_id")
    merged = {k: v for k, v in params.items() if v is not None}
    engine_cfg, _ = _current_engine(ctx)
    from .research.api import run_question
    _emit(ctx, "research", {"active": True, "phase": "starting"})
    try:
        out = await run_question(
            ctx["workspace_dir"], _sources(ctx), test_id=test_id, selection=merged.get("selection"),
            slice_rules=_research_rules(ctx, merged.get("slice_rules")), hand_slices=merged.get("hand_slices"),
            channels=list(params.get("channels") or []), params=dict(params.get("params") or {}),
            references=merged.get("references"), windows=merged.get("windows"),
            prominence_min=float(merged.get("prominence_min", 0.2)), engine_cfg=engine_cfg,
            assignments=_assignments(ctx), cache=None, on_progress=_research_progress(ctx))
    finally:
        _emit(ctx, "research", {"active": False})
    return out


async def op_analyze_signal(params: dict, ctx: dict) -> Any:
    """One flight's rolling swing and period strips per channel, and for an
    optional window its diagnostics and descriptors beside their references
    (Spec 06 v1.0; the Flight view's Signal toggle, Spec 16 D15). Reads the
    flight's log through its LogSource."""
    from .research.signal import analyze_signal
    _require_active(ctx)
    flight_id = params.get("flight_id")
    if not flight_id:
        raise RpcError("BAD_PARAMS", "analyze_signal needs a flight_id")
    engine_cfg, _ = _current_engine(ctx)
    _emit(ctx, "research", {"active": True, "phase": "starting"})
    try:
        return await analyze_signal(
            ctx["workspace_dir"], _sources(ctx), flight_id, channels=params.get("channels"),
            window=params.get("window"), reference=params.get("reference"),
            windows=params.get("windows"), prominence_min=float(params.get("prominence_min", 0.2)),
            references=params.get("references"), engine_cfg=engine_cfg, assignments=_assignments(ctx),
            include_values=params.get("include_values", True) is not False,
            include_strips=params.get("include_strips", True) is not False,
            skip_onset_s=params.get("skip_onset_s") or 0, on_progress=_research_progress(ctx))
    finally:
        _emit(ctx, "research", {"active": False})


async def op_compare_rows(params: dict, ctx: dict) -> Any:
    """§9.2 Compare: one row per slice, grouped by flight, from the same
    slice build as build_slices; `collapse` gives one row per flight;
    `pinned` names the reference row. Flights of the selection with no
    matching slice are listed (reached through `eis.compare`)."""
    from .research.api import compare
    _require_active(ctx)
    merged = {k: v for k, v in params.items() if v is not None}
    merged.setdefault("channels", ["rpm", "map_inhg"])
    engine_cfg, _ = _current_engine(ctx)
    _emit(ctx, "research", {"active": True, "phase": "starting"})
    try:
        out = await compare(ctx["workspace_dir"], _sources(ctx), selection=merged.get("selection"),
                            slice_rules=_research_rules(ctx, merged.get("slice_rules")),
                            hand_slices=merged.get("hand_slices"), channels=merged["channels"],
                            windows=merged.get("windows"), pinned=params.get("pinned"),
                            collapse=bool(params.get("collapse")), engine_cfg=engine_cfg,
                            assignments=_assignments(ctx), cache=None, on_progress=_research_progress(ctx))
    finally:
        _emit(ctx, "research", {"active": False})
    return out


def _engine_model(ctx: dict) -> str:
    try:
        return ws.load_manifest(ctx["workspace_dir"]).engine_model
    except (FileNotFoundError, OSError, ValueError):
        return ""


def _notebooks(ctx: dict):
    """Spec 16 §5: the notebooks' store. A study still stored the old way —
    a Session D investigation or a hand study (Spec 06 v1.0, D15) — is
    converted to a notebook on first sight."""
    from .investigations import ipynb as nbx
    from .investigations.ops import presets_of
    nbx.convert_all(ctx["workspace_dir"], presets=presets_of(ctx))
    return nbx


def _nb_or_404(ctx: dict, sid) -> Any:
    nbx = _notebooks(ctx)
    if not nbx.exists(ctx["workspace_dir"], sid):
        raise RpcError("NOT_FOUND", f"no notebook {sid}")
    return nbx


def op_load_study(params: dict, ctx: dict) -> Any:
    """A notebook's list row with `notebook` (the .ipynb as stored) and the
    pictures its markdown names under files/."""
    _require_active(ctx)
    sid = params.get("study_id")
    nbx = _nb_or_404(ctx, sid)
    nb = nbx.load(ctx["workspace_dir"], sid)
    return {**nbx.read_view(nb), "files": nbx.markdown_images(ctx["workspace_dir"], nb)}


def op_list_studies(params: dict, ctx: dict) -> Any:
    """The workspace's notebooks, most recently updated first."""
    _require_active(ctx)
    nbx = _notebooks(ctx)
    rows = []
    for sid in nbx.list_ids(ctx["workspace_dir"]):
        try:
            rows.append(nbx.summary(nbx.load(ctx["workspace_dir"], sid)))
        except (ValueError, KeyError, nbx.NotebookError):
            continue
    return {"studies": sorted(rows, key=lambda s: s.get("updated") or "", reverse=True)}


def op_delete_study(params: dict, ctx: dict) -> Any:
    _require_active(ctx)
    sid = params.get("study_id")
    if not _nb_or_404(ctx, sid).delete(ctx["workspace_dir"], sid):
        raise RpcError("NOT_FOUND", f"no notebook {sid}")
    return {"deleted": sid}


def _safe_name(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._ -]+", "", name or "").strip().replace(" ", "-")
    return s or "notebook"


def op_export_study(params: dict, ctx: dict) -> Any:
    """Spec 16 §5.1: a notebook as a zip of its folder (`format: "zip"`, the
    default) or one HTML page (`"html"`). Handed to the transport like a
    workspace export."""
    from .investigations import nbhtml
    _require_active(ctx)
    sid = params.get("study_id")
    fmt = params.get("format")
    nbx = _nb_or_404(ctx, sid)
    nb = nbx.load(ctx["workspace_dir"], sid)
    name = _safe_name(nbx.meta(nb).get("name") or sid)
    if fmt in (None, "zip"):
        data, suffix = nbx.export_zip(ctx["workspace_dir"], nb), ".zip"
    elif fmt == "html":
        files = nbx.files_dir(ctx["workspace_dir"], sid)

        def read(ref: str):
            p = files / ref.split("/", 1)[-1]
            return p.read_bytes() if p.is_file() and ".." not in ref else None
        data, suffix = nbhtml.render(nbx.for_export(nb, ctx["workspace_dir"]), read).encode(), ".html"
    else:
        raise RpcError("BAD_PARAMS", "a notebook exports as format zip (the notebook folder) or html")
    out = _export_dir(ctx) / uuid.uuid4().hex
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}{suffix}"
    path.write_bytes(data)
    return {"filename": path.name, "size": len(data), "download_url": ctx["deliver_file"](path, path.name)}


def op_import_study(params: dict, ctx: dict) -> Any:
    """Spec 16 §5.1: a notebook — its folder's zip or a bare .ipynb (content
    or upload_id) — becomes a new notebook, its fingerprints mapped to
    flights here and cells whose flights are absent read-only."""
    _require_active(ctx)
    if params.get("upload_id"):
        data, _name = _log_content(params, ctx)
    elif isinstance(params.get("content"), (bytes, bytearray)):
        data = bytes(params["content"])
    else:
        raise RpcError("BAD_PARAMS", "choose a notebook zip or an .ipynb file")
    nbx = _notebooks(ctx)
    try:
        return nbx.read_view(nbx.import_bytes(ctx["workspace_dir"], data))
    except nbx.NotebookError as e:
        raise RpcError(e.code, e.message)


async def op_run_study_on_my_flights(params: dict, ctx: dict) -> Any:
    """Q5 *Run this on my flights*: the notebook copied as a new notebook
    (its files with it) and re-run where there is a bench (D8), its new
    outputs accepted."""
    import copy as _copy
    import shutil
    _require_active(ctx)
    sid = params.get("study_id")
    nbx = _nb_or_404(ctx, sid)
    src = nbx.load(ctx["workspace_dir"], sid)
    nb = _copy.deepcopy(src)
    m = nbx.meta(nb)
    m.update({"id": f"st-{uuid.uuid4().hex[:12]}", "name": f"{m.get('name') or 'Notebook'} — my flights",
              "status": "open", "created": None})
    m.pop("imported", None)
    nbx.save(ctx["workspace_dir"], nb)
    a, b = nbx.files_dir(ctx["workspace_dir"], sid), nbx.files_dir(ctx["workspace_dir"], m["id"])
    if a.is_dir():
        shutil.copytree(a, b, dirs_exist_ok=True)
    await _OPS["study_cells_rerun"]({"study_id": m["id"]}, ctx)
    if _FEATURES[ctx.get("host", "server")].get("bench"):
        await _OPS["study_cells_accept"]({"study_id": m["id"]}, ctx)
    return nbx.read_view(nbx.load(ctx["workspace_dir"], m["id"]))


def op_get_research_progress(params: dict, ctx: dict) -> Any:
    return ctx.get("research_progress", {"active": False})


def op_forget_study_finding(params: dict, ctx: dict) -> Any:
    """Remove a `study_finding` Journal entry (the Journal's "Remove" for
    this kind). The study keeps its result."""
    _require_active(ctx)
    removed = ws.remove_journal_entry(ctx["workspace_dir"], kind="study_finding", ref_id=str(params.get("ref_id")))
    return {"removed": removed is not None}


# ── Drive-synced workspaces (Spec 17, Session A) ─────────────────────────────
# Server host only: the local server and the CLI (Pyodide wiring is a later
# session). Every Drive failure is reported, never fatal to the workspace.

_DRIVE_ERRORS = (
    ("DriveAccessRevoked", "DRIVE_ACCESS_REVOKED"), ("DriveDeleteRefused", "DRIVE_DELETE_REFUSED"),
    ("DriveNotConfigured", "DRIVE_NOT_CONFIGURED"), ("DriveNotAuthorized", "DRIVE_NOT_SIGNED_IN"),
    ("DriveUnavailable", "DRIVE_UNAVAILABLE"), ("DriveNotFound", "DRIVE_NOT_FOUND"), ("DriveError", "DRIVE_ERROR"),
)
# Operations that change nothing a sync carries: no push is scheduled after them.
_DRIVE_QUIET_PREFIXES = ("get_", "list_", "drive_", "assess_", "preview_", "explain", "search_", "read_")


def _drive_rpc_error(e: Exception) -> "RpcError":
    for name, code in _DRIVE_ERRORS:
        if any(c.__name__ == name for c in type(e).__mro__):
            return RpcError(code, str(e))
    return RpcError("DRIVE_ERROR", str(e))


def _drive_revoked(ctx: dict) -> None:
    """Spec 17 Q3 (v0.3): Google refused this computer's sign-in — treat it
    as the pilot opting out. The dead token goes; every synced workspace
    here stops syncing (its Drive copy and its sync record are kept)."""
    from .drive import oauth as _oa
    from .drive import sync as _ds
    pusher = ctx.get("drive_pusher")
    if pusher is not None:
        pusher.cancel()
    try:
        _oa.TokenStore().forget()
    except OSError:
        pass
    for e in ws.load_registry(ctx["registry_path"]).workspaces:
        d = ctx["workspaces_root"] / e.id
        if d.is_dir() and _ds.is_linked(d):
            _ds.unlink(d, ctx["registry_path"], reason="access_revoked")


def _drive_failed(ctx: dict, ws_dir: Optional[Path], e: Exception, during: str) -> None:
    from .drive import sync as _ds
    from .drive.backend import DriveAccessRevoked
    if ws_dir is not None and ws_dir.is_dir():
        _ds.record_error(ws_dir, e, during)
    if isinstance(e, DriveAccessRevoked):
        _drive_revoked(ctx)


def _drive_enabled(ctx: dict) -> bool:
    return bool(ctx.get("drive"))


def _drive_backend(ctx: dict):
    from .drive import connect as _dc
    from .drive.backend import DriveError
    try:
        return _dc.get_backend(written_by=ctx.get("drive_written_by", "server"))
    except DriveError as e:
        raise _drive_rpc_error(e)


def _drive_ws_dir(ctx: dict, params: dict) -> Path:
    wid = params.get("workspace_id") or ctx.get("active_workspace_id")
    if not wid:
        _require_active(ctx)
    if not any(e.id == wid for e in ws.load_registry(ctx["registry_path"]).workspaces):
        raise RpcError("NOT_FOUND", f"no workspace {wid}")
    return ctx["workspaces_root"] / wid


def _drive_sources(ref: dict, inner):
    """The transport's factory with Drive folders added (Spec 04 v1.2).
    `ref["ctx"]` is the context in use — a transport may copy the context
    into its own dict (server.py), and dispatch keeps `ref` pointing at it."""
    from .drive import connect as _dc
    from .drive import layout as _dl
    from .drive.source import DriveAwareSources
    return DriveAwareSources(
        inner, backend=lambda: _dc.get_backend(written_by=ref["ctx"].get("drive_written_by", "server")),
        pool_id=_dl.pool_id, cache_dir=lambda: ref["ctx"]["registry_path"].parent / "cache" / "drive_logs",
        keys_for=lambda wid: _dl.referenced_keys(ref["ctx"]["workspaces_root"] / wid))


class _DrivePusher:
    """§8: a push after writes, debounced — one timer per workspace, reset by
    every write; `flush` pushes now (switching away, closing)."""

    def __init__(self, ref: dict):
        self.ref = ref
        self.timers: dict = {}
        self.lock = threading.Lock()

    def touch(self, ws_dir: Path) -> None:
        delay = float(self.ref["ctx"].get("drive_push_delay_s", 5.0))
        with self.lock:
            old = self.timers.pop(str(ws_dir), None)
            if old is not None:
                old.cancel()
            t = threading.Timer(delay, self._run, args=(ws_dir,))
            t.daemon = True
            self.timers[str(ws_dir)] = t
            t.start()

    def flush(self, ws_dir: Optional[Path] = None) -> None:
        with self.lock:
            keys = [str(ws_dir)] if ws_dir is not None else list(self.timers)
            due = [(k, self.timers.pop(k)) for k in keys if k in self.timers]
        for k, t in due:
            t.cancel()
            self._run(Path(k))

    def cancel(self, ws_dir: Optional[Path] = None) -> None:
        """Drop pending pushes without running them (sync turned off)."""
        with self.lock:
            keys = [str(ws_dir)] if ws_dir is not None else list(self.timers)
            for k in keys:
                t = self.timers.pop(k, None)
                if t is not None:
                    t.cancel()

    def _run(self, ws_dir: Path) -> None:
        with self.lock:
            self.timers.pop(str(ws_dir), None)
        _drive_push_quietly(self.ref["ctx"], ws_dir)


class _PagePusher:
    """_DrivePusher for a host without threads (the browser's worker): a
    write marks the workspace due; the page calls `drive_push_pending`
    every few seconds, which pushes what has waited the debounce delay."""

    def __init__(self, ref: dict):
        self.ref = ref
        self.due: dict[str, float] = {}

    def touch(self, ws_dir: Path) -> None:
        self.due[str(ws_dir)] = time.monotonic()

    def flush(self, ws_dir: Optional[Path] = None) -> None:
        keys = [str(ws_dir)] if ws_dir is not None else list(self.due)
        for k in keys:
            if self.due.pop(k, None) is not None:
                _drive_push_quietly(self.ref["ctx"], Path(k))

    def cancel(self, ws_dir: Optional[Path] = None) -> None:
        if ws_dir is None:
            self.due.clear()
        else:
            self.due.pop(str(ws_dir), None)

    def run_due(self) -> dict:
        delay = float(self.ref["ctx"].get("drive_push_delay_s", 5.0))
        now = time.monotonic()
        ready = [k for k, t in self.due.items() if now - t >= delay]
        for k in ready:
            self.due.pop(k, None)
            _drive_push_quietly(self.ref["ctx"], Path(k))
        return {"pushed": len(ready), "pending": len(self.due)}


def _drive_waiting_for_sign_in() -> bool:
    """The browser before (or after) its hour-long token: not a failure to
    record, just nothing to do until the page signs in again."""
    from .drive import connect as _dc
    if _dc.backend_kind() != "browser":
        return False
    from .drive import browser as _br
    return _br.current_token() is None


def _drive_push_quietly(ctx: dict, ws_dir: Path) -> Optional[dict]:
    from .drive import sync as _ds
    if not ws_dir.is_dir() or not _ds.is_linked(ws_dir) or _drive_waiting_for_sign_in():
        return None
    try:
        b = _drive_backend(ctx)
        out = _ds.push(ws_dir, b, _sources(ctx), ctx["registry_path"])
        if out["manifest_conflict"]:
            out = _ds.sync(ws_dir, b, _sources(ctx), ctx["registry_path"])["push"]
        return out
    except Exception as e:  # noqa: BLE001 — offline or refused: the next push retries
        _drive_failed(ctx, ws_dir, e, "push")
        return None


def _drive_pull_quietly(ctx: dict, ws_dir: Path) -> Optional[dict]:
    """§8: pull when a synced workspace is opened or switched to. Drive is
    never required to open a workspace (§3): a failure is recorded."""
    from .drive import sync as _ds
    if not _drive_enabled(ctx) or not ws_dir.is_dir() or not _ds.is_linked(ws_dir) or _drive_waiting_for_sign_in():
        return None
    try:
        return _ds.pull(ws_dir, _drive_backend(ctx), ctx["registry_path"])
    except Exception as e:  # noqa: BLE001
        _drive_failed(ctx, ws_dir, e, "pull")
        return None


def drive_on_open(ctx: dict) -> None:
    """The transport calls this once the data root is open (server start)."""
    if ctx.get("active_workspace_id"):
        _drive_pull_quietly(ctx, ctx["workspace_dir"])


def drive_on_close(ctx: dict) -> None:
    """The transport calls this when it stops: pending pushes go now."""
    pusher = ctx.get("drive_pusher")
    if pusher is not None:
        pusher.flush()


def _drive_after_op(op: str, ctx: dict) -> None:
    if not _drive_enabled(ctx) or op.startswith(_DRIVE_QUIET_PREFIXES) or not ctx.get("active_workspace_id"):
        return
    from .drive import sync as _ds
    ws_dir = ctx["workspace_dir"]
    if _ds.is_linked(ws_dir):
        ctx["drive_pusher"].touch(ws_dir)


def op_drive_status(params: dict, ctx: dict) -> Any:
    """Signed in or not, and one workspace's sync state (Spec 17)."""
    from .drive import connect as _dc
    from .drive import sync as _ds
    from .drive.backend import DriveError
    try:
        auth = _dc.auth_status()
    except DriveError as e:
        auth = {"backend": _dc.backend_kind(), "configured": True, "signed_in": False, "error": str(e)}
    out = {"auth": auth, "workspace": None, "aircraft": None}
    wid = params.get("workspace_id") or ctx.get("active_workspace_id")
    if wid:
        ws_dir = _drive_ws_dir(ctx, {"workspace_id": wid})
        out["workspace"] = {"workspace_id": wid, **_ds.status(ws_dir)}
        aid = _ds._aircraft_of(ws_dir, ctx["registry_path"])
        if aid and out["workspace"]["linked"]:
            # §15.1: the aircraft travels with its synced workspaces.
            from .drive import aircraft_sync as _as
            from .drive import documents_sync as _dd
            out["aircraft"] = {**_as.status(ctx["registry_path"].parent, aid),
                               "documents": _dd.status(ctx["registry_path"].parent, aid)}
    return out


def op_drive_link_workspace(params: dict, ctx: dict) -> Any:
    """Turn sync on for a workspace (§4): its Drive folder, a first sync."""
    from .drive import sync as _ds
    ws_dir = _drive_ws_dir(ctx, params)
    b = _drive_backend(ctx)
    try:
        result = _ds.link(ws_dir, b, ctx["registry_path"], _sources(ctx))
    except Exception as e:  # noqa: BLE001
        _drive_failed(ctx, ws_dir, e, "link")
        raise _drive_rpc_error(e)
    return {"sync": result, "status": _ds.status(ws_dir)}


def op_drive_unlink_workspace(params: dict, ctx: dict) -> Any:
    """Turn sync off (Spec 17 Q2): the Drive copy is never deleted by this;
    `drive_delete_workspace` is the separate action that does."""
    from .drive import sync as _ds
    ws_dir = _drive_ws_dir(ctx, params)
    pusher = ctx.get("drive_pusher")
    if pusher is not None:
        pusher.flush(ws_dir)
    return {**_ds.unlink(ws_dir, ctx["registry_path"]), "status": _ds.status(ws_dir)}


def op_drive_sync_workspace(params: dict, ctx: dict) -> Any:
    """Sync now (§8): pull, then push. `take_drive` lists conflicted paths
    the pilot reloads from Drive (§9)."""
    from .drive import sync as _ds
    ws_dir = _drive_ws_dir(ctx, params)
    if not _ds.is_linked(ws_dir):
        raise RpcError("DRIVE_NOT_LINKED", "this workspace isn't synced with Google Drive")
    b = _drive_backend(ctx)
    try:
        result = _ds.sync(ws_dir, b, _sources(ctx), ctx["registry_path"], take_drive=params.get("take_drive") or ())
    except Exception as e:  # noqa: BLE001
        _drive_failed(ctx, ws_dir, e, "sync")
        raise _drive_rpc_error(e)
    return {"sync": result, "conflicts": result["conflicts"], "status": _ds.status(ws_dir)}


def op_drive_delete_workspace(params: dict, ctx: dict) -> Any:
    """*Delete from Google Drive* (Spec 17 Q2, v0.3). Without `confirm: true`
    it only reports what would go to Drive's trash."""
    from .drive import sync as _ds
    ws_dir = _drive_ws_dir(ctx, params)
    b = _drive_backend(ctx)
    confirm = params.get("confirm") is True
    if confirm and ctx.get("drive_pusher") is not None:
        ctx["drive_pusher"].cancel(ws_dir)
    try:
        result = _ds.delete_from_drive(ws_dir, b, ctx["registry_path"], confirm=confirm)
    except Exception as e:  # noqa: BLE001
        _drive_failed(ctx, ws_dir, e, "delete")
        raise _drive_rpc_error(e)
    return {**result, "status": _ds.status(ws_dir)}


def _drive_aircraft_id(ctx: dict, params: dict) -> str:
    from . import aircraft as _ac
    aid = params.get("aircraft_id")
    if aid:
        _ac.load(ctx["registry_path"].parent, aid)
        return aid
    _require_active(ctx)
    ac = _ac.of_workspace(ctx["registry_path"].parent, ctx["active_workspace_id"])
    if ac is None:
        raise RpcError("NOT_FOUND", "this workspace has no aircraft")
    return ac["id"]


def _drive_sync_aircraft_now(ctx: dict, aid: str) -> None:
    from .drive import aircraft_sync as _as
    from .drive import documents_sync as _dd
    root = ctx["registry_path"].parent
    b = _drive_backend(ctx)
    try:
        _as.sync(root, aid, b)
        if _dd.enabled(root, aid):
            _dd.sync(root, aid, b)
    except Exception as e:  # noqa: BLE001
        _drive_failed(ctx, None, e, "documents")
        raise _drive_rpc_error(e)


def op_drive_aircraft_documents(params: dict, ctx: dict) -> Any:
    """Spec 17 §15.2: the aircraft's documents switch. `enabled` true/false
    turns it on/off (it travels in the aircraft record); without it, the
    state. Always with `preview`: what this computer would upload (Q5)."""
    from . import aircraft as _ac
    from .drive import documents_sync as _dd
    from .drive import sync as _ds
    root = ctx["registry_path"].parent
    aid = _drive_aircraft_id(ctx, params)
    if "enabled" in params:
        on = params["enabled"] is True
        if on:
            linked = [w for w in _ac.load(root, aid)["workspaces"]
                      if (ctx["workspaces_root"] / w).is_dir() and _ds.is_linked(ctx["workspaces_root"] / w)]
            if not linked:
                raise RpcError("DRIVE_NOT_LINKED", "turn sync on for one of this aircraft's workspaces first; "
                                                   "its documents travel with its record")
            _drive_backend(ctx)
        _dd.set_enabled(root, aid, on)
        _drive_sync_aircraft_now(ctx, aid)
    return {"aircraft_id": aid, **_dd.status(root, aid), "preview": _dd.preview(root, aid)}


def op_drive_delete_aircraft_documents(params: dict, ctx: dict) -> Any:
    """Spec 17 §15.2: the aircraft's documents in Drive to Drive's trash and
    the switch off (other computers follow at their next sync). Without
    `confirm: true`, only what would go. Nothing on any computer is deleted."""
    from .drive import documents_sync as _dd
    root = ctx["registry_path"].parent
    aid = _drive_aircraft_id(ctx, params)
    b = _drive_backend(ctx)
    try:
        got = _dd.delete_from_drive(root, aid, b, confirm=params.get("confirm") is True)
    except Exception as e:  # noqa: BLE001
        _drive_failed(ctx, None, e, "delete")
        raise _drive_rpc_error(e)
    if got["deleted"]:
        _drive_sync_aircraft_now(ctx, aid)        # the switch, off, goes to the others
    return {"aircraft_id": aid, **got}


_SIGNIN: dict = {"state": "idle"}
_SIGNIN_LOCK = threading.Lock()


def _signin_view() -> dict:
    with _SIGNIN_LOCK:
        return {k: v for k, v in _SIGNIN.items() if k in ("state", "url", "error", "started_at")}


def op_drive_sign_in(params: dict, ctx: dict) -> Any:
    """Settings → App's *Sign in* (Spec 17 §7, Session B): the consent flow
    the CLI's drive-auth runs, started from the page — the server opens
    the system browser and waits on its loopback listener in the
    background; the page polls `drive_sign_in_status`. Answers with the
    consent URL too, should no browser open."""
    from .drive import connect as _dc
    from .drive import oauth as _oa
    from .drive.backend import DriveError
    if _dc.backend_kind() != "google":
        return {"state": "done", "auth": _dc.auth_status()}
    try:
        _oa.load_client_config()
    except DriveError as e:
        raise _drive_rpc_error(e)
    with _SIGNIN_LOCK:
        if _SIGNIN.get("state") == "waiting":
            return {**_signin_view_locked(), "auth": None}
        _SIGNIN.clear()
        _SIGNIN.update(state="waiting", started_at=time.time())
    url_ready = threading.Event()

    def on_url(url: str) -> None:
        with _SIGNIN_LOCK:
            _SIGNIN["url"] = url
        url_ready.set()

    def run() -> None:
        try:
            _oa.authorize(open_browser=ctx.get("drive_open_browser"), timeout_s=float(params.get("timeout_s") or 300),
                          written_by=ctx.get("drive_written_by", "server"), on_url=on_url)
            outcome = {"state": "done"}
        except Exception as e:  # noqa: BLE001 — timed out, refused, Google unreachable
            outcome = {"state": "failed", "error": str(e)}
        with _SIGNIN_LOCK:
            _SIGNIN.update(outcome)
        url_ready.set()

    threading.Thread(target=run, daemon=True).start()
    url_ready.wait(5)
    return {**_signin_view(), "auth": None}


def _signin_view_locked() -> dict:
    return {k: v for k, v in _SIGNIN.items() if k in ("state", "url", "error", "started_at")}


def op_drive_sign_in_status(params: dict, ctx: dict) -> Any:
    """Where the page's sign-in is: idle, waiting (for the pilot in the
    browser), done or failed (with why)."""
    from .drive import connect as _dc
    from .drive.backend import DriveError
    view = _signin_view()
    try:
        auth = _dc.auth_status()
    except DriveError as e:
        auth = {"backend": _dc.backend_kind(), "configured": True, "signed_in": False, "error": str(e)}
    return {**view, "auth": auth}


def op_drive_sign_out(params: dict, ctx: dict) -> Any:
    """Sign out on this computer: the token file goes. Synced workspaces stay
    linked; their syncs wait for a sign-in (DRIVE_NOT_SIGNED_IN)."""
    from .drive import oauth as _oa
    pusher = ctx.get("drive_pusher")
    if pusher is not None:
        pusher.cancel()
    removed = _oa.TokenStore().forget()
    with _SIGNIN_LOCK:
        _SIGNIN.clear()
        _SIGNIN["state"] = "idle"
    return {"signed_out": removed}


def op_drive_browser_token(params: dict, ctx: dict) -> Any:
    """The browser's sign-in (Spec 17 Session D): the page signed in with
    Google Identity Services and hands the access token over —
    `access_token`, `expires_in` (s), `account`; `forget: true` signs out;
    `configured` says whether the site has a Web client at all."""
    from .drive import browser as _br
    if "configured" in params:
        _br.configure(bool(params["configured"]))
    if params.get("forget"):
        pusher = ctx.get("drive_pusher")
        if pusher is not None:
            pusher.cancel()
        _br.forget()
    elif params.get("access_token"):
        _br.set_token(str(params["access_token"]), float(params.get("expires_in") or 3600), params.get("account"))
        if not params.get("account"):
            try:
                _br.set_token(str(params["access_token"]), float(params.get("expires_in") or 3600),
                              _drive_backend(ctx).account())
            except RpcError:
                pass
        # Signed in (again): what waited for it — the pull at open, a push
        # of writes made while signed out — now.
        if ctx.get("active_workspace_id"):
            _drive_pull_quietly(ctx, ctx["workspace_dir"])
            _drive_push_quietly(ctx, ctx["workspace_dir"])
    return {"auth": _br.status()}


def op_drive_push_pending(params: dict, ctx: dict) -> Any:
    """The browser page's timer (Session D): push the synced workspaces
    whose last write has waited the debounce delay; `all: true` pushes
    everything pending now (the page closing)."""
    pusher = ctx.get("drive_pusher")
    if not isinstance(pusher, _PagePusher):
        return {"pushed": 0, "pending": 0}
    if params.get("all"):
        n = len(pusher.due)
        pusher.flush()
        return {"pushed": n, "pending": 0}
    return pusher.run_due()


def op_drive_discover_workspaces(params: dict, ctx: dict) -> Any:
    """Every synced workspace in this Drive (§10); ones new to this machine
    join the registry with their documents, no logs."""
    from .drive import sync as _ds
    b = _drive_backend(ctx)
    try:
        found = _ds.discover(b, ctx["registry_path"], ctx["workspaces_root"])
    except Exception as e:  # noqa: BLE001
        _drive_failed(ctx, None, e, "discover")
        raise _drive_rpc_error(e)
    if not ctx.get("active_workspace_id"):
        added = [w for w in found if w["status"] == "added"]
        if added:
            _activate_workspace(ctx, added[0]["workspace_id"])
    return {"workspaces": found}


# Spec 04 v0.4 §9.5: what this host can do, by host kind. The UI gates on
# `features`, never on `host`.
_FEATURES = {
    "server": {"data_location": True, "add_folder_by_path": True, "choose_folder": False,
               "persistent_storage_status": False, "download_url": True, "folder_watching": False,
               "research": True, "investigations": True, "bench": True, "documents": True,
               "move_workspace": False,
               # Spec 17 (Session A): Drive-synced workspaces, local server and CLI.
               "drive_sync": True, "drive_browser_sign_in": False},
    # Spec 16 D8: the website renders notebooks and keeps an inbox, but has
    # no bench — code_run is a server-host operation — and reads no
    # documents folders (D11: documents_list / document_read).
    "browser": {"data_location": False, "add_folder_by_path": False, "choose_folder": True,
                "persistent_storage_status": True, "download_url": False, "folder_watching": False,
                "research": True, "investigations": True, "bench": False, "documents": False,
                # Spec 16 D17: the website offers to move its workspace to an
                # EIS running on this computer (the local server receives it).
                "move_workspace": True,
                # Spec 17 Session D: sync through the page's own Google sign-in,
                # when the site has a Web client (the worker is told at start).
                "drive_sync": False, "drive_browser_sign_in": True},
}


def op_get_capabilities(params: dict, ctx: dict) -> Any:
    host = ctx.get("host", "server")
    features = dict(_FEATURES[host], engine_status_bit=True)
    # How folders are added follows the log sources the transport installed.
    factory = ctx.get("log_sources")
    if factory is not None:
        features["add_folder_by_path"] = bool(getattr(factory, "add_folder_by_path", False))
        features["choose_folder"] = bool(getattr(factory, "choose_folder", False))
    if features.get("bench"):
        # A server host under Pyodide (the Node conformance run) has no worker processes.
        features["bench"] = sys.platform not in ("emscripten", "wasi")
    if host == "browser":
        features["drive_sync"] = _drive_enabled(ctx)
    elif features.get("drive_sync"):
        # A server host needs its own network access (not Pyodide's).
        features["drive_sync"] = _drive_enabled(ctx) and sys.platform not in ("emscripten", "wasi")
    # Spec 14 v0.27: which app this is — the page, a local server, or the one Claude Desktop started.
    runtime = "browser" if host == "browser" else ctx.get("launched_by", "local_server")
    return {"host": host, "runtime": runtime, "engine_version": __version__, "host_version": __version__,
            "features": features}


_OPS: dict[str, Callable[[dict, dict], Any]] = {
    "get_capabilities": op_get_capabilities,
    "drive_status": op_drive_status,
    "drive_link_workspace": op_drive_link_workspace,
    "drive_unlink_workspace": op_drive_unlink_workspace,
    "drive_sync_workspace": op_drive_sync_workspace,
    "drive_browser_token": op_drive_browser_token,
    "drive_push_pending": op_drive_push_pending,
    "drive_discover_workspaces": op_drive_discover_workspaces,
    "drive_delete_workspace": op_drive_delete_workspace,
    "drive_aircraft_documents": op_drive_aircraft_documents,
    "drive_sign_in": op_drive_sign_in,
    "drive_sign_in_status": op_drive_sign_in_status,
    "drive_sign_out": op_drive_sign_out,
    "drive_delete_aircraft_documents": op_drive_delete_aircraft_documents,
    "register_log_folder": op_register_log_folder,
    "get_storage_usage": op_get_storage_usage,
    "get_data_location": op_get_data_location,
    "assess_data_location": op_assess_data_location,
    "change_data_location": op_change_data_location,
    "get_data_location_progress": op_get_data_location_progress,
    "retry_data_location": op_retry_data_location,
    "get_default_rules": op_get_default_rules,
    "get_workspace_rules": op_get_workspace_rules,
    "save_workspace_rules": op_save_workspace_rules,
    "reset_workspace_rules": op_reset_workspace_rules,
    "apply_card_rule_edit": op_apply_card_rule_edit,
    "revert_rule_edit": op_revert_rule_edit,
    "save_baseline_config": op_save_baseline_config,
    "what_if_rules": op_what_if_rules,
    "list_engines": op_list_engines,
    "get_engine_limits": op_get_engine_limits,
    "get_channel_registry": op_get_channel_registry,
    "ingest_log": op_ingest_log,
    "analyze_flight": op_analyze_flight,
    "get_series": op_get_series,
    "update_fleet": op_update_fleet,
    "evaluate_insights": op_evaluate_insights,
    "analyze_ecu": op_analyze_ecu,
    "analyze_ecu_workspace": op_analyze_ecu_workspace,
    "validate_rules": op_validate_rules,
    "list_flights": op_list_flights,
    "flight_set_name": op_flight_set_name,
    "flights_find": op_flights_find,
    "get_flight": op_get_flight,
    "get_fleet": op_get_fleet,
    "get_trends_panels": op_get_trends_panels,
    "lane_samples": op_lane_samples,
    "engine_status_samples": op_engine_status_samples,
    "get_flight_series": op_get_flight_series,
    "rebuild_fleet": op_rebuild_fleet,
    "import_files": op_import_files,
    "list_flights_with_status": op_list_flights_with_status,
    "exclude_flight": op_exclude_flight,
    "include_flight": op_include_flight,
    "set_reference": op_set_reference,
    "clear_reference": op_clear_reference,
    "preview_clear_reference": op_preview_clear_reference,
    "delete_shift_event": op_delete_shift_event,
    "list_exclusions": op_list_exclusions,
    "include_excluded_log": op_include_excluded_log,
    "preview_excluded_log": op_preview_excluded_log,
    "preview_reference_membership": op_preview_reference_membership,
    "get_excluded_log_series": op_get_excluded_log_series,
    "list_annotations": op_list_annotations,
    "list_filters": op_list_filters,
    "propose_filter": op_propose_filter,
    "preview_filter": op_preview_filter,
    "save_filter": op_save_filter,
    "delete_filter": op_delete_filter,
    "filter_health": op_filter_health,
    "list_rule_occurrences": op_list_rule_occurrences,
    "review_filter": op_review_filter,
    "rebaseline_filter": op_rebaseline_filter,
    "copy_filters": op_copy_filters,
    "save_annotation": op_save_annotation,
    "delete_annotation": op_delete_annotation,
    "remove_missing_flight": op_remove_missing_flight,
    "remove_flight": op_remove_flight,
    "remove_flights": op_remove_flights,
    "list_workspaces": op_list_workspaces,
    "create_workspace": op_create_workspace,
    "switch_workspace": op_switch_workspace,
    "delete_workspace": op_delete_workspace,
    "get_active_workspace": op_get_active_workspace,
    "add_log_folder": op_add_log_folder,
    "scan_workspace": op_scan_workspace,
    "get_scan_progress": op_get_scan_progress,
    "reclassify_flights": op_reclassify_flights,
    "get_app_settings": op_get_app_settings,
    "save_app_settings": op_save_app_settings,
    "get_chart_presets": op_get_chart_presets,
    "save_user_preset": op_save_user_preset,
    "delete_user_preset": op_delete_user_preset,
    "reorder_user_presets": op_reorder_user_presets,
    "get_workspace_settings": op_get_workspace_settings,
    "save_workspace_settings": op_save_workspace_settings,
    "list_changed_settings": op_list_changed_settings,
    "export_workspace": op_export_workspace,
    "aircraft_config": op_aircraft_config,
    "get_log_channels": op_get_log_channels,
    "set_channel_assignment": op_set_channel_assignment,
    "preview_workspace_export": op_preview_workspace_export,
    "inspect_workspace_export": op_inspect_workspace_export,
    "import_workspace": op_import_workspace,
    "match_import": op_match_import,
    "get_import_info": op_get_import_info,
    "reset_setting": op_reset_setting,
    "get_journal": op_get_journal,
    "confirm_journal_notice": op_confirm_journal_notice,
    "update_exclusion_reason": op_update_exclusion_reason,
    "get_topic_help": op_get_topic_help,
    "get_aircraft_summary": op_get_aircraft_summary,
    # Research (Spec 06 §11)
    "list_slice_presets": _research_call(op_list_slice_presets),
    "build_slices": _research_call(op_build_slices),
    "get_slice_samples": _research_call(op_get_slice_samples),
    "run_test": _research_call(op_run_test),
    "load_study": _research_call(op_load_study),
    "list_studies": _research_call(op_list_studies),
    "delete_study": _research_call(op_delete_study),
    "export_study": _research_call(op_export_study),
    "import_study": _research_call(op_import_study),
    "run_study_on_my_flights": _research_call(op_run_study_on_my_flights),
    "analyze_signal": _research_call(op_analyze_signal),
    "compare_rows": _research_call(op_compare_rows),
    "get_research_progress": op_get_research_progress,
    "forget_study_finding": op_forget_study_finding,
}


def _investigation_op(name: str):
    """Spec 16 §4.3: an Investigations operation (investigations/ops.py),
    imported when first called so the browser runtime loads none of it
    until asked."""
    async def op(params: dict, ctx: dict) -> Any:
        from .investigations import ops as _iops
        out = getattr(_iops, f"op_{name}")(params, ctx)
        if inspect.iscoroutine(out):
            out = await out
        return out
    op.__name__ = f"op_{name}"
    return _research_call(op)


for _name in ("guide", "study_create", "code_run", "study_cells_append", "study_cells_rerun", "study_cells_accept", "study_cells_discard",
              "study_finish", "aircraft_get", "aircraft_set", "aircraft_note_append", "aircraft_assign", "list_aircraft", "documents_list", "document_read", "inbox_scan", "inbox_list", "inbox_resolve",
              "flight_pin", "pins_list", "question_resolve", "pin_edit", "pin_delete", "question_edit", "question_delete", "study_set_tags",
              "study_followup", "study_cell_edit"):
    _OPS[_name] = _investigation_op(_name)


def _localised(fn):
    """Spec 16 §4.7: the answer's slices and windows labelled with the
    flight's local time and offset (flight_ident.localise)."""
    async def op(params: dict, ctx: dict) -> Any:
        out = fn(params, ctx)
        if inspect.iscoroutine(out):
            out = await out
        if isinstance(out, (dict, list)) and ctx.get("workspace_dir") is not None:
            from . import flight_ident as fi
            fi.localise(ctx["workspace_dir"], out)
        return out
    op.__name__ = getattr(fn, "__name__", "op")
    op.__doc__ = fn.__doc__
    return op


for _name in ("build_slices", "get_slice_samples", "run_test", "compare_rows", "analyze_signal", "inbox_scan",
              "inbox_list"):
    _OPS[_name] = _localised(_OPS[_name])


def _resolve_active_workspace(workspace_arg: Optional[str], registry_path: Path, workspaces_root: Path,
                              configured_root: Optional[Path] = None) -> tuple[Path, Optional[str]]:
    """
    Spec 02 v0.5's registry, with the pre-registry single-workspace layout
    as an explicit, permanent fallback — never a special case that needs
    separate maintenance, just the "no workspace was ever created here"
    branch. Returns (workspace_dir, active_workspace_id | None).
    """
    if workspace_arg:
        registry = ws.load_registry(registry_path)
        match = next((e for e in registry.workspaces if workspace_arg in (e.id, e.name)), None)
        if match:
            return workspaces_root / match.id, match.id
        return Path(workspace_arg), None  # literal path, legacy behavior unchanged

    registry = ws.load_registry(registry_path)
    if registry.workspaces:
        app_settings = ws.load_app_settings(registry_path)
        match = next((e for e in registry.workspaces if e.id == app_settings.last_active_workspace_id), None)
        match = match or registry.workspaces[0]
        return workspaces_root / match.id, match.id

    if configured_root is not None:
        # Spec 02 §5.8.1: a configured data location wins in every context,
        # with or without a registry in it yet — no legacy fallback into a
        # checkout's data/. Nothing is written until the first workspace.
        return configured_root, None
    return resolve_workspace_dir(None), None


def _open_data_root(ctx: dict, workspace_arg: Optional[str] = None) -> None:
    """
    Point ctx at the data root (Spec 02 v0.10 §5.8.1) and its active
    workspace — at startup, after a change of location, and on *Try
    again*. A chosen location that can't be reached leaves ctx marked
    `data_location_missing`; every op but the data-location ones is then
    refused (the UI shows its notice), and nothing is written anywhere.
    """
    loc = data_location.resolve()
    ctx["registry_path"] = loc.root / "registry.json"
    ctx["workspaces_root"] = loc.root / "workspaces"
    if loc.missing:
        ctx["data_location_missing"] = str(loc.root)
        ctx["workspace_dir"], ctx["active_workspace_id"] = loc.root, None
        return
    ctx.pop("data_location_missing", None)
    # Spec 16 §4.4: every workspace belongs to an aircraft (idempotent).
    from . import aircraft as _aircraft
    _aircraft.ensure(loc.root)
    # Spec 02 §5.8.1: a configured location wins; and outside a developer
    # checkout (an installed wheel, the browser) the default root is used as
    # it is — the legacy single-workspace fallback is a checkout's alone.
    configured = loc.root if loc.source in ("environment", "chosen") or not is_checkout() else None
    ctx["workspace_dir"], ctx["active_workspace_id"] = _resolve_active_workspace(
        workspace_arg, ctx["registry_path"], ctx["workspaces_root"], configured)
    if ctx["active_workspace_id"] or configured is None:
        (ctx["workspace_dir"] / "flights").mkdir(parents=True, exist_ok=True)




# ── Dispatch (Spec 04 v0.4 §9.1) ──────────────────────────────────────────

def new_context(*, log_sources, host: str = "server", logs_dir: Optional[Path] = None,
                workspace_arg: Optional[str] = None,
                emit_progress: Optional[Callable[[str, dict], None]] = None,
                deliver_file: Optional[Callable[[Path, str], Any]] = None, drive: bool = True) -> dict:
    """The host's context for one transport's lifetime, with the data root
    opened. The transport supplies the log-source factory (how its folders
    are listed and read), emit_progress and deliver_file; it may add to the
    `uploads` map files it received outside the envelope."""
    ctx: dict = {"host": host, "logs_dir": logs_dir, "running": set(), "uploads": {}, "log_sources": log_sources,
                 "emit_progress": emit_progress, "deliver_file": deliver_file or _no_delivery}
    in_pyodide = sys.platform in ("emscripten", "wasi")
    if drive and ((host == "server" and not in_pyodide) or host == "browser"):
        # Spec 17: a workspace's Drive folder is one more kind of log folder.
        # The local server, the CLI and the extension's MCP server alike
        # (Spec 17 §16.7); `drive=False` is for a context that must never sync.
        ref = {"ctx": ctx}
        ctx["drive"] = True
        ctx["drive_ref"] = ref
        ctx["log_sources"] = _drive_sources(ref, log_sources)
        # No threads under Pyodide: the page runs the debounced push
        # (`drive_push_pending`, Session D).
        ctx["drive_pusher"] = _PagePusher(ref) if in_pyodide else _DrivePusher(ref)
        if host == "browser":
            ctx["drive_written_by"] = "browser"
    _open_data_root(ctx, workspace_arg)
    return ctx


def _no_delivery(path: Path, filename: str) -> Any:
    raise RpcError("UNSUPPORTED_IN_HOST", "this host can't deliver files")


# Spec 04 §9.5: operations that exist only in some hosts. Elsewhere they
# answer UNSUPPORTED_IN_HOST, and the UI never reaches them without the
# matching capability.
_HOST_ONLY: dict[str, set] = {
    op: {"server"} for op in ("get_data_location", "assess_data_location", "change_data_location",
                              "get_data_location_progress", "retry_data_location", "add_log_folder",
                              # Spec 16 D3/D8: the bench runs only beside a local engine.
                              "code_run",
                              # Spec 16 D11: the owner's folders, read in place.
                              "documents_list", "document_read",
                              # Spec 17: the aircraft's documents (the browser reads none),
                              # and the local server's own sign-in flow.
                              "drive_aircraft_documents", "drive_delete_aircraft_documents",
                              "drive_sign_in", "drive_sign_in_status", "drive_sign_out")
}
# Spec 17 (Session D): workspace sync in the browser too; its sign-in is the page's.
_HOST_ONLY.update({op: {"server", "browser"} for op in (
    "drive_status", "drive_link_workspace", "drive_unlink_workspace", "drive_sync_workspace",
    "drive_discover_workspaces", "drive_delete_workspace", "drive_push_pending")})
_HOST_ONLY["drive_browser_token"] = {"browser"}


def _check(op: str, ctx: dict) -> None:
    """The rules every transport shares, before an operation runs."""
    if op not in _OPS:
        raise RpcError("UNKNOWN_OP", f"unknown operation: {op}")
    allowed = _HOST_ONLY.get(op)
    if allowed is not None and ctx.get("host", "server") not in allowed:
        raise RpcError("UNSUPPORTED_IN_HOST", f"{op} isn't available in this host")
    if op not in _LOCATION_OPS:
        if ctx.get("data_location_missing"):
            raise RpcError("DATA_LOCATION_MISSING",
                           f"The data location {ctx['data_location_missing']} can't be reached.")
        if _is_running(ctx, "data_location"):
            raise RpcError("BUSY", "Your data is being moved; try again when it has finished.")


def dispatch(op: str, params: dict, ctx: dict) -> Any:
    """Run one operation, enforcing the rules every transport shares.
    Returns the result or raises RpcError; anything else an operation
    raises comes back as INTERNAL_ERROR."""
    _check(op, ctx)
    if "drive_ref" in ctx:
        ctx["drive_ref"]["ctx"] = ctx
    try:
        result = _OPS[op](params, ctx)
        if inspect.iscoroutine(result):
            # A resumable operation (Spec 04 D11): with disk sources it
            # never waits, so it runs to the end here.
            result = run_now(result)
        _drive_after_op(op, ctx)
        return result
    except RpcError:
        raise
    except Exception as e:  # noqa: BLE001 — an envelope always answers
        raise RpcError("INTERNAL_ERROR", f"{type(e).__name__}: {e}") from e


async def dispatch_async(op: str, params: dict, ctx: dict) -> Any:
    """`dispatch` for a transport with an event loop (the browser worker):
    a resumable operation is awaited, pausing at each file request."""
    _check(op, ctx)
    try:
        result = _OPS[op](params, ctx)
        if inspect.iscoroutine(result):
            result = await result
        return result
    except RpcError:
        raise
    except Exception as e:  # noqa: BLE001 — an envelope always answers
        raise RpcError("INTERNAL_ERROR", f"{type(e).__name__}: {e}") from e


async def reply_async(envelope: dict, ctx: dict) -> dict:
    """`reply` for a transport with an event loop."""
    request_id = envelope.get("request_id") if isinstance(envelope, dict) else None
    try:
        if not isinstance(envelope, dict) or "op" not in envelope:
            raise RpcError("INTERNAL_ERROR", "KeyError: 'op'")
        result = await dispatch_async(envelope["op"], envelope.get("params", {}), ctx)
        return {"request_id": request_id, "ok": True, "result": result}
    except RpcError as e:
        return {"request_id": request_id, "ok": False, "error": {"code": e.code, "message": e.message}}


def reply(envelope: dict, ctx: dict) -> dict:
    """A Spec 01 §7 request envelope ({op, request_id, params}) to its reply
    envelope — ok:true with the result, or ok:false with {code, message}.
    Every transport sends exactly this."""
    request_id = envelope.get("request_id") if isinstance(envelope, dict) else None
    try:
        if not isinstance(envelope, dict) or "op" not in envelope:
            # As before the host was split out: a malformed envelope is an
            # internal error naming what was missing.
            raise RpcError("INTERNAL_ERROR", "KeyError: 'op'")
        result = dispatch(envelope["op"], envelope.get("params", {}), ctx)
        return {"request_id": request_id, "ok": True, "result": result}
    except RpcError as e:
        return {"request_id": request_id, "ok": False, "error": {"code": e.code, "message": e.message}}


def scratch_dir(ctx: dict) -> Path:
    """A private temporary folder for this context (exports, uploads)."""
    return _export_dir(ctx)
