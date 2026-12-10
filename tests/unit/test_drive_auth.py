"""
Drive sync, Part 1 (Spec 17 §6–§7, Q1): the OAuth client is looked up
explicitly and never invented; the one token file every local process on a
machine shares is private, replaced atomically and refreshed once; the
consent flow's loopback redirect.
"""
import json
import stat
import threading
import urllib.request

import pytest

from slingology_eis import data_location
from slingology_eis.drive import oauth
from slingology_eis.drive.backend import DriveNotAuthorized


# ── The OAuth client and the token file (Spec 17 §6–§7, Q1) ─────────────────

def test_no_client_is_reported_not_invented(tmp_path, monkeypatch):
    for var in (oauth.ENV_CLIENT_ID, oauth.ENV_CLIENT_SECRET, oauth.ENV_CLIENT_FILE):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(oauth, "_PACKAGED_CLIENT", tmp_path / "absent.json")
    with pytest.raises(oauth.DriveNotConfigured, match="isn't set up"):
        oauth.load_client_config()
    assert oauth.status()["configured"] is False and oauth.status()["signed_in"] is False


def test_client_lookup_order(tmp_path, monkeypatch):
    monkeypatch.setattr(oauth, "_PACKAGED_CLIENT", tmp_path / "absent.json")
    for var in (oauth.ENV_CLIENT_ID, oauth.ENV_CLIENT_SECRET, oauth.ENV_CLIENT_FILE):
        monkeypatch.delenv(var, raising=False)
    (data_location.config_dir() / oauth.CLIENT_FILE).write_text(
        json.dumps({"installed": {"client_id": "from-config.apps", "client_secret": "s1"}}))
    assert oauth.load_client_config().client_id == "from-config.apps"
    named = tmp_path / "named.json"
    named.write_text(json.dumps({"client_id": "from-named.apps", "client_secret": "s2"}))
    monkeypatch.setenv(oauth.ENV_CLIENT_FILE, str(named))
    assert oauth.load_client_config().client_id == "from-named.apps"
    monkeypatch.setenv(oauth.ENV_CLIENT_ID, "from-env.apps")
    assert oauth.load_client_config().client_id == "from-env.apps"


def test_the_token_file_is_private_atomic_and_beside_location_json(tmp_path):
    store = oauth.TokenStore()
    assert store.path == data_location.config_dir() / "google_drive_token.json"
    assert store.path.parent == data_location.location_file().parent
    store.save({"refresh_token": "r", "access_token": "a0", "client_id": "c"})
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600

    # A second process reading while the first rewrites never sees half a file.
    stop, bad = threading.Event(), []

    def reader():
        while not stop.is_set():
            try:
                json.loads(store.path.read_text())
            except ValueError as e:
                bad.append(e)

    t = threading.Thread(target=reader)
    t.start()
    for i in range(300):
        store.save({"refresh_token": "r", "access_token": f"a{i}" * 200, "client_id": "c"})
    stop.set()
    t.join()
    assert bad == []
    assert not [p for p in store.path.parent.iterdir() if p.name.endswith(".tmp")]


def test_refresh_happens_once_and_a_second_process_reuses_it():
    client = oauth.ClientConfig("cid.apps", "secret", "test")
    store = oauth.TokenStore()
    store.save({"refresh_token": "r", "access_token": "old", "expires_at": 0, "client_id": "cid.apps"})
    posts = []

    def post(url, fields):
        posts.append(fields)
        return {"access_token": f"new{len(posts)}", "expires_in": 3600}

    assert oauth.access_token(store, client, post=post) == "new1"
    # "The other process" reads the same file: no second refresh.
    assert oauth.access_token(oauth.TokenStore(store.path), client, post=post) == "new1"
    assert len(posts) == 1 and posts[0]["grant_type"] == "refresh_token"
    assert store.load()["refresh_token"] == "r"            # kept when Google doesn't send a new one
    # A token for another client isn't used.
    with pytest.raises(DriveNotAuthorized):
        oauth.access_token(store, oauth.ClientConfig("other.apps", "", "t"), post=post)


def test_consent_flow_catches_the_loopback_redirect():
    client = oauth.ClientConfig("cid.apps", "secret", "test")
    store = oauth.TokenStore()
    exchanged = {}

    def browser(url):
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(url).query)
        assert q["scope"] == [oauth.SCOPE] and q["code_challenge_method"] == ["S256"]
        redirect = q["redirect_uri"][0]
        assert redirect.startswith("http://127.0.0.1:")
        threading.Thread(target=lambda: urllib.request.urlopen(
            f"{redirect}/?code=the-code&state={q['state'][0]}", timeout=5).read(), daemon=True).start()

    def post(url, fields):
        exchanged.update(fields)
        return {"access_token": "at", "refresh_token": "rt", "expires_in": 3600}

    st = oauth.authorize(open_browser=browser, timeout_s=10, store=store, client=client, post=post)
    assert exchanged["code"] == "the-code" and exchanged["grant_type"] == "authorization_code"
    assert exchanged["code_verifier"]
    assert store.load()["refresh_token"] == "rt" and st["token_file"] == str(store.path)


def test_tls_context_has_ca_certificates():
    # The python.org macOS build has no CA certificates until its "Install
    # Certificates" step; Google's endpoints are then verified with certifi's.
    from slingology_eis.drive.backend import ssl_context
    assert ssl_context().cert_store_stats().get("x509_ca", 0) > 0


def test_google_refusing_the_refresh_token_is_revocation():
    import io
    import urllib.error
    from slingology_eis.drive.backend import DriveAccessRevoked

    def refused(req, timeout=None, context=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {},
                                     io.BytesIO(b'{"error": "invalid_grant", "error_description": "Token has been '
                                                b'expired or revoked."}'))
    client = oauth.ClientConfig("cid.apps", "secret", "test")
    store = oauth.TokenStore()
    store.save({"refresh_token": "r", "access_token": "old", "expires_at": 0, "client_id": "cid.apps"})
    import unittest.mock
    with unittest.mock.patch("urllib.request.urlopen", refused):
        with pytest.raises(DriveAccessRevoked):
            oauth.access_token(store, client)
