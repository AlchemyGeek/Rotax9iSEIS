"""Recording integrity across rolling SkyView downloads. Synthetic logs only."""

import pytest

from slingology_eis import exclusions as X, loader as L, workspace as ws
from .test_dynon_loader import NAME, _csv, _flight, _session, _fid


@pytest.fixture
def folder(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    reg, root = tmp_path / "registry.json", tmp_path / "workspaces"
    d = root / ws.create_workspace(reg, root, "test", "912iS").id
    ws.add_log_folder(d, str(logs), reg)
    return d, reg, logs / NAME


def test_rolling_start():
    a, b = _session(20, anchor="2026-12-12 13:00:05"), _flight("2026-12-12 13:00:40")
    assert _fid(_csv(a, b), NAME + "#s02") == _fid(_csv(b), NAME)


def test_changed_file(folder):
    d, reg, p = folder
    p.write_bytes(_csv(_session(30), _flight()))
    ws.scan_workspace(d, reg)
    fid, = ws.list_flight_ids(d)
    p.write_bytes(_csv(_session(30), _flight("2026-12-12 15:00:00")))
    assert ws.read_source_bytes(d, ws.load_sources(d, fid)) is None


def test_growing_file(folder):
    d, reg, p = folder
    p.write_bytes(_csv(_session(30)))
    ws.scan_workspace(d, reg)
    p.write_bytes(_csv(_session(30), _flight()))
    assert len(ws.pending_work(d)[0]) == 2
    ws.scan_workspace(d, reg)
    p.write_bytes(_csv(_flight("2026-12-12 10:00:00"), _flight()))
    assert len(ws.scan_workspace(d, reg).new_flight_ids) == 1
    assert ws.pending_work(d) == ([], [])


@pytest.mark.parametrize("reverse", [False, True])
def test_longest_verified_copy(folder, reverse):
    d, reg, p = folder
    rows = _flight()
    short, long = _csv(rows[:-160]), _csv(rows)
    p.write_bytes(long if reverse else short)
    ws.scan_workspace(d, reg)
    fid, = ws.list_flight_ids(d)
    p.with_name(NAME.replace("12-12", "12-13")).write_bytes(short if reverse else long)
    ws.scan_workspace(d, reg)
    assert ws.list_flight_ids(d) == [fid]
    fa = ws.load_flight_analysis(d, fid)
    assert fa.source_keys == [L.source_key(long)]
    assert ws.read_source_bytes(d, ws.load_sources(d, fid))[0] == long
    from slingology_eis.research.slices import flight_log_bytes
    assert ws.run_now(flight_log_bytes(d, fid, ws.DISK))[0] == long
    assert ws.pending_work(d) == ([], [])
    assert not ws.scan_workspace(d, reg).reanalyzed_flight_ids


def test_failed_promotion(folder, monkeypatch):
    d, reg, p = folder
    rows = _flight()
    p.write_bytes(_csv(rows[:-160]))
    ws.scan_workspace(d, reg)
    fid, = ws.list_flight_ids(d)
    old = ws.load_flight_analysis(d, fid)
    p.with_name(NAME.replace("12-12", "12-13")).write_bytes(_csv(rows))

    def fail(*args, **kwargs):
        raise ValueError("synthetic failure")

    with monkeypatch.context() as patch:
        patch.setattr(ws, "analyze_flight", fail)
        ws.scan_workspace(d, reg)
    assert ws.load_flight_analysis(d, fid).analysis_key == old.analysis_key
    assert ws.read_source_bytes(d, ws.load_sources(d, fid))[0] == p.read_bytes()
    assert len(ws.load_sources(d, fid).imports) == 1


def test_conflicting_tails(folder):
    d, reg, p = folder
    rows = _flight()
    p.write_bytes(_csv(rows[:-160]))
    ws.scan_workspace(d, reg)
    rows[150] = rows[150].replace("6.5", "7.5")
    p.with_name(NAME.replace("12-12", "12-13")).write_bytes(_csv(rows))
    ws.scan_workspace(d, reg)
    assert len(ws.list_flight_ids(d)) == 2
    assert not ws.scan_workspace(d, reg).new_flight_ids


def test_export_promoted_version(folder):
    from slingology_eis import workspace_export as wx
    d, reg, p = folder
    rows = _flight()
    p.write_bytes(_csv(rows[:-160]))
    ws.scan_workspace(d, reg)
    fid, = ws.list_flight_ids(d)
    old = ws.load_flight_analysis(d, fid)
    p.write_bytes(_csv(rows))
    ws.scan_workspace(d, reg)
    assert old.analysis_key != ws.load_flight_analysis(d, fid).analysis_key
    out = reg.parent / "out"
    out.mkdir()
    exported = wx.export_workspace(d, out)
    other = d.parent / wx.import_workspace(reg, d.parent, wx.read_export(exported.path)).id
    ws.scan_workspace(other, reg)
    assert ws.list_flight_ids(other) == [fid]
    assert ws.read_source_bytes(other, ws.load_sources(other, fid))[0] == p.read_bytes()


def test_partial_scan_offline_fallback(folder):
    d, reg, p = folder
    rows = _flight()
    p.write_bytes(_csv(rows))
    ws.scan_workspace(d, reg)
    fid, = ws.list_flight_ids(d)
    q = p.with_name(NAME.replace("12-12", "12-13"))
    q.write_bytes(_csv(_session(30), rows))
    key = L.unit_source_key(q.read_bytes(), q.name + "#s02")
    ws.scan_workspace(d, reg, new_keys=set())
    assert len(ws.load_sources(d, fid).imports) == 1
    ws.scan_workspace(d, reg, new_keys={key})
    p.unlink()
    assert ws.read_source_bytes(d, ws.load_sources(d, fid)) == (q.read_bytes(), q.name + "#s02")
    q.write_bytes(_csv(_session(30), rows[:-160]))
    assert ws.read_source_bytes(d, ws.load_sources(d, fid)) is None


def test_legacy_id_and_notes_survive_extension(folder):
    from slingology_eis import flight_ident
    d, reg, p = folder
    rows = _flight()
    p.write_bytes(_csv(rows[:-160]))
    ws.scan_workspace(d, reg)
    fid, = ws.list_flight_ids(d)
    legacy = "0123456789abcdef"
    src = ws.load_sources(d, fid)
    fa = ws.load_flight_analysis(d, fid)
    (d / "flights" / fid).rename(d / "flights" / legacy)
    src.flight_id = fa.flight_id = legacy
    src.imports[0].recording = None
    ws.save_sources(d, src)
    ws.save_flight_analysis(d, fa)
    flight_ident.set_name(d, legacy, "demo", "retain")
    ws.save_annotation(d, legacy, {"kind": "time", "t": 5}, "annotation")
    q = p.with_name(NAME.replace("12-12", "12-13"))
    q.write_bytes(_csv(rows))
    ws.scan_workspace(d, reg)
    assert ws.list_flight_ids(d) == [legacy]
    assert ws.load_flight_analysis(d, legacy).source_keys == [L.source_key(q.read_bytes())]
    assert flight_ident.load_names(d)[legacy]["notes"] == "retain"
    assert ws.annotations_for_flight(d, legacy)[0]["note"] == "annotation"
    from slingology_eis import workspace_export as wx
    out = reg.parent / "out"
    out.mkdir()
    exported = wx.export_workspace(d, out)
    other = d.parent / wx.import_workspace(reg, d.parent, wx.read_export(exported.path)).id
    ws.scan_workspace(other, reg)
    assert ws.list_flight_ids(other) == [legacy]
    assert flight_ident.load_names(other)[legacy]["notes"] == "retain"


def test_override_follows_recording_only(folder):
    d, reg, p = folder
    a, b = _csv(_session(40)), _csv(_session(40, anchor="2026-12-12 15:00:00"))
    p.write_bytes(a)
    ws.scan_workspace(d, reg)
    X.set_user_override(d, NAME, True, "intentional")
    p.write_bytes(b)
    ws.scan_workspace(d, reg)
    assert X.is_excluded(NAME, X.load_exclusions(d))
    p.write_bytes(a)
    ws.scan_workspace(d, reg)
    assert not X.is_excluded(NAME, X.load_exclusions(d))


@pytest.mark.parametrize("kwargs", [{"anchor": None}, {"st0": 500}, {}])
def test_no_weak_extensions(kwargs):
    n = 40 if kwargs else 15
    rows = _session(n + 2, **kwargs)
    assert L.dynon_version(_csv(rows[:n]), NAME)["session"] != L.dynon_version(_csv(rows), NAME)["session"]


def test_prior_workspace_with_both_versions(folder):
    d, reg, p = folder
    rows = _flight()
    p.write_bytes(_csv(rows[:-160]))
    ws.scan_workspace(d, reg)
    fid, = ws.list_flight_ids(d)
    old = ws.load_flight_analysis(d, fid)
    q = p.with_name(NAME.replace("12-12", "12-13"))
    q.write_bytes(_csv(rows))
    ws.scan_workspace(d, reg)
    ws.save_flight_analysis(d, old)
    src = ws.load_sources(d, fid)
    for imp in src.imports:
        imp.recording = None
    ws.save_sources(d, src)
    assert ws.scan_workspace(d, reg).reanalyzed_flight_ids == [fid]
    assert ws.load_flight_analysis(d, fid).source_keys == [L.source_key(q.read_bytes())]
    assert not ws.scan_workspace(d, reg).reanalyzed_flight_ids


def test_promotion_write_failure(folder, monkeypatch):
    d, reg, p = folder
    rows = _flight()
    p.write_bytes(_csv(rows[:-160]))
    ws.scan_workspace(d, reg)
    fid, = ws.list_flight_ids(d)
    paths = [d / "flights" / fid / name for name in ws.FLIGHT_DOCUMENTS]
    before = [path.read_bytes() for path in paths]
    p.with_name(NAME.replace("12-12", "12-13")).write_bytes(_csv(rows))
    save = ws.save_flight_analysis

    def fail(*args):
        save(*args)
        raise OSError("synthetic write error")

    monkeypatch.setattr(ws, "save_flight_analysis", fail)
    with pytest.raises(OSError, match="synthetic"):
        ws.scan_workspace(d, reg)
    assert [path.read_bytes() for path in paths] == before


def test_ambiguous_starts_and_device_context():
    rows = _flight()
    data = _csv(rows, rows)
    assert _fid(data, NAME + "#s01") != _fid(data, NAME + "#s02")
    assert _fid(_csv(rows), NAME) != _fid(_csv(rows), NAME.replace("SN00001", "SN00002"))


def test_legacy_duplicate_exclusions(folder):
    d, reg, p = folder
    q = p.with_name(NAME.replace("12-12", "12-13"))
    p.write_bytes(_csv(_session(30)))
    q.write_bytes(p.read_bytes())
    for path in [p, q]:
        X.add_auto_exclusion(d, path.name, "ground_session", "legacy")
    ws.scan_workspace(d, reg)
    assert ws.pending_work(d) == ([], [])
    assert all(e["source_key"] == L.source_key(p.read_bytes()) for e in X.load_exclusions(d)["entries"])
