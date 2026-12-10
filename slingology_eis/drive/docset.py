"""
A folder of documents kept in step with one Drive folder (Spec 17 §9,
§14.5, §15): the rules a workspace's documents follow, for any set of
files — the aircraft record (§15.1) and the aircraft's documents (§15.2).

A `DocSet` says which local files take part and how they travel (an
optional projection out, a merge back in); this module does the rest with
the same bookkeeping as a workspace: per file its Drive id, the Drive
`version` last seen here and the content hash it had then. A change on
either side is a difference from that record.

- *artifact*: conflict-checked — a write whose Drive copy moved since is
  refused and listed; a pull never replaces a local change.
- *derived*: last-writer-wins, never a conflict.
"""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

from .backend import DriveBackend, DriveNotFound

APP_KIND = "eis_kind"
APP_PATH = "eis_path"
APP_SHA = "eis_sha256"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(p: Path, data: bytes) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, p)


class DocSet:
    """The files of one local folder that sync with one Drive folder.

    `files()` -> {rel: "artifact" | "derived"}; `read(rel)` -> the bytes
    that travel (None if gone); `write(rel, data)` stores Drive's bytes
    locally; `delete(rel)`; `project(rel, data)` turns Drive's bytes into
    what `read` would give, for comparing. `kind` is the Drive
    appProperties kind of its files."""

    kind = "document"

    def files(self) -> dict[str, str]:
        raise NotImplementedError

    def read(self, rel: str) -> Optional[bytes]:
        raise NotImplementedError

    def write(self, rel: str, data: bytes) -> None:
        raise NotImplementedError

    def delete(self, rel: str) -> None:
        raise NotImplementedError

    def project(self, rel: str, data: bytes) -> bytes:
        return data

    def deletable(self, rel: str) -> bool:
        """Whether a deletion in Drive may delete the local file."""
        return True

    def writable(self, rel: str) -> bool:
        """Whether Drive's bytes may be written here (never into a folder
        EIS only reads, §15.2): if not, a change in Drive is a conflict."""
        return True

    def pushable(self, rel: str) -> bool:
        """Whether this computer's copy goes up (a mirror of Drive doesn't)."""
        return True

    def whole(self, rel: str, data: bytes) -> bool:
        """JSON read mid-write doesn't parse; it waits for the next push."""
        if not rel.endswith(".json"):
            return True
        try:
            json.loads(data)
            return True
        except ValueError:
            return False


def empty_state() -> dict:
    return {"version": 1, "folder_id": None, "files": {}, "conflicts": [],
            "last_pull_at": None, "last_push_at": None, "last_error": None}


def load_state(path: Path) -> dict:
    try:
        return {**empty_state(), **json.loads(path.read_text())}
    except (OSError, ValueError):
        return empty_state()


def save_state(path: Path, state: dict) -> None:
    atomic_write(path, (json.dumps(state, indent=2, sort_keys=True) + "\n").encode())


def remote_files(b: DriveBackend, folder_id: str) -> dict:
    out = {}
    for f in b.list_children(folder_id):
        rel = (f.app_properties or {}).get(APP_PATH) or f.name
        if not f.is_folder:
            out[rel] = f
    return out


def _record(state: dict, rel: str, f, digest: Optional[str], mirror: bool = False) -> None:
    state["files"][rel] = {"id": f.id, "version": f.version, "sha256": digest}
    if mirror:
        state["files"][rel]["mirror"] = True


def _add_conflict(state: dict, rel: str, f) -> None:
    state["conflicts"] = [c for c in state["conflicts"] if c["path"] != rel]
    state["conflicts"].append({"path": rel, "drive_version": f.version, "drive_modified": f.modified_time,
                               "found_at": now()})


def _clear_conflict(state: dict, rel: str) -> None:
    state["conflicts"] = [c for c in state["conflicts"] if c["path"] != rel]


def pull(ds: DocSet, b: DriveBackend, state: dict, remote: Optional[dict] = None,
         take_drive: Iterable[str] = (), drive_wins: bool = False,
         fetch: Callable[[str], bool] = lambda rel: True) -> dict:
    """Bring Drive's changes in. `fetch(rel)` False leaves a file not yet
    here to be fetched later (lazy documents, §15.2); it is recorded with
    no content hash and not reported."""
    remote = remote_files(b, state["folder_id"]) if remote is None else remote
    take = set(take_drive)
    out = {"pulled": [], "deleted_locally": [], "conflicts": []}
    local = ds.files()
    for rel, f in sorted(remote.items()):
        seen = state["files"].get(rel)
        if seen and seen.get("version") == f.version and rel not in take:
            continue
        lbytes = ds.read(rel) if rel in local else None
        if lbytes is None and not fetch(rel):
            if seen is None or seen.get("version") != f.version:
                state["files"][rel] = {"id": f.id, "version": f.version, "sha256": None, "lazy": True,
                                       "remote_sha256": (f.app_properties or {}).get(APP_SHA), "size": f.size}
            continue
        data = b.download(f.id)
        dsha = sha(ds.project(rel, data))
        lsha = sha(lbytes) if lbytes is not None else None
        if lsha == dsha:
            _record(state, rel, f, dsha)
            _clear_conflict(state, rel)
            continue
        if seen is None:
            local_changed = lsha is not None
        elif seen.get("lazy"):
            local_changed = False
        else:
            local_changed = lsha != seen.get("sha256")
        cls = local.get(rel) or "artifact"
        if not ds.writable(rel):
            _add_conflict(state, rel, f)      # never written here; the pilot's own file stays
            continue
        if not local_changed or drive_wins or rel in take:
            ds.write(rel, data)
            _record(state, rel, f, dsha, mirror=not ds.pushable(rel))
            _clear_conflict(state, rel)
            out["pulled"].append(rel)
        elif cls == "derived":
            state["files"][rel] = {"id": f.id, "version": f.version, "sha256": (seen or {}).get("sha256")}
        else:
            _add_conflict(state, rel, f)
    for rel in sorted(state["files"]):
        if rel in remote:
            continue
        seen = state["files"].pop(rel)
        lbytes = ds.read(rel) if rel in local else None
        if lbytes is not None and sha(lbytes) == seen.get("sha256") and ds.deletable(rel):
            ds.delete(rel)
            out["deleted_locally"].append(rel)
        _clear_conflict(state, rel)
    out["conflicts"] = [c["path"] for c in state["conflicts"]]
    state["last_pull_at"] = now()
    state["last_error"] = None
    return out


def push(ds: DocSet, b: DriveBackend, state: dict, remote: Optional[dict] = None) -> dict:
    """Send this computer's changes, refusing any artifact write whose Drive
    copy moved since it was last seen here."""
    folder = state["folder_id"]
    remote = remote_files(b, folder) if remote is None else remote
    out = {"pushed": [], "deleted_in_drive": [], "conflicts": []}
    local = ds.files()
    conflicted = {c["path"] for c in state["conflicts"]}
    for rel, cls in local.items():
        if rel in conflicted or not ds.pushable(rel):
            continue
        data = ds.read(rel)
        if data is None or not ds.whole(rel, data):
            continue
        digest = sha(data)
        seen = state["files"].get(rel)
        if seen and seen.get("sha256") == digest:
            continue
        r = remote.get(rel)
        if r is not None and cls == "artifact":
            expected = (seen or {}).get("version")
            if expected is None:
                if sha(ds.project(rel, b.download(r.id))) == digest:
                    _record(state, rel, r, digest)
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
        props = {APP_KIND: ds.kind, APP_PATH: rel, APP_SHA: digest}
        new = b.update_file(r.id, data) if r is not None else b.create_file(rel, folder, data, props)
        _record(state, rel, new, digest)
        out["pushed"].append(rel)
    for rel in sorted(state["files"]):
        if rel in local:
            continue
        seen = state["files"][rel]
        if seen.get("lazy"):
            continue                      # in Drive, never fetched here: not a local deletion
        if seen.get("mirror"):
            # A copy fetched from Drive, gone here: fetched again when opened.
            state["files"][rel] = {**seen, "sha256": None, "lazy": True}
            continue
        state["files"].pop(rel)
        r = remote.get(rel)
        if r is not None and r.version == seen.get("version"):
            b.trash(r.id)
            out["deleted_in_drive"].append(rel)
    out["conflicts"] = [c["path"] for c in state["conflicts"]]
    state["last_push_at"] = now()
    state["last_error"] = None
    return out


def pending(ds: DocSet, state: dict) -> list[str]:
    out = []
    local = ds.files()
    for rel in local:
        data = ds.read(rel)
        if data is not None and (state["files"].get(rel) or {}).get("sha256") != sha(data):
            out.append(rel)
    out = [r for r in out if ds.pushable(r)]
    out += [rel for rel, s in state["files"].items()
            if rel not in local and not s.get("lazy") and not s.get("mirror")]
    return sorted(out)
