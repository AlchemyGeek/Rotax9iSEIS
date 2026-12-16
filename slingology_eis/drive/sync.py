"""
Drive-synced workspaces: layout, link, pull, push, discovery (Spec 17).

**Layout (§5).** In the pilot's Drive, one app folder:

    SlingologyEIS/
      logs/<fingerprint>.csv          the shared pool; appProperties carry
                                      the fingerprint and the original filename
      workspaces/<workspace id>/      one folder per synced workspace
        manifest.json                 the workspace's identity and its flights,
                                      each by the fingerprints of its logs
        settings.json, journal.json, filters.json, studies/<id>/notebook.ipynb, …
        flights/<id>/analysis.json, fleet/analysis.json, …

A workspace folder holds its documents flat, each named by its path in the
local workspace (`appProperties.eis_path`), so one listing call sees them
all. Which documents travel follows the export's table (Spec 02 §7.1,
workspace_export.DOCUMENTS): every *carried* document is an **artifact**,
conflict-checked (§9); the analyses (`flights/*/analysis.json`,
`flights/*/ident.json`, `fleet/analysis.json`) travel as **derived**
documents, so a new machine shows the workspace without reading a single
log — recomputable from the logs, they are last-writer-wins, never a
conflict. Nothing local-only travels: the local manifest's folders,
per-flight `sources.json` (paths on one machine), uploaded logs (their
bytes go to the pool), documents, the inbox cache. `settings.json`
travels without `last_view` (where this machine's window was).

**State.** `drive_sync.json` in the workspace (local; never exported):
the Drive folder, and for every synced document the Drive id, the
`version` this machine last saw and the content hash it had then. A change
on either side is a difference from that record — so an offline edit is
simply a difference that the next push finds (§8: nothing queues, nothing
is lost).

**Concurrency (§9).** Push re-reads a file's `version` immediately before
writing it; if it moved since this machine last saw it, the write is
refused and the path is recorded as a conflict. Pull refuses to overwrite
a local change the same way. A conflict stays until the pilot reloads
(takes Drive's copy) — no merge.

**Flights.** The Drive manifest lists each flight's fingerprints. A pull
gives a flight another machine added a `sources.json` that points at the
workspace's Drive folder (source.DRIVE_FOLDER_NAME), so its log is read
from the pool the first time it is opened, and the scan's fast path
recognises it without reading it. A flight removed on another machine (in
the manifest this machine last saw, absent now) is removed here.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

from .. import workspace as ws
from .. import workspace_export as wx
from ..loader import source_key as _source_key, split_session_name
from ..log_sources import DISK, run_now
from .backend import DriveBackend, DriveError, DriveNotFound
from .layout import STATE_FILE, Layout, find_folder, forget_layouts, layout, pool_id, referenced_keys  # noqa: F401
from .source import (APP_FILENAME, APP_KIND, APP_SOURCE_KEY, DRIVE_FOLDER_NAME, DRIVE_FOLDER_PREFIX, drive_folder_id,
                     pool_entry)

DRIVE_MANIFEST = "manifest.json"
MANIFEST_FORMAT = "eis-drive-workspace"
MANIFEST_VERSION = 1
APP_PATH = "eis_path"
APP_WORKSPACE_ID = "eis_workspace_id"

# Derived documents that travel, so a new machine needs no log to show the
# workspace (§10). The rest of the derived class is rebuilt by a scan.
SYNCED_DERIVED = ("flights/*/analysis.json", "flights/*/ident.json", "fleet/analysis.json")

_IGNORED = {".DS_Store", "Thumbs.db", "desktop.ini"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── Which documents travel ──────────────────────────────────────────────────

def sync_class(rel: str) -> Optional[str]:
    """"artifact", "derived", or None (stays on this machine)."""
    if rel == STATE_FILE or rel == DRIVE_MANIFEST:
        return None
    hit = wx.classify(rel)
    if hit is None:
        return None
    if hit[0] == "carried":
        return "artifact"
    if hit[0] == "derived" and any(fnmatch.fnmatchcase(rel, p) for p in SYNCED_DERIVED):
        return "derived"
    return None


def local_docs(ws_dir: Path) -> dict[str, str]:
    out = {}
    for p in sorted(ws_dir.rglob("*")):
        if not p.is_file() or p.name in _IGNORED or p.name.startswith("."):
            continue
        rel = p.relative_to(ws_dir).as_posix()
        cls = sync_class(rel)
        if cls is not None:
            out[rel] = cls
    return out


def _project(rel: str, data: bytes) -> bytes:
    """What travels of a document: settings.json without last_view."""
    if rel != "settings.json":
        return data
    try:
        d = json.loads(data)
    except ValueError:
        return data
    d.pop("last_view", None)
    return (json.dumps(d, indent=2, sort_keys=True) + "\n").encode()


def doc_bytes(ws_dir: Path, rel: str) -> Optional[bytes]:
    p = ws_dir / rel
    try:
        return _project(rel, p.read_bytes())
    except (FileNotFoundError, IsADirectoryError):
        return None


def _whole(rel: str, data: bytes) -> bool:
    """A JSON document read mid-write doesn't parse; it isn't pushed until it does."""
    if not (rel.endswith(".json") or rel.endswith(".ipynb")):
        return True
    try:
        json.loads(data)
        return True
    except ValueError:
        return False


def _atomic_write(p: Path, data: bytes) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, p)


def write_doc(ws_dir: Path, rel: str, data: bytes) -> None:
    if rel == "settings.json":
        incoming = json.loads(data)
        try:
            local = json.loads((ws_dir / rel).read_text())
        except (OSError, ValueError):
            local = {}
        if local.get("last_view") is not None:
            incoming["last_view"] = local["last_view"]
        data = json.dumps(incoming, indent=2).encode()
    _atomic_write(ws_dir / rel, data)


# ── State ────────────────────────────────────────────────────────────────────

def _empty_state() -> dict:
    return {"version": 1, "linked": False, "folder_id": None, "linked_at": None,
            "last_pull_at": None, "last_push_at": None, "last_error": None,
            "files": {}, "manifest": None, "flights_seen": [], "keys": [], "conflicts": []}


def load_state(ws_dir: Path) -> dict:
    try:
        raw = json.loads((ws_dir / STATE_FILE).read_text())
        return {**_empty_state(), **raw}
    except (OSError, ValueError):
        return _empty_state()


def save_state(ws_dir: Path, state: dict) -> None:
    _atomic_write(ws_dir / STATE_FILE, (json.dumps(state, indent=2, sort_keys=True) + "\n").encode())


def is_linked(ws_dir: Path) -> bool:
    return bool(load_state(ws_dir).get("linked"))


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def workspace_lock(ws_dir: Path) -> threading.RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(str(Path(ws_dir).resolve()), threading.RLock())


def _remote_files(b: DriveBackend, folder_id: str) -> dict:
    out = {}
    for f in b.list_children(folder_id):
        if f.is_folder:
            continue
        out[(f.app_properties or {}).get(APP_PATH) or f.name] = f
    return out


def _pool(b: DriveBackend, lay: Layout) -> dict:
    return {f.app_properties[APP_SOURCE_KEY]: f for f in b.list_children(lay.logs_id)
            if (f.app_properties or {}).get(APP_SOURCE_KEY)}


# ── The Drive manifest ───────────────────────────────────────────────────────

def _canonical(obj: dict) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode()


def build_manifest(ws_dir: Path, registry_path: Optional[Path] = None) -> dict:
    m = ws.load_manifest(ws_dir)
    flights = []
    for fid in ws.list_flight_ids(ws_dir):
        src = ws.load_sources(ws_dir, fid)
        if src is None:
            continue
        imports, seen = [], set()
        for imp in src.imports:
            if imp.source_key in seen:
                continue
            seen.add(imp.source_key)
            row = {"source_key": imp.source_key, "filename": imp.filename, "via": imp.via}
            if imp.file_key:
                row["file_key"] = imp.file_key   # a session of a multi-session file: the pool holds the file
            if imp.recording:
                row["recording"] = imp.recording
            imports.append(row)
        flights.append({"flight_id": fid, "imports": imports})
    out = {"format": MANIFEST_FORMAT, "version": MANIFEST_VERSION,
           "workspace": {"id": m.id, "name": m.name, "engine_model": m.engine_model,
                         "primary_tail_number": m.primary_tail_number, "aircraft_id": _aircraft_of(ws_dir, registry_path)},
           "flights": flights}
    if registry_path is not None:
        from .. import aircraft as _aircraft
        entry = next((e for e in ws.load_registry(registry_path).workspaces if e.id == m.id), None)
        if entry is not None and entry.aircraft_id:
            try:
                out["aircraft"] = _aircraft.exported(_aircraft.load(registry_path.parent, entry.aircraft_id))
            except Exception:  # noqa: BLE001 — the aircraft record is optional here
                pass
    return out


def _manifest_keys(man: dict) -> set[str]:
    """The pool files a manifest references: a session's file, else the log."""
    return {i.get("file_key") or i["source_key"] for f in man.get("flights", []) for i in f.get("imports", [])}


def _ensure_drive_folder(ws_dir: Path, registry_path: Optional[Path]) -> None:
    m = ws.load_manifest(ws_dir)
    ws.add_log_folder(ws_dir, DRIVE_FOLDER_NAME, registry_path, folder_id=drive_folder_id(m.id))


def _materialise(ws_dir: Path, flight: dict, pool: dict) -> None:
    """A flight another machine added: sources pointing at the Drive folder."""
    imports = []
    for i in flight.get("imports", []):
        sk = i["source_key"]
        fk = i.get("file_key") or sk          # the pool file: a session's whole file, else the log
        f = pool.get(fk)
        entry = pool_entry(f) if f is not None else None
        base = split_session_name(i.get("filename") or "")[0] or fk + ".csv"
        rel = entry.relative_path if entry else f"{fk}/{base}"
        size, mtime = (ws.file_stat(entry) if entry else (None, None))
        imports.append(ws.ImportRecord(source_key=sk, log_folder_path=DRIVE_FOLDER_NAME, relative_path=rel,
                                       filename=i.get("filename") or rel.rsplit("/", 1)[-1], imported_at=_now(),
                                       via=i.get("via", "unknown"), size=size, mtime_ms=mtime,
                                       file_key=i.get("file_key"), recording=i.get("recording")))
    current = ws.load_sources(ws_dir, flight["flight_id"]) or ws.FlightSources(flight["flight_id"])
    known = {i.source_key for i in current.imports}
    current.imports.extend(i for i in imports if i.source_key not in known)
    ws.save_sources(ws_dir, current)


# ── Pull ─────────────────────────────────────────────────────────────────────

def _record(state: dict, rel: str, f, sha: Optional[str]) -> None:
    state["files"][rel] = {"id": f.id, "version": f.version, "sha256": sha}


def _add_conflict(state: dict, rel: str, f) -> None:
    state["conflicts"] = [c for c in state["conflicts"] if c["path"] != rel] + [{
        "path": rel, "drive_version": f.version, "drive_modified_time": f.modified_time,
        "seen_version": (state["files"].get(rel) or {}).get("version"), "detected_at": _now()}]


def _clear_conflict(state: dict, rel: str) -> None:
    state["conflicts"] = [c for c in state["conflicts"] if c["path"] != rel]


def _aircraft_of(ws_dir: Path, registry_path: Optional[Path]) -> Optional[str]:
    if registry_path is None:
        return None
    wid = ws.load_manifest(ws_dir).id
    e = next((e for e in ws.load_registry(registry_path).workspaces if e.id == wid), None)
    return e.aircraft_id if e is not None else None


def _with_aircraft(ws_dir: Path, b: DriveBackend, registry_path: Optional[Path], out: dict,
                   take_drive: Iterable[str], push: bool) -> dict:
    """§15.1: a synced workspace's pull and push carry its aircraft along."""
    from . import aircraft_sync as _as
    aid = _aircraft_of(ws_dir, registry_path)
    if aid is None or out.get("drive_copy_deleted") or not is_linked(ws_dir):
        return out
    take = [t[len(_as.TAKE_PREFIX):] for t in take_drive if t.startswith(_as.TAKE_PREFIX)]
    got = _as.sync(registry_path.parent, aid, b, take_drive=take, push=push)
    out["aircraft"] = {"aircraft_id": aid, "pulled": got["pull"]["pulled"],
                       "pushed": (got["push"] or {}).get("pushed", [])}
    out["conflicts"] = list(out.get("conflicts") or []) + [_as.TAKE_PREFIX + c for c in got["conflicts"]]
    from . import documents_sync as _dd
    if _dd.enabled(registry_path.parent, aid):
        # §15.2: the aircraft's documents, under their own switch.
        dtake = [t[len(_dd.TAKE_PREFIX):] for t in take_drive if t.startswith(_dd.TAKE_PREFIX)]
        dg = _dd.sync(registry_path.parent, aid, b, take_drive=dtake, push=push)
        out["documents"] = {"pulled": [r for r in dg["pull"]["pulled"] if not r.startswith(_dd.INDEX)],
                            "pushed": [r for r in (dg["push"] or {}).get("pushed", []) if not r.startswith(_dd.INDEX)]}
        out["conflicts"] += [_dd.TAKE_PREFIX + c for c in dg["conflicts"]]
    return out


def _workspace_take(take_drive: Iterable[str]) -> list[str]:
    from .aircraft_sync import TAKE_PREFIX
    from .documents_sync import TAKE_PREFIX as DOCS
    return [t for t in take_drive if not t.startswith((TAKE_PREFIX, DOCS))]


def pull(ws_dir: Path, b: DriveBackend, registry_path: Optional[Path] = None, drive_wins: bool = False,
         take_drive: Iterable[str] = ()) -> dict:
    take_drive = list(take_drive)
    out = _pull(ws_dir, b, registry_path, drive_wins, _workspace_take(take_drive))
    return _with_aircraft(ws_dir, b, registry_path, out, take_drive, push=False)


def push(ws_dir: Path, b: DriveBackend, sources: Callable = DISK, registry_path: Optional[Path] = None) -> dict:
    """Send this machine's changes (§8: after a write, debounced; on close;
    in Sync now), refusing any that would overwrite a change made elsewhere;
    then the workspace's aircraft (§15.1)."""
    out = _push(ws_dir, b, sources, registry_path)
    return _with_aircraft(ws_dir, b, registry_path, out, (), push=True)


def _pull(ws_dir: Path, b: DriveBackend, registry_path: Optional[Path] = None, drive_wins: bool = False,
          take_drive: Iterable[str] = ()) -> dict:
    """Bring Drive's changes in (§8: on open, on switch, in Sync now).
    `drive_wins` (first pull of a workspace found on Drive) and `take_drive`
    (the pilot reloading conflicted paths) take Drive's copy over a local one."""
    with workspace_lock(ws_dir):
        state = load_state(ws_dir)
        lay = layout(b)
        remote = _remote_files(b, state["folder_id"])
        out = {"pulled": [], "deleted_locally": [], "flights_added": [], "flights_updated": [], "flights_removed": [],
               "conflicts": []}
        take = set(take_drive)

        mf = remote.pop(DRIVE_MANIFEST, None)
        if mf is None and state.get("manifest"):
            # The workspace was deleted from Drive (Q2's Delete from Google
            # Drive, elsewhere, or by hand): stop syncing, change nothing here.
            _unlink_locked(ws_dir, registry_path, "deleted_in_drive")
            out["drive_copy_deleted"] = True
            return out
        removed_fids: set[str] = set()
        if mf is not None and (state.get("manifest") or {}).get("version") != mf.version:
            man = json.loads(b.download(mf.id))
            remote_flights = {f["flight_id"]: f for f in man.get("flights", [])}
            local = set(ws.list_flight_ids(ws_dir))
            new = [fid for fid in remote_flights if fid not in local]
            # A promoted recording keeps its flight ID but adds a source.
            updated = []
            for fid in local.intersection(remote_flights):
                dynon = [i for i in remote_flights[fid]["imports"] if i.get("via") == "dynon"]
                if dynon:
                    current = ws.load_sources(ws_dir, fid)
                    keys = {i.source_key for i in current.imports} if current else set()
                    if any(i["source_key"] not in keys for i in dynon):
                        updated.append(fid)
            if new or updated:
                pool = _pool(b, lay)
                _ensure_drive_folder(ws_dir, registry_path)
                for fid in new + updated:
                    _materialise(ws_dir, remote_flights[fid], pool)
                out["flights_added"] = sorted(new)
                # A flight here that another computer extended with a longer
                # SkyView download (a promoted recording): reported, not silent.
                out["flights_updated"] = sorted(updated)
            for fid in sorted((set(state.get("flights_seen") or []) - set(remote_flights)) & local):
                ws.remove_flight(ws_dir, fid)
                removed_fids.add(fid)
            out["flights_removed"] = sorted(removed_fids)
            state["flights_seen"] = sorted(remote_flights)
            state["keys"] = sorted(_manifest_keys(man) | set(state.get("keys") or []))
            state["manifest"] = {"id": mf.id, "version": mf.version, "sha256": _sha(_canonical(man))}

        for rel, f in sorted(remote.items()):
            cls = sync_class(rel)
            if cls is None:
                continue
            fid = rel.split("/")[1] if rel.startswith("flights/") else None
            if fid is not None and (fid in removed_fids or not (ws_dir / "flights" / fid).is_dir()):
                continue
            seen = state["files"].get(rel)
            if seen and seen.get("version") == f.version and rel not in take:
                continue
            data = b.download(f.id)
            dsha = _sha(_project(rel, data))
            lbytes = doc_bytes(ws_dir, rel)
            lsha = _sha(lbytes) if lbytes is not None else None
            if lsha == dsha:
                _record(state, rel, f, dsha)
                _clear_conflict(state, rel)
                continue
            local_changed = (lsha is not None) if seen is None else (lsha != seen.get("sha256"))
            if not local_changed or drive_wins or rel in take:
                write_doc(ws_dir, rel, data)
                _record(state, rel, f, dsha)
                _clear_conflict(state, rel)
                out["pulled"].append(rel)
            elif cls == "derived":
                # Recomputable: this machine's copy is pushed over Drive's.
                state["files"][rel] = {"id": f.id, "version": f.version, "sha256": (seen or {}).get("sha256")}
            else:
                _add_conflict(state, rel, f)

        for rel in sorted(state["files"]):
            if rel in remote:
                continue
            seen = state["files"].pop(rel)
            lbytes = doc_bytes(ws_dir, rel)
            if lbytes is not None and _sha(lbytes) == seen.get("sha256"):
                (ws_dir / rel).unlink()
                out["deleted_locally"].append(rel)
            _clear_conflict(state, rel)

        out["conflicts"] = [c["path"] for c in state["conflicts"]]
        state["last_pull_at"] = _now()
        state["last_error"] = None
        save_state(ws_dir, state)
        if registry_path is not None and (out["flights_added"] or out["flights_removed"]):
            ws._touch_registry_entry(registry_path, ws.load_manifest(ws_dir).id,
                                     flight_count=len(ws.list_flight_ids(ws_dir)))
        return out


# ── Push ─────────────────────────────────────────────────────────────────────

def _upload_logs(ws_dir: Path, b: DriveBackend, lay: Layout, sources: Callable) -> tuple[int, list[str]]:
    """Every log a flight references, into the pool once (by fingerprint).
    A log that can't be read right now (its folder offline) waits for the
    next push."""
    pool = _pool(b, lay)
    uploaded, pending = 0, []
    for fid in ws.list_flight_ids(ws_dir):
        src = ws.load_sources(ws_dir, fid)
        if src is None:
            continue
        for imp in src.imports:
            # A session of a multi-session file is stored as its whole file,
            # once, under the file's own fingerprint.
            key = imp.artifact_key
            if key in pool or imp.log_folder_path == DRIVE_FOLDER_NAME:
                continue
            data = run_now(ws.read_import_async(ws_dir, fid, imp, sources))
            if data is None or _source_key(data) != key:
                pending.append(imp.filename)
                continue
            pool[key] = b.create_file(
                f"{key}.csv", lay.logs_id, data,
                {APP_KIND: "log", APP_SOURCE_KEY: key, APP_FILENAME: split_session_name(imp.filename)[0]})
            uploaded += 1
    return uploaded, pending


def _push(ws_dir: Path, b: DriveBackend, sources: Callable = DISK, registry_path: Optional[Path] = None) -> dict:
    with workspace_lock(ws_dir):
        state = load_state(ws_dir)
        lay = layout(b)
        folder = state["folder_id"]
        out = {"pushed": [], "deleted_in_drive": [], "conflicts": [], "logs_uploaded": 0, "logs_pending": [],
               "manifest_conflict": False}
        remote = _remote_files(b, folder)
        if DRIVE_MANIFEST not in remote and state.get("manifest"):
            _unlink_locked(ws_dir, registry_path, "deleted_in_drive")
            out["drive_copy_deleted"] = True
            return out
        out["logs_uploaded"], out["logs_pending"] = _upload_logs(ws_dir, b, lay, sources)
        local = local_docs(ws_dir)
        conflicted = {c["path"] for c in state["conflicts"]}
        for rel, cls in local.items():
            if rel in conflicted:
                continue
            data = doc_bytes(ws_dir, rel)
            if data is None or not _whole(rel, data):
                continue
            sha = _sha(data)
            seen = state["files"].get(rel)
            if seen and seen.get("sha256") == sha:
                continue
            r = remote.get(rel)
            if r is not None:
                expected = (seen or {}).get("version")
                if cls == "artifact":
                    if expected is None:
                        # In Drive but never seen here (a pull hasn't run):
                        # the same content is no conflict.
                        if _sha(_project(rel, b.download(r.id))) == sha:
                            _record(state, rel, r, sha)
                            continue
                        _add_conflict(state, rel, r)
                        continue
                    try:
                        fresh = b.get(r.id)
                    except DriveNotFound:
                        fresh = None
                    if fresh is not None and fresh.version != expected:
                        _add_conflict(state, rel, fresh)
                        continue
                    r = fresh
                if r is not None:
                    new = b.update_file(r.id, data)
                else:
                    new = b.create_file(rel, folder, data, {APP_KIND: "document", APP_PATH: rel})
            else:
                new = b.create_file(rel, folder, data, {APP_KIND: "document", APP_PATH: rel})
            _record(state, rel, new, sha)
            out["pushed"].append(rel)

        for rel in sorted(state["files"]):
            if rel in local:
                continue
            seen = state["files"].pop(rel)
            r = remote.get(rel)
            if r is not None and r.version == seen.get("version"):
                b.trash(r.id)
                out["deleted_in_drive"].append(rel)
            # Changed in Drive since: kept there, and the next pull brings it back.

        man = build_manifest(ws_dir, registry_path)
        mbytes = _canonical(man)
        msha = _sha(mbytes)
        seen_m = state.get("manifest") or {}
        if seen_m.get("sha256") != msha:
            r = remote.get(DRIVE_MANIFEST)
            if r is not None and r.version != seen_m.get("version"):
                out["manifest_conflict"] = True      # another machine changed the flights: pull first
            else:
                if r is not None:
                    fresh = b.get(r.id)
                    if fresh.version != seen_m.get("version"):
                        out["manifest_conflict"] = True
                if not out["manifest_conflict"]:
                    new = b.update_file(r.id, mbytes) if r is not None else b.create_file(
                        DRIVE_MANIFEST, folder, mbytes, {APP_KIND: "manifest", APP_PATH: DRIVE_MANIFEST})
                    state["manifest"] = {"id": new.id, "version": new.version, "sha256": msha}
                    state["flights_seen"] = sorted(f["flight_id"] for f in man["flights"])
                    out["pushed"].append(DRIVE_MANIFEST)
        if not out["manifest_conflict"]:
            state["keys"] = sorted(_manifest_keys(man))

        out["conflicts"] = [c["path"] for c in state["conflicts"]]
        state["last_push_at"] = _now()
        state["last_error"] = None
        save_state(ws_dir, state)
        return out


def pending_changes(ws_dir: Path) -> list[str]:
    """Documents changed here since the last sync (what a push would send)."""
    state = load_state(ws_dir)
    out = []
    for rel in local_docs(ws_dir):
        data = doc_bytes(ws_dir, rel)
        seen = state["files"].get(rel)
        if data is not None and (seen is None or seen.get("sha256") != _sha(data)):
            out.append(rel)
    out += [rel for rel in state["files"] if not (ws_dir / rel).exists()]
    return sorted(out)


# ── Sync, link, unlink, discover ─────────────────────────────────────────────

def sync(ws_dir: Path, b: DriveBackend, sources: Callable = DISK, registry_path: Optional[Path] = None,
         take_drive: Iterable[str] = ()) -> dict:
    """Pull, then push; if another machine changed the flights in between,
    pull and push once more."""
    pulled = pull(ws_dir, b, registry_path, take_drive=take_drive)
    if pulled.get("drive_copy_deleted"):
        return {"pull": pulled, "push": None, "conflicts": [], "drive_copy_deleted": True}
    pushed = push(ws_dir, b, sources, registry_path)
    if pushed["manifest_conflict"]:
        again = pull(ws_dir, b, registry_path)
        for k in ("pulled", "flights_added", "flights_updated", "flights_removed", "deleted_locally"):
            pulled[k] = sorted(set(pulled[k]) | set(again[k]))
        pushed = push(ws_dir, b, sources, registry_path)
    return {"pull": pulled, "push": pushed, "conflicts": pushed["conflicts"]}


def record_error(ws_dir: Path, e: Exception, during: str) -> None:
    with workspace_lock(ws_dir):
        state = load_state(ws_dir)
        state["last_error"] = {"during": during, "kind": type(e).__name__, "message": str(e), "at": _now()}
        save_state(ws_dir, state)


def _set_registry_link(registry_path: Path, workspace_id: str, link: Optional[dict]) -> None:
    ws._touch_registry_entry(registry_path, workspace_id, drive_sync=link)


def link(ws_dir: Path, b: DriveBackend, registry_path: Path, sources: Callable = DISK) -> dict:
    """Turn sync on for one workspace (§4): its Drive folder (made if it
    isn't there), then a first sync."""
    with workspace_lock(ws_dir):
        m = ws.load_manifest(ws_dir)
        lay = layout(b, create=True)
        folder = find_folder(b, lay.workspaces_id, m.id, True, {APP_KIND: "workspace", APP_WORKSPACE_ID: m.id})
        state = load_state(ws_dir)
        if state.get("folder_id") != folder.id:
            state = {**_empty_state(), "keys": state.get("keys") or []}
        state.update(linked=True, folder_id=folder.id, linked_at=state.get("linked_at") or _now(), unlinked=None)
        save_state(ws_dir, state)
        _set_registry_link(registry_path, m.id, {"folder_id": folder.id, "linked_at": state["linked_at"]})
    return sync(ws_dir, b, sources, registry_path)


UNLINK_REASONS = ("pilot", "access_revoked", "deleted_in_drive", "deleted_from_here")


def _unlink_locked(ws_dir: Path, registry_path: Optional[Path], reason: str) -> None:
    state = load_state(ws_dir)
    state["linked"] = False
    state["unlinked"] = {"reason": reason, "at": _now()}
    save_state(ws_dir, state)
    if registry_path is not None:
        _set_registry_link(registry_path, ws.load_manifest(ws_dir).id, None)


def unlink(ws_dir: Path, registry_path: Path, reason: str = "pilot") -> dict:
    """Turn sync off (Spec 17 Q2, v0.3): nothing more is pulled or pushed;
    the Drive copy is never deleted by this. The record of what was synced
    stays, so logs already reached through Drive can still be read, and
    turning sync back on resumes from it. `reason`: the pilot, Google
    refusing the sign-in (Q3), or the Drive copy deleted."""
    assert reason in UNLINK_REASONS, reason
    with workspace_lock(ws_dir):
        _unlink_locked(ws_dir, registry_path, reason)
    return {"linked": False, "drive_copy": "left in place", "reason": reason}


class DriveDeleteRefused(DriveError):
    """Deleting the Drive copy would leave this computer's flights without logs."""


def _workspace_folder(b: DriveBackend, ws_dir: Path):
    state = load_state(ws_dir)
    lay = layout(b, create=False)
    if lay is None:
        return None, None
    wid = ws.load_manifest(ws_dir).id
    for f in b.list_children(lay.workspaces_id, folders_only=True):
        if f.id == state.get("folder_id") or f.name == wid:
            return lay, f
    return lay, None


def delete_from_drive(ws_dir: Path, b: DriveBackend, registry_path: Path, confirm: bool = False) -> dict:
    """Spec 17 Q2 (v0.3): *Delete from Google Drive* — the workspace's Drive
    folder and every pool log no other synced workspace references go to
    Drive's trash. Without `confirm`, says what would go and changes
    nothing. This computer's copy is untouched and stops syncing; another
    computer syncing the workspace stops at its next sync, keeping its own.
    Refused where this computer reads the workspace's logs from Drive."""
    with workspace_lock(ws_dir):
        m = ws.load_manifest(ws_dir)
        if any(str(getattr(lf, "folder_id", None) or "").startswith(DRIVE_FOLDER_PREFIX) for lf in m.log_folders):
            raise DriveDeleteRefused(
                "This computer reads this workspace's logs from Google Drive, so deleting the Drive copy would "
                "leave its flights without logs. Delete it from a computer that has the logs in a folder.")
        lay, folder = _workspace_folder(b, ws_dir)
        if folder is None:
            return {"deleted": False, "in_drive": False, "documents": 0, "logs_to_trash": 0, "logs_kept_shared": 0}
        remote = _remote_files(b, folder.id)
        mine: set[str] = set(load_state(ws_dir).get("keys") or [])
        mf = remote.get(DRIVE_MANIFEST)
        if mf is not None:
            mine |= _manifest_keys(json.loads(b.download(mf.id)))
        others: set[str] = set()
        for f in b.list_children(lay.workspaces_id, folders_only=True):
            if f.id == folder.id:
                continue
            omf = _remote_files(b, f.id).get(DRIVE_MANIFEST)
            if omf is not None:
                others |= _manifest_keys(json.loads(b.download(omf.id)))
        pool = _pool(b, lay)
        trash_logs = sorted(k for k in mine - others if k in pool)
        plan = {"in_drive": True, "documents": len(remote), "logs_to_trash": len(trash_logs),
                "logs_kept_shared": len((mine & others) & set(pool))}
        if not confirm:
            return {"deleted": False, **plan}
        b.trash(folder.id)
        for k in trash_logs:
            b.trash(pool[k].id)
        state = load_state(ws_dir)
        state.update(linked=False, unlinked={"reason": "deleted_from_here", "at": _now()}, folder_id=None,
                     files={}, manifest=None, conflicts=[], flights_seen=[])
        save_state(ws_dir, state)
        _set_registry_link(registry_path, m.id, None)
        return {"deleted": True, **plan}


def discover(b: DriveBackend, registry_path: Path, workspaces_root: Path) -> list[dict]:
    """Every synced workspace in this Drive (§10). One not known here gets
    a registry entry and its documents — no log is fetched."""
    lay = layout(b, create=False)
    if lay is None:
        return []
    known = {e.id: e for e in ws.load_registry(registry_path).workspaces}
    out = []
    for folder in b.list_children(lay.workspaces_id, folders_only=True):
        remote = _remote_files(b, folder.id)
        mf = remote.get(DRIVE_MANIFEST)
        if mf is None:
            continue              # a workspace whose first push hasn't finished
        try:
            man = json.loads(b.download(mf.id))
            info = man["workspace"]
            wid = info["id"]
        except (DriveError, ValueError, KeyError):
            continue
        row = {"workspace_id": wid, "name": info.get("name"), "engine_model": info.get("engine_model"),
               "flight_count": len(man.get("flights", [])), "folder_id": folder.id}
        if wid in known:
            linked = (load_state(workspaces_root / wid).get("folder_id") == folder.id
                      and is_linked(workspaces_root / wid))
            out.append({**row, "status": "linked" if linked else "known"})
            continue
        try:
            ws.check_engine_model(info.get("engine_model", ""), info.get("name", ""))
        except Exception as e:  # noqa: BLE001 — an engine this install doesn't have
            out.append({**row, "status": "unsupported", "reason": str(e)})
            continue
        _adopt(b, registry_path, workspaces_root, folder.id, man)
        out.append({**row, "status": "added"})
    return out


def _adopt(b: DriveBackend, registry_path: Path, workspaces_root: Path, folder_id: str, man: dict) -> None:
    info = man["workspace"]
    wid = info["id"]
    registry = ws.load_registry(registry_path)
    names = {e.name for e in registry.workspaces}
    name = info.get("name") or wid
    if name in names:
        name = f"{name} (Google Drive)"
    now = _now()
    ws_dir = workspaces_root / wid
    for d in ("flights", "fleet", "rules"):
        (ws_dir / d).mkdir(parents=True, exist_ok=True)
    ws.save_manifest(ws_dir, ws.WorkspaceManifest(
        id=wid, name=name, engine_model=info["engine_model"], primary_tail_number=info.get("primary_tail_number"),
        log_folders=[ws.LogFolder(path=DRIVE_FOLDER_NAME, folder_id=drive_folder_id(wid))],
        created_at=now, updated_at=now))
    registry.workspaces.append(ws.WorkspaceRegistryEntry(
        id=wid, name=name, engine_model=info["engine_model"], primary_tail_number=info.get("primary_tail_number"),
        created_at=now, last_opened_at="", log_folder_count=1, flight_count=0,
        drive_sync={"folder_id": folder_id, "linked_at": now}))
    ws.save_registry(registry_path, registry)
    from .. import aircraft as _aircraft
    root = registry_path.parent
    if info.get("aircraft_id"):
        # §15.1: the same aircraft, Drive's record (the manifest's fields if
        # an older push left none) — adopted before `ensure`, which would
        # otherwise invent one for the new workspace.
        from . import aircraft_sync as _as
        ac = _as.adopt(root, info["aircraft_id"], b, man.get("aircraft"), info["engine_model"])
        _aircraft.ensure(root)
    else:
        _aircraft.ensure(root)
        ac = _aircraft.for_new_workspace(root, info["engine_model"], None, man.get("aircraft") or None)
    _aircraft.assign(root, wid, ac["id"])
    save_state(ws_dir, {**_empty_state(), "linked": True, "folder_id": folder_id, "linked_at": now})
    pull(ws_dir, b, registry_path, drive_wins=True)
    if not (ws_dir / "settings.json").exists():
        ws.save_workspace_settings(ws_dir, ws.WorkspaceSettings(active_engine_profile=info["engine_model"]))
    if not (ws_dir / "fleet" / "selection.json").exists():
        ws.save_selection(ws_dir, ws.FleetSelection())


def status(ws_dir: Path) -> dict:
    state = load_state(ws_dir)
    linked = bool(state.get("linked"))
    return {"linked": linked, "folder_id": state.get("folder_id"), "linked_at": state.get("linked_at"),
            "last_pull_at": state.get("last_pull_at"), "last_push_at": state.get("last_push_at"),
            "last_error": state.get("last_error"), "conflicts": state.get("conflicts") or [],
            "unlinked": None if linked else state.get("unlinked"),
            "pending_changes": pending_changes(ws_dir) if linked else [],
            "logs_referenced": len(state.get("keys") or [])}
