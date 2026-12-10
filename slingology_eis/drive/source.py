"""
The Drive-backed `LogSource` (Spec 04 v1.2, Spec 17 §5, §10).

A workspace whose logs come from the pilot's Drive has one log folder in
its manifest, `{"path": "Google Drive", "folder_id": "drive:<workspace id>"}`.
The factory the transport installs (`DriveAwareSources`, wrapping the disk
factory) serves that folder from the shared pool `logs/<fingerprint>.csv`;
every other folder goes to the wrapped factory unchanged.

- **Listing** is one Drive call: the pool's files, restricted to the
  fingerprints the workspace's Drive manifest references (the pool is
  shared by every synced workspace). A pool file carries its original
  filename in `appProperties`, so an entry is `<fingerprint>/<filename>` —
  the name the scan, the exclusions and the filename dates see is the
  log's own, exactly as on disk.
- **Reading** is lazy and one log at a time, like every source: a log is
  downloaded the first time its bytes are needed, checked against its
  fingerprint (a mismatch is refused, §9), and kept in
  `<data root>/cache/drive_logs/` — never fetched again, never evicted
  (§10). A kept log is read offline.
- **Unreachable** Drive (offline, signed out) lists as None — the
  folder-unreachable case every source already has: nothing under it is
  marked missing.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from ..loader import source_key as _source_key
from ..log_sources import LogEntry, LogSource, LogUnavailable
from .backend import DriveBackend, DriveError

DRIVE_FOLDER_PREFIX = "drive:"
DRIVE_FOLDER_NAME = "Google Drive"
POOL_FOLDER_ID = "drive:pool"          # the whole pool, unrestricted (parity runs, development)
APP_KIND = "eis_kind"
APP_SOURCE_KEY = "eis_source_key"
APP_FILENAME = "eis_filename"


def drive_folder_id(workspace_id: str) -> str:
    return f"{DRIVE_FOLDER_PREFIX}{workspace_id}"


def is_drive_folder(folder) -> bool:
    fid = getattr(folder, "folder_id", None)
    return bool(fid) and fid.startswith(DRIVE_FOLDER_PREFIX)


def parse_rfc3339(s: str) -> float:
    if not s:
        return 0.0
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def pool_entry(f) -> Optional[LogEntry]:
    """A pool file as a listing entry, or None for anything that isn't a log."""
    props = f.app_properties or {}
    sk, name = props.get(APP_SOURCE_KEY), props.get(APP_FILENAME)
    if not sk or not name or f.is_folder:
        return None
    return LogEntry(relative_path=f"{sk}/{name}", size=f.size, last_modified=parse_rfc3339(f.modified_time))


def cache_path(cache_dir: Path, skey: str) -> Path:
    return cache_dir / f"{skey}.csv"


class DriveLogSource(LogSource):
    """The pool, or the part of it one workspace references (`keys`).
    `costly_reads`: a read is a download, so a scan trusts the listing for
    logs it already knows (workspace.scan_workspace_async)."""
    costly_reads = True

    def __init__(self, backend: Callable[[], DriveBackend], pool_id: Callable[[DriveBackend], str],
                 cache_dir: Path, keys: Optional[set[str]] = None):
        self._backend = backend
        self._pool_id = pool_id
        self.cache_dir = Path(cache_dir)
        self.keys = keys
        self._ids: dict[str, str] = {}      # source_key -> pool file id, from the last listing

    def list(self) -> Optional[list[LogEntry]]:
        try:
            b = self._backend()
            files = b.list_children(self._pool_id(b))
        except DriveError:
            return None
        out = []
        for f in files:
            e = pool_entry(f)
            if e is None:
                continue
            sk = f.app_properties[APP_SOURCE_KEY]
            if self.keys is not None and sk not in self.keys:
                continue
            self._ids[sk] = f.id
            out.append(e)
        # In the order the same logs would list from one flat folder on disk
        # (by name): the scan takes logs in listing order, and that order
        # decides, e.g., which export path of a flight it meets first.
        return sorted(out, key=lambda e: (e.name, e.relative_path))

    def read(self, relative_path: str) -> bytes:
        sk = relative_path.split("/", 1)[0]
        if self.keys is not None and sk not in self.keys:
            raise LogUnavailable(f"{relative_path} isn't one of this workspace's logs")
        cached = cache_path(self.cache_dir, sk)
        if cached.is_file():
            return cached.read_bytes()
        try:
            b = self._backend()
            file_id = self._ids.get(sk)
            if file_id is None:
                hits = b.list_children(self._pool_id(b), name=f"{sk}.csv")
                if not hits:
                    raise LogUnavailable(f"{relative_path} isn't in Google Drive yet")
                file_id = hits[0].id
            data = b.download(file_id)
        except DriveError as e:
            raise LogUnavailable(f"{relative_path}: {e}") from e
        if _source_key(data) != sk:
            raise LogUnavailable(f"{relative_path}: the copy in Google Drive doesn't match its fingerprint")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = cached.with_name(f".{cached.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, cached)
        return data


class DriveAwareSources:
    """The transport's factory with Drive folders added (Spec 04 v1.2): a
    `drive:` folder is served from the pool, anything else by `inner`.
    `keys_for(workspace_id)` names the fingerprints a workspace references
    (None: the whole pool)."""

    def __init__(self, inner, backend: Callable[[], DriveBackend], pool_id: Callable[[DriveBackend], str],
                 cache_dir: Callable[[], Path], keys_for: Callable[[str], Optional[set[str]]]):
        self.inner = inner
        self._backend = backend
        self._pool_id = pool_id
        self._cache_dir = cache_dir
        self._keys_for = keys_for

    @property
    def add_folder_by_path(self) -> bool:
        return bool(getattr(self.inner, "add_folder_by_path", False))

    @property
    def choose_folder(self) -> bool:
        return bool(getattr(self.inner, "choose_folder", False))

    def __call__(self, folder) -> LogSource:
        if not is_drive_folder(folder):
            return self.inner(folder)
        fid = folder.folder_id
        keys = None if fid == POOL_FOLDER_ID else self._keys_for(fid[len(DRIVE_FOLDER_PREFIX):])
        return DriveLogSource(self._backend, self._pool_id, self._cache_dir(), keys)
