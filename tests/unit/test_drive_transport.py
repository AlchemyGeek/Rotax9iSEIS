"""
Spec 17 Session D — the Drive client's transport split: GoogleDriveBackend
maps every HTTP answer the same way whichever transport carried it
(urllib on the server, the worker's XMLHttpRequest in the browser), and
the browser's token holder never mistakes an expired hour for revoked access.
"""
from __future__ import annotations

import json

import pytest

from slingology_eis.drive import backend as B
from slingology_eis.drive import browser as br


class Fake(B.GoogleDriveBackend):
    def __init__(self, answers, refreshed=None):
        self.answers = list(answers)
        self.sent = []
        self.refreshed = refreshed if refreshed is not None else []
        super().__init__(token=lambda: "tok", refresh=lambda: self.refreshed.append(1))

    def _send(self, method, url, body, headers):
        self.sent.append((method, url, headers.get("Authorization")))
        return self.answers.pop(0)


def test_ok_json_and_raw():
    b = Fake([(200, json.dumps({"id": "f1", "name": "a", "mimeType": "x"}).encode(), {})])
    assert b.get("f1").name == "a"
    assert b.sent[0][2] == "Bearer tok"
    b = Fake([(200, b"bytes!", {})])
    assert b.download("f1") == b"bytes!"


@pytest.mark.parametrize("status,body,exc", [
    (404, b"gone", B.DriveNotFound),
    (500, b"oops", B.DriveUnavailable),
    (429, b"slow down", B.DriveUnavailable),
    (403, b'{"reason": "userRateLimitExceeded"}', B.DriveUnavailable),
    (403, b"forbidden", B.DriveError),
])
def test_errors_map_the_same_for_every_transport(status, body, exc):
    with pytest.raises(exc):
        Fake([(status, body, {})]).get("f1")


def test_a_401_refreshes_once_then_refuses():
    b = Fake([(401, b"expired", {}), (200, json.dumps({"id": "f1", "name": "a", "mimeType": "x"}).encode(), {})])
    assert b.get("f1").name == "a" and b.refreshed == [1]
    with pytest.raises(B.DriveNotAuthorized):
        Fake([(401, b"no", {}), (401, b"no", {})]).get("f1")


def test_resumable_upload_reads_the_location_header_in_any_case():
    meta = json.dumps({"id": "n", "name": "x.json", "mimeType": "application/json"}).encode()
    b = Fake([(200, b"", br.parse_headers("Location: https://upload/session\r\n")), (200, meta, {})])
    assert b.create_file("x.json", "p", b"{}").id == "n"
    assert b.sent[1][1] == "https://upload/session"


def test_browser_headers_are_case_insensitive():
    h = br.parse_headers("Content-Type: application/json\r\nlocation: https://u/1\r\n")
    assert h.get("Location") == "https://u/1" and h.get("content-type") == "application/json"


def test_browser_token_expires_to_sign_in_again_not_revoked():
    br.forget()
    assert br.status()["signed_in"] is False
    br.set_token("t", 3600, "pilot@example.invalid")
    assert br.status() == {"backend": "browser", "configured": True, "signed_in": True,
                           "account": "pilot@example.invalid", "token_file": None}
    br.set_token("t", 30)                         # inside the safety margin: as good as expired
    st = br.status()
    assert st["signed_in"] is False and st["expired"] is True
    with pytest.raises(B.DriveNotAuthorized) as e:
        br._need_token()
    assert not isinstance(e.value, B.DriveAccessRevoked)
    with pytest.raises(B.DriveNotAuthorized) as e:
        br._refuse()
    assert not isinstance(e.value, B.DriveAccessRevoked) and br.status()["signed_in"] is False
