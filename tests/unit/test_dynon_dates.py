"""D21 (issue #3): the date a SkyView log that hasn't been analysed is shown
with — the date its own clock gives (the one its analysis will carry), else
the file name's download date, marked as such. Synthetic logs only."""
from __future__ import annotations

import pytest

from slingology_eis import loader as L, workspace as ws

from .test_dynon_loader import NAME, _csv, _flight, _session
from .test_server import InProcess, _flying_log_bytes, _node_host, isolated_packaged_home, registry_server, rpc  # noqa: F401

# The file name says 2026-12-12 (the download). Three power cycles: one
# that starts at 23:58:30 UTC on the 10th and runs past midnight, a flight
# on the 11th, and one without a fix, dated from its neighbour and the
# display's System Time.
DATES = {f"{NAME}#s01": "2026-12-10", f"{NAME}#s02": "2026-12-11", f"{NAME}#s03": "2026-12-11"}
NO_CLOCK = NAME.replace("12-12", "12-14")


def _three() -> bytes:
    return _csv(_session(120, anchor="2026-12-10 23:58:30"), _flight("2026-12-11 14:00:00"),
                _session(40, anchor=None, system_time="16:20:24"))


def test_each_session_is_dated_as_its_analysis_will_be():
    data = _three()
    assert L.log_unit_dates(data, NAME) == DATES
    for unit, _key in L.log_units(data, NAME):
        df, _info = L.load_log_bytes(data, unit)
        assert df["datetime"].iloc[0].date().isoformat() == DATES[unit]   # operations' header["date"]


def test_a_session_is_dated_by_its_first_row_not_its_clock_s_zero():
    # The session clock was already at 20 s when logging began: zero falls
    # on the 10th, the first row (and the analysis) on the 11th.
    data = _csv(_session(60, anchor="2026-12-10 23:59:50", st0=20.06))
    df, _info = L.load_log_bytes(data, NAME)
    assert df["datetime"].iloc[0].date().isoformat() == "2026-12-11"
    assert L.log_unit_dates(data, NAME) == {NAME: "2026-12-11"}


def test_a_single_session_file_is_dated_under_its_own_name():
    assert L.log_unit_dates(_csv(_flight("2026-12-11 14:00:00")), NAME) == {NAME: "2026-12-11"}


def test_only_the_log_s_own_clock_dates_a_session():
    # No fix and no System Time: the loader falls back to the file name's
    # date, which is the download — not a recorded date.
    assert L.log_unit_dates(_csv(_session(40, anchor=None, system_time=None)), NAME) == {}
    assert L.log_unit_dates(_flying_log_bytes(), "log_20260101_120000_TEST.csv") == {}
    assert L.log_unit_dates(b"Session Time,garbage\n1,2\n", NAME) == {}


@pytest.mark.parametrize("filename,recorded,expected", [
    (f"{NAME}#s02", "2026-12-11", ("2026-12-11", None)),              # the session's own date
    ("log_20260101_120000_TEST.csv", None, ("2026-01-01", None)),     # G3X: the flight's date, as before
    (f"{NAME}#s02", None, ("2026-12-12", "download")),                # SkyView name only: the download
    (NAME, None, ("2026-12-12", "download")),
    ("renamed.csv", None, (None, None)),
])
def test_log_date(filename, recorded, expected):
    assert ws.log_date(filename, recorded) == expected


@pytest.fixture
def folder(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    reg, root = tmp_path / "registry.json", tmp_path / "workspaces"
    d = root / ws.create_workspace(reg, root, "test", "912iS").id
    ws.add_log_folder(d, str(logs), reg)
    return d, reg, logs


def _dates(pending):
    return {p["filename"]: (p["date"], p["date_basis"]) for p in pending}


def test_pending_sessions_carry_their_own_dates_before_and_after_a_scan(folder, monkeypatch):
    d, reg, logs = folder
    (logs / NAME).write_bytes(_three())
    (logs / NO_CLOCK).write_bytes(_csv(_session(40, anchor=None, system_time=None)))
    expected = {**{u: (day, None) for u, day in DATES.items()}, NO_CLOCK: ("2026-12-14", "download")}

    # Never scanned: pending work reads the files and dates them from the same parse.
    assert _dates(ws.pending_work(d)[0]) == expected

    # A scan that analyses nothing records the dates in the unit inventory…
    result = ws.scan_workspace(d, reg, new_keys=set())
    assert _dates(result.pending_new_logs) == expected
    inv = ws.load_unit_inventory(d)
    assert inv[f"{logs}\n{NAME}"]["dates"] == DATES and inv[f"{logs}\n{NO_CLOCK}"]["dates"] == {}

    # …so pending work dates them again without reading a file.
    def no_read(*a, **k):
        raise AssertionError("pending work read a log")
    monkeypatch.setattr(ws, "areading", no_read)
    assert _dates(ws.pending_work(d)[0]) == expected


def test_an_inventory_from_before_dates_were_recorded_falls_back_to_the_download_date(folder):
    d, reg, logs = folder
    (logs / NAME).write_bytes(_three())
    ws.scan_workspace(d, reg, new_keys=set())
    p = d / "log_units.json"
    doc = __import__("json").loads(p.read_text())
    for rec in doc["files"].values():
        rec.pop("dates")
    p.write_text(__import__("json").dumps(doc))
    assert {p["date_basis"] for p in ws.pending_work(d)[0]} == {"download"}


def test_inventory_date_needs_the_file_unchanged(folder):
    d, reg, logs = folder
    (logs / NAME).write_bytes(_three())
    ws.scan_workspace(d, reg, new_keys=set())
    inv = ws.load_unit_inventory(d)
    rec = inv[f"{logs}\n{NAME}"]
    unit = f"{NAME}#s01"
    assert ws.inventory_date(inv, str(logs), NAME, unit) == "2026-12-10"
    assert ws.inventory_date(inv, str(logs), NAME, unit, (rec["size"], rec["mtime_ms"])) == "2026-12-10"
    assert ws.inventory_date(inv, str(logs), NAME, unit, (rec["size"] + 1, rec["mtime_ms"])) is None
    assert ws.inventory_date(inv, str(logs), "other.csv", unit) is None


# ── The flight list, on every host ───────────────────────────────────────────

def _rows(url):
    return {r["filename"]: r for r in rpc(url, "list_flights_with_status", {})["result"]["rows"]}


def test_the_flight_list_dates_unanalysed_and_unreadable_skyview_logs(registry_server, tmp_path):
    url = registry_server
    rpc(url, "create_workspace", {"name": "W", "engine_model": "912iS"})
    folder = tmp_path / "logs"
    folder.mkdir()
    (folder / NAME).write_bytes(_three())
    broken = NAME.replace("12-12", "12-15")
    (folder / broken).write_bytes(_csv(_session(3))[:400])          # a SkyView header and a torn row
    (folder / NO_CLOCK).write_bytes(_csv(_session(40, anchor=None, system_time=None)))
    (folder / "log_20260101_120000_KAWO.csv").write_bytes(_flying_log_bytes(date="2026-01-01"))
    rpc(url, "add_log_folder", {"path": str(folder)})

    rows = _rows(url)                                                 # nothing analysed yet
    for unit, day in DATES.items():
        assert (rows[unit]["status"], rows[unit]["date"], rows[unit].get("date_basis")) == ("needs_analysis", day, None)
    assert (rows["log_20260101_120000_KAWO.csv"]["date"], rows["log_20260101_120000_KAWO.csv"].get("date_basis")) \
        == ("2026-01-01", None)
    assert (rows[NO_CLOCK]["date"], rows[NO_CLOCK]["date_basis"]) == ("2026-12-14", "download")

    rpc(url, "scan_workspace", {})
    row = _rows(url)[broken]
    assert (row["status"], row["date"], row["date_basis"]) == ("unreadable", "2026-12-15", "download")


def test_an_unreadable_session_keeps_its_own_date(registry_server, tmp_path, monkeypatch):
    if not isinstance(registry_server, (str, InProcess)):
        pytest.skip("monkeypatches the host's Python module, which runs in another process on this call path")
    url = registry_server
    rpc(url, "create_workspace", {"name": "W", "engine_model": "912iS"})
    folder = tmp_path / "logs"
    folder.mkdir()
    (folder / NAME).write_bytes(_three())
    rpc(url, "add_log_folder", {"path": str(folder)})
    real = ws.analyze_flight

    def flaky(content, filename, *a, **k):
        if filename.endswith("#s02"):
            raise RuntimeError("synthetic analysis failure")
        return real(content, filename, *a, **k)
    monkeypatch.setattr(ws, "analyze_flight", flaky)
    rpc(url, "scan_workspace", {})
    row = _rows(url)[f"{NAME}#s02"]
    assert (row["status"], row["date"], row["date_basis"]) == ("unreadable", "2026-12-11", None)


# ── C1: the calendar date's own source, apart from the time of day's ─────────

def test_system_time_without_a_gps_date_is_still_the_download_date():
    # Codex R05 / Claude #3: no fix anywhere in the file; System Time gives
    # 14:00, the date can only come from the file name.
    data = _csv(_session(40, anchor=None, system_time="14:00:00"))
    assert L.log_unit_dates(data, NAME) == {}
    assert ws.log_date(NAME, L.log_unit_dates(data, NAME).get(NAME)) == ("2026-12-12", "download")


def test_a_session_chained_to_a_download_dated_one_is_not_recorded_either():
    data = _csv(_session(40, anchor=None, system_time="14:00:00"), _session(40, anchor=None, system_time=None))
    assert L.log_unit_dates(data, NAME) == {}


def test_neighbours_of_a_gps_session_keep_their_dates():
    # Before and after a GPS-dated session: System Time and chained sessions
    # take its date, which is the date they were flown.
    data = _csv(_session(40, anchor=None, system_time="09:00:00"), _session(300, anchor="2026-12-05 10:00:00"),
                _session(40, anchor=None, system_time="16:20:24"), _session(40, anchor=None, system_time=None))
    assert L.log_unit_dates(data, NAME) == {f"{NAME}#s0{k}": "2026-12-05" for k in (1, 2, 3, 4)}
