"""
Drive sync, Part 2 (Spec 04 v1.3, Spec 17 §5, §10): the Drive-backed
LogSource — listing restricted to a workspace's logs, lazy one-log reads
kept once fetched, fingerprint checked, offline behaviour — and parity: a
workspace read through the Drive pool gives the same analyses, source
records and export documents as the same logs read from disk. Against a
folder that stands in for Drive; no Google credentials anywhere.

The fixtures here (a stand-in Drive, machines with their own data roots
and configuration folders) are shared with test_drive_sync.py.
"""
import os
from contextlib import contextmanager
from pathlib import Path

import pytest

from slingology_eis import data_location, host
from slingology_eis import workspace as ws
from slingology_eis import workspace_export as wx
from slingology_eis.drive import aircraft_sync, connect
from slingology_eis.drive import layout as ds
from slingology_eis.drive.backend import FolderDriveBackend
from slingology_eis.drive.source import APP_FILENAME, APP_KIND, APP_SOURCE_KEY, POOL_FOLDER_ID, DriveLogSource
from slingology_eis.loader import source_key
from slingology_eis.log_sources import DISK, DiskLogSource, LogUnavailable

from ..conftest import LOGS_DIR, requires_flight_logs
from .test_log_sources import _flight, _normalised


# ── Fixtures ────────────────────────────────────────────────────────────────

@pytest.fixture
def drive(tmp_path):
    """One stand-in Drive, shared by every machine in the test."""
    b = FolderDriveBackend(tmp_path / "drive")
    connect.set_backend_factory(lambda: b)
    ds.forget_layouts()
    aircraft_sync.forget_roots()
    yield b
    connect.set_backend_factory(None)
    ds.forget_layouts()
    aircraft_sync.forget_roots()


class Machine:
    """One computer: its own data root and its own configuration folder
    (token file). Operations run with this machine's folders in effect."""

    def __init__(self, name: str, tmp_path: Path, monkeypatch):
        self.root = tmp_path / name / "SlingologyEIS"
        self.cfg = tmp_path / name / "config"
        self.root.mkdir(parents=True)
        self.cfg.mkdir(parents=True)
        monkeypatch.setattr(data_location, "_PACKAGED_HOME", self.root)
        monkeypatch.setattr(data_location, "config_dir", lambda: self.cfg)
        with self.active():
            self.ctx = host.new_context(log_sources=DISK, emit_progress=lambda s, u: None,
                                        deliver_file=lambda p, n: str(p))
        self.ctx["drive_push_delay_s"] = 3600      # pushes are flushed explicitly unless a test says otherwise

    @contextmanager
    def active(self):
        old_home, old_cfg = data_location._PACKAGED_HOME, data_location.config_dir
        data_location._PACKAGED_HOME = self.root
        data_location.config_dir = lambda: self.cfg
        try:
            yield
        finally:
            data_location._PACKAGED_HOME, data_location.config_dir = old_home, old_cfg

    def call(self, op, params=None):
        with self.active():
            return host.dispatch(op, params or {}, self.ctx)

    def reply(self, op, params=None):
        with self.active():
            return host.reply({"op": op, "params": params or {}}, self.ctx)

    @property
    def ws_dir(self) -> Path:
        return self.ctx["workspace_dir"]

    def flush(self):
        with self.active():
            host.drive_on_close(self.ctx)


@pytest.fixture
def machines(tmp_path, monkeypatch, drive):
    return lambda name: Machine(name, tmp_path, monkeypatch)


# ── The Drive LogSource (Spec 04 v1.2) ──────────────────────────────────────

def _upload(b, lay, name: str, data: bytes) -> str:
    sk = source_key(data)
    b.create_file(f"{sk}.csv", lay.logs_id, data, {APP_KIND: "log", APP_SOURCE_KEY: sk, APP_FILENAME: name})
    return sk


def test_drive_source_lists_its_keys_reads_lazily_and_keeps_what_it_fetched(drive, tmp_path):
    lay = ds.layout(drive)
    k1 = _upload(drive, lay, "log_20260101_120000_TEST.csv", _flight(1))
    k2 = _upload(drive, lay, "log_20260102_120000_TEST.csv", _flight(2))
    src = DriveLogSource(lambda: drive, ds.pool_id, tmp_path / "cache", keys={k1})
    listing = src.list()
    assert [e.relative_path for e in listing] == [f"{k1}/log_20260101_120000_TEST.csv"]
    assert listing[0].name == "log_20260101_120000_TEST.csv"            # the log's own name
    assert drive.downloads == []                                        # listing reads nothing
    assert src.read(listing[0].relative_path) == _flight(1)
    assert len(drive.downloads) == 1
    assert src.read(listing[0].relative_path) == _flight(1)
    assert len(drive.downloads) == 1                                    # kept, not fetched again
    with pytest.raises(LogUnavailable):
        src.read(f"{k2}/log_20260102_120000_TEST.csv")                  # not this workspace's log
    drive.offline = True
    assert src.list() is None                                           # unreachable, not empty
    assert src.read(listing[0].relative_path) == _flight(1)             # a kept log reads offline


def test_a_pool_copy_that_doesnt_match_its_fingerprint_is_refused(drive, tmp_path):
    lay = ds.layout(drive)
    real = source_key(_flight(1))
    drive.create_file(f"{real}.csv", lay.logs_id, _flight(2), {APP_KIND: "log", APP_SOURCE_KEY: real,
                                                               APP_FILENAME: "x.csv"})
    src = DriveLogSource(lambda: drive, ds.pool_id, tmp_path / "cache")
    with pytest.raises(LogUnavailable, match="fingerprint"):
        src.read(f"{real}/x.csv")
    assert not (tmp_path / "cache" / f"{real}.csv").exists()


# ── Parity: the Drive pool vs the same logs on disk (Part 2) ────────────────

def _scan_and_export(m: Machine, folder: Path, kind: str, names: dict, out: Path) -> dict:
    wid = m.call("create_workspace", {"name": kind, "engine_model": "916iS"})["id"]
    if kind == "Disk":
        m.call("add_log_folder", {"path": str(folder)})
    else:
        m.call("register_log_folder", {"name": str(folder), "folder_id": POOL_FOLDER_ID})
    m.call("scan_workspace", {})
    with m.active():
        res = wx.export_workspace(m.ws_dir, out, include_logs=False, sources=m.ctx["log_sources"])
    contents = wx.read_export(res.path)
    docs = _normalised({"(workspace)": contents.workspace, **contents.documents},
                       {wid: "WS", kind: "NAME", **(names if kind == "Drive" else {})})
    docs["(flight count)"] = len(m.call("list_flights_with_status")["rows"])
    docs["(analyses)"] = {fid: (m.ws_dir / "flights" / fid / "analysis.json").read_text()
                          for fid in ws.list_flight_ids(m.ws_dir) if (m.ws_dir / "flights" / fid / "analysis.json").exists()}
    # Source records: the same imports, fingerprints, names and sizes; only
    # where the log sits (folder, path) and its modified time are the source's own.
    where = ("log_folder_path", "relative_path", "imported_at", "mtime_ms")
    docs["(sources)"] = {fid: {**{k: v for k, v in ws.load_sources(m.ws_dir, fid).to_dict().items() if k != "imports"},
                               "imports": [{k: v for k, v in i.items() if k not in where}
                                           for i in ws.load_sources(m.ws_dir, fid).to_dict()["imports"]]}
                         for fid in ws.list_flight_ids(m.ws_dir)}
    return docs


def _assert_drive_parity(folder: Path, tmp_path: Path, machines, drive) -> dict:
    lay = ds.layout(drive)
    names = {}
    for e in DiskLogSource(str(folder)).list():
        sk = _upload(drive, lay, e.name, (folder / e.relative_path).read_bytes())
        names[f"{sk}/{e.name}"] = e.relative_path
    disk = _scan_and_export(machines("disk"), folder, "Disk", names, tmp_path / "out-disk")
    via_drive = _scan_and_export(machines("drive"), folder, "Drive", names, tmp_path / "out-drive")
    assert sorted(disk) == sorted(via_drive)
    for doc in disk:
        assert disk[doc] == via_drive[doc], doc
    return disk


def test_parity_synthetic(drive, machines, tmp_path):
    folder = tmp_path / "logs"
    (folder / "sub").mkdir(parents=True)
    for d in range(1, 4):
        (folder / f"log_202601{d:02d}_120000_TEST.csv").write_bytes(_flight(d))
    (folder / "sub" / "log_20260104_120000_TEST.csv").write_bytes(_flight(4))
    (folder / "log_20260105_120000_TEST.csv").write_bytes(b"not a log\n")       # unreadable
    docs = _assert_drive_parity(folder, tmp_path, machines, drive)
    assert docs["(flight count)"] == 4 + 1 and len(docs["(analyses)"]) == 4


@requires_flight_logs
def test_parity_real_logs(drive, machines, tmp_path):
    """The slice of the real set test_log_sources uses: SD/Garmin Pilot
    duplicates of one flight, ground sessions, an AXIS log."""
    folder = tmp_path / "logs"
    folder.mkdir()
    picks = sorted(LOGS_DIR.glob("log_202604*.csv"))[:12] + sorted(LOGS_DIR.glob("c6df2e24-*.csv")) \
        + sorted(LOGS_DIR.glob("e5d43072-*.csv"))
    for p in picks:
        os.symlink(p.resolve(), folder / p.name)
    docs = _assert_drive_parity(folder, tmp_path, machines, drive)
    assert docs["(flight count)"] >= 5 and len(docs["(analyses)"]) >= 5
