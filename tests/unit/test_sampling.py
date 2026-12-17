"""#8 (Spec 01 v0.36): each analysis records how its log was sampled — the
median interval between its own rows, and the 1-second grid it was put on
(with the share filled in), if any. Synthetic logs only."""
from __future__ import annotations

from slingology_eis.limits import load_engine_config
from slingology_eis.operations import analyze_flight

from .test_dynon_loader import NAME, _csv, _session
from .test_server import _al_flying_log_bytes, _axis_flying_log_bytes, _flying_log_bytes, isolated_packaged_home  # noqa: F401


def _sampling(data, name):
    return analyze_flight(data, name, load_engine_config("912iS"), "912iS").header["sampling"]


def test_a_g3x_log_is_used_as_written():
    assert _sampling(_flying_log_bytes(), "log_20260101_120000_TEST.csv") == \
        {"interval_s": 1.0, "samples": 756, "grid_s": None, "filled_share": None}


def test_axis_logs_are_measured_before_the_grid():
    s = _sampling(_axis_flying_log_bytes(), "axis.csv")
    assert s["grid_s"] == 1.0 and s["interval_s"] == 1.0 and s["filled_share"] is not None
    s = _sampling(_al_flying_log_bytes(), "aircraft-log-N999XX-2026-10-14T120000.csv")
    assert s["grid_s"] == 1.0 and s["interval_s"] is not None


def test_a_skyview_session_s_own_cadence():
    """SkyView logs every 5 s with the engine off, faster in flight."""
    every5 = _sampling(_csv(_session(60, cadence=5.0)), NAME)
    assert (every5["interval_s"], every5["samples"], every5["grid_s"]) == (5.0, 60, 1.0) and every5["filled_share"] > 0.7
    quarter = _sampling(_csv(_session(400, cadence=0.25)), NAME)
    assert quarter["interval_s"] == 0.25 and quarter["filled_share"] == 0.0


def test_the_resampling_note_states_the_measured_rate():
    from slingology_eis.operations import analyze_flight as af
    q = af(_csv(_session(60, cadence=5.0)), NAME, load_engine_config("912iS"), "912iS").quality
    note, = [d for d in q if (d.code if hasattr(d, "code") else d["code"]) == "LOG_RESAMPLED_TO_1HZ"]
    msg = note.message if hasattr(note, "message") else note["message"]
    assert msg.startswith("Logged at one row every 5 s; put on a 1-second grid")


# ── Review of a145fc5 ────────────────────────────────────────────────────────

def _aircraft_log_at(cadence_s: float) -> tuple[bytes, int]:
    """The synthetic aircraft log with its millisecond clock re-spaced."""
    import pandas as pd
    lines = _al_flying_log_bytes().decode().split("\n")
    head, rows = lines[:3], [r for r in lines[3:] if r.strip()]
    t0 = pd.Timestamp("2026-10-14T11:59:20.250Z")
    out = [(t0 + pd.Timedelta(seconds=i * cadence_s)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z," + r.split(",", 1)[1]
           for i, r in enumerate(rows)]
    return ("\n".join(head + out) + "\n").encode(), len(out)


def test_h02_an_aircraft_log_is_measured_on_its_own_clock():
    """Before rounding to the second and dropping duplicates: 0.25 s read as
    1.0 s and 200 rows, 0.98 s as 780 rows, 1.2 s as 1.0 s."""
    import pytest
    for cadence in (0.25, 0.98, 1.2):
        data, n = _aircraft_log_at(cadence)
        s = _sampling(data, "aircraft-log-N999XX-2026-10-14T120000.csv")
        assert s["interval_s"] == pytest.approx(cadence, abs=0.002) and s["samples"] == n, cadence


def test_h02_whole_second_and_fine_clocks():
    from slingology_eis.loader import native_sampling
    # An AXIS SD card at ~0.83 Hz: its whole-second times step 1 or 2 s.
    steps = [0] + [1, 1, 1, 1, 2] * 40
    import itertools
    t = list(itertools.accumulate(steps))
    assert native_sampling([float(x) for x in t]) == (1.2, len(t))
    assert native_sampling([0.0, 1.0, 1.0, 2.0, 3.0]) == (0.75, 5)          # a repeated second is a row
    assert native_sampling([0.06 + 0.25 * i for i in range(400)]) == (0.25, 400)
    assert native_sampling([0.0, 1.0, 2.0, 600.0, 601.0]) == (1.0, 5)       # a pause is not the rate


def test_h03_no_valid_interval_is_none_not_infinity():
    from slingology_eis.loader import native_sampling
    assert native_sampling([5.0, 5.0, 5.0]) == (None, 3)                    # repeated times
    assert native_sampling([5.0]) == (None, 1)                              # one row
    assert native_sampling([]) == (None, 0)
    assert native_sampling([float("nan"), float("inf")])[0] is None


def test_h03_a_skyview_session_with_repeated_session_time():
    from slingology_eis.operations import analyze_flight as af
    rows = _session(30, cadence=0.0)                                        # every Session Time the same
    fa = af(_csv(rows), NAME, load_engine_config("912iS"), "912iS")
    assert fa.header["sampling"]["interval_s"] is None
    note, = [d for d in fa.quality if (d.code if hasattr(d, "code") else d["code"]) == "LOG_RESAMPLED_TO_1HZ"]
    msg = note.message if hasattr(note, "message") else note["message"]
    assert msg.startswith("Logged at an unknown rate")


def test_h04_a_disconnected_folder_is_not_a_missing_upload(tmp_path, isolated_packaged_home):  # noqa: F811
    import pytest
    from slingology_eis import host, workspace as ws
    from slingology_eis.host import RpcError
    from .test_ground_runs import _off
    from .test_uploaded_preview import _ctx
    ctx = _ctx()
    host.dispatch("create_workspace", {"name": "h04", "engine_model": "912iS"}, ctx)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / NAME).write_bytes(_off())
    host.dispatch("add_log_folder", {"path": str(logs)}, ctx)
    host.dispatch("scan_workspace", {}, ctx)
    e, = host.dispatch("list_exclusions", {}, ctx)["entries"]
    logs.rename(tmp_path / "away")
    with pytest.raises(RpcError) as err:
        host.dispatch("preview_excluded_log", {"filename": e["filename"]}, ctx)
    assert err.value.code == "SOURCE_UNAVAILABLE" and "uploaded" not in str(err.value)
    assert host.dispatch("include_excluded_log", {"filename": e["filename"]}, ctx)["outcome"] == "unavailable"
