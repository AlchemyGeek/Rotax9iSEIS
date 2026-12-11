"""
Which Drive this machine talks to.

- A test (or the host context) may install its own backend factory.
- `SLINGOLOGY_EIS_DRIVE_FIXTURE=<folder>` uses a folder that stands in for
  Drive (backend.FolderDriveBackend) — development without Google.
- Otherwise Google Drive, with the OAuth client and the shared token file
  (oauth.py). Not configured or not signed in raises the matching error;
  nothing prompts from here (sign-in is `slingology-eis drive-auth`).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable, Optional

from . import oauth
from .backend import DriveBackend, DriveNotAuthorized, FolderDriveBackend, GoogleDriveBackend

ENV_FIXTURE = "SLINGOLOGY_EIS_DRIVE_FIXTURE"

_factory: Optional[Callable[[], DriveBackend]] = None


def set_backend_factory(factory: Optional[Callable[[], DriveBackend]]) -> None:
    global _factory
    _factory = factory


def in_browser() -> bool:
    """The Pyodide worker: Drive through the page's token (drive/browser.py)."""
    return sys.platform in ("emscripten", "wasi")


def backend_kind() -> str:
    if _factory is not None:
        return "installed"
    if os.environ.get(ENV_FIXTURE):
        return "fixture"
    return "browser" if in_browser() else "google"


def get_backend(written_by: str = "engine") -> DriveBackend:
    if _factory is not None:
        return _factory()
    fixture = os.environ.get(ENV_FIXTURE)
    if fixture:
        return FolderDriveBackend(Path(fixture).expanduser())
    if in_browser():
        from . import browser
        browser.current_token() or browser._need_token()
        return browser.BrowserDriveBackend()
    client = oauth.load_client_config()
    store = oauth.TokenStore()
    tok = store.load()
    if tok is None or tok.get("client_id") != client.client_id:
        raise DriveNotAuthorized("This machine isn't signed in to Google Drive; run `slingology-eis drive-auth`.")
    return GoogleDriveBackend(
        token=lambda: oauth.access_token(store, client, written_by=written_by),
        refresh=lambda: oauth.access_token(store, client, force_refresh=True, written_by=written_by))


def auth_status() -> dict:
    kind = backend_kind()
    if kind == "browser":
        from . import browser
        return browser.status()
    if kind != "google":
        b = get_backend()
        return {"backend": kind, "configured": True, "signed_in": True, "account": b.account(),
                "token_file": None}
    return {"backend": kind, **oauth.status()}
