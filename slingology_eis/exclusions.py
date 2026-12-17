"""
exclusions.py — log admission and flight exclusions
(docs/specs/02-results-bundle-and-workspace.md §5.11, §6.8).

Replaces silently dropping ground sessions and other unwanted flights at
load time with an explicit, visible record: every exclusion — automatic
(ground session, short flight, corrupt log) or user-chosen — is written
to exclusions.json, one file per workspace, and can be overridden.

This module is Tier 1 of Spec 02 §5.11 — admission: whether a log in a
workspace's folders becomes a flight_id at all. An excluded log never
does (no flights/<id>, no analysis); it is listed only in the Flights
tab's Skipped panel. Tier 2 — whether an already-analyzed flight feeds
baselines — is a separate mechanism, FleetSelection.excluded in
fleet/selection.json (workspace.py), keyed by flight_id, not filename.

Usage
-----
    from slingology_eis.exclusions import load_exclusions, is_excluded, add_auto_exclusion

    exclusions = load_exclusions(workspace_dir)
    if not is_excluded(filename, exclusions):
        ...
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

from .phases import AIRBORNE_PHASES, phase_summary

_EXCLUSIONS_FILENAME = "exclusions.json"
_SCHEMA_VERSION = 1

# Every category exclusion_summary() reports, even at zero — callers can
# index the result without a .get(..., 0) guard.
_KNOWN_CATEGORIES = ("ground_session", "short_flight", "corrupt_log", "user_defined", "not_in_sender")

# Spec 02 v0.11 §7.5: in an imported workspace, a log whose flight isn't in
# the sender's manifest is held out until the user includes it.
NOT_IN_SENDER_REASON = "Not in the sender's workspace"


def _exclusions_path(workspace_dir: Path) -> Path:
    return Path(workspace_dir) / _EXCLUSIONS_FILENAME


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _find_entry(exclusions: dict, filename: str) -> Optional[dict]:
    for entry in exclusions.get("entries", []):
        if entry["filename"] == filename:
            return entry
    return None


def load_exclusions(workspace_dir: Path) -> dict:
    """Load exclusions.json; return an empty structure if it doesn't exist."""
    path = _exclusions_path(workspace_dir)
    if not path.exists():
        return {"version": _SCHEMA_VERSION, "entries": []}
    return json.loads(path.read_text())


def save_exclusions(workspace_dir: Path, exclusions: dict) -> None:
    """Write exclusions.json atomically."""
    path = _exclusions_path(workspace_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(exclusions, indent=2))
    tmp.replace(path)


def _rolling_name(filename: str) -> bool:
    """A name a SkyView download reuses for different recordings: a session
    selector, or a USER_LOG_DATA file (its sessions roll out over time)."""
    return "#s" in filename or "USER_LOG_DATA" in filename.upper()


def _manual(entry: dict) -> bool:
    """A decision the user made (an exclusion or an override), not one the
    scan can simply make again from the recording."""
    return entry.get("source") == "user" or bool(entry.get("user_override"))


def bind_recording(workspace_dir: Path, filename: str, key: str, version: dict) -> None:
    """A rolling file may reuse a name/slot. Retire only that slot's old
    decision, retaining overrides for the exact recording if it reappears.

    A manual decision recorded before entries carried a recording key has
    no evidence of which recording it meant. It is bound to the recording
    now under its name (`bound_on_upgrade`) rather than retired, so the
    user's decision keeps its effect; from then on a different recording
    under the name retires it as usual."""
    doc = load_exclusions(workspace_dir)
    old = _find_entry(doc, filename)
    if old and old.get("source_key") == key:
        if not old.get("recording_digest"):
            old["recording_digest"] = version["digest"]
            save_exclusions(workspace_dir, doc)
        return
    digest = version["digest"]
    if old and not old.get("source_key") and _manual(old):
        old.update(source_key=key, recording_digest=digest, bound_on_upgrade=True)
        save_exclusions(workspace_dir, doc)
        return
    entries = doc["entries"]
    if old:
        # Keep unbound legacy decisions for review without assigning them to new bytes.
        entries.remove(old)
        doc.setdefault("recording_history", []).append(old)
    same = next((e for e in entries + doc.get("recording_history", [])
                 if (e.get("recording_digest") == digest or e.get("source_key") == key)
                 and (e.get("user_override") or e.get("source") == "user")), None)
    if same:
        entries.append(dict(same, filename=filename, source_key=key, recording_digest=digest))
    if old or same:
        save_exclusions(workspace_dir, doc)


def is_excluded(filename: str, exclusions: dict, source_key: Optional[str] = None) -> bool:
    """
    Return True if this filename should be excluded from analysis.
    Respects user_override: an overridden entry returns False.

    `source_key` is the log unit's key; every caller that has one passes it,
    so one entry gets one verdict on every path (scan, pending work, upload,
    CLI). An entry bound to a recording applies only to that recording. A
    legacy entry (no key) on a rolling SkyView name settles nothing about
    the recording now under that name, unless the user made it.
    """
    entry = _find_entry(exclusions, filename)
    if entry is None:
        return False
    if source_key:
        if entry.get("source_key"):
            if source_key != entry["source_key"]:
                return False
        elif _rolling_name(filename) and not _manual(entry):
            return False   # an auto decision on a rolling name: the recording is re-evaluated
    return not entry.get("user_override", False)


def decided_by_name(filename: str, exclusions: dict) -> bool:
    """Whether is_excluded's verdict for this name doesn't depend on the
    recording's key, so it can be given without reading the file: an entry
    with no key, on a name that isn't rolling or that the user decided."""
    entry = _find_entry(exclusions, filename)
    return entry is not None and not entry.get("source_key") and (not _rolling_name(filename) or _manual(entry))


def add_auto_exclusion(workspace_dir: Path, filename: str, category: str, reason: str, *,
                       key: Optional[str] = None, recording: Optional[dict] = None) -> None:
    """
    Write an auto-exclusion entry if one doesn't already exist for this
    filename. Idempotent — re-running detection on the same file doesn't
    create duplicate entries (and doesn't clobber a user's override of an
    earlier auto-exclusion for the same file).
    """
    exclusions = load_exclusions(workspace_dir)
    if _find_entry(exclusions, filename) is not None:
        return
    exclusions.setdefault("entries", []).append({
        "filename": filename,
        "source": "auto",
        **({"source_key": key, "recording_digest": recording["digest"]} if recording else {}),
        "reason": reason,
        "category": category,
        "excluded_at": _now_iso(),
        "user_override": False,
    })
    save_exclusions(workspace_dir, exclusions)


def add_imported_entry(workspace_dir: Path, filename: str, entry: dict) -> bool:
    """Spec 02 v0.11 §7.5: an imported workspace's admission record is keyed
    by source_key; when a scan finds that file here, its entry is recorded
    under this machine's file name — category, reason, source and any user
    override exactly as the sender had them. Create-only. True if added."""
    exclusions = load_exclusions(workspace_dir)
    if _find_entry(exclusions, filename) is not None:
        return False
    exclusions["entries"].append({
        "filename": filename,
        "source": entry.get("source", "auto"),
        **{k: entry[k] for k in ("source_key", "recording_digest") if k in entry},
        "reason": entry.get("reason", ""),
        "category": entry.get("category", "user_defined"),
        "excluded_at": entry.get("excluded_at") or _now_iso(),
        "user_override": bool(entry.get("user_override", False)),
        **({"override_reason": entry["override_reason"]} if entry.get("override_reason") else {}),
        **({"overridden_at": entry["overridden_at"]} if entry.get("overridden_at") else {}),
    })
    save_exclusions(workspace_dir, exclusions)
    return True


def add_user_exclusion(workspace_dir: Path, filename: str, reason: str, *,
                       key: Optional[str] = None, recording: Optional[dict] = None) -> None:
    """
    Add a user-defined exclusion entry. If an entry (auto or user) already
    exists for this filename, it's replaced with a fresh user_defined one
    — an explicit user exclusion always wins over a prior auto-exclusion
    for the same file.

    A SkyView name is reused for different recordings, so the entry names
    the recording it excludes: `key`/`recording` when the caller read the
    log (the one under the name now), else the recording the replaced
    entry was already bound to. G3X and AXIS entries stay keyless.
    """
    exclusions = load_exclusions(workspace_dir)
    entries = exclusions.setdefault("entries", [])
    existing = _find_entry(exclusions, filename)
    new_entry = {
        "filename": filename,
        "source": "user",
        "reason": reason,
        "category": "user_defined",
        "excluded_at": _now_iso(),
        "user_override": False,
    }
    if key:
        new_entry.update(source_key=key, **({"recording_digest": recording["digest"]} if recording else {}))
    elif existing is not None and existing.get("source_key"):
        new_entry.update({k: existing[k] for k in ("source_key", "recording_digest") if existing.get(k)})
    if existing is not None:
        entries[entries.index(existing)] = new_entry
    else:
        entries.append(new_entry)
    save_exclusions(workspace_dir, exclusions)


def set_user_override(
    workspace_dir: Path, filename: str, override: bool, override_reason: str = "",
) -> None:
    """
    Set or clear the user_override flag on an existing entry. This is the
    only way to bring a flight back into baselines — the entry itself is
    never deleted, so the auto-rule (or the user's own past exclusion)
    that created it stays on record.
    """
    exclusions = load_exclusions(workspace_dir)
    entry = _find_entry(exclusions, filename)
    if entry is None:
        raise ValueError(f"no exclusion entry for {filename!r} to override")
    entry["user_override"] = override
    if override and override_reason:
        entry["override_reason"] = override_reason
    elif not override:
        entry.pop("override_reason", None)
    save_exclusions(workspace_dir, exclusions)


def exclusion_summary(exclusions: dict) -> dict:
    """
    Return counts by category and override status, for the Flights tab
    header line and the CLI output, e.g. {"ground_session": 14,
    "short_flight": 3, "corrupt_log": 0, "user_defined": 2, "overridden": 1}.

    Category counts are of every entry ever recorded in that category,
    regardless of override status — "overridden" is a separate, additive
    tally of how many of those entries are currently back in baselines.
    """
    counts = {cat: 0 for cat in _KNOWN_CATEGORIES}
    overridden = 0
    for entry in exclusions.get("entries", []):
        counts[entry["category"]] = counts.get(entry["category"], 0) + 1
        if entry.get("user_override"):
            overridden += 1
    counts["overridden"] = overridden
    return counts


# A ground run (#8, Spec 02 v0.3x §5.11.2): no airborne phase, but the
# engine ran — RPM above this. 500 rpm is below any idle and above the
# starter's cranking speed and sensor noise.
ENGINE_RUNNING_RPM = 500


def engine_ran(df: pd.DataFrame) -> bool:
    """Whether the log's RPM ever passed ENGINE_RUNNING_RPM. A log with no
    RPM at all (avionics on, engine monitor off) did not."""
    if "rpm" not in df.columns:
        return False
    return bool((pd.to_numeric(df["rpm"], errors="coerce") > ENGINE_RUNNING_RPM).any())


def is_ground_run(fa) -> bool:
    """A stored flight with no airborne phase: a ground run kept as a flight
    (the engine ran). Shown with status *Ground session* and never part of
    the fleet or the reference set (Spec 02 §5.11.2)."""
    phases = fa.get("phases") if isinstance(fa, dict) else getattr(fa, "phases", None)
    return bool(phases) and not any(p.get("phase") in AIRBORNE_PHASES for p in phases)


def reopenable(exclusions: dict, filename: str, source_key: Optional[str] = None) -> bool:
    """Whether this name's entry is the app's own pre-v0.30 ground-session or
    short-flight skip of this recording — the kind the classifier now
    admits (Spec 02 v0.30), and drop_auto_ground_session removes once the
    log is filed. The pilot's entries and overrides are never reopenable."""
    e = _find_entry(exclusions, filename)
    return bool(e and e.get("source") == "auto" and e.get("category") in ("ground_session", "short_flight")
                and not e.get("user_override") and (not source_key or e.get("source_key") in (None, source_key)))


def drop_auto_ground_session(workspace_dir: Path, filename: str, source_key: Optional[str] = None) -> bool:
    """An automatic `ground_session` or `short_flight` entry for a log now
    admitted (a ground run or a short flight, Spec 02 v0.30): removed, so
    the Skipped list doesn't also show the flight. Only the app's own entry
    for this recording; one the pilot made or overrode is theirs to keep.
    Returns whether one was removed."""
    data = load_exclusions(workspace_dir)
    e = _find_entry(data, filename)
    if (e is None or e.get("source") != "auto" or e.get("category") not in ("ground_session", "short_flight")
            or e.get("user_override") or (source_key and e.get("source_key") not in (None, source_key))):
        return False
    data["entries"].remove(e)
    save_exclusions(workspace_dir, data)
    return True


def airborne_min(fa) -> float:
    """A stored flight's airborne minutes, from its phase segments."""
    phases = fa.get("phases") if isinstance(fa, dict) else getattr(fa, "phases", None)
    return sum(float(p["end_s"]) - float(p["start_s"]) for p in (phases or [])
               if p.get("phase") in AIRBORNE_PHASES) / 60.0


# A gap between two readings longer than this many cadences isn't counted
# as running time: the log stopped, not the engine (review R06).
RUNNING_GAP_CADENCES = 3


def engine_running_minutes(df: pd.DataFrame) -> Optional[float]:
    """Minutes the engine was observed running: the time from each reading
    with RPM above ENGINE_RUNNING_RPM to the next reading, a gap longer
    than RUNNING_GAP_CADENCES typical intervals counted as one interval.
    Several starts add up. None when the log has no RPM evidence at all
    (no RPM channel, or every reading blank) — not the same as 0, an
    engine seen stopped throughout. From RPM, not phases: an engine that
    starts and stops below the warm-up threshold stays in ENGINE_START for
    the rest of the log (review R06)."""
    if "rpm" not in df.columns or "datetime" not in df.columns or df.empty:
        return None
    rpm = pd.to_numeric(df["rpm"], errors="coerce")
    if not rpm.notna().any():
        return None
    t = pd.to_datetime(df["datetime"])
    dt = t.diff().dt.total_seconds().shift(-1)            # reading i lasts until reading i+1
    step = float(dt[dt > 0].median()) if (dt > 0).any() else 1.0
    dt = dt.fillna(step).clip(lower=0)
    dt = dt.where(dt <= RUNNING_GAP_CADENCES * step, step)
    return round(float(dt[(rpm > ENGINE_RUNNING_RPM).to_numpy()].sum()) / 60.0, 2)


def is_short_flight(fa, min_flight_duration_min: int) -> bool:
    """A flight airborne for less than min_flight_duration_min (but airborne):
    an ordinary flight, in the reference set, labelled *Short flight*
    (Spec 02 v0.30). Pattern work and test flights are analysis data."""
    return min_flight_duration_min > 0 and 0 < airborne_min(fa) < min_flight_duration_min


GROUND_RUN_NOT_REFERENCE = ("A ground run: the engine ran but the aircraft never flew, "
                            "so it is never reference data.")


def classify_for_auto_exclusion(
    df: pd.DataFrame, min_flight_duration_min: int, check_short_flight_and_gap: bool = True,
) -> tuple[Optional[str], Optional[str]]:
    """
    Apply the three auto-exclusion rules, in priority order (ground_session
    > short_flight > corrupt_log), to an already phase-annotated DataFrame
    (`detect_phases()` must already have run — this doesn't run it itself,
    so a caller that already has phases from an earlier step doesn't pay
    for it twice). Returns (category, reason), or (None, None) if the
    flight should be kept.

    check_short_flight_and_gap=False skips straight to the ground_session
    check only — for a caller with no config.json / no persistence to
    resolve min_flight_duration_min against (load_directory()'s
    workspace_dir=None case).

    The single source of truth for what counts as "not really a flight",
    shared by loader.py's load_directory() (CLI/notebook path) and
    workspace.py's scan_workspace() (web UI folder-scan path) — the two
    ingestion paths silently disagreeing on this (scan_workspace had no
    such check at all until this was added) is exactly the kind of bug a
    second hand-written copy of this logic invites.
    """
    if not any(p in AIRBORNE_PHASES for p in df["phase"].unique()):
        # A ground run (the engine ran) is kept as a flight, shown as a
        # ground session and kept out of the fleet; only a session in which
        # the engine never ran is skipped (#8, Spec 02 §5.11.2).
        if engine_ran(df):
            return None, None
        # Review F04: RPM that never passed 500 is not the same as no RPM.
        has_rpm = "rpm" in df.columns and pd.to_numeric(df["rpm"], errors="coerce").notna().any()
        return "ground_session", ("no airborne phase detected; engine not running (RPM never above 500)" if has_rpm
                                  else "no airborne phase detected; no RPM recorded")

    if not check_short_flight_and_gap:
        return None, None

    # A short flight (airborne, under min_flight_duration_min) is no longer
    # skipped: it is an ordinary flight, labelled Short flight (Spec 02
    # v0.30). The owner's 8.6-minute circuits testing a prop pitch change
    # were being hidden.

    gap = df["datetime"].diff().max()
    if pd.notna(gap) and gap > pd.Timedelta(minutes=5):
        return "corrupt_log", (f"time gap of {gap.total_seconds() / 60:.0f} min within "
                                f"a single session — possible avionics restart or SD card error")

    return None, None
