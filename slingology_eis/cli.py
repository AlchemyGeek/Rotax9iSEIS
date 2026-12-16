"""
cli.py — the `slingology-eis` command (Spec 01 §7.1).

A thin client: converts paths to bytes, calls the §7 operations
in-process, and prints a renderer's output (text or --json). No
analysis logic lives here.

Diagnostics/progress go to stderr; the operation's result (text report
or JSON) goes to stdout. Exit codes: 0 success, 1 operation failed,
2 usage error.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

from . import __version__
from . import exclusions as _exclusions
from . import serialize as _json_serialize
from . import data_location as _data_location
from . import workspace as _workspace
from .phases import AIRBORNE_PHASES
from .contract import content_hash
from .limits import _resolve_engine_name, limit_catalog, load_engine_config
from .loader import deduplicate_flights, find_duplicate_flights, flight_fingerprint
from .loader import flight_id as _compute_flight_id
from .loader import load_directory, load_log, load_log_bytes, log_units, split_session_name
from .operations import (
    EcuAnalysis,
    FlightAnalysis,
    FleetAnalysis,
    InsightSet,
    analyze_ecu,
    analyze_flight,
    evaluate_insights,
    get_topic_help,
    update_fleet,
)
from .rules import validate_rules, what_if_rules
from .resources import resource

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PACKAGED_HOME = Path.home() / "SlingologyEIS"
# Spec 04 §9.3: the CLI's log folders are on this machine's disk, added
# by path — the same log-source factory the HTTP server installs.
from .log_sources import DISK as _DISK_SOURCES  # noqa: E402


class CliUsageError(Exception):
    """Exit code 2."""


class CliOperationError(Exception):
    """Exit code 1."""


# ── --logs / --workspace default resolution (Spec 01 §7.1) ──────────────────

def _is_git_checkout(start: Path) -> bool:
    cur = start
    for _ in range(6):
        if (cur / ".git").exists():
            return True
        if cur.parent == cur:
            return False
        cur = cur.parent
    return False


def resolve_logs_dir(cli_arg: Optional[str]) -> Path:
    if cli_arg:
        return Path(cli_arg)
    if (_PACKAGED_HOME / "logs").is_dir():
        return _PACKAGED_HOME / "logs"
    if _is_git_checkout(_REPO_ROOT):
        return _REPO_ROOT / "data" / "logs"
    raise CliUsageError(
        "No --logs given, no packaged install found at "
        f"{_PACKAGED_HOME}, and not running from a git checkout. Pass --logs DIR."
    )


def resolve_workspace_dir(cli_arg: Optional[str]) -> Path:
    """
    Spec 01 v0.6 §7.1 (Q10, resolved): when a value is given, it's tried
    first as a registered workspace name/id (looked up in Spec 02's
    registry); if that doesn't match anything, it's treated exactly as
    before — a literal directory path. That literal-path fallback is
    `resolve_workspace_ref`'s own behavior, so this only adds the lookup,
    it doesn't change what happens when the lookup finds nothing — a
    developer-checkout invocation that predates the registry keeps
    working unmodified. With no value given: a configured data location
    (environment or location file) wins — its active workspace, or a usage
    error if it has none (Spec 04 D8); with nothing configured, the
    packaged install, else a git checkout, else a usage error, as before.
    """
    if cli_arg:
        registry_path = _workspace.resolve_registry_path()
        workspaces_root = _workspace.resolve_workspaces_root()
        return _workspace.resolve_workspace_ref(cli_arg, registry_path, workspaces_root)
    loc = _data_location.resolve()
    if loc.source in ("environment", "chosen"):
        # Spec 02 §5.8.1, Spec 04 D8: a configured data location wins in
        # every context — its active workspace, and never the checkout's
        # data/ behind its back when it has none yet.
        registry_path = loc.root / "registry.json"
        registry = _workspace.load_registry(registry_path)
        if registry.workspaces:
            last = _workspace.load_app_settings(registry_path).last_active_workspace_id
            match = next((w for w in registry.workspaces if w.id == last), registry.workspaces[0])
            return loc.root / "workspaces" / match.id
        raise CliUsageError(
            f"No workspace in the data location {loc.root} yet. Create one with "
            "`slingology-eis workspace create NAME --engine MODEL`, or pass --workspace."
        )
    if (_PACKAGED_HOME / "workspace").is_dir():
        return _PACKAGED_HOME / "workspace"
    if _is_git_checkout(_REPO_ROOT):
        return _REPO_ROOT / "data"
    raise CliUsageError(
        "No --workspace given, no packaged install found at "
        f"{_PACKAGED_HOME}, and not running from a git checkout. Pass --workspace DIR."
    )


def _resolve_log_path(log_arg: str, logs_dir: Path) -> Path:
    p = Path(log_arg)
    if p.is_absolute() or p.exists():
        return p
    return logs_dir / log_arg


def _log_at(log_arg: str, logs_dir: Path) -> tuple[Path, str]:
    """A log argument as (physical file, name to load it by). A Dynon
    session is named `<file>#sNN`: the suffix selects a session inside the
    file and is never part of the path (loader.split_session_name)."""
    base, idx = split_session_name(Path(log_arg).name)
    if idx is None:
        path = _resolve_log_path(log_arg, logs_dir)
        return path, path.name
    return _resolve_log_path(str(Path(log_arg).with_name(base)), logs_dir), Path(log_arg).name


def _log_units_of(logs: list[tuple[Path, str]]):
    """(physical file, bytes, unit name) for each (file, name) asked for:
    a name with a session selector is that session; a plain name is every
    log unit of the file — one, or one per session of a multi-session
    Dynon file. A file that can't be read yields no bytes, so its error is
    reported where it is analysed."""
    for p, name in logs:
        try:
            data = p.read_bytes()
        except OSError:
            yield p, None, name
            continue
        if split_session_name(name)[1] is not None:
            yield p, data, name
            continue
        for unit, _key in log_units(data, p.name):
            yield p, data, unit


# ── anonymize (Spec 01 §10) ──────────────────────────────────────────────────

def anonymize(flight_analysis_dict: dict) -> dict:
    """Strip aircraft_ident, system_id, and filename airport hints from a
    FlightAnalysis dict. GPS coordinates never appear in the contract's
    header/metrics (only raw series data would carry them, §8.7 — not
    produced by this CLI yet), so there's nothing to strip there today."""
    d = json.loads(json.dumps(flight_analysis_dict))
    header = d.get("header")
    if isinstance(header, dict):
        if isinstance(header.get("aircraft"), dict):
            header["aircraft"] = {"ident": None, "system_id": None}
        header["airport_hint"] = None
    return d


# ── logging / output helpers ─────────────────────────────────────────────────

def _log(message: str, quiet: bool) -> None:
    if not quiet:
        print(message, file=sys.stderr)


def _print_json(obj) -> None:
    print(_json_serialize.dumps(obj, indent=2))


# ── text rendering ────────────────────────────────────────────────────────

def render_report(fa: FlightAnalysis, iset: InsightSet) -> str:
    h = fa.header
    lines = ["=" * 70, "  SLINGOLOGY EIS — FLIGHT REPORT"]
    ident = (h.get("aircraft") or {}).get("ident") or "—"
    lines.append(f"  {ident}")
    lines.append(f"  Date:         {h.get('date', '—')}")
    lines.append(f"  Airport:      {h.get('airport_hint') or '—'}")
    eh_start, eh_end = h.get("engine_hours_start"), h.get("engine_hours_end")
    eh_str = f"{eh_start if eh_start is not None else '—'}h → {eh_end if eh_end is not None else '—'}h"
    lines.append(f"  Engine hrs:   {eh_str}")
    lines.append("=" * 70)

    for w in iset.header_warnings:
        lines.append(f"\n  ⚠ {w['message']}")

    for topic in iset.topics:
        title = topic["topic_id"].replace("_", " ").upper()
        lines.append(f"\n── {title} " + "─" * max(0, 58 - len(title)))
        if topic.get("enabled") is False:
            lines.append("  (disabled)")
            continue
        lines.append(f"  Analysis: {topic['analysis']['text']}")
        for insight in topic["insights"]:
            lines.append(f"  Insight:  [{insight['severity']}] {insight['message']['text']}")

    lines.append("\n" + "=" * 70)
    return "\n".join(lines)


def render_fleet_summary(fleet: FleetAnalysis) -> str:
    lines = ["=" * 70, "  SLINGOLOGY EIS — FLEET SUMMARY", f"  {len(fleet.flight_ids)} flight(s)", "=" * 70]
    if fleet.quality:
        lines.append("\n  NEEDS ATTENTION:")
        for q in fleet.quality:
            lines.append(f"    ⚠ [{q['severity']}] {q['message']}")
    else:
        lines.append("\n  ✓ No fleet-level quality issues.")

    if fleet.change_summary:
        lines.append("\n  CHANGE SUMMARY:")
        for row in fleet.change_summary:
            m = fleet.metrics[row["metric_id"]]
            s = m["shift"]
            recent, ref, level = s["recent"], s["reference"], s["level"]
            qualifiers = []
            if level.get("om_margin"):
                qualifiers.append("OM margin")
            if level.get("filter_edge"):
                qualifiers.append("filter edge")
            if (s.get("bend") or {}).get("fires"):
                qualifiers.append("bend")
            shift_z = f"{s['shift_z']:+.2f}" if s["shift_z"] is not None else "—"
            label = row["metric_id"]
            if "panel" in row:
                label = f"{row['panel']} (lead: {row['metric_id']}; members: {', '.join(row['members'])})"
            lines.append(
                f"    {label}: {s['direction']}  shift_z={shift_z}  "
                f"recent(n={recent['n']}, {recent['hours_from']:.1f}-{recent['hours_to']:.1f}h)  "
                f"ref(n={ref['n']}, {ref['kind']}, scope={s['comparison']['scope']})"
                + (f"  [{', '.join(qualifiers)}]" if qualifiers else "")
            )

    outlier_lines = []
    for metric_id, m in fleet.metrics.items():
        for o in m["outliers"]:
            outlier_lines.append(f"    {metric_id}: {o['flight_id']}  z={o['z_score']:+.2f}")
    if outlier_lines:
        lines.append("\n  OUTLIERS:")
        lines.extend(outlier_lines)

    if fleet.models:
        lines.append("\n  MODELS:")
        for m in fleet.models:
            lines.append(f"    {m['id']}: n={m['n']}  R²={m['r_squared']}")

    lines.append("\n" + "=" * 70)
    return "\n".join(lines)


# ── loading a directory + minimal workspace persistence ──────────────────────

def _load_flight_analyses(
    logs_dir: Path, engine_cfg: dict, engine_name: str, quiet: bool,
    workspace_dir: Optional[Path] = None,
) -> tuple[list[FlightAnalysis], list[dict], dict[str, Path]]:
    """
    Load every log in `logs_dir`, applying the same ground-session/short-
    flight/corrupt-log filtering and overlap-aware duplicate detection
    load_directory()/find_duplicate_flights() already provide and are
    tested (Stage 0), then run analyze_flight() on what survives.

    workspace_dir, when given, makes exclusions.json the record of what
    got filtered and why (Spec 02 §5.11) — omit it
    (as `_load_or_build_fleet`'s cache-miss path can't avoid doing, since
    it only receives logs_dir there) to fall back to the unpersisted
    ground-session-only behavior.

    Each surviving file is parsed twice — once here (for filtering) and
    once inside analyze_flight() — rather than reusing the DataFrame,
    so analyze_flight() stays the one place a FlightAnalysis gets built.
    A real inefficiency, acceptable for now.

    Also returns each analysis's source as (physical path, unit name), in
    the same order as the analyses, so _import_run() can persist the
    source log alongside analysis.json (as import_files does) — without
    it, a flight imported via the CLI has no source log in the workspace,
    and get_flight_series/get_series can't build a timeline for it.
    Divergent SkyView recordings that share a lookup head get the ids
    filing them into an empty workspace would (B2), so they never
    collide.
    """
    try:
        flights = load_directory(str(logs_dir), workspace_dir=workspace_dir, verbose=not quiet)
    except ValueError as e:
        raise CliOperationError(str(e))

    excluded: list[dict] = []
    if find_duplicate_flights(flights):
        by_name = {df["_source_file"].iloc[0]: (df, info) for df, info in flights}
        deduped = deduplicate_flights(flights, prefer="most_rows", verbose=not quiet)
        kept_names = {df["_source_file"].iloc[0] for df, _ in deduped}
        for fname, (df, info) in by_name.items():
            if fname not in kept_names:
                fid = _compute_flight_id(flight_fingerprint(df, info))
                excluded.append({"flight_id": fid, "reason": f"duplicate export ({fname})"})
        flights = deduped

    fas = []
    sources: list[tuple[Path, str]] = []
    for df, info in flights:
        fname = df["_source_file"].iloc[0]        # a unit name: `<file>#sNN` for a Dynon session
        path = logs_dir / split_session_name(fname)[0]
        try:
            fa = analyze_flight(path.read_bytes(), fname, engine_cfg, engine_name)
            fas.append(fa)
            sources.append((path, fname))
            _log(f"  ✓ {fname}", quiet)
        except Exception as e:
            _log(f"  ✗ {fname}: {e}", quiet)
    _distinct_recording_ids(fas, sources)
    # Spec 02 v0.30: a short flight starts out of the reference set; a
    # workspace that has filed it decides (the pilot may have included it).
    from .limits import resolve_min_flight_duration_min as _min
    n = _min()
    filed = set(_workspace.list_flight_ids(workspace_dir)) if workspace_dir else set()
    held = {e["flight_id"] for e in _workspace.load_selection(workspace_dir).excluded} if workspace_dir else set()
    have = {e["flight_id"] for e in excluded}
    for fa in fas:
        if fa.flight_id in have or not _exclusions.is_short_flight(fa, n):
            continue
        if fa.flight_id not in filed or fa.flight_id in held:
            excluded.append({"flight_id": fa.flight_id, "reason": _exclusions.SHORT_FLIGHT_REASON.format(n=n)})
    return fas, excluded, sources


_VERSIONS: dict = {}


def _unit_version(path: Path, name: str) -> Optional[dict]:
    """The recording version of a SkyView log unit, None for any other
    format or a file that can't be read. Kept per file state, so filing a
    run longest first doesn't parse each file again for every unit."""
    from .loader import dynon_version
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), name, st.st_size, st.st_mtime_ns)
    if key not in _VERSIONS:
        version = None
        try:
            data = path.read_bytes()
            if _is_dynon(data):
                version = dynon_version(data, name)
        except Exception:  # noqa: BLE001 — unreadable, or not a recording the matcher can use
            version = None
        _VERSIONS[key] = version
    return _VERSIONS[key]


def _recording_order(fas, sources) -> list[int]:
    """Indexes of a run's analyses in filing order (B2): SkyView recordings
    longest first, then by digest, so the result doesn't depend on the
    order of the files; everything else after them, in its own order."""
    def key(n):
        version = _unit_version(*sources[n])
        return (0, -version["rows"], version["digest"]) if version else (1, 0, "")
    return sorted(range(len(fas)), key=key)


def _dynon_version(data: bytes, name: str) -> Optional[dict]:
    from .loader import dynon_version
    try:
        return dynon_version(data, name)
    except Exception:  # noqa: BLE001
        return None


def _distinct_recording_ids(fas, sources) -> None:
    """Divergent SkyView recordings sharing a lookup head would share a
    flight id. Give each such later one the id workspace.match_recording
    gives a separate version (B2), longest first, so a run that only
    analyses (fleet, report) never double-counts or overwrites one."""
    from .operations import with_flight_id
    seen: dict[str, str] = {}
    for n in _recording_order(fas, sources):
        version = _unit_version(*sources[n])
        if version is None:
            continue
        fid = fas[n].flight_id
        if fid in seen and seen[fid] != version["digest"]:
            fas[n] = with_flight_id(fas[n], _compute_flight_id(("dynon", version["digest"], None)), dynon=True)
        seen.setdefault(fas[n].flight_id, version["digest"])


def _fleet_analysis_from_dict(d: dict) -> FleetAnalysis:
    return FleetAnalysis(
        fleet_key=d["fleet_key"], flight_ids=d["flight_ids"], excluded=d.get("excluded", []),
        metrics=d.get("metrics", {}), models=d.get("models", []),
        quality=d.get("quality", []), provenance=d.get("provenance", {}),
        cylinder_balance=d.get("cylinder_balance"),
    )


def _is_dynon(data: bytes) -> bool:
    from .loader import is_dynon_header
    return is_dynon_header(data[:4096].decode("utf-8-sig", errors="replace").split("\n", 1)[0])


def _import_run(workspace_dir: Path, fas: list[FlightAnalysis], sources: list[tuple[Path, str]],
                excluded: list[dict], engine_cfg: dict, quiet: bool) -> tuple[FleetAnalysis, list[FlightAnalysis]]:
    """Persist one import's analyses and its fleet; return (fleet, the run's
    flights, one per flight).

    SkyView recordings are filed as an upload is (B2: workspace
    place_recording / file_uploaded): matched against the workspace's
    flights and each other, longest first — an extension promotes its
    flight, a copy or shorter version adds nothing, a divergent version is
    its own flight, and a longer download with a name already kept never
    overwrites it. Shorter downloads it makes ambiguous are flagged and
    reported. G3X and AXIS analyses are written as before."""
    from .log_sources import run_now
    from .loader import unit_source_key
    from .operations import with_flight_id
    from . import flight_ident as _fi
    filed: dict[str, FlightAnalysis] = {}
    plain, plain_sources = [], []
    for n in _recording_order(fas, sources):
        fa, (path, name) = fas[n], sources[n]
        # The bytes kept must be the bytes analysed (R2): a file replaced or
        # still being copied since its analysis is left out, never filed
        # beside an analysis of other bytes.
        try:
            data = path.read_bytes()
        except OSError as e:
            _log(f"  ✗ {name}: can't be read now ({e}); not imported", quiet)
            continue
        if unit_source_key(data, name) != (fa.source_keys or [None])[0]:
            print(f"  ✗ {name} changed while it was being imported; not imported. Import it again.",
                  file=sys.stderr)
            continue
        version = _unit_version(path, name)
        if version is not None and path.stat().st_size != len(data):
            version = None if not _is_dynon(data) else _dynon_version(data, name)   # cache is for other bytes
        if version is None:
            plain.append(fa)
            plain_sources.append((path, name, data))
            continue
        imp = _workspace.uploaded_import(data, name, unit_source_key(data, name), "dynon", recording=version)
        ambiguous: list = []
        fid, placed = run_now(_workspace.place_recording(workspace_dir, _DISK_SOURCES, data, imp, fa.flight_id,
                                                         ambiguous))
        if placed == "duplicate":
            filed.setdefault(fid, _workspace.load_flight_analysis(workspace_dir, fid)
                             or with_flight_id(fa, fid, dynon=True))
            _log(f"  = {name}: already in flight {fid}", quiet)
            continue
        fa = with_flight_id(fa, fid, dynon=True)
        _workspace.file_uploaded(workspace_dir, data, imp, fa)
        if getattr(fa, "ident", None):        # Spec 16 §4.4: the facts computed with the analysis
            _fi.save(workspace_dir, fa, fa.ident)
        for other_fid, other_imp in ambiguous:
            flag = _workspace.flag_ambiguous(workspace_dir, _workspace.load_sources(workspace_dir, other_fid),
                                             other_imp, fid, name)
            print(f"  ⚠ {flag['filename']} (flight {other_fid}) is also the beginning of {name} "
                  f"(flight {fid}); it stays where it is, flagged as ambiguous.", file=sys.stderr)
        filed[fid] = fa
    flights = list(filed.values()) + plain
    _write_workspace(workspace_dir, plain, None, plain_sources)
    # The fleet is the workspace's (R3), computed as the app computes it:
    # every flight stored here, each once, less the flights left out of the
    # baseline (and this run's dropped duplicates), with the workspace's
    # baseline configuration and filters.
    left_out = list(_workspace.load_selection(workspace_dir).excluded)
    # A dropped duplicate is listed only when it isn't a flight kept here
    # (a partial download shares its complete one's id): it removes nothing.
    known = {e["flight_id"] for e in left_out} | set(_workspace.list_flight_ids(workspace_dir))
    left_out += [e for e in excluded if e["flight_id"] not in known]
    has_manifest = (workspace_dir / "manifest.json").is_file()
    fleet = _workspace.fleet_for_exclusions(workspace_dir, left_out, engine_config=None if has_manifest else engine_cfg)
    _workspace.save_fleet_analysis(workspace_dir, fleet)
    return fleet, flights


def _write_workspace(
    workspace_dir: Path, fas: list[FlightAnalysis], fleet: Optional[FleetAnalysis],
    sources: Optional[list[tuple]] = None,
) -> None:
    """
    A deliberately minimal subset of Spec 02's eventual workspace layout
    — just enough for `report`/`rules try` to cache a fleet baseline
    instead of recomputing it from every log on every call. Not
    manifest.json, sources.json, annotations, rules/, or settings.json;
    those are Spec 02 deliverables, not built here.

    sources ((path, unit name) per analysis, in order) is optional and
    persists the source log alongside analysis.json when given, matching
    server.py's import_files — without it, get_series has nothing to
    re-parse for this flight later. SkyView recordings are filed by
    _import_run, as an upload is, not here.
    """
    flights_dir = workspace_dir / "flights"
    for n, fa in enumerate(fas):
        d = flights_dir / fa.flight_id
        d.mkdir(parents=True, exist_ok=True)
        (d / "analysis.json").write_text(_json_serialize.dumps(fa.to_dict(), indent=2))
        if getattr(fa, "ident", None):        # Spec 16 §4.4: the facts computed with the analysis
            from . import flight_ident as _fi
            _fi.save(workspace_dir, fa, fa.ident)
        if sources is not None:
            src = sources[n][0]
            dest = d / src.name
            if not dest.exists():
                # The bytes the caller verified against the analysis, else the file.
                dest.write_bytes(sources[n][2] if len(sources[n]) > 2 else src.read_bytes())
    if fleet is not None:
        fleet_dir = workspace_dir / "fleet"
        fleet_dir.mkdir(parents=True, exist_ok=True)
        (fleet_dir / "analysis.json").write_text(_json_serialize.dumps(fleet.to_dict(), indent=2))


def _airborne_min(df) -> float:
    from .phases import phase_summary
    return sum(seg["duration_s"] for seg in phase_summary(df).to_dict("records")
               if seg["phase"] in AIRBORNE_PHASES) / 60.0


def _min_flight() -> int:
    from .limits import resolve_min_flight_duration_min
    return resolve_min_flight_duration_min()


def _load_or_build_fleet(logs_dir: Path, workspace_dir: Path, engine_cfg: dict, engine_name: str, quiet: bool) -> FleetAnalysis:
    cache = workspace_dir / "fleet" / "analysis.json"
    if cache.exists():
        _log(f"Using cached fleet baseline from {cache} (run 'fleet' or 'import' to refresh)", quiet)
        return _fleet_analysis_from_dict(json.loads(cache.read_text()))
    _log(f"No cached fleet baseline at {cache} — recomputing from {logs_dir} "
         f"(slow; run 'fleet' or 'import' first to cache)", quiet)
    fas, excluded, _source_paths = _load_flight_analyses(logs_dir, engine_cfg, engine_name, quiet, workspace_dir)
    return update_fleet(fas, excluded=excluded, engine_config=engine_cfg)


# ── subcommands ───────────────────────────────────────────────────────────

def cmd_engines(args) -> int:
    engines_dir = resource("engines")
    results = []
    for p in sorted(engines_dir.glob("*.json")):
        cfg = json.loads(p.read_text())
        meta = cfg.get("_metadata", {})
        results.append({
            "id": p.stem, "engine": meta.get("engine", p.stem),
            "source_status": meta.get("source_status", "UNKNOWN"),
            "hash": content_hash(cfg),
        })
    if args.json:
        _print_json(results)
    else:
        for r in results:
            print(f"{r['id']:<10} {r['engine']:<20} {r['source_status']}")
    return 0


def cmd_explain(args) -> int:
    engine_name = _resolve_engine_name(args.engine)
    engine_cfg = load_engine_config(engine_name)
    rules = json.loads(resource("insight_rules.json").read_text())
    topic_ids = [args.topic_id] if args.topic_id else None
    results, diagnostics = get_topic_help(topic_ids, engine_name, engine_cfg, rules)

    if args.json:
        _print_json({"topics": [r.to_dict() for r in results], "diagnostics": diagnostics})
        return 0

    if args.topic_id and not results:
        raise CliOperationError(f"No help entry for topic '{args.topic_id}'")
    for d in diagnostics:
        print(f"# {d['code']}: {d['message']}", file=sys.stderr)
    for r in results:
        if not r.applies:
            continue
        print(f"## {r.title}")
        print(r.text)
        if not r.validated:
            print(f"(Not yet validated on the {engine_name})")
        print()
    return 0


def cmd_flight(args) -> int:
    logs_dir = resolve_logs_dir(args.logs)
    engine_name = _resolve_engine_name(args.engine)
    engine_cfg = load_engine_config(engine_name)
    log_path, unit_name = _log_at(args.log, logs_dir)
    if not log_path.exists():
        raise CliOperationError(f"Log not found: {log_path}")
    fa = analyze_flight(log_path.read_bytes(), unit_name, engine_cfg, engine_name)
    d = fa.to_dict()
    if args.anonymize:
        d = anonymize(d)
    if args.json:
        _print_json(d)
    else:
        print(f"flight_id: {d['flight_id']}")
        print(f"date: {d['header']['date']}  airport: {d['header']['airport_hint']}")
        print(f"quality: {[q['code'] for q in d['quality']]}")
        print(f"exceedances: {len(d['exceedances'])}  cas_events: {len(d['cas_events'])}  ecu_runs: {len(d['ecu_runs'])}")
    return 0


def cmd_ecu(args) -> int:
    logs_dir = resolve_logs_dir(args.logs)
    engine_name = _resolve_engine_name(args.engine)
    engine_cfg = load_engine_config(engine_name)
    if args.paths:
        logs = [_log_at(p, logs_dir) for p in args.paths]
    else:
        logs = [(p, p.name) for p in sorted(logs_dir.glob("*.csv"))]
    fas = []
    for p, data, name in _log_units_of(logs):
        try:
            if data is None:
                data = p.read_bytes()   # raises the read error, reported below
            fas.append(analyze_flight(data, name, engine_cfg, engine_name))
        except Exception as e:
            # One log this app can't read must not stop the rest (Spec 03 §5.1
            # "Unreadable"); say which, and why.
            reason = _workspace.unreadable_reason(e, "read" if isinstance(e, ValueError) else "analyse")
            _log(f"skipped {name}: {reason}", args.quiet)
    ea = analyze_ecu(fas)
    d = ea.to_dict()
    if args.json:
        _print_json(d)
    else:
        print(f"Flights analysed: {len(fas)}")
        print(f"Classification counts: {d['counts']}  sub-threshold blips: {d['sub_threshold_blips']}")
        for e in d["events"]:
            print(f"  {e['classification']}  flight={e['flight_id']}  {e['start_utc']}  "
                  f"{e['duration_s']:.0f}s  phase={e['phase']}{' (uncertain)' if e['phase_uncertain'] else ''}  "
                  f"co_alerts={e['co_alerts']}")
    return 0


def cmd_fleet(args) -> int:
    logs_dir = resolve_logs_dir(args.logs)
    workspace_dir = resolve_workspace_dir(args.workspace)
    engine_name = _resolve_engine_name(args.engine)
    engine_cfg = load_engine_config(engine_name)
    fas, excluded, sources = _load_flight_analyses(logs_dir, engine_cfg, engine_name, args.quiet, workspace_dir)
    fleet, _flights = _import_run(workspace_dir, fas, sources, excluded, engine_cfg, args.quiet)
    d = fleet.to_dict()
    if args.json:
        _print_json(d)
    else:
        print(render_fleet_summary(fleet))
    return 0


def cmd_report(args) -> int:
    logs_dir = resolve_logs_dir(args.logs)
    workspace_dir = resolve_workspace_dir(args.workspace)
    engine_name = _resolve_engine_name(args.engine)
    engine_cfg = load_engine_config(engine_name)
    log_path, unit_name = _log_at(args.log, logs_dir)
    if not log_path.exists():
        raise CliOperationError(f"Log not found: {log_path}")
    fa = analyze_flight(log_path.read_bytes(), unit_name, engine_cfg, engine_name)
    fleet = _load_or_build_fleet(logs_dir, workspace_dir, engine_cfg, engine_name, args.quiet)
    rules = json.loads(resource("insight_rules.json").read_text())
    # Spec 09: the same limit filters the web UI saved for this workspace.
    filters_file = workspace_dir / "filters.json"
    filters = json.loads(filters_file.read_text()).get("filters", []) if filters_file.exists() else []
    iset = evaluate_insights(fa, fleet, rules, filters=filters)
    if args.json:
        fa_dict = anonymize(fa.to_dict()) if args.anonymize else fa.to_dict()
        _print_json({"flight_analysis": fa_dict, "insight_set": iset.to_dict()})
    else:
        print(render_report(fa, iset))
    return 0


def cmd_import(args) -> int:
    logs_dir = resolve_logs_dir(args.logs)
    workspace_dir = resolve_workspace_dir(args.workspace)
    engine_name = _resolve_engine_name(args.engine)
    engine_cfg = load_engine_config(engine_name)

    if args.paths:
        # Explicit files/folders named on the command line: analyze exactly
        # what was asked for, no ground-session filtering or dedup magic.
        logs: list[tuple[Path, str]] = []
        for p in args.paths:
            pp = Path(p)
            if pp.is_dir():
                logs.extend((f, f.name) for f in sorted(pp.glob("*.csv")))
            else:
                logs.append(_log_at(p, logs_dir))
        if not logs:
            raise CliOperationError("No logs to import.")
        fas = []
        sources: list[tuple[Path, str]] = []
        for p, data, name in _log_units_of(logs):
            try:
                if data is None:
                    data = p.read_bytes()   # raises the read error, reported below
                fa = analyze_flight(data, name, engine_cfg, engine_name)
                fas.append(fa)
                sources.append((p, name))
                _log(f"  ✓ {name}", args.quiet)
            except Exception as e:
                _log(f"  ✗ {name}: {e}", args.quiet)
        excluded = []
    else:
        # No paths given: import everything in --logs, with the same
        # ground-session filtering and duplicate detection `fleet` uses.
        fas, excluded, sources = _load_flight_analyses(logs_dir, engine_cfg, engine_name, args.quiet, workspace_dir)

    fleet, flights = _import_run(workspace_dir, fas, sources, excluded, engine_cfg, args.quiet)

    if args.json:
        _print_json({"flight_count": len(flights), "fleet_key": fleet.fleet_key, "workspace": str(workspace_dir)})
    else:
        print(f"Imported {len(flights)} flight(s). Workspace: {workspace_dir}")
    return 0


# ── flights / exclude / include (Spec 02 §5.11) ─────────────────────────────

def cmd_flights(args) -> int:
    logs_dir = resolve_logs_dir(args.logs)
    workspace_dir = resolve_workspace_dir(args.workspace)

    flights = load_directory(str(logs_dir), workspace_dir=workspace_dir, verbose=False)
    exclusions_data = _exclusions.load_exclusions(workspace_dir)
    summary = _exclusions.exclusion_summary(exclusions_data)

    # One flight exported twice (SD card and Garmin Pilot) is one flight here
    # too, as in `fleet` and the app: keep the more complete file
    # (Spec 02 §5.5), list the other as a merged duplicate.
    merged_rows = []
    groups = find_duplicate_flights(flights)
    if groups:
        deduped = deduplicate_flights(flights, prefer="most_rows", verbose=False)
        kept = {df["_source_file"].iloc[0] for df, _ in deduped}
        for g in groups:
            keeper = next((f for f in g.files if f in kept), None)
            for f in g.files:
                if f not in kept:
                    merged_rows.append({"filename": f, "duplicate_of": keeper, "match_kind": g.match_kind,
                                        "date": g.overlap_start.strftime("%Y-%m-%d")})
        flights = deduped
    merged_rows.sort(key=lambda r: (r["date"], r["filename"]))

    included_rows = []
    for df, info in flights:
        start, end = df["datetime"].iloc[0], df["datetime"].iloc[-1]
        included_rows.append({
            "date": start.strftime("%Y-%m-%d"),
            "filename": df["_source_file"].iloc[0],
            "duration_min": round((end - start).total_seconds() / 60),
            "aircraft_ident": info.aircraft_ident,
            # #8, Spec 02 v0.30: no airborne phase, engine running — a flight,
            # but never in baselines.
            "ground_run": "phase" in df.columns and not df["phase"].isin(AIRBORNE_PHASES).any(),
            "short_flight": "phase" in df.columns and 0 < _airborne_min(df) < _min_flight(),
        })
    included_rows.sort(key=lambda r: r["date"])

    excluded_rows = []
    if args.show_excluded:
        for entry in exclusions_data.get("entries", []):
            # exclusions.json doesn't store the flight's own date (only
            # when it was excluded) — re-parse just this file to show one,
            # best-effort, since it's opt-in and only runs for excluded
            # files, not the whole fleet.
            date = None
            log_path = logs_dir / split_session_name(entry["filename"])[0]
            if log_path.exists():
                try:
                    edf, _einfo = load_log_bytes(log_path.read_bytes(), entry["filename"])
                    date = edf["datetime"].iloc[0].strftime("%Y-%m-%d")
                except Exception:
                    pass
            excluded_rows.append({**entry, "date": date})
        excluded_rows.sort(key=lambda r: r["date"] or "")

    if args.json:
        _print_json({
            "included": included_rows,
            "excluded_summary": summary,
            "excluded": excluded_rows if args.show_excluded else None,
            "merged_duplicates": merged_rows,
        })
        return 0

    ident = included_rows[0]["aircraft_ident"] if included_rows else "?"
    runs = sum(1 for r in included_rows if r["ground_run"])
    header_bits = [f"{len(included_rows) - runs} flights"] + ([f"{runs} ground run{'s' if runs != 1 else ''}"] if runs else [])
    for cat, label in [("ground_session", "ground session"), ("short_flight", "short flight"),
                        ("corrupt_log", "corrupt log")]:
        n = summary.get(cat, 0)
        if n:
            header_bits.append(f"{n} {label}{'s' if n != 1 else ''} excluded")
    if merged_rows:
        header_bits.append(f"{len(merged_rows)} duplicate export{'s' if len(merged_rows) != 1 else ''} merged")
    print(f"{ident} — " + "  ·  ".join(header_bits))
    print("─" * 70)
    for r in included_rows:
        where = ("ground run — not in baselines" if r["ground_run"]
                 else "short flight — out of baselines unless included" if r["short_flight"] else "✓ in baselines")
        print(f"{r['date']}  {r['filename']:<32}  {r['duration_min']:>3} min  {where}")

    if args.show_excluded:
        print("\n--- Excluded (not in baselines, unless overridden) ---")
        for r in excluded_rows:
            tag = "  [overridden by user]" if r.get("user_override") else ""
            print(f"{r['date'] or '?':<10}  {r['filename']:<32}  {r['reason']}{tag}")
        for r in merged_rows:
            print(f"{r['date']:<10}  {r['filename']:<32}  same flight as {r['duplicate_of']} (merged)")
    return 0


def cmd_exclude(args) -> int:
    workspace_dir = resolve_workspace_dir(args.workspace)
    key, recording = _recording_of(args)
    _exclusions.add_user_exclusion(workspace_dir, args.filename, args.reason, key=key, recording=recording)
    if args.json:
        _print_json({"filename": args.filename, "excluded": True})
    else:
        print(f"Excluded {args.filename}: {args.reason}")
    return 0


def _recording_of(args) -> tuple[Optional[str], Optional[dict]]:
    """(unit key, recording version) of the SkyView log `exclude` names, if
    it can be read now: an exclusion of a SkyView name binds to the
    recording under it. (None, None) for a G3X/AXIS log, or a log that
    can't be found — the entry then keeps a prior binding, if any."""
    from .loader import dynon_version, unit_source_key
    try:
        path, name = _log_at(args.filename, resolve_logs_dir(args.logs))
        data = path.read_bytes()
        if not _is_dynon(data):
            return None, None
        return unit_source_key(data, name), dynon_version(data, name)
    except Exception:  # noqa: BLE001 — no logs folder, no such log, or not one session: keep what's recorded
        return None, None


def cmd_include(args) -> int:
    workspace_dir = resolve_workspace_dir(args.workspace)
    # Always an override, never a delete (Spec 02 §5.11.4): an
    # exclusions.json entry is permanent, and that applies the same way to
    # a user_defined entry as to an auto one. The former exclusions spec's
    # CLI section said `include` "removes a user_defined entry", which
    # contradicted its own permanence rule; Spec 02 settles it this way.
    try:
        _exclusions.set_user_override(workspace_dir, args.filename, True, args.reason)
    except ValueError as e:
        raise CliOperationError(str(e))
    if args.json:
        _print_json({"filename": args.filename, "excluded": False})
    else:
        print(f"Included {args.filename}" + (f": {args.reason}" if args.reason else ""))
    return 0


def cmd_rules_check(args) -> int:
    rules = json.loads(Path(args.file).read_text())
    engine_cfg = load_engine_config(getattr(args, "engine", None))
    diagnostics = validate_rules(rules, limit_ids={lim["id"] for lim in limit_catalog(engine_cfg)})
    if args.json:
        _print_json(diagnostics)
    else:
        if not diagnostics:
            print("✓ Rules file is valid.")
        else:
            for d in diagnostics:
                print(f"  [{d['severity']}] {d['message']}")
    return 1 if any(d["severity"] == "error" for d in diagnostics) else 0


def cmd_rules_try(args) -> int:
    logs_dir = resolve_logs_dir(args.logs)
    workspace_dir = resolve_workspace_dir(args.workspace)
    engine_name = _resolve_engine_name(args.engine)
    engine_cfg = load_engine_config(engine_name)

    if args.flight:
        log_path, unit_name = _log_at(args.flight, logs_dir)
    else:
        candidates = sorted(logs_dir.glob("*.csv"))
        if not candidates:
            raise CliOperationError(f"No .csv logs found in {logs_dir} to try rules against.")
        log_path = candidates[0]
        unit_name = log_path.name
        _log(f"No --flight given, using {log_path.name}", args.quiet)
    fa = analyze_flight(log_path.read_bytes(), unit_name, engine_cfg, engine_name)
    fleet = _load_or_build_fleet(logs_dir, workspace_dir, engine_cfg, engine_name, args.quiet)

    old_rules = json.loads(resource("insight_rules.json").read_text())
    new_rules = json.loads(Path(args.file).read_text())
    diff = what_if_rules(fa, fleet, old_rules, new_rules)
    if args.json:
        _print_json(diff)
    else:
        print(f"Flight: {log_path.name}")
        print(f"Added insights ({len(diff['added'])}):")
        for i in diff["added"]:
            print(f"  + [{i['severity']}] {i['message']['text']}")
        print(f"Removed insights ({len(diff['removed'])}):")
        for i in diff["removed"]:
            print(f"  - [{i['severity']}] {i['message']['text']}")
        print(f"Unchanged: {diff['unchanged_count']}")
    return 0


# ── workspace export / import (Spec 02 v0.11 §7.8) ─────────────────────────

def _registered_workspace_dir(arg: Optional[str]) -> Path:
    """--workspace NAME_OR_ID, else the workspace that reopens on launch."""
    registry_path = _workspace.resolve_registry_path()
    registry = _workspace.load_registry(registry_path)
    if arg:
        match = next((e for e in registry.workspaces if arg in (e.id, e.name)), None)
        if match is None:
            raise CliUsageError(f"No workspace named {arg!r}. See: slingology-eis workspace list")
    else:
        last = _workspace.load_app_settings(registry_path).last_active_workspace_id
        match = next((e for e in registry.workspaces if e.id == last), None) or (registry.workspaces[0] if registry.workspaces else None)
        if match is None:
            raise CliUsageError("No workspaces yet. Create one with: slingology-eis workspace create <name> --engine <model>")
    return _workspace.resolve_workspaces_root() / match.id


def cmd_export_workspace(args) -> int:
    from . import workspace_export as _wx
    ws_dir = _registered_workspace_dir(args.workspace)
    try:
        result = _wx.export_workspace(ws_dir, Path(args.out or "."), include_logs=args.include_logs,
                                      anonymise=args.anonymise, sources=_DISK_SOURCES)
    except _wx.ExportError as e:
        raise CliOperationError(str(e))
    if args.json:
        _print_json(result.to_dict())
        return 0
    print(f"Exported {result.flights} flights to {result.path}"
          + (f" with {result.logs_included} logs" if args.include_logs else " (no logs)")
          + (", anonymised" if result.anonymised else "") + ".")
    print("Privacy: " + _EXPORT_PRIVACY_NOTICE)
    for n in result.notes:
        print(f"  · {n}")
    if args.include_logs:
        print("The recipient unzips it and imports the folder it creates.")
    return 0


_EXPORT_PRIVACY_NOTICE = ("logs carry the tail number, system ID, dates, times and GPS track unless anonymised; "
                          "annotation text, filter notes and the workspace name go as written.")


def cmd_import_workspace(args) -> int:
    from . import workspace_export as _wx
    try:
        contents = _wx.read_export(Path(args.path))
    except _wx.ImportRefused as e:
        raise CliOperationError(str(e))
    summary = _wx.summarize(contents)
    check = summary["engine_check"]
    c = summary["carries"]
    print(f"{summary['workspace_name']} · {summary['engine_model']} · engine {summary['engine_version']}")
    rng = summary["date_range"]
    print(f"{summary['flight_count']} flights" + (f", {rng[0]} to {rng[1]}" if rng else "")
          + f"; logs {'included' if summary['logs_included'] else 'not included'}"
          + (", anonymised" if summary["anonymised"] else ""))
    print(f"Carries: {c['filters']} filters, {c['rule_edits']} rule edits, {c['disabled_topics']} disabled topics, "
          f"{c['reference_exclusions']} flights excluded from the reference, {c['pins']} pins, "
          f"{c['changed_settings']} changed settings, {c['notes']} notes")
    if not check["ok"]:
        raise CliOperationError(check["message"])
    if check["message"]:
        print(check["message"])

    registry_path = _workspace.resolve_registry_path()
    workspaces_root = _workspace.resolve_workspaces_root()
    try:
        manifest = _wx.import_workspace(registry_path, workspaces_root, contents, name=args.name)
    except (_wx.ImportRefused, ValueError) as e:
        raise CliOperationError(str(e))
    ws_dir = workspaces_root / manifest.id
    if args.logs:
        manifest = _workspace.add_log_folder(ws_dir, str(Path(args.logs).expanduser().resolve()), registry_path)
    print(f"Created workspace {manifest.name!r} (id={manifest.id}).")
    if not manifest.log_folders:
        print("No logs linked. Link them later with --logs, or from the app: Add logs…")
        return 0

    match = _wx.match_import(ws_dir, _DISK_SOURCES)
    print(f"{len(match['found'])} of {match['total']} flights found · {len(match['missing'])} missing"
          f" · {len(match['extra'])} other logs held out")
    for m in match["missing"]:
        print(f"  missing: {m['date']} {m['airport_hint'] or ''} {m['sender_filename'] or ''}".rstrip())
    if not args.yes:
        answer = input("Analyze the matched flights now? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Not analysed. Sync from the app, or run this import's workspace through `import`, later.")
            return 0
    # #8: ground runs once skipped come back (folder logs only here).
    _workspace.reopen_ground_runs(ws_dir, sources=_DISK_SOURCES)
    result = _workspace.scan_workspace(ws_dir, registry_path, sources=_DISK_SOURCES)
    if result.new_flight_ids or result.reanalyzed_flight_ids:
        _workspace.rebuild_fleet(ws_dir)
    print(f"Analysed {len(result.new_flight_ids)} flights.")
    return 0


# ── workspace subcommands (Spec 01 v0.6 §7.1, Spec 02 v0.5 Q10) ─────────────
# Flag/subcommand shape not pinned down further by either spec beyond "list"
# and "create <name>" — this follows the existing `rules check`/`rules try`
# nested-subparser style already in this file, and gives `create` an
# optional --tail-number since Spec 02 §5.6 treats it as informational and
# not required at creation (only engine_model is required/locked).

def cmd_workspace_list(args) -> int:
    registry_path = _workspace.resolve_registry_path()
    entries = _workspace.list_workspaces(registry_path)
    if args.json:
        _print_json([e.to_dict() for e in entries])
    else:
        if not entries:
            print("No workspaces yet. Create one with: slingology-eis workspace create <name> --engine <model>")
        for e in entries:
            print(f"{e.id:<20} {e.name:<30} {e.engine_model:<8} {e.flight_count} flight(s)")
    return 0


def cmd_workspace_create(args) -> int:
    registry_path = _workspace.resolve_registry_path()
    workspaces_root = _workspace.resolve_workspaces_root()
    engine_name = _resolve_engine_name(args.engine)
    try:
        manifest = _workspace.create_workspace(
            registry_path, workspaces_root, args.name, engine_name,
            primary_tail_number=args.tail_number,
        )
    except ValueError as e:
        raise CliOperationError(str(e))
    ws_dir = workspaces_root / manifest.id
    if args.json:
        _print_json(manifest.to_dict())
    else:
        print(f"Created workspace {manifest.name!r} (id={manifest.id}, engine={manifest.engine_model}) at {ws_dir}")
    return 0


# ── data-location (Spec 02 v0.10 §5.8.1) ──────────────────────────────────

_LOCATION_SOURCE_TEXT = {
    "environment": f"set by the environment ({_data_location.ENV_VAR})",
    "chosen": "chosen by you",
    "default": "default location",
}


def cmd_drive_auth(args) -> int:
    """Spec 17 §7: sign this machine in to Google Drive (once). The token
    goes to the shared file the local server and the Claude Desktop
    extension both read; nothing else is prompted for afterwards."""
    from .drive import connect as _dc
    from .drive import oauth as _oauth
    from .drive.backend import DriveError
    if args.forget:
        gone = _oauth.TokenStore().forget()
        print(f"Signed out on this machine ({_oauth.token_path()} {'removed' if gone else 'was not there'}). "
              "Google still lists the app until you remove it from your Google Account.")
        return 0

    def show(url: str) -> None:
        if not args.quiet:
            print("Opening Google's sign-in page. If no browser opens, visit:\n  " + url, file=sys.stderr)

    try:
        st = _oauth.authorize(open_browser=(lambda u: None) if args.no_browser else None, on_url=show,
                              timeout_s=args.timeout)
        try:
            _oauth.set_account(_dc.get_backend(written_by="cli").account())
            st = _oauth.status()
        except DriveError:
            pass
    except DriveError as e:
        raise CliOperationError(str(e))
    if args.json:
        _print_json(st)
    else:
        who = f" as {st['account']}" if st.get("account") else ""
        print(f"Signed in to Google Drive{who}. Token saved to {st['token_file']}.")
    return 0


_DRIVE_OPS = {"status": "drive_status", "link": "drive_link_workspace", "unlink": "drive_unlink_workspace",
              "sync": "drive_sync_workspace", "discover": "drive_discover_workspaces",
              "delete": "drive_delete_workspace"}

_UNLINKED_WHY = {"pilot": "turned off here", "access_revoked": "turned off: Google no longer accepted this "
                 "computer's sign-in", "deleted_in_drive": "turned off: its copy was deleted from Google Drive",
                 "deleted_from_here": "turned off: its Drive copy was deleted from this computer"}


def cmd_drive(args) -> int:
    """Spec 17: Drive sync for a workspace, from the command line (the
    Settings page is a later session)."""
    from . import host as _host
    ctx = _host.new_context(log_sources=_DISK_SOURCES, host="server", workspace_arg=args.workspace,
                            emit_progress=lambda s, u: None)
    ctx["drive_written_by"] = "cli"
    params: dict = {}
    if args.take_drive:
        params["take_drive"] = list(args.take_drive)
    if args.action == "delete" and args.yes:
        params["confirm"] = True
    reply = _host.reply({"op": _DRIVE_OPS[args.action], "request_id": "cli", "params": params}, ctx)
    if not reply["ok"]:
        raise CliOperationError(f"{reply['error']['code']}: {reply['error']['message']}")
    r = reply["result"]
    if args.json:
        _print_json(r)
        return 0
    if args.action == "status":
        a = r["auth"]
        print(f"Google Drive: {'signed in' if a.get('signed_in') else 'not signed in'}"
              + (f" as {a['account']}" if a.get("account") else "")
              + ("" if a.get("configured", True) else " (no OAuth client configured)")
              + (f" [{a['backend']}]" if a.get("backend") != "google" else ""))
        w = r.get("workspace")
        if w:
            why = (w.get("unlinked") or {}).get("reason")
            print(f"Workspace {w['workspace_id']}: {'synced' if w['linked'] else 'not synced'}"
                  + (f" ({_UNLINKED_WHY.get(why, why)})" if why and not w["linked"] else "")
                  + (f", last pull {w['last_pull_at']}, last push {w['last_push_at']}" if w["linked"] else ""))
            if w["pending_changes"]:
                print(f"  {len(w['pending_changes'])} change(s) not yet in Drive")
            for c in w["conflicts"]:
                print(f"  conflict: {c['path']} changed on another machine — reload it with "
                      f"`slingology-eis drive sync --take-drive {c['path']}`")
            if w.get("last_error"):
                print(f"  last error ({w['last_error']['during']}): {w['last_error']['message']}")
        ac = r.get("aircraft")
        if ac:
            print(f"Aircraft {ac['aircraft_id']}: travels with this workspace"
                  + (f", {len(ac['pending_changes'])} change(s) not yet in Drive" if ac["pending_changes"] else ""))
            for c in ac["conflicts"]:
                print(f"  conflict: {c['path']} changed on another machine — reload it with "
                      f"`slingology-eis drive sync --take-drive {c['path']}`")
    elif args.action == "discover":
        for w in r["workspaces"]:
            print(f"{w['workspace_id']}  {w['name']}  ({w['engine_model']}, {w['flight_count']} flights)  {w['status']}")
        if not r["workspaces"]:
            print("No synced workspaces in this Google Drive yet.")
    elif args.action == "unlink":
        print("Sync turned off for this workspace. Its copy in Google Drive is left in place.")
    elif args.action == "delete":
        if not r["in_drive"]:
            print("This workspace has no copy in Google Drive.")
        elif not r["deleted"]:
            print(f"Would move to Google Drive's trash: this workspace's folder ({r['documents']} document(s)) and "
                  f"{r['logs_to_trash']} log(s) no other synced workspace uses ({r['logs_kept_shared']} shared "
                  "log(s) stay). Any other computer syncing this workspace stops syncing it and keeps its own "
                  "copy. Nothing on this computer is deleted. Run again with --yes to delete.")
        else:
            print(f"Moved to Google Drive's trash: the workspace folder and {r['logs_to_trash']} log(s). Sync is "
                  "off here; this computer's copy is untouched. Drive keeps trashed files for 30 days.")
    elif r["sync"].get("drive_copy_deleted"):
        print("This workspace's copy in Google Drive was deleted, so sync is turned off here. "
              "Nothing on this computer was changed.")
    else:
        res = r["sync"]
        pull, push = res["pull"], res["push"]
        updated = len(pull.get("flights_updated") or [])
        print(f"Pulled {len(pull['pulled'])} document(s), {len(pull['flights_added'])} flight(s) added, "
              + (f"{updated} updated, " if updated else "")
              + f"{len(pull['flights_removed'])} removed; pushed {len(push['pushed'])} document(s), "
              f"{push['logs_uploaded']} log(s) uploaded.")
        if push["logs_pending"]:
            print(f"  {len(push['logs_pending'])} log(s) couldn't be read now and will go on the next sync.")
        for path in res["conflicts"]:
            print(f"  conflict: {path} changed on another machine; not overwritten. Reload it with "
                  f"`slingology-eis drive sync --take-drive {path}`, then redo your edit.")
    return 0


def cmd_data_location(args) -> int:
    if args.action is None:
        loc = _data_location.resolve()
        if args.json:
            _print_json(loc.to_dict())
        else:
            missing = " — can't be reached" if loc.missing else ""
            source = ("chosen in the Claude Desktop extension's settings" if loc.chosen_by == "extension"
                      else _LOCATION_SOURCE_TEXT[loc.source])
            print(f"{loc.root}  ({source}){missing}")
        return 0
    if not args.path:
        raise CliUsageError("data-location set needs a folder path.")

    def on_progress(update: dict) -> None:
        if not args.quiet and update.get("phase") == "copying":
            print(f"\rCopying {update['done']}/{update['total']} files", end="", file=sys.stderr)

    try:
        result = _data_location.change(Path(args.path), on_progress=on_progress)
    except _data_location.DataLocationError as e:
        raise CliOperationError(e.message)
    if not args.quiet:
        print(file=sys.stderr)
    if args.json:
        _print_json(result)
    elif result["action"] == "move":
        print(f"Your data now lives in {result['path']}. The previous copy is still in "
              f"{result['previous_path']}; you can delete it once you're happy.")
    elif result["action"] == "use_existing":
        print(f"Now using the data in {result['path']}. Your previous data is unchanged.")
    else:
        print(f"Starting fresh in {result['path']}.")
    return 0


def cmd_serve(args) -> int:
    from .server import run_server
    run_server(args.logs, args.workspace, args.port, args.quiet)
    return 0


def cmd_mcp(args) -> int:
    """Spec 16 §4: the MCP server over stdio; `tools` lists the surface,
    `call TOOL JSON` runs one tool and prints its result (the CLI parity
    of acceptance 8: the same façade, the same JSON)."""
    from .investigations import mcp_server, mcp_tools
    if args.mcp_action in (None, "serve"):
        return mcp_server.main(workspace_arg=getattr(args, "workspace", None), aircraft_arg=args.aircraft or None,
                               serve=args.serve, port=args.port, log_folders=args.log_folder, log_file=args.log_file)
    if args.mcp_action == "tools":
        if args.json:
            print(json.dumps([t.definition() for t in mcp_tools.TOOLS], indent=2, ensure_ascii=False))
        else:
            for t in mcp_tools.TOOLS:
                mark = " ✎" if t.writes else ""
                print(f"  {t.name + mark:<18} {', '.join(t.ops):<22} {t.description.split('. ')[0]}")
        return 0
    if not args.tool:
        raise CliUsageError("mcp call TOOL [JSON_ARGUMENTS]")
    try:
        tool_args = json.loads(args.arguments) if args.arguments else {}
    except ValueError as e:
        raise CliUsageError(f"arguments are a JSON object: {e}")
    server = mcp_server.Server(workspace_arg=getattr(args, "workspace", None), aircraft_arg=args.aircraft)
    out = server.call_tool(args.tool, tool_args)
    if out.get("isError"):
        print(out["content"][0]["text"], file=sys.stderr)
        return 1
    print(out["content"][0]["text"])   # the tool's text block, byte for byte
    return 0


# ── argument parsing ──────────────────────────────────────────────────────

# ── research (Spec 06 §11): the same operations as the page ─────────────

def _research_rule_arg(text: str):
    """--rule: a preset id ("full_power"), "phase:CLIMB", a JSON file, or inline JSON."""
    t = text.strip()
    if t.startswith("{"):
        return json.loads(t)
    p = Path(t).expanduser()
    if p.suffix.lower() == ".json" and p.is_file():
        return json.loads(p.read_text())
    return t


def _research_hand_arg(text: str) -> dict:
    """--hand FLIGHT:START:END[:LABEL]"""
    parts = text.split(":", 3)
    if len(parts) < 3:
        raise CliUsageError(f"--hand is FLIGHT:START_S:END_S[:LABEL], got {text!r}")
    h = {"flight": parts[0], "start_s": float(parts[1]), "end_s": float(parts[2])}
    if len(parts) == 4:
        h["label"] = parts[3]
    return h


def _research_kv(items: Optional[list]) -> dict:
    out = {}
    for it in items or []:
        if "=" not in it:
            raise CliUsageError(f"--param is KEY=VALUE, got {it!r}")
        k, v = it.split("=", 1)
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v
    return out


def _research_context(args):
    from . import host as _host
    out_dir = Path(getattr(args, "out", None) or ".")

    def deliver(path: Path, filename: str) -> str:
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / filename
        dest.write_bytes(Path(path).read_bytes())
        return str(dest)

    def progress(stream: str, update: dict) -> None:
        if update.get("active") and update.get("total") and not getattr(args, "quiet", False):
            print(f"\r  slicing {update.get('done', 0)}/{update['total']} flights", end="", file=sys.stderr)
        elif not update.get("active") and not getattr(args, "quiet", False):
            print("", file=sys.stderr, end="")

    return _host, _host.new_context(log_sources=_DISK_SOURCES, host="server",
                                    workspace_arg=getattr(args, "workspace", None),
                                    emit_progress=progress, deliver_file=deliver)


def _research_op(args, op: str, params: dict):
    _host, ctx = _research_context(args)
    reply = _host.reply({"op": op, "request_id": "cli", "params": params}, ctx)
    if not getattr(args, "quiet", False):
        print("", file=sys.stderr)
    if not reply["ok"]:
        raise CliOperationError(f"{reply['error']['code']}: {reply['error']['message']}")
    return reply["result"]


def _research_set_params(args) -> dict:
    params: dict = {}
    if getattr(args, "rule", None):
        params["slice_rules"] = [_research_rule_arg(r) for r in args.rule]
    if getattr(args, "hand", None):
        params["hand_slices"] = [_research_hand_arg(h) for h in args.hand]
    if getattr(args, "flight", None):
        params["selection"] = {"mode": "flights", "flights": list(args.flight)}
    if getattr(args, "channel", None):
        params["channels"] = list(args.channel)
    if getattr(args, "reference_channel", None):
        params["reference"] = args.reference_channel
    return params


def _research_print(args, result, text: Optional[str] = None) -> int:
    if args.json or text is None:
        # The operation's own JSON, exactly as the page receives it (Spec 06 acceptance 7).
        print(_json_serialize.dumps(result))
    else:
        print(text)
    return 0


def cmd_research_presets(args) -> int:
    r = _research_op(args, "list_slice_presets", {"engine": args.engine} if getattr(args, "engine", None) else {})
    text = "\n".join([f"{r['engine']} presets ({r['status']})"] + (([r["note"]]) if r.get("note") else [])
                     + [f"  {p['rule_id']:<16} {p['description']}" for p in r["presets"]])
    return _research_print(args, r, text)


def cmd_research_slices(args) -> int:
    r = _research_op(args, "build_slices", _research_set_params(args))
    lines = [f"{r['count']} slices from {r['flights_with_slices']} of {r['flights_selected']} flights "
             f"({', '.join(f'{k} {v}' for k, v in r['by_source'].items())})"]
    for ch, w in r["windows"].items():
        lines.append(f"  {ch}: window {w['window_s']} s, lag ±{w['lag_s']} s ({w['basis']})")
    for s in r["slices"]:
        c = s["context"]
        lines.append(f"  {c.get('start_time')}  {c.get('source'):<4}  {s['end_s'] - s['start_s']:>4} s  {s['slice_id']}")
    if r["missing_flights"]:
        lines.append(f"Not in this workspace: {len(r['missing_flights'])} flights")
    return _research_print(args, r, "\n".join(lines))


def cmd_research_samples(args) -> int:
    params = _research_set_params(args)
    params["slice_ids"] = list(args.slice or [])
    params["anchor"] = args.anchor
    return _research_print(args, _research_op(args, "get_slice_samples", params))


def cmd_research_test(args) -> int:
    from .research.render import render_text
    params = _research_set_params(args)
    tparams = _research_kv(args.param)
    if args.descriptor:
        tparams["descriptor"] = args.descriptor
    if args.split_by:
        split = {"by": args.split_by}
        if args.edges:
            split["edges"] = [float(x) for x in args.edges.split(",")]
        if args.date:
            split["date"] = args.date
        tparams["split"] = split
    params.update({"test_id": args.test_id, "params": tparams})
    if args.references:
        params["references"] = json.loads(Path(args.references).read_text())
    r = _research_op(args, "run_test", params)
    return _research_print(args, r, render_text(r))


def _runs(flags: list) -> list[tuple[int, int]]:
    out, start = [], None
    for i, f in enumerate(list(flags) + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            out.append((start, i))
            start = None
    return out


def cmd_research_signal(args) -> int:
    from .research.questions import fmt, label
    params: dict = {"flight_id": args.flight_id}
    if args.channel:
        params["channels"] = list(args.channel)
    if args.window:
        a, _, b = args.window.partition(":")
        params["window"] = {"start_s": float(a), "end_s": float(b)}
    if args.reference_channel:
        params["reference"] = args.reference_channel
    if args.references:
        params["references"] = json.loads(Path(args.references).read_text())
    r = _research_op(args, "analyze_signal", params)
    lines = [f"Flight {r['flight_id']} ({r.get('date')}, {r.get('source')}), {r['duration_s']} s"]
    for ch in r["channels"]:
        w = r["strip_windows"][ch]
        lit = [(a, b) for a, b in _runs(r["strips"][ch]["prominent"]) if b - a >= w["window_s"]]
        lines.append(f"  {label(ch)}: strips on {w['window_s']} s windows ({w['basis']}); period prominent over "
                     f"{w['lit_seconds']} s ({fmt(100 * w['lit_share'], nd=1)} %)")
        for a, b in lit:
            sw = [x for x in r["strips"][ch]["swing"][a:b] if x is not None]
            lines.append(f"    {a}–{b} s: swing up to {fmt(max(sw) if sw else None)}")
    win = r.get("window")
    if win:
        lines.append(f"Window {win['start_s']}–{win['end_s']} s:")
        for ch in r["channels"]:
            for m in win["numbers"][ch]:
                refs = "; ".join(x.get("text") or "" for x in m["references"] if x.get("text"))
                lines.append(f"  {m['label']}: {m['text']}" + (f" — beside: {refs}" if refs else ""))
    return _research_print(args, r, "\n".join(lines))


def cmd_research_compare(args) -> int:
    from .research.compare import rows_csv
    from .research.questions import fmt
    params = _research_set_params(args)
    if args.pin:
        params["pinned"] = args.pin
    if args.collapse:
        params["collapse"] = True
    r = _research_op(args, "compare_rows", params)
    if args.csv and not args.json:
        sys.stdout.write(rows_csv(r))
        return 0
    ch = r["channels"][0] if r["channels"] else None
    lines = [f"{r['row_count']} rows, {r['flight_count']} flights" + (" (collapsed)" if r["collapsed"] else "")
             + (f"; {len(r['flights_without'])} flights without a match" if r["flights_without"] else "")]
    for row in r["rows"]:
        v = row["values"].get(ch) or {}
        d = (row.get("delta") or {}).get(ch) or {}
        pin = " *" if row.get("pinned") else ""
        lines.append(f"  {row.get('start_time')}  {row.get('source') or '':<4} DA {fmt(row.get('da_ft')):>6}  "
                     f"swing {fmt(v.get('swing')):>5}  period {fmt(v.get('period_s'), nd=1):>4}"
                     + (f"  Δswing {fmt(d.get('swing')):>5}" if d else "") + pin)
    return _research_print(args, r, "\n".join(lines))


def cmd_research_study(args) -> int:
    """Notebooks (Spec 16 §5; Spec 06 v1.0 retired hand studies): list,
    show, delete, export (zip or html), import (a notebook zip or .ipynb),
    fork (Run this on my flights)."""
    action = args.action
    if action == "list":
        r = _research_op(args, "list_studies", {})
        text = "\n".join(f"{s['study_id']}  {s['name']}" + (f"\n    {s['finding']}" if s.get("finding") else "")
                         for s in r["studies"]) or "No notebooks."
        return _research_print(args, r, text)
    if action == "import":
        if not args.target:
            raise CliUsageError("research study import NOTEBOOK.zip|NOTEBOOK.ipynb")
        r = _research_op(args, "import_study", {"content": Path(args.target).read_bytes()})
        return _research_print(args, r, f"Imported as {r['study_id']}")
    if not args.target:
        raise CliUsageError(f"research study {action} STUDY_ID")
    op = {"show": "load_study", "delete": "delete_study", "export": "export_study",
          "fork": "run_study_on_my_flights"}[action]
    params = {"study_id": args.target}
    if action == "export" and args.format:
        params["format"] = args.format
    r = _research_op(args, op, params)
    if action in ("show", "fork"):
        return _research_print(args, r, f"{r['study_id']}  {r.get('name') or ''}")
    if action == "export":
        return _research_print(args, r, f"Wrote {r['download_url']} ({r['size']} bytes)")
    return _research_print(args, r, f"Deleted {args.target}")


def _add_research_parser(sub, common) -> None:
    p_r = sub.add_parser("research", parents=[common], help="Research: slices, tests and studies (Spec 06)")
    rs = p_r.add_subparsers(dest="research_command", required=True)

    def set_args(p, channels=True):
        p.add_argument("--rule", action="append", metavar="RULE",
                       help="Slice rule: a preset id (full_power), phase:CLIMB, a JSON file or inline JSON; repeatable")
        p.add_argument("--hand", action="append", metavar="FLIGHT:START:END[:LABEL]", help="A hand slice; repeatable")
        p.add_argument("--flight", action="append", metavar="FLIGHT_ID", help="Select these flights (default: all)")
        if channels:
            p.add_argument("--channel", action="append", metavar="CHANNEL", help="Channel(s); repeatable")
        p.add_argument("--reference-channel", metavar="CHANNEL", help="Coupling reference channel (default rpm)")

    p = rs.add_parser("presets", parents=[common], help="Shipped slice rules for the engine profile")
    p.set_defaults(func=cmd_research_presets)

    p = rs.add_parser("slices", parents=[common], help="Build a slice set (build_slices)")
    set_args(p)
    p.add_argument("--all", action="store_true", help="All flights (the default)")
    p.set_defaults(func=cmd_research_slices)

    p = rs.add_parser("samples", parents=[common], help="Aligned samples of slices (get_slice_samples)")
    set_args(p)
    p.add_argument("--slice", action="append", metavar="SLICE_ID", help="Slice id; repeatable (default: all)")
    p.add_argument("--anchor", default="crossing", help="crossing, start, end, peak:CHANNEL or phase:PHASE")
    p.set_defaults(func=cmd_research_samples)

    p = rs.add_parser("test", parents=[common], help="Run a test: cycling, coupling, groups or unusual (run_test)")
    p.add_argument("test_id", choices=["cycling", "coupling", "groups", "unusual"])
    set_args(p)
    p.add_argument("--param", action="append", metavar="KEY=VALUE", help="Test parameter (JSON value); repeatable")
    p.add_argument("--descriptor", help="groups: channel.descriptor, e.g. rpm.swing")
    p.add_argument("--split-by", choices=["da_band", "oat_band", "engine_hours", "source", "date", "rule"])
    p.add_argument("--edges", help="Band edges for --split-by, comma-separated")
    p.add_argument("--date", help="--split-by date: the date (YYYY-MM-DD)")
    p.add_argument("--references", metavar="FILE", help="JSON list of user references")
    p.set_defaults(func=cmd_research_test)

    p = rs.add_parser("signal", parents=[common], help="One flight's rolling strips and window diagnostics (analyze_signal)")
    p.add_argument("flight_id", metavar="FLIGHT_ID")
    p.add_argument("--channel", action="append", metavar="CHANNEL", help="Channel(s); repeatable (default rpm, map_inhg)")
    p.add_argument("--window", metavar="START:END", help="The window, in seconds from the log's start")
    p.add_argument("--reference-channel", metavar="CHANNEL", help="Reference channel for correlation (default rpm)")
    p.add_argument("--references", metavar="FILE", help="JSON list of user references")
    p.set_defaults(func=cmd_research_signal)

    p = rs.add_parser("compare", parents=[common], help="One row per slice, grouped by flight (compare_rows)")
    set_args(p)
    p.add_argument("--pin", metavar="ROW_ID", help="Pin this row (a slice id, or a flight id) as the reference")
    p.add_argument("--collapse", action="store_true", help="One row per flight (median, count)")
    p.add_argument("--csv", action="store_true", help="Print the rows as CSV")
    p.set_defaults(func=cmd_research_compare)

    p = rs.add_parser("study", parents=[common], help="Notebooks: list, show, delete, export, import, fork")
    p.add_argument("action", choices=["list", "show", "delete", "export", "import", "fork"])
    p.add_argument("target", nargs="?", help="STUDY_ID, or a notebook .zip / .ipynb for import")
    p.add_argument("--format", choices=["zip", "html"], help="export: the notebook folder as a zip (default) or one page")
    p.add_argument("--out", metavar="DIR", help="export: folder to write the file into (default: current folder)")
    p.set_defaults(func=cmd_research_study)


def _common_options(suppress_defaults: bool) -> argparse.ArgumentParser:
    """The options every command takes, before or after its name.

    The top-level parser holds the real defaults. Subcommands get the same
    options with SUPPRESS defaults: argparse otherwise writes a subparser's
    defaults over what the top level already parsed, so
    `slingology-eis --workspace X import` silently used the default
    workspace."""
    kw = {"default": argparse.SUPPRESS} if suppress_defaults else {}
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--logs", metavar="DIR", help="Folder of G3X log CSVs", **kw)
    common.add_argument("--workspace", metavar="NAME_OR_PATH",
                         help="Registered workspace name/id, or a literal folder path", **kw)
    common.add_argument("--engine", metavar="NAME", help="Engine profile (e.g. 916iS)", **kw)
    common.add_argument("--json", action="store_true", help="Print the operation result as JSON", **kw)
    common.add_argument("--anonymize", action="store_true", help="Strip aircraft ident/system_id/airport hint", **kw)
    common.add_argument("--quiet", action="store_true", help="Suppress progress/diagnostic output on stderr", **kw)
    return common


def _build_parser() -> argparse.ArgumentParser:
    common = _common_options(suppress_defaults=True)

    parser = argparse.ArgumentParser(prog="slingology-eis", parents=[_common_options(suppress_defaults=False)])
    parser.add_argument("--version", action="version", version=f"slingology-eis {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("engines", parents=[common], help="List available engine profiles")
    p.set_defaults(func=cmd_engines)

    p = sub.add_parser("flight", parents=[common], help="Analyze one flight")
    p.add_argument("log")
    p.set_defaults(func=cmd_flight)

    p = sub.add_parser("ecu", parents=[common], help="ENGINE ECU correlation across flights")
    p.add_argument("paths", nargs="*", help="Specific logs (default: all logs in --logs)")
    p.set_defaults(func=cmd_ecu)

    p = sub.add_parser("fleet", parents=[common], help="Fleet baselines/trends/models")
    p.set_defaults(func=cmd_fleet)

    p = sub.add_parser("report", parents=[common], help="Plain-language per-flight report")
    p.add_argument("log")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("import", parents=[common], help="Analyze logs/folders and update the workspace")
    p.add_argument("paths", nargs="*", help="Specific logs or folders (default: all logs in --logs)")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("flights", parents=[common], help="List known flights and exclusion status")
    p.add_argument("--show-excluded", action="store_true", help="Also list excluded flights with category and reason")
    p.set_defaults(func=cmd_flights)

    p = sub.add_parser("exclude", parents=[common], help="Manually exclude a flight from analysis")
    p.add_argument("filename")
    p.add_argument("--reason", required=True, help="Why this flight is excluded")
    p.set_defaults(func=cmd_exclude)

    p = sub.add_parser("include", parents=[common], help="Bring an excluded flight back into analysis")
    p.add_argument("filename")
    p.add_argument("--reason", default="", help="Optional explanation for the override")
    p.set_defaults(func=cmd_include)

    p_rules = sub.add_parser("rules", parents=[common], help="Rule validation / what-if")
    rules_sub = p_rules.add_subparsers(dest="rules_command", required=True)

    p = rules_sub.add_parser("check", parents=[common], help="Validate a rules file")
    p.add_argument("file")
    p.set_defaults(func=cmd_rules_check)

    p = rules_sub.add_parser("try", parents=[common], help="Diff insights under a candidate rules file")
    p.add_argument("file")
    p.add_argument("--flight", metavar="LOG", help="Flight to evaluate (default: first log in --logs)")
    p.set_defaults(func=cmd_rules_try)

    p_workspace = sub.add_parser("workspace", parents=[common], help="Manage workspaces (Spec 02 v0.5)")
    workspace_sub = p_workspace.add_subparsers(dest="workspace_command", required=True)

    p = workspace_sub.add_parser("list", parents=[common], help="List registered workspaces")
    p.set_defaults(func=cmd_workspace_list)

    p = workspace_sub.add_parser("create", parents=[common], help="Create a new workspace")
    p.add_argument("name")
    p.add_argument("--tail-number", metavar="IDENT", help="Primary tail number (informational only, Spec 02 §5.6)")
    p.set_defaults(func=cmd_workspace_create)

    p = sub.add_parser("data-location", parents=[common],
                       help="Show or change where workspaces are kept (Spec 02 §5.8.1)")
    p.add_argument("action", nargs="?", choices=["set"], help="set: move your data to PATH, or use the data already there")
    p.add_argument("path", nargs="?", help="Folder for the data location")
    p.set_defaults(func=cmd_data_location)

    p = sub.add_parser("drive-auth", parents=[common],
                       help="Sign this machine in to Google Drive for workspace sync (Spec 17)")
    p.add_argument("--forget", action="store_true", help="Sign out on this machine (deletes the local token)")
    p.add_argument("--no-browser", action="store_true", help="Print the sign-in address instead of opening a browser")
    p.add_argument("--timeout", type=float, default=300, help="Seconds to wait for sign-in (default 300)")
    p.set_defaults(func=cmd_drive_auth)

    p = sub.add_parser("drive", parents=[common], help="Google Drive sync for a workspace (Spec 17)")
    p.add_argument("action", choices=sorted(_DRIVE_OPS),
                   help="status | link (turn sync on) | unlink (turn it off; the Drive copy stays) | "
                        "sync (pull, then push) | discover (workspaces synced from your other machines) | "
                        "delete (move the workspace's Drive copy to Drive's trash; shows what first)")
    p.add_argument("--take-drive", action="append", metavar="PATH",
                   help="sync: reload a conflicted document from Drive (repeatable)")
    p.add_argument("--yes", action="store_true", help="delete: do it (without it, only shows what would go)")
    p.set_defaults(func=cmd_drive)

    p = sub.add_parser("explain", parents=[common], help="Plain-text topic help (Spec 01 §8.8)")
    p.add_argument("topic_id", nargs="?", help="Topic id to explain (default: every applicable topic)")
    p.set_defaults(func=cmd_explain)

    p = sub.add_parser("export-workspace", parents=[common], help="Export a workspace to share (Spec 02 §7)")
    p.add_argument("--include-logs", action="store_true", help="Pack the logs into a zip with the export")
    p.add_argument("--anonymise", action="store_true", help="Anonymise the included logs' copies (needs --include-logs)")
    p.add_argument("--out", metavar="DIR", help="Folder to write the export into (default: current folder)")
    p.set_defaults(func=cmd_export_workspace)

    p = sub.add_parser("import-workspace", parents=[common], help="Import a workspace export as a new workspace (Spec 02 §7)")
    p.add_argument("path", help="The export zip (its logs are imported with it), an .eisworkspace file, or an unzipped export folder")
    p.add_argument("--name", help="Name for the new workspace (default: the sender's name + \" (imported)\")")
    # --logs FOLDER (the common option): your own copies of the logs to link.
    p.add_argument("--yes", action="store_true", help="Analyse the matched flights without asking")
    p.set_defaults(func=cmd_import_workspace)

    _add_research_parser(sub, common)

    p = sub.add_parser("serve", parents=[common], help="Start the local server + UI (Spec 04 §9.2 adapter)")
    p.add_argument("--port", type=int, default=8420, help="Port to bind on 127.0.0.1 (default: 8420)")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("mcp", parents=[common], help="The MCP server for Claude (Spec 16 §4): stdio; tools; call")
    p.add_argument("mcp_action", nargs="?", choices=["serve", "tools", "call"], default="serve",
                   help="serve (default): the stdio server; tools: list the tools; call: run one tool")
    p.add_argument("tool", nargs="?", help="call: the tool's name")
    p.add_argument("arguments", nargs="?", help="call: the tool's arguments as a JSON object")
    p.add_argument("--serve", action="store_true", help="Also start the web server in the same process")
    p.add_argument("--port", type=int, default=8420, help="--serve: port on 127.0.0.1 (default: 8420)")
    p.add_argument("--aircraft", help="The aircraft (id or name) whose workspace the tools open (Spec 16 D10); "
                                      "default: the registry's only aircraft, else the most recently opened")
    p.add_argument("--log-folder", action="append", default=[], metavar="DIR",
                   help="serve: a log folder to link to the workspace the tools open (repeatable; added, never removed)")
    p.add_argument("--log-file", action="store_true",
                   help="serve: also write the server's messages to cache/mcp.log under the data root")
    p.set_defaults(func=cmd_mcp)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except CliUsageError as e:
        print(f"usage error: {e}", file=sys.stderr)
        return 2
    except _data_location.DataLocationMissing as e:
        print(f"usage error: {e}", file=sys.stderr)
        return 2
    except CliOperationError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
