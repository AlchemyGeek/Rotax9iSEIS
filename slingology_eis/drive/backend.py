"""
The few Drive operations sync needs (Spec 17 §5, §9), behind one interface.

- `GoogleDriveBackend` speaks the Drive v3 REST API over urllib, with the
  access token from `oauth.TokenStore`. Under the `drive.file` scope it sees
  only files this app created (or the pilot picked), which is all it needs.
- `FolderDriveBackend` keeps the same shape in a local folder: ids,
  parents, a `version` that moves on every change, `appProperties`. Tests
  point two "machines" at one such folder; a developer can point the CLI
  at one with `SLINGOLOGY_EIS_DRIVE_FIXTURE` to try sync without Google.

Files are addressed by id; a folder's children are listed in one call.
`version` is Drive's own monotonically increasing per-file counter — what
the optimistic-concurrency check compares (§9).
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

FOLDER_MIME = "application/vnd.google-apps.folder"


class DriveError(Exception):
    """Drive answered, but not with what was asked for."""


class DriveUnavailable(DriveError):
    """Drive can't be reached right now (offline, timeout, 5xx). Nothing
    was changed; the caller tries again later (§8 offline)."""


class DriveNotAuthorized(DriveError):
    """No usable token: never authorised on this machine, or Google no
    longer accepts it."""


class DriveAccessRevoked(DriveNotAuthorized):
    """Google refused the refresh token (`invalid_grant`): the pilot removed
    the app's access, or the grant expired. Spec 17 Q3 (v0.3): sync is
    turned off on this computer."""


class DriveNotFound(DriveError):
    """The file isn't there (deleted, or not visible under drive.file)."""


@dataclass
class DriveFile:
    id: str
    name: str
    mime_type: str = ""
    parents: list[str] = field(default_factory=list)
    version: int = 0
    modified_time: str = ""
    size: int = 0
    md5: str = ""
    app_properties: dict = field(default_factory=dict)

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER_MIME

    @classmethod
    def from_api(cls, d: dict) -> "DriveFile":
        return cls(id=d["id"], name=d.get("name", ""), mime_type=d.get("mimeType", ""),
                   parents=list(d.get("parents") or []), version=int(d.get("version") or 0),
                   modified_time=d.get("modifiedTime", ""), size=int(d.get("size") or 0),
                   md5=d.get("md5Checksum", ""), app_properties=dict(d.get("appProperties") or {}))

    def to_api(self) -> dict:
        d = {"id": self.id, "name": self.name, "mimeType": self.mime_type, "parents": self.parents,
             "version": str(self.version), "modifiedTime": self.modified_time}
        if not self.is_folder:
            d["size"], d["md5Checksum"] = str(self.size), self.md5
        if self.app_properties:
            d["appProperties"] = self.app_properties
        return d


class DriveBackend:
    """The interface. `root` is the id of the folder app folders are made in."""
    root = "root"

    def list_children(self, parent_id: str, name: Optional[str] = None,
                      folders_only: bool = False) -> list[DriveFile]:
        raise NotImplementedError

    def get(self, file_id: str) -> DriveFile:
        raise NotImplementedError

    def download(self, file_id: str) -> bytes:
        raise NotImplementedError

    def create_folder(self, name: str, parent_id: str, app_properties: Optional[dict] = None) -> DriveFile:
        raise NotImplementedError

    def create_file(self, name: str, parent_id: str, data: bytes,
                    app_properties: Optional[dict] = None) -> DriveFile:
        raise NotImplementedError

    def update_file(self, file_id: str, data: bytes) -> DriveFile:
        raise NotImplementedError

    def trash(self, file_id: str) -> None:
        raise NotImplementedError

    def account(self) -> Optional[str]:
        """The signed-in account's address, where the backend can tell."""
        return None


# ── The Drive REST API ───────────────────────────────────────────────────────

_API = "https://www.googleapis.com/drive/v3"
_UPLOAD = "https://www.googleapis.com/upload/drive/v3"
_FIELDS = "id,name,mimeType,parents,version,modifiedTime,size,md5Checksum,appProperties"
_TIMEOUT_S = 60


def _q_literal(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


_SSL_CONTEXT = None


def ssl_context():
    """The TLS context for Google's endpoints: the system's CA certificates,
    or — where Python has none (the python.org macOS build until its
    "Install Certificates" step) — certifi's bundle, if installed."""
    global _SSL_CONTEXT
    if _SSL_CONTEXT is None:
        import ssl   # here, not at import: Pyodide has no ssl, and loads this module (switching workspaces)
        ctx = ssl.create_default_context()
        if not ctx.cert_store_stats().get("x509_ca"):
            try:
                import certifi
                ctx = ssl.create_default_context(cafile=certifi.where())
            except ImportError:
                pass
        _SSL_CONTEXT = ctx
    return _SSL_CONTEXT


class GoogleDriveBackend(DriveBackend):
    """Drive v3 over urllib. `token` returns a current access token;
    `refresh` forces a new one (called once on a 401 before giving up)."""

    def __init__(self, token: Callable[[], str], refresh: Callable[[], str]):
        self._token = token
        self._refresh = refresh

    def _send(self, method: str, url: str, body: Optional[bytes], headers: dict) -> tuple:
        """One HTTP exchange: (status, body bytes, headers with .get). The
        transport is all that differs between hosts — urllib here, the
        worker's XMLHttpRequest in the browser (drive/browser.py)."""
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=_TIMEOUT_S, context=ssl_context()) as resp:
                return resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            raise DriveUnavailable(f"Google Drive can't be reached: {e}") from e

    def _request(self, method: str, url: str, body: Optional[bytes] = None, headers: Optional[dict] = None,
                 raw: bool = False, retry_auth: bool = True):
        hdrs = dict(headers or {})
        hdrs["Authorization"] = f"Bearer {self._token()}"
        status, payload, resp_headers = self._send(method, url, body, hdrs)
        if status < 400:
            if raw:
                return payload, resp_headers
            return json.loads(payload) if payload else {}
        detail = (payload or b"")[:500].decode("utf-8", "replace")
        if status == 401 and retry_auth:
            self._refresh()
            return self._request(method, url, body, headers, raw, retry_auth=False)
        if status == 401:
            raise DriveNotAuthorized(f"Google Drive refused the token: {detail}")
        if status == 404:
            raise DriveNotFound(detail)
        if status >= 500 or status == 429:
            raise DriveUnavailable(f"Google Drive answered {status}: {detail}")
        if status == 403 and ("rateLimit" in detail or "userRateLimit" in detail):
            raise DriveUnavailable(f"Google Drive rate limit: {detail}")
        raise DriveError(f"Google Drive answered {status}: {detail}")

    def list_children(self, parent_id, name=None, folders_only=False):
        q = [f"{_q_literal(parent_id)} in parents", "trashed = false"]
        if name is not None:
            q.append(f"name = {_q_literal(name)}")
        if folders_only:
            q.append(f"mimeType = {_q_literal(FOLDER_MIME)}")
        out, page = [], None
        while True:
            params = {"q": " and ".join(q), "fields": f"nextPageToken,files({_FIELDS})", "pageSize": "1000",
                      "spaces": "drive"}
            if page:
                params["pageToken"] = page
            got = self._request("GET", f"{_API}/files?{urllib.parse.urlencode(params)}")
            out.extend(DriveFile.from_api(f) for f in got.get("files", []))
            page = got.get("nextPageToken")
            if not page:
                return out

    def get(self, file_id):
        return DriveFile.from_api(self._request(
            "GET", f"{_API}/files/{urllib.parse.quote(file_id)}?fields={_FIELDS}"))

    def download(self, file_id):
        data, _ = self._request("GET", f"{_API}/files/{urllib.parse.quote(file_id)}?alt=media", raw=True)
        return data

    def create_folder(self, name, parent_id, app_properties=None):
        meta = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}
        if app_properties:
            meta["appProperties"] = app_properties
        return DriveFile.from_api(self._request(
            "POST", f"{_API}/files?fields={_FIELDS}", json.dumps(meta).encode(),
            {"Content-Type": "application/json; charset=UTF-8"}))

    def _resumable(self, method: str, url: str, meta: dict, data: bytes) -> DriveFile:
        # One code path for every size (logs reach 10 MB, past the 5 MB
        # multipart limit): start a session, then send the bytes.
        _, headers = self._request(method, url, json.dumps(meta).encode(), {
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "application/octet-stream",
            "X-Upload-Content-Length": str(len(data))}, raw=True)
        location = headers.get("Location") or headers.get("location")
        if not location:
            raise DriveError("Google Drive didn't start the upload")
        return DriveFile.from_api(self._request(
            "PUT", location, data, {"Content-Type": "application/octet-stream"}))

    def create_file(self, name, parent_id, data, app_properties=None):
        meta = {"name": name, "parents": [parent_id]}
        if app_properties:
            meta["appProperties"] = app_properties
        return self._resumable("POST", f"{_UPLOAD}/files?uploadType=resumable&fields={_FIELDS}", meta, data)

    def update_file(self, file_id, data):
        return self._resumable(
            "PATCH", f"{_UPLOAD}/files/{urllib.parse.quote(file_id)}?uploadType=resumable&fields={_FIELDS}", {}, data)

    def trash(self, file_id):
        self._request("PATCH", f"{_API}/files/{urllib.parse.quote(file_id)}?fields=id",
                      json.dumps({"trashed": True}).encode(), {"Content-Type": "application/json; charset=UTF-8"})

    def account(self):
        try:
            return (self._request("GET", f"{_API}/about?fields=user(emailAddress)").get("user") or {}).get(
                "emailAddress")
        except DriveError:
            return None


# ── A folder standing in for Drive (tests, development) ─────────────────────

_FIXTURE_LOCKS: dict[str, threading.RLock] = {}
_FIXTURE_LOCKS_GUARD = threading.Lock()


def _now_rfc3339() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class FolderDriveBackend(DriveBackend):
    """Drive's shape in a local folder: `index.json` (every file's metadata)
    and `blobs/<id>`. Several backends — several "machines" — may share one
    folder; a lock per folder keeps the index whole. `offline` makes every
    call fail as an unreachable Drive would; `calls` counts downloads, for
    the lazy-fetch tests."""

    def __init__(self, folder: Path, account: str = "pilot@example.invalid"):
        self.folder = Path(folder)
        (self.folder / "blobs").mkdir(parents=True, exist_ok=True)
        self._account = account
        self.offline = False
        self.revoked = False
        self.downloads: list[str] = []
        key = str(self.folder.resolve())
        with _FIXTURE_LOCKS_GUARD:
            self._lock = _FIXTURE_LOCKS.setdefault(key, threading.RLock())

    # index
    def _index_path(self) -> Path:
        return self.folder / "index.json"

    def _load(self) -> dict:
        p = self._index_path()
        return json.loads(p.read_text()) if p.is_file() else {}

    def _save(self, index: dict) -> None:
        tmp = self._index_path().with_suffix(f".{uuid.uuid4().hex}.tmp")
        tmp.write_text(json.dumps(index, indent=1, sort_keys=True))
        os.replace(tmp, self._index_path())

    def _check(self) -> None:
        if self.offline:
            raise DriveUnavailable("Google Drive can't be reached (fixture offline)")
        if getattr(self, "revoked", False):
            raise DriveAccessRevoked("Google no longer accepts this computer's sign-in (fixture revoked); sync is "
                                     "turned off here — sign in again with `slingology-eis drive-auth`.")

    @staticmethod
    def _in_trash(index: dict, d: dict) -> bool:
        # As in Drive, what's inside a trashed folder is in the trash too.
        seen = 0
        while d is not None and seen < 64:
            if d.get("trashed"):
                return True
            parents = d.get("parents") or []
            d = index.get(parents[0]) if parents else None
            seen += 1
        return False

    def _file(self, index: dict, file_id: str) -> DriveFile:
        d = index.get(file_id)
        if d is None or self._in_trash(index, d):
            raise DriveNotFound(file_id)
        return DriveFile.from_api(d)

    def list_children(self, parent_id, name=None, folders_only=False):
        self._check()
        with self._lock:
            index = self._load()
            out = [DriveFile.from_api(d) for d in index.values()
                   if parent_id in (d.get("parents") or []) and not self._in_trash(index, d)
                   and (name is None or d["name"] == name)
                   and (not folders_only or d.get("mimeType") == FOLDER_MIME)]
        return sorted(out, key=lambda f: (f.name, f.id))

    def get(self, file_id):
        self._check()
        with self._lock:
            return self._file(self._load(), file_id)

    def download(self, file_id):
        self._check()
        with self._lock:
            self._file(self._load(), file_id)
            self.downloads.append(file_id)
            return (self.folder / "blobs" / file_id).read_bytes()

    def _put(self, meta: dict, data: Optional[bytes]) -> DriveFile:
        with self._lock:
            index = self._load()
            old = index.get(meta["id"], {})
            meta = {**old, **meta, "version": str(int(old.get("version", 0)) + 1), "modifiedTime": _now_rfc3339()}
            if data is not None:
                (self.folder / "blobs" / meta["id"]).write_bytes(data)
                meta["size"], meta["md5Checksum"] = str(len(data)), hashlib.md5(data).hexdigest()
            index[meta["id"]] = meta
            self._save(index)
            return DriveFile.from_api(meta)

    def create_folder(self, name, parent_id, app_properties=None):
        self._check()
        return self._put({"id": uuid.uuid4().hex, "name": name, "mimeType": FOLDER_MIME, "parents": [parent_id],
                          "appProperties": dict(app_properties or {})}, None)

    def create_file(self, name, parent_id, data, app_properties=None):
        self._check()
        return self._put({"id": uuid.uuid4().hex, "name": name, "mimeType": "application/octet-stream",
                          "parents": [parent_id], "appProperties": dict(app_properties or {})}, bytes(data))

    def update_file(self, file_id, data):
        self._check()
        with self._lock:
            self._file(self._load(), file_id)
            return self._put({"id": file_id}, bytes(data))

    def trash(self, file_id):
        self._check()
        with self._lock:
            self._file(self._load(), file_id)
            self._put({"id": file_id, "trashed": True}, None)

    def account(self):
        return self._account
