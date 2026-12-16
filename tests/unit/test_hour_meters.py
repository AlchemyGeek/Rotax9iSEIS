"""#8: every hour meter a log records, start and end, labelled — and an end
the log doesn't record marked as estimated. Synthetic logs only."""
from __future__ import annotations

import pytest

from slingology_eis import host, workspace as ws
from slingology_eis.limits import load_engine_config
from slingology_eis.operations import analyze_flight

from .test_dynon_loader import NAME, _csv, _session
from .test_server import (_al_flying_log_bytes, _axis_flying_log_bytes, _flying_log_bytes, _flying_rows,
                          isolated_packaged_home)  # noqa: F401


def _skyview(tach=True):
    """A SkyView flight whose three meters advance over it, as the owner's do."""
    prof = _flying_rows(n_cruise=700) + [(2000, 10, 100.0, 0)] * 30 + [(0, 0, 100.0, 0)] * 5
    n = len(prof)

    def values(i, _st):
        rpm, ias, alt, vs = prof[i]
        f = i / (n - 1)
        return {"TACH (CAN)": rpm, "RPM L": rpm, "Indicated Airspeed (knots)": ias, "Pressure Altitude (ft)": alt,
                "Vertical Speed (ft/min)": vs, "FLOW (CAN)": 6.5 if rpm else 0,
                "Tach Time": round(292.7 + 0.3 * f, 1) if tach else None,
                "Hobbs Time": round(383.6 + 0.4 * f, 1), "ENGINE TIME (CAN)": round(378.6 + 0.3 * f, 1)}
    return _csv(_session(n, anchor="2026-11-28 16:34:55", values=values))


def _header(data, name):
    return analyze_flight(data, name, load_engine_config("912iS"), "912iS").header


def test_skyview_reports_tach_can_engine_time_and_hobbs():
    h = _header(_skyview(), NAME)
    assert [(m["label"], m["start"], m["end"], m["end_estimated"]) for m in h["meters"]] == [
        ("Tach", 292.7, 293.0, False), ("CAN engine", 378.6, 378.9, False), ("Hobbs", 383.6, 384.0, False)]
    assert (h["engine_hours_start"], h["engine_hours_end"]) == (292.7, 293.0)       # the first meter, as before


def test_without_tach_the_fallback_is_named():
    h = _header(_skyview(tach=False), NAME)
    assert [m["label"] for m in h["meters"]] == ["Hobbs", "CAN engine"]
    assert h["engine_hours_start"] == 383.6                                        # engine_hours from Hobbs, labelled


def test_g3x_has_engine_and_airframe_at_the_start_and_an_estimated_end():
    h = _header(_flying_log_bytes(), "log_20260101_120000_TEST.csv")
    (engine, airframe) = h["meters"]
    assert (engine["label"], engine["start"], engine["end_estimated"]) == ("Engine", 20.1, True)
    assert engine["end"] == h["engine_hours_end"] > 20.1
    assert (airframe["label"], airframe["start"], airframe["end"], airframe["end_estimated"]) == ("Airframe", 10.5, None, False)


def test_axis_reads_tach_from_its_column():
    m, = _header(_axis_flying_log_bytes(), "axis.csv")["meters"]
    assert (m["label"], m["start"], m["end"], m["end_estimated"]) == ("Tach", 119.6, 119.6, False)


def test_an_aircraft_log_reads_tach_out_and_in():
    m, = _header(_al_flying_log_bytes(), "aircraft-log-N999XX-2026-10-14T120000.csv")["meters"]   # its Hobbs is blank
    assert (m["label"], m["start"], m["end"], m["end_estimated"]) == ("Tach", 119.6, 119.9, False)


def test_the_flight_list_names_its_meter(isolated_packaged_home):  # noqa: F811
    ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "#8", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _skyview(), "filename": NAME}]}, ctx)
    row, = [r for r in host.dispatch("list_flights_with_status", {}, ctx)["rows"] if r["flight_id"]]
    assert row["engine_hours"] == 293.0
    assert (row["meter"]["label"], row["meter"]["start"], row["meter"]["end"]) == ("Tach", 292.7, 293.0)
