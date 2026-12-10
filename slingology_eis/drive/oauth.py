"""
Google sign-in for Drive sync (Spec 17 §6–§7): the installed-app OAuth
flow, `drive.file` scope, and the one token file every local process on
this machine shares.

**The OAuth client.** One project-wide client, registered by the
maintainer (§6). Nothing here is a placeholder that looks live: until a
client is supplied, sync reports that it isn't configured. Looked up, first
match wins:

1. `SLINGOLOGY_EIS_GOOGLE_CLIENT_ID` (and `SLINGOLOGY_EIS_GOOGLE_CLIENT_SECRET`);
2. `SLINGOLOGY_EIS_GOOGLE_CLIENT_FILE` — a client JSON as Google Cloud
   Console downloads it (`{"installed": {...}}`) or `{"client_id", "client_secret"}`;
3. `google_oauth_client.json` in the per-user configuration folder;
4. `oauth_client.json` shipped in this package (the maintainer's client,
   once registered).

For an installed app the "secret" is not secret (Google's own guidance);
it ships with the code like the id.

**The token file (Q1).** `google_drive_token.json` in the per-user
configuration folder — the folder that already holds `location.json`
(data_location.config_dir): per machine and per user, outside the data
root (which may move, or sit in a synced folder), and the same folder the
Claude Desktop extension's bundled engine resolves. JSON, mode 0600,
replaced atomically (write a temporary file beside it, then rename), so a
second process reading it never sees half a file. A refresh is done under
an advisory lock on `google_drive_token.json.lock`, and re-reads the file
first: if another process refreshed meanwhile, its token is used.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import http.server
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from .. import data_location
from .backend import DriveAccessRevoked, DriveError, DriveNotAuthorized, DriveUnavailable, ssl_context

SCOPE = "https://www.googleapis.com/auth/drive.file"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
TOKEN_FILE = "google_drive_token.json"
CLIENT_FILE = "google_oauth_client.json"
ENV_CLIENT_ID = "SLINGOLOGY_EIS_GOOGLE_CLIENT_ID"
ENV_CLIENT_SECRET = "SLINGOLOGY_EIS_GOOGLE_CLIENT_SECRET"
ENV_CLIENT_FILE = "SLINGOLOGY_EIS_GOOGLE_CLIENT_FILE"
_PACKAGED_CLIENT = Path(__file__).with_name("oauth_client.json")
TOKEN_FORMAT_VERSION = 1
_EXPIRY_MARGIN_S = 120


class DriveNotConfigured(DriveError):
    """No OAuth client is available to this install (§6: the maintainer's
    one-time task)."""


# ── The client ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ClientConfig:
    client_id: str
    client_secret: str
    source: str


def _client_from_json(raw: dict, source: str) -> Optional[ClientConfig]:
    body = raw.get("installed") or raw.get("web") or raw
    cid = body.get("client_id")
    if not cid:
        return None
    return ClientConfig(client_id=cid, client_secret=body.get("client_secret", ""), source=source)


def load_client_config() -> ClientConfig:
    cid = os.environ.get(ENV_CLIENT_ID)
    if cid:
        return ClientConfig(cid, os.environ.get(ENV_CLIENT_SECRET, ""), f"${ENV_CLIENT_ID}")
    candidates = []
    if os.environ.get(ENV_CLIENT_FILE):
        candidates.append(Path(os.environ[ENV_CLIENT_FILE]).expanduser())
    candidates += [data_location.config_dir() / CLIENT_FILE, _PACKAGED_CLIENT]
    for p in candidates:
        if p.is_file():
            try:
                got = _client_from_json(json.loads(p.read_text()), str(p))
            except (OSError, ValueError) as e:
                raise DriveNotConfigured(f"The Google OAuth client file {p} can't be read: {e}") from e
            if got is None:
                raise DriveNotConfigured(f"The Google OAuth client file {p} has no client_id.")
            return got
    raise DriveNotConfigured(
        "Google Drive sync isn't set up on this install: no OAuth client. Set "
        f"{ENV_CLIENT_ID} and {ENV_CLIENT_SECRET}, or put the client JSON at "
        f"{data_location.config_dir() / CLIENT_FILE} (or name it in {ENV_CLIENT_FILE}).")


def client_configured() -> bool:
    try:
        load_client_config()
        return True
    except DriveNotConfigured:
        return False


# ── The shared token file ────────────────────────────────────────────────────

def token_path() -> Path:
    return data_location.config_dir() / TOKEN_FILE


@contextlib.contextmanager
def _file_lock(path: Path):
    """An advisory lock across processes (POSIX flock; Windows msvcrt).
    Best effort: where neither exists, the atomic replace still keeps the
    file whole and the worst case is two refreshes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+")
    try:
        try:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        except ImportError:
            try:
                import msvcrt
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            except (ImportError, OSError):
                pass
        yield
    finally:
        fh.close()   # releases the lock


class TokenStore:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else token_path()

    def load(self) -> Optional[dict]:
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return None
        return raw if isinstance(raw, dict) and raw.get("refresh_token") else None

    def save(self, token: dict) -> None:
        """Atomic replace: a reader sees the old file or the new one."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(token, fh, indent=2)
        os.replace(tmp, self.path)

    def forget(self) -> bool:
        try:
            self.path.unlink()
            return True
        except FileNotFoundError:
            return False

    @contextlib.contextmanager
    def locked(self):
        with _file_lock(self.path.with_name(self.path.name + ".lock")):
            yield


def _post_form(url: str, fields: dict) -> dict:
    body = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=ssl_context()) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read()[:500].decode("utf-8", "replace")
        if e.code in (400, 401) and "invalid_grant" in detail:
            raise DriveAccessRevoked("Google no longer accepts this computer's sign-in (access removed, or "
                                     "the sign-in expired). Sync has been turned off here; sign in again "
                                     "with `slingology-eis drive-auth` and turn it on per workspace.") from e
        raise DriveError(f"Google's token endpoint answered {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise DriveUnavailable(f"Google can't be reached: {e}") from e


def _token_record(got: dict, client: ClientConfig, previous: Optional[dict], written_by: str) -> dict:
    now = time.time()
    return {
        "version": TOKEN_FORMAT_VERSION, "provider": "google", "scope": got.get("scope", SCOPE),
        "client_id": client.client_id,
        "access_token": got["access_token"], "token_type": got.get("token_type", "Bearer"),
        "expires_at": now + float(got.get("expires_in", 3600)),
        # Google returns a refresh token on consent, usually not on refresh.
        "refresh_token": got.get("refresh_token") or (previous or {}).get("refresh_token"),
        "obtained_at": (previous or {}).get("obtained_at") or datetime.now(timezone.utc).isoformat(),
        "refreshed_at": datetime.now(timezone.utc).isoformat(),
        "account": (previous or {}).get("account"),
        "written_by": written_by,
    }


def access_token(store: Optional[TokenStore] = None, client: Optional[ClientConfig] = None,
                 force_refresh: bool = False, written_by: str = "engine",
                 post: Callable[[str, dict], dict] = _post_form) -> str:
    """A current access token from the shared file, refreshed if needed."""
    store = store or TokenStore()
    client = client or load_client_config()
    tok = store.load()
    if tok is None or tok.get("client_id") != client.client_id:
        raise DriveNotAuthorized("This machine isn't signed in to Google Drive; run `slingology-eis drive-auth`.")
    if not force_refresh and tok.get("access_token") and float(tok.get("expires_at", 0)) - _EXPIRY_MARGIN_S > time.time():
        return tok["access_token"]
    with store.locked():
        latest = store.load() or tok
        # Another process may have refreshed while this one waited.
        if (not force_refresh or latest.get("access_token") != tok.get("access_token")) and \
                float(latest.get("expires_at", 0)) - _EXPIRY_MARGIN_S > time.time():
            return latest["access_token"]
        got = post(TOKEN_URL, {"client_id": client.client_id, "client_secret": client.client_secret,
                               "refresh_token": latest["refresh_token"], "grant_type": "refresh_token"})
        record = _token_record(got, client, latest, written_by)
        store.save(record)
        return record["access_token"]


def status(store: Optional[TokenStore] = None) -> dict:
    """What a status page needs, never the tokens themselves."""
    store = store or TokenStore()
    configured = client_configured()
    tok = store.load()
    cid = load_client_config().client_id if configured else None
    return {"configured": configured, "signed_in": bool(tok and (cid is None or tok.get("client_id") == cid)),
            "account": (tok or {}).get("account"), "token_file": str(store.path)}


# ── The consent flow (installed app, loopback redirect, PKCE) ───────────────

def _pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _catch_redirect(state: str, timeout_s: float) -> tuple[http.server.HTTPServer, dict, threading.Event]:
    got: dict = {}
    done = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "code" not in q and "error" not in q:
                self.send_response(404)
                self.end_headers()
                return
            if q.get("state", [""])[0] != state:
                got["error"] = "state_mismatch"
            else:
                got.update({k: v[0] for k, v in q.items()})
            ok = "code" in got
            body = (b"<html><body style='font-family:sans-serif'><h3>SlingologyEIS</h3><p>"
                    + (b"Signed in to Google Drive. You can close this tab." if ok
                       else b"Sign-in didn't complete. You can close this tab and try again.")
                    + b"</p></body></html>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done.set()

        def log_message(self, *a):  # quiet
            pass

    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    httpd.timeout = timeout_s
    return httpd, got, done


def authorize(open_browser: Optional[Callable[[str], object]] = None, timeout_s: float = 300,
              store: Optional[TokenStore] = None, client: Optional[ClientConfig] = None,
              post: Callable[[str, dict], dict] = _post_form, written_by: str = "cli",
              on_url: Optional[Callable[[str], None]] = None) -> dict:
    """Open Google's consent page in the system browser, catch the redirect
    on a brief loopback listener, exchange the code, write the token file.
    Returns `status()`."""
    import webbrowser
    client = client or load_client_config()
    store = store or TokenStore()
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(16)
    httpd, got, done = _catch_redirect(state, timeout_s)
    redirect = f"http://127.0.0.1:{httpd.server_port}"
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": client.client_id, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
        "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
        "access_type": "offline", "prompt": "consent"})
    thread = threading.Thread(target=lambda: [httpd.handle_request() for _ in range(5) if not done.is_set()],
                              daemon=True)
    thread.start()
    if on_url:
        on_url(url)
    (open_browser or webbrowser.open)(url)
    finished = done.wait(timeout_s)
    httpd.server_close()
    if not finished:
        raise DriveNotAuthorized("Sign-in timed out; nothing was saved.")
    if "code" not in got:
        raise DriveNotAuthorized(f"Sign-in didn't complete ({got.get('error', 'no code')}); nothing was saved.")
    token = post(TOKEN_URL, {"client_id": client.client_id, "client_secret": client.client_secret,
                             "code": got["code"], "code_verifier": verifier, "redirect_uri": redirect,
                             "grant_type": "authorization_code"})
    if not token.get("refresh_token"):
        raise DriveNotAuthorized("Google didn't return a refresh token; nothing was saved.")
    with store.locked():
        store.save(_token_record(token, client, None, written_by))
    return status(store)


def set_account(account: Optional[str], store: Optional[TokenStore] = None) -> None:
    """Record the signed-in address (read once from Drive after sign-in)."""
    store = store or TokenStore()
    with store.locked():
        tok = store.load()
        if tok is not None and account and tok.get("account") != account:
            tok["account"] = account
            store.save(tok)
