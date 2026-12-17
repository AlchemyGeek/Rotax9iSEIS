"""#8 (Spec 01 v0.36): each analysis records how its log was sampled — the
median interval between its own rows, and the 1-second grid it was put on
(with the share filled in), if any. Synthetic logs only."""
from __future__ import annotations

from slingology_eis.limits import load_engine_config
from slingology_eis.operations import analyze_flight

from .test_dynon_loader import NAME, _csv, _session
from .test_server import _al_flying_log_bytes, _axis_flying_log_bytes, _flying_log_bytes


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
