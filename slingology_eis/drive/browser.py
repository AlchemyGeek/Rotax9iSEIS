"""
Spec 17 Session D — Drive from the browser's Web Worker (Pyodide).

The page signs in with Google Identity Services' token client (the Web
client of the same Cloud project, scope drive.file, §16.8) and hands the
access token to the worker (`drive_browser_token`). Python here keeps it
and speaks the same Drive v3 REST API as the local server, through the
worker's synchronous XMLHttpRequest instead of urllib — so sync.py and
everything above it run unchanged.

The token lives about an hour and the worker can't ask the page for a new
one mid-request; a refused or expired token is DriveNotAuthorized (sign in
again), never DriveAccessRevoked (which would turn sync off everywhere).
"""
from __future__ import annotations

import time
from typing import Optional

from .backend import DriveNotAuthorized, DriveUnavailable, GoogleDriveBackend

_MARGIN_S = 60

_state: dict = {"configured": False, "token": None, "expires_at": 0.0, "account": None}


def configure(configured: bool) -> None:
    """Whether this site has a Web client (the page knows; runtime config)."""
    _state["configured"] = bool(configured)


def set_token(access_token: str, expires_in: float, account: Optional[str] = None) -> None:
    _state.update(configured=True, token=access_token, expires_at=time.time() + float(expires_in),
                  account=account or _state.get("account"))


def forget() -> bool:
    had = _state.get("token") is not None
    _state.update(token=None, expires_at=0.0, account=None)
    return had


def current_token() -> Optional[str]:
    if _state.get("token") and time.time() < _state["expires_at"] - _MARGIN_S:
        return _state["token"]
    return None


def status() -> dict:
    tok = current_token()
    out = {"backend": "browser", "configured": bool(_state["configured"]), "signed_in": tok is not None,
           "account": _state.get("account") if tok else None, "token_file": None}
    if _state.get("token") and tok is None:
        out["expired"] = True
    return out


def _need_token() -> str:
    tok = current_token()
    if tok is None:
        raise DriveNotAuthorized("Google Drive sign-in has expired in this browser; "
                                 "sign in again in Settings → App.")
    return tok


def _refuse() -> str:
    forget()
    raise DriveNotAuthorized("Google Drive didn't accept this browser's sign-in; sign in again in Settings → App.")


class BrowserDriveBackend(GoogleDriveBackend):
    """Drive v3 from the worker. Synchronous XMLHttpRequest is allowed in a
    Web Worker (not in a page), with binary bodies both ways."""

    def __init__(self):
        super().__init__(token=_need_token, refresh=_refuse)

    def _send(self, method: str, url: str, body: Optional[bytes], headers: dict) -> tuple:
        from js import Uint8Array, XMLHttpRequest  # type: ignore[import-not-found]
        xhr = XMLHttpRequest.new()
        xhr.open(method, url, False)
        xhr.responseType = "arraybuffer"
        for k, v in headers.items():
            xhr.setRequestHeader(k, v)
        try:
            if body is None:
                xhr.send()
            else:
                xhr.send(Uint8Array.new(memoryview(body)))
        except Exception as e:  # noqa: BLE001 — a network error is a JS exception here
            raise DriveUnavailable(f"Google Drive can't be reached: {e}") from e
        if xhr.status == 0:
            raise DriveUnavailable("Google Drive can't be reached (no answer).")
        data = bytes(Uint8Array.new(xhr.response).to_py()) if xhr.response is not None else b""
        return int(xhr.status), data, parse_headers(str(xhr.getAllResponseHeaders() or ""))


class _Headers(dict):
    def get(self, key, default=None):  # case-insensitive, as HTTP headers are
        return super().get(str(key).lower(), default)


def parse_headers(raw: str) -> _Headers:
    out = _Headers()
    for line in raw.split("\r\n"):
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out
