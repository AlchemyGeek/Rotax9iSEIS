"""
The aircraft record in Drive (Spec 17 §15.1): `aircraft.json` and
`notes.md` of an aircraft, kept in `SlingologyEIS/aircraft/<aircraft id>/`
whenever at least one of its workspaces is synced. No switch of its own:
a synced workspace's pull and push carry its aircraft along.

`aircraft.json` travels without `documents_dirs` (this computer's paths)
and without `workspaces` (which of them are on this computer is this
computer's business — the registry's `aircraft_id` says it). Both files
are artifacts: an edit made on two computers is a conflict (§9).

State: `<data root>/aircraft/<id>/drive_sync.json`, local.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Iterable, Optional

from .. import aircraft as _ac
from . import docset as D
from .backend import DriveBackend
from .layout import APP_KIND, find_folder, layout

AIRCRAFT_FOLDER = "aircraft"
STATE_FILE = "drive_sync.json"
LOCAL_ONLY = ("documents_dirs", "workspaces")
TAKE_PREFIX = "aircraft/"           # how its paths appear beside a workspace's (conflicts, take_drive)

_ROOTS: dict[str, str] = {}
_LOCKS: dict[str, threading.RLock] = {}
_GUARD = threading.Lock()


def _lock(adir: Path) -> threading.RLock:
    with _GUARD:
        return _LOCKS.setdefault(str(adir.resolve()), threading.RLock())


def _canonical_record(doc: dict) -> bytes:
    out = {k: v for k, v in doc.items() if k not in LOCAL_ONLY}
    return (json.dumps(out, indent=2, sort_keys=True) + "\n").encode()


class AircraftDocs(D.DocSet):
    kind = "aircraft"

    def __init__(self, root: Path, aircraft_id: str):
        self.root, self.id = root, aircraft_id
        self.dir = root / _ac.DIRNAME / aircraft_id

    def files(self):
        return {rel: "artifact" for rel in (_ac.RECORD, _ac.NOTES) if (self.dir / rel).is_file()}

    def read(self, rel):
        try:
            data = (self.dir / rel).read_bytes()
        except FileNotFoundError:
            return None
        return self.project(rel, data)

    def project(self, rel, data):
        if rel != _ac.RECORD:
            return data
        try:
            return _canonical_record(json.loads(data))
        except ValueError:
            return data

    def write(self, rel, data):
        if rel == _ac.RECORD:
            incoming = json.loads(data)
            try:
                local = json.loads((self.dir / rel).read_text())
            except (OSError, ValueError):
                local = {}
            for k in LOCAL_ONLY:
                incoming[k] = local.get(k, [])
            incoming["id"] = self.id
            data = (json.dumps(incoming, indent=2) + "\n").encode()
        D.atomic_write(self.dir / rel, data)

    def delete(self, rel):
        # The record itself is never deleted from Drive's side; notes may be.
        if rel != _ac.RECORD:
            (self.dir / rel).unlink(missing_ok=True)

    def deletable(self, rel):
        return rel != _ac.RECORD


def state_path(root: Path, aircraft_id: str) -> Path:
    return root / _ac.DIRNAME / aircraft_id / STATE_FILE


def _aircraft_root(b: DriveBackend) -> str:
    key = str(getattr(b, "folder", None) or type(b).__name__)
    if key not in _ROOTS:
        lay = layout(b, create=True)
        _ROOTS[key] = find_folder(b, lay.app_id, AIRCRAFT_FOLDER, True, {APP_KIND: "aircraft_root"}).id
    return _ROOTS[key]


def forget_roots() -> None:
    _ROOTS.clear()


def _folder(b: DriveBackend, aircraft_id: str, create: bool):
    return find_folder(b, _aircraft_root(b), aircraft_id, create, {APP_KIND: "aircraft", "eis_aircraft_id": aircraft_id})


def _prepare(root: Path, aircraft_id: str, b: DriveBackend) -> tuple[AircraftDocs, dict]:
    ds = AircraftDocs(root, aircraft_id)
    state = D.load_state(state_path(root, aircraft_id))
    folder = _folder(b, aircraft_id, True)
    if state.get("folder_id") != folder.id:
        # First sync, or the Drive folder was deleted and made anew: nothing
        # in Drive was seen here, so nothing local is taken as deleted there.
        state = {**D.empty_state(), "folder_id": folder.id}
    return ds, state


def sync(root: Path, aircraft_id: str, b: DriveBackend, take_drive: Iterable[str] = (),
         drive_wins: bool = False, push: bool = True) -> dict:
    """Pull, then (unless `push` is False) push one aircraft's record."""
    adir = root / _ac.DIRNAME / aircraft_id
    with _lock(adir):
        ds, state = _prepare(root, aircraft_id, b)
        remote = D.remote_files(b, state["folder_id"])
        got = {"pull": D.pull(ds, b, state, remote, take_drive=take_drive, drive_wins=drive_wins), "push": None}
        if push:
            got["push"] = D.push(ds, b, state)
        got["conflicts"] = [c["path"] for c in state["conflicts"]]
        if adir.is_dir():
            D.save_state(state_path(root, aircraft_id), state)
        return got


def adopt(root: Path, aircraft_id: str, b: DriveBackend, fallback: Optional[dict], engine_model: str) -> dict:
    """A new computer meets this aircraft through one of its workspaces
    (§10): the same id, Drive's record (or the manifest's fields, from an
    older push), local paths empty."""
    try:
        return _ac.load(root, aircraft_id)
    except Exception:  # noqa: BLE001 — not here yet
        pass
    (root / _ac.DIRNAME / aircraft_id).mkdir(parents=True, exist_ok=True)
    folder = _folder(b, aircraft_id, False)
    if folder is not None and _ac.RECORD in D.remote_files(b, folder.id):
        sync(root, aircraft_id, b, drive_wins=True, push=False)
    if not (root / _ac.DIRNAME / aircraft_id / _ac.RECORD).is_file():
        fb = dict(fallback or {})
        doc = _ac._blank(aircraft_id, fb.pop("name", None) or _ac.engine_label(engine_model), engine_model)
        doc.update({k: v for k, v in fb.items() if k in _ac.KEYS})
        _ac._write(root, doc)
    return _ac.load(root, aircraft_id)


def status(root: Path, aircraft_id: str) -> dict:
    ds = AircraftDocs(root, aircraft_id)
    state = D.load_state(state_path(root, aircraft_id))
    return {"aircraft_id": aircraft_id, "synced": state.get("folder_id") is not None,
            "last_pull_at": state.get("last_pull_at"), "last_push_at": state.get("last_push_at"),
            "conflicts": [{**c, "path": TAKE_PREFIX + c["path"]} for c in state.get("conflicts") or []],
            "pending_changes": [TAKE_PREFIX + p for p in D.pending(ds, state)] if state.get("folder_id") else []}
