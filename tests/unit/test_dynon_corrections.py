"""Stage B corrections B01–B06 (issue #2 review). Synthetic logs only."""
from __future__ import annotations

import pytest

from slingology_eis import cli, exclusions as X, host, loader as L, workspace as ws
from slingology_eis.limits import load_engine_config
from slingology_eis.log_sources import DiskLogSource

from .test_dynon_loader import NAME, _csv, _flight, _session
from .test_server import _flying_log_bytes, isolated_packaged_home  # noqa: F401

LATER = NAME.replace("12-12", "12-13")


@pytest.fixture
def folder(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    reg, root = tmp_path / "registry.json", tmp_path / "workspaces"
    d = root / ws.create_workspace(reg, root, "test", "912iS").id
    ws.add_log_folder(d, str(logs), reg)
    return d, reg, logs


def _cli_analyses(logs, workspace_dir=None):
    return cli._load_flight_analyses(logs, load_engine_config("912iS"), "912iS", True, workspace_dir)


# ── B01: one recording downloaded partially and completely is one flight ─────

def test_b01_the_cli_keeps_the_complete_download_once(tmp_path):
    rows = _flight()
    (tmp_path / NAME).write_bytes(_csv(rows[:-160]))        # downloaded before shutdown
    (tmp_path / LATER).write_bytes(_csv(rows))               # the next download, complete
    flights = L.load_directory(tmp_path, skip_ground_sessions=False, verbose=False)
    group, = L.find_duplicate_flights(flights)
    assert group.match_kind == "exact" and sorted(group.files) == [NAME, LATER]
    kept, = L.deduplicate_flights(flights, verbose=False)
    assert kept[0]["_source_file"].iloc[0] == LATER
    fas, excluded, _ = _cli_analyses(tmp_path)
    assert len(fas) == 1 and [e["reason"] for e in excluded] == [f"duplicate export ({NAME})"]


def test_b01_divergent_versions_stay_apart(tmp_path):
    rows = _flight()
    (tmp_path / NAME).write_bytes(_csv(rows[:-160]))
    changed = list(rows)
    changed[150] = changed[150].replace("6.5", "7.5")        # same start, a different recording
    (tmp_path / LATER).write_bytes(_csv(changed))
    flights = L.load_directory(tmp_path, skip_ground_sessions=False, verbose=False)
    assert L.find_duplicate_flights(flights) == []
    assert len(L.deduplicate_flights(flights, verbose=False)) == 2


def test_b01_a_shorter_version_of_two_divergent_recordings_joins_neither(tmp_path):
    rows = _flight()
    changed = list(rows)
    changed[-50] = changed[-50].replace("6.5", "7.5")        # diverges after the short copy ends
    (tmp_path / NAME).write_bytes(_csv(rows[:-160]))
    (tmp_path / LATER).write_bytes(_csv(rows))
    (tmp_path / NAME.replace("12-12", "12-14")).write_bytes(_csv(changed))
    flights = L.load_directory(tmp_path, skip_ground_sessions=False, verbose=False)
    assert L.find_duplicate_flights(flights) == []           # ambiguous: no automatic merge


def test_b01_identical_copies_are_still_one_flight(tmp_path):
    data = _csv(_flight())
    for name in (NAME, LATER):
        (tmp_path / name).write_bytes(data)
    assert len(L.deduplicate_flights(L.load_directory(tmp_path, skip_ground_sessions=False, verbose=False),
                                     verbose=False)) == 1


# ── B02: a session selector is not part of the file's path ────────────────────

def test_b02_the_cli_analyses_every_session_of_a_file(tmp_path):
    logs, workspace = tmp_path / "logs", tmp_path / "ws"
    logs.mkdir()
    (logs / NAME).write_bytes(_csv(_session(120), _flight("2026-12-12 14:00:00"),
                                   _flight("2026-12-12 16:00:00", n_cruise=900)))
    fas, excluded, sources = _cli_analyses(logs)
    assert len(fas) == 2 and len({fa.flight_id for fa in fas}) == 2
    assert sorted(name for _path, name in sources) == [f"{NAME}#s02", f"{NAME}#s03"]
    cli._import_run(workspace, fas, sources, excluded, load_engine_config("912iS"), True)
    read = {}
    for fa in fas:
        data, name = ws.read_source_bytes(workspace, ws.load_sources(workspace, fa.flight_id))
        assert data == (logs / NAME).read_bytes()             # the physical file, kept in each flight
        read[fa.flight_id] = (name, L.load_log_bytes(data, name)[0]["elapsed_s"].iloc[-1])
    # Each flight reads its own session: two names, two lengths.
    assert sorted(n for n, _ in read.values()) == [f"{NAME}#s02", f"{NAME}#s03"]
    assert sorted(t for _, t in read.values()) == [790, 990]


def test_b02_a_log_argument_keeps_its_session_selector_apart(tmp_path):
    (tmp_path / NAME).write_bytes(_csv(_session(120), _flight()))
    path, name = cli._log_at(f"{NAME}#s02", tmp_path)
    assert (path, name) == (tmp_path / NAME, f"{NAME}#s02")
    assert cli._log_at(NAME, tmp_path) == (tmp_path / NAME, NAME)
    every = [n for _p, _d, n in cli._log_units_of([(tmp_path / NAME, NAME)])]
    assert every == [f"{NAME}#s01", f"{NAME}#s02"]
    one = [n for _p, _d, n in cli._log_units_of([(tmp_path / NAME, f"{NAME}#s02")])]
    assert one == [f"{NAME}#s02"]


# ── B03: pending work doesn't read excluded logs again ───────────────────────

class _Counting(DiskLogSource):
    reads: list = []

    def read(self, relative_path):
        _Counting.reads.append(relative_path)
        return super().read(relative_path)


def test_b03_pending_work_does_not_reread_excluded_logs(folder):
    d, reg, logs = folder
    g3x = "log_20260101_120000_TEST.csv"
    (logs / g3x).write_bytes(_flying_log_bytes())                              # a G3X log the user excluded
    X.add_user_exclusion(d, g3x, "test flight")
    (logs / NAME).write_bytes(_csv(_session(30)))                              # a SkyView ground session
    (logs / LATER).write_bytes(_csv(_session(120), _flight()))                 # ground session + flight
    result = ws.scan_workspace(d, reg)
    assert len(result.new_flight_ids) == 1 and len(X.load_exclusions(d)["entries"]) == 3
    _Counting.reads = []
    assert ws.pending_work(d, lambda lf: _Counting(lf.path)) == ([], [])
    assert _Counting.reads == []
    # A changed file is read again, and each of its recordings judged on
    # its own: the grown file's first session is re-evaluated (D15).
    (logs / NAME).write_bytes(_csv(_session(30), _flight("2026-12-12 15:00:00")))
    pending, _ = ws.pending_work(d, lambda lf: _Counting(lf.path))
    assert _Counting.reads == [NAME]
    assert sorted(p["filename"] for p in pending) == [f"{NAME}#s01", f"{NAME}#s02"]
    assert len(ws.scan_workspace(d, reg).new_flight_ids) == 1
    _Counting.reads = []
    assert ws.pending_work(d, lambda lf: _Counting(lf.path)) == ([], []) and _Counting.reads == []


# ── B04: a failed upload promotion leaves no orphaned CSV ────────────────────

def test_b04_a_failed_promotion_removes_the_copy_it_wrote(isolated_packaged_home, monkeypatch):  # noqa: F811
    ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "B04", "engine_model": "912iS"}, ctx)
    rows = _flight()
    first = host.dispatch("import_files", {"files": [{"content": _csv(rows[:-160]), "filename": NAME}]}, ctx)
    fid = first["results"][0]["flight_id"]
    folder = ctx["workspace_dir"] / "flights" / fid
    before = sorted(p.name for p in folder.iterdir())
    analysis = (folder / "analysis.json").read_bytes()

    def fail(*args, **kwargs):
        raise OSError("synthetic write error")

    monkeypatch.setattr(ws, "promote_recording", fail)
    with pytest.raises(Exception, match="synthetic write error"):
        host.dispatch("import_files", {"files": [{"content": _csv(rows), "filename": NAME}]}, ctx)
    assert sorted(p.name for p in folder.iterdir()) == before      # no orphaned CSV beside the old version
    assert (folder / "analysis.json").read_bytes() == analysis
    monkeypatch.undo()
    again = host.dispatch("import_files", {"files": [{"content": _csv(rows), "filename": NAME}]}, ctx)
    assert [r["classification"] for r in again["results"]] == ["updated"]


def test_b04_a_failed_new_upload_leaves_no_flight_folder(isolated_packaged_home, monkeypatch):  # noqa: F811
    ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "B04", "engine_model": "912iS"}, ctx)

    def fail(*args, **kwargs):
        raise OSError("synthetic write error")

    monkeypatch.setattr(ws, "save_sources", fail)
    with pytest.raises(Exception, match="synthetic write error"):
        host.dispatch("import_files", {"files": [{"content": _csv(_flight()), "filename": NAME}]}, ctx)
    flights = ctx["workspace_dir"] / "flights"
    assert not flights.exists() or list(flights.iterdir()) == []


# ── B05: one verdict per exclusion entry on every path ──────────────────────

def test_b05_an_entry_bound_to_another_recording_excludes_nothing_on_any_path(folder):
    d, reg, logs = folder
    stale = {"filename": NAME, "source": "auto", "source_key": "0" * 16, "recording_digest": "x",
             "reason": "an earlier recording under this name", "category": "ground_session",
             "excluded_at": "2026-12-01T00:00:00Z"}
    X.save_exclusions(d, {"entries": [stale]})
    (logs / NAME).write_bytes(_csv(_flight()))
    key = L.source_key((logs / NAME).read_bytes())
    doc = X.load_exclusions(d)
    assert not X.is_excluded(NAME, doc, key)
    assert X.is_excluded(NAME, doc)                       # a caller without the key can't tell
    assert len(L.load_directory(logs, workspace_dir=d, verbose=False)) == 1                 # CLI
    assert [p["filename"] for p in ws.pending_work(d)[0]] == [NAME]                         # pending
    assert len(ws.scan_workspace(d, reg).new_flight_ids) == 1                               # scan


def test_b05_legacy_auto_entries_on_rolling_names_get_the_same_verdict_everywhere(tmp_path):
    legacy = {"entries": [{"filename": f"{NAME}#s01", "source": "auto", "category": "ground_session",
                           "reason": "legacy", "excluded_at": "2026-12-01T00:00:00Z"},
                          {"filename": "log_20260101_120000_GROUND.csv", "source": "auto",
                           "category": "ground_session", "reason": "legacy", "excluded_at": "2026-12-01T00:00:00Z"}]}
    assert not X.is_excluded(f"{NAME}#s01", legacy, "a" * 16)
    assert not X.decided_by_name(f"{NAME}#s01", legacy)
    assert X.is_excluded("log_20260101_120000_GROUND.csv", legacy, "a" * 16)
    assert X.decided_by_name("log_20260101_120000_GROUND.csv", legacy)


def test_b05_pending_work_and_the_scan_agree_on_legacy_entries_before_the_first_upgrade_scan(folder):
    """Entries written before they carried a recording key, for sessions the
    unit inventory saw: pending work binds them in memory exactly as the
    scan does, so an upgraded workspace isn't shown logs that a scan would
    settle as already excluded."""
    d, reg, logs = folder
    (logs / NAME).write_bytes(_csv(_session(120), _flight()))
    ws.scan_workspace(d, reg)
    doc = X.load_exclusions(d)
    for e in doc["entries"]:
        e.pop("source_key", None)
        e.pop("recording_digest", None)
    X.save_exclusions(d, doc)                                     # as an older version wrote it
    assert ws.pending_work(d) == ([], [])
    assert X.load_exclusions(d) == doc                            # pending work stays read-only
    result = ws.scan_workspace(d, reg)
    assert (result.new_flight_ids, result.auto_excluded) == ([], [])
    assert all(e.get("source_key") for e in X.load_exclusions(d)["entries"])


# ── B06: a legacy manual decision keeps its effect ──────────────────────────

def test_b06_a_legacy_manual_exclusion_of_a_single_session_file_stays_in_effect(folder):
    d, reg, logs = folder
    (logs / NAME).write_bytes(_csv(_flight()))                # a real flight the user chose to exclude
    X.add_user_exclusion(d, NAME, "maintenance run, not a flight")
    entry, = X.load_exclusions(d)["entries"]
    entry.pop("source_key", None)
    X.save_exclusions(d, {"entries": [entry]})                 # as written before entries carried a key
    key = L.source_key((logs / NAME).read_bytes())
    assert X.is_excluded(NAME, X.load_exclusions(d), key)      # in effect before any scan, on every path
    assert ws.pending_work(d) == ([], [])
    assert ws.scan_workspace(d, reg).new_flight_ids == []
    bound, = X.load_exclusions(d)["entries"]
    assert (bound["source"], bound["source_key"], bound["bound_on_upgrade"]) == ("user", key, True)
    assert ws.pending_work(d) == ([], []) and ws.scan_workspace(d, reg).new_flight_ids == []
    # A different recording later under the same name is not covered by it.
    (logs / NAME).write_bytes(_csv(_flight("2026-12-12 15:00:00")))
    assert len(ws.scan_workspace(d, reg).new_flight_ids) == 1


def test_b06_a_legacy_override_keeps_a_ground_session_included(folder):
    d, reg, logs = folder
    (logs / NAME).write_bytes(_csv(_session(30)))             # a ground run the user included
    X.save_exclusions(d, {"entries": [{"filename": NAME, "source": "auto", "category": "ground_session",
                                       "reason": "legacy", "user_override": True,
                                       "excluded_at": "2026-12-01T00:00:00Z"}]})
    assert len(ws.scan_workspace(d, reg).new_flight_ids) == 1
    entry, = X.load_exclusions(d)["entries"]
    assert entry["user_override"] and entry["source_key"] == L.source_key((logs / NAME).read_bytes())
    assert ws.scan_workspace(d, reg).new_flight_ids == [] and ws.pending_work(d) == ([], [])


# ── Review follow-ups: CLI import records and manual exclusions ─────────────

def test_the_cli_records_a_single_session_skyview_import(tmp_path):
    """Not only sessions of multi-session files: every SkyView flight the CLI
    imports gets its import record and recording version, so the app's
    matching, charts and Drive sync know it. G3X CLI workspaces are as before."""
    logs, workspace = tmp_path / "logs", tmp_path / "ws"
    logs.mkdir()
    data = _csv(_flight())
    (logs / NAME).write_bytes(data)
    (logs / "log_20260101_120000_TEST.csv").write_bytes(_flying_log_bytes())
    fas, excluded, sources = _cli_analyses(logs)
    cli._import_run(workspace, fas, sources, excluded, load_engine_config("912iS"), True)
    by_name = {name: fa.flight_id for fa, (_p, name) in zip(fas, sources)}
    imp, = ws.load_sources(workspace, by_name[NAME]).imports
    assert (imp.via, imp.filename, imp.relative_path, imp.file_key) == ("dynon", NAME, NAME, None)
    assert imp.source_key == L.source_key(data) and imp.recording == L.dynon_version(data, NAME)
    assert ws.read_source_bytes(workspace, ws.load_sources(workspace, by_name[NAME]))[0] == data
    assert ws.load_sources(workspace, by_name["log_20260101_120000_TEST.csv"]) is None
    cli._import_run(workspace, fas, sources, excluded, load_engine_config("912iS"), True)   # importing again adds nothing
    assert len(ws.load_sources(workspace, by_name[NAME]).imports) == 1


def _exclude(workspace, logs, filename):
    import argparse
    return cli.cmd_exclude(argparse.Namespace(workspace=str(workspace), logs=str(logs), filename=filename,
                                              reason="not a flight", json=True))


def test_a_manual_exclusion_names_the_recording_it_excludes(folder, capsys):
    d, reg, logs = folder
    (logs / NAME).write_bytes(_csv(_session(120), _flight()))
    (logs / "log_20260101_120000_TEST.csv").write_bytes(_flying_log_bytes())
    data = (logs / NAME).read_bytes()
    _exclude(d, logs, f"{NAME}#s02")
    _exclude(d, logs, "log_20260101_120000_TEST.csv")
    entries = {e["filename"]: e for e in X.load_exclusions(d)["entries"]}
    session = entries[f"{NAME}#s02"]
    assert (session["source"], session["source_key"]) == ("user", L.unit_source_key(data, f"{NAME}#s02"))
    assert session["recording_digest"] == L.dynon_version(data, f"{NAME}#s02")["digest"]
    assert "source_key" not in entries["log_20260101_120000_TEST.csv"]        # G3X stays name-only (B03)
    assert ws.scan_workspace(d, reg).new_flight_ids == []
    assert not X.load_exclusions(d)["entries"][0].get("bound_on_upgrade")
    # A different recording later under the name isn't excluded by it.
    (logs / NAME).write_bytes(_csv(_session(120), _flight("2026-12-12 15:00:00")))
    assert len(ws.scan_workspace(d, reg).new_flight_ids) == 1


def test_a_manual_exclusion_keeps_the_binding_of_the_entry_it_replaces(folder):
    d, reg, logs = folder
    (logs / NAME).write_bytes(_csv(_session(30)))
    ws.scan_workspace(d, reg)                                     # auto-excluded, bound to its recording
    auto, = X.load_exclusions(d)["entries"]
    X.add_user_exclusion(d, NAME, "not a flight")                 # no key from the caller
    manual, = X.load_exclusions(d)["entries"]
    assert manual["source"] == "user"
    assert (manual["source_key"], manual["recording_digest"]) == (auto["source_key"], auto["recording_digest"])
