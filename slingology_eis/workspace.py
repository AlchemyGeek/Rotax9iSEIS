"""
workspace.py — the workspace model (Spec 02 v0.5 §5-6).

A workspace is a list of log folders (referenced, never copied — D9)
plus everything derived from what's currently in them. This module is
the host-level layer that sits above the stateless engine (operations.py):
it owns the registry of workspaces, each workspace's manifest, per-flight
provenance (FlightSources), the one real in-app selection (FleetSelection's
`excluded` list), and the app/workspace settings split.

Three things this module is deliberately strict about, because they were
corrected after review and are easy to reintroduce by accident:

1. Membership is never stored. `flights/` on disk (or in this module's
   in-memory view of it) *is* the membership — whatever a scan of
   `manifest.log_folders` currently finds. There is no `included: [...]`
   list anywhere (§5.1, §6.3).
2. `engine_model` is a workspace-level constant, set once at creation,
   applied unconditionally to every log scanned into the workspace. It
   is never read from a log and never checked against one — the log
   data doesn't carry engine-variant information (§5.6; verified against
   limits.py's engine-selection precedence: explicit arg -> env var ->
   config.json -> default, never a log field).
3. A different `aircraft_ident` among a workspace's flights is informational
   only (`FlightSources.different_tail_number`) — it never excludes a
   flight, never blocks a scan, never needs confirmation (§5.6).

Fingerprint = Spec 01's `source_key` (content hash of the file bytes),
reused as-is (§5.7) — there is no second hash. Rescanning re-matches a
moved/renamed file by looking its fingerprint up among a workspace's
already-known imports, not by comparing paths.
"""
from __future__ import annotations

import json
import re
import shutil
import threading
import uuid
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import pandas as pd

from . import __version__
from . import data_location as _data_location
from . import exclusions as _exclusions
from . import serialize as _json_serialize
from .filters import target_label
from .limits import RETIRED_ENGINES, load_engine_config, resolve_min_flight_duration_min
from .source_formats import FORMATS
from .log_sources import DISK, LogEntry, LogRef, LogSource, LogUnavailable, areading, reading, run_now
from .loader import (
    find_duplicate_flights,
    flight_fingerprint,
    flight_id as _compute_flight_id,
    load_log_bytes,
    log_units, log_unit_dates, dynon_name_info, dynon_version, unit_source_key, is_dynon_header,
    RECORDING_VERSION, same_recording,
    split_session_name,
    source_key as _source_key,
)
from .phases import detect_phases
from .operations import (
    DEFAULT_BASELINE_CONFIG, FlightAnalysis, FleetAnalysis, analyze_flight, full_coverage_counterpart, update_fleet,
    with_flight_id,
)

SCHEMA_VERSION = "02-v0.5"

ENGINE_MODELS = ("912iS", "915iS", "916iS")


def check_engine_model(engine_model: str, workspace_name: str = "") -> None:
    """Fail with a clear message for an engine model with no profile —
    never fall through to another engine's limits (§5.6). A retired one
    (914iS) says why it was withdrawn."""
    if engine_model in ENGINE_MODELS:
        return
    who = f"Workspace {workspace_name!r} uses" if workspace_name else "Engine model"
    reason = RETIRED_ENGINES.get(engine_model) or f"expected one of {', '.join(ENGINE_MODELS)}."
    raise ValueError(f"{who} engine model {engine_model!r}, which has no engine profile. {reason}")

# Spec 01 v0.25 §6.5 decision 2 / Spec 02 v0.16 §5.7: which import of a
# flight is analysed. The aircraft log (true clock, engine start and
# shutdown, throttle) beats the AXIS SD-card log of the same flight; every
# other format ranks equal, so a G3X flight keeps its latest-import rule.
_VIA_PREFERENCE = {"aircraft_log": 0}
_AXIS_VIAS = ("axis", "aircraft_log")


def via_rank(via: Optional[str]) -> int:
    """Lower is preferred."""
    return _VIA_PREFERENCE.get(via or "", 1)


def analysis_order(imports: list) -> list:
    """A flight's imports in the order its analysis reads them: the
    preferred source first, then the latest import (the order before v0.16
    for every flight whose imports share one rank)."""
    return sorted(reversed(imports), key=lambda imp: via_rank(imp.via))


def analysed_import(src: Optional["FlightSources"]) -> Optional["ImportRecord"]:
    """The import a flight's analysis comes from, when its bytes are there
    (the first of analysis_order) — for display of name and format."""
    return next(iter(selected_imports(src)), None) if src else None


def selected_imports(src: "FlightSources") -> list:
    """For Dynon, only the analysed recording or a verified identical copy."""
    if not src.selected_key:
        return analysis_order(src.imports)
    chosen = next((i for i in src.imports if i.source_key == src.selected_key), None)
    if chosen is None:
        return []
    return [chosen] + [i for i in src.imports if i is not chosen and chosen.recording
                       and same_recording(i.recording, chosen.recording)]


def cross_format_pair(via_a: Optional[str], via_b: Optional[str]) -> bool:
    """An AXIS SD-card log and an aircraft log: the one overlap case that
    merges into one flight instead of dropping a file (Spec 02 v0.16 §5.7)."""
    return {via_a, via_b} == set(_AXIS_VIAS)


def via_for_source_format(source_format: Optional[str]) -> str:
    """ImportRecord.via for a loader source_format ("unknown" if none)."""
    return FORMATS.get(source_format or "", FORMATS["unknown"]).via


_REPO_ROOT = Path(__file__).resolve().parent.parent


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json_serialize.dumps(obj, indent=2))


# ── Path resolution (Spec 02 §5.8) ───────────────────────────────────────────
# Same three-context precedence as Spec 01 §7.1's --logs/--workspace (packaged
# install, else a git checkout, else a usage error) — except workspace
# *creation* always has a sensible default to write into (a first run has
# nothing on disk yet by definition), so this never raises the way
# cli.resolve_logs_dir/resolve_workspace_dir do for data expected to already
# exist. Docker (Spec 02 §5.8's third context) is "whatever is mounted" —
# there is no Docker-specific code anywhere else in this repo either, so this
# doesn't add one; a Docker deployment mounts something at the packaged
# home's path, or sets SLINGOLOGY_EIS_HOME (data_location.py, §5.8.1).

def resolve_registry_path() -> Path:
    """registry.json — alongside workspaces/, never inside any one workspace.
    At the data root (Spec 02 v0.10 §5.8.1): the environment, the pilot's
    chosen location, else the defaults above. Raises
    data_location.DataLocationMissing for a chosen location that can't be
    reached."""
    return _data_location.data_root() / "registry.json"


def resolve_workspaces_root() -> Path:
    return resolve_registry_path().parent / "workspaces"


# ── Document shapes (Spec 02 §5.2, §6) ───────────────────────────────────────

@dataclass
class WorkspaceRegistryEntry:
    id: str
    name: str
    engine_model: str
    primary_tail_number: Optional[str] = None
    created_at: str = ""
    last_opened_at: str = ""
    log_folder_count: int = 0
    flight_count: int = 0
    # Spec 16 D10: the aircraft this workspace belongs to (aircraft.py).
    aircraft_id: Optional[str] = None
    # Spec 17 §4 (Spec 02 v0.26): the workspace's link to its folder in the
    # pilot's Google Drive, {"folder_id", "linked_at"}; absent unless the
    # pilot turned sync on for this workspace.
    drive_sync: Optional[dict] = None

    def to_dict(self) -> dict:
        d = {
            "id": self.id, "name": self.name, "engine_model": self.engine_model,
            "created_at": self.created_at, "last_opened_at": self.last_opened_at,
            "log_folder_count": self.log_folder_count, "flight_count": self.flight_count,
        }
        if self.primary_tail_number is not None:
            d["primary_tail_number"] = self.primary_tail_number
        if self.aircraft_id is not None:
            d["aircraft_id"] = self.aircraft_id
        if self.drive_sync:
            d["drive_sync"] = self.drive_sync
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "WorkspaceRegistryEntry":
        return cls(
            id=d["id"], name=d["name"], engine_model=d["engine_model"],
            primary_tail_number=d.get("primary_tail_number"),
            created_at=d.get("created_at", ""), last_opened_at=d.get("last_opened_at", ""),
            log_folder_count=d.get("log_folder_count", 0), flight_count=d.get("flight_count", 0),
            aircraft_id=d.get("aircraft_id"), drive_sync=d.get("drive_sync") or None,
        )


@dataclass
class WorkspaceRegistry:
    workspaces: list[WorkspaceRegistryEntry] = field(default_factory=list)
    version: str = "1"

    def to_dict(self) -> dict:
        return {"version": self.version, "workspaces": [w.to_dict() for w in self.workspaces]}

    @classmethod
    def from_dict(cls, d: dict) -> "WorkspaceRegistry":
        return cls(
            version=d.get("version", "1"),
            workspaces=[WorkspaceRegistryEntry.from_dict(w) for w in d.get("workspaces", [])],
        )


@dataclass
class LogFolder:
    path: str                         # a real path, or (for a page-held folder) its display name
    reachable: bool = True
    last_scanned_at: Optional[str] = None
    # Spec 02 §6.1: the stable key of a folder the host can't reach by path
    # (a browser's directory handle lives outside the manifest, keyed by
    # this). Absent for folders added by path.
    folder_id: Optional[str] = None

    def to_dict(self) -> dict:
        d = {"path": self.path, "reachable": self.reachable}
        if self.last_scanned_at is not None:
            d["last_scanned_at"] = self.last_scanned_at
        if self.folder_id is not None:
            d = {"folder_id": self.folder_id, **d}
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "LogFolder":
        return cls(path=d["path"], reachable=d.get("reachable", True), last_scanned_at=d.get("last_scanned_at"),
                   folder_id=d.get("folder_id"))


@dataclass
class WorkspaceManifest:
    id: str
    name: str
    engine_model: str
    primary_tail_number: Optional[str] = None
    log_folders: list[LogFolder] = field(default_factory=list)
    schema_version: str = SCHEMA_VERSION
    created_at: str = ""
    updated_at: str = ""
    engine_version_seen: list[str] = field(default_factory=list)
    flight_count: int = 0
    storage_backend: str = "filesystem"

    def to_dict(self) -> dict:
        d = {
            "id": self.id, "name": self.name, "engine_model": self.engine_model,
            "log_folders": [f.to_dict() for f in self.log_folders],
            "schema_version": self.schema_version,
            "created_at": self.created_at, "updated_at": self.updated_at,
            "engine_version_seen": self.engine_version_seen,
            "flight_count": self.flight_count, "storage_backend": self.storage_backend,
        }
        if self.primary_tail_number is not None:
            d["primary_tail_number"] = self.primary_tail_number
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "WorkspaceManifest":
        return cls(
            id=d["id"], name=d["name"], engine_model=d["engine_model"],
            primary_tail_number=d.get("primary_tail_number"),
            log_folders=[LogFolder.from_dict(f) for f in d.get("log_folders", [])],
            schema_version=d.get("schema_version", SCHEMA_VERSION),
            created_at=d.get("created_at", ""), updated_at=d.get("updated_at", ""),
            engine_version_seen=d.get("engine_version_seen", []),
            flight_count=d.get("flight_count", 0),
            storage_backend=d.get("storage_backend", "filesystem"),
        )


# log_folder_path for a flight imported by dropping/picking files directly
# in the browser (server.py's op_import_files) rather than via a scanned
# manifest.log_folders entry — there's no folder for scan_workspace to find
# it missing from, since its bytes are persisted in the workspace itself.
UPLOADED_SOURCE = "(uploaded)"


@dataclass
class ImportRecord:
    source_key: str
    log_folder_path: str
    relative_path: str
    filename: str
    imported_at: str
    via: str = "unknown"  # "sd_card" | "garmin_pilot" | "axis" | "aircraft_log" | "unknown"
    # Spec 02 v0.19 §5.7 (D12): the file's size and modified time when it
    # was last seen, so the pending-work check can tell an unchanged file
    # without reading it. Absent until a scan has seen the file.
    size: Optional[int] = None
    mtime_ms: Optional[int] = None
    # The physical file's own fingerprint when this import is one session of
    # a multi-session file (loader.log_units): source_key identifies the
    # session, file_key the bytes that hold it (what Drive stores and checks).
    file_key: Optional[str] = None
    recording: Optional[dict] = None  # Dynon session, row count and exact version

    @property
    def artifact_key(self) -> str:
        return self.file_key or self.source_key

    def to_dict(self) -> dict:
        d = {
            "source_key": self.source_key, "log_folder_path": self.log_folder_path,
            "relative_path": self.relative_path, "filename": self.filename,
            "imported_at": self.imported_at, "via": self.via,
        }
        if self.size is not None:
            d["size"], d["mtime_ms"] = self.size, self.mtime_ms
        if self.file_key is not None:
            d["file_key"] = self.file_key
        if self.recording:
            d["recording"] = self.recording
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "ImportRecord":
        return cls(
            source_key=d["source_key"], log_folder_path=d["log_folder_path"],
            relative_path=d["relative_path"], filename=d["filename"],
            imported_at=d["imported_at"], via=d.get("via", "unknown"),
            size=d.get("size"), mtime_ms=d.get("mtime_ms"), file_key=d.get("file_key"), recording=d.get("recording"),
        )


@dataclass
class FlightSources:
    flight_id: str
    imports: list[ImportRecord] = field(default_factory=list)
    duplicate_of: Optional[str] = None
    different_tail_number: Optional[str] = None
    # Not in Spec 02's §6.2 sketch verbatim, but the spec requires (§5.5)
    # that "missing" persist as durable state until the pilot explicitly
    # clears it — this is the field that state lives in, since sources.json
    # is already per-flight provenance. Cleared automatically if a rescan
    # re-finds one of this flight's fingerprints (that's the whole point of
    # fingerprint-based rematching, §5.7); the "persists until cleared"
    # guarantee in §5.5 is about the not-found case, not about refusing to
    # recognize a file that reappears.
    missing: bool = False
    # Loaded from analysis.json, never a second persisted selection.
    selected_key: Optional[str] = field(default=None, compare=False)
    # B2: a shorter SkyView download attached here before a conflicting
    # longer one arrived that it also begins. The attachment stands (it was
    # unambiguous when made); this records that it no longer is.
    # [{source_key, filename, conflicting_flight_id, conflicting_filename}]
    ambiguous_imports: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {
            "flight_id": self.flight_id, "imports": [i.to_dict() for i in self.imports],
            "missing": self.missing,
        }
        if self.duplicate_of is not None:
            d["duplicate_of"] = self.duplicate_of
        if self.different_tail_number is not None:
            d["different_tail_number"] = self.different_tail_number
        if self.ambiguous_imports:
            d["ambiguous_imports"] = self.ambiguous_imports
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "FlightSources":
        return cls(
            flight_id=d["flight_id"],
            imports=[ImportRecord.from_dict(i) for i in d.get("imports", [])],
            duplicate_of=d.get("duplicate_of"),
            different_tail_number=d.get("different_tail_number"),
            missing=d.get("missing", False),
            ambiguous_imports=list(d.get("ambiguous_imports", [])),
        )


@dataclass
class FleetSelection:
    # Membership is NOT a field here — deliberately (§5.1, §6.3). It's
    # whatever flights/ currently contains. The only thing this document
    # stores is the one real in-app selection: which known flights to
    # exclude from baselines, and why.
    excluded: list[dict] = field(default_factory=list)  # [{flight_id, reason}]
    baseline_config: dict = field(default_factory=lambda: dict(DEFAULT_BASELINE_CONFIG))

    def to_dict(self) -> dict:
        return {"excluded": self.excluded, "baseline_config": self.baseline_config}

    @classmethod
    def from_dict(cls, d: dict) -> "FleetSelection":
        # Spec 12 (Session B): a workspace persisted before Spec 12 has a
        # baseline_config with only the pre-Spec-12 keys — merge the new
        # defaults *under* it rather than defaulting the whole dict only
        # when it's empty, so an old workspace's selection.json gets the
        # new fields backfilled (recent_window_*, om_margin_fraction)
        # without silently dropping anything the pilot already set
        # (outlier_z_threshold, band_kind_by_metric, overrides).
        baseline_config = {**DEFAULT_BASELINE_CONFIG, **(d.get("baseline_config") or {})}
        return cls(excluded=d.get("excluded", []), baseline_config=baseline_config)


@dataclass
class AppSettings:
    units: str = "imperial"  # "imperial" | "metric"
    last_active_workspace_id: Optional[str] = None
    # User chart presets (Spec 07 §6.1 Q1) — app-level, not per-workspace:
    # a preset describes a way of looking at data, not a property of a
    # particular aircraft. flight_chart.last_preset_id is the only other
    # key in that dict for v0.1 (§6.5).
    chart_presets: list = field(default_factory=list)
    flight_chart: dict = field(default_factory=dict)
    # Spec 15 §6: the display theme, "dark" | "light" — the pilot's
    # preference, not the aircraft's, so app-level like units.
    theme: str = "dark"

    def to_dict(self) -> dict:
        return {
            "units": self.units, "last_active_workspace_id": self.last_active_workspace_id,
            "chart_presets": self.chart_presets, "flight_chart": self.flight_chart,
            "theme": self.theme,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "AppSettings":
        return cls(
            units=d.get("units", "imperial"), last_active_workspace_id=d.get("last_active_workspace_id"),
            chart_presets=d.get("chart_presets") or [], flight_chart=d.get("flight_chart") or {},
            theme=d.get("theme") if d.get("theme") in ("dark", "light") else "dark",
        )


@dataclass
class WorkspaceSettings:
    # anonymize_by_default: retired in Spec 02 v0.11 — anonymisation is a
    # per-export choice (§7.6); an older settings.json's key is ignored.
    active_engine_profile: str = ""
    last_view: Optional[dict] = None
    # Spec 02 v0.8 §5.6/§6.6: groups of aircraft_ident values the pilot
    # has confirmed are one aircraft, e.g. [["N117ZS", "N117Z"]]. Default
    # none — an older workspace's settings.json simply lacks the key.
    aircraft_aliases: list[list[str]] = field(default_factory=list)
    # Spec 12 §8.4/§8.3 (Session F): Trends' per-panel "Show detail
    # strips" state (panel id -> on/off) — plain settings plumbing, not
    # engine computation, but the one existing per-workspace store the
    # web already round-trips through (Session F report: app settings
    # vs. workspace settings).
    trends_detail_strips: dict[str, bool] = field(default_factory=dict)
    # Spec 02 v0.15 §6.6 / Spec 01 §6.5: raw general-purpose analog id →
    # registry channel id, e.g. {"gp_analog_7": "co_ppm"}. Set by the pilot
    # (Settings → Engine → Log channels); never pre-filled. A value may be
    # {"channel": "co_ppm", "ignore_value": 254} (Spec 14 v0.15 §5.3): one
    # sentinel that is not a reading.
    channel_assignments: dict = field(default_factory=dict)
    # Spec 16 §6 (D5): the Research inbox's three-position sensitivity,
    # "quiet" | "normal" | "curious" (Settings → Research). Only the user
    # changes it; the investigator may propose a change in a notebook.
    research_sensitivity: str = "normal"
    # Spec 09 v0.24 §12.5.5: the Events page's *Show filtered* control,
    # remembered per workspace; on by default.
    events_show_filtered: bool = True

    def to_dict(self) -> dict:
        d = {
            "active_engine_profile": self.active_engine_profile,
        }
        if self.last_view is not None:
            d["last_view"] = self.last_view
        if self.aircraft_aliases:
            d["aircraft_aliases"] = self.aircraft_aliases
        if self.trends_detail_strips:
            d["trends_detail_strips"] = self.trends_detail_strips
        if self.channel_assignments:
            d["channel_assignments"] = self.channel_assignments
        if self.research_sensitivity != "normal":
            d["research_sensitivity"] = self.research_sensitivity
        if not self.events_show_filtered:
            d["events_show_filtered"] = False
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "WorkspaceSettings":
        return cls(
            active_engine_profile=d.get("active_engine_profile", ""),
            last_view=d.get("last_view"),
            aircraft_aliases=d.get("aircraft_aliases") or [],
            trends_detail_strips=d.get("trends_detail_strips") or {},
            channel_assignments=d.get("channel_assignments") or {},
            research_sensitivity=d.get("research_sensitivity") if d.get("research_sensitivity") in
            ("quiet", "normal", "curious") else "normal",
            events_show_filtered=d.get("events_show_filtered") is not False,
        )


@dataclass
class ScanResult:
    """What changed in one scan — not persisted, just returned for a host
    (CLI/server) to report to the pilot."""
    new_flight_ids: list[str] = field(default_factory=list)
    rematched_flight_ids: list[str] = field(default_factory=list)  # moved/renamed, or a new export path found
    now_missing_flight_ids: list[str] = field(default_factory=list)
    recovered_flight_ids: list[str] = field(default_factory=list)  # were missing, found again
    unreachable_folders: list[str] = field(default_factory=list)
    excluded: list[dict] = field(default_factory=list)  # duplicate exports dropped this scan (Spec 01 §6.2)
    reanalyzed_flight_ids: list[str] = field(default_factory=list)  # stale engine_version, re-run for real
    # Ground session / short flight / corrupt log, newly recorded to
    # exclusions.json this scan (Spec 02 §5.11) — never became a
    # flight_id at all, so
    # keyed by filename, not flight_id like the fields above.
    auto_excluded: list[dict] = field(default_factory=list)
    # Spec 03 v0.17 §5.1 — what's waiting for consent after a scan run with
    # analysis deferred (or restricted): logs found but not analysed, and
    # flights whose stored analysis predates the running engine.
    pending_new_logs: list[dict] = field(default_factory=list)
    pending_reanalysis_flight_ids: list[str] = field(default_factory=list)
    # Spec 03 §5.1 "Unreadable": logs this scan couldn't read or analyse,
    # {filename, reason} — recorded in unreadable.json, never silently skipped.
    unreadable: list[dict] = field(default_factory=list)
    # B2: SkyView imports whose attachment became ambiguous this scan
    # (flag_ambiguous) — {flight_id, filename, conflicting_flight_id,
    # conflicting_filename}.
    ambiguous_recordings: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ambiguous_recordings": self.ambiguous_recordings,
            "unreadable": self.unreadable,
            "new_flight_ids": self.new_flight_ids,
            "rematched_flight_ids": self.rematched_flight_ids,
            "now_missing_flight_ids": self.now_missing_flight_ids,
            "recovered_flight_ids": self.recovered_flight_ids,
            "unreachable_folders": self.unreachable_folders,
            "excluded": self.excluded,
            "reanalyzed_flight_ids": self.reanalyzed_flight_ids,
            "auto_excluded": self.auto_excluded,
            "pending_new_logs": self.pending_new_logs,
            "pending_reanalysis_flight_ids": self.pending_reanalysis_flight_ids,
        }


# ── Registry (app-level, §5.2, §6.7) ─────────────────────────────────────────

def load_registry(registry_path: Path) -> WorkspaceRegistry:
    if not registry_path.exists():
        return WorkspaceRegistry()
    return WorkspaceRegistry.from_dict(json.loads(registry_path.read_text()))


def save_registry(registry_path: Path, registry: WorkspaceRegistry) -> None:
    _write_json(registry_path, registry.to_dict())


def _touch_registry_entry(registry_path: Path, workspace_id: str, **updates) -> None:
    registry = load_registry(registry_path)
    for w in registry.workspaces:
        if w.id == workspace_id:
            for k, v in updates.items():
                setattr(w, k, v)
            save_registry(registry_path, registry)
            return


def resolve_workspace_ref(ref: str, registry_path: Path, workspaces_root: Path) -> Path:
    """
    Spec 01 v0.6 §7.1 (Q10): a registered name or id (registry lookup)
    or a literal path (existing behavior, unchanged, for a
    developer-checkout invocation that predates the registry). Registry
    lookup is tried first; a literal path that happens to collide with a
    registered workspace's name is not a realistic case worth guarding
    against separately.
    """
    registry = load_registry(registry_path)
    for w in registry.workspaces:
        if ref == w.id or ref == w.name:
            return workspaces_root / w.id
    return Path(ref)


# ── Workspace creation ────────────────────────────────────────────────────────

def create_workspace(
    registry_path: Path,
    workspaces_root: Path,
    name: str,
    engine_model: str,
    primary_tail_number: Optional[str] = None,
    aircraft_id: Optional[str] = None,
    aircraft_fields: Optional[dict] = None,
) -> WorkspaceManifest:
    """
    Spec 02 §5.2/§5.3/§6.1. `engine_model` is required and locked here —
    there is no operation anywhere in this module that changes it after
    creation. That's by construction (§5.6), not an oversight: a pilot
    with two engine types has two workspaces.

    The per-workspace directory is named by `id`, not `name` (the name is
    pilot-chosen and renamable, per §6.1's "kept in sync" — the spec's
    §5.3 tree diagram uses `<workspace_id>`, and §5.8's own summary table
    loosely writes `<name>`; this follows the former since ids are stable
    and filesystem-safe and names aren't guaranteed to be either).
    """
    check_engine_model(engine_model)
    if not name or not name.strip():
        raise ValueError("Workspace name cannot be empty.")

    registry = load_registry(registry_path)
    if any(w.name == name for w in registry.workspaces):
        raise ValueError(f"A workspace named {name!r} already exists.")

    ws_id = _new_id("ws")
    now = _now()
    entry = WorkspaceRegistryEntry(
        id=ws_id, name=name, engine_model=engine_model, primary_tail_number=primary_tail_number,
        created_at=now, last_opened_at=now, log_folder_count=0, flight_count=0,
    )
    registry.workspaces.append(entry)
    save_registry(registry_path, registry)

    manifest = WorkspaceManifest(
        id=ws_id, name=name, engine_model=engine_model, primary_tail_number=primary_tail_number,
        log_folders=[], created_at=now, updated_at=now, engine_version_seen=[], flight_count=0,
    )
    ws_dir = workspaces_root / ws_id
    (ws_dir / "flights").mkdir(parents=True, exist_ok=True)
    (ws_dir / "fleet").mkdir(parents=True, exist_ok=True)
    (ws_dir / "rules").mkdir(parents=True, exist_ok=True)
    save_manifest(ws_dir, manifest)
    save_selection(ws_dir, FleetSelection())
    save_workspace_settings(ws_dir, WorkspaceSettings(active_engine_profile=engine_model))
    # Spec 16 D10: every workspace belongs to an aircraft.
    from . import aircraft as _aircraft
    root = registry_path.parent
    _aircraft.ensure(root)
    ac = _aircraft.for_new_workspace(root, engine_model, aircraft_id, aircraft_fields)
    _aircraft.assign(root, ws_id, ac["id"])
    return manifest


def delete_workspace(registry_path: Path, workspaces_root: Path, workspace_id: str) -> None:
    """
    Permanently remove a workspace: its registry entry and its entire
    on-disk directory (flights/, fleet/, rules/, manifest, settings,
    exclusions.json — everything derived from it). There is no undo.

    This function itself doesn't ask for confirmation — that's the
    caller's job (server.py's op_delete_workspace, and ultimately the
    UI's "type DELETE to confirm" control). By the time this runs, the
    decision has already been made.
    """
    registry = load_registry(registry_path)
    if not any(w.id == workspace_id for w in registry.workspaces):
        raise ValueError(f"no workspace {workspace_id!r}")
    registry.workspaces = [w for w in registry.workspaces if w.id != workspace_id]
    save_registry(registry_path, registry)
    from . import aircraft as _aircraft
    _aircraft.unassign(registry_path.parent, workspace_id)

    app_settings = load_app_settings(registry_path)
    if app_settings.last_active_workspace_id == workspace_id:
        app_settings.last_active_workspace_id = None
        save_app_settings(registry_path, app_settings)

    ws_dir = workspaces_root / workspace_id
    if ws_dir.exists():
        shutil.rmtree(ws_dir)


def list_workspaces(registry_path: Path) -> list[WorkspaceRegistryEntry]:
    return load_registry(registry_path).workspaces


def add_log_folder(ws_dir: Path, folder_path: str, registry_path: Optional[Path] = None,
                   folder_id: Optional[str] = None) -> WorkspaceManifest:
    """Link a folder: by path (the host walks it), or — with `folder_id` —
    by display name only, for a folder whose listing and bytes the
    transport supplies (Spec 04 §9.3). No check is made here that the
    folder can be reached; the next scan sets `reachable`."""
    manifest = load_manifest(ws_dir)
    if folder_id is not None:
        if any(f.folder_id == folder_id for f in manifest.log_folders):
            return manifest
    elif any(f.path == folder_path and f.folder_id is None for f in manifest.log_folders):
        return manifest
    manifest.log_folders.append(LogFolder(path=folder_path, reachable=True, last_scanned_at=None, folder_id=folder_id))
    manifest.updated_at = _now()
    save_manifest(ws_dir, manifest)
    if registry_path is not None:
        _touch_registry_entry(registry_path, manifest.id, log_folder_count=len(manifest.log_folders))
    return manifest


# ── Per-workspace documents (§5.3, §6) ───────────────────────────────────────

def load_manifest(ws_dir: Path) -> WorkspaceManifest:
    manifest = WorkspaceManifest.from_dict(json.loads((ws_dir / "manifest.json").read_text()))
    check_engine_model(manifest.engine_model, manifest.name)
    return manifest


def save_manifest(ws_dir: Path, manifest: WorkspaceManifest) -> None:
    _write_json(ws_dir / "manifest.json", manifest.to_dict())


def load_sources(ws_dir: Path, flight_id: str) -> Optional[FlightSources]:
    f = ws_dir / "flights" / flight_id / "sources.json"
    if not f.exists():
        return None
    src = FlightSources.from_dict(json.loads(f.read_text()))
    if any(i.via == "dynon" for i in src.imports):
        fa = load_flight_analysis(ws_dir, flight_id)
        if fa and fa.source_keys:
            src.selected_key = fa.source_keys[0]
    return src


def save_sources(ws_dir: Path, sources: FlightSources) -> None:
    _write_json(ws_dir / "flights" / sources.flight_id / "sources.json", sources.to_dict())


def load_flight_analysis(ws_dir: Path, flight_id: str) -> Optional[FlightAnalysis]:
    f = ws_dir / "flights" / flight_id / "analysis.json"
    if not f.exists():
        return None
    return FlightAnalysis(**json.loads(f.read_text()))


# The engine's own documents in flights/<id>/; anything else there is an
# uploaded log's copy.
FLIGHT_DOCUMENTS = ("analysis.json", "sources.json", "ident.json")


def save_flight_analysis(ws_dir: Path, fa: FlightAnalysis) -> None:
    if "skyview_pressure" in fa.header:
        from . import aircraft_config
        with aircraft_config.LOCK:
            aircraft_config.evaluate(fa, aircraft_config.read(ws_dir))
            _write_json(ws_dir / "flights" / fa.flight_id / "analysis.json", fa.to_dict())
    else:
        _write_json(ws_dir / "flights" / fa.flight_id / "analysis.json", fa.to_dict())
    # Spec 16 §4.4: identification computed with the analysis (no second read).
    ident = getattr(fa, "ident", None)
    if ident:
        from . import flight_ident as _flight_ident
        _flight_ident.save(ws_dir, fa, ident)


def promote_recording(ws_dir, src, imp, fa):
    """Publish a verified extension after analysis. Keep the previous
    selection recoverable if a dependent per-flight write fails."""
    old = load_flight_analysis(ws_dir, src.flight_id)
    folder = ws_dir / "flights" / src.flight_id
    paths = [folder / name for name in FLIGHT_DOCUMENTS] + [ws_dir / "annotations.json"]
    before = {path: path.read_bytes() if path.exists() else None for path in paths}
    updated = FlightSources.from_dict(src.to_dict())
    if not any(i.source_key == imp.source_key for i in updated.imports):
        updated.imports.append(imp)
    updated.missing = False
    updated.selected_key = imp.source_key
    try:
        save_sources(ws_dir, updated)
        save_flight_analysis(ws_dir, fa)
        migrate_limit_annotations(ws_dir, old, fa)
    except Exception:
        for path, data in before.items():
            if data is None:
                path.unlink(missing_ok=True)
            elif not path.exists() or path.read_bytes() != data:
                path.write_bytes(data)
        raise
    return updated


def uploaded_import(content: bytes, filename: str, unit_key: str, via: str,
                    recording: Optional[dict] = None) -> "ImportRecord":
    """The import record of an uploaded log unit — a browser drop or a CLI
    import, both of which keep their own copy of the file. One session of
    a multi-session file (a Dynon log, loader.log_units) is kept as the
    whole file, under the file's own name; the record names the session.
    `recording`: the unit's version when the caller already has it."""
    base, session = split_session_name(filename)
    return ImportRecord(
        source_key=unit_key, log_folder_path=UPLOADED_SOURCE, relative_path=base,
        filename=filename, imported_at=_now(), via=via,
        file_key=_source_key(content) if session is not None else None,
        recording=(recording or dynon_version(content, filename)) if via == "dynon" else None,
    )


async def place_recording(ws_dir: Path, sources, content: bytes, imp: "ImportRecord", fid: str,
                          ambiguous: Optional[list] = None) -> tuple[str, str]:
    """Where an uploaded SkyView unit goes (B2): (flight id, "updated") when
    it verifiably extends a flight, (flight id, "duplicate") when a flight
    already holds it or a longer version of it, else (flight id, "new").
    The upload and the CLI decide this here, as the scan does, through
    match_recording."""
    existing = {k: src for k in list_flight_ids(ws_dir) if (src := load_sources(ws_dir, k)) is not None}
    fid, promote = await match_recording(ws_dir, sources, existing, fid, imp, content, ambiguous)
    if promote:
        return fid, "updated"
    if (ws_dir / "flights" / fid / "analysis.json").exists():
        return fid, "duplicate"
    return fid, "new"


def file_uploaded(ws_dir: Path, content: bytes, imp: "ImportRecord", fa) -> None:
    """Publish one analysed upload (a browser drop or a CLI import): keep its
    bytes in the flight's folder and record it — a new flight, an
    extension of one (promote_recording) or another import of one. A
    longer download with the same name never overwrites the previous
    version; if anything fails, nothing is published and the copy written
    for it (and a flight folder made for it) is removed (B04)."""
    d = ws_dir / "flights" / fa.flight_id
    created_dir = not d.exists()
    d.mkdir(parents=True, exist_ok=True)
    if imp.recording and (d / imp.relative_path).exists():
        imp.relative_path = f"{imp.artifact_key}.csv"
    kept = d / imp.relative_path
    created_file = not kept.exists()
    kept.write_bytes(content)
    try:
        existing = load_sources(ws_dir, fa.flight_id)
        if existing and imp.recording:
            promote_recording(ws_dir, existing, imp, fa)
        elif existing:
            existing.imports.append(imp)
            existing.missing = False
            save_sources(ws_dir, existing)
        else:
            save_sources(ws_dir, FlightSources(flight_id=fa.flight_id, imports=[imp]))
        if imp.recording and not existing:
            save_flight_analysis(ws_dir, fa)
    except Exception:
        if created_file:
            kept.unlink(missing_ok=True)
        if created_dir:
            shutil.rmtree(d, ignore_errors=True)
        raise


def uploaded_copies(ws_dir: Path, filename: str) -> list[Path]:
    """The workspace's own copies of an uploaded file (file_uploaded keeps
    each in the folder of a flight it produced). A skipped session of an
    uploaded SkyView file has no flight of its own, but its file's copy is
    kept with a sibling session's flight; this finds it by the file's name.
    Every copy is returned (a longer download is kept beside the earlier
    one); the caller picks the one whose recording matches."""
    base, _ = split_session_name(filename)
    out = []
    for fid in list_flight_ids(ws_dir):
        src = load_sources(ws_dir, fid)
        for imp in (src.imports if src else []):
            if imp.log_folder_path == UPLOADED_SOURCE and split_session_name(imp.filename)[0] == base:
                p = ws_dir / "flights" / fid / imp.relative_path
                if p.is_file() and p not in out:
                    out.append(p)
    return out


def list_flight_ids(ws_dir: Path) -> list[str]:
    flights_dir = ws_dir / "flights"
    if not flights_dir.is_dir():
        return []
    return sorted(p.name for p in flights_dir.iterdir() if p.is_dir())


def load_all_flight_analyses(ws_dir: Path) -> list[FlightAnalysis]:
    out = []
    for fid in list_flight_ids(ws_dir):
        fa = load_flight_analysis(ws_dir, fid)
        if fa is not None:
            out.append(fa)
    return out


def remove_missing_flight(ws_dir: Path, flight_id: str) -> bool:
    """
    The pilot's explicit "Remove missing flights" action (§5.5) — the
    only way a Missing flight ever leaves the workspace. Refuses to
    remove a flight that isn't currently flagged missing, since this
    isn't a general delete operation.
    """
    sources = load_sources(ws_dir, flight_id)
    if sources is None or not sources.missing:
        return False
    from .aircraft_config import forget
    forget(ws_dir, {flight_id})
    shutil.rmtree(ws_dir / "flights" / flight_id)
    return True


def remove_flight(ws_dir: Path, flight_id: str) -> bool:
    """
    General "take this flight out of the workspace" — unlike
    remove_missing_flight, works regardless of current status. Also drops
    any FleetSelection.excluded entry for it so a stale exclusion doesn't
    linger pointing at nothing. Deliberately does NOT touch the source log
    file itself: if it's still sitting in a reachable log_folders entry,
    the rescan the caller runs right after (server.py's op_remove_flight)
    will find it again under the same fingerprint-derived flight_id and
    bring it right back — that's a feature, not a bug, since it means
    "remove" only sticks for flights whose source is actually gone from
    every watched folder (or was never in one, e.g. uploaded).
    """
    d = ws_dir / "flights" / flight_id
    if not d.is_dir():
        return False
    from .aircraft_config import forget
    forget(ws_dir, {flight_id})
    shutil.rmtree(d)
    selection = load_selection(ws_dir)
    before = len(selection.excluded)
    selection.excluded = [e for e in selection.excluded if e["flight_id"] != flight_id]
    if len(selection.excluded) != before:
        save_selection(ws_dir, selection)
    return True


def remove_flights(ws_dir: Path, flight_ids: list[str]) -> list[str]:
    """Bulk form of remove_flight — one FleetSelection load/save instead
    of one per flight, since a multi-select removal is exactly the kind
    of batch where that difference is visible."""
    ids = set(flight_ids)
    removed = []
    for fid in ids:
        d = ws_dir / "flights" / fid
        if not d.is_dir():
            continue
        shutil.rmtree(d)
        removed.append(fid)
    if removed:
        from .aircraft_config import forget
        forget(ws_dir, set(removed))
        selection = load_selection(ws_dir)
        before = len(selection.excluded)
        selection.excluded = [e for e in selection.excluded if e["flight_id"] not in ids]
        if len(selection.excluded) != before:
            save_selection(ws_dir, selection)
    return removed


def load_selection(ws_dir: Path) -> FleetSelection:
    f = ws_dir / "fleet" / "selection.json"
    if not f.exists():
        return FleetSelection()
    return FleetSelection.from_dict(json.loads(f.read_text()))


def save_selection(ws_dir: Path, selection: FleetSelection) -> None:
    _write_json(ws_dir / "fleet" / "selection.json", selection.to_dict())


def exclude_flight(ws_dir: Path, flight_id: str, reason: str) -> FleetSelection:
    selection = load_selection(ws_dir)
    if not any(e["flight_id"] == flight_id for e in selection.excluded):
        selection.excluded.append({"flight_id": flight_id, "reason": reason})
        save_selection(ws_dir, selection)
    return selection


def include_flight(ws_dir: Path, flight_id: str) -> FleetSelection:
    """Undo exclude_flight — drop flight_id from the exclusion list."""
    selection = load_selection(ws_dir)
    before = len(selection.excluded)
    selection.excluded = [e for e in selection.excluded if e["flight_id"] != flight_id]
    if len(selection.excluded) != before:
        save_selection(ws_dir, selection)
    return selection


def update_baseline_config(ws_dir: Path, baseline_config: dict) -> FleetSelection:
    """
    Spec 01 §8.4 v0.8 / Spec 03 §5.5: the rule playground's other document
    — outlier_z_threshold and its per-metric overrides live in
    FleetSelection, not rules/active.json (see load_workspace_rules).
    Caller (server.py's op_save_baseline_config) rebuilds the fleet right
    after, since this value feeds update_fleet's outliers(), not just
    evaluate_insights.
    """
    selection = load_selection(ws_dir)
    selection.baseline_config = baseline_config
    save_selection(ws_dir, selection)
    return selection


def set_reference(
    ws_dir: Path, metric_id: str, flight_ids: list[str], label: Optional[str] = None,
) -> FleetSelection:
    """
    Spec 12 §5.7/§11.3: pin `metric_id`'s shift reference to a frozen
    flight_ids membership — statistics recompute from current analyses
    and honour exclusions on the next update_fleet, they just stop
    rolling. Saved regardless of size; a reference below n_min after
    exclusions is caught at update_fleet time (REFERENCE_LOW_N, reverts
    to rolling) rather than rejected here (R2.1: "still saved").
    """
    selection = load_selection(ws_dir)
    pinned = dict(selection.baseline_config.get("pinned_references") or {})
    entry = {"flight_ids": list(flight_ids), "set_at": datetime.now(timezone.utc).isoformat()}
    if label:
        entry["label"] = label
    pinned[metric_id] = entry
    selection.baseline_config = {**selection.baseline_config, "pinned_references": pinned}
    save_selection(ws_dir, selection)
    return selection


def clear_reference(ws_dir: Path, metric_id: str) -> FleetSelection:
    """
    Unpin `metric_id`'s reference. Unlike `set_reference` (which only
    writes the pin for whenever the *next* update_fleet happens to run),
    this rebuilds the fleet immediately — Spec 12 §5.7.1 item 4 needs an
    event that stops qualifying *as a direct result of this unpin* to
    close with `cleared_by: "unpin"` at the moment it actually happens,
    not retroactively guessed at from some later, unrelated rebuild that
    wouldn't otherwise know why the event closed.
    """
    selection = load_selection(ws_dir)
    pinned = dict(selection.baseline_config.get("pinned_references") or {})
    if pinned.pop(metric_id, None) is not None:
        selection.baseline_config = {**selection.baseline_config, "pinned_references": pinned}
        save_selection(ws_dir, selection)
        rebuild_fleet(ws_dir, cleared_by_unpin=metric_id)
    return selection


def _row_names(fleet: FleetAnalysis, metric_id: str) -> bool:
    return any(metric_id in (row.get("members") or [row["metric_id"]]) for row in fleet.change_summary)


def preview_clear_reference(ws_dir: Path, metric_id: str) -> dict:
    """
    Spec 12 §5.7.1 item 5: whether unpinning `metric_id` would change its
    change_summary membership — computed by rebuilding the fleet with
    the pin hypothetically removed, same inputs `rebuild_fleet` uses,
    without writing anything (no call to `save_selection`/`save_fleet_analysis`).
    `currently_in_summary` reflects the *persisted* pinned state (today's
    fleet, rebuilt fresh rather than read from cache, so a stale cache
    can't make the two sides of the comparison disagree).
    """
    selection = load_selection(ws_dir)
    excluded_ids = {e["flight_id"] for e in selection.excluded}
    included = [fa for fa in load_all_flight_analyses(ws_dir) if fa.flight_id not in excluded_ids]
    engine_config = load_engine_config(load_manifest(ws_dir).engine_model)
    filters = load_filters(ws_dir)["filters"]

    current_fleet = update_fleet(
        included, excluded=selection.excluded, baseline_config=selection.baseline_config,
        engine_config=engine_config, filters=filters,
    )
    pinned = dict(selection.baseline_config.get("pinned_references") or {})
    pinned.pop(metric_id, None)
    hypothetical_config = {**selection.baseline_config, "pinned_references": pinned}
    hypothetical_fleet = update_fleet(
        included, excluded=selection.excluded, baseline_config=hypothetical_config,
        engine_config=engine_config, filters=filters,
    )

    currently = _row_names(current_fleet, metric_id)
    after = _row_names(hypothetical_fleet, metric_id)
    return {"currently_in_summary": currently, "would_be_in_summary": after, "changes": currently != after}


def load_fleet_analysis(ws_dir: Path) -> Optional[FleetAnalysis]:
    f = ws_dir / "fleet" / "analysis.json"
    if not f.exists():
        return None
    return FleetAnalysis(**json.loads(f.read_text()))


def save_fleet_analysis(ws_dir: Path, fleet: FleetAnalysis) -> None:
    _write_json(ws_dir / "fleet" / "analysis.json", fleet.to_dict())


# Spec 12 §6: fleet/shift_history.json, alongside selection.json (Spec 02
# §6.3) — not yet itself documented there (out of this task's scope; only
# Spec 10 §5.2 is the one spec edit requested — see report).

def load_shift_history(ws_dir: Path) -> list[dict]:
    f = ws_dir / "fleet" / "shift_history.json"
    if not f.exists():
        return []
    return json.loads(f.read_text())


def save_shift_history(ws_dir: Path, events: list[dict]) -> None:
    _write_json(ws_dir / "fleet" / "shift_history.json", events)


def _shift_event_kind(fleet: FleetAnalysis, row: dict) -> str:
    """The event kind for a change_summary row — the union of om_margin/
    filter_edge across every member for a coupled row (Session B D4:
    "level crossings still override" applies panel-wide), else the one
    metric's own level, else (Spec 12 §5.8) `frequency` when the row's
    event frequency qualified rather than its shift_z — a limit panel's
    `peak_excess` has no shift at all in the "rare" case (§9.3), so
    `shift` is read defensively here. `row` always qualifies
    (change_summary only contains qualifying rows), so this always
    resolves to a real kind."""
    members = row.get("members") or [row["metric_id"]]
    levels = [((fleet.metrics[m].get("shift") or {}).get("level") or {}) for m in members]
    if any(l.get("om_margin") for l in levels):
        return "om_margin"
    if any(l.get("filter_edge") for l in levels):
        return "filter_edge"
    if any((fleet.metrics[m].get("frequency") or {}).get("qualifies") for m in members):
        return "frequency"
    return "shift"


def update_shift_history(
    ws_dir: Path, fleet: FleetAnalysis, cleared_by_unpin: Optional[str] = None,
) -> list[dict]:
    """
    Spec 12 §6, extended by v0.3 §7.1/D4 (Session B R3b.3): compares
    `fleet.change_summary` (already one row per coupled panel, not per
    member) against the metric's/panel's last recorded state, opening
    or closing an event. An event's identity is its panel for a coupled
    row, else its metric_id — matching change_summary's own grouping,
    so a coupled panel never produces more than one open event between
    its members. A coupled event additionally carries `members` (ids)
    and `member_detail` (each member's own shift_z/direction at open
    time) — a snapshot, since the live members' current shift will have
    moved on by the time this history is read. Append-only except user
    deletion (delete_shift_event); re-running update_fleet with no
    qualify/clear transition appends nothing.

    `cleared_by_unpin` (Spec 12 §5.7.1 item 4): the metric id `clear_reference`
    just unpinned, passed through only on the one rebuild it triggers
    itself — any event that closes *in this same call* for that metric
    (or, for a coupled row, has it among `members`) was closed by the
    unpin, not by the window simply rolling on, and is tagged
    `cleared_by: "unpin"` so the history doesn't read as a recovery.
    """
    history = load_shift_history(ws_dir)
    open_by_key = {(ev.get("panel") or ev["metric_id"]): ev for ev in history if "cleared_at" not in ev}

    now = datetime.now(timezone.utc).isoformat()
    changed = False
    current_keys: set = set()
    for row in fleet.change_summary:
        metric_id = row["metric_id"]
        entry = fleet.metrics[metric_id]
        # Spec 12 §9.3 "rare": a limit's peak_excess can qualify on
        # frequency alone with no shift of its own (too few sparse
        # points for its own window) — fall back to the full-coverage
        # counterpart's window (time_above_pct for peak_excess; every
        # other metric is already its own counterpart) for the window
        # this event opened in.
        shift = entry.get("shift") or fleet.metrics[full_coverage_counterpart(metric_id)]["shift"]
        key = row.get("panel") or metric_id
        current_keys.add(key)
        if key in open_by_key:
            continue
        event = {
            "id": str(uuid.uuid4()), "metric_id": metric_id, "detected_at": now,
            "kind": _shift_event_kind(fleet, row),
            "window": {
                "flight_ids": shift["recent"]["flight_ids"],
                "hours_from": shift["recent"]["hours_from"], "hours_to": shift["recent"]["hours_to"],
            },
            "shift_z": entry["shift"]["shift_z"] if entry.get("shift") else None,
            "direction": shift["direction"], "comparison": shift["comparison"],
            "reference": {
                "kind": shift["reference"]["kind"], "n": shift["reference"]["n"],
                "hours_from": shift["reference"].get("hours_from"), "hours_to": shift["reference"].get("hours_to"),
            },
        }
        if entry.get("frequency") is not None:
            event["frequency"] = entry["frequency"]
        if "panel" in row:
            event["panel"] = row["panel"]
            event["members"] = row["members"]
            event["member_detail"] = {
                m: {"shift_z": fleet.metrics[m]["shift"]["shift_z"], "direction": fleet.metrics[m]["shift"]["direction"]}
                for m in row["members"]
            }
        history.append(event)
        changed = True

    for ev in history:
        key = ev.get("panel") or ev["metric_id"]
        if "cleared_at" not in ev and key not in current_keys:
            ev["cleared_at"] = now
            entry = fleet.metrics.get(ev["metric_id"], {})
            ev["cleared_engine_hours"] = max(
                (p["x"] for p in entry.get("points", []) if p.get("x") is not None), default=None)
            if cleared_by_unpin is not None and cleared_by_unpin in (ev.get("members") or [ev["metric_id"]]):
                ev["cleared_by"] = "unpin"
            changed = True

    if changed:
        save_shift_history(ws_dir, history)
    return history


def delete_shift_event(ws_dir: Path, event_id: str) -> list[dict]:
    """User deletion (Spec 12 §11.3 `delete_shift_event`) — the one
    exception to the log's append-only rule."""
    history = load_shift_history(ws_dir)
    filtered = [ev for ev in history if ev.get("id") != event_id]
    if len(filtered) != len(history):
        save_shift_history(ws_dir, filtered)
    return filtered


def fleet_for_exclusions(ws_dir: Path, excluded: list[dict], baseline_config: Optional[dict] = None,
                         engine_config: Optional[dict] = None) -> FleetAnalysis:
    """The workspace fleet as it would be with exactly `excluded` left out
    — nothing saved, no shift history. rebuild_fleet's own computation,
    and the Spec 14 §7.1 exclude/include preview's (v0.6). A
    `baseline_config` replaces the stored one (a changed setting's live
    effect, Spec 14 v0.13). `engine_config` stands in for the manifest's
    engine where a workspace has none (one only the CLI has written)."""
    selection = load_selection(ws_dir)
    excluded_ids = {e["flight_id"] for e in excluded}
    included = [fa for fa in load_all_flight_analyses(ws_dir) if fa.flight_id not in excluded_ids]
    return update_fleet(
        included, excluded=excluded,
        baseline_config=baseline_config if baseline_config is not None else selection.baseline_config,
        engine_config=engine_config if engine_config is not None
        else load_engine_config(load_manifest(ws_dir).engine_model),
        filters=load_filters(ws_dir)["filters"],
    )


def rebuild_fleet(ws_dir: Path, cleared_by_unpin: Optional[str] = None) -> FleetAnalysis:
    """
    Spec 01 `update_fleet`, scoped to this workspace: every flight in
    flights/ *except* the ones FleetSelection.excluded names — Missing
    flights are NOT excluded from this (§5.5: their baseline contribution
    stays unchanged while missing; only an explicit exclusion removes a
    flight from the fleet).

    `cleared_by_unpin` (Spec 12 §5.7.1 item 4): passed straight through
    to `update_shift_history` — set only by `clear_reference`'s own
    rebuild, never by a plain `rebuild_fleet` call.
    """
    fleet = fleet_for_exclusions(ws_dir, load_selection(ws_dir).excluded)
    fleet.shift_history = update_shift_history(ws_dir, fleet, cleared_by_unpin=cleared_by_unpin)
    save_fleet_analysis(ws_dir, fleet)
    return fleet


# ── Rule playground (Spec 02 §6.4, Spec 03 §5.5) ────────────────────────────
# rules/active.json is one half of the playground's "one editor, two
# documents" — threshold/condition/n_min live here; outlier_z_threshold
# lives in FleetSelection.baseline_config (update_baseline_config, above).
# "Edits there never touch the shipped insight_rules.json" (Spec 03 §5.5
# principle 5) — active.json is a per-workspace working copy, present only
# once a pilot has actually changed something.

def load_workspace_rules(ws_dir: Path, shipped_rules: dict) -> dict:
    f = ws_dir / "rules" / "active.json"
    if f.exists():
        rules = json.loads(f.read_text())
        rules = upgrade_limit_refs(rules)
        rules = upgrade_to_limit_refs(rules)
        rules = upgrade_phase_a_rules(rules)
        rules = upgrade_map_condition(rules)
        rules = upgrade_cas_events(rules)
        return rules
    return shipped_rules


# Spec 09 §10.2 (rules v1.3): threshold triggers name a profile limit
# instead of carrying its number. A workspace copy saved before then
# still says e.g. `"limit": 248` on oil_temp_peak — which was always
# oil_temp_max, and wrong for a 915iS (266°F).
_LEGACY_THRESHOLD_LIMIT_REFS = {
    "oil_temp_peak": "oil_temp_max",
    "coolant_temp_peak": "coolant_temp_max",
    "overboost_time": "overboost",
}


def upgrade_limit_refs(rules: dict) -> dict:
    """Rewrite legacy numeric threshold triggers to `limit_ref`, in memory
    (the file itself is left as the pilot saved it until next saved)."""
    for topic_id, ref in _LEGACY_THRESHOLD_LIMIT_REFS.items():
        topic = (rules.get("rules") or {}).get(topic_id)
        if not isinstance(topic, dict):
            continue
        for trig in topic.get("triggers") or []:
            if isinstance(trig, dict) and trig.get("type") == "threshold" and "limit_ref" not in trig and "limit" in trig:
                trig.pop("limit")
                trig.pop("unit", None)
                trig["limit_ref"] = ref
    return rules


# Spec 10 §4.1 (Spec 09 §10.2, v0.13): oil_temp_peak, coolant_temp_peak and
# overboost_time used to reference their limit via a `threshold` trigger's
# `limit_ref`; now it's a rule-level `limit_refs` list and none of the
# three has a threshold trigger any more.
_LIMIT_REFS_TOPICS = ("oil_temp_peak", "coolant_temp_peak", "overboost_time")


def upgrade_to_limit_refs(rules: dict) -> dict:
    """
    Move a `threshold` + `limit_ref` trigger on oil_temp_peak /
    coolant_temp_peak / overboost_time to the rule-level `limit_refs`
    field, in memory (the file itself is left as the pilot saved it until
    next saved) — the same pattern as `upgrade_limit_refs`, one level up.
    A rule set that already has `limit_refs` is left alone.
    """
    for topic_id in _LIMIT_REFS_TOPICS:
        topic = (rules.get("rules") or {}).get(topic_id)
        if not isinstance(topic, dict) or topic.get("limit_refs"):
            continue
        triggers = topic.get("triggers") or []
        trig = next(
            (t for t in triggers if isinstance(t, dict) and t.get("type") == "threshold" and t.get("limit_ref")),
            None,
        )
        if trig is None:
            continue
        topic["limit_refs"] = [trig["limit_ref"]]
        topic["triggers"] = [t for t in triggers if t is not trig]
        warnings.warn(
            f"Workspace rules/active.json had a 'threshold'+'limit_ref' trigger on '{topic_id}' — "
            f"moved to the rule-level 'limit_refs' field (Spec 10 §4.1).",
        )
    return rules


# Spec 10 Phase A: these topics no longer exist (D1, D3, Q4 — their
# metrics/baselines may still exist, but the rule and the topic function
# are gone, so a rule block for them is meaningless, not just inert).
_PHASE_A_REMOVED_TOPICS = ("oil_coolant_ratio", "egt4_elevation", "flight_phase_mix", "cruise_efficiency", "cruise_fuel_flow")


def upgrade_phase_a_rules(rules: dict) -> dict:
    """
    A workspace's rules/active.json saved before Spec 10 Phase A may still
    carry rule blocks for removed topics, or the old insight-raising shape
    for cylinder_rank/climb_thermal_rate. Upgraded in memory (the file
    itself is left as the pilot saved it until next saved) — each change
    is reported with warnings.warn, never applied silently.
    """
    topics = rules.get("rules")
    if not isinstance(topics, dict):
        return rules

    for topic_id in _PHASE_A_REMOVED_TOPICS:
        if topic_id in topics:
            topics.pop(topic_id)
            warnings.warn(
                f"Workspace rules/active.json had a '{topic_id}' rule block — that topic "
                f"was removed (Spec 10 Phase A). Dropped on load.",
            )

    cylinder_rank = topics.get("cylinder_rank")
    if isinstance(cylinder_rank, dict) and (cylinder_rank.get("enabled") is not False or "triggers" in cylinder_rank):
        old_trigger = next(
            (t for t in cylinder_rank.get("triggers", []) if isinstance(t, dict) and t.get("type") == "threshold"),
            {},
        )
        topics["cylinder_rank"] = {
            "enabled": False,
            "_comment": "Retired as an insight (Spec 10 D4): egt_cyl_deviation fires first "
                        "on the same event. Rank stays as context — see Spec 08 §6.",
            "margin_min_f": old_trigger.get("margin_min_f", cylinder_rank.get("margin_min_f", 15)),
            "consecutive_flights": old_trigger.get("consecutive_flights", cylinder_rank.get("consecutive_flights", 2)),
        }
        warnings.warn(
            "Workspace rules/active.json had cylinder_rank enabled as an insight — "
            "forced to the new context-only shape (Spec 10 D4).",
        )

    climb = topics.get("climb_thermal_rate")
    if isinstance(climb, dict) and climb.get("enabled") is not False:
        climb["enabled"] = False
        climb.setdefault(
            "_comment",
            "Research (Spec 10 D2): fails A7; metrics still computed for research. Not shown to casual users.",
        )
        warnings.warn(
            "Workspace rules/active.json had climb_thermal_rate enabled — "
            "forced to disabled (Research status, Spec 10 D2).",
        )

    return rules


def upgrade_map_condition(rules: dict) -> dict:
    """
    Spec 10 §6.1/D5 (rules v1.7): map_at_takeoff's threshold trigger used
    to be `condition: "vs_om_expected"` with a fixed `tolerance_hpa`; now
    it's `condition: "vs_personal_model"` with a `z` multiplier on the
    leave-one-out fit's residual standard error. Upgraded in memory (the
    file itself is left as the pilot saved it until next saved) — the
    same pattern as upgrade_limit_refs, one trigger field over.
    """
    topic = (rules.get("rules") or {}).get("map_at_takeoff")
    if not isinstance(topic, dict):
        return rules
    for trig in topic.get("triggers") or []:
        if isinstance(trig, dict) and trig.get("condition") == "vs_om_expected":
            trig.pop("tolerance_hpa", None)
            trig["condition"] = "vs_personal_model"
            trig.setdefault("z", 2.0)
            warnings.warn(
                "Workspace rules/active.json had map_at_takeoff's 'vs_om_expected'+'tolerance_hpa' "
                "trigger — upgraded to 'vs_personal_model'+'z' (Spec 10 §6.1/D5).",
            )
    return rules


def upgrade_cas_events(rules: dict) -> dict:
    """
    Spec 01 v0.21 / Spec 10 D19 (rules v1.8): engine_ecu_inflight no longer
    fires (its GROUND/IN_FLIGHT runs are CAS events owned by
    limit_exceedances), so its trigger goes; limit_exceedances gains the
    `cas` display-label entry. Upgraded in memory, like the others.
    """
    r = rules.get("rules") or {}
    ecu = r.get("engine_ecu_inflight")
    if isinstance(ecu, dict) and ecu.get("triggers"):
        ecu["triggers"] = []
    lim = r.get("limit_exceedances")
    if isinstance(lim, dict):
        lim.setdefault("cas", {"severity": "watch"})
    return rules


def save_workspace_rules(ws_dir: Path, rules: dict) -> None:
    _write_json(ws_dir / "rules" / "active.json", rules)


def reset_workspace_rules(ws_dir: Path) -> None:
    """"Reset to shipped defaults" (Spec 03 §5.5) — deletes the working
    copy rather than writing the shipped rules back verbatim, so
    load_workspace_rules's fallback is the one place "what's shipped"
    is ever read from."""
    f = ws_dir / "rules" / "active.json"
    if f.exists():
        f.unlink()


def load_app_settings(registry_path: Path) -> AppSettings:
    f = registry_path.parent / "settings.json"
    if not f.exists():
        return AppSettings()
    return AppSettings.from_dict(json.loads(f.read_text()))


def save_app_settings(registry_path: Path, settings: AppSettings) -> None:
    _write_json(registry_path.parent / "settings.json", settings.to_dict())


def load_workspace_settings(ws_dir: Path) -> WorkspaceSettings:
    f = ws_dir / "settings.json"
    if not f.exists():
        return WorkspaceSettings()
    return WorkspaceSettings.from_dict(json.loads(f.read_text()))


def save_workspace_settings(ws_dir: Path, settings: WorkspaceSettings) -> None:
    _write_json(ws_dir / "settings.json", settings.to_dict())


# ── Scanning (§5.1, §5.4, §5.5, §5.6, §5.7) ─────────────────────────────────

async def find_log_file_by_name_async(manifest: WorkspaceManifest, filename: str, sources: Callable = DISK) -> Optional[LogRef]:
    """
    Best-effort: search every reachable log_folders entry for a file
    with this exact name. exclusions.json only ever records a filename
    (Spec 02 §6.8), never a path, so this is how a
    skipped log's own data (date, duration, etc.) gets found again for
    display — e.g. the Flights tab's Skipped list. None if the file
    isn't in any currently-reachable watched folder — as for an uploaded
    file, which never was; its kept copy, if any, is found by
    uploaded_copies instead (Spec 02 v0.31). A session
    of a Dynon file (`<file>#sNN`, loader.log_units) is found by its
    file's name; the caller loads it under the session's name.
    """
    target = split_session_name(filename)[0].lower()
    for lf in manifest.log_folders:
        source = sources(lf)
        for entry in (await source.alist()) or []:
            if entry.name.lower() == target:
                return LogRef(source, entry)
    return None


def find_log_file_by_name(*args, **kwargs):
    """`find_log_file_by_name_async` driven to the end at once — for disk sources
    (the server, the CLI); see log_sources.run_now."""
    return run_now(find_log_file_by_name_async(*args, **kwargs))


def head_is_current(recording: Optional[dict]) -> bool:
    """A stored version's lookup head is today's (RECORDING_VERSION)."""
    return bool(recording) and recording.get("v") == RECORDING_VERSION


def matches_import(data: bytes, imp: ImportRecord) -> bool:
    if imp.via != "dynon":
        return True
    if _source_key(data) != imp.artifact_key or unit_source_key(data, imp.filename) != imp.source_key:
        return False
    try:
        return not imp.recording or same_recording(dynon_version(data, imp.filename), imp.recording)
    except (ValueError, KeyError, IndexError):
        return False


async def read_import_async(ws_dir, fid, imp, sources, manifest=None):
    """Read the physical artifact and verify the bound logical selector."""
    if imp.log_folder_path == UPLOADED_SOURCE:
        try:
            data = uploaded_path(ws_dir, fid, imp).read_bytes()
        except OSError:
            return None
        return data if matches_import(data, imp) else None
    if manifest is None:
        try:
            manifest = load_manifest(ws_dir)
        except (OSError, ValueError):
            manifest = WorkspaceManifest(id="", name="", engine_model="")
    try:
        async with areading(sources(_folder_by_path(manifest, imp.log_folder_path)), imp.relative_path) as data:
            return data if matches_import(data, imp) else None
    except LogUnavailable:
        return None


async def read_source_bytes_async(ws_dir: Path, src: "FlightSources", sources: Callable = DISK) -> Optional[tuple[bytes, str]]:
    for imp in selected_imports(src):
        data = await read_import_async(ws_dir, src.flight_id, imp, sources)
        if data is not None:
            return data, imp.filename
    return None


async def flight_bytes_async(ws_dir: Path, fid: str, sources: Callable):
    src = load_sources(ws_dir, fid)
    if src and src.imports:
        return await read_source_bytes_async(ws_dir, src, sources)
    # Legacy CLI folders have no sources.json. A bare file is safe only
    # for a single recording, never guess a SkyView session by duration.
    d = ws_dir / "flights" / fid
    if d.is_dir():
        for p in d.iterdir():
            if p.is_file() and p.name not in FLIGHT_DOCUMENTS:
                data = p.read_bytes()
                if len(log_units(data, p.name)) == 1:
                    return data, p.name
    return None


async def match_recording(ws_dir, sources, existing, fid, incoming, data=None, ambiguous=None):
    """Return (workspace id, promote). The head is only a lookup hint.

    Existing IDs stay in place. A different download must agree through
    every row of the shorter version, including the interpretation context.
    Read at most one artifact at a time. No native frames are retained here.

    `ambiguous`, when given, collects (flight id, import) for every shorter
    download already attached to another flight that the incoming one also
    begins with (B2): the caller flags them once the incoming is filed.
    """
    incoming_fid = fid
    fid, promote = await _match_recording(ws_dir, sources, existing, fid, incoming, data)
    if ambiguous is not None:
        version = incoming.recording
        for old_id, src in existing.items():
            selected = analysed_import(src)
            if old_id == fid or not selected or selected.via != "dynon" or not selected.recording:
                continue
            if selected.recording["session"] != version["session"]:
                continue
            for imp in src.imports:
                r = imp.recording
                # The analysed import too: a flight that is only the beginning
                # of the incoming download, which also begins another flight.
                if not r or r["rows"] >= version["rows"] or \
                        any(a.get("source_key") == imp.source_key for a in src.ambiguous_imports):
                    continue
                if data is None:
                    data = await read_import_async(ws_dir, incoming_fid, incoming, sources)
                    if data is None:
                        return fid, promote
                if dynon_version(data, incoming.filename, r["rows"])["digest"] == r["digest"]:
                    ambiguous.append((old_id, imp))
    return fid, promote


def flag_ambiguous(ws_dir, src: "FlightSources", imp: "ImportRecord", conflicting_fid: str,
                   conflicting_filename: str) -> dict:
    """Record on a flight that one of its shorter SkyView imports is also
    the beginning of a conflicting download filed as another flight (B2).
    Nothing moves: the flag makes the ambiguity visible. Returns the entry."""
    entry = {"source_key": imp.source_key, "filename": imp.filename,
             "conflicting_flight_id": conflicting_fid, "conflicting_filename": conflicting_filename}
    if entry not in src.ambiguous_imports:
        src.ambiguous_imports.append(entry)
        save_sources(ws_dir, src)
    return {"flight_id": src.flight_id, **{k: v for k, v in entry.items() if k != "source_key"}}


async def _match_recording(ws_dir, sources, existing, fid, incoming, data=None):
    version = incoming.recording
    matches = []
    exact = []
    for old_id, src in existing.items():
        selected = analysed_import(src)
        if not selected or selected.via != "dynon":
            continue
        old = selected.recording
        if not head_is_current(old):
            # Pre-Stage B workspace, or a head from before B1. Never infer an
            # alias from a minute or ordinal: only verified original bytes
            # supply the evidence (read_import_async verifies rows and digest).
            original = data if data is not None and matches_import(data, selected) else (
                await read_import_async(ws_dir, old_id, selected, sources))
            if original is None:
                continue
            old = selected.recording = dynon_version(original, selected.filename)
            del original
            save_sources(ws_dir, src)
        if old["session"] != version["session"]:
            continue
        if same_recording(old, version):
            exact.append(old_id)
            continue
        if old["rows"] < version["rows"]:
            if data is None:
                data = await read_import_async(ws_dir, fid, incoming, sources)
            if data is not None and dynon_version(data, incoming.filename, old["rows"])["digest"] == old["digest"]:
                matches.append((old_id, True))
        elif old["rows"] > version["rows"]:
            got = await read_source_bytes_async(ws_dir, src, sources)
            if got and dynon_version(*got, count=version["rows"])["digest"] == version["digest"]:
                matches.append((old_id, False))
            del got
    if len(exact) == 1:
        return exact[0], False
    if not exact and len(matches) == 1:
        return matches[0]
    if fid in existing or matches or exact:
        # Divergent tails or several plausible parents. Keep a separate
        # version, never choose by listing order or row count alone.
        # A previously filed prefix may have been promoted in place. Its
        # digest-derived ID is then occupied even though no match was proven.
        digest = version["digest"]
        fid = _compute_flight_id(("dynon", digest, None))
        attempt = 0
        while fid in existing:
            attempt += 1
            fid = _compute_flight_id(("dynon", f"{digest}:{attempt}", None))
    return fid, False


def read_source_bytes(*args, **kwargs):
    """`read_source_bytes_async` driven to the end at once — for disk sources
    (the server, the CLI); see log_sources.run_now."""
    return run_now(read_source_bytes_async(*args, **kwargs))


# ── Unreadable logs (Spec 02 §5.11.2, Spec 03 §5.1 "Unreadable") ─────────────
# A log the scan couldn't read or analyse is recorded here, keyed by its
# source_key, with the reason — never an exclusions.json entry (it isn't a
# decision about a flight), and never left looking like it is waiting for
# analysis. An entry recorded by an older engine is retried (a newer engine
# may read the format); a changed file has a new source_key and is retried.

_UNREADABLE_FILE = "unreadable.json"


def load_unreadable(ws_dir: Path) -> dict[str, dict]:
    p = ws_dir / _UNREADABLE_FILE
    if not p.is_file():
        return {}
    return json.loads(p.read_text()).get("logs", {})


def current_unreadable(ws_dir: Path) -> dict[str, dict]:
    """Entries recorded by the running engine — the ones not to retry."""
    return {k: v for k, v in load_unreadable(ws_dir).items() if v.get("engine_version") == __version__}


def _record_unreadable(ws_dir: Path, skey: str, filename: str, folder_path: str, rel: str, reason: str, detail: str,
                       stat: Optional[tuple] = None) -> dict:
    logs = load_unreadable(ws_dir)
    entry = {"filename": filename, "log_folder": folder_path, "relative_path": rel, "reason": reason,
             "detail": detail[:500], "engine_version": __version__, "at": _now()}
    if stat is not None:
        entry["size"], entry["mtime_ms"] = stat
    logs[skey] = entry
    _write_json(ws_dir / _UNREADABLE_FILE, {"version": "1", "logs": logs})
    return entry


def unreadable_reason(exc: Exception, stage: str) -> str:
    """The pilot-facing reason: a format the app doesn't recognise, or a
    log it recognised but couldn't analyse."""
    text = str(exc)
    if stage == "read" and ("unrecognised header format" in text or "Date (yyyy-mm-dd)" in text):
        return "Format not recognised — not a Garmin G3X engine log this app can read."
    if stage == "read":
        return "Couldn't be read — the file looks damaged or isn't a G3X engine log in a supported format."
    return "Couldn't be analysed — the log's contents aren't in a form this app supports."


def date_from_log_filename(filename: str) -> Optional[str]:
    """G3X names logs log_YYYYMMDD_HHMMSS_<airport>.csv — the only date a
    log that hasn't been analysed yet has (Spec 03 v0.17 §5.1)."""
    m = re.match(r"log_(\d{4})(\d{2})(\d{2})_", filename)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def log_date(filename: str, recorded: Optional[str] = None) -> tuple[Optional[str], Optional[str]]:
    """(date, basis) for a log that has no analysis to take its date from
    (D21): the date its own clock gives where the scan or a read found it
    (a SkyView session, see loader.log_unit_dates), else the date a G3X
    file name carries — both the date its analysis will show, basis None.
    Else a SkyView file name's date, which is when the log was downloaded,
    not when it was flown: basis "download", so it is never shown as the
    flight's date. Else no date."""
    if recorded:
        return recorded, None
    d = date_from_log_filename(filename)
    if d:
        return d, None
    d = dynon_name_info(filename)["date"]
    return (d, "download") if d else (None, None)


def _pending_log(skey: str, folder_path: str, rel: str, filename: str, recorded: Optional[str] = None) -> dict:
    date, basis = log_date(filename, recorded)
    return {"source_key": skey, "log_folder": folder_path, "relative_path": rel,
            "filename": filename, "date": date, "date_basis": basis}


def file_stat(entry: "LogEntry") -> tuple[int, int]:
    """(size, modified time in whole milliseconds) of a listed log — the
    pair the fast path compares (Spec 02 v0.19 §5.7)."""
    return int(entry.size), int(round(entry.last_modified * 1000))


# ── Log units of multi-session files (loader.log_units) ──────────────────────
# A file that holds several log units (a Dynon log's power cycles) is known
# only when every unit is: imported, excluded or unreadable. The scan records
# each such file's units with its size and modified time, so the pending
# check and a costly source's fast path can tell without reading the file.

_UNITS_FILE = "log_units.json"


def _inv_key(folder_path: str, rel: str) -> str:
    return f"{folder_path}\n{rel}"


def load_unit_inventory(ws_dir: Path) -> dict:
    p = ws_dir / _UNITS_FILE
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text()).get("files", {})
    except (OSError, ValueError):
        return {}


def inventory_date(inventory: dict, folder_path: str, rel: str, unit_name: str,
                   stat: Optional[tuple] = None) -> Optional[str]:
    """A unit's own date as the scan recorded it (log_unit_dates), when the
    file's record is current: unchanged since, where the caller knows the
    file's (size, modified time). None for an inventory written before
    dates were recorded."""
    rec = inventory.get(_inv_key(folder_path, rel))
    if not rec or (stat is not None and (rec.get("size"), rec.get("mtime_ms")) != tuple(stat)):
        return None
    return (rec.get("dates") or {}).get(unit_name)


def _inventory_units(inventory: dict, folder_path: str, entry: "LogEntry") -> Optional[list[tuple[str, str]]]:
    """The units recorded for this file, if it hasn't changed since."""
    rec = inventory.get(_inv_key(folder_path, entry.relative_path))
    if rec is None or (rec.get("size"), rec.get("mtime_ms")) != file_stat(entry):
        return None
    return [(name, key) for name, key in rec.get("units", [])]


def _bind_legacy_exclusion_keys(decisions: dict, inventory: dict, imports) -> bool:
    """Exclusions recorded before entries carried a recording key, bound to
    the unit key the workspace last saw under that name — only when that
    key is unique, and never from the incoming replacement itself. The scan
    saves the result; pending work applies it in memory, so both give the
    same verdict before the first scan after an upgrade (B05)."""
    previous: dict[str, set] = {}
    for rec in inventory.values():
        for name, key in rec.get("units", []):
            previous.setdefault(name, set()).add(key)
    for imp in imports:
        if imp.via == "dynon":
            previous.setdefault(imp.filename, set()).add(imp.source_key)
    changed = False
    for entry in decisions.get("entries", []):
        keys = previous.get(entry["filename"], set())
        if not entry.get("source_key") and len(keys) == 1:
            entry["source_key"] = next(iter(keys))
            changed = True
    return changed


async def pending_work_async(ws_dir: Path, sources: Callable = DISK) -> tuple[list[dict], list[str]]:
    """Read-only (Spec 03 v0.17 §5.1): logs in the workspace's folders not
    yet analysed (no known fingerprint, not recorded as a non-flight), and
    flights whose stored analysis predates the running engine and whose
    source can still be read. Nothing is parsed.

    Fast path (Spec 02 v0.19 §5.7, Spec 04 D12): a listed file whose
    folder, relative path, size and modified time all match a known source
    (or a log already recorded as unreadable) is that log, without reading
    it; anything else is read and fingerprinted. So after a completed sync
    this reads no file at all."""
    manifest = load_manifest(ws_dir)
    exclusions_data = _exclusions.load_exclusions(ws_dir)
    assignments = load_workspace_settings(ws_dir).channel_assignments
    unreadable = current_unreadable(ws_dir)   # shown as Unreadable, not offered again
    known: set[str] = set()
    seen_as: dict[tuple, tuple] = {}          # (folder, rel) -> (size, mtime_ms)
    all_sources: list[FlightSources] = []
    for fid in list_flight_ids(ws_dir):
        src = load_sources(ws_dir, fid)
        if src is None:
            continue
        all_sources.append(src)
        for imp in src.imports:
            known.add(imp.source_key)
            if imp.size is not None:
                seen_as[(imp.log_folder_path, imp.relative_path)] = (imp.size, imp.mtime_ms)
    for entry in unreadable.values():
        if entry.get("size") is not None:
            seen_as[(entry.get("log_folder"), entry.get("relative_path"))] = (entry["size"], entry["mtime_ms"])

    inventory = load_unit_inventory(ws_dir)
    _bind_legacy_exclusion_keys(exclusions_data, inventory, (i for src in all_sources for i in src.imports))
    listed: set[tuple] = set()
    new_logs: dict[str, dict] = {}
    for lf in manifest.log_folders:
        source = sources(lf)
        for entry in (await source.alist()) or []:
            listed.add((lf.path, entry.relative_path))
            units = _inventory_units(inventory, lf.path, entry)
            if units is None:
                if seen_as.get((lf.path, entry.relative_path)) == file_stat(entry):
                    continue   # unchanged since a scan saw it: known, or recorded unreadable
                if (_exclusions.decided_by_name(entry.name, exclusions_data)
                        and _exclusions.is_excluded(entry.name, exclusions_data)):
                    continue   # excluded by name (a G3X/AXIS log): no read needed to know
                try:
                    async with areading(source, entry.relative_path) as data:
                        units = log_units(data, entry.name)
                        dates = log_unit_dates(data, entry.name)   # the same parse: no extra read
                except LogUnavailable:
                    continue
            else:
                dates = (inventory.get(_inv_key(lf.path, entry.relative_path)) or {}).get("dates") or {}
            for unit_name, skey in units:
                if _exclusions.is_excluded(unit_name, exclusions_data, skey):
                    continue   # a session of a Dynon file already recorded as not a flight
                if skey in unreadable:
                    continue
                if skey not in known and skey not in new_logs:
                    new_logs[skey] = _pending_log(skey, lf.path, entry.relative_path, unit_name,
                                                  dates.get(unit_name))

    folder_paths = {lf.path for lf in manifest.log_folders}
    stale: list[str] = []
    for src in all_sources:
        if src.missing:
            continue
        fa = load_flight_analysis(ws_dir, src.flight_id)
        if fa is None or not analysis_is_stale(fa, assignments):
            continue
        # Readable now? From the listing, without reading the log — except
        # an import from a folder no longer in the workspace, checked as before.
        available = False
        for imp in selected_imports(src):
            if imp.log_folder_path == UPLOADED_SOURCE:
                available = uploaded_path(ws_dir, src.flight_id, imp).is_file()
            elif imp.log_folder_path in folder_paths:
                available = (imp.log_folder_path, imp.relative_path) in listed
            else:
                available = (await read_source_bytes_async(ws_dir, FlightSources(src.flight_id, [imp]), sources)) is not None
            if available:
                break
        if available:
            stale.append(src.flight_id)
    stale_order = {fid: i for i, fid in enumerate(list_flight_ids(ws_dir))}
    return list(new_logs.values()), sorted(stale, key=stale_order.get)


def pending_work(*args, **kwargs):
    """`pending_work_async` driven to the end at once — for disk sources
    (the server, the CLI); see log_sources.run_now."""
    return run_now(pending_work_async(*args, **kwargs))


def _unreadable(ws_dir: Path, result: "ScanResult", meta: dict, skey: str, filename: str, e: Exception, stage: str,
                stat: Optional[tuple] = None) -> None:
    folder_path, rel, _fn = meta[skey]
    reason = unreadable_reason(e, stage)
    _record_unreadable(ws_dir, skey, filename, folder_path, rel, reason, f"{type(e).__name__}: {e}", stat)
    result.unreadable.append({"filename": filename, "reason": reason})


def analysis_params(ws_dir: Path) -> dict:
    """The per-workspace inputs analyze_flight takes (Spec 01 §6.5): the
    channel assignments, when any are set."""
    assignments = load_workspace_settings(ws_dir).channel_assignments
    return {"channel_assignments": dict(assignments)} if assignments else {}


def applicable_assignments(fa: FlightAnalysis, assignments: dict) -> dict:
    """The assignments that bear on this flight: those whose raw channel
    its log carries."""
    available = set(fa.available_channels or [])
    return {raw: target for raw, target in (assignments or {}).items() if raw in available}


def analysis_is_stale(fa: FlightAnalysis, assignments: dict) -> bool:
    """Spec 02 §8: analysed by another engine version, or with channel
    assignments other than the ones now set for the raw channels its log
    carries (Spec 02 v0.15 §6.6)."""
    if fa.provenance.get("engine_version") != __version__:
        return True
    return (fa.provenance.get("channel_assignments") or {}) != applicable_assignments(fa, assignments)


def _load_import_record(ws_dir: Path) -> Optional[dict]:
    """The sender manifest an imported workspace keeps (Spec 02 v0.11 §7.5;
    written by workspace_export.import_workspace). None otherwise."""
    p = ws_dir / "import.json"
    return json.loads(p.read_text()) if p.is_file() else None


def _would_stay_excluded(filename: str, exclusions_data: dict, skey: Optional[str] = None) -> bool:
    """Whether recording an auto-exclusion for this file now would leave it
    excluded: add_auto_exclusion writes only when no entry exists, and an
    existing entry may carry the user's override."""
    return (_exclusions._find_entry(exclusions_data, filename) is None
            or _exclusions.is_excluded(filename, exclusions_data, skey))


def _take_turn(ws_dir, content, folder_path, rel, filename, progress, found_by_key, known, all_sources,
               stale_selected, fresh_by_fid, admission, unreadable_now, new_keys, sender_fids, planned_fids,
               candidates, result, engine_cfg, engine_model, params_now, min_flight_duration_min,
               stat=None, stat_by_key=None, skey=None, copies=None, file_key=None) -> None:
    """Everything one log unit's bytes are needed for, while they're in hand.
    A unit is a file, or one session of a multi-session Dynon file
    (loader.log_units): `filename` is then `<file>#sNN` and `skey` its key."""
    skey = skey or _source_key(content)
    if skey in found_by_key:
        # The same file reached through a second folder: the first folder
        # claims it (§5.7). A copy under another name (every Dynon download
        # repeats the whole log) is noted, to share the first one's exclusion.
        if copies is not None and found_by_key[skey][2] != filename:
            copies.setdefault(skey, []).append(filename)
        return
    found_by_key[skey] = (folder_path, rel, filename)
    if stat_by_key is not None:
        stat_by_key[skey] = stat

    if skey in known:
        fid, imp = known[skey]
        if imp.via == "dynon":
            if not matches_import(content, imp):
                found_by_key.pop(skey)
                return
            if not head_is_current(imp.recording):
                # Verified above; record today's lookup head (B1).
                imp.recording = dynon_version(content, imp.filename)
                save_sources(ws_dir, all_sources[fid])
            # Reconnect by path without changing the interpretation context.
            found_by_key[skey] = (folder_path, rel, imp.filename)
            if imp not in selected_imports(all_sources[fid]):
                return
        if fid in stale_selected:
            imports = all_sources[fid].imports
            index = imports.index(imp)
            # A SkyView flight is re-analysed from the import it was analysed
            # from (then its verified copies), so a version bump never moves
            # it to another copy; other flights keep analysis_order.
            ranked = selected_imports(all_sources[fid]) if all_sources[fid].selected_key else analysis_order(imports)
            order = [imports.index(i) for i in ranked]
            best = fresh_by_fid.get(fid)
            if best is None or order.index(index) < order.index(best[0]):
                progress("reanalyzing")
                try:
                    fresh = analyze_flight(content, imp.filename if imp.recording else filename, engine_cfg, engine_model, params=params_now)
                except Exception:
                    fresh = None
                fresh_by_fid[fid] = (index, fresh)
        return

    # Not a known fingerprint. Could still be a new export path of an
    # already-known flight (flight_id is a fingerprint of content, not of
    # bytes) — that's only knowable after parsing.
    if skey in admission:
        _exclusions.add_imported_entry(ws_dir, filename, admission[skey])
    version = None
    if is_dynon_header(content[:4096].decode("utf-8-sig", errors="replace").split("\n", 1)[0]):
        try:
            version = dynon_version(content, filename)
        except Exception:
            pass  # the normal loader records unreadable files below
        if version:
            _exclusions.bind_recording(ws_dir, filename, skey, version)
    exclusions_data = _exclusions.load_exclusions(ws_dir)
    if _exclusions.is_excluded(filename, exclusions_data, skey):
        return  # already recorded as not a flight (Spec 02 §5.11) — nothing new to do
    if skey in unreadable_now and (new_keys is None or skey not in new_keys):
        return  # this engine already found it unreadable — shown as Unreadable, not offered again
    if new_keys is not None and skey not in new_keys:
        result.pending_new_logs.append(_pending_log(
            skey, folder_path, rel, filename,
            log_unit_dates(content, split_session_name(filename)[0]).get(filename)))
        return

    c: dict = {"skey": skey, "meta": (folder_path, rel, filename), "stat": stat, "file_key": file_key}
    candidates.append(c)
    try:
        df, info = load_log_bytes(content, filename)
    except Exception as e:
        c["read_error"] = e
        return
    # What duplicate detection needs, without the frame: the first and last
    # timestamps, the file name and the airframe identity.
    c["stub"] = (df.iloc[[0, -1]][["datetime", "_source_file"]].reset_index(drop=True) if len(df) else df[["datetime", "_source_file"]],
                 info)
    c["rows"] = len(df)
    c["fid"] = _compute_flight_id(flight_fingerprint(df, info))
    c["source_format"] = info.source_format
    c["recording"] = info.raw.get("recording")
    try:
        phased = detect_phases(df, verbose=False)
    except Exception as e:
        c["phase_error"] = e
        return
    c["category"], c["reason"] = _exclusions.classify_for_auto_exclusion(phased, min_flight_duration_min)
    del df, phased

    # Analyse now unless the commit step will certainly not need it.
    if c["fid"] in all_sources or c["fid"] in planned_fids:
        return   # a second export path of a flight: recorded as an import, not analysed
    if c["category"] is not None and _would_stay_excluded(filename, exclusions_data, skey):
        return
    if sender_fids is not None and c["fid"] not in sender_fids and _would_stay_excluded(filename, exclusions_data, skey):
        return
    progress("analyzing")
    _analyse(c, content, filename, engine_cfg, engine_model, params_now)
    if "fa" in c and c["fa"] is not None:
        planned_fids.add(c["fid"])


def _analyse(c: dict, content: bytes, filename: str, engine_cfg, engine_model, params_now) -> None:
    try:
        c["fa"] = analyze_flight(content, filename, engine_cfg, engine_model, params=params_now)
    except Exception as e:
        c["fa"], c["analyse_error"] = None, e


async def _analyse_candidate_async(ws_dir, c: dict, sources, manifest, engine_cfg, params_now) -> None:
    folder_path, rel, filename = c["meta"]
    source = sources(_folder_by_path(manifest, folder_path))
    try:
        async with areading(source, rel) as content:
            if c.get("recording") and unit_source_key(content, filename) != c["skey"]:
                raise LogUnavailable("Recording changed during scan. Sync again.")
            _analyse(c, content, filename, engine_cfg, manifest.engine_model, params_now)
    except LogUnavailable as e:
        c["fa"], c["analyse_error"] = None, e


def _analyse_candidate(*args, **kwargs):
    """`_analyse_candidate_async` driven to the end at once — for disk sources
    (the server, the CLI); see log_sources.run_now."""
    return run_now(_analyse_candidate_async(*args, **kwargs))


def _uploaded_reanalysis(ws_dir, src, best, engine_cfg, engine_model, params_now, on_progress) -> Optional[FlightAnalysis]:
    """The fresh analysis read_source_bytes' choice gives: the latest
    import whose bytes are available. A folder import's bytes were read on
    its turn (`best`); an uploaded import's live in the workspace."""
    for imp in selected_imports(src):
        index = src.imports.index(imp)
        if best is not None and best[0] == index:
            return best[1]
        if imp.log_folder_path == UPLOADED_SOURCE:
            p = uploaded_path(ws_dir, src.flight_id, imp)
            if p.is_file():
                if on_progress:
                    on_progress({"phase": "reanalyzing", "current": 1, "total": 1, "filename": imp.filename})
                try:
                    data = p.read_bytes()
                    if not matches_import(data, imp):
                        continue
                    return analyze_flight(data, imp.filename, engine_cfg, engine_model, params=params_now)
                except Exception:
                    return None
    return None


def _flight_window(fa: FlightAnalysis) -> Optional[tuple]:
    """(start, end) of a stored flight, from its header and duration."""
    try:
        start = pd.Timestamp((fa.header or {}).get("start_utc"))
        minutes = float((fa.metrics or {}).get("duration_min", {}).get("value"))
    except (TypeError, ValueError):
        return None
    if pd.isna(start):
        return None
    return start, start + pd.Timedelta(minutes=minutes)


def _merged_cross_format(src: Optional["FlightSources"]) -> bool:
    """A flight holding both an AXIS SD-card log and an aircraft log."""
    return bool(src) and set(_AXIS_VIAS) <= {imp.via for imp in src.imports}


def overlap_share(a: tuple, b: tuple) -> float:
    """Time overlap of two (start, end) windows as a share of the shorter —
    find_duplicate_flights' measure."""
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    shorter = min((a[1] - a[0]).total_seconds(), (b[1] - b[0]).total_seconds())
    if shorter <= 0:
        return 0.0
    return max((hi - lo).total_seconds(), 0.0) / shorter


def cross_format_partner(ident: Optional[str], window: tuple, via: str, known_windows: dict,
                         all_sources: dict, threshold: float = 0.8) -> Optional[str]:
    """The flight already filed that this log is the other AXIS log of
    (Spec 02 v0.16 §5.7): same ident, the other AXIS format analysed, and
    a time overlap of at least `threshold` of the shorter window."""
    if not ident or via not in _AXIS_VIAS:
        return None
    for fid, (k_ident, k_start, k_end) in known_windows.items():
        src = all_sources.get(fid)
        if k_ident != ident or src is None or _merged_cross_format(src):
            continue
        imp = analysed_import(src)
        if imp is None or not cross_format_pair(imp.via, via):
            continue
        if overlap_share(window, (k_start, k_end)) >= threshold:
            return fid
    return None


def find_cross_format_flight(ws_dir: Path, ident: Optional[str], window: tuple, source_format: str) -> Optional[str]:
    """cross_format_partner over the flights stored in a workspace — for
    the upload path, which has no scan state to hand."""
    via = via_for_source_format(source_format)
    if not ident or via not in _AXIS_VIAS:
        return None
    known_windows, all_sources = {}, {}
    for fid in list_flight_ids(ws_dir):
        src, fa = load_sources(ws_dir, fid), load_flight_analysis(ws_dir, fid)
        w = _flight_window(fa) if fa is not None else None
        if src is None or w is None:
            continue
        all_sources[fid] = src
        known_windows[fid] = ((fa.header or {}).get("aircraft", {}).get("ident"), *w)
    return cross_format_partner(ident, window, via, known_windows, all_sources)


def _cross_format_partner(c: dict, known_windows: dict, all_sources: dict) -> Optional[str]:
    stub_df, info = c["stub"]
    if len(stub_df) < 2:
        return None
    window = (stub_df["datetime"].iloc[0], stub_df["datetime"].iloc[-1])
    return cross_format_partner(info.aircraft_ident, window, via_for_source_format(c["source_format"]),
                                known_windows, all_sources)


async def _merge_cross_format(ws_dir, c: dict, fid: str, all_sources: dict, known_windows: dict, result,
                              sources, manifest, engine_cfg, params_now) -> None:
    """File log `c` as one more import of flight `fid`. When it is the
    preferred source (the aircraft log), the flight is re-analysed from it,
    keeping its id; annotations follow the new analysis."""
    folder_path, rel, filename = c["meta"]
    size, mtime_ms = c["stat"] if c.get("stat") else (None, None)
    via = via_for_source_format(c["source_format"])
    src = all_sources[fid]
    preferred = via_rank(via) < via_rank(analysed_import(src).via)
    src.imports.append(ImportRecord(
        source_key=c["skey"], log_folder_path=folder_path, relative_path=rel, filename=filename,
        imported_at=_now(), via=via, size=size, mtime_ms=mtime_ms,
    ))
    if preferred:
        if "fa" not in c:
            await _analyse_candidate_async(ws_dir, c, sources, manifest, engine_cfg, params_now)
        fresh = c.get("fa")
        if fresh is not None:
            old = load_flight_analysis(ws_dir, fid)
            fresh = with_flight_id(fresh, fid, dynon=bool(src.selected_key))
            save_flight_analysis(ws_dir, fresh)
            if old is not None:
                migrate_limit_annotations(ws_dir, old, fresh)
            window = _flight_window(fresh)
            if window is not None:
                known_windows[fid] = ((fresh.header or {}).get("aircraft", {}).get("ident"), *window)
            if fid not in result.new_flight_ids:
                result.reanalyzed_flight_ids.append(fid)
    save_sources(ws_dir, src)
    if fid not in result.new_flight_ids:
        result.rematched_flight_ids.append(fid)


def _folder_by_path(manifest: "WorkspaceManifest", folder_path: str) -> "LogFolder":
    """The manifest's folder for an import's log_folder_path (or a bare one
    for a folder no longer in the manifest)."""
    return next((lf for lf in manifest.log_folders if lf.path == folder_path), None) or LogFolder(path=folder_path)


async def scan_workspace_async(
    ws_dir: Path, registry_path: Optional[Path] = None, quiet: bool = True,
    on_progress: Optional[Callable[[dict], None]] = None,
    new_keys: Optional[set] = None, reanalyze_ids: Optional[set] = None,
    sources: Callable = DISK,
) -> ScanResult:
    """
    Spec 03 v0.17 §5.1 (Sync asks before it analyses): `new_keys` limits
    which newly found logs (by source_key) are parsed and analysed, and
    `reanalyze_ids` which stale flights are re-analysed; None means all
    (the behaviour before v0.17), an empty set means none — discovery
    only. The bookkeeping that costs no analysis (moved/renamed files,
    missing and recovered flights, unreachable folders) always runs. What
    was found but left alone comes back in pending_new_logs /
    pending_reanalysis_flight_ids.

    The core Spec 02 operation: reconcile `flights/` against what
    `manifest.log_folders` currently contains.

    on_progress, if given, is called with {"phase", "current", "total",
    "filename"} at each step of the three costly per-file loops below
    (reading, analyzing, reanalyzing) — an initial sync of a large folder
    can genuinely take minutes (every new file gets parsed AND fully
    analyzed), and the caller (server.py's op_scan_workspace) uses this
    to let a polling client show real "processing log X of N" progress
    instead of one opaque multi-minute spinner.

    Two distinct failure paths, not one generic "can't find it" (§5.5):
    a folder that doesn't exist right now is one `unreachable_folders`
    entry and nothing under it is touched; a flight whose fingerprint
    isn't found in any *reachable* folder is evaluated for Missing.
    Flights with at least one import from a folder that's unreachable
    *this scan* are left alone rather than re-evaluated — we didn't
    actually get to check the one place it might still be, so flagging
    it missing here would be a false positive, not a real finding. This
    is the conservative reading of a case the spec doesn't spell out.

    `registry_path` defaults to `resolve_registry_path()` (the install's
    real registry); pass it explicitly in tests/tools pointed at an
    isolated registry so the flight/folder counts synced back to it land
    in the right file.

    A newly-found file that's a ground session, short flight, or corrupt
    log (Spec 02 §5.11.2)
    never becomes a flight_id at all — it's recorded to exclusions.json
    and left out entirely, the same as loader.py's load_directory()
    (CLI/notebook path) already does. Before this, a workspace built by
    folder-scan (the web UI's path) had no such filtering at all.
    """
    manifest = load_manifest(ws_dir)
    engine_cfg = load_engine_config(manifest.engine_model)  # locked, always this (§5.6) — never per-log
    exclusions_data = _exclusions.load_exclusions(ws_dir)
    min_flight_duration_min = resolve_min_flight_duration_min()
    params_now = analysis_params(ws_dir)
    assignments_now = load_workspace_settings(ws_dir).channel_assignments

    result = ScanResult()

    # Known fingerprints already in the workspace, and the flight/import
    # record each belongs to.
    known: dict[str, tuple[str, ImportRecord]] = {}
    all_sources: dict[str, FlightSources] = {}
    known_idents: set[str] = set()
    known_windows: dict[str, tuple] = {}   # fid -> (ident, start, end), for cross-format merges
    for fid in list_flight_ids(ws_dir):
        src = load_sources(ws_dir, fid)
        if src is None:
            continue
        all_sources[fid] = src
        for imp in src.imports:
            known[imp.source_key] = (fid, imp)
        fa = load_flight_analysis(ws_dir, fid)
        if fa is not None:
            ident = (fa.header or {}).get("aircraft", {}).get("ident")
            if ident:
                known_idents.add(ident)
            window = _flight_window(fa)
            if window is not None:
                known_windows[fid] = (ident, *window)

    primary_ident = manifest.primary_tail_number or (sorted(known_idents)[0] if known_idents else None)

    # Spec 02 v0.11 §7.5 — an imported workspace: the sender's admission
    # record (keyed by source_key) applies to these files under their own
    # names, and a log whose flight isn't in the sender's manifest is held
    # out until included.
    import_record = _load_import_record(ws_dir)
    sender_fids: Optional[set] = None
    admission: dict = {}
    sender_keys = {}
    if import_record is not None:
        sender_keys = {i["source_key"]: f["flight_id"] for f in import_record.get("manifest", [])
                       if re.fullmatch(r"[0-9a-f]{16}", str(f.get("flight_id")))
                       for i in f.get("sources", [])}
        sender_fids = {f["flight_id"] for f in import_record.get("manifest", [])}
        admission = {a["source_key"]: a for a in import_record.get("admission", []) if a.get("source_key")}

    unreadable_now = current_unreadable(ws_dir)

    # Flights whose stored analysis is stale and that this scan may
    # re-analyse: re-run from the bytes read_source_bytes would choose — the
    # latest import whose bytes are available (Spec 02 §8).
    stale_selected: dict[str, FlightAnalysis] = {}
    for fid, src in all_sources.items():
        fa = load_flight_analysis(ws_dir, fid)
        if fa is not None and analysis_is_stale(fa, assignments_now) and (reanalyze_ids is None or fid in reanalyze_ids):
            stale_selected[fid] = fa
    fresh_by_fid: dict[str, tuple[int, Optional[FlightAnalysis]]] = {}  # fid -> (import index, fresh or None)

    # ── 1. List every folder, then 2. take each log in turn ────────────────
    # Spec 04 v0.4 §9.3: list first; read each log's bytes only on its turn
    # and release them after, so a page-supplied source can stream a folder.
    # Everything that needs the bytes happens during the turn; what the
    # rest of the scan needs is kept as a small record.
    unreachable_folder_paths: set[str] = set()
    listings: list[tuple["LogFolder", LogSource, list[LogEntry]]] = []
    for lf in manifest.log_folders:
        source = sources(lf)
        entries = (await source.alist())
        if entries is None:
            lf.reachable = False
            unreachable_folder_paths.add(lf.path)
            result.unreachable_folders.append(lf.path)
            continue
        lf.reachable = True
        lf.last_scanned_at = _now()
        listings.append((lf, source, entries))
    total = sum(len(entries) for _lf, _s, entries in listings)

    found_by_key: dict[str, tuple[str, str, str]] = {}  # source_key -> (folder_path, rel, filename), first folder wins (§5.7)
    stat_by_key: dict[str, tuple[int, int]] = {}         # source_key -> (size, mtime_ms) of that file
    # Spec 17 §10: a source whose reads are costly (the Drive pool, where a
    # read is a download) is held to the pending check's fast path (Spec 02
    # v0.19 §5.7): a listed log whose folder, path, size and modified time
    # match a known import, or a recorded unreadable log, isn't read — unless
    # its flight is being re-analysed. Disk folders are read as before.
    # (folder, rel) -> [(source_key, (size, mtime_ms), unit name)] — a list, since
    # one Dynon file holds several log units (loader.log_units).
    seen_at: dict[tuple, list] = {}
    for _skey, (_fid, _imp) in known.items():
        if _imp.size is not None:
            seen_at.setdefault((_imp.log_folder_path, _imp.relative_path), []).append(
                (_skey, (_imp.size, _imp.mtime_ms), _imp.filename))
    for _skey, _u in unreadable_now.items():
        if _u.get("size") is not None:
            seen_at.setdefault((_u.get("log_folder"), _u.get("relative_path")), []).append(
                (_skey, (_u["size"], _u["mtime_ms"]), _u.get("filename")))
    candidates: list[dict] = []          # new logs to admit, in listing order
    copies: dict[str, list[str]] = {}    # source_key -> other names of the same bytes (see _take_turn)
    inventory = load_unit_inventory(ws_dir)   # units of multi-session files, by (folder, rel)
    decisions = _exclusions.load_exclusions(ws_dir)
    if _bind_legacy_exclusion_keys(decisions, inventory, (imp for _key, (_fid, imp) in known.items())):
        _exclusions.save_exclusions(ws_dir, decisions)
    exclusions_at_start = _exclusions.load_exclusions(ws_dir)
    planned_fids: set[str] = set()       # new flights this scan will analyse
    turn = 0
    analysed = [0]
    for lf, source, entries in listings:
        for entry in entries:
            turn += 1
            rel, filename = entry.relative_path, entry.name

            def progress(phase: str) -> None:
                # Spec 04 D9: the count is every listed log; "analysed" says
                # how many of them needed (re-)analysis so far.
                if phase in ("analyzing", "reanalyzing"):
                    analysed[0] += 1
                if on_progress:
                    on_progress({"phase": phase, "current": turn, "total": total, "filename": filename,
                                 "analysed": analysed[0]})

            if getattr(source, "costly_reads", False):
                inv_units = _inventory_units(inventory, lf.path, entry)
                if inv_units is not None:
                    # Every unit of the file accounted for: nothing to read.
                    def _settled(name, k):
                        if k in known:
                            return k not in found_by_key and known[k][0] not in stale_selected
                        return k in unreadable_now or _exclusions.is_excluded(name, exclusions_at_start, k)
                    if all(_settled(n, k) for n, k in inv_units):
                        for n, k in inv_units:
                            if k in known:
                                found_by_key[k] = (lf.path, rel, n)
                                stat_by_key[k] = file_stat(entry)
                        continue
                else:
                    hits = seen_at.get((lf.path, rel)) or []
                    # A multi-session file is only settled through its inventory.
                    single = all(split_session_name(hit[2] or filename)[1] is None for hit in hits)
                    if hits and single and all(
                            hit[1] == file_stat(entry) and hit[0] not in found_by_key
                            and (hit[0] not in known or known[hit[0]][0] not in stale_selected)
                            for hit in hits):
                        for hit in hits:
                            found_by_key[hit[0]] = (lf.path, rel, hit[2] or filename)
                            stat_by_key[hit[0]] = hit[1]
                        continue
            progress("reading")
            try:
                async with areading(source, rel) as content:
                    units = log_units(content, filename)
                    multi = len(units) > 1 or units[0][0] != filename
                    file_key = _source_key(content) if multi else None
                    # Every SkyView file's units are recorded, a single-session
                    # one's too: its exclusion is bound to the recording's key,
                    # which pending work can then check without reading it.
                    if multi or is_dynon_header(content[:4096].decode("utf-8-sig", errors="replace")
                                                .split("\n", 1)[0]):
                        size, mtime_ms = file_stat(entry)
                        inventory[_inv_key(lf.path, rel)] = {"size": size, "mtime_ms": mtime_ms,
                                                             "units": [list(u) for u in units],
                                                             "dates": log_unit_dates(content, filename)}
                    else:
                        inventory.pop(_inv_key(lf.path, rel), None)
                    for unit_name, unit_key in units:
                        _take_turn(ws_dir, content, lf.path, rel, unit_name, progress, found_by_key, known,
                                   all_sources, stale_selected, fresh_by_fid, admission, unreadable_now, new_keys,
                                   sender_fids, planned_fids, candidates, result, engine_cfg, manifest.engine_model,
                                   params_now, min_flight_duration_min, file_stat(entry), stat_by_key, skey=unit_key,
                                   copies=copies, file_key=file_key)
            except LogUnavailable:
                continue   # listed but not readable now — as a file that vanished mid-walk

    # ── 3. Commit, in the order the scan has always written ────────────────
    for skey, (folder_path, rel, filename) in found_by_key.items():
        if skey not in known:
            continue
        fid, imp = known[skey]
        if imp.via == "dynon" and imp.log_folder_path == UPLOADED_SOURCE and uploaded_path(ws_dir, fid, imp).is_file():
            continue  # keep the retained upload and its logical selector
        if imp.log_folder_path != folder_path or imp.relative_path != rel or imp.filename != filename:
            # Rename/move under a known fingerprint — rematch, not a new
            # import (§5.7).
            imp.log_folder_path, imp.relative_path, imp.filename = folder_path, rel, filename
            imp.size, imp.mtime_ms = stat_by_key[skey]
            save_sources(ws_dir, all_sources[fid])
            result.rematched_flight_ids.append(fid)
        elif (imp.size, imp.mtime_ms) != stat_by_key[skey]:
            # Spec 02 v0.19 §5.7: what the fast path compares — recorded
            # for sources that predate it, refreshed when the file changes.
            imp.size, imp.mtime_ms = stat_by_key[skey]
            save_sources(ws_dir, all_sources[fid])
        if all_sources[fid].missing and imp in selected_imports(all_sources[fid]):
            all_sources[fid].missing = False
            save_sources(ws_dir, all_sources[fid])
            result.recovered_flight_ids.append(fid)

    meta = {c["skey"]: c["meta"] for c in candidates}
    parsed = []
    for c in candidates:
        if c.get("read_error") is not None:
            # Spec 03 §5.1 "Unreadable": recorded with its reason, shown on
            # Flights — never left looking like it waits for analysis.
            _unreadable(ws_dir, result, meta, c["skey"], c["meta"][2], c["read_error"], "read", c.get("stat"))
            continue
        parsed.append(c)

    # Only an OVERLAP duplicate group (different flight_id — different
    # fingerprint, but the same physical flight per the time-overlap
    # heuristic) is dropped here (Spec 01 R5's INGEST_DUPLICATE_OF case),
    # keeping the export with the most rows. An EXACT group (same
    # flight_id) is deliberately kept: same flight_id means "merge into one
    # flights/<id>", which the loop below does by appending a second
    # `imports[]` entry instead of re-analyzing (§6.2's second export path).
    #
    # Spec 02 v0.16 §5.7: an AXIS SD-card log and the aircraft log of one
    # flight are an overlap pair too, but they merge — the aircraft log is
    # analysed and the SD-card file is recorded as a second import, never
    # dropped. Within one format the drop-one rule stands.
    dup_groups_excluded: set[str] = set()
    merge_with: dict[str, dict] = {}     # skey of a secondary file -> the candidate it merges into
    if len(parsed) > 1:
        overlap_groups = [g for g in find_duplicate_flights([c["stub"] for c in parsed]) if g.match_kind == "overlap"]
        if overlap_groups:
            by_file = {c["meta"][2]: c for c in parsed}
            for group in overlap_groups:
                group_cands = [by_file[f] for f in group.files if f in by_file]
                if len(group_cands) < 2:
                    continue
                vias = [via_for_source_format(c["source_format"]) for c in group_cands]
                if len(group_cands) == 2 and cross_format_pair(*vias):
                    keep = min(group_cands, key=lambda c: via_rank(via_for_source_format(c["source_format"])))
                    other = next(c for c in group_cands if c is not keep)
                    if other["skey"] not in merge_with and keep["skey"] not in merge_with:
                        merge_with[other["skey"]] = keep
                    continue
                keep_name = max(group_cands, key=lambda c: c["rows"])["meta"][2]
                for c in parsed:
                    if c["meta"][2] in group.files and c["meta"][2] != keep_name:
                        dup_groups_excluded.add(c["skey"])
                        result.excluded.append({"flight_id": c["fid"], "reason": f"duplicate export ({c['meta'][2]})"})

    # The preferred source of a flight is committed first, so that it is the
    # one analysed (an exact match of an SD-card and an aircraft log, v0.16);
    # a file merging into another comes after it. Formats of equal rank keep
    # their listing order.
    # B2: SkyView recordings longest first, then by digest, so the flights a
    # scan makes don't depend on listing order: a short download meets
    # every longer one it could belong to before it is placed.
    parsed.sort(key=lambda c: (c["skey"] in merge_with, via_rank(via_for_source_format(c["source_format"])),
                               -(c.get("recording") or {}).get("rows", 0), (c.get("recording") or {}).get("digest", "")))

    def flag(ambiguous: list, fid: str, filename: str) -> None:
        for other_fid, other_imp in ambiguous:
            result.ambiguous_recordings.append(
                flag_ambiguous(ws_dir, all_sources[other_fid], other_imp, fid, filename))

    for c in parsed:
        skey, filename = c["skey"], c["meta"][2]
        if skey in dup_groups_excluded:
            continue
        if c.get("phase_error") is None:
            # The other AXIS log of a flight already filed: one more import.
            partner = merge_with.get(skey)
            partner_fid = partner["fid"] if partner is not None and partner["fid"] in all_sources else None
            if partner_fid is None and c["fid"] not in all_sources:
                partner_fid = _cross_format_partner(c, known_windows, all_sources)
            if partner_fid is not None:
                await _merge_cross_format(ws_dir, c, partner_fid, all_sources, known_windows, result, sources,
                                          manifest, engine_cfg, params_now)
                continue
        if c.get("recording") and skey in sender_keys:
            c["fid"] = sender_keys[skey]
        if sender_fids is not None:
            if c["fid"] not in sender_fids and c["fid"] not in all_sources:
                _exclusions.add_auto_exclusion(ws_dir, filename, "not_in_sender", _exclusions.NOT_IN_SENDER_REASON,
                                               key=skey, recording=c.get("recording"))
                if _exclusions.is_excluded(filename, _exclusions.load_exclusions(ws_dir), skey):
                    result.auto_excluded.append({"filename": filename, "category": "not_in_sender",
                                                 "reason": _exclusions.NOT_IN_SENDER_REASON})
                    continue
                # else: the user included it — an ordinary flight from here on.

        if c.get("phase_error") is not None:
            _unreadable(ws_dir, result, meta, skey, filename, c["phase_error"], "analyse", c.get("stat"))
            continue
        if c["category"] is not None:
            _exclusions.add_auto_exclusion(ws_dir, filename, c["category"], c["reason"],
                                           key=skey, recording=c.get("recording"))
            # add_auto_exclusion() is a no-op if an entry already exists
            # — including one a user already overrode (user_override:
            # true). Re-check the current on-disk state, so an override
            # takes effect immediately, not just on the *next* scan.
            if _exclusions.is_excluded(filename, _exclusions.load_exclusions(ws_dir), skey):
                result.auto_excluded.append({"filename": filename, "category": c["category"], "reason": c["reason"]})
                continue
            # else: overridden — falls through and becomes a flight below.

        fid = c["fid"]
        folder_path, rel, filename = c["meta"]
        size, mtime_ms = c["stat"] if c.get("stat") else (None, None)
        imp = ImportRecord(
            source_key=skey, log_folder_path=folder_path, relative_path=rel,
            filename=filename, imported_at=_now(), via=via_for_source_format(c["source_format"]),
            size=size, mtime_ms=mtime_ms, file_key=c.get("file_key"), recording=c.get("recording"),
        )

        promote = False
        ambiguous: list = []
        if imp.recording:
            fid, promote = await match_recording(ws_dir, sources, all_sources, fid, imp, ambiguous=ambiguous)

        if fid in all_sources and not promote:
            # A new export path of a flight already in this workspace
            # (Spec 01 §6.2's "same flight, two export paths").
            all_sources[fid].imports.append(imp)
            if all_sources[fid].missing and imp in selected_imports(all_sources[fid]):
                all_sources[fid].missing = False
                result.recovered_flight_ids.append(fid)
            save_sources(ws_dir, all_sources[fid])
            result.rematched_flight_ids.append(fid)
            flag(ambiguous, fid, filename)
            continue

        if "fa" not in c:
            # Not analysed on its turn (it looked as if it would stay
            # excluded, or another file seemed to be this flight). Rare:
            # read it once more.
            await _analyse_candidate_async(ws_dir, c, sources, manifest, engine_cfg, params_now)
        if c.get("analyse_error") is not None:
            # One log the engine can't analyse must not abort the whole sync.
            _unreadable(ws_dir, result, meta, skey, filename, c["analyse_error"], "analyse", c.get("stat"))
            continue
        fa = c["fa"]
        if imp.recording:
            fa = with_flight_id(fa, fid, dynon=True)
        if promote:
            all_sources[fid] = promote_recording(ws_dir, all_sources[fid], imp, fa)
            result.reanalyzed_flight_ids.append(fid)
            flag(ambiguous, fid, filename)
            continue
        ident = (fa.header or {}).get("aircraft", {}).get("ident")
        different_tail = ident if (ident and primary_ident and ident != primary_ident) else None
        if primary_ident is None and ident:
            primary_ident = ident  # first flight this workspace has ever seen sets it

        save_flight_analysis(ws_dir, fa)
        new_sources = FlightSources(flight_id=fa.flight_id, imports=[imp], different_tail_number=different_tail,
                                    selected_key=skey if imp.recording else None)
        save_sources(ws_dir, new_sources)
        all_sources[fa.flight_id] = new_sources
        result.new_flight_ids.append(fa.flight_id)
        flag(ambiguous, fa.flight_id, filename)
        window = _flight_window(fa)
        if window is not None:
            known_windows[fa.flight_id] = (ident, *window)

    # A log unit excluded under one name is excluded under the other names
    # its identical bytes were listed by, so they don't wait as new logs
    # (a Dynon download repeats every earlier session under a new name).
    if copies:
        exclusions_now = _exclusions.load_exclusions(ws_dir)
        for skey, names in copies.items():
            first = _exclusions._find_entry(exclusions_now, found_by_key[skey][2])
            if first is None or first.get("user_override"):
                continue
            for name in names:
                reason = f"{first.get('reason', '')} (same log as {found_by_key[skey][2]})"
                version = {"digest": first["recording_digest"]} if first.get("recording_digest") else None
                if version:
                    _exclusions.bind_recording(ws_dir, name, skey, version)
                _exclusions.add_auto_exclusion(ws_dir, name, first["category"], reason, key=skey, recording=version)

    _write_json(ws_dir / _UNITS_FILE, {"version": "1", "files": inventory})

    # Older workspaces could already hold a complete copy as an alternate
    # while analysis still pointed to the shorter one. Reconcile on full
    # sync only, and only with one unambiguous, independently proven upgrade.
    if new_keys is None and reanalyze_ids is None:
        for fid, src in all_sources.items():
            chosen = analysed_import(src)
            if not chosen or not chosen.recording or fid in result.reanalyzed_flight_ids:
                continue
            longer = [i for i in src.imports if i.recording and i.source_key in found_by_key
                      and i.recording["rows"] > chosen.recording["rows"]]
            # Heads from before B1 are refreshed here, from verified bytes,
            # on both sides: an uploaded import is never read by the walk,
            # and a costly source (Drive) settles an unchanged file from its
            # inventory without reading it. Only imports this comparison
            # needs are read, once per workspace upgrade.
            stale = [i for i in [chosen] + longer if longer and not head_is_current(i.recording)]
            for imp in stale:
                original = await read_import_async(ws_dir, fid, imp, sources)
                if original is not None:
                    imp.recording = dynon_version(original, imp.filename)
                del original
            if stale:
                save_sources(ws_dir, src)
            if not head_is_current(chosen.recording):
                continue
            longer = [i for i in longer if head_is_current(i.recording)
                      and i.recording["session"] == chosen.recording["session"]]
            if len(longer) != 1:
                continue
            imp = longer[0]
            data = await read_import_async(ws_dir, fid, imp, sources)
            if data is None or await match_recording(ws_dir, sources, all_sources, fid, imp, data) != (fid, True):
                continue
            try:
                fresh = analyze_flight(data, imp.filename, engine_cfg, manifest.engine_model, params=params_now)
            except Exception as error:
                _unreadable(ws_dir, result, found_by_key, imp.source_key, imp.filename, error, "analyse",
                            stat_by_key.get(imp.source_key))
                continue
            all_sources[fid] = promote_recording(ws_dir, src, imp, with_flight_id(fresh, fid, dynon=True))
            result.reanalyzed_flight_ids.append(fid)

    # Missing evaluation: any known flight none of whose fingerprints were
    # found this scan, and all of whose origin folders were reachable this
    # scan (so the absence is real, not just "behind an unreachable folder").
    for fid, src in all_sources.items():
        if fid in result.new_flight_ids:
            continue
        if any(imp.log_folder_path == UPLOADED_SOURCE for imp in selected_imports(src)):
            # Uploaded, not scanned — no folder for this scan to have
            # found it missing from; its bytes live in the workspace.
            continue
        any_found = any(imp.source_key in found_by_key for imp in selected_imports(src))
        all_folders_reachable = all(imp.log_folder_path not in unreachable_folder_paths for imp in src.imports)
        if not any_found and all_folders_reachable and not src.missing:
            src.missing = True
            save_sources(ws_dir, src)
            result.now_missing_flight_ids.append(fid)

    # Re-analysis: a known flight whose stored analysis predates the
    # engine actually running (or the channel assignments now set) — re-run
    # from the latest import whose bytes were available, read on that log's
    # turn above, or the workspace's own copy of an uploaded log.
    for fid, src in all_sources.items():
        if fid in result.new_flight_ids or src.missing:
            continue
        fa = load_flight_analysis(ws_dir, fid)
        if fa is None or not analysis_is_stale(fa, assignments_now):
            continue
        if reanalyze_ids is not None and fid not in reanalyze_ids:
            result.pending_reanalysis_flight_ids.append(fid)
            continue
        fresh = _uploaded_reanalysis(ws_dir, src, fresh_by_fid.get(fid), engine_cfg, manifest.engine_model, params_now,
                                     on_progress)
        if fresh is None:
            continue   # nothing readable, or it failed: leave the stale analysis in place rather than lose it
        if fresh.flight_id != fid and (_merged_cross_format(src) or src.selected_key):
            fresh = with_flight_id(fresh, fid, dynon=bool(src.selected_key))   # an SD-card/aircraft-log pair filed under its first id
        if fresh.flight_id != fid:
            # Source bytes changed under an unchanged path/filename (a
            # different flight now, by fingerprint) — not safely
            # reanalyzable in place; leave the stored one as-is.
            continue
        save_flight_analysis(ws_dir, fresh)
        migrate_limit_annotations(ws_dir, fa, fresh)
        result.reanalyzed_flight_ids.append(fid)

    # Spec 16 §4.4: flight identification facts (route, local times,
    # takeoffs and landings) for every flight lacking them — new,
    # re-analysed, or stored before they existed. Facts, not analysis.
    from . import flight_ident as _flight_ident
    await _flight_ident.ensure_async(ws_dir, sources)

    # Update manifest + registry.
    if manifest.primary_tail_number is None and primary_ident:
        manifest.primary_tail_number = primary_ident
    if __version__ not in manifest.engine_version_seen:
        manifest.engine_version_seen.append(__version__)
    manifest.flight_count = len(list_flight_ids(ws_dir))
    manifest.updated_at = _now()
    save_manifest(ws_dir, manifest)

    effective_registry_path = registry_path if registry_path is not None else resolve_registry_path()
    if effective_registry_path.exists():
        _touch_registry_entry(
            effective_registry_path, manifest.id,
            flight_count=manifest.flight_count, log_folder_count=len(manifest.log_folders),
            last_opened_at=_now(),
        )

    return result


def scan_workspace(*args, **kwargs):
    """`scan_workspace_async` driven to the end at once — for disk sources
    (the server, the CLI); see log_sources.run_now."""
    return run_now(scan_workspace_async(*args, **kwargs))


GROUND_RUNS_REVIEWED = "admission_reviewed"


def flight_holding(ws_dir: Path, filename: str, key: Optional[str]) -> Optional[str]:
    """The flight that holds this recording: an import with its key (the
    recording's identity) — or, for a legacy keyless entry, its name."""
    for fid in list_flight_ids(ws_dir):
        src = load_sources(ws_dir, fid)
        for imp in (src.imports if src else []):
            if (key and imp.source_key == key) or (not key and imp.filename == filename):
                return fid
    return None


async def reopen_ground_runs_async(ws_dir: Path, sources: Callable = DISK,
                                   file_upload: Optional[Callable] = None) -> list[str]:
    """One-time migration (#8, Spec 02 §5.11.3): before ground runs and
    short flights were kept as flights, every session with no airborne
    phase was skipped as a ground session, engine running or not, and
    every flight under min_flight_duration_min as a short flight. This
    re-reads each such automatic entry and, for a short flight or a
    ground session whose engine ran:
    - a log in a watched folder: the entry is removed, and the log comes
      back through the scan as a new log (Sync's *Analyze*);
    - an uploaded log, read from the workspace's kept copy: it is handed to
      `file_upload(content, filename)`, once per distinct kept file, and
      the entry goes only once a flight verifiably holds that recording
      (flight_holding); a failed filing leaves the entry as it was, to be
      tried again. Without `file_upload` (the CLI) it is left for Sync.
    Entries the user made or overrode are left alone. The work is marked
    done (exclusions.json `admission_reviewed`) only when every entry is
    settled — not while a watched folder is unreachable, a log can't be
    read, or a filing hasn't verifiably succeeded (review R04, R05).
    Idempotent: a rerun reopens only what is still open. Returns the
    filenames reopened."""
    import hashlib
    data = _exclusions.load_exclusions(ws_dir)
    if data.get(GROUND_RUNS_REVIEWED):
        return []
    try:
        manifest = load_manifest(ws_dir)
    except (FileNotFoundError, OSError):
        return []
    candidates = [e for e in data.get("entries", [])
                  if e.get("source") == "auto" and e.get("category") in ("ground_session", "short_flight")
                  and not e.get("user_override")]
    if not candidates:
        data[GROUND_RUNS_REVIEWED] = True
        _exclusions.save_exclusions(ws_dir, data)
        return []
    # A folder that can't be listed now may hold any of these logs (R05).
    unreachable = False
    for lf in manifest.log_folders:
        if (await sources(lf).alist()) is None:
            unreachable = True
    reopened: list[str] = []
    unsettled = False
    folder_reopened: list[dict] = []
    uploads: dict[str, list] = {}          # sha256 of the kept file -> [(content, entry)]
    for e in candidates:
        fn = e["filename"]
        content, uploaded = None, False
        log = await find_log_file_by_name_async(manifest, fn, sources)
        if log is not None:
            try:
                content = await log.aread_bytes()
            except LogUnavailable:
                unsettled = True
                continue
            if e.get("source_key") and e["source_key"] != unit_source_key(content, fn):
                content = None                 # another recording under the name: try a kept copy
        if content is None:
            for path in uploaded_copies(ws_dir, fn):
                b = path.read_bytes()
                if not e.get("source_key") or e["source_key"] == unit_source_key(b, fn):
                    content, uploaded = b, True
                    break
        if content is None:
            if unreachable:
                unsettled = True               # it may be in the folder that can't be listed now
            continue                           # else no copy of this recording exists: stays skipped
        try:
            df, _info = load_log_bytes(content, fn)
        except Exception:
            continue                           # unreadable for good: stays skipped
        if e["category"] == "ground_session" and not _exclusions.engine_ran(df):
            continue                           # engine off: rightly skipped
        if uploaded:
            if file_upload is None:
                unsettled = True
                continue
            uploads.setdefault(hashlib.sha256(content).hexdigest(), []).append((content, dict(e)))
        else:
            folder_reopened.append(e)
    # Folder logs: the entry goes; the scan that follows offers the log.
    if folder_reopened:
        data["entries"] = [x for x in data["entries"] if not any(x is f for f in folder_reopened)]
        reopened += [f["filename"] for f in folder_reopened]
        _exclusions.save_exclusions(ws_dir, data)
    # Uploaded logs: file each distinct kept file once, then settle each
    # entry by what actually happened.
    for group in uploads.values():
        content, first = group[0]
        try:
            await file_upload(content, first["filename"])
        except Exception:                      # noqa: BLE001 — settled below by what was filed
            pass
        for _content, e in group:
            fn, key = e["filename"], e.get("source_key")
            now = _exclusions.load_exclusions(ws_dir)
            current = _exclusions._find_entry(now, fn)
            if flight_holding(ws_dir, fn, key):
                if current is not None and current.get("source") == "auto" and not current.get("user_override"):
                    now["entries"].remove(current)
                    _exclusions.save_exclusions(ws_dir, now)
                reopened.append(fn)
            else:
                if current is None:            # filing dropped it but filed nothing: put it back
                    now.setdefault("entries", []).append(e)
                    _exclusions.save_exclusions(ws_dir, now)
                unsettled = True
    if not unsettled:
        now = _exclusions.load_exclusions(ws_dir)
        now[GROUND_RUNS_REVIEWED] = True
        _exclusions.save_exclusions(ws_dir, now)
    return reopened


def reopen_ground_runs(*args, **kwargs):
    """`reopen_ground_runs_async` driven to the end at once (disk sources)."""
    return run_now(reopen_ground_runs_async(*args, **kwargs))


async def reclassify_existing_flights_async(ws_dir: Path, sources: Callable = DISK) -> list[dict]:
    """
    One-time migration helper, not run automatically by scan_workspace():
    re-applies classify_for_auto_exclusion() to every flight already in
    the workspace, for a workspace whose flights/ was built before that
    classifier existed in scan_workspace() at all (every folder-scanned
    workspace up to that fix ingested ground sessions, short flights,
    and files with a corrupt internal time gap as real flights, with no
    filtering whatsoever).

    A flight that now classifies as excludable is removed exactly like
    remove_flight() removes any other flight, and a fresh exclusions.json
    entry is written *before* the removal — so a rescan right after
    (whose "known fingerprints" check no longer finds this flight_id,
    since its flights/<id> is gone) re-discovers the same source file,
    re-classifies it the same way, and finds it already excluded rather
    than silently re-ingesting it. Returns one dict per flight removed:
    {"flight_id", "filename", "category", "reason"}.

    Not wired into scan_workspace()'s regular per-scan loop deliberately
    — every future scan only classifies genuinely NEW files, matching
    load_directory()'s "classified once, not re-litigated every run"
    model. Re-checking every already-known flight on every routine Sync
    would be a real, unbounded, unnecessary cost.
    """
    min_flight_duration_min = resolve_min_flight_duration_min()
    reclassified: list[dict] = []

    for fid in list_flight_ids(ws_dir):
        src = load_sources(ws_dir, fid)
        if src is None:
            continue
        found = (await read_source_bytes_async(ws_dir, src, sources))
        if found is None:
            continue  # source unreachable right now — leave it alone, not a false positive
        content, filename = found
        try:
            df, info = load_log_bytes(content, filename)
        except Exception:
            continue
        df = detect_phases(df, verbose=False)
        category, reason = _exclusions.classify_for_auto_exclusion(df, min_flight_duration_min)
        if category is None:
            continue

        version = info.raw.get("recording")
        key = unit_source_key(content, filename)
        if version:
            _exclusions.bind_recording(ws_dir, filename, key, version)
        _exclusions.add_auto_exclusion(ws_dir, filename, category, reason, key=key, recording=version)
        if not _exclusions.is_excluded(filename, _exclusions.load_exclusions(ws_dir), key):
            continue  # this exact filename was already overridden — leave it as a flight

        remove_flight(ws_dir, fid)
        reclassified.append({"flight_id": fid, "filename": filename, "category": category, "reason": reason})

    if reclassified:
        manifest = load_manifest(ws_dir)
        manifest.flight_count = len(list_flight_ids(ws_dir))
        manifest.updated_at = _now()
        save_manifest(ws_dir, manifest)

    return reclassified


def reclassify_existing_flights(*args, **kwargs):
    """`reclassify_existing_flights_async` driven to the end at once — for disk sources
    (the server, the CLI); see log_sources.run_now."""
    return run_now(reclassify_existing_flights_async(*args, **kwargs))


def engine_version_diagnostic(manifest: WorkspaceManifest) -> Optional[dict]:
    """
    Spec 02 §6.1: a workspace opened by an engine *older* than the newest
    version it has already seen is a downgrade — a host-level diagnostic,
    not one of Spec 01's engine diagnostics (this one belongs to the
    workspace, not the core).
    """
    def _tuple(v: str) -> tuple:
        try:
            return tuple(int(p) for p in v.split("."))
        except ValueError:
            return (0,)

    if not manifest.engine_version_seen:
        return None
    newest_seen = max(manifest.engine_version_seen, key=_tuple)
    if _tuple(__version__) < _tuple(newest_seen):
        return {
            "code": "WORKSPACE_NEWER_THAN_ENGINE",
            "severity": "warn",
            "message": f"This workspace was last written by engine {newest_seen}, "
                       f"newer than the running {__version__}.",
        }
    return None


# ── Annotations (Spec 02 §6.5, R3) ──────────────────────────────────────────
# annotations.json's shape was already fully specified — id/flight_id/ref/
# note/created_at/updated_at — just never implemented anywhere. One store
# per workspace, flat list; the host (server.py) does the flight_id/ref
# filtering, matching R3's "the engine only attaches."

_ANNOTATIONS_VERSION = "1"


def load_annotations(ws_dir: Path) -> dict:
    f = ws_dir / "annotations.json"
    if not f.exists():
        return {"version": _ANNOTATIONS_VERSION, "annotations": []}
    return json.loads(f.read_text())


def save_annotation(ws_dir: Path, flight_id: str, ref: dict, note: str, annotation_id: Optional[str] = None) -> dict:
    """Create (annotation_id is None) or update (edits note + sets
    updated_at, leaves created_at/flight_id/ref alone). Returns the
    saved annotation dict."""
    store = load_annotations(ws_dir)
    now = _now()
    if annotation_id:
        for a in store["annotations"]:
            if a["id"] == annotation_id:
                a["note"] = note
                a["updated_at"] = now
                _write_json(ws_dir / "annotations.json", store)
                return a
        # id given but not found — fall through and create fresh rather
        # than silently discarding the pilot's note.
    annotation = {
        "id": _new_id("ann"),
        "flight_id": flight_id,
        "ref": ref,
        "note": note,
        "created_at": now,
    }
    store["annotations"].append(annotation)
    _write_json(ws_dir / "annotations.json", store)
    return annotation


def delete_annotation(ws_dir: Path, annotation_id: str) -> bool:
    store = load_annotations(ws_dir)
    before = len(store["annotations"])
    store["annotations"] = [a for a in store["annotations"] if a["id"] != annotation_id]
    if len(store["annotations"]) == before:
        return False
    _write_json(ws_dir / "annotations.json", store)
    return True


def annotations_for_flight(ws_dir: Path, flight_id: str) -> list[dict]:
    return [a for a in load_annotations(ws_dir)["annotations"] if a["flight_id"] == flight_id]


def migrate_limit_annotations(ws_dir: Path, old: FlightAnalysis, fresh: FlightAnalysis) -> int:
    """
    Spec 09 Q6: before Spec 09, `limit_exceedances` had one insight per
    event, identified by a hash of its message text; now there is one per
    limit per flight, identified by limit (operations._limit_insight_id).
    On re-analysis, re-attach each note on an old per-event insight to
    the new per-limit insight for the same flight and limit. Several
    notes landing on one insight are joined into one, oldest first.
    Returns the number of notes moved. A no-op for an `old` analysis that
    already has limit ids.
    """
    from .contract import content_hash
    from .operations import _format_exceedance_text, _limit_insight_id

    if not old.exceedances or any(e.get("limit_id") for e in old.exceedances) or not fresh.limits:
        return 0

    def _match_limit_id(e: dict) -> Optional[str]:
        candidates = [lim for lim in fresh.limits
                      if lim["param"] == e["param"] and lim["limit_type"] == e["limit_type"]
                      and abs(lim["limit_value"] - e["limit_value"]) < 1e-9]
        if len(candidates) > 1:
            candidates = [lim for lim in candidates if lim["label"] == e["label"]] or candidates[:1]
        return candidates[0]["id"] if candidates else None

    new_id_by_old_id = {}
    for e in old.exceedances:
        text = f"⚠ {_format_exceedance_text(e)}"
        old_id = content_hash({"flight_id": old.flight_id, "topic_id": "limit_exceedances",
                               "trigger": "threshold", "text": text})[:16]
        lid = _match_limit_id(e)
        if lid:
            new_id_by_old_id[old_id] = _limit_insight_id(fresh.flight_id, lid, "exceedance")

    store = load_annotations(ws_dir)
    moved = 0
    kept: list[dict] = []
    by_new_id: dict[str, dict] = {
        a["ref"]["insight_id"]: a for a in store["annotations"]
        if a["flight_id"] == old.flight_id and a.get("ref", {}).get("kind") == "insight"
    }
    for a in sorted(store["annotations"], key=lambda a: a.get("created_at", "")):
        ref = a.get("ref", {})
        new_id = new_id_by_old_id.get(ref.get("insight_id")) if (
            a["flight_id"] == old.flight_id and ref.get("kind") == "insight") else None
        if new_id is None:
            kept.append(a)
            continue
        moved += 1
        target = by_new_id.get(new_id)
        if target is None:
            a["ref"] = {"kind": "insight", "insight_id": new_id}
            a["updated_at"] = _now()
            by_new_id[new_id] = a
            kept.append(a)
        else:
            target["note"] = f"{target['note']}\n\n{a['note']}"
            target["updated_at"] = _now()
    if moved:
        store["annotations"] = sorted(kept, key=lambda a: a.get("created_at", ""))
        _write_json(ws_dir / "annotations.json", store)
    return moved


# ── Journal (Spec 14 §6, v0.10) ─────────────────────────────────────────────
# journal.json, next to annotations.json: the register of decisions in
# force. One entry per live decision, keyed by its source record
# (JOURNAL_KEY below): reversing the decision removes the entry, editing
# it updates the entry in place. History is not kept here — filters keep
# their own (Spec 09 §9), and since Spec 14 v0.13 there is no Settings
# changelog (an old settings_changelog.json is left on disk, unread). The
# counted effect is computed live by the server when the page opens;
# nothing about it is stored.
#
# Entry keys, by kind:
#   limit_filter    filter id            exclusion       flight id
#   rule_edit       topic id             reference_pin   metric id
#   disabled_topic  topic id             annotation      annotation id
#   changed_setting setting id (v0.13: "outlier_z_threshold", "recent_window",
#                   "outlier_z_threshold_overrides:<metric>", …)
#   acknowledged_insight  insight id (Spec 11; nothing writes it yet)

_JOURNAL_VERSION = "2"

# server.py runs a ThreadingHTTPServer — one thread per request — so two
# clients opening the same workspace at once (Spec 14 §9 acceptance 12)
# can import concurrently in this one process. One process-wide RLock
# around every journal.json read-modify-write keeps that to one entry per
# source record.
_JOURNAL_LOCK = threading.RLock()

_UNSET: Any = object()


def migrate_journal_store(store: dict) -> tuple[dict, dict, dict]:
    """v1 (a log: open/closed entries, one per action) -> v2 (a register).
    Closed entries are dropped; several open entries for the same key
    collapse to the most recent one (created_at: the earliest of them).
    Returns (store, report, id_map) — id_map sends each merged-away id to
    the surviving entry's id, so reference-change markers can follow."""
    entries = store.get("entries", [])
    open_entries = [e for e in entries if e.get("status", "open") != "closed"]
    dropped_closed = len(entries) - len(open_entries)
    groups: dict[tuple, list[dict]] = {}
    for e in open_entries:
        groups.setdefault((e["kind"], e.get("ref_id")), []).append(e)
    out, id_map, merged = [], {}, 0
    for group in groups.values():
        group.sort(key=lambda e: e.get("updated_at") or e.get("at") or "")
        survivor = group[-1]
        merged += len(group) - 1
        for e in group[:-1]:
            id_map[e["id"]] = survivor["id"]
        created = min(e.get("created_at") or e.get("at") or "" for e in group)
        out.append({
            "id": survivor["id"], "kind": survivor["kind"], "ref_id": survivor.get("ref_id"),
            "what": survivor.get("what"), "where": survivor.get("where"),
            "reason": survivor.get("reason"), "note": survivor.get("note"),
            "created_at": created, "updated_at": survivor.get("updated_at") or survivor.get("at") or created,
        })
    report = {"dropped_closed": dropped_closed, "merged": merged, "kept": len(out), "at": _now()}
    return {"version": _JOURNAL_VERSION, "entries": out, "migrated_from_v1": report}, report, id_map


def _remap_reference_change_causes(ws_dir: Path, id_map: dict, dropped_ids: set) -> None:
    """After migration: markers caused by a merged-away entry point at its
    survivor; markers still open for a dropped (closed) entry resolve —
    the decision that caused them is no longer in force."""
    store = load_reference_changes(ws_dir)
    changed = False
    for m in store["markers"]:
        cause = m.get("cause_journal_entry_id")
        if cause in id_map:
            m["cause_journal_entry_id"] = id_map[cause]
            changed = True
        elif cause in dropped_ids and not m.get("resolved"):
            m["resolved"] = True
            changed = True
    if changed:
        _write_json(ws_dir / "reference_changes.json", store)


def load_journal(ws_dir: Path) -> dict:
    f = ws_dir / "journal.json"
    if not f.exists():
        return {"version": _JOURNAL_VERSION, "entries": []}
    store = json.loads(f.read_text())
    if store.get("version") == _JOURNAL_VERSION:
        return store
    with _JOURNAL_LOCK:
        store = json.loads(f.read_text())
        if store.get("version") == _JOURNAL_VERSION:
            return store
        before_ids = {e["id"] for e in store.get("entries", [])}
        migrated, _report, id_map = migrate_journal_store(store)
        kept = {e["id"] for e in migrated["entries"]}
        _remap_reference_change_causes(ws_dir, id_map, before_ids - kept - set(id_map))
        _write_json(f, migrated)
        return migrated


def get_journal_entry(ws_dir: Path, *, kind: Optional[str] = None, ref_id: Optional[str] = None,
                      entry_id: Optional[str] = None) -> Optional[dict]:
    for e in load_journal(ws_dir)["entries"]:
        if entry_id is not None and e["id"] == entry_id:
            return e
        if entry_id is None and e["kind"] == kind and e.get("ref_id") == ref_id:
            return e
    return None


def upsert_journal_entry(
    ws_dir: Path, *, kind: str, ref_id: str, what: str, where: Optional[dict] = None,
    reason: Any = _UNSET, note: Any = _UNSET, at: Optional[str] = None, create_only: bool = False,
) -> dict:
    """The decision `kind`/`ref_id` is in force: create its entry, or
    update the existing one in place (current values, updated_at; a
    confirmed notice is cleared — the decision changed). `create_only`
    leaves an existing entry untouched (the import)."""
    with _JOURNAL_LOCK:
        store = load_journal(ws_dir)
        now = at or _now()
        for e in store["entries"]:
            if e["kind"] == kind and e.get("ref_id") == ref_id:
                if create_only:
                    return e
                e["what"] = what
                if where is not None:
                    e["where"] = where
                if reason is not _UNSET:
                    e["reason"] = reason
                if note is not _UNSET:
                    e["note"] = note
                e["updated_at"] = _now()
                e.pop("confirmed", None)
                _write_json(ws_dir / "journal.json", store)
                return e
        entry = {
            "id": _new_id("jnl"), "kind": kind, "ref_id": ref_id, "what": what, "where": where,
            "reason": None if reason is _UNSET else reason, "note": None if note is _UNSET else note,
            "created_at": now, "updated_at": now,
        }
        store["entries"].append(entry)
        _write_json(ws_dir / "journal.json", store)
        return entry


def rewrite_journal_entry(ws_dir: Path, entry_id: str, **fields: Any) -> Optional[dict]:
    """Spec 14 v0.20 §6.1: replace an entry's derived text (a research
    finding's line, read again from its notebook) without dating it — the
    decision didn't change, only how it is worded."""
    with _JOURNAL_LOCK:
        store = load_journal(ws_dir)
        for e in store["entries"]:
            if e["id"] == entry_id:
                if all(e.get(k) == v for k, v in fields.items()):
                    return e
                e.update(fields)
                _write_json(ws_dir / "journal.json", store)
                return e
        return None


def remove_journal_entry(ws_dir: Path, *, kind: str, ref_id: str) -> Optional[dict]:
    """The decision is no longer in force: remove its entry, and resolve
    the reference-change markers it caused."""
    with _JOURNAL_LOCK:
        store = load_journal(ws_dir)
        hit = next((e for e in store["entries"] if e["kind"] == kind and e.get("ref_id") == ref_id), None)
        if hit is None:
            return None
        store["entries"] = [e for e in store["entries"] if e is not hit]
        _write_json(ws_dir / "journal.json", store)
    resolve_reference_changes_for_cause(ws_dir, hit["id"])
    return hit


def confirm_journal_notice(ws_dir: Path, entry_id: str, notice: str) -> Optional[dict]:
    """Spec 14 §6.2: the pilot has seen a change notice and keeps the
    decision as it is; the notice stays cleared until the decision is
    edited (upsert clears it)."""
    with _JOURNAL_LOCK:
        store = load_journal(ws_dir)
        for e in store["entries"]:
            if e["id"] == entry_id:
                e.setdefault("confirmed", {})[notice] = _now()
                _write_json(ws_dir / "journal.json", store)
                return e
        return None


def uploaded_path(ws_dir: Path, flight_id: str, imp: "ImportRecord") -> Path:
    """Where an uploaded import's bytes are kept: its relative_path (the
    file's own name; for one session of a multi-session file, the whole
    file's name, while imp.filename names the session)."""
    return ws_dir / "flights" / flight_id / (imp.relative_path or imp.filename)


def uploaded_copy(ws_dir: Path, flight_id: str) -> Optional[tuple[Path, str]]:
    """(kept file, name to load it by) of the analysed uploaded import, if
    the workspace kept it."""
    imp = analysed_import(load_sources(ws_dir, flight_id))
    if imp is None or imp.log_folder_path != UPLOADED_SOURCE:
        return None
    p = uploaded_path(ws_dir, flight_id, imp)
    return (p, imp.filename) if p.is_file() else None


def source_filename(ws_dir: Path, flight_id: str) -> Optional[str]:
    """The log's real file name for display: the workspace's own copy if
    it kept one, else the last import recorded in sources.json."""
    d = ws_dir / "flights" / flight_id
    src = load_sources(ws_dir, flight_id)
    imp = analysed_import(src)
    if imp is not None and imp.via == "dynon":
        return imp.filename
    if imp is not None and imp.log_folder_path == UPLOADED_SOURCE and uploaded_path(ws_dir, flight_id, imp).is_file():
        return imp.filename   # the analysed one of two kept copies (an AXIS pair, v0.16)
    if d.is_dir():
        others = [p.name for p in d.iterdir() if p.name not in FLIGHT_DOCUMENTS]
        if others:
            return others[0]
    return imp.filename if imp else None


def reconcile_journal(ws_dir: Path, *, active_rules: Optional[dict] = None, shipped_rules: Optional[dict] = None) -> None:
    """
    Make the register match the decisions actually in force (Spec 14 §6,
    v0.10). Imports a decision with no entry — filters, exclusions, pins
    and annotations made before journal.json existed, and rule edits /
    disabled topics found in rules/active.json — as an ordinary entry
    dated to its own record where it has one, else to now; and removes an
    entry whose decision no longer exists (reversed outside Journal, or
    the store edited by hand). Idempotent and keyed on the source record,
    and one critical section, so two clients opening a workspace at once
    produce one entry per decision (acceptance 12).
    """
    with _JOURNAL_LOCK:
        live: dict[tuple, dict] = {}
        for f in load_filters(ws_dir)["filters"]:
            live[("limit_filter", f["id"])] = {
                "what": f"Filter: {target_label(f['target'])}", "where": {"target": f["target"]},
                "note": f.get("note"), "at": f.get("created_at"),
            }
        for a in load_annotations(ws_dir)["annotations"]:
            live[("annotation", a["id"])] = {
                "what": a["note"][:80], "where": {"flight_id": a["flight_id"], "ref": a["ref"]}, "at": a.get("created_at"),
            }
        selection = load_selection(ws_dir)
        for metric_id, ref in ((selection.baseline_config or {}).get("pinned_references") or {}).items():
            live[("reference_pin", metric_id)] = {
                "what": metric_id, "where": {"metric_id": metric_id}, "note": ref.get("label"), "at": ref.get("set_at"),
            }
        from .aircraft_config import decisions
        for ref, title, _ in decisions(ws_dir):
            live[("changed_setting", ref)] = {"what": title, "where": {"setting": ref, "tab": "aircraft"}}
        # Spec 14 v0.14 §5.3: each channel assignment is a changed setting.
        for raw, value in load_workspace_settings(ws_dir).channel_assignments.items():
            ref = f"channel_assignment:{raw}"
            live[("changed_setting", ref)] = {
                "what": channel_assignment_title(raw, value), "where": {"setting": ref, "tab": "engine"},
            }
        for d in setting_decisions(selection.baseline_config):
            live[("changed_setting", d["ref_id"])] = {
                "what": f"Setting: {d['label']}", "where": {"setting": d["ref_id"], "tab": "reference"},
            }
        for e in selection.excluded:
            fid = e["flight_id"]
            live[("exclusion", fid)] = {
                "what": source_filename(ws_dir, fid) or fid, "where": {"flight_id": fid}, "reason": e.get("reason"),
            }
        if active_rules is not None and shipped_rules is not None:
            for topic_id, kind in rule_decisions(active_rules, shipped_rules):
                live[(kind, topic_id)] = {"what": f"Rule: {topic_id}", "where": {"topic_id": topic_id}}

        store = load_journal(ws_dir)
        stale = [e for e in store["entries"]
                 if e["kind"] in _RECONCILED_KINDS and (e["kind"], e.get("ref_id")) not in live
                 and (e["kind"] not in ("rule_edit", "disabled_topic") or active_rules is not None)]
        for e in stale:
            remove_journal_entry(ws_dir, kind=e["kind"], ref_id=e["ref_id"])
        for (kind, ref_id), d in live.items():
            upsert_journal_entry(
                ws_dir, kind=kind, ref_id=ref_id, what=d["what"], where=d.get("where"),
                reason=d.get("reason"), note=d.get("note"), at=d.get("at"), create_only=True,
            )


_RECONCILED_KINDS = ("limit_filter", "annotation", "reference_pin", "exclusion", "rule_edit", "disabled_topic",
                     "changed_setting")


def strip_rule_comments(x: Any) -> Any:
    """Drop "_comment"-style keys at every level — they aren't settings."""
    if isinstance(x, dict):
        return {k: strip_rule_comments(v) for k, v in x.items() if not k.startswith("_")}
    if isinstance(x, list):
        return [strip_rule_comments(v) for v in x]
    return x


def _rule_body(topic: Optional[dict]) -> dict:
    """A topic's rule without its enabled flag or comments — what a
    rule_edit entry is about (enabled is the disabled_topic entry's)."""
    return {k: v for k, v in strip_rule_comments(topic or {}).items() if k != "enabled"}


def rule_decisions(active_rules: dict, shipped_rules: dict) -> list[tuple[str, str]]:
    """(topic_id, kind) for every rule decision in force: "rule_edit" when
    a topic's rule differs from shipped, "disabled_topic" when the pilot
    has turned off a topic shipped enabled."""
    out = []
    shipped = shipped_rules.get("rules", {})
    for topic_id, topic in active_rules.get("rules", {}).items():
        base = shipped.get(topic_id)
        if base is None:
            continue
        if _rule_body(topic) != _rule_body(base):
            out.append((topic_id, "rule_edit"))
        if not topic.get("enabled", True) and base.get("enabled", True):
            out.append((topic_id, "disabled_topic"))
    return out


# ── Changed settings (Spec 14 v0.13 §5, §6.1) ───────────────────────────────
# A results-affecting setting that differs from shipped is a decision in
# force, derived like a rule edit: one entry per setting, per-metric
# values one per metric. The settings are FleetSelection.baseline_config's
# fields; pinned_references are not settings (they are reference_pin
# entries). Display-only settings (units, reopen-on-launch, anonymise
# default, chart presets, tail-number aliases) never appear here.

# (setting id, baseline_config keys, label). The recent window is one
# setting made of three numbers.
_SCALAR_SETTINGS = (
    ("outlier_z_threshold", ("outlier_z_threshold",), "Outlier z-threshold"),
    ("recent_window", ("recent_window_hours", "recent_window_min_flights", "recent_window_max_flights"), "Recent window"),
    ("om_margin_fraction", ("om_margin_fraction",), "OM margin fraction"),
    ("membership", ("membership",), "Reference membership"),
    ("frequency_delta", ("frequency_delta",), "Event-frequency drift threshold"),
)
# (baseline_config field, label): a {metric_id: value} map, shipped empty.
_PER_METRIC_SETTINGS = (
    ("outlier_z_threshold_overrides", "Outlier z-threshold"),
    ("band_kind_by_metric", "Weather band"),
)


def channel_assignment_title(raw: str, target, sources: Optional[list] = None, ignore_value=None) -> str:
    """"Log channels — analog 7 is CO ppm (AXIS)" (Spec 14 v0.14 §5.3);
    with an ignore value, "…, 254 is not a reading" (v0.15)."""
    if isinstance(target, dict):
        ignore_value = target.get("ignore_value") if ignore_value is None else ignore_value
        target = target.get("channel")
    from .channels import CHANNEL_REGISTRY
    cdef = CHANNEL_REGISTRY.get(target)
    name = target if cdef is None else (f"{cdef.label} {cdef.unit}" if cdef.unit and cdef.unit not in cdef.label else cdef.label)
    src = f" ({', '.join(sources)})" if sources else ""
    ignore = f", {float(ignore_value):g} is not a reading" if ignore_value is not None else ""
    return f"Log channels — analog {raw.rsplit('_', 1)[-1]} is {name}{ignore}{src}"


def channel_assignment_value(target: str, ignore_value=None):
    """The stored form of one assignment: the bare channel id, or with an
    ignore value {"channel", "ignore_value"} (Spec 14 v0.15 §5.3)."""
    return target if ignore_value is None else {"channel": target, "ignore_value": ignore_value}


def shipped_baseline_config() -> dict:
    """Every setting at its shipped value."""
    from .filters import FREQUENCY_DELTA
    return {**DEFAULT_BASELINE_CONFIG, "frequency_delta": FREQUENCY_DELTA}


def setting_decisions(baseline_config: Optional[dict]) -> list[dict]:
    """Each setting that differs from shipped: {ref_id, label, field,
    metric_id, current, shipped}. `current`/`shipped` hold the setting's
    keys; a per-metric value's shipped is None (no per-metric value: it
    follows the global setting). An absent key is at shipped."""
    bc = baseline_config or {}
    shipped = shipped_baseline_config()
    out = []
    for ref_id, keys, label in _SCALAR_SETTINGS:
        current = {k: bc.get(k, shipped[k]) for k in keys}
        base = {k: shipped[k] for k in keys}
        if current != base:
            out.append({"ref_id": ref_id, "label": label, "field": None, "metric_id": None,
                        "current": current, "shipped": base})
    for field, label in _PER_METRIC_SETTINGS:
        for metric_id, value in sorted((bc.get(field) or {}).items()):
            if value is None:
                continue
            out.append({"ref_id": f"{field}:{metric_id}", "label": f"{label} — {metric_id}", "field": field,
                        "metric_id": metric_id, "current": {field: {metric_id: value}}, "shipped": None})
    return out


def baseline_config_with_setting_reset(baseline_config: Optional[dict], ref_id: str) -> dict:
    """`baseline_config` with one setting back at shipped and everything
    else — other settings, pinned references — untouched."""
    bc = dict(baseline_config or {})
    shipped = shipped_baseline_config()
    for sid, keys, _label in _SCALAR_SETTINGS:
        if sid == ref_id:
            for k in keys:
                bc[k] = shipped[k]
            return bc
    field, _, metric_id = ref_id.partition(":")
    if field in dict(_PER_METRIC_SETTINGS) and metric_id:
        per = dict(bc.get(field) or {})
        per.pop(metric_id, None)
        bc[field] = per
        return bc
    raise ValueError(f"unknown setting {ref_id!r}")


# ── Reference-change markers (Spec 14 §7.1) ─────────────────────────────────
# reference_changes.json: when excluding a flight changes another
# flight's insight verdict (computed by server.py at exclude time, since
# that's the one place both the before- and after-exclusion fleet are in
# hand), that flight gets a marker here — "reference changed" on its
# card — until the exclusion that caused it is reverted.

_REFERENCE_CHANGES_VERSION = "1"


def load_reference_changes(ws_dir: Path) -> dict:
    f = ws_dir / "reference_changes.json"
    if not f.exists():
        return {"version": _REFERENCE_CHANGES_VERSION, "markers": []}
    return json.loads(f.read_text())


def add_reference_change_marker(
    ws_dir: Path, *, flight_id: str, cause_journal_entry_id: str, cause_kind: str, reason: str,
    cause_flight_id: Optional[str] = None, cause_topic_id: Optional[str] = None,
) -> dict:
    """One marker kind, two causes (Spec 14 §7.1's "reference changed"
    and §7.2's "rule changed" are the same card-level signal — something
    about this flight's verdict moved for a reason that isn't this
    flight's own data): cause_kind "exclusion" (cause_flight_id is what
    Revert re-includes) or "rule_edit" (cause_topic_id + the causing
    Journal entry's own before/after is what Revert restores)."""
    store = load_reference_changes(ws_dir)
    marker = {
        "id": _new_id("rfc"), "flight_id": flight_id, "at": _now(),
        "cause_journal_entry_id": cause_journal_entry_id, "cause_kind": cause_kind,
        "cause_flight_id": cause_flight_id, "cause_topic_id": cause_topic_id,
        "reason": reason, "resolved": False,
    }
    store["markers"].append(marker)
    _write_json(ws_dir / "reference_changes.json", store)
    return marker


def open_reference_changes_for_flight(ws_dir: Path, flight_id: str) -> list[dict]:
    return [m for m in load_reference_changes(ws_dir)["markers"] if m["flight_id"] == flight_id and not m["resolved"]]


def resolve_reference_changes_for_cause(ws_dir: Path, cause_journal_entry_id: str) -> int:
    store = load_reference_changes(ws_dir)
    n = 0
    for m in store["markers"]:
        if m["cause_journal_entry_id"] == cause_journal_entry_id and not m["resolved"]:
            m["resolved"] = True
            n += 1
    if n:
        _write_json(ws_dir / "reference_changes.json", store)
    return n


# ── Limit filters (Spec 09 §9) ──────────────────────────────────────────────
# filters.json, next to annotations.json: the pilot's filters on OM limits.
# Validation is the engine's (filters.validate_filter); this layer stores
# what it's given and keeps each filter's history.

_FILTERS_VERSION = "1"
_FILTER_CONDITION_KEYS = ("magnitude", "duration", "phases")   # phases: Spec 09 v0.20 §7.5
_FILTER_EDITABLE_KEYS = ("magnitude", "duration", "phases", "note")


def load_filters(ws_dir: Path) -> dict:
    """filters.json, every record in the Spec 09 v0.18 shape: a pre-v0.18
    record (top-level limit_id) is migrated to target {kind: "limit"} on
    read; any save writes the new shape."""
    from .filters import migrate_filter
    f = ws_dir / "filters.json"
    if not f.exists():
        return {"version": _FILTERS_VERSION, "filters": []}
    store = json.loads(f.read_text())
    store["filters"] = [migrate_filter(x) for x in store.get("filters", [])]
    return store


def _save_filter_store(ws_dir: Path, store: dict) -> None:
    _write_json(ws_dir / "filters.json", store)


def get_filter(ws_dir: Path, filter_id: str) -> Optional[dict]:
    return next((f for f in load_filters(ws_dir)["filters"] if f["id"] == filter_id), None)


def save_filter(ws_dir: Path, fields: dict, reference_flight_ids: Optional[list[str]] = None,
                engine_hours: Optional[float] = None) -> dict:
    """
    Create (no `id` in `fields`) or edit a filter. `fields` carries
    target ({kind: "limit", limit_id} | {kind: "cas", cas_id}), magnitude
    and/or duration, note and optionally created_from.
    `reference_flight_ids` is the reference the caller chose (§8.1): given
    on create, and on an edit that changes the band or duration, which
    resets the reference. A condition absent from `fields` is removed.
    Returns the saved filter.
    """
    store = load_filters(ws_dir)
    now = _now()
    existing = next((f for f in store["filters"] if f["id"] == fields.get("id")), None) if fields.get("id") else None
    if existing is None:
        flt = {
            "id": _new_id("flt"),
            "target": _filter_target(fields),
            **{k: fields[k] for k in _FILTER_CONDITION_KEYS if fields.get(k)},
            "note": fields.get("note") or "",
            "reference": {"flight_ids": list(reference_flight_ids or []), "set_at": now},
            "created_at": now,
            "history": [],
        }
        if fields.get("created_from"):
            flt["created_from"] = fields["created_from"]
        if fields.get("copied_from"):
            flt["copied_from"] = fields["copied_from"]
        if engine_hours is not None:
            flt["created_engine_hours"] = engine_hours
        flt["history"].append({"at": now, "action": "created",
                               "after": {k: flt[k] for k in _FILTER_EDITABLE_KEYS if k in flt}})
        store["filters"].append(flt)
        _save_filter_store(ws_dir, store)
        return flt

    before = {k: existing[k] for k in _FILTER_EDITABLE_KEYS if k in existing}
    for k in _FILTER_CONDITION_KEYS:
        if fields.get(k):
            existing[k] = fields[k]
        else:
            existing.pop(k, None)
    existing["note"] = fields.get("note") or ""
    after = {k: existing[k] for k in _FILTER_EDITABLE_KEYS if k in existing}
    if before == after:
        return existing
    existing["updated_at"] = now
    if reference_flight_ids is not None:
        existing["reference"] = {"flight_ids": list(reference_flight_ids), "set_at": now}
    existing["history"].append({"at": now, "action": "edited", "before": before, "after": after})
    _save_filter_store(ws_dir, store)
    return existing


def _filter_target(fields: dict) -> dict:
    """A save's target, accepting a bare limit_id from an older caller."""
    if fields.get("target"):
        return fields["target"]
    return {"kind": "limit", "limit_id": fields["limit_id"]}


def filter_conditions_changed(old: dict, fields: dict) -> bool:
    """Did an edit change the band, the duration or (v0.20) the excluded
    phases — which resets the reference, §8.1 — as opposed to only the note?"""
    return any((old.get(k) or None) != (fields.get(k) or None) for k in _FILTER_CONDITION_KEYS)


def delete_filter(ws_dir: Path, filter_id: str) -> bool:
    """Removing a filter deletes the record; its history goes with it (§9)."""
    store = load_filters(ws_dir)
    before = len(store["filters"])
    store["filters"] = [f for f in store["filters"] if f["id"] != filter_id]
    if len(store["filters"]) == before:
        return False
    _save_filter_store(ws_dir, store)
    return True


def review_filter(ws_dir: Path, filter_id: str, engine_hours: Optional[float]) -> Optional[dict]:
    """§8.2 "Mark reviewed": records when (time and engine hours). Clears
    Breached and Review due; Drifting clears only when its condition
    stops holding or the filter is re-baselined."""
    store = load_filters(ws_dir)
    flt = next((f for f in store["filters"] if f["id"] == filter_id), None)
    if flt is None:
        return None
    now = _now()
    flt["reviewed_at"] = now
    flt["reviewed_engine_hours"] = engine_hours
    flt["history"].append({"at": now, "action": "reviewed", "after": {"reviewed_engine_hours": engine_hours}})
    _save_filter_store(ws_dir, store)
    return flt


def rebaseline_filter(ws_dir: Path, filter_id: str, reference_flight_ids: list[str]) -> Optional[dict]:
    """§8.1 re-baseline: a fresh reference of the most recent flights,
    accepting the aircraft's current behaviour as the new normal."""
    store = load_filters(ws_dir)
    flt = next((f for f in store["filters"] if f["id"] == filter_id), None)
    if flt is None:
        return None
    now = _now()
    before = len(flt.get("reference", {}).get("flight_ids", []))
    flt["reference"] = {"flight_ids": list(reference_flight_ids), "set_at": now}
    flt["history"].append({"at": now, "action": "rebaselined",
                           "before": {"reference_flights": before},
                           "after": {"reference_flights": len(reference_flight_ids)}})
    _save_filter_store(ws_dir, store)
    return flt
