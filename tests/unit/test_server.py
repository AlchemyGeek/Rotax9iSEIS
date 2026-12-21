"""
Tests for the host's operations (Spec 04 v0.4 §9.1, §9.6), run two ways.

Every test using the `server` or `registry_server` fixture runs twice:

- **in_process** — straight against `host.reply()` / `dispatch()`, through
  `InProcess`, a minimal transport that supplies the host what a real one
  would (progress store, file delivery, uploads);
- **http** — against the real ThreadingHTTPServer on an OS-assigned
  ephemeral port (port=0) in a background thread, shut down cleanly via
  .shutdown() — never run_server()/serve_forever() in-process, which
  would block the suite forever.

Test bodies call `rpc(handle, op, params)` and never know which. Tests that
are about HTTP itself (status codes, routes) start their own server.
"""
import base64
from datetime import datetime, timedelta
import json
import threading
import urllib.request
import uuid
from pathlib import Path

import pytest

from slingology_eis import data_location
from slingology_eis import host
from slingology_eis import serialize
from slingology_eis import workspace as ws
from slingology_eis.cli import resolve_logs_dir
from slingology_eis.log_sources import DISK
from slingology_eis.server import _decode_content, build_server


class InProcess:
    """The in-process call path: the same envelopes, no HTTP. Base64 in a
    request body is decoded as the HTTP transport would, so test bodies are
    the same for both paths; replies go through the same JSON encoding."""

    def __init__(self, workspace_arg=None):
        self.downloads: dict = {}
        self.ctx = {"scan_progress": {"active": False}, "data_location_progress": {"active": False}}
        self.ctx.update(host.new_context(log_sources=DISK, host="server", logs_dir=resolve_logs_dir(None),
                                         workspace_arg=workspace_arg, emit_progress=self._emit,
                                         deliver_file=self._deliver))

    def _emit(self, stream, update):
        self.ctx[f"{stream}_progress"] = update

    def _deliver(self, path, filename):
        token = uuid.uuid4().hex
        self.downloads[token] = Path(path)
        return f"/download/{token}"

    def call(self, op, params, request_id):
        envelope = {"op": op, "request_id": request_id, "params": _decode_content(json.loads(json.dumps(params)))}
        return json.loads(serialize.dumps(host.reply(envelope, self.ctx)))

    def download(self, url_path):
        return self.downloads.pop(url_path.rsplit("/", 1)[-1]).read_bytes()

    def upload(self, data, filename):
        upload_id = uuid.uuid4().hex
        target = host.scratch_dir(self.ctx) / "uploads" / upload_id / filename
        target.parent.mkdir(parents=True)
        target.write_bytes(data)
        self.ctx["uploads"][upload_id] = {"path": target, "filename": target.name}
        return upload_id


_REPO = Path(__file__).resolve().parents[2]
_NODE_HOST = _REPO / "web" / "scripts" / "node-host.mjs"


def _node_available() -> bool:
    import shutil as _sh
    return bool(_sh.which("node")) and (_REPO / "web" / "node_modules" / "pyodide" / "pyodide.mjs").is_file()


class NodeHost:
    """The third call path (Spec 04 v0.7 §9.6 mode 3): the browser host's
    Python entry (slingology_eis.browser_host) under Pyodide in Node.js,
    with the engine wheel the browser loads and the test's folders mounted
    at the same paths. One process per test session; each test starts it
    afresh on its own data root. Bytes in a request go through the uploads
    registry, as in the browser — never base64."""

    def __init__(self, basetemp: Path):
        import subprocess
        import sys as _sys
        self.basetemp = basetemp
        wheel_dir = basetemp / "node-wheel"
        subprocess.run([_sys.executable, str(_REPO / "scripts" / "build_engine_wheel.py"), "--out", str(wheel_dir)],
                       check=True, capture_output=True)
        wheel = next(wheel_dir.glob("*.whl"))
        self.proc = subprocess.Popen(["node", str(_NODE_HOST), "--wheel", str(wheel), "--mount", str(basetemp)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self._read()   # ready

    def _send(self, msg: dict):
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        return self._read()

    def _read(self):
        reply = json.loads(self.proc.stdout.readline())
        if not reply["ok"]:
            raise RuntimeError(reply["error"])
        return reply["result"]

    def start(self, data_root: Path, workspace_arg=None):
        tmp = self.basetemp / "node-tmp"
        tmp.mkdir(exist_ok=True)
        self._send({"cmd": "start", "env": {"TMPDIR": str(tmp)},
                    "config": {"data_root": str(data_root), "workspace_arg": workspace_arg, "host": "server", "sources": "disk"}})
        return self

    def _bytes_to_upload(self, item: dict) -> dict:
        if not isinstance(item, dict) or "content_base64" not in item:
            return item
        item = dict(item)
        data = base64.b64decode(item.pop("content_base64"))
        upload_id = self.upload(data, item.get("filename") or "upload")
        return {**item, "upload_id": upload_id}

    def call(self, op, params, request_id):
        params = self._bytes_to_upload(json.loads(json.dumps(params)))
        if isinstance(params.get("files"), list):
            params["files"] = [self._bytes_to_upload(f) for f in params["files"]]
        return self._send({"cmd": "request", "envelope_json": json.dumps({"op": op, "request_id": request_id, "params": params})})

    def download(self, url_path):
        return Path(self._send({"cmd": "download", "token": url_path})).read_bytes()

    def upload(self, data, filename):
        upload_id = uuid.uuid4().hex
        target = self.basetemp / "node-uploads" / upload_id / Path(filename).name
        target.parent.mkdir(parents=True)
        target.write_bytes(data)
        self._send({"cmd": "upload", "upload_id": upload_id, "path": str(target), "filename": target.name})
        return upload_id

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=30)


@pytest.fixture(scope="session")
def _node_host(tmp_path_factory):
    if not _node_available():
        pytest.skip("Pyodide-in-Node needs `node` and web/node_modules/pyodide (cd web && npm ci)")
    host_ = NodeHost(tmp_path_factory.getbasetemp().resolve())
    yield host_
    host_.close()


CALL_PATHS = ["in_process", "http", "pyodide_node"]


def _serve(request, workspace_dir, data_root=None):
    """A handle for one test: an InProcess transport, a server's URL, or the
    Pyodide-in-Node host."""
    if request.param == "in_process":
        yield InProcess(workspace_dir)
        return
    if request.param == "pyodide_node":
        node = request.getfixturevalue("_node_host")
        root = Path(data_root) if data_root else Path(workspace_dir) / "node-home"
        yield node.start(root.resolve(), workspace_dir and str(Path(workspace_dir).resolve()))
        return
    httpd = build_server(logs_dir=None, workspace_dir=workspace_dir, port=0, quiet=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


@pytest.fixture(params=CALL_PATHS)
def server(request, tmp_path):
    yield from _serve(request, str(tmp_path))


@pytest.fixture
def isolated_packaged_home(tmp_path, monkeypatch):
    """
    Spec 02 v0.5 registry tests need resolve_registry_path()/
    resolve_workspaces_root() pointed at an isolated tmp dir — otherwise
    server startup touches this machine's real ~/SlingologyEIS or
    <repo>/data/registry.json, same isolation used in tests/cli/test_cli.py.
    """
    home = tmp_path / "SlingologyEIS"
    home.mkdir()
    monkeypatch.setattr(data_location, "_PACKAGED_HOME", home)
    return home


@pytest.fixture(params=CALL_PATHS)
def registry_server(request, isolated_packaged_home):
    """A host started with no --workspace and no workspaces ever created —
    the registry-aware startup path, not the legacy one the plain `server`
    fixture above exercises."""
    yield from _serve(request, None, data_root=isolated_packaged_home)


def rpc(handle, op, params, request_id="r-1"):
    """One operation, by whichever path the fixture chose."""
    if isinstance(handle, (InProcess, NodeHost)):
        return handle.call(op, params, request_id)
    body = json.dumps({"op": op, "request_id": request_id, "params": params}).encode()
    req = urllib.request.Request(f"{handle}/rpc", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


_META = (
    'aircraft_ident="N999XX", product="GDU 460", system_id="123456789", '
    'unit="1", airframe_hours="10.5", engine_hours="20.1", log_version="7"\n'
)
_HEADER = "Date (yyyy-mm-dd),Time (hh:mm:ss),RPM,Oil Temp (deg F)\n"
_ROWS = "".join(f"2026-01-01,12:{i//60:02d}:{i%60:02d},{2000+i},180\n" for i in range(120))
_SYNTHETIC_LOG = (_META + _HEADER + _ROWS).encode("utf-8")


# ── A synthetic log that actually flies (Spec 02 §5.11.2) ─────────────────
# A minimal high-RPM-from-row-0 CSV with no altitude data can never clear
# detect_phases()'s airborne-phase requirement, which import_files/
# ingest_log/scan_workspace's ground-session/short-flight/corrupt-log
# auto-exclusion is built on: RPM already above 3000 from row 0 means
# ENGINE_START -> WARMUP's gate (r>1500 and r<3000) never opens, and even
# with a proper ground ramp-up, TAKEOFF_ROLL -> CLIMB needs real climbing
# altitude/vertical-speed data, which these fixtures never had. This
# builds a real ground -> taxi -> takeoff roll -> climb -> cruise
# progression instead, so a fixture "flight" here is actually one.
_FLYING_PREAMBLE_LEN = 56  # rows before the flight reaches CLIMB


def _flying_rows(n_cruise: int = 700, field_elev_ft: float = 100.0) -> list[tuple[float, float, float, float]]:
    """(rpm, ias_kt, baro_alt_ft, vs_fpm) per row."""
    rows: list[tuple[float, float, float, float]] = []
    rows += [(0, 0, field_elev_ft, 0)] * 5                                     # PRE_START
    rows += [(2000, 5, field_elev_ft, 0)] * 10                                 # -> ENGINE_START -> WARMUP
    rows += [(2000, 10, field_elev_ft, 0)] * 10                                # -> TAXI
    rows += [(5000, 40, field_elev_ft, 0)]                                     # -> TAKEOFF_ROLL
    rows += [(5400, 60 + i, field_elev_ft + i * 30, 800) for i in range(30)]   # -> CLIMB
    alt = rows[-1][2]
    rows += [(5000, 110, alt + i * 2, 100) for i in range(n_cruise)]           # cruise tail
    assert len(rows) - n_cruise == _FLYING_PREAMBLE_LEN
    return rows


def _flying_log_bytes(date: str = "2026-01-01", extra_header: str = "",
                       row_extra_fn=None, n_cruise: int = 700, meta: str = _META, rpm_override=None) -> bytes:
    """
    Build G3X CSV bytes for a synthetic flight that clears the
    airborne-phase gate. extra_header is additional column header text
    (e.g. ",Oil Temp (deg F)") appended after "...Vertical Speed
    (ft/min)"; row_extra_fn(i), if given, returns the matching
    comma-prefixed extra column values for absolute row i (use
    _FLYING_PREAMBLE_LEN to know where the ground/taxi/takeoff-roll
    portion ends and CLIMB begins, for tests that care when in the
    flight something happens, e.g. a CAS alert mid-cruise).
    """
    # Fuel Flow is required once a flight genuinely reaches CRUISE:
    # loader.log_summary()'s cruise_fuel_flow_gph line indexes
    # cruise["fuel_flow_gph"] unconditionally on column presence (only
    # guarded on len(cruise) > 0) — every synthetic fixture in this file
    # used to get stuck before CRUISE, so that KeyError never surfaced
    # until now. Not a test-fixture concern to fix around further than
    # just supplying the column.
    header = ("Date (yyyy-mm-dd),Time (hh:mm:ss),RPM,Indicated Airspeed (kt),"
              "Baro Altitude (ft),Vertical Speed (ft/min),Fuel Flow (gal/hour)" + extra_header + "\n")
    lines = []
    for i, (rpm, ias, alt, vs) in enumerate(_flying_rows(n_cruise=n_cruise)):
        if rpm_override is not None and rpm_override(i) is not None:
            rpm = rpm_override(i)
        time = f"12:{i // 60:02d}:{i % 60:02d}"
        extra = row_extra_fn(i) if row_extra_fn else ""
        lines.append(f"{date},{time},{rpm},{ias},{alt},{vs},6.5{extra}\n")
    return (meta + header + "".join(lines)).encode("utf-8")


def test_list_engines(server):
    d = rpc(server, "list_engines", {})
    assert d["ok"]
    assert any(e["id"] == "916iS" for e in d["result"])


def test_get_engine_limits(server):
    """Spec 14 §5 Engine tab — the active (legacy-mode default) engine's
    profile metadata and full limit catalog, phase-aware suppression
    fields included for limits that declare them, plus the static
    stratification band edges."""
    d = rpc(server, "get_engine_limits", {})
    assert d["ok"], d
    result = d["result"]
    assert result["engine"]["source_status"] in ("VERIFIED", "PLACEHOLDER", "UNKNOWN")
    assert len(result["limits"]) > 10
    rpm_idle = next(lim for lim in result["limits"] if lim["id"] == "rpm_idle_min")
    assert rpm_idle["requires_reached_since_start"] is True
    assert result["band_edges"]["da_band"][0] == {"min": -2000, "max": 2000, "name": "low"}
    assert result["band_edges"]["oat_band"][0] == {"min": -40, "max": 5, "name": "cold"}


def test_get_channel_registry(server):
    d = rpc(server, "get_channel_registry", {})
    assert d["ok"], d
    result = d["result"]
    assert result["max_chart_slots"] == 6
    assert result["slot_groups"] == [{"id": "egt_cyl", "label": "Cylinder EGTs (1–4)", "members": ["egt1_f", "egt2_f", "egt3_f", "egt4_f"]}]
    ids = {c["id"] for c in result["channels"]}
    # 37 named channels (the 37th, indicated_alt_ft, Dynon's reconstructed
    # indication) + Spec 01 v0.23's raw general-purpose analogs 1–16.
    assert len(ids) == 56 and {f"gp_analog_{n}" for n in range(1, 17)} <= ids
    assert "rpm" in ids
    # Carried AXIS state is not chartable.
    assert not {"on_ground", "flight_time_h", "tach_time_h"} & ids
    # Non-chartable channels (map/GPS track, wrapping-angle channels, the
    # phase band, unit-variant twins) must never appear in this list.
    assert "lat" not in ids and "lon" not in ids and "phase" not in ids
    egt1 = next(c for c in result["channels"] if c["id"] == "egt1_f")
    assert egt1["slot_group"] == "egt_cyl"
    assert egt1["companions"] == ["egt_spread_f", "power_pct"]
    oil_temp_f = next(c for c in result["channels"] if c["id"] == "oil_temp_f")
    assert oil_temp_f["label"] == "Oil Temp"
    assert oil_temp_f["group"] == "engine"
    # Spec 07 v0.2 §13.1: every companions entry must itself be a
    # chartable id, and a channel must never list itself.
    for c in result["channels"]:
        for comp in c["companions"]:
            assert comp in ids, f"{c['id']}: companion {comp!r} is not a chartable channel"
            assert comp != c["id"], f"{c['id']}: lists itself as a companion"


def test_get_flight_series_expands_slot_group(server):
    flight_log = _flying_log_bytes(
        extra_header=",EGT1 (deg F),EGT2 (deg F),EGT3 (deg F),EGT4 (deg F)",
        row_extra_fn=lambda i: ",1500,1510,1520,1530",
    )
    b64 = base64.b64encode(flight_log).decode()
    imp = rpc(server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"}]})
    assert imp["ok"], imp
    flight_id = imp["result"]["results"][0]["flight_id"]

    d = rpc(server, "get_flight_series", {"flight_id": flight_id, "channels": ["egt_cyl"]})
    assert d["ok"], d
    assert set(d["result"].keys()) == {"egt1_f", "egt2_f", "egt3_f", "egt4_f"}


def test_get_flight_series_window_returns_every_row_of_that_stretch(server):
    """Spec 07 §11.3: a stretch of the flight comes back at full resolution
    (a zoomed chart, an event's worst moment); the whole flight stays the
    min/max envelope."""
    b64 = base64.b64encode(_flying_log_bytes()).decode()
    imp = rpc(server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"}]})
    flight_id = imp["result"]["results"][0]["flight_id"]
    whole = rpc(server, "get_flight_series", {"flight_id": flight_id, "channels": ["rpm"]})["result"]["rpm"]
    part = rpc(server, "get_flight_series", {"flight_id": flight_id, "channels": ["rpm"], "start_s": 100, "end_s": 160})
    assert part["ok"], part
    times = [p[0] for p in part["result"]["rpm"]]
    assert times[0] >= 100 and times[-1] <= 160
    assert len(times) == len({t for t in times}) and len(times) >= 55          # every second of it
    assert all(t2 - t1 <= 1.0 + 1e-6 for t1, t2 in zip(times, times[1:]))
    assert len(whole) <= 800
    bad = rpc(server, "get_flight_series", {"flight_id": flight_id, "channels": ["rpm"], "start_s": 50, "end_s": 10})
    assert not bad["ok"] and bad["error"]["code"] == "BAD_PARAMS"


def test_get_chart_presets_returns_shipped_set(registry_server):
    # registry_server (not the plain server fixture) is required here:
    # get_chart_presets/save_user_preset persist through ctx["registry_path"],
    # and only registry_server's isolated_packaged_home fixture points that
    # at a tmp dir instead of this machine's real ~/SlingologyEIS or
    # <repo>/data/settings.json — the plain server fixture only isolates
    # workspace_dir, not registry_path, so using it here would silently
    # write test presets into the real settings file (caught by hand once).
    d = rpc(registry_server, "get_chart_presets", {})
    assert d["ok"], d
    assert d["result"]["diagnostics"] == []
    ids = {p["id"] for p in d["result"]["presets"]}
    assert ids == {"overview", "cylinders", "thermal", "power", "fuel", "electrical"}
    assert d["result"]["max_chart_slots"] == 6


def test_save_user_preset_persists_and_reappears(registry_server):
    saved = rpc(registry_server, "save_user_preset", {
        "label": "My climb view", "channels": ["rpm", "vs_fpm", "oil_temp_f"],
    })
    assert saved["ok"], saved
    assert saved["result"]["id"].startswith("user.")
    assert saved["result"]["label"] == "My climb view"

    got = rpc(registry_server, "get_chart_presets", {})
    assert saved["result"]["id"] in {p["id"] for p in got["result"]["presets"]}


def test_save_user_preset_rejects_invalid_channels(registry_server):
    bad = rpc(registry_server, "save_user_preset", {"label": "Bad", "channels": ["not_a_real_channel"]})
    assert bad["ok"] is False
    assert bad["error"]["code"] == "BAD_PARAMS"


def test_save_user_preset_with_id_renames_in_place(registry_server):
    created = rpc(registry_server, "save_user_preset", {"label": "Climb", "channels": ["rpm", "vs_fpm"]})
    pid = created["result"]["id"]

    renamed = rpc(registry_server, "save_user_preset", {
        "id": pid, "label": "Climb (renamed)", "channels": ["rpm", "vs_fpm", "oil_temp_f"],
    })
    assert renamed["ok"], renamed
    assert renamed["result"]["id"] == pid  # same id, not a second preset
    assert renamed["result"]["label"] == "Climb (renamed)"
    assert renamed["result"]["channels"] == ["rpm", "vs_fpm", "oil_temp_f"]

    got = rpc(registry_server, "get_chart_presets", {})
    user_presets = [p for p in got["result"]["presets"] if p["id"] == pid]
    assert len(user_presets) == 1
    assert user_presets[0]["label"] == "Climb (renamed)"


def test_duplicate_shipped_preset_creates_independent_user_preset(registry_server):
    shipped = rpc(registry_server, "get_chart_presets", {})
    cylinders = next(p for p in shipped["result"]["presets"] if p["id"] == "cylinders")

    duplicated = rpc(registry_server, "save_user_preset", {
        "label": f"{cylinders['label']} copy", "channels": cylinders["channels"],
    })
    assert duplicated["ok"], duplicated
    assert duplicated["result"]["id"] != "cylinders"
    assert duplicated["result"]["id"].startswith("user.")
    assert duplicated["result"]["channels"] == cylinders["channels"]

    # editing the shipped preset itself is not a thing — only the copy exists as a user preset
    got = rpc(registry_server, "get_chart_presets", {})
    ids = {p["id"] for p in got["result"]["presets"]}
    assert "cylinders" in ids and duplicated["result"]["id"] in ids


def test_delete_user_preset(registry_server):
    created = rpc(registry_server, "save_user_preset", {"label": "Temp", "channels": ["rpm"]})
    pid = created["result"]["id"]

    deleted = rpc(registry_server, "delete_user_preset", {"id": pid})
    assert deleted["ok"], deleted
    assert deleted["result"]["deleted"] is True

    got = rpc(registry_server, "get_chart_presets", {})
    assert pid not in {p["id"] for p in got["result"]["presets"]}

    deleted_again = rpc(registry_server, "delete_user_preset", {"id": pid})
    assert deleted_again["result"]["deleted"] is False


def test_cannot_delete_a_shipped_preset(registry_server):
    # delete_user_preset only ever touches AppSettings.chart_presets
    # (user presets) — a shipped id simply isn't found there.
    deleted = rpc(registry_server, "delete_user_preset", {"id": "cylinders"})
    assert deleted["ok"], deleted
    assert deleted["result"]["deleted"] is False
    got = rpc(registry_server, "get_chart_presets", {})
    assert "cylinders" in {p["id"] for p in got["result"]["presets"]}


def test_reorder_user_presets(registry_server):
    a = rpc(registry_server, "save_user_preset", {"label": "A", "channels": ["rpm"]})["result"]
    b = rpc(registry_server, "save_user_preset", {"label": "B", "channels": ["ias_kt"]})["result"]
    c = rpc(registry_server, "save_user_preset", {"label": "C", "channels": ["oil_temp_f"]})["result"]

    reordered = rpc(registry_server, "reorder_user_presets", {"order": [c["id"], a["id"], b["id"]]})
    assert reordered["ok"], reordered
    assert [p["id"] for p in reordered["result"]["presets"]] == [c["id"], a["id"], b["id"]]

    got = rpc(registry_server, "get_chart_presets", {})
    user_ids_in_order = [p["id"] for p in got["result"]["presets"] if p["id"] in {a["id"], b["id"], c["id"]}]
    assert user_ids_in_order == [c["id"], a["id"], b["id"]]


def test_reorder_user_presets_rejects_mismatched_set(registry_server):
    a = rpc(registry_server, "save_user_preset", {"label": "A", "channels": ["rpm"]})["result"]

    bad = rpc(registry_server, "reorder_user_presets", {"order": [a["id"], "user.doesnotexist"]})
    assert bad["ok"] is False
    assert bad["error"]["code"] == "BAD_PARAMS"


def test_get_default_rules(server):
    d = rpc(server, "get_default_rules", {})
    assert d["ok"]
    # Spec 10 §4.1 (Spec 09 §10.2, v0.13): the rule-level limit_refs field
    # follows the profile's own limit, not a threshold trigger any more.
    assert d["result"]["rules"]["oil_temp_peak"]["limit_refs"] == ["oil_temp_max"]
    # v0.12 §10.3: overboost_time no longer has a threshold trigger of its
    # own — a block past the limit is an ordinary limit_exceedances event.
    assert d["result"]["rules"]["overboost_time"]["triggers"] == []
    assert d["result"]["rules"]["overboost_time"]["limit_refs"] == ["overboost"]


def test_unknown_op_returns_envelope_error(server):
    d = rpc(server, "not_a_real_op", {})
    assert d["ok"] is False
    assert d["error"]["code"] == "UNKNOWN_OP"
    assert d["request_id"] == "r-1"


def test_analyze_flight_synthetic_log(server):
    b64 = base64.b64encode(_SYNTHETIC_LOG).decode()
    d = rpc(server, "analyze_flight", {"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"})
    assert d["ok"]
    assert d["result"]["flight_id"]
    assert "metrics" in d["result"]
    # Spec 07 §5: this synthetic log only has RPM and Oil Temp columns —
    # available_channels must reflect exactly that, not the full registry.
    assert set(d["result"]["available_channels"]) == {"rpm", "oil_temp_f"}


def test_ingest_ground_run_detection(server):
    # No ias_kt column, so it never flies; but its engine runs, so it is a
    # ground run — a new flight, not a skipped ground session (Spec 02
    # v0.30 §5.11.2; the engine-off case is in test_ground_runs).
    b64 = base64.b64encode(_SYNTHETIC_LOG).decode()
    d = rpc(server, "ingest_log", {"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"})
    assert d["ok"]
    assert d["result"]["classification"] == "new"


def test_import_files_then_list_and_get_flight(server):
    flight_log = _flying_log_bytes(extra_header=",Oil Temp (deg F)", row_extra_fn=lambda i: ",180")
    b64 = base64.b64encode(flight_log).decode()

    imp = rpc(server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"}]})
    assert imp["ok"], imp
    assert imp["result"]["flight_count"] == 1
    flight_id = imp["result"]["results"][0]["flight_id"]

    flights = rpc(server, "list_flights", {})
    assert flights["ok"]
    assert any(f["flight_id"] == flight_id for f in flights["result"])

    got = rpc(server, "get_flight", {"flight_id": flight_id})
    assert got["ok"], got
    assert got["result"]["flight_analysis"]["flight_id"] == flight_id
    assert "topics" in got["result"]["insight_set"]

    # re-importing the same bytes should now classify as duplicate
    dup = rpc(server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"}]})
    assert dup["result"]["results"][0]["classification"] == "duplicate"


def test_get_fleet_empty_workspace(server):
    d = rpc(server, "get_fleet", {})
    assert d["ok"]
    assert d["result"]["flight_ids"] == []


def test_legacy_server_reports_no_active_workspace(server):
    d = rpc(server, "get_active_workspace", {})
    assert d["ok"]
    assert d["result"]["active"] is False


def test_legacy_server_workspace_management_ops_require_active_workspace(server):
    d = rpc(server, "add_log_folder", {"path": "/tmp/whatever"})
    assert d["ok"] is False
    assert d["error"]["code"] == "NO_ACTIVE_WORKSPACE"

    d = rpc(server, "scan_workspace", {})
    assert d["ok"] is False
    assert d["error"]["code"] == "NO_ACTIVE_WORKSPACE"


# ── Spec 02 v0.5 workspace management (registry-aware startup) ──────────────

def test_registry_server_starts_with_no_active_workspace(registry_server):
    d = rpc(registry_server, "list_workspaces", {})
    assert d["ok"]
    assert d["result"] == []

    d = rpc(registry_server, "get_active_workspace", {})
    assert d["ok"]
    assert d["result"]["active"] is False


def test_create_workspace_becomes_active(registry_server):
    created = rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    assert created["ok"], created
    assert created["result"]["engine_model"] == "916iS"

    active = rpc(registry_server, "get_active_workspace", {})
    assert active["ok"]
    assert active["result"]["active"] is True
    assert active["result"]["manifest"]["id"] == created["result"]["id"]
    assert active["result"]["registry_entry"]["name"] == "N117ZS"

    listed = rpc(registry_server, "list_workspaces", {})
    assert len(listed["result"]) == 1


def test_create_workspace_rejects_unknown_engine(registry_server):
    d = rpc(registry_server, "create_workspace", {"name": "bad", "engine_model": "917iS"})
    assert d["ok"] is False
    assert d["error"]["code"] == "BAD_PARAMS"


def test_switch_workspace(registry_server):
    a = rpc(registry_server, "create_workspace", {"name": "A", "engine_model": "916iS"})["result"]
    b = rpc(registry_server, "create_workspace", {"name": "B", "engine_model": "912iS"})["result"]

    active = rpc(registry_server, "get_active_workspace", {})["result"]
    assert active["manifest"]["id"] == b["id"]  # most recently created is active

    switched = rpc(registry_server, "switch_workspace", {"workspace_id": a["id"]})
    assert switched["ok"], switched
    assert switched["result"]["manifest"]["id"] == a["id"]

    d = rpc(registry_server, "switch_workspace", {"workspace_id": "nonexistent"})
    assert d["ok"] is False
    assert d["error"]["code"] == "NOT_FOUND"


def test_delete_workspace_removes_registry_entry_and_reactivates_another(registry_server):
    a = rpc(registry_server, "create_workspace", {"name": "A", "engine_model": "916iS"})["result"]
    b = rpc(registry_server, "create_workspace", {"name": "B", "engine_model": "912iS"})["result"]
    # b is active (most recently created)

    deleted = rpc(registry_server, "delete_workspace", {"workspace_id": b["id"]})
    assert deleted["ok"], deleted
    assert deleted["result"] == {"deleted": True, "workspace_id": b["id"]}

    listed = rpc(registry_server, "list_workspaces", {})["result"]
    assert [w["id"] for w in listed] == [a["id"]]

    # The other remaining workspace becomes active — not left dangling.
    active = rpc(registry_server, "get_active_workspace", {})["result"]
    assert active["active"] is True
    assert active["manifest"]["id"] == a["id"]


def test_delete_last_workspace_falls_back_to_no_active_workspace(registry_server):
    only = rpc(registry_server, "create_workspace", {"name": "Only", "engine_model": "916iS"})["result"]

    deleted = rpc(registry_server, "delete_workspace", {"workspace_id": only["id"]})
    assert deleted["ok"], deleted

    active = rpc(registry_server, "get_active_workspace", {})["result"]
    assert active["active"] is False

    listed = rpc(registry_server, "list_workspaces", {})["result"]
    assert listed == []


def test_delete_workspace_unknown_id(registry_server):
    d = rpc(registry_server, "delete_workspace", {"workspace_id": "nonexistent"})
    assert d["ok"] is False
    assert d["error"]["code"] == "NOT_FOUND"


def test_delete_workspace_removes_on_disk_directory(registry_server, isolated_packaged_home):
    created = rpc(registry_server, "create_workspace", {"name": "A", "engine_model": "916iS"})["result"]
    ws_dir = ws.resolve_workspaces_root() / created["id"]
    assert ws_dir.exists()

    rpc(registry_server, "delete_workspace", {"workspace_id": created["id"]})
    assert not ws_dir.exists()


def test_app_and_workspace_settings_round_trip(registry_server):
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    saved = rpc(registry_server, "save_app_settings", {"settings": {"units": "metric", "last_active_workspace_id": None}})
    assert saved["ok"], saved
    got = rpc(registry_server, "get_app_settings", {})
    assert got["result"]["units"] == "metric"

    # Spec 15 §6: the theme is an app setting, dark by default; a save that
    # leaves a key out (a page predating it) keeps the stored value.
    assert got["result"]["theme"] == "dark"
    rpc(registry_server, "save_app_settings", {"settings": {**got["result"], "theme": "light"}})
    rpc(registry_server, "save_app_settings", {"settings": {"units": "imperial", "last_active_workspace_id": None}})
    got = rpc(registry_server, "get_app_settings", {})
    assert got["result"]["theme"] == "light" and got["result"]["units"] == "imperial"
    rpc(registry_server, "save_app_settings", {"settings": {"theme": "sepia"}})
    assert rpc(registry_server, "get_app_settings", {})["result"]["theme"] == "dark"

    # anonymize_by_default is retired (Spec 02 v0.11 §6.6): an old key is ignored.
    saved = rpc(registry_server, "save_workspace_settings", {"settings": {
        "anonymize_by_default": True, "active_engine_profile": "916iS", "aircraft_aliases": [["N1", "N2"]],
    }})
    assert saved["ok"], saved
    got = rpc(registry_server, "get_workspace_settings", {})
    assert got["result"]["aircraft_aliases"] == [["N1", "N2"]] and "anonymize_by_default" not in got["result"]


def test_journal_is_a_register_of_decisions_in_force(registry_server):
    """Spec 14 v0.10 §6: one entry per live decision — created with the
    action, updated in place on re-edit, removed on reversal — each with a
    live counted effect. A filter, an annotation and a reference pin."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    log = _flying_log_bytes(extra_header=",Fuel Press (PSI)",
                            row_extra_fn=lambda i: ",47.0" if i > _FLYING_PREAMBLE_LEN + 300 else ",44.0")
    imported = rpc(registry_server, "import_files", {"files": [{
        "content_base64": base64.b64encode(log).decode(), "filename": "log_20260101_120000_TEST.csv",
    }]})
    flight_id = imported["result"]["results"][0]["flight_id"]

    def journal():
        return rpc(registry_server, "get_journal", {})["result"]["entries"]

    # Filter: one entry with its live effect.
    saved = rpc(registry_server, "save_filter", {"filter": {
        "limit_id": "fuel_press_max", "magnitude": {"mode": "absolute", "value": 1.5}, "note": "sender reads high",
    }})["result"]
    [entry] = [e for e in journal() if e["kind"] == "limit_filter"]
    assert entry["ref_id"] == saved["id"] and entry["note"] == "sender reads high"
    assert entry["effect"]["zero"] is False and entry["effect"]["text"].startswith("suppressing 1 event on 1 flight")
    assert entry["current"] and entry["notices"] == []
    assert not {"status", "closed_at", "backfilled"} & entry.keys()

    # Edited twice: still one entry, latest values, updated_at moved.
    created, first_update = entry["created_at"], entry["updated_at"]
    for note, value in (("second", 1.2), ("third", 0.2)):
        rpc(registry_server, "save_filter", {"filter": {
            "id": saved["id"], "target": {"kind": "limit", "limit_id": "fuel_press_max"},
            "magnitude": {"mode": "absolute", "value": value}, "note": note,
        }})
    [entry] = [e for e in journal() if e["kind"] == "limit_filter"]
    assert entry["note"] == "third" and entry["created_at"] == created and entry["updated_at"] > first_update
    # +0.2 psi tolerates nothing on this flight (it runs +1.0 past): zero
    # wording, and the "currently has no effect" notice.
    # Spec 14 v0.20 §6.4: the effect is structured — one short phrase and its counts — and the
    # title carries no kind; the sections come with the entries, totals counted by the engine.
    assert entry["effect"] == {"text": "currently suppresses nothing", "zero": True, "short": "hides nothing",
                               "n": 0, "unit": "event", "flights": 0}
    assert entry["title"] == entry["what"].removeprefix("Filter: ") and not entry["title"].startswith("Filter")
    sec = next(x for x in rpc(registry_server, "get_journal", {})["result"]["sections"] if x["key"] == "filters")
    assert sec["count"] == 1 and sec["total"] == "1 filter · hiding nothing" and sec["open"] is True
    assert [n["kind"] for n in entry["notices"]] == ["no_effect"]
    rpc(registry_server, "confirm_journal_notice", {"entry_id": entry["id"], "notice": "no_effect"})
    assert [e for e in journal() if e["kind"] == "limit_filter"][0]["notices"] == []

    # Removing the filter removes the entry.
    rpc(registry_server, "delete_filter", {"id": saved["id"]})
    assert [e for e in journal() if e["kind"] == "limit_filter"] == []

    # Annotation: edit updates, delete removes.
    ann = rpc(registry_server, "save_annotation", {
        "flight_id": flight_id, "ref": {"kind": "flight"}, "note": "checking density altitude tolerance",
    })["result"]
    rpc(registry_server, "save_annotation", {"id": ann["id"], "flight_id": flight_id, "ref": {"kind": "flight"}, "note": "confirmed"})
    [a_entry] = [e for e in journal() if e["kind"] == "annotation"]
    assert a_entry["what"] == "confirmed" and a_entry["effect"] is None
    rpc(registry_server, "delete_annotation", {"id": ann["id"]})
    assert [e for e in journal() if e["kind"] == "annotation"] == []

    # Reference pin: re-pin updates the one entry; unpin removes it.
    rpc(registry_server, "set_reference", {"metric_id": "egt_spread", "flight_ids": [flight_id], "label": "after oil change"})
    rpc(registry_server, "set_reference", {"metric_id": "egt_spread", "flight_ids": [flight_id], "label": "after the overhaul"})
    [pin] = [e for e in journal() if e["kind"] == "reference_pin"]
    assert pin["note"] == "after the overhaul" and pin["effect"]["text"].startswith("reference of 1 flight")
    rpc(registry_server, "clear_reference", {"metric_id": "egt_spread"})
    assert journal() == []


def test_list_exclusions_and_include_excluded_log(registry_server, tmp_path):
    """
    The Flights tab's "Skipped" list (Spec 02 §5.11.5):
    list_exclusions surfaces a ground-session entry that never became a
    flight_id, and include_excluded_log brings it back — in the same
    round trip for a folder-scanned file, since the log is still sitting
    in a reachable watched folder.
    """
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    import shutil
    from ..conftest import LOGS_DIR
    ground_session = LOGS_DIR / "log_20260825_194740_KAWO.csv"
    if not ground_session.exists():
        pytest.skip("ground-session fixture log not present locally")
    folder = tmp_path / "logs"
    folder.mkdir()
    shutil.copy(ground_session, folder / ground_session.name)
    rpc(registry_server, "add_log_folder", {"path": str(folder)})
    scanned = rpc(registry_server, "scan_workspace", {})
    assert scanned["ok"], scanned
    assert scanned["result"]["new_flight_ids"] == []
    assert len(scanned["result"]["auto_excluded"]) == 1

    listed = rpc(registry_server, "list_exclusions", {})
    assert listed["ok"], listed
    assert len(listed["result"]["entries"]) == 1
    entry = listed["result"]["entries"][0]
    assert entry["filename"] == ground_session.name
    assert entry["category"] == "ground_session"
    assert entry["reason"]
    assert listed["result"]["summary"]["ground_session"] == 1

    included = rpc(registry_server, "include_excluded_log",
                    {"filename": ground_session.name, "reason": "intentional ground run-up test"})
    assert included["ok"], included
    assert included["result"]["included"] is True
    assert included["result"]["scan_result"]["new_flight_ids"] != []

    listed_after = rpc(registry_server, "list_exclusions", {})
    assert listed_after["result"]["entries"] == []

    with_status = rpc(registry_server, "list_flights_with_status", {})
    assert any(r["filename"] == ground_session.name for r in with_status["result"]["rows"])


def test_list_exclusions_enrich_adds_date_duration_and_airborne(registry_server, tmp_path):
    """
    enrich=true re-locates and re-parses the source file for extra
    context the Skipped panel shows (date/duration/airborne minutes) —
    absent by default, since that's real per-file I/O not worth paying
    for on every routine refresh().
    """
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    import shutil
    from ..conftest import LOGS_DIR
    ground_session = LOGS_DIR / "log_20260825_194740_KAWO.csv"
    if not ground_session.exists():
        pytest.skip("ground-session fixture log not present locally")
    folder = tmp_path / "logs"
    folder.mkdir()
    shutil.copy(ground_session, folder / ground_session.name)
    rpc(registry_server, "add_log_folder", {"path": str(folder)})
    rpc(registry_server, "scan_workspace", {})

    cheap = rpc(registry_server, "list_exclusions", {})
    assert cheap["ok"], cheap
    assert "date" not in cheap["result"]["entries"][0]

    enriched = rpc(registry_server, "list_exclusions", {"enrich": True})
    assert enriched["ok"], enriched
    entry = enriched["result"]["entries"][0]
    assert entry["date"] == "2026-08-25"
    assert entry["duration_min"] == 3
    assert entry["airborne_min"] == 0
    assert entry["aircraft_ident"] == "N117ZS"


def test_include_excluded_log_unknown_filename(registry_server):
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    d = rpc(registry_server, "include_excluded_log", {"filename": "never-seen.csv"})
    assert d["ok"] is False
    assert d["error"]["code"] == "NOT_FOUND"


def test_preview_excluded_log_reads_without_persisting(registry_server, tmp_path):
    """
    Clicking a Skipped row (Spec 02 §5.11.5) runs the
    same analyze_flight()/downsample a real flight gets, sourced from the
    watched-folder file on disk instead of a workspace flight_id — but
    unlike include_excluded_log, it must persist nothing: no flight_id,
    no exclusions.json change.
    """
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    import shutil
    from ..conftest import LOGS_DIR
    ground_session = LOGS_DIR / "log_20260825_194740_KAWO.csv"
    if not ground_session.exists():
        pytest.skip("ground-session fixture log not present locally")
    folder = tmp_path / "logs"
    folder.mkdir()
    shutil.copy(ground_session, folder / ground_session.name)
    rpc(registry_server, "add_log_folder", {"path": str(folder)})
    rpc(registry_server, "scan_workspace", {})

    previewed = rpc(registry_server, "preview_excluded_log", {"filename": ground_session.name})
    assert previewed["ok"], previewed
    fa = previewed["result"]["flight_analysis"]
    assert fa["flight_id"]
    assert fa["header"]["date"] == "2026-08-25"
    assert previewed["result"]["source_filename"] == ground_session.name

    series = rpc(registry_server, "get_excluded_log_series",
                 {"filename": ground_session.name, "channels": ["rpm"]})
    assert series["ok"], series
    assert len(series["result"]["rpm"]) > 0

    with_status = rpc(registry_server, "list_flights_with_status", {})
    assert not any(r["filename"] == ground_session.name for r in with_status["result"]["rows"])
    listed = rpc(registry_server, "list_exclusions", {})
    assert len(listed["result"]["entries"]) == 1
    assert listed["result"]["entries"][0]["user_override"] is False


def test_preview_excluded_log_unknown_filename(registry_server):
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    d = rpc(registry_server, "preview_excluded_log", {"filename": "never-seen.csv"})
    assert d["ok"] is False
    assert d["error"]["code"] == "NOT_FOUND"


def test_get_scan_progress_is_inactive_before_and_after_a_scan(registry_server, tmp_path):
    """
    The Sync button's progress poll (op_get_scan_progress) — a synchronous
    scan_workspace call still publishes into ctx["scan_progress"] as it
    runs (verified at the workspace-layer callback level in
    test_workspace.py), but by the time the scan_workspace RPC itself has
    returned, the poll must read back "not active" again — a client that
    polls once right after the main call resolves shouldn't see a stale
    "still scanning" state.
    """
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    idle = rpc(registry_server, "get_scan_progress", {})
    assert idle["ok"], idle
    assert idle["result"]["active"] is False

    folder = tmp_path / "logs"
    folder.mkdir()
    import shutil
    from ..conftest import LOGS_DIR
    src = LOGS_DIR / "log_20260417_112526_KTOA.csv"
    if not src.exists():
        pytest.skip("real flight logs not available in this environment")
    shutil.copy(src, folder / src.name)
    rpc(registry_server, "add_log_folder", {"path": str(folder)})

    scanned = rpc(registry_server, "scan_workspace", {})
    assert scanned["ok"], scanned

    after = rpc(registry_server, "get_scan_progress", {})
    assert after["ok"], after
    assert after["result"]["active"] is False


def test_add_log_folder_and_scan_finds_real_flight(registry_server, tmp_path):
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    folder = tmp_path / "logs"
    folder.mkdir()
    import shutil
    from ..conftest import LOGS_DIR
    src = LOGS_DIR / "log_20260417_112526_KTOA.csv"
    if not src.exists():
        pytest.skip("real flight logs not available in this environment")
    shutil.copy(src, folder / src.name)

    added = rpc(registry_server, "add_log_folder", {"path": str(folder)})
    assert added["ok"], added
    assert added["result"]["log_folders"][0]["path"] == str(folder)

    scanned = rpc(registry_server, "scan_workspace", {})
    assert scanned["ok"], scanned
    assert len(scanned["result"]["new_flight_ids"]) == 1
    flight_id = scanned["result"]["new_flight_ids"][0]

    status_list = rpc(registry_server, "list_flights_with_status", {})
    assert status_list["ok"], status_list
    row = next(r for r in status_list["result"]["rows"] if r["flight_id"] == flight_id)
    assert row["status"] == "analyzed"
    assert row["in_baselines"] is True

    excluded = rpc(registry_server, "exclude_flight", {"flight_id": flight_id, "reason": "test"})
    assert excluded["ok"]
    status_list = rpc(registry_server, "list_flights_with_status", {})
    row = next(r for r in status_list["result"]["rows"] if r["flight_id"] == flight_id)
    assert row["in_baselines"] is False
    assert row["excluded_reason"] == "test"

    included = rpc(registry_server, "include_flight", {"flight_id": flight_id})
    assert included["ok"]
    assert included["result"]["excluded"] == []

    # file goes missing on a rescan — status flips, flight is NOT dropped
    (folder / src.name).unlink()
    rescan = rpc(registry_server, "scan_workspace", {})
    assert flight_id in rescan["result"]["now_missing_flight_ids"]
    status_list = rpc(registry_server, "list_flights_with_status", {})
    row = next(r for r in status_list["result"]["rows"] if r["flight_id"] == flight_id)
    assert row["status"] == "missing"

    removed = rpc(registry_server, "remove_missing_flight", {"flight_id": flight_id})
    assert removed["result"]["removed"] is True
    status_list = rpc(registry_server, "list_flights_with_status", {})
    assert all(r["flight_id"] != flight_id for r in status_list["result"]["rows"])


def test_get_flight_series_works_for_folder_scanned_flight(registry_server, tmp_path):
    """A flight added via 'Add folder' + Sync never gets a copy written
    into the workspace (only import_files does that) — get_flight_series
    must fall back to re-reading from the registered log folder, or the
    Flight view's timeline has nowhere to read from at all."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    import shutil
    from ..conftest import LOGS_DIR
    src = LOGS_DIR / "log_20260417_112526_KTOA.csv"
    if not src.exists():
        pytest.skip("real flight logs not available in this environment")
    folder = tmp_path / "logs"
    folder.mkdir()
    shutil.copy(src, folder / src.name)
    rpc(registry_server, "add_log_folder", {"path": str(folder)})
    scanned = rpc(registry_server, "scan_workspace", {})
    [flight_id] = scanned["result"]["new_flight_ids"]

    # confirms the fix, not just the fallback path: no copy exists inside
    # the workspace itself for this flight.
    flight_dir = ws.resolve_workspaces_root() / [
        e["id"] for e in rpc(registry_server, "list_workspaces", {})["result"] if e["name"] == "N117ZS"
    ][0] / "flights" / flight_id
    assert [p.name for p in flight_dir.iterdir() if p.name not in ("analysis.json", "sources.json", "ident.json")] == []

    series = rpc(registry_server, "get_flight_series", {"flight_id": flight_id, "channels": ["ias_kt"]})
    assert series["ok"], series
    assert "ias_kt" in series["result"]
    assert len(series["result"]["ias_kt"]) > 0


def test_get_flight_shows_real_filename_for_folder_scanned_flight(registry_server, tmp_path):
    """Same root cause as the series test above, one op over: op_get_flight/
    op_list_flights's source_filename only ever checked the workspace's own
    copy too, so the Flight view header fell back to displaying the raw
    flight_id/source_key hash for any folder-scanned flight instead of its
    real log filename."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    import shutil
    from ..conftest import LOGS_DIR
    src = LOGS_DIR / "log_20260417_112526_KTOA.csv"
    if not src.exists():
        pytest.skip("real flight logs not available in this environment")
    folder = tmp_path / "logs"
    folder.mkdir()
    shutil.copy(src, folder / src.name)
    rpc(registry_server, "add_log_folder", {"path": str(folder)})
    scanned = rpc(registry_server, "scan_workspace", {})
    [flight_id] = scanned["result"]["new_flight_ids"]

    got = rpc(registry_server, "get_flight", {"flight_id": flight_id})
    assert got["ok"], got
    assert got["result"]["source_filename"] == src.name

    listed = rpc(registry_server, "list_flights", {})
    assert listed["ok"], listed
    row = next(r for r in listed["result"] if r["flight_id"] == flight_id)
    assert row["source_filename"] == src.name


def test_scan_workspace_reanalyzes_stale_flights_and_rebuilds_fleet(registry_server, tmp_path):
    created = rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    workspace_id = created["result"]["id"]

    import shutil
    from ..conftest import LOGS_DIR
    src = LOGS_DIR / "log_20260417_112526_KTOA.csv"
    if not src.exists():
        pytest.skip("real flight logs not available in this environment")
    folder = tmp_path / "logs"
    folder.mkdir()
    shutil.copy(src, folder / src.name)
    rpc(registry_server, "add_log_folder", {"path": str(folder)})
    scanned = rpc(registry_server, "scan_workspace", {})
    [flight_id] = scanned["result"]["new_flight_ids"]
    assert scanned["result"]["reanalyzed_flight_ids"] == []

    # Simulate staleness directly on disk — not something a pilot does
    # via RPC, this is standing in for "an older engine analyzed this".
    ws_dir = ws.resolve_workspaces_root() / workspace_id
    fa = ws.load_flight_analysis(ws_dir, flight_id)
    fa.provenance["engine_version"] = "0.0.1"
    ws.save_flight_analysis(ws_dir, fa)

    rescanned = rpc(registry_server, "scan_workspace", {})
    assert rescanned["ok"], rescanned
    assert rescanned["result"]["reanalyzed_flight_ids"] == [flight_id]

    refetched = rpc(registry_server, "get_flight", {"flight_id": flight_id})
    assert refetched["result"]["flight_analysis"]["provenance"]["engine_version"] != "0.0.1"

    # The fleet was rebuilt (not left referencing a stale cache) as part
    # of the same scan — this only proves rebuild_fleet ran without
    # erroring and the flight is still represented; the two engine runs
    # are otherwise identical here, so fleet_key itself isn't expected to
    # change (analysis_key is keyed off the real running engine version,
    # not the provenance string this test corrupted to simulate staleness).
    fleet_after = rpc(registry_server, "get_fleet", {})["result"]
    assert fleet_after["flight_ids"] == [flight_id]


def test_remove_flight_from_watched_folder_reappears_after_rescan(registry_server, tmp_path):
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    import shutil
    from ..conftest import LOGS_DIR
    src = LOGS_DIR / "log_20260417_112526_KTOA.csv"
    if not src.exists():
        pytest.skip("real flight logs not available in this environment")
    folder = tmp_path / "logs"
    folder.mkdir()
    shutil.copy(src, folder / src.name)
    rpc(registry_server, "add_log_folder", {"path": str(folder)})
    scanned = rpc(registry_server, "scan_workspace", {})
    [flight_id] = scanned["result"]["new_flight_ids"]

    removed = rpc(registry_server, "remove_flight", {"flight_id": flight_id})
    assert removed["ok"], removed
    assert removed["result"]["removed"] is True
    # still sitting in the reachable folder — the rescan remove_flight
    # triggers finds it again under the same fingerprint
    assert flight_id in removed["result"]["scan_result"]["new_flight_ids"]
    status_list = rpc(registry_server, "list_flights_with_status", {})
    assert any(r["flight_id"] == flight_id for r in status_list["result"]["rows"])


def test_remove_flight_uploaded_only_stays_gone(registry_server):
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    flight_log = _flying_log_bytes(extra_header=",Oil Temp (deg F)", row_extra_fn=lambda i: ",180")
    b64 = base64.b64encode(flight_log).decode()

    imported = rpc(registry_server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"}]})
    assert imported["ok"], imported
    flight_id = imported["result"]["results"][0]["flight_id"]

    removed = rpc(registry_server, "remove_flight", {"flight_id": flight_id})
    assert removed["ok"], removed
    assert removed["result"]["removed"] is True
    assert removed["result"]["scan_result"]["new_flight_ids"] == []
    status_list = rpc(registry_server, "list_flights_with_status", {})
    assert all(r["flight_id"] != flight_id for r in status_list["result"]["rows"])


def test_remove_flights_bulk(registry_server):
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    def _upload(n: int) -> str:
        # Distinct dates (not just RPM values) so the two logs fingerprint
        # to different flight_ids rather than colliding as "duplicate".
        log = _flying_log_bytes(date=f"2026-01-0{n}", extra_header=",Oil Temp (deg F)", row_extra_fn=lambda i: ",180")
        b64 = base64.b64encode(log).decode()
        imp = rpc(registry_server, "import_files", {"files": [{"content_base64": b64, "filename": f"log_2026010{n}_120000_TEST.csv"}]})
        assert imp["ok"], imp
        assert imp["result"]["results"][0]["classification"] == "new", imp
        return imp["result"]["results"][0]["flight_id"]

    id_a = _upload(1)
    id_b = _upload(2)

    removed = rpc(registry_server, "remove_flights", {"flight_ids": [id_a, id_b]})
    assert removed["ok"], removed
    assert set(removed["result"]["removed_flight_ids"]) == {id_a, id_b}
    assert removed["result"]["scan_result"]["new_flight_ids"] == []

    status_list = rpc(registry_server, "list_flights_with_status", {})
    remaining_ids = {r["flight_id"] for r in status_list["result"]["rows"]}
    assert id_a not in remaining_ids
    assert id_b not in remaining_ids


def test_get_save_reset_workspace_rules(registry_server):
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    got = rpc(registry_server, "get_workspace_rules", {})
    assert got["ok"], got
    # no active.json written yet — resolved rules equal shipped exactly
    assert got["result"]["rules"] == got["result"]["shipped_rules"]
    # Spec 14 §5.1 (v0.6): every topic with a card, enabled or not; never
    # the context-only / Research topics the engine doesn't surface.
    card = set(got["result"]["card_topic_ids"])
    assert {"egt_spread", "egt_cyl_deviation", "limit_exceedances"} <= card
    assert not {"cylinder_rank", "climb_thermal_rate"} & card

    shipped = got["result"]["shipped_rules"]
    edited = json.loads(json.dumps(shipped))
    # oil_temp_peak's only trigger left (Spec 10 §4.1 removed its
    # threshold) is baseline_deviation, at index 0.
    edited["rules"]["oil_temp_peak"]["triggers"][0]["severity"] = "info"

    saved = rpc(registry_server, "save_workspace_rules", {"rules": edited})
    assert saved["ok"], saved
    assert saved["result"]["rules"]["rules"]["oil_temp_peak"]["triggers"][0]["severity"] == "info"

    refetched = rpc(registry_server, "get_workspace_rules", {})
    # coolant_temp_peak, untouched control: still its shipped baseline_deviation default.
    assert refetched["result"]["rules"]["rules"]["coolant_temp_peak"]["triggers"][0]["severity"] == "watch"
    # shipped_rules is untouched by the edit — always "what's shipped"
    assert refetched["result"]["shipped_rules"]["rules"]["oil_temp_peak"]["triggers"][0]["severity"] == "watch"

    reset = rpc(registry_server, "reset_workspace_rules", {})
    assert reset["ok"], reset
    assert reset["result"]["rules"]["rules"]["oil_temp_peak"]["triggers"][0]["severity"] == "watch"


def test_workspace_rule_edit_changes_live_get_flight_and_list_flights(registry_server):
    """The _resolve_rules wiring: an applied rule edit actually changes
    what get_flight/list_flights_with_status report, not just what
    get_workspace_rules echoes back."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    log = _flying_log_bytes(extra_header=",Oil Temp (deg F)", row_extra_fn=lambda i: ",255")
    b64 = base64.b64encode(log).decode()
    imported = rpc(registry_server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"}]})
    flight_id = imported["result"]["results"][0]["flight_id"]

    # A second flight so the target's leave-one-out baseline isn't empty
    # — oil_temp_peak's threshold check is gated behind having a personal
    # baseline at all (topics.py), same as its baseline_deviation check.
    _import_oil_temp_flight(registry_server, 2, 150)

    before = rpc(registry_server, "get_flight", {"flight_id": flight_id})
    oil_before = next(t for t in before["result"]["insight_set"]["topics"] if t["topic_id"] == "oil_temp_peak")
    # 255F is past the 916iS's 248F oil_temp_max, so the topic names the
    # exceedance (Spec 10 §4.1) — but never fires an insight of its own;
    # TopicResult.limit_refs mirrors the real limit_exceedances insight.
    assert oil_before["insights"] == []
    assert "Exceeded OM limit" in oil_before["analysis"]["text"]
    mirrored_id = oil_before["limit_refs"][0]["insight_id"]
    assert mirrored_id is not None
    mirrored_before = next(i for t in before["result"]["insight_set"]["topics"] if t["topic_id"] == "limit_exceedances"
                            for i in t["insights"] if i["id"] == mirrored_id)
    assert mirrored_before["severity"] == "limit"
    before_row = next(r for r in rpc(registry_server, "list_flights_with_status", {})["result"]["rows"]
                      if r["flight_id"] == flight_id)
    assert before_row["worst_severity"] == "limit"
    # Spec 03 v0.42 §5.1: events per severity, info left out.
    n_events = len(mirrored_before.get("events") or []) or 1
    assert before_row["event_counts"].get("limit") == n_events and "info" not in before_row["event_counts"]

    # The severity that actually governs the mirrored badge is
    # limit_exceedances' own trigger (Spec 10 §4.1) — oil_temp_peak has no
    # threshold trigger of its own left to edit.
    shipped = rpc(registry_server, "get_default_rules", {})["result"]
    edited = json.loads(json.dumps(shipped))
    for trig in edited["rules"]["limit_exceedances"]["triggers"]:
        if trig["type"] == "threshold":
            trig["severity"] = "watch"
    rpc(registry_server, "save_workspace_rules", {"rules": edited})

    after = rpc(registry_server, "get_flight", {"flight_id": flight_id})
    oil_after = next(t for t in after["result"]["insight_set"]["topics"] if t["topic_id"] == "oil_temp_peak")
    assert oil_after["insights"] == []
    mirrored_after = next(i for t in after["result"]["insight_set"]["topics"] if t["topic_id"] == "limit_exceedances"
                           for i in t["insights"] if i["id"] == oil_after["limit_refs"][0]["insight_id"])
    assert mirrored_after["severity"] == "watch"

    status_list = rpc(registry_server, "list_flights_with_status", {})
    row = next(r for r in status_list["result"]["rows"] if r["flight_id"] == flight_id)
    assert row["worst_severity"] == "watch"
    assert "limit" not in row["event_counts"] and row["event_counts"].get("watch", 0) >= 1


def _import_oil_temp_flight(base_url, day: int, oil_temp_f: int) -> str:
    """day: 1-28, gives each flight a distinct fingerprint-relevant date."""
    date = f"2026-01-{day:02d}"
    log = _flying_log_bytes(date=date, extra_header=",Oil Temp (deg F)", row_extra_fn=lambda i: f",{oil_temp_f}")
    b64 = base64.b64encode(log).decode()
    imp = rpc(base_url, "import_files", {"files": [{"content_base64": b64, "filename": f"log_202601{day:02d}_120000_TEST.csv"}]})
    assert imp["ok"], imp
    assert imp["result"]["results"][0]["classification"] == "new", imp
    return imp["result"]["results"][0]["flight_id"]


def test_save_baseline_config_rebuilds_fleet_outliers(registry_server):
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    # Five near-identical flights (180F) + one clear outlier (230F).
    for i, temp in enumerate([180, 181, 179, 180, 230]):
        _import_oil_temp_flight(registry_server, i + 1, temp)

    default_fleet = rpc(registry_server, "get_fleet", {})["result"]
    default_outliers = default_fleet["metrics"]["oil_temp_peak"]["outliers"]

    saved = rpc(registry_server, "save_baseline_config", {
        "baseline_config": {"membership": "leave_one_out", "band_kind_by_metric": {}, "outlier_z_threshold": 0.5},
    })
    assert saved["ok"], saved
    assert saved["result"]["provenance"]["baseline_config"]["outlier_z_threshold"] == 0.5
    tight_outliers = saved["result"]["metrics"]["oil_temp_peak"]["outliers"]

    # A much looser (smaller |z| required) threshold flags at least as
    # many flights as the shipped 2.0 default did — never fewer.
    assert len(tight_outliers) >= len(default_outliers)

    # Persisted — a fresh get_fleet reflects the saved config, not just
    # the RPC's own response.
    refetched = rpc(registry_server, "get_fleet", {})["result"]
    assert refetched["provenance"]["baseline_config"]["outlier_z_threshold"] == 0.5


def test_what_if_rules_does_not_persist(registry_server):
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    # n_min for baseline_deviation defaults to 10 — need leave-one-out n
    # >= 10 (so >= 11 flights total) or the trigger is gated out
    # regardless of threshold, before it ever gets a chance to fire.
    temps = [178, 179, 180, 181, 182, 179, 180, 181, 180, 179, 181, 230]
    for i, temp in enumerate(temps):
        _import_oil_temp_flight(registry_server, i + 1, temp)

    before_fleet = rpc(registry_server, "get_fleet", {})["result"]

    what_if = rpc(registry_server, "what_if_rules", {
        "baseline_config": {"membership": "leave_one_out", "band_kind_by_metric": {}, "outlier_z_threshold": 0.01},
    })
    assert what_if["ok"], what_if
    flights = what_if["result"]["flights"]
    assert len(flights) == len(temps)
    # At |z| >= 0.01 essentially everything deviates from its own
    # leave-one-out mean — "after" should show more baseline_deviation
    # triggers than "before" for at least one flight.
    changed = False
    for entry in flights.values():
        before_bd = sum(
            1 for t in entry["before"]["topics"] if t["topic_id"] == "oil_temp_peak"
            for i in t["insights"] if i["trigger"] == "baseline_deviation"
        )
        after_bd = sum(
            1 for t in entry["after"]["topics"] if t["topic_id"] == "oil_temp_peak"
            for i in t["insights"] if i["trigger"] == "baseline_deviation"
        )
        if after_bd > before_bd:
            changed = True
    assert changed, "expected at least one flight's baseline_deviation trigger to change at |z|>=0.01"

    # Nothing persisted — a fresh fetch matches pre-what_if state exactly.
    after_fleet = rpc(registry_server, "get_fleet", {})["result"]
    assert after_fleet["provenance"]["baseline_config"] == before_fleet["provenance"]["baseline_config"]


def test_analyze_ecu_workspace_reflects_imported_flights(registry_server):
    """Live ECU view data (Spec 03 §5.4): workspace-scoped, computed
    server-side from whatever's already imported — no round trip of full
    FlightAnalysis objects from the client the way op_analyze_ecu needs."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})

    empty = rpc(registry_server, "analyze_ecu_workspace", {})
    assert empty["ok"], empty
    assert empty["result"]["flight_ids"] == []
    assert empty["result"]["runs"] == []

    # Alert window placed within the cruise tail (past _FLYING_PREAMBLE_LEN)
    # — ENGINE ECU classification as IN_FLIGHT needs a genuinely airborne
    # phase, so it can't sit in the ground/taxi/takeoff-roll preamble.
    # RPM there is a constant 5000 (see _flying_rows' cruise tail).
    alert_start, alert_end = _FLYING_PREAMBLE_LEN + 5, _FLYING_PREAMBLE_LEN + 25
    log = _flying_log_bytes(
        extra_header=",Oil Press (PSI),CAS Alert",
        row_extra_fn=lambda i: f",2.0,{'ENGINE ECU / OIL PRESS' if alert_start <= i < alert_end else ''}",
    )
    b64 = base64.b64encode(log).decode()
    imp = rpc(registry_server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"}]})
    assert imp["ok"], imp
    flight_id = imp["result"]["results"][0]["flight_id"]

    live = rpc(registry_server, "analyze_ecu_workspace", {})
    assert live["ok"], live
    assert live["result"]["flight_ids"] == [flight_id]
    assert len(live["result"]["runs"]) == 1
    run = live["result"]["runs"][0]
    assert run["flight_id"] == flight_id
    assert run["classification"] == "IN_FLIGHT"
    assert run["co_alerts"] == ["OIL PRESS"]
    assert run["context"]["mean_oil_press_psi"] == 2.0
    assert run["context"]["mean_rpm"] == 5000.0


def test_import_files_writes_flight_sources_for_status_list(server):
    flight_log = _flying_log_bytes(extra_header=",Oil Temp (deg F)", row_extra_fn=lambda i: ",180")
    b64 = base64.b64encode(flight_log).decode()

    imp = rpc(server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"}]})
    assert imp["ok"], imp
    flight_id = imp["result"]["results"][0]["flight_id"]

    status_list = rpc(server, "list_flights_with_status", {})
    assert status_list["ok"], status_list
    row = next(r for r in status_list["result"]["rows"] if r["flight_id"] == flight_id)
    assert row["status"] == "analyzed"
    assert row["filename"] == "log_20260101_120000_TEST.csv"
    assert row["log_folder"] == "(uploaded)"


def test_downsample_preserves_each_channels_own_peak(server):
    # Spec 07 §11.2 / finding 6: channels used to be sampled at one
    # reference channel's (RPM's) envelope row indices — a spike in any
    # other channel landing off those rows silently vanished (a real CO
    # spike and an overboost MAP peak both understated in the field). Oil
    # press is flat except one isolated spike; RPM has no feature there.
    n = 2000
    header = "Date (yyyy-mm-dd),Time (hh:mm:ss),RPM,Oil Press (PSI)\n"
    rows = []
    for i in range(n):
        rpm = 4000 + i
        oil_press = 999.9 if i == 1000 else 5.0
        rows.append(f"2026-01-01,12:{i//60:02d}:{i%60:02d},{rpm},{oil_press}\n")
    flight_log = (_META + header + "".join(rows)).encode("utf-8")
    b64 = base64.b64encode(flight_log).decode()

    d = rpc(server, "get_series", {"content_base64": b64, "filename": "x.csv", "channels": ["rpm", "oil_press_psi"]})
    assert d["ok"], d
    oil_vals = [p[1] for p in d["result"]["oil_press_psi"] if p[1] is not None]
    assert max(oil_vals) == 999.9


def test_downsample_excludes_nan_from_envelope(server):
    # Spec 07 §11.2: a bucket's argmin/argmax must ignore NaN rows rather
    # than let a run of missing values (e.g. a dropped GPS fix) corrupt
    # which point represents that bucket, or hide a real peak sitting
    # among them.
    n = 2000
    header = "Date (yyyy-mm-dd),Time (hh:mm:ss),RPM,Indicated Airspeed (kt)\n"
    rows = []
    for i in range(n):
        rpm = 4000 + i
        # A gap of missing IAS for most of one bucket's rows, with one
        # real low value at the end of the gap.
        if 1000 <= i < 1004:
            ias = ""
        elif i == 1004:
            ias = "12.0"
        else:
            ias = "95.0"
        rows.append(f"2026-01-01,12:{i//60:02d}:{i%60:02d},{rpm},{ias}\n")
    flight_log = (_META + header + "".join(rows)).encode("utf-8")
    b64 = base64.b64encode(flight_log).decode()

    d = rpc(server, "get_series", {"content_base64": b64, "filename": "x.csv", "channels": ["ias_kt"]})
    assert d["ok"], d
    ias_vals = [p[1] for p in d["result"]["ias_kt"] if p[1] is not None]
    assert min(ias_vals) == 12.0


def test_downsample_alignment_is_independent_of_what_else_was_requested(server):
    # Spec 07 §13.5 (alignment under lazy fetch): a channel's own
    # downsampled points must be identical whether it's fetched alone or
    # alongside others, and whether other channels are fetched before or
    # after it — bucket edges depend only on row count, and each
    # channel's own envelope depends only on its own values.
    n = 1200
    header = "Date (yyyy-mm-dd),Time (hh:mm:ss),RPM,Manifold Press (inch Hg)\n"
    rows = "".join(f"2026-01-01,12:{i//60:02d}:{i%60:02d},{4000+i},{20 + (i % 37)}\n" for i in range(n))
    flight_log = (_META + header + rows).encode("utf-8")
    b64 = base64.b64encode(flight_log).decode()

    alone = rpc(server, "get_series", {"content_base64": b64, "filename": "x.csv", "channels": ["rpm"]})
    together = rpc(server, "get_series", {"content_base64": b64, "filename": "x.csv", "channels": ["rpm", "map_inhg"]})
    assert alone["ok"] and together["ok"]
    assert alone["result"]["rpm"] == together["result"]["rpm"]


def _import_one_flight(base_url):
    flight_log = _flying_log_bytes(extra_header=",Oil Temp (deg F)", row_extra_fn=lambda i: ",180")
    b64 = base64.b64encode(flight_log).decode()
    imp = rpc(base_url, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"}]})
    assert imp["ok"], imp
    return imp["result"]["results"][0]["flight_id"]


def test_annotation_ops_create_list_filter_and_delete(server):
    flight_id = _import_one_flight(server)

    created = rpc(server, "save_annotation", {
        "flight_id": flight_id, "ref": {"kind": "insight", "insight_id": "abc123"}, "note": "worth watching",
    })
    assert created["ok"], created
    ann_id = created["result"]["id"]
    assert created["result"]["note"] == "worth watching"

    all_notes = rpc(server, "list_annotations", {})
    assert all_notes["ok"]
    assert [a["id"] for a in all_notes["result"]["annotations"]] == [ann_id]

    scoped = rpc(server, "list_annotations", {"flight_id": flight_id})
    assert scoped["ok"]
    assert len(scoped["result"]["annotations"]) == 1

    scoped_other = rpc(server, "list_annotations", {"flight_id": "not-a-real-flight"})
    assert scoped_other["ok"]
    assert scoped_other["result"]["annotations"] == []

    edited = rpc(server, "save_annotation", {
        "id": ann_id, "flight_id": flight_id, "ref": {"kind": "insight", "insight_id": "abc123"}, "note": "actually fine",
    })
    assert edited["ok"], edited
    assert edited["result"]["id"] == ann_id
    assert edited["result"]["note"] == "actually fine"
    assert edited["result"]["updated_at"]

    deleted = rpc(server, "delete_annotation", {"id": ann_id})
    assert deleted["ok"]
    assert deleted["result"]["deleted"] is True
    assert rpc(server, "list_annotations", {})["result"]["annotations"] == []

    deleted_again = rpc(server, "delete_annotation", {"id": ann_id})
    assert deleted_again["result"]["deleted"] is False


def test_get_flight_attaches_note_to_matching_insight(server):
    # An ordinary flight alone in its own fleet won't trigger a
    # baseline-comparison insight (nothing to compare against yet) — an
    # ECU alert guarantees a real `engine_ecu_inflight` insight to attach
    # the note to, same log shape as test_analyze_ecu_workspace_reflects_imported_flights.
    alert_start, alert_end = _FLYING_PREAMBLE_LEN + 5, _FLYING_PREAMBLE_LEN + 25
    log = _flying_log_bytes(
        extra_header=",Oil Press (PSI),CAS Alert",
        row_extra_fn=lambda i: f",2.0,{'ENGINE ECU / OIL PRESS' if alert_start <= i < alert_end else ''}",
    )
    b64 = base64.b64encode(log).decode()
    imp = rpc(server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_ECU.csv"}]})
    assert imp["ok"], imp
    flight_id = imp["result"]["results"][0]["flight_id"]

    got = rpc(server, "get_flight", {"flight_id": flight_id})
    assert got["ok"], got
    topics = got["result"]["insight_set"]["topics"]
    all_insights = [i for topic in topics for i in topic.get("insights", [])]
    assert all_insights, "fixture flight should produce at least one insight to annotate"
    target = all_insights[0]
    assert "note" not in target

    saved = rpc(server, "save_annotation", {
        "flight_id": flight_id, "ref": {"kind": "insight", "insight_id": target["id"]}, "note": "explained in briefing",
    })
    assert saved["ok"], saved

    got_again = rpc(server, "get_flight", {"flight_id": flight_id})
    topics_again = got_again["result"]["insight_set"]["topics"]
    all_insights_again = [i for topic in topics_again for i in topic.get("insights", [])]
    annotated = next(i for i in all_insights_again if i["id"] == target["id"])
    assert annotated["note"] == "explained in briefing"

    # an insight nobody annotated stays note-less
    others = [i for i in all_insights_again if i["id"] != target["id"]]
    assert all("note" not in i for i in others)


def test_engine_ecu_in_flight_is_a_cas_event_owned_by_limit_exceedances(server):
    """Spec 01 v0.21 / Spec 10 §4.1 (D19): an ENGINE ECU run in cruise is an
    IN_FLIGHT CAS event in the flight's event list; limit_exceedances reports
    it (series_window to zoom the chart + cas_event evidence); the ECU topic
    emits no insight — it references the event and mirrors its badge."""
    alert_start, alert_end = _FLYING_PREAMBLE_LEN + 5, _FLYING_PREAMBLE_LEN + 25
    log = _flying_log_bytes(
        extra_header=",Oil Press (PSI),CAS Alert",
        row_extra_fn=lambda i: f",2.0,{'ENGINE ECU / OIL PRESS' if alert_start <= i < alert_end else ''}",
    )
    b64 = base64.b64encode(log).decode()
    imp = rpc(server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_ECU2.csv"}]})
    assert imp["ok"], imp
    flight_id = imp["result"]["results"][0]["flight_id"]

    got = rpc(server, "get_flight", {"flight_id": flight_id})["result"]
    cas = [e for e in got["flight_analysis"]["exceedances"] if e["source"] == "cas"]
    assert [(e["cas_id"], e["classification"]) for e in cas] == [("ENGINE ECU", "IN_FLIGHT")]
    assert cas[0]["context"]["co_alerts"] == ["OIL PRESS"]

    topics = {t["topic_id"]: t for t in got["insight_set"]["topics"]}
    ins = [i for i in topics["limit_exceedances"]["insights"] if i.get("source") == "cas"]
    assert len(ins) == 1 and ins[0]["cas_id"] == "ENGINE ECU" and ins[0]["severity"] == "watch"
    kinds = [e["kind"] for e in ins[0]["evidence"]]
    assert kinds == ["series_window", "cas_event"]
    assert ins[0]["evidence"][0]["channels"] == ["rpm", "oil_press_psi"]
    assert ins[0]["evidence"][1]["ref"] == cas[0]["event_id"]
    assert all(e["kind"] != "ecu_run" for t in topics.values() for i in t["insights"] for e in i["evidence"])

    ecu = topics["engine_ecu_inflight"]
    assert ecu["insights"] == []
    assert ecu["limit_refs"] == [{"cas_id": "ENGINE ECU", "insight_id": ins[0]["id"]}]


def test_limit_filter_round_trip(registry_server):
    """Spec 09 Phase 3: propose, preview, save (validated), apply, delete."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    log = _flying_log_bytes(extra_header=",Fuel Press (PSI)",
                            row_extra_fn=lambda i: ",47.0" if i > _FLYING_PREAMBLE_LEN + 300 else ",44.0")
    b64 = base64.b64encode(log).decode()
    imported = rpc(registry_server, "import_files", {"files": [{"content_base64": b64, "filename": "log_20260101_120000_TEST.csv"}]})
    flight_id = imported["result"]["results"][0]["flight_id"]

    def limit_insights():
        r = rpc(registry_server, "get_flight", {"flight_id": flight_id})["result"]["insight_set"]
        return [i for t in r["topics"] if t["topic_id"] == "limit_exceedances" for i in t["insights"]
                if i.get("limit_id") == "fuel_press_max"]

    before = limit_insights()
    assert len(before) == 1 and "filter" not in before[0]

    proposal = rpc(registry_server, "propose_filter", {"limit_id": "fuel_press_max"})
    assert proposal["ok"], proposal
    p = proposal["result"]
    assert p["policy"]["filterable"] and p["existing"] is None
    assert p["suggested"]["magnitude"] == {"mode": "absolute", "value": 1.0}

    draft = {"limit_id": "fuel_press_max", "magnitude": {"mode": "absolute", "value": 1.5}, "note": "sender reads high"}
    preview = rpc(registry_server, "preview_filter", {"filter": draft})
    assert preview["ok"], preview
    assert preview["result"]["events_hidden"] >= 1 and preview["result"]["flights_with_breach"] == 0

    saved = rpc(registry_server, "save_filter", {"filter": draft})
    assert saved["ok"], saved
    fid = saved["result"]["id"]
    assert saved["result"]["reference"]["flight_ids"] == [flight_id]

    after = limit_insights()
    assert [i["filter"]["outcome"] for i in after] == ["suppressed"] and after[0]["severity"] == "info"

    listed = rpc(registry_server, "list_filters", {})["result"]["filters"]
    assert [(f["filter"]["id"], f["valid"], f["summary"]) for f in listed] == [(fid, True, "up to +1.5 psi")]

    dup = rpc(registry_server, "save_filter", {"filter": draft})
    assert dup["ok"] is False and dup["error"]["code"] == "ALREADY_EXISTS"

    # oil_temp_max is a WARNING limit with no explicit non-filterable
    # override — filterable, but only with a note (Spec 09 §6.3 v0.10).
    bad = rpc(registry_server, "save_filter", {"filter": {"limit_id": "oil_temp_max",
                                                          "magnitude": {"mode": "absolute", "value": 3}}})
    assert bad["ok"] is False and bad["error"]["code"] == "INVALID_FILTER" and "note is required" in bad["error"]["message"]

    ok = rpc(registry_server, "save_filter", {"filter": {"limit_id": "oil_temp_max",
                                                         "magnitude": {"mode": "absolute", "value": 3},
                                                         "note": "sensor reads high"}})
    assert ok["ok"], ok
    assert rpc(registry_server, "delete_filter", {"id": ok["result"]["id"]})["result"]["deleted"] is True

    assert rpc(registry_server, "delete_filter", {"id": fid})["result"]["deleted"] is True
    assert "filter" not in limit_insights()[0]


def test_filter_health_review_and_rebaseline(registry_server):
    """Spec 09 Phase 4: filter_health, review_filter, rebaseline_filter."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    for day in (1, 2, 3):
        log = _flying_log_bytes(date=f"2026-01-{day:02d}", extra_header=",Fuel Press (PSI)",
                                row_extra_fn=lambda i: ",47.0" if i > _FLYING_PREAMBLE_LEN + 300 else ",44.0")
        rpc(registry_server, "import_files", {"files": [{"content_base64": base64.b64encode(log).decode(),
                                                         "filename": f"log_202601{day:02d}_120000_TEST.csv"}]})
    saved = rpc(registry_server, "save_filter", {"filter": {
        "limit_id": "fuel_press_max", "magnitude": {"mode": "absolute", "value": 0.5}, "note": "x"}})
    assert saved["ok"], saved
    fid = saved["result"]["id"]

    h = rpc(registry_server, "filter_health", {})
    assert h["ok"], h
    health = h["result"]["health"][0]
    assert health["filter_id"] == fid and health["valid"]
    assert health["status"] == "collecting"          # 3 flights, reference needs 5
    assert len(health["series"]) == 3 and all(s["in_reference"] for s in health["series"])
    assert h["result"]["attention_count"] == 0

    reviewed = rpc(registry_server, "review_filter", {"id": fid})
    assert reviewed["ok"] and reviewed["result"]["history"][-1]["action"] == "reviewed"
    rebased = rpc(registry_server, "rebaseline_filter", {"id": fid})
    assert rebased["ok"] and rebased["result"]["history"][-1]["action"] == "rebaselined"
    assert len(rebased["result"]["reference"]["flight_ids"]) == 3
    assert rpc(registry_server, "review_filter", {"id": "nope"})["error"]["code"] == "NOT_FOUND"


def test_copy_filters_between_workspaces(registry_server):
    """Spec 09 §14 acceptance 16: refused across engine models; a same-model
    copy gets a new id and a fresh reference from the target's flights."""
    source = rpc(registry_server, "create_workspace", {"name": "Source", "engine_model": "916iS"})["result"]
    log = _flying_log_bytes(extra_header=",Fuel Press (PSI)",
                            row_extra_fn=lambda i: ",47.0" if i > _FLYING_PREAMBLE_LEN + 300 else ",44.0")
    rpc(registry_server, "import_files", {"files": [{"content_base64": base64.b64encode(log).decode(),
                                                     "filename": "log_20260101_120000_TEST.csv"}]})
    src_filter = rpc(registry_server, "save_filter", {"filter": {
        "limit_id": "fuel_press_max", "magnitude": {"mode": "absolute", "value": 1.5}, "note": "sender"}})["result"]

    other = rpc(registry_server, "create_workspace", {"name": "Other engine", "engine_model": "912iS"})["result"]
    refused = rpc(registry_server, "copy_filters", {"source_workspace_id": source["id"]})
    assert refused["ok"] is False and refused["error"]["code"] == "ENGINE_MISMATCH"
    assert rpc(registry_server, "list_filters", {})["result"]["filters"] == []

    target = rpc(registry_server, "create_workspace", {"name": "Target", "engine_model": "916iS"})["result"]
    log2 = _flying_log_bytes(date="2026-02-01", extra_header=",Fuel Press (PSI)",
                             row_extra_fn=lambda i: ",47.0" if i > _FLYING_PREAMBLE_LEN + 300 else ",44.0")
    imp = rpc(registry_server, "import_files", {"files": [{"content_base64": base64.b64encode(log2).decode(),
                                                           "filename": "log_20260201_120000_TEST.csv"}]})
    target_flight = imp["result"]["results"][0]["flight_id"]
    res = rpc(registry_server, "copy_filters", {"source_workspace_id": source["id"]})
    assert res["ok"], res
    [c] = res["result"]["copied"]
    assert c["valid"] and c["filter"]["id"] != src_filter["id"]
    assert c["filter"]["magnitude"] == {"mode": "absolute", "value": 1.5} and c["filter"]["note"] == "sender"
    assert c["filter"]["reference"]["flight_ids"] == [target_flight]
    assert c["filter"]["copied_from"] == {"workspace_id": source["id"], "filter_id": src_filter["id"]}

    again = rpc(registry_server, "copy_filters", {"source_workspace_id": source["id"]})["result"]
    assert again["copied"] == [] and again["skipped"][0]["target"] == {"kind": "limit", "limit_id": "fuel_press_max"}
    assert other["id"] != target["id"]



def _ground_ecu_log(date="2026-01-01", rpm_during=2550):
    """A synthetic flight with one ENGINE ECU run on the ground at taxi
    (rpm_during) before the takeoff — a GROUND CAS event whose only miss
    against the lane-check signature is the rpm band. Scrubbed by
    construction: no real data."""
    alert = range(16, 23)   # 7 rows inside TAXI (rows 15-24), engine running, 10 kt
    return _flying_log_bytes(
        date=date,
        extra_header=",CAS Alert",
        row_extra_fn=lambda i: f",{'ENGINE ECU' if i in alert else ''}",
        rpm_override=lambda i: rpm_during if i in alert else None,
    )


def test_cas_filter_round_trip_and_journal_naming(registry_server):
    """Spec 09 v0.18: a filter on a CAS target — duration only; a magnitude
    condition is ignored (not stored); unknown cas_id is refused; the
    Journal names the target "ENGINE ECU (alert)"; the filtered event turns
    the CAS insight quiet."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    imp = rpc(registry_server, "import_files", {"files": [{"content_base64": base64.b64encode(_ground_ecu_log()).decode(),
                                                           "filename": "log_20260101_120000_TEST.csv"}]})
    assert imp["ok"], imp
    flight_id = imp["result"]["results"][0]["flight_id"]
    fa = rpc(registry_server, "get_flight", {"flight_id": flight_id})["result"]["flight_analysis"]
    cas = [e for e in fa["exceedances"] if e["source"] == "cas"]
    assert [(e["classification"], e.get("not_lane_check_reason")) for e in cas] == [("GROUND", "rpm_below_band")]

    target = {"kind": "cas", "cas_id": "ENGINE ECU"}
    draft = rpc(registry_server, "propose_filter", {"target": target})["result"]
    assert draft["target"] == target and draft["policy"]["magnitude_modes"] == []
    assert draft["suggested"] == {"duration": {"max_event_s": float(cas[0]["duration_s"])}}

    bad = rpc(registry_server, "save_filter", {"filter": {"target": {"kind": "cas", "cas_id": "OIL PRESS"},
                                                          "duration": {"max_event_s": 10}}})
    assert bad["ok"] is False and "not a classified CAS alert" in bad["error"]["message"]

    saved = rpc(registry_server, "save_filter", {"filter": {
        "target": target, "duration": {"max_event_s": 10}, "magnitude": {"mode": "absolute", "value": 1},
        "note": "taxi lane check below band"}})["result"]
    assert saved["target"] == target and "magnitude" not in saved and "limit_id" not in saved

    entry = next(e for e in rpc(registry_server, "get_journal", {})["result"]["entries"] if e["ref_id"] == saved["id"])
    assert entry["what"] == "Filter: ENGINE ECU (alert)" and entry["where"] == {"target": target}

    ins = [i for t in rpc(registry_server, "get_flight", {"flight_id": flight_id})["result"]["insight_set"]["topics"]
           if t["topic_id"] == "limit_exceedances" for i in t["insights"] if i.get("source") == "cas"]
    assert len(ins) == 1 and ins[0]["severity"] == "info" and ins[0]["filter"]["outcome"] == "suppressed"
    assert ins[0]["events"][0]["suppressed_by"] == "duration"

    listed = rpc(registry_server, "list_filters", {})["result"]["filters"]
    assert listed[0]["target_label"] == "ENGINE ECU (alert)" and listed[0]["valid"]


def _ground_and_flight_ecu_log(date: str) -> bytes:
    """Synthetic (scrubbed by construction) flight with one GROUND ENGINE ECU
    run during TAXI at 2,550 rpm and one IN_FLIGHT run in cruise."""
    taxi = range(16, 23)
    cruise = range(_FLYING_PREAMBLE_LEN + 100, _FLYING_PREAMBLE_LEN + 106)
    return _flying_log_bytes(
        date=date, extra_header=",CAS Alert",
        row_extra_fn=lambda i: f",{'ENGINE ECU' if i in taxi or i in cruise else ''}",
        rpm_override=lambda i: 2550 if i in taxi else None,
    )


def test_trends_cas_panel_from_events(registry_server):
    """Spec 12 v0.10 §3.7: a generated panel per classified CAS alert — the
    event-count metric only (event strip + frequency header; no excess
    strip) — present when the alert has events on eligible flights."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    files = []
    for day in range(1, 9):
        date = f"2026-01-{day:02d}"
        log = _ground_and_flight_ecu_log(date) if day in (7, 8) else _flying_log_bytes(
            date=date, extra_header=",CAS Alert", row_extra_fn=lambda i: ",")
        files.append({"content_base64": base64.b64encode(log).decode(), "filename": f"log_202601{day:02d}_120000_TEST.csv"})
    assert rpc(registry_server, "import_files", {"files": files})["ok"]

    panels = rpc(registry_server, "get_trends_panels", {})["result"]["panels"]
    cas = [p for p in panels if p.get("cas_id") == "ENGINE ECU"]
    assert len(cas) == 1 and cas[0]["panel"] == "cas:ENGINE ECU"
    assert [m["metric_id"] for m in cas[0]["metrics"]] == ["cas_engine_ecu_events"]

    fleet = rpc(registry_server, "get_fleet", {})["result"]
    metric = fleet["metrics"]["cas_engine_ecu_events"]
    assert [e["has_event"] for e in metric["events"]] == [False] * 6 + [True] * 2
    assert "frequency" in metric          # the panel's only change signal (G2)
    assert metric.get("shift") is None    # no excess, no shift

    flights = rpc(registry_server, "list_flights", {})["result"]
    with_events = 0
    for f in flights["flights"] if isinstance(flights, dict) else flights:
        fid = f["flight_id"]
        topics = rpc(registry_server, "get_flight", {"flight_id": fid})["result"]["insight_set"]["topics"]
        cas_ins = [i for t in topics if t["topic_id"] == "limit_exceedances" for i in t["insights"] if i.get("source") == "cas"]
        if cas_ins:
            with_events += 1
            assert [e["classification"] for e in cas_ins[0]["events"]] == ["GROUND", "IN_FLIGHT"]
            assert cas_ins[0]["events"][0]["not_lane_check_reason"] == "rpm_below_band"
    assert with_events == 2


def test_old_filters_json_migrates_to_target_shape(registry_server, tmp_path):
    """Spec 09 v0.18 §9: a pre-v0.18 record (top-level limit_id) loads as
    target {kind: "limit"} and is written back in the new shape."""
    from slingology_eis import workspace as ws_mod
    store = {"version": "1", "filters": [{
        "id": "flt_old", "limit_id": "fuel_press_max", "magnitude": {"mode": "absolute", "value": 1.5},
        "note": "sender", "reference": {"flight_ids": [], "set_at": "2026-01-01T00:00:00Z"},
        "created_at": "2026-01-01T00:00:00Z", "history": []}]}
    (tmp_path / "filters.json").write_text(json.dumps(store))
    loaded = ws_mod.load_filters(tmp_path)["filters"][0]
    assert loaded["target"] == {"kind": "limit", "limit_id": "fuel_press_max"} and "limit_id" not in loaded
    assert loaded["id"] == "flt_old" and loaded["magnitude"] == {"mode": "absolute", "value": 1.5}
    ws_mod.review_filter(tmp_path, "flt_old", 10.0)   # any save writes the store back
    on_disk = json.loads((tmp_path / "filters.json").read_text())["filters"][0]
    assert on_disk["target"] == {"kind": "limit", "limit_id": "fuel_press_max"} and "limit_id" not in on_disk


def test_exclusion_journal_entry_is_titled_with_the_log_file_name(registry_server):
    """An exclusion's Journal title is the log's file name, not the flight
    id hash — including entries written before that change (relabelled on
    read; journal.json itself is not rewritten)."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    fid = _import_oil_temp_flight(registry_server, 3, 180)
    assert rpc(registry_server, "exclude_flight", {"flight_id": fid, "reason": "test"})["ok"]
    entry = next(e for e in rpc(registry_server, "get_journal", {})["result"]["entries"] if e["kind"] == "exclusion")
    assert entry["what"] == "log_20260103_120000_TEST.csv"
    assert entry["ref_id"] == fid and entry["where"] == {"flight_id": fid}

    # An entry from before: titled with the flight id.
    from slingology_eis import workspace as ws_mod
    ws_id = rpc(registry_server, "get_active_workspace", {})["result"]["registry_entry"]["id"]
    ws_dir = ws_mod.resolve_workspaces_root() / ws_id
    store = json.loads((ws_dir / "journal.json").read_text())
    for e in store["entries"]:
        if e["kind"] == "exclusion":
            e["what"] = fid
    (ws_dir / "journal.json").write_text(json.dumps(store))
    entry = next(e for e in rpc(registry_server, "get_journal", {})["result"]["entries"] if e["kind"] == "exclusion")
    assert entry["what"] == "log_20260103_120000_TEST.csv"
    assert json.loads((ws_dir / "journal.json").read_text())["entries"][0]["what"] == fid


def test_exclusion_journal_entry_counted_effect_and_reference_changed_marker(registry_server):
    """Spec 14 §7.1 / acceptance 4, 8 — excluding a flight is a Journal
    decision with a reason and a counted effect; any OTHER flight whose
    insight verdict moved because the reference recomputed carries a
    "reference changed" marker until the exclusion is reverted. 12 near-
    identical oil-temp flights + one clear outlier: excluding the outlier
    tightens the remaining flights' own leave-one-out baseline enough
    that exactly one of them newly deviates (verified empirically, not
    hand-derived — the z-threshold math isn't this test's subject)."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    near = [178, 179, 180, 181, 182, 183, 177, 184, 180, 179, 181, 178]
    temps = near + [230]
    ids = [_import_oil_temp_flight(registry_server, i + 1, t) for i, t in enumerate(temps)]
    outlier_id = ids[-1]

    # Spec 14 §7.1 (v0.6): the dialog's preview — read-only, same count the
    # exclusion then records.
    def fleet_ids():
        return rpc(registry_server, "get_fleet", {})["result"]["flight_ids"]

    def insights(fid):
        return rpc(registry_server, "get_flight", {"flight_id": fid})["result"]["insight_set"]

    assert len(fleet_ids()) == 13
    before = {fid: insights(fid) for fid in ids}

    journal_before = rpc(registry_server, "get_journal", {})["result"]["entries"]
    preview = rpc(registry_server, "preview_reference_membership", {"flight_id": outlier_id, "action": "exclude"})
    assert preview["ok"], preview
    assert len(preview["result"]["changed_flight_ids"]) == 1
    assert rpc(registry_server, "get_journal", {})["result"]["entries"] == journal_before
    assert rpc(registry_server, "get_flight", {"flight_id": outlier_id})["result"]["reference_state"]["excluded"] is False

    excl = rpc(registry_server, "exclude_flight", {"flight_id": outlier_id, "reason": "230F is a clear outlier"})
    assert excl["ok"], excl
    assert len(fleet_ids()) == 12 and outlier_id not in fleet_ids()

    entries = rpc(registry_server, "get_journal", {})["result"]["entries"]
    entry = next(e for e in entries if e["kind"] == "exclusion" and e["ref_id"] == outlier_id)
    assert entry["reason"] == "230F is a clear outlier"
    # Live effect (Spec 14 v0.10): recomputed now, same count as the preview.
    assert {k: entry["effect"][k] for k in ("text", "zero", "short")} == {
        "text": "changes 1 verdict on other flights", "zero": False, "short": "changes 1 verdict"}

    # Editing the reason updates the one entry; the exclusion stands.
    rpc(registry_server, "update_exclusion_reason", {"flight_id": outlier_id, "reason": "sender fault on that flight"})
    exclusions = [e for e in rpc(registry_server, "get_journal", {})["result"]["entries"] if e["kind"] == "exclusion"]
    assert len(exclusions) == 1 and exclusions[0]["reason"] == "sender fault on that flight"

    marked = [fid for fid in ids[:-1] if rpc(registry_server, "get_flight", {"flight_id": fid})["result"]["reference_changes"]]
    assert len(marked) == 1
    marked_id = marked[0]
    changes = rpc(registry_server, "get_flight", {"flight_id": marked_id})["result"]["reference_changes"]
    assert changes[0]["cause_flight_id"] == outlier_id
    assert changes[0]["reason"] == "230F is a clear outlier"
    assert changes[0]["resolved"] is False

    # The Flight view header state for the excluded flight itself.
    excluded_state = rpc(registry_server, "get_flight", {"flight_id": outlier_id})["result"]["reference_state"]
    assert excluded_state == {"excluded": True, "reason": "sender fault on that flight", "eligible": True, "ineligible_reason": None}
    included_state = rpc(registry_server, "get_flight", {"flight_id": marked_id})["result"]["reference_state"]
    assert included_state == {"excluded": False, "reason": None, "eligible": True, "ineligible_reason": None}

    # The preview names the flight the exclusion actually marked, and the
    # reverse preview (Include again) names the same flight.
    assert preview["result"]["changed_flight_ids"] == [marked_id]
    back = rpc(registry_server, "preview_reference_membership", {"flight_id": outlier_id, "action": "include"})
    assert back["result"]["changed_flight_ids"] == [marked_id]

    # Include again: removes the Journal entry and resolves the marker.
    inc = rpc(registry_server, "include_flight", {"flight_id": outlier_id})
    assert inc["ok"], inc
    entries = rpc(registry_server, "get_journal", {})["result"]["entries"]
    assert not any(e["kind"] == "exclusion" for e in entries)
    assert rpc(registry_server, "get_flight", {"flight_id": marked_id})["result"]["reference_changes"] == []
    # Review R01: including again restores the 13-flight reference at once —
    # the marked flight's deviation is gone, with no manual rebuild — and an
    # explicit rebuild changes nothing.
    assert len(fleet_ids()) == 13
    assert insights(marked_id) == before[marked_id]
    fleet_now = rpc(registry_server, "get_fleet", {})["result"]
    rebuilt = rpc(registry_server, "rebuild_fleet", {})["result"]
    assert rebuilt["metrics"] == fleet_now["metrics"] and rebuilt["flight_ids"] == fleet_now["flight_ids"]


def test_apply_card_rule_edit_counted_effect_journal_entry_and_revert(registry_server):
    """Spec 14 §7.2 / acceptance 5, 10 — editing a trigger's n_min on the
    card is the exact mechanism that used to live only in the retired
    playground: Apply writes rules/active.json and a Journal entry with
    the counted effect, flights whose verdict moved carry a "rule
    changed" marker, and (Spec 14 v0.10) Revert puts the rule back to
    shipped and removes the entry."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    # 7 near-identical + 1 clear outlier = 8 flights: the outlier's own
    # leave-one-out baseline has n=7, below oil_temp_peak's shipped
    # n_min of 10 — baseline_deviation can't evaluate at all regardless
    # of how extreme the value is. Lowering n_min to 5 on the card makes
    # it evaluate, and the outlier's insight newly fires.
    near = [178, 179, 180, 181, 182, 177, 180]
    temps = near + [230]
    ids = [_import_oil_temp_flight(registry_server, i + 1, t) for i, t in enumerate(temps)]
    outlier_id = ids[-1]

    def oil_temp_insight(fid):
        iset = rpc(registry_server, "get_flight", {"flight_id": fid})["result"]["insight_set"]
        topic = next(t for t in iset["topics"] if t["topic_id"] == "oil_temp_peak")
        return [i for i in topic["insights"] if i["trigger"] == "baseline_deviation"]

    assert oil_temp_insight(outlier_id) == []  # below n_min — no comparison at all

    rules = rpc(registry_server, "get_workspace_rules", {})["result"]["rules"]
    before_topic = rules["rules"]["oil_temp_peak"]
    assert before_topic["triggers"][0]["n_min"] == 10
    new_topic = json.loads(json.dumps(before_topic))
    new_topic["triggers"][0]["n_min"] = 5

    applied = rpc(registry_server, "apply_card_rule_edit", {"topic_id": "oil_temp_peak", "topic": new_topic})
    assert applied["ok"], applied
    assert applied["result"]["changed_flight_ids"] == [outlier_id]
    assert applied["result"]["rules"]["rules"]["oil_temp_peak"]["triggers"][0]["n_min"] == 5

    # Persisted.
    on_disk = rpc(registry_server, "get_workspace_rules", {})["result"]["rules"]
    assert on_disk["rules"]["oil_temp_peak"]["triggers"][0]["n_min"] == 5
    assert len(oil_temp_insight(outlier_id)) == 1

    entries = rpc(registry_server, "get_journal", {})["result"]["entries"]
    entry = next(e for e in entries if e["kind"] == "rule_edit")
    assert entry["ref_id"] == "oil_temp_peak"
    assert entry["current"] == "baseline_deviation.n_min 5 (shipped 10)"
    assert {k: entry["effect"][k] for k in ("text", "zero", "short")} == {
        "text": "adds 1 insight on 1 flight compared with shipped", "zero": False, "short": "+1 insight · 1 flight"}

    changes = rpc(registry_server, "get_flight", {"flight_id": outlier_id})["result"]["reference_changes"]
    assert len(changes) == 1
    assert changes[0]["cause_kind"] == "rule_edit"
    assert changes[0]["cause_topic_id"] == "oil_temp_peak"

    # Revert: back to shipped; the entry is gone.
    reverted = rpc(registry_server, "revert_rule_edit", {"entry_id": entry["id"]})
    assert reverted["ok"], reverted
    assert reverted["result"]["rules"]["rules"]["oil_temp_peak"]["triggers"][0]["n_min"] == 10
    assert oil_temp_insight(outlier_id) == []
    entries = rpc(registry_server, "get_journal", {})["result"]["entries"]
    assert not any(e["kind"] == "rule_edit" for e in entries)
    assert rpc(registry_server, "get_flight", {"flight_id": outlier_id})["result"]["reference_changes"] == []


def test_rule_edit_reedit_updates_one_entry_and_reset_to_shipped_removes_it(registry_server):
    """Spec 14 v0.10 §6: two edits to the same topic are one entry with
    the latest values; an edit back to the shipped value (Reset to
    shipped, then Apply) removes it."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    _import_oil_temp_flight(registry_server, 1, 180)

    topic = rpc(registry_server, "get_workspace_rules", {})["result"]["rules"]["rules"]["oil_temp_peak"]
    first_edit = json.loads(json.dumps(topic)); first_edit["triggers"][0]["n_min"] = 7
    first = rpc(registry_server, "apply_card_rule_edit", {"topic_id": "oil_temp_peak", "topic": first_edit})["result"]
    second_edit = json.loads(json.dumps(first_edit)); second_edit["triggers"][0]["n_min"] = 5
    second = rpc(registry_server, "apply_card_rule_edit", {"topic_id": "oil_temp_peak", "topic": second_edit})["result"]
    assert first["journal_entry"]["id"] == second["journal_entry"]["id"]

    rule_entries = [e for e in rpc(registry_server, "get_journal", {})["result"]["entries"] if e["kind"] == "rule_edit"]
    assert len(rule_entries) == 1
    assert rule_entries[0]["current"] == "baseline_deviation.n_min 5 (shipped 10)"
    assert rule_entries[0]["updated_at"] >= rule_entries[0]["created_at"]

    rpc(registry_server, "apply_card_rule_edit", {"topic_id": "oil_temp_peak", "topic": topic})
    assert not any(e["kind"] == "rule_edit" for e in rpc(registry_server, "get_journal", {})["result"]["entries"])


def test_apply_card_rule_edit_classifies_enable_toggle_as_disabled_topic(registry_server):
    """Spec 14 §7.3 / §8 — the enabled flag going true -> false on a topic
    card is Spec 11's disable-topic silencing level; it gets its own
    Journal kind. Removing it from Journal turns the topic back on."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    _import_oil_temp_flight(registry_server, 1, 180)

    rules = rpc(registry_server, "get_workspace_rules", {})["result"]["rules"]
    topic = rules["rules"]["oil_temp_peak"]
    assert topic["enabled"] is True
    disabled_topic = {**topic, "enabled": False}

    applied = rpc(registry_server, "apply_card_rule_edit", {"topic_id": "oil_temp_peak", "topic": disabled_topic})
    assert applied["ok"], applied

    entries = rpc(registry_server, "get_journal", {})["result"]["entries"]
    entry = next(e for e in entries if e["ref_id"] == "oil_temp_peak")
    assert entry["kind"] == "disabled_topic"
    assert entry["current"] == "off (shipped: on)"
    assert entry["effect"]["text"].startswith(("removing", "currently removes nothing"))

    on_disk = rpc(registry_server, "get_workspace_rules", {})["result"]["rules"]
    assert on_disk["rules"]["oil_temp_peak"]["enabled"] is False

    reverted = rpc(registry_server, "revert_rule_edit", {"entry_id": entry["id"]})
    assert reverted["ok"], reverted
    assert reverted["result"]["rules"]["rules"]["oil_temp_peak"]["enabled"] is True
    entries = rpc(registry_server, "get_journal", {})["result"]["entries"]
    assert not any(e["ref_id"] == "oil_temp_peak" for e in entries)


def test_enable_from_collapsed_card_removes_the_disabled_topic_entry(registry_server):
    """Spec 14 §7.3 (v0.5) / criterion 17 — a disabled topic still has a
    (collapsed) card: get_flight returns its result with enabled: false
    and no analysis. Enable goes through the same apply RPC, re-enables
    the topic and removes the disabled_topic entry (Spec 14 v0.10)."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    flight_id = _import_oil_temp_flight(registry_server, 1, 180)

    topic = rpc(registry_server, "get_workspace_rules", {})["result"]["rules"]["rules"]["oil_temp_peak"]
    disabled = rpc(registry_server, "apply_card_rule_edit", {"topic_id": "oil_temp_peak", "topic": {**topic, "enabled": False}})
    disable_entry = disabled["result"]["journal_entry"]

    iset = rpc(registry_server, "get_flight", {"flight_id": flight_id})["result"]["insight_set"]
    card = next(t for t in iset["topics"] if t["topic_id"] == "oil_temp_peak")
    assert card["enabled"] is False and card["analysis"]["text"] == "" and card["insights"] == []

    enabled = rpc(registry_server, "apply_card_rule_edit", {"topic_id": "oil_temp_peak", "topic": {**topic, "enabled": True}})
    assert enabled["ok"], enabled
    assert enabled["result"]["journal_entry"] is None
    assert enabled["result"]["rules"]["rules"]["oil_temp_peak"]["enabled"] is True
    assert disable_entry["kind"] == "disabled_topic"

    entries = [e for e in rpc(registry_server, "get_journal", {})["result"]["entries"] if e["ref_id"] == "oil_temp_peak"]
    assert entries == []


def test_apply_card_rule_edit_plain_value_change_stays_rule_edit(registry_server):
    """A trigger-value edit with no change to `enabled` keeps the
    existing "rule_edit" kind."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    _import_oil_temp_flight(registry_server, 1, 180)

    rules = rpc(registry_server, "get_workspace_rules", {})["result"]["rules"]
    topic = rules["rules"]["oil_temp_peak"]
    edited = json.loads(json.dumps(topic))
    edited["triggers"][0]["n_min"] = 7

    applied = rpc(registry_server, "apply_card_rule_edit", {"topic_id": "oil_temp_peak", "topic": edited})
    assert applied["ok"], applied
    entries = rpc(registry_server, "get_journal", {})["result"]["entries"]
    entry = next(e for e in entries if e["ref_id"] == "oil_temp_peak")
    assert entry["kind"] == "rule_edit"


def test_tail_number_grouping_is_a_workspace_definition_not_a_journal_entry(registry_server):
    """Spec 14 §7.5 (v0.13): grouping tail numbers as one aircraft is a
    workspace definition — shown where it is defined, not in Journal, and
    (with no Settings changelog) recorded nowhere else."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    settings = rpc(registry_server, "get_workspace_settings", {})["result"]
    saved = rpc(registry_server, "save_workspace_settings",
                {"settings": {**settings, "aircraft_aliases": [["N117ZS", "N117Z"]]}})
    assert saved["ok"], saved
    assert rpc(registry_server, "get_workspace_settings", {})["result"]["aircraft_aliases"] == [["N117ZS", "N117Z"]]
    assert rpc(registry_server, "get_journal", {})["result"]["entries"] == []


def test_sync_discovers_then_analyses_on_consent(registry_server, tmp_path):
    """Spec 03 v0.17 §5.1 — Sync asks before it analyses. A discovery scan
    (analyze: false) analyses nothing and reports what's waiting; the table
    shows new logs as Needs analysis (date from the file name, no results)
    and stale flights as Needs re-analysis; analysis can then be run for
    one log, one flight, or everything."""
    rpc(registry_server, "create_workspace", {"name": "N117ZS", "engine_model": "916iS"})
    folder = tmp_path / "logs"
    folder.mkdir()
    for day in (1, 2):
        (folder / f"log_202601{day:02d}_120000_TEST.csv").write_bytes(_flying_log_bytes(date=f"2026-01-{day:02d}"))
    assert rpc(registry_server, "add_log_folder", {"path": str(folder)})["ok"]

    found = rpc(registry_server, "scan_workspace", {"analyze": False})["result"]
    assert found["new_flight_ids"] == [] and len(found["pending_new_logs"]) == 2
    rows = rpc(registry_server, "list_flights_with_status", {})["result"]["rows"]
    assert sorted((r["status"], r["date"], r["insight_count"]) for r in rows) == [
        ("needs_analysis", "2026-01-01", None), ("needs_analysis", "2026-01-02", None)]

    # One log only.
    first_key = next(p["source_key"] for p in found["pending_new_logs"] if p["filename"].startswith("log_20260101"))
    one = rpc(registry_server, "scan_workspace", {"source_keys": [first_key]})["result"]
    assert len(one["new_flight_ids"]) == 1 and len(one["pending_new_logs"]) == 1
    statuses = sorted(r["status"] for r in rpc(registry_server, "list_flights_with_status", {})["result"]["rows"])
    assert statuses == ["analyzed", "needs_analysis"]

    # Everything.
    rest = rpc(registry_server, "scan_workspace", {})["result"]
    assert len(rest["new_flight_ids"]) == 1 and rest["pending_new_logs"] == []
    assert rpc(registry_server, "scan_workspace", {"analyze": False})["result"]["pending_new_logs"] == []

    # A flight analysed by an older engine: Needs re-analysis, until re-analysed.
    from slingology_eis import workspace as ws_mod
    ws_id = rpc(registry_server, "get_active_workspace", {})["result"]["registry_entry"]["id"]
    ws_dir = ws_mod.resolve_workspaces_root() / ws_id
    fid = one["new_flight_ids"][0]
    f = ws_dir / "flights" / fid / "analysis.json"
    doc = json.loads(f.read_text())
    doc["provenance"]["engine_version"] = "0.0.0"
    f.write_text(json.dumps(doc))
    rows = {r["flight_id"]: r for r in rpc(registry_server, "list_flights_with_status", {})["result"]["rows"]}
    assert rows[fid]["status"] == "needs_reanalysis" and rows[fid]["insight_count"] is not None
    assert rpc(registry_server, "scan_workspace", {"analyze": False})["result"]["pending_reanalysis_flight_ids"] == [fid]
    done = rpc(registry_server, "scan_workspace", {"flight_ids": [fid]})["result"]
    assert done["reanalyzed_flight_ids"] == [fid]
    assert all(r["status"] == "analyzed" for r in rpc(registry_server, "list_flights_with_status", {})["result"]["rows"])


# ── Log channels (Spec 01 v0.23 §6.5, Spec 14 v0.14 §5.3) ─────────────────

def _axis_flying_log_bytes(analog7=lambda i: 3.0) -> bytes:
    """A Garmin AXIS export of the same synthetic flight, at 1 s, with a
    general-purpose analog 7 input."""
    meta = '#airframe_info, log_version="1.04", Product="AXIS", tail_number="N999XX"\n'
    units = "#yyyy-mm-dd,hh:mm:ss,+/-hh:mm,rotations per minute,knots,feet,feet per minute,gallons per hour,hour,float\n"
    header = ("localDate,localTime,utcOffset,engine1RevolutionsPerMinute,indicatedAirspeed,"
              "indicatedBarometricAltitude,verticalSpeed,engine1FuelFlow,e1TachTime,engine1GeneralPurposeAnalog7\n")
    lines = [f"2026-10-14,12:{i // 60:02d}:{i % 60:02d},+00:00,{rpm},{ias},{alt},{vs},6.5,119.6,{analog7(i)}\n"
             for i, (rpm, ias, alt, vs) in enumerate(_flying_rows())]
    return (meta + units + header + "".join(lines)).encode("utf-8")


def test_log_channel_assignment_round_trip(registry_server):
    """Unassigned by default; assigning analog 7 → CO ppm is a changed
    setting with a Journal entry, marks the AXIS flight for re-analysis,
    and after Sync the flight carries co_ppm; Reset clears it all."""
    rpc(registry_server, "create_workspace", {"name": "AXIS", "engine_model": "916iS"})
    imported = rpc(registry_server, "import_files", {"files": [
        {"content_base64": base64.b64encode(_axis_flying_log_bytes(lambda i: 2.0 + i % 5)).decode(), "filename": "axis.csv"},
        {"content_base64": base64.b64encode(_flying_log_bytes()).decode(), "filename": "log_20260101_120000_TEST.csv"},
    ]})
    assert imported["ok"], imported
    axis_id = imported["result"]["results"][0]["flight_id"]
    # An uploaded log's Source names its format (Spec 03 v0.22 §5.1).
    formats = {r["filename"]: r.get("source_format") for r in rpc(registry_server, "list_flights_with_status", {})["result"]["rows"]}
    assert formats == {"axis.csv": "axis", "log_20260101_120000_TEST.csv": "g3x_direct"}

    rows = {r["raw"]: r for r in rpc(registry_server, "get_log_channels", {})["result"]["channels"]}
    assert list(rows) == ["gp_analog_7"]
    a7 = rows["gp_analog_7"]
    assert a7["assignment"] is None and a7["sources"] == ["AXIS card"] and a7["flights"] == 1
    assert (a7["min"], a7["max"]) == (2.0, 6.0)
    offered = {o["channel"] for o in a7["options"]}
    assert "co_ppm" in offered and "rpm" not in offered and "ias_kt" not in offered

    # A channel the source logs natively can't be an assignment target.
    bad = rpc(registry_server, "set_channel_assignment", {"raw": "gp_analog_7", "target": "rpm"})
    assert not bad["ok"]

    done = rpc(registry_server, "set_channel_assignment", {"raw": "gp_analog_7", "target": "co_ppm"})
    assert done["ok"], done
    assert done["result"]["channels"][0]["assignment"]["channel"] == "co_ppm"
    changed = rpc(registry_server, "list_changed_settings", {})["result"]["settings"]
    assert [c["ref_id"] for c in changed] == ["channel_assignment:gp_analog_7"]
    assert changed[0]["shipped"] == "Not assigned"
    entry, = [e for e in rpc(registry_server, "get_journal", {})["result"]["entries"] if e["kind"] == "changed_setting"]
    assert entry["what"] == "Log channels — analog 7 is CO ppm (AXIS card)"
    assert entry["where"]["tab"] == "engine"
    assert entry["effect"]["text"] == "names analog 7 CO ppm on 1 flight once re-analysed"

    # Only the AXIS flight waits for re-analysis; Sync applies the assignment.
    pending = rpc(registry_server, "scan_workspace", {"analyze": False})["result"]["pending_reanalysis_flight_ids"]
    assert pending == [axis_id]
    rpc(registry_server, "scan_workspace", {})
    fa = rpc(registry_server, "get_flight", {"flight_id": axis_id})["result"]["flight_analysis"]
    assert "co_ppm" in fa["available_channels"]
    assert fa["provenance"]["channel_assignments"] == {"gp_analog_7": "co_ppm"}
    entry, = [e for e in rpc(registry_server, "get_journal", {})["result"]["entries"] if e["kind"] == "changed_setting"]
    assert entry["effect"]["text"] == "names analog 7 CO ppm on 1 flight"

    reset = rpc(registry_server, "reset_setting", {"ref_id": "channel_assignment:gp_analog_7"})
    assert reset["ok"], reset
    assert rpc(registry_server, "list_changed_settings", {})["result"]["settings"] == []
    assert not [e for e in rpc(registry_server, "get_journal", {})["result"]["entries"] if e["kind"] == "changed_setting"]
    assert rpc(registry_server, "scan_workspace", {"analyze": False})["result"]["pending_reanalysis_flight_ids"] == [axis_id]


def test_log_channel_ignore_value(registry_server):
    """Spec 14 v0.15 §5.3: an assignment may mark one value as not a
    reading — missing under the assigned name, a changed setting naming
    it, and the flight re-analysed with it."""
    rpc(registry_server, "create_workspace", {"name": "AXIS", "engine_model": "916iS"})
    axis = _axis_flying_log_bytes(lambda i: 254.0 if i < 20 else 2.0 + i % 5)
    fid = rpc(registry_server, "import_files", {"files": [
        {"content_base64": base64.b64encode(axis).decode(), "filename": "axis.csv"}]})["result"]["results"][0]["flight_id"]
    bad = rpc(registry_server, "set_channel_assignment", {"raw": "gp_analog_7", "target": "co_ppm", "ignore_value": "x"})
    assert not bad["ok"] and bad["error"]["code"] == "BAD_PARAMS"
    done = rpc(registry_server, "set_channel_assignment", {"raw": "gp_analog_7", "target": "co_ppm", "ignore_value": 254})
    assert done["ok"], done
    assert done["result"]["channels"][0]["assignment"]["ignore_value"] == 254
    changed, = rpc(registry_server, "list_changed_settings", {})["result"]["settings"]
    assert changed["current"] == "CO ppm, 254 is not a reading"
    entry, = [e for e in rpc(registry_server, "get_journal", {})["result"]["entries"] if e["kind"] == "changed_setting"]
    assert entry["what"] == "Log channels — analog 7 is CO ppm, 254 is not a reading (AXIS card)"
    rpc(registry_server, "scan_workspace", {})
    fa = rpc(registry_server, "get_flight", {"flight_id": fid})["result"]["flight_analysis"]
    assert fa["provenance"]["channel_assignments"] == {"gp_analog_7": {"channel": "co_ppm", "ignore_value": 254}}
    series = rpc(registry_server, "get_flight_series", {"flight_id": fid, "channels": ["co_ppm", "gp_analog_7"]})["result"]
    assert max(p[1] for p in series["co_ppm"] if p[1] is not None) == 6
    assert max(p[1] for p in series["gp_analog_7"] if p[1] is not None) == 254
    # Clearing the ignore value keeps the assignment.
    again = rpc(registry_server, "set_channel_assignment", {"raw": "gp_analog_7", "target": "co_ppm", "ignore_value": None})
    assert again["result"]["channels"][0]["assignment"]["ignore_value"] is None


def _al_flying_log_bytes(boot_s: int = 40) -> bytes:
    """A Garmin Pilot aircraft log of the same synthetic flight, opening
    `boot_s` seconds before it at avionics boot (Spec 01 v0.25 §6.5)."""
    meta = "#hobbsOut=,hobbsIn=,tach1Out=119.6,tach1In=119.9,tach2Out=,tach2In=,\n"
    units = "#YYYY-MM-DDThh:mm:ss.sssZ,yyyy-mm-dd,hh:mm:ss,+/-hh:mm,rotations per minute,knots,feet,feet per minute,gallons per hour,hour,float\n"
    header = ("timestamp,localDate,localTime,utcOffset,engine1RevolutionsPerMinute,indicatedAirspeed,"
              "indicatedBarometricAltitude,verticalSpeed,engine1FuelFlow,e1TachTime,engine1GeneralPurposeAnalog7\n")
    rows = [(0, 0, 100.0, 0)] * boot_s + _flying_rows()
    t0 = datetime(2026, 10, 14, 12, 0, 0) - timedelta(seconds=boot_s)   # the SD-card log opens at 12:00:00
    lines = []
    for i, (rpm, ias, alt, vs) in enumerate(rows):
        t = (t0 + timedelta(seconds=i)).strftime("%Y-%m-%dT%H:%M:%S")
        lines.append(f"{t}.250Z,2026-10-14,00:00:00,+00:00,{rpm},{ias},{alt},{vs},6.5,119.6,3.0\n")
    return (meta + units + header + "".join(lines)).encode("utf-8")


def test_uploaded_sd_card_and_aircraft_log_merge(registry_server):
    """Spec 02 v0.16 §5.7: the two AXIS logs of one flight, uploaded one
    after the other, are one flight with two imports; the aircraft log is
    the analysed source and Flights names the other as "also"."""
    rpc(registry_server, "create_workspace", {"name": "AXIS", "engine_model": "916iS"})
    first = rpc(registry_server, "import_files", {"files": [
        {"content_base64": base64.b64encode(_axis_flying_log_bytes()).decode(), "filename": "sd.csv"}]})["result"]
    fid = first["results"][0]["flight_id"]
    second = rpc(registry_server, "import_files", {"files": [
        {"content_base64": base64.b64encode(_al_flying_log_bytes()).decode(),
         "filename": "aircraft-log-N999XX-2026-10-14T115920.csv"}]})["result"]
    assert second["results"][0]["classification"] == "merged" and second["results"][0]["flight_id"] == fid
    assert second["flight_count"] == 1
    row, = rpc(registry_server, "list_flights_with_status", {})["result"]["rows"]
    assert row["flight_id"] == fid and row["source_format"] == "aircraft_log"
    assert row["also_source_formats"] == ["axis"] and row["filename"] == "aircraft-log-N999XX-2026-10-14T115920.csv"
    fa = rpc(registry_server, "get_flight", {"flight_id": fid})["result"]["flight_analysis"]
    assert fa["flight_id"] == fid and fa["header"]["start_utc"] == "2026-10-14T11:59:20"


# ── The host and its transports (Spec 04 v0.4 §9.1, §9.5) ─────────────────

def test_get_capabilities(server):
    d = rpc(server, "get_capabilities", {})
    assert d["ok"], d
    caps = d["result"]
    from slingology_eis import __version__
    assert caps["host"] == "server" and caps["engine_version"] == __version__ and caps["host_version"] == __version__
    # Spec 14 v0.27: `slingology-eis serve` says it is the local server.
    assert caps["runtime"] == "local_server"
    assert caps["features"] == {"engine_status_bit": True, "data_location": True, "add_folder_by_path": True, "choose_folder": False,
                                "persistent_storage_status": False, "download_url": True, "folder_watching": False,
                                "research": True, "investigations": True, "documents": True,
                                # Spec 16 D17: the website offers the move; a server receives it.
                                "move_workspace": False,
                                # Spec 16 S6: a server host under Pyodide has no worker processes.
                                "bench": not isinstance(server, NodeHost),
                                # Spec 17: Drive sync needs the server's own network access.
                                "drive_sync": not isinstance(server, NodeHost), "drive_browser_sign_in": False}


def test_dispatcher_errors_have_distinct_codes(registry_server):
    unknown = rpc(registry_server, "no_such_op", {})
    no_workspace = rpc(registry_server, "scan_workspace", {})
    assert not unknown["ok"] and unknown["error"]["code"] == "UNKNOWN_OP"
    assert not no_workspace["ok"] and no_workspace["error"]["code"] == "NO_ACTIVE_WORKSPACE"
    assert unknown["request_id"] == "r-1"
    # Reserved for mode-specific operations called in the wrong host (§9.5).
    assert {"UNKNOWN_OP", "NO_ACTIVE_WORKSPACE", "UNSUPPORTED_IN_HOST"} <= set(host.ERROR_CODES)


def test_host_and_http_transport_stay_apart():
    """The host knows nothing about HTTP; server.py holds no operations and
    reaches the workspace layer only through the host."""
    import ast
    import inspect
    from slingology_eis import server as srv

    def imported(mod):
        tree = ast.parse(inspect.getsource(mod))
        names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                names.add(("." * n.level) + (n.module or ""))
                names |= {a.name for a in n.names}
        return names

    assert not {"http.server", "http", "urllib", "base64", "socketserver"} & imported(host)
    assert not {"workspace", ".workspace", "operations", ".operations", "filters", ".filters"} & imported(srv)
    assert not [n for n in dir(srv) if n.startswith("op_")]


def test_scan_progress_goes_through_the_transports_emit_progress(isolated_packaged_home, tmp_path):
    """Spec 04 D5: the host reports progress through the transport's
    emit_progress; it doesn't keep the polling store itself."""
    updates = []
    ctx = host.new_context(log_sources=DISK, emit_progress=lambda stream, u: updates.append((stream, u)),
                           deliver_file=lambda p, n: "unused")
    host.dispatch("create_workspace", {"name": "P", "engine_model": "916iS"}, ctx)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "log_20260101_120000_TEST.csv").write_bytes(_flying_log_bytes())
    host.dispatch("add_log_folder", {"path": str(logs)}, ctx)
    host.dispatch("scan_workspace", {}, ctx)
    assert {s for s, _ in updates} == {"scan"}
    assert updates[0][1] == {"active": True, "phase": "starting"} and updates[-1][1] == {"active": False}
    assert any(u.get("active") and u.get("phase") != "starting" for _, u in updates)   # per-log updates
    assert "scan_progress" not in ctx and not ctx["running"]


def test_get_storage_usage_walks_the_data_root(registry_server):
    empty = rpc(registry_server, "get_storage_usage", {})["result"]
    assert empty["workspace_count"] == 0 and empty["workspaces"] == []
    rpc(registry_server, "create_workspace", {"name": "One", "engine_model": "916iS"})
    rpc(registry_server, "import_files", {"files": [{"content_base64": base64.b64encode(_flying_log_bytes()).decode(),
                                                      "filename": "log_20260101_120000_TEST.csv"}]})
    got = rpc(registry_server, "get_storage_usage", {})["result"]
    one, = got["workspaces"]
    assert one["name"] == "One" and one["bytes"] > len(_flying_log_bytes())     # the log copy plus its analysis
    assert got["total_bytes"] == one["bytes"] + got["other_bytes"] and got["other_bytes"] > 0   # registry, settings


def test_the_server_answers_runtime_json_for_itself(tmp_path):
    """Spec 04 §9.5: the page fetches runtime.json first; a server says it
    is the server, whatever a static build left beside the UI."""
    httpd = build_server(logs_dir=None, workspace_dir=str(tmp_path), port=0, quiet=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_port}/runtime.json", timeout=10) as r:
            assert json.loads(r.read()) == {"host": "server"}
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_the_capabilities_say_which_app_is_running(tmp_path, isolated_packaged_home):
    """Spec 14 v0.27: the page, a local server, or the server Claude Desktop's
    extension started — the app shows which."""
    from slingology_eis import host
    from slingology_eis.log_sources import DISK
    httpd = build_server(logs_dir=None, workspace_dir=str(tmp_path), port=0, quiet=True, launched_by="claude_desktop")
    try:
        assert host.op_get_capabilities({}, httpd.slingology_ctx)["runtime"] == "claude_desktop"
    finally:
        httpd.server_close()
    assert host.op_get_capabilities({}, host.new_context(log_sources=DISK, host="browser"))["runtime"] == "browser"
