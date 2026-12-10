"""
The aircraft's documents in Drive (Spec 17 §15.2–§15.3), under the
aircraft's own switch (`documents_sync` in its record, which travels).

    SlingologyEIS/aircraft/<aircraft id>/documents/
        <folder name>/<path>        a document, from some computer's own folder
        .index/<hash>.json          its extracted pages (Spec 16 D11's index)

Each computer uploads the documents in the folders *it* chose
(`documents_dirs`), named by the folder's name and the path inside it —
the names `documents_list` gives there. Another computer keeps Drive's
documents in an EIS-owned folder per name, `<data root>/aircraft/<id>/
documents/<folder name>/`, which lists beside its own folders; the pages
come at once, a file's bytes when it's first opened.

EIS never writes into, or deletes from, a folder the pilot chose: a
change in Drive to a document that lives in one here is a conflict, and
the pilot's file stays. A copy EIS fetched (a mirror) never goes up; one
deleted here is fetched again when opened.

State: `<data root>/aircraft/<id>/drive_documents.json`, local.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Callable, Iterable, Optional

from .. import aircraft as _ac
from ..investigations import documents as DOC
from . import docset as D
from .backend import DriveBackend, DriveError
from .layout import APP_KIND, find_folder

STATE_FILE = "drive_documents.json"
DOCS_FOLDER = "documents"
INDEX = ".index/"
TAKE_PREFIX = "documents/"

_LOCKS: dict[str, threading.RLock] = {}
_GUARD = threading.Lock()


def _lock(key: str) -> threading.RLock:
    with _GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def owned_root(root: Path, aircraft_id: str) -> Path:
    return root / _ac.DIRNAME / aircraft_id / DOCS_FOLDER


def state_path(root: Path, aircraft_id: str) -> Path:
    return root / _ac.DIRNAME / aircraft_id / STATE_FILE


def enabled(root: Path, aircraft_id: str) -> bool:
    try:
        return bool(_ac.load(root, aircraft_id).get("documents_sync"))
    except Exception:  # noqa: BLE001
        return False


def set_enabled(root: Path, aircraft_id: str, on: bool) -> dict:
    doc = _ac.load(root, aircraft_id)
    if on:
        doc["documents_sync"] = True
    else:
        doc.pop("documents_sync", None)
    doc["updated"] = D.now()
    return _ac._write(root, doc)


def _own_dirs(root: Path, aircraft_id: str) -> list[str]:
    """The folders the pilot chose on this computer (not EIS's own)."""
    owned = str(owned_root(root, aircraft_id))
    return [d for d in (_ac.load(root, aircraft_id).get("documents_dirs") or []) if not d.startswith(owned)]


class AircraftDocuments(D.DocSet):
    kind = "aircraft_document"

    def __init__(self, root: Path, aircraft_id: str):
        self.root, self.id = root, aircraft_id
        self.owned = owned_root(root, aircraft_id)
        self.index = DOC._Index(DOC.cache_root(root))
        self._own: Optional[dict[str, Path]] = None

    def own(self) -> dict[str, Path]:
        """rel → file, for the documents in the pilot's own folders here."""
        if self._own is None:
            dirs = _own_dirs(self.root, self.id)
            self._own = {}
            for d, label in zip(dirs, DOC._labels(dirs)):
                files, _ = DOC._walk([d])
                for f in files:
                    self._own[f"{label}/{f['name']}"] = f["path"]
        return self._own

    def mirrored(self) -> dict[str, Path]:
        out = {}
        if self.owned.is_dir():
            for p in sorted(self.owned.rglob("*")):
                rel = p.relative_to(self.owned)
                if p.is_file() and not any(x.startswith(".") for x in rel.parts) and \
                        DOC.SUFFIXES.get(p.suffix.lower()):
                    out[rel.as_posix()] = p
        return out

    def _pages_rel(self, path: Path, kind: str) -> Optional[str]:
        try:
            DOC.pages_of(self.index, {"path": path, "kind": kind})
        except DOC.DocumentError:
            return None                   # can't be read here (no pypdf, say): it travels without pages
        return f"{INDEX}{self.index.hash_of(path)}.json"

    def files(self):
        out = {}
        for rel, p in self.own().items():
            out[rel] = "artifact"
            pr = self._pages_rel(p, DOC.SUFFIXES[p.suffix.lower()])
            if pr:
                out[pr] = "derived"
        for rel in self.mirrored():
            out.setdefault(rel, "artifact")
        for h in self._cached_index_hashes():
            out.setdefault(f"{INDEX}{h}.json", "derived")
        self.index.save()
        return out

    def _cached_index_hashes(self) -> list[str]:
        st = D.load_state(state_path(self.root, self.id))
        return [rel[len(INDEX):-5] for rel in st["files"] if rel.startswith(INDEX)
                if (DOC.cache_root(self.root) / rel[len(INDEX):-5] / "pages.json").is_file()]

    def _path(self, rel: str) -> Path:
        if rel.startswith(INDEX):
            return DOC.cache_root(self.root) / rel[len(INDEX):-5] / "pages.json"
        own = self.own().get(rel)
        return own if own is not None else self.owned / rel

    def read(self, rel):
        try:
            return self._path(rel).read_bytes()
        except (FileNotFoundError, IsADirectoryError):
            return None

    def write(self, rel, data):
        D.atomic_write(self._path(rel), data)

    def delete(self, rel):
        self._path(rel).unlink(missing_ok=True)

    def writable(self, rel):
        return rel not in self.own()

    def deletable(self, rel):
        return rel not in self.own()

    def pushable(self, rel):
        if rel.startswith(INDEX):
            h = rel[len(INDEX):-5]
            return any(self.index.hash_of(p) == h for p in self.own().values())
        return rel in self.own()


def _folder(b: DriveBackend, aircraft_id: str):
    from . import aircraft_sync as _as
    parent = _as._folder(b, aircraft_id, True)
    return find_folder(b, parent.id, DOCS_FOLDER, True, {APP_KIND: "aircraft_documents"})


def sync(root: Path, aircraft_id: str, b: DriveBackend, take_drive: Iterable[str] = (), push: bool = True) -> dict:
    """Pull (pages eagerly, documents lazily), then push this computer's own."""
    with _lock(str(root / aircraft_id)):
        ds = AircraftDocuments(root, aircraft_id)
        state = D.load_state(state_path(root, aircraft_id))
        folder = _folder(b, aircraft_id)
        if state.get("folder_id") != folder.id:
            state = {**D.empty_state(), "folder_id": folder.id}
        remote = D.remote_files(b, folder.id)
        got = {"pull": D.pull(ds, b, state, remote, take_drive=take_drive,
                              fetch=lambda rel: rel.startswith(INDEX)), "push": None}
        if push:
            got["push"] = D.push(ds, b, state)
        got["conflicts"] = [c["path"] for c in state["conflicts"]]
        D.save_state(state_path(root, aircraft_id), state)
        return got


def remote_listing(root: Path, aircraft_id: str, fetch_with: Callable[[], DriveBackend]) -> tuple[list[str], dict]:
    """For the documents operations (§15.2): the EIS-owned folders to list
    beside the pilot's, and the documents in Drive not fetched yet, each
    with a `fetch` that brings it here."""
    if not enabled(root, aircraft_id):
        # Off: what was fetched stays readable; nothing more comes.
        owned = owned_root(root, aircraft_id)
        return ([str(p) for p in sorted(owned.iterdir()) if p.is_dir() and not p.name.startswith(".")]
                if owned.is_dir() else []), {}
    state = D.load_state(state_path(root, aircraft_id))
    owned = owned_root(root, aircraft_id)
    own_labels = set(DOC._labels(_own_dirs(root, aircraft_id)))
    dirs: list[str] = []
    remote: dict = {}
    for rel, s in sorted(state["files"].items()):
        if rel.startswith(INDEX) or "/" not in rel:
            continue
        label, inner = rel.split("/", 1)
        if label in own_labels:
            continue                      # this computer's own folder
        d = owned / label
        if str(d) not in dirs:
            d.mkdir(parents=True, exist_ok=True)
            dirs.append(str(d))
        if s.get("lazy") and not (d / inner).is_file() and s.get("remote_sha256"):
            remote.setdefault(str(d), []).append({
                "rel": inner, "size": s.get("size"), "hash": s["remote_sha256"][:32],
                "fetch": (lambda r=rel: fetch(root, aircraft_id, r, fetch_with()))})
    return dirs, remote


def fetch(root: Path, aircraft_id: str, rel: str, b: DriveBackend) -> Path:
    """Bring one document here (first read, §15.2), checked against its
    hash, and record it as a mirror."""
    with _lock(str(root / aircraft_id)):
        state = D.load_state(state_path(root, aircraft_id))
        s = state["files"].get(rel)
        if s is None:
            raise DriveError(f"{rel} isn't in Google Drive")
        data = b.download(s["id"])
        digest = D.sha(data)
        if s.get("remote_sha256") and digest != s["remote_sha256"]:
            raise DriveError(f"{rel}: Drive's copy doesn't match its recorded hash; not kept")
        p = owned_root(root, aircraft_id) / rel
        D.atomic_write(p, data)
        state["files"][rel] = {"id": s["id"], "version": s["version"], "sha256": digest, "mirror": True}
        D.save_state(state_path(root, aircraft_id), state)
        return p


def preview(root: Path, aircraft_id: str) -> dict:
    """What turning the switch on would upload from this computer (Q5)."""
    ds = AircraftDocuments(root, aircraft_id)
    own = ds.own()
    return {"documents": len(own), "bytes": sum(p.stat().st_size for p in own.values()),
            "folders": _own_dirs(root, aircraft_id)}


def status(root: Path, aircraft_id: str) -> dict:
    state = D.load_state(state_path(root, aircraft_id))
    on = enabled(root, aircraft_id)
    docs = {r: s for r, s in state["files"].items() if not r.startswith(INDEX)}
    return {"enabled": on, "in_drive": len(docs), "fetched": sum(1 for s in docs.values() if not s.get("lazy")),
            "last_pull_at": state.get("last_pull_at"), "last_push_at": state.get("last_push_at"),
            "conflicts": [{**c, "path": TAKE_PREFIX + c["path"]} for c in state.get("conflicts") or []],
            "pending_changes": [TAKE_PREFIX + p for p in D.pending(AircraftDocuments(root, aircraft_id), state)]
            if on and state.get("folder_id") else []}


def delete_from_drive(root: Path, aircraft_id: str, b: DriveBackend, confirm: bool = False) -> dict:
    """§15.2: the aircraft's documents in Drive to Drive's trash, the switch
    off. Without `confirm`, only what would go. Nothing local is deleted."""
    from . import aircraft_sync as _as
    parent = _as._folder(b, aircraft_id, False)
    hits = b.list_children(parent.id, name=DOCS_FOLDER, folders_only=True) if parent is not None else []
    if not hits:
        return {"deleted": False, "in_drive": False, "documents": 0}
    folder = min(hits, key=lambda f: f.id)
    n = sum(1 for rel in D.remote_files(b, folder.id) if not rel.startswith(INDEX))
    if not confirm:
        return {"deleted": False, "in_drive": True, "documents": n}
    b.trash(folder.id)
    set_enabled(root, aircraft_id, False)
    D.save_state(state_path(root, aircraft_id), D.empty_state())
    return {"deleted": True, "in_drive": True, "documents": n}
