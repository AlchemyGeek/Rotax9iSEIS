"""#8: every hour meter a log records, start and end, labelled; one primary
meter, which engine_hours_start/end are read from; only its missing end is
estimated (Spec 01 v0.34 §8.3.1). Synthetic logs only."""
from __future__ import annotations

import pytest

from slingology_eis import host, workspace as ws
from slingology_eis.limits import load_engine_config
from slingology_eis.operations import analyze_flight

from .test_dynon_loader import NAME, _csv, _session
from .test_server import (_al_flying_log_bytes, _axis_flying_log_bytes, _flying_log_bytes, _flying_rows,
                          isolated_packaged_home)  # noqa: F401


def _skyview(tach=True, override=None):
    """A SkyView flight whose three meters advance over it, as the owner's do.
    `override(col, i, n, value)` may replace a meter's reading (None: blank)."""
    prof = _flying_rows(n_cruise=700) + [(2000, 10, 100.0, 0)] * 30 + [(0, 0, 100.0, 0)] * 5
    n = len(prof)

    def values(i, _st):
        rpm, ias, alt, vs = prof[i]
        f = i / (n - 1)
        return {"TACH (CAN)": rpm, "RPM L": rpm, "Indicated Airspeed (knots)": ias, "Pressure Altitude (ft)": alt,
                "Vertical Speed (ft/min)": vs, "FLOW (CAN)": 6.5 if rpm else 0,
                "Tach Time": round(292.7 + 0.3 * f, 1) if tach else None,
                "Hobbs Time": round(383.6 + 0.4 * f, 1), "ENGINE TIME (CAN)": round(378.6 + 0.3 * f, 1)}
    if override is not None:
        base = values
        values = lambda i, st: {k: (override(k, i, n, v) if k in METERS else v) for k, v in base(i, st).items()}  # noqa: E731
    return _csv(_session(n, anchor="2026-11-28 16:34:55", values=values))


METERS = ("Tach Time", "Hobbs Time", "ENGINE TIME (CAN)")
AL_NAME = "aircraft-log-N999XX-2026-10-14T120000.csv"


def _meters(h):
    return [(m["label"], m["start"], m["end"], m["primary"], m["end_estimated"]) for m in h["meters"]]


def _header(data, name):
    return analyze_flight(data, name, load_engine_config("912iS"), "912iS").header


def test_skyview_reports_tach_can_engine_time_and_hobbs():
    h = _header(_skyview(), NAME)
    assert _meters(h) == [("Tach", 292.7, 293.0, True, False), ("CAN engine", 378.6, 378.9, False, False),
                          ("Hobbs", 383.6, 384.0, False, False)]
    assert (h["engine_hours_start"], h["engine_hours_end"]) == (292.7, 293.0)       # the primary meter


def test_without_tach_the_fallback_is_named():
    h = _header(_skyview(tach=False), NAME)
    assert [(m["label"], m["primary"]) for m in h["meters"]] == [("Hobbs", True), ("CAN engine", False)]
    assert (h["engine_hours_start"], h["engine_hours_end"]) == (383.6, 384.0)      # engine_hours from Hobbs, as before


def test_g3x_has_engine_and_airframe_at_the_start_and_an_estimated_end():
    h = _header(_flying_log_bytes(), "log_20260101_120000_TEST.csv")
    (engine, airframe) = h["meters"]
    assert (engine["label"], engine["start"], engine["end_estimated"]) == ("Engine", 20.1, True)
    assert engine["end"] == h["engine_hours_end"] > 20.1
    assert engine["primary"] and not airframe["primary"]
    assert (airframe["label"], airframe["start"], airframe["end"], airframe["end_estimated"]) == ("Airframe", 10.5, None, False)


def test_axis_reads_tach_from_its_column():
    h = _header(_axis_flying_log_bytes(), "axis.csv")
    assert _meters(h) == [("Tach", 119.6, 119.6, True, False)]
    # R01: the recorded end, not start + duration, so the list and the
    # analytics (Trends, Events' tach axis) read the same figure.
    assert (h["engine_hours_start"], h["engine_hours_end"]) == (119.6, 119.6)


def test_an_aircraft_log_reads_tach_out_and_in():
    h = _header(_al_flying_log_bytes(), AL_NAME)                   # its Hobbs is blank
    assert _meters(h) == [("Tach", 119.6, 119.9, True, False)]
    assert (h["engine_hours_start"], h["engine_hours_end"]) == (119.6, 119.9)


def test_the_flight_list_names_its_meter(isolated_packaged_home):  # noqa: F811
    ctx = host.new_context(log_sources=ws.DISK, emit_progress=lambda s, u: None, deliver_file=lambda p, n: str(p))
    host.dispatch("create_workspace", {"name": "#8", "engine_model": "912iS"}, ctx)
    host.dispatch("import_files", {"files": [{"content": _skyview(), "filename": NAME}]}, ctx)
    row, = [r for r in host.dispatch("list_flights_with_status", {}, ctx)["rows"] if r["flight_id"]]
    assert row["engine_hours"] == 293.0
    assert (row["meter"]["label"], row["meter"]["start"], row["meter"]["end"]) == ("Tach", 292.7, 293.0)


# ── Review findings R01–R05 ──────────────────────────────────────────────────

def test_r02_a_can_only_recording_has_no_primary_meter():
    """CAN engine time is shown but never primary: engine_hours stays unknown,
    as before #8, and nothing is estimated."""
    h = _header(_skyview(override=lambda k, i, n, v: v if k == "ENGINE TIME (CAN)" else None), NAME)
    assert _meters(h) == [("CAN engine", 378.6, 378.9, False, False)]
    assert (h["engine_hours_start"], h["engine_hours_end"]) == (None, None)


def test_r03_aircraft_log_without_tach_out_reads_tach_from_its_channel():
    """tach1Out blank but e1TachTime logged: Tach is still the primary meter,
    and Hobbs (in the header) is not promoted in its place."""
    data = _al_flying_log_bytes().replace(b"#hobbsOut=,hobbsIn=,tach1Out=119.6,", b"#hobbsOut=301.2,hobbsIn=301.6,tach1Out=,", 1)
    h = _header(data, AL_NAME)
    assert [(m["label"], m["primary"]) for m in h["meters"]] == [("Tach", True), ("Hobbs", False)]
    assert (h["engine_hours_start"], h["engine_hours_end"]) == (119.6, 119.9)   # channel start, header tach1In


def test_r04_end_only_metadata_is_not_shown_as_a_start():
    data = _al_flying_log_bytes().replace(b"#hobbsOut=,hobbsIn=,", b"#hobbsOut=,hobbsIn=301.6,", 1)
    hobbs = next(m for m in _header(data, AL_NAME)["meters"] if m["label"] == "Hobbs")
    assert (hobbs["start"], hobbs["end"], hobbs["end_estimated"]) == (None, 301.6, False)


@pytest.mark.parametrize("bad", ["0", "nan", "inf", "-3", "x"])
def test_r04_unusable_header_readings_are_dropped(bad):
    data = _al_flying_log_bytes().replace(b"#hobbsOut=,hobbsIn=,", f"#hobbsOut={bad},hobbsIn={bad},".encode(), 1)
    assert [m["label"] for m in _header(data, AL_NAME)["meters"]] == ["Tach"]


def test_r04_a_reset_meter_keeps_its_start_only():
    """Hobbs reads lower at the end than at the start: the end is a reset or a
    bad reading, so it is dropped — and, Hobbs not being primary, not estimated."""
    h = _header(_skyview(override=lambda k, i, n, v: (1.2 if i > n // 2 else v) if k == "Hobbs Time" else v), NAME)
    hobbs = next(m for m in h["meters"] if m["label"] == "Hobbs")
    assert (hobbs["start"], hobbs["end"], hobbs["end_estimated"], hobbs["end_rejected"]) == (383.6, None, False, True)


def test_r04_zero_readings_are_an_unset_meter():
    h = _header(_skyview(override=lambda k, i, n, v: 0 if k == "Tach Time" else v), NAME)
    assert h["meters"][0]["label"] == "Hobbs" and h["engine_hours_start"] == 383.6


def test_r04_a_meter_first_seen_late_has_no_start_reading():
    """Tach blank for the first five minutes: its first reading isn't the
    flight's start, so there is no Tach start — and with no start Tach can't
    be primary; Hobbs, as before, is."""
    h = _header(_skyview(override=lambda k, i, n, v: None if k == "Tach Time" and i < 300 else v), NAME)
    tach = next(m for m in h["meters"] if m["label"] == "Tach")
    assert (tach["start"], tach["end"], tach["primary"]) == (None, 293.0, False)
    assert (h["meters"][0]["label"], h["engine_hours_start"]) == ("Hobbs", 383.6)


def test_r04_a_meter_last_seen_early_has_no_end_reading():
    h = _header(_skyview(override=lambda k, i, n, v: None if k == "Tach Time" and i > n - 300 else v), NAME)
    tach = h["meters"][0]
    assert (tach["label"], tach["start"], tach["primary"]) == ("Tach", 292.7, True)
    assert tach["end_estimated"] and tach["end"] == h["engine_hours_end"]       # R05: the primary's end, estimated


def test_r05_only_the_primary_meter_is_ever_estimated():
    """A G3X header with airframe hours and no engine hours: Airframe is not
    primary, so it gets no estimated end (Gemini's note)."""
    data = _flying_log_bytes()
    first, rest = data.split(b"\n", 1)
    first = first.replace(b'engine_hours="20.1"', b'engine_hours=""')
    assert first != data.split(b"\n", 1)[0]
    h = _header(first + b"\n" + rest, "log_20260101_120000_TEST.csv")
    assert _meters(h) == [("Airframe", 10.5, None, False, False)]
    assert h["engine_hours_end"] is None


def test_r04_a_reading_seen_within_the_edge_counts_as_the_boundary():
    """CAN engine time first seen 90 s in (the ECU booting): within 180 s,
    half the shown 0.1 h, so it is still the start reading."""
    h = _header(_skyview(override=lambda k, i, n, v: None if k == "ENGINE TIME (CAN)" and i < 90 else v), NAME)
    can = next(m for m in h["meters"] if m["label"] == "CAN engine")
    assert (can["start"], can["end"]) == (378.6, 378.9)


# ── Second review, R07–R09 ───────────────────────────────────────────────────

def test_r07_a_primary_meter_reset_mid_flight_is_not_estimated():
    """Tach drops mid-flight and climbs back above its start by the end: the
    endpoints alone look fine, but a meter never runs backwards, so the end
    is rejected — and, rejected rather than missing, it is not estimated."""
    def tach(k, i, n, v):
        return (v - 0.2 if n // 3 < i < n // 2 else v) if k == "Tach Time" else v
    h = _header(_skyview(override=tach), NAME)
    t = h["meters"][0]
    assert (t["label"], t["primary"], t["start"], t["end"], t["end_rejected"], t["end_estimated"]) == \
        ("Tach", True, 292.7, None, True, False)
    assert (h["engine_hours_start"], h["engine_hours_end"]) == (292.7, None)


def test_r07_an_invalid_header_end_is_rejected_not_estimated():
    data = _al_flying_log_bytes().replace(b"tach1In=119.9,", b"tach1In=inf,", 1)
    h = _header(data, AL_NAME)
    t = h["meters"][0]
    assert (t["start"], t["end"], t["end_rejected"], t["end_estimated"]) == (119.6, None, True, False)
    assert h["engine_hours_end"] is None


def test_r07_a_blank_header_end_is_missing_and_comes_from_the_channel():
    """Blank is missing, not rejected: the tach channel's last reading fills it."""
    data = _al_flying_log_bytes().replace(b"tach1In=119.9,", b"tach1In=,", 1)
    t = _header(data, AL_NAME)["meters"][0]
    assert (t["end_rejected"], t["end_estimated"]) == (False, False) and t["end"] is not None


@pytest.mark.parametrize("bad", ["0", "-3", "inf", "nan", "x"])
def test_r08_g3x_header_readings_are_validated_like_every_format(bad):
    first, rest = _flying_log_bytes().split(b"\n", 1)
    first = first.replace(b'engine_hours="20.1"', f'engine_hours="{bad}"'.encode()) \
                 .replace(b'airframe_hours="10.5"', f'airframe_hours="{bad}"'.encode())
    h = _header(first + b"\n" + rest, "log_20260101_120000_TEST.csv")
    assert h["meters"] == [] and (h["engine_hours_start"], h["engine_hours_end"]) == (None, None)


def test_r09_one_observation_is_a_start_not_also_an_end():
    """A single Hobbs reading in the first seconds of a very short recording
    is within 180 s of both edges; it is reported once, as the start."""
    h = _header(_skyview(override=lambda k, i, n, v: (v if i == 0 else None) if k == "Hobbs Time" else v), NAME)
    hobbs = next(m for m in h["meters"] if m["label"] == "Hobbs")
    assert (hobbs["start"], hobbs["end"], hobbs["end_estimated"]) == (383.6, None, False)


def test_r09_one_observation_near_both_edges_is_reported_once():
    """A 100 s recording with one Tach reading: within 180 s of both edges,
    but one observation, so it is the start only — never start and end."""
    from slingology_eis.loader import _channel_meter
    t = list(range(100))
    m = _channel_meter("tach", "Tach", t, [None] * 50 + [292.7] + [None] * 49)
    assert (m["start"], m["end"], m["end_rejected"]) == (292.7, None, False)
    two = _channel_meter("tach", "Tach", t, [292.7] + [None] * 98 + [292.8])
    assert (two["start"], two["end"]) == (292.7, 292.8)                      # two readings: both kept


def test_r07_a_faulty_reading_after_the_last_good_one_rejects_the_end():
    from slingology_eis.loader import _channel_meter
    m = _channel_meter("tach", "Tach", range(6), [292.7, 292.7, 292.8, 292.8, float("inf"), -1])
    assert (m["end"], m["end_rejected"]) == (None, True)
    z = _channel_meter("tach", "Tach", range(6), [292.7, 292.7, 292.8, 292.8, 0, 0])   # trailing zeros: unset, not a fault
    assert (z["end"], z["end_rejected"]) == (292.8, False)
