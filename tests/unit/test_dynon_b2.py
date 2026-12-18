"""B2 (issue #2 review round): one way a SkyView recording becomes a flight,
whether it arrives by folder scan, upload or the CLI. Reproductions from the
Codex (R01–R03, R07) and Claude (#2, #5, #6) reviews. Synthetic logs only."""
from __future__ import annotations

import itertools
import json

import pytest

from slingology_eis import cli, host, loader as L, workspace as ws

from .test_dynon_loader import NAME, _csv, _flight, _session
from .test_server import _flying_log_bytes, isolated_packaged_home  # noqa: F401


def _name(day: int) -> str:
    return NAME.replace("12-12", f"12-{day:02d}")


ROWS = _flight()
A = ROWS                                                     # a complete download
B = ROWS[:-50] + [r.replace(",6.5,", ",7.5,") for r in ROWS[-50:]]   # the same head, diverging 50 rows from the end
C = ROWS[:-160]                                              # a prefix of both


def _cli_import(workspace, logs, *paths):
    argv = ["import", *map(str, paths), "--logs", str(logs), "--workspace", str(workspace), "--engine", "912iS",
            "--quiet", "--json"]
    assert cli.main(argv) == 0


def _flights(workspace) -> dict[str, tuple[str, int]]:
    """flight id -> (analysed filename, native rows of what it reads)."""
    out = {}
    for fid in ws.list_flight_ids(workspace):
        src = ws.load_sources(workspace, fid)
        data, name = ws.read_source_bytes(workspace, src)    # verified: None if the kept file isn't the analysed one
        out[fid] = (name, L.dynon_version(data, name)["rows"])
    return out


def _fleet_ids(workspace) -> list[str]:
    return json.loads((workspace / "fleet" / "analysis.json").read_text())["flight_ids"]


# ── R01 / Claude #2: divergent downloads in the CLI ──────────────────────────

@pytest.mark.parametrize("mode", ["folder", "A B", "B A"])
def test_the_cli_keeps_divergent_downloads_as_two_readable_flights(tmp_path, mode):
    logs, workspace = tmp_path / "logs", tmp_path / "ws"
    logs.mkdir()
    (logs / _name(12)).write_bytes(_csv(A))
    (logs / _name(13)).write_bytes(_csv(B))
    paths = {"folder": [], "A B": [logs / _name(12), logs / _name(13)], "B A": [logs / _name(13), logs / _name(12)]}[mode]
    _cli_import(workspace, logs, *paths)
    flights = _flights(workspace)
    assert sorted(name for name, _rows in flights.values()) == [_name(12), _name(13)]
    assert sorted(_fleet_ids(workspace)) == sorted(flights)            # each once


# ── Claude #2: a partial and a complete download, in either order ────────────

@pytest.mark.parametrize("order", ["P C", "C P", "folder"])
def test_the_cli_keeps_the_complete_download_in_any_order(tmp_path, order):
    logs, workspace = tmp_path / "logs", tmp_path / "ws"
    logs.mkdir()
    (logs / _name(12)).write_bytes(_csv(C))      # partial
    (logs / _name(13)).write_bytes(_csv(A))      # complete
    p, c = logs / _name(12), logs / _name(13)
    _cli_import(workspace, logs, *{"P C": [p, c], "C P": [c, p], "folder": []}[order])
    (fid, (name, rows)), = _flights(workspace).items()
    assert name == _name(13) and rows == len(A)
    assert _fleet_ids(workspace) == [fid]


def test_separate_cli_imports_promote_a_longer_download(tmp_path):
    logs, workspace = tmp_path / "logs", tmp_path / "ws"
    logs.mkdir()
    (logs / _name(12)).write_bytes(_csv(C))
    _cli_import(workspace, logs, logs / _name(12))
    (logs / _name(13)).write_bytes(_csv(A))
    _cli_import(workspace, logs, logs / _name(13))
    (fid, (name, rows)), = _flights(workspace).items()
    assert (name, rows) == (_name(13), len(A))
    _cli_import(workspace, logs, logs / _name(12))                       # the partial again: nothing changes
    assert _flights(workspace) == {fid: (_name(13), len(A))}


# ── R02 / Claude #6: a longer re-download under the same file name ──────────

def test_a_longer_redownload_under_the_same_name_keeps_both_files_readable(tmp_path):
    logs, workspace = tmp_path / "logs", tmp_path / "ws"
    logs.mkdir()
    (logs / NAME).write_bytes(_csv(C))
    _cli_import(workspace, logs, logs / NAME)
    (logs / NAME).write_bytes(_csv(A))                                   # the name carries only the download date
    _cli_import(workspace, logs, logs / NAME)
    (fid, (name, rows)), = _flights(workspace).items()                   # read and verified: not the stale copy
    assert (name, rows) == (NAME, len(A))
    kept = sorted(p.name for p in (workspace / "flights" / fid).glob("*.csv"))
    assert len(kept) == 2 and NAME in kept                               # the earlier copy is never overwritten


# ── R07: the most native rows, not the most projected seconds ────────────────

@pytest.mark.parametrize("short_day,long_day", [(11, 12), (12, 11)])
def test_duplicate_selection_keeps_the_version_with_more_native_rows(tmp_path, short_day, long_day):
    rows = _session(400, anchor="2026-12-11 14:00:00", cadence=0.25, st0=0.10)
    short, longer = rows[:-2], rows                   # two more samples inside the same last second
    (tmp_path / _name(long_day)).write_bytes(_csv(longer))
    (tmp_path / _name(short_day)).write_bytes(_csv(short))
    flights = L.load_directory(tmp_path, skip_ground_sessions=False, verbose=False)
    assert len({len(df) for df, _ in flights}) == 1   # the same 1 Hz seconds
    kept, = L.deduplicate_flights(flights, verbose=False)
    assert kept[0]["_source_file"].iloc[0] == _name(long_day)


# ── R03 / Claude #5: the order of one batch doesn't matter ────────────────────

PERMUTATIONS = list(itertools.permutations([("A", A), ("B", B), ("C", C)]))


def _named(perm):
    """The three downloads under names that list in the permutation's order."""
    return {_name(10 + k): rows for k, (_label, rows) in enumerate(perm)}


def _outcome(workspace) -> set:
    return {(fid, rows) for fid, (_name_, rows) in _flights(workspace).items()}


def _scan_outcome(tmp_path, perm):
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    reg, root = tmp_path / "registry.json", tmp_path / "workspaces"
    d = root / ws.create_workspace(reg, root, "t", "912iS").id
    ws.add_log_folder(d, str(logs), reg)
    for name, rows in _named(perm).items():
        (logs / name).write_bytes(_csv(rows))
    ws.scan_workspace(d, reg)
    return _outcome(d)


def test_a_scan_files_a_batch_the_same_way_in_every_order(tmp_path):
    outcomes = {frozenset(_scan_outcome(tmp_path / str(k), perm)) for k, perm in enumerate(PERMUTATIONS)}
    assert len(outcomes) == 1 and len(next(iter(outcomes))) == 3          # A, B and the ambiguous C apart


def test_an_upload_files_a_batch_the_same_way_in_every_order(isolated_packaged_home):  # noqa: F811
    outcomes = set()
    for k, perm in enumerate(PERMUTATIONS):
        ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
        host.dispatch("create_workspace", {"name": f"B2-{k}", "engine_model": "912iS"}, ctx)
        files = [{"content": _csv(rows), "filename": name} for name, rows in _named(perm).items()]
        results = host.dispatch("import_files", {"files": files}, ctx)["results"]
        assert [r["filename"] for r in results] == list(_named(perm))      # reported in the files' order
        outcomes.add(frozenset(_outcome(ctx["workspace_dir"])))
    assert len(outcomes) == 1 and len(next(iter(outcomes))) == 3


def test_the_cli_files_a_batch_the_same_way_in_every_order(tmp_path):
    outcomes = set()
    for k, perm in enumerate(PERMUTATIONS):
        logs, workspace = tmp_path / f"logs{k}", tmp_path / f"ws{k}"
        logs.mkdir()
        named = _named(perm)
        for name, rows in named.items():
            (logs / name).write_bytes(_csv(rows))
        _cli_import(workspace, logs, *[logs / name for name in named])
        outcomes.add(frozenset(_outcome(workspace)))
        assert len(_fleet_ids(workspace)) == 3
    assert len(outcomes) == 1


# ── Flag, don't move: an attachment a later download makes ambiguous ─────────

def test_a_scan_flags_an_attachment_a_later_download_makes_ambiguous(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    reg, root = tmp_path / "registry.json", tmp_path / "workspaces"
    d = root / ws.create_workspace(reg, root, "t", "912iS").id
    ws.add_log_folder(d, str(logs), reg)
    (logs / _name(10)).write_bytes(_csv(C))
    (logs / _name(11)).write_bytes(_csv(A))
    ws.scan_workspace(d, reg)
    (fid_a,) = ws.list_flight_ids(d)                                     # C attached to A, unambiguous so far
    (logs / _name(12)).write_bytes(_csv(B))
    result = ws.scan_workspace(d, reg)
    fid_b, = result.new_flight_ids
    assert result.ambiguous_recordings == [{"flight_id": fid_a, "filename": _name(10),
                                            "conflicting_flight_id": fid_b, "conflicting_filename": _name(12)}]
    src = ws.load_sources(d, fid_a)
    assert [a["source_key"] for a in src.ambiguous_imports] == [L.source_key(_csv(C))]
    assert ws.analysed_import(src).filename == _name(11) and len(src.imports) == 2      # nothing moved
    assert ws.scan_workspace(d, reg).ambiguous_recordings == []          # flagged once


def test_an_upload_and_the_cli_flag_it_too(isolated_packaged_home, tmp_path, capsys):  # noqa: F811
    ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "B2", "engine_model": "912iS"}, ctx)
    up = lambda name, rows: host.dispatch("import_files", {"files": [{"content": _csv(rows), "filename": name}]}, ctx)  # noqa: E731
    up(_name(11), A)
    up(_name(10), C)                                                     # shorter: a duplicate of A, adds nothing
    fid_a, = ws.list_flight_ids(ctx["workspace_dir"])
    # Only a recorded attachment can become ambiguous: give A's flight the
    # shorter import as a folder scan would have, then upload B.
    src = ws.load_sources(ctx["workspace_dir"], fid_a)
    src.imports.append(ws.uploaded_import(_csv(C), _name(10), L.source_key(_csv(C)), "dynon"))
    ws.save_sources(ctx["workspace_dir"], src)
    (ctx["workspace_dir"] / "flights" / fid_a / _name(10)).write_bytes(_csv(C))
    result, = up(_name(12), B)["results"]
    assert result["classification"] == "new"
    assert result["ambiguous"] == [{"flight_id": fid_a, "filename": _name(10), "conflicting_flight_id": result["flight_id"],
                                    "conflicting_filename": _name(12)}]

    logs, workspace = tmp_path / "logs", tmp_path / "ws"
    logs.mkdir()
    (logs / _name(10)).write_bytes(_csv(C))
    (logs / _name(11)).write_bytes(_csv(A))
    _cli_import(workspace, logs, logs / _name(10))
    fid_c, = ws.list_flight_ids(workspace)
    _cli_import(workspace, logs, logs / _name(11))                       # promotes: C stays an import of A's flight
    (logs / _name(12)).write_bytes(_csv(B))
    capsys.readouterr()
    _cli_import(workspace, logs, logs / _name(12))
    assert "flagged as ambiguous" in capsys.readouterr().err
    assert ws.load_sources(workspace, fid_c).ambiguous_imports


def test_analysing_without_a_workspace_gives_divergent_downloads_their_own_ids(tmp_path):
    # `fleet` on a cache miss and `report` analyse without filing: two
    # divergent downloads must still be two flights there, never one id twice.
    from slingology_eis.limits import load_engine_config
    (tmp_path / _name(12)).write_bytes(_csv(A))
    (tmp_path / _name(13)).write_bytes(_csv(B))
    fas, _excluded, sources = cli._load_flight_analyses(tmp_path, load_engine_config("912iS"), "912iS", True)
    assert len(fas) == 2 and len({fa.flight_id for fa in fas}) == 2
    assert sorted(name for _p, name in sources) == [_name(12), _name(13)]


# ── Review of 62ef8cf ─────────────────────────────────────────────────────────

def test_an_incremental_cli_import_keeps_earlier_flights_in_the_fleet(tmp_path):
    logs, workspace = tmp_path / "logs", tmp_path / "ws"
    logs.mkdir()
    g3x = "log_20260101_120000_TEST.csv"
    (logs / g3x).write_bytes(_flying_log_bytes())
    (logs / _name(12)).write_bytes(_csv(A))
    _cli_import(workspace, logs, logs / g3x)
    _cli_import(workspace, logs, logs / _name(12))
    assert sorted(_fleet_ids(workspace)) == sorted(ws.list_flight_ids(workspace)) and len(_fleet_ids(workspace)) == 2


def test_two_short_flights_that_both_begin_a_later_download_are_flagged(isolated_packaged_home):  # noqa: F811
    # Two flights, each only a beginning of A (as cross-sync order can leave
    # them): A matches both, so it is filed apart and both are flagged.
    from slingology_eis.limits import load_engine_config
    from slingology_eis.operations import analyze_flight, with_flight_id
    ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "B2", "engine_model": "912iS"}, ctx)
    d = ctx["workspace_dir"]
    short = []
    for k, rows in ((10, ROWS[:-160]), (11, ROWS[:-100])):
        data, name = _csv(rows), _name(k)
        fa = with_flight_id(analyze_flight(data, name, load_engine_config("912iS"), "912iS"), f"f_short_{k}", dynon=True)
        ws.file_uploaded(d, data, ws.uploaded_import(data, name, L.source_key(data), "dynon"), fa)
        short.append(fa.flight_id)
    result, = host.dispatch("import_files", {"files": [{"content": _csv(A), "filename": _name(12)}]}, ctx)["results"]
    assert result["classification"] == "new" and result["flight_id"] not in short
    assert sorted(a["flight_id"] for a in result["ambiguous"]) == sorted(short)


def test_a_version_bump_reanalyses_a_skyview_flight_from_the_same_import(tmp_path, monkeypatch):
    # Three downloads that all hold the flight's recording (the later two
    # with later power cycles too): one flight, three imports. After an
    # engine upgrade it is re-analysed from the import it was analysed from,
    # not moved to another copy.
    logs = tmp_path / "logs"
    logs.mkdir()
    reg, root = tmp_path / "registry.json", tmp_path / "workspaces"
    d = root / ws.create_workspace(reg, root, "t", "912iS").id
    ws.add_log_folder(d, str(logs), reg)
    (logs / _name(12)).write_bytes(_csv(A))
    (logs / _name(13)).write_bytes(_csv(A, _session(60, anchor="2026-12-12 18:00:00")))
    (logs / _name(14)).write_bytes(_csv(A, _session(60, anchor="2026-12-12 18:00:00"),
                                        _session(60, anchor="2026-12-13 18:00:00")))
    ws.scan_workspace(d, reg)
    fid = next(f for f in ws.list_flight_ids(d) if len(ws.load_sources(d, f).imports) == 3)
    selected = ws.load_sources(d, fid).selected_key
    monkeypatch.setattr(ws, "__version__", "99.0.0")
    assert fid in ws.scan_workspace(d, reg).reanalyzed_flight_ids
    assert ws.load_sources(d, fid).selected_key == selected


# ── R2: the bytes kept are the bytes analysed ────────────────────────────────

@pytest.mark.parametrize("skyview", [True, False])
def test_a_file_replaced_during_a_cli_import_is_left_out(tmp_path, capsys, skyview):
    from slingology_eis.limits import load_engine_config
    logs, workspace = tmp_path / "logs", tmp_path / "ws"
    logs.mkdir()
    name = _name(12) if skyview else "log_20260101_120000_TEST.csv"
    first, then = (_csv(C), _csv(A)) if skyview else (_flying_log_bytes(date="2026-01-01"),
                                                      _flying_log_bytes(date="2026-01-01", n_cruise=900))
    (logs / name).write_bytes(first)
    fas, excluded, sources = cli._load_flight_analyses(logs, load_engine_config("912iS"), "912iS", True)
    (logs / name).write_bytes(then)                     # replaced after its analysis, before it is filed
    capsys.readouterr()
    _fleet, flights = cli._import_run(workspace, fas, sources, excluded, load_engine_config("912iS"), True)
    assert flights == [] and ws.list_flight_ids(workspace) == []
    assert "changed while it was being imported" in capsys.readouterr().err


# ── R3: the workspace's own baseline choices survive an import ────────────────

def test_a_cli_import_keeps_a_flight_left_out_of_the_baseline_out(tmp_path):
    logs, workspace = tmp_path / "logs", tmp_path / "ws"
    logs.mkdir()
    (logs / _name(12)).write_bytes(_csv(A))
    _cli_import(workspace, logs, logs / _name(12))
    left_out, = ws.list_flight_ids(workspace)
    ws.save_selection(workspace, ws.FleetSelection(excluded=[{"flight_id": left_out, "reason": "test"}]))
    (logs / "log_20260101_120000_TEST.csv").write_bytes(_flying_log_bytes())
    _cli_import(workspace, logs, logs / "log_20260101_120000_TEST.csv")
    assert left_out not in _fleet_ids(workspace) and len(_fleet_ids(workspace)) == 1


def test_an_upload_keeps_a_flight_left_out_of_the_baseline_out(isolated_packaged_home):  # noqa: F811
    ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "R3", "engine_model": "912iS"}, ctx)
    up = lambda name, data: host.dispatch("import_files", {"files": [{"content": data, "filename": name}]}, ctx)  # noqa: E731
    left_out = up(_name(12), _csv(A))["results"][0]["flight_id"]
    host.dispatch("exclude_flight", {"flight_id": left_out, "reason": "test"}, ctx)
    assert left_out not in _fleet_ids(ctx["workspace_dir"])
    up("log_20260101_120000_TEST.csv", _flying_log_bytes())
    assert left_out not in _fleet_ids(ctx["workspace_dir"]) and len(_fleet_ids(ctx["workspace_dir"])) == 1


def test_promoted_digest_id_is_not_reused_for_an_ambiguous_prefix(isolated_packaged_home):
    ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "identity", "engine_model": "912iS"}, ctx)

    def upload(day, rows):
        files = [{"content": _csv(rows), "filename": _name(day)}]
        return host.dispatch("import_files", {"files": files}, ctx)["results"][0]

    upload(10, A)
    upload(11, B)
    short = upload(12, C)
    assert short["classification"] == "new"
    third = C + [r.replace(",6.5,", ",8.5,") for r in A[len(C):]]
    promoted = upload(13, third)
    assert promoted["classification"] == "updated" and promoted["flight_id"] == short["flight_id"]
    again = upload(14, C)
    assert again["classification"] == "new" and again["flight_id"] != short["flight_id"]
    assert upload(15, C)["flight_id"] == again["flight_id"]
