"""
Dynon SkyView USER_LOG_DATA logs: format detection and the file name's
metadata, ragged power-off rows, one log unit per power cycle (`#sNN`),
the session clock (GPS after lock, the leap-second step, System Time when
there is no fix), the 1 Hz grid, CAN-over-analog engine channels and
their units, the Dynon side files a listing leaves out, and the folder
and workspace paths that file each session on its own.

The last test runs a Dynon folder through the host by every call path
(in-process, HTTP, Pyodide in Node — the last needs `cd web && npm ci`).

Synthetic logs only: the header is the SkyView's column layout; ident,
serial, times and positions are invented.
"""
from __future__ import annotations

import pandas as pd
import pytest

from slingology_eis import exclusions as X
from slingology_eis import loader as L
from slingology_eis import workspace as ws
from slingology_eis.log_sources import DiskLogSource, SuppliedLogSource, is_log_name
from slingology_eis.phases import AIRBORNE_PHASES, detect_phases

from .test_server import _flying_log_bytes, _flying_rows, rpc
from .test_server import _node_host, isolated_packaged_home, registry_server  # noqa: F401  (fixtures)

HEADER = (
    "Session Time,GPS Fix Quality,Number of Satellites,GPS Date & Time,Latitude (deg),Longitude (deg),"
    "GPS Altitude (feet),Ground Speed (knots),Ground Track (deg),Mag Var (deg),Cross Track Error (NM),"
    "Destination Waypoint ID,Range to Destination (NM),Bearing to Destination (deg),System Time,Pitch (deg),"
    "Roll (deg),Magnetic Heading (deg),Indicated Airspeed (knots),Pressure Altitude (ft),Turn Rate (deg/s),"
    "Lateral Accel (g),Vertical Accel(g),Angle of Attack (%),Vertical Speed (ft/min),OAT (deg C),"
    "True Airspeed (knots),Barometer Setting (inHg),Density Altitude (ft),Wind Direction (deg),"
    "Wind Speed (knots),Heading Bug (deg),Altitude Bug (ft),Airspeed Bug (knots),Vertical Speed Bug (ft/min),"
    "Course (deg),CDI Source Type,CDI Source Port,CDI Scale (NM),CDI Deflection (%),Glideslope (%),AP Engaged,"
    "AP Roll Mode,AP Roll Force,AP Roll Position (steps),AP Roll Slip (bool),AP Pitch Force,"
    "AP Pitch Position (steps),AP Pitch Slip (bool),AP Yaw Force,AP Yaw Position,AP Yaw Slip (bool),"
    "Transponder Status,Transponder Reply (bool),Transponder Identing (bool),Transponder Code (octal),"
    "Oil Pressure (PSI),Oil Temp (deg C),RPM L,RPM R,Manifold Pressure (inHg),Fuel Flow 1 (gal/hr),"
    "Fuel Flow 2 (gal/hr),Total Fuel Flow (gal/hr),Fuel Pressure (PSI),Fuel Level L (gal),Fuel Level R (gal),"
    "Fuel Remaining (gal),Volts 1,Volts 2,Amps,Hobbs Time,Tach Time,"
    + ",".join(f"Thermocouple {n} (deg C)" for n in range(1, 15)) + ","
    + ",".join(f"GP Input {n}" for n in range(1, 14)) + ","
    "Contacts,Percent Power,EGT Leaning State,TACH (CAN),FLOW (CAN),MAP (CAN),OIL PRES (CAN),OIL TEMP (CAN),"
    "COOLNT (CAN),A VOLTS (CAN),EGT 1 (CAN),EGT 2 (CAN),EGT 3 (CAN),EGT 4 (CAN),ENGINE TIME (CAN),"
    "A SENSOR STS (CAN 1500),A SENSOR STS (CAN 1504),A DEVICE STS (CAN 1508),A DEVICE STS (CAN 1512),"
    "B SENSOR STS (CAN 1516),B SENSOR STS (CAN 1520),B DEVICE STS (CAN 1524),B DEVICE STS (CAN 1528),"
    "B VOLTS (CAN),THROTTLE (CAN),ENGINE STATUS (CAN),"
)
COLS = HEADER.split(",")
NAME = "2026-12-12-N000DY-SN00001-17.6.0.30385-USER_LOG_DATA.csv"
T = pd.Timestamp

# The engine's readings, as the ECU (CAN, °F) and the analog senders (°C)
# report them — RPM 0: a session of these alone is a SkyView *ground
# session*, avionics on and the engine not running, which is skipped
# (Spec 02 v0.30 §5.11.2). RUNNING adds the RPM of an idling engine: a
# session that runs it is a ground run, which is a flight.
ENGINE = {
    "TACH (CAN)": 0, "RPM L": 0, "RPM R": 0, "OIL PRES (CAN)": 55, "Oil Pressure (PSI)": 55,
    "OIL TEMP (CAN)": 185, "Oil Temp (deg C)": 85, "COOLNT (CAN)": 160, "Manifold Pressure (inHg)": 15.0,
    "MAP (CAN)": 7, "FLOW (CAN)": 1.5, "Total Fuel Flow (gal/hr)": 1.5, "Fuel Pressure (PSI)": 40.5,
    "EGT 1 (CAN)": 1200, "EGT 2 (CAN)": 1210, "EGT 3 (CAN)": 1190, "EGT 4 (CAN)": 1205,
    "Indicated Airspeed (knots)": 0, "Pressure Altitude (ft)": 100, "Barometer Setting (inHg)": 29.92,
    "Vertical Speed (ft/min)": 0, "OAT (deg C)": 20, "Volts 1": 13.8, "Tach Time": 293.4, "Hobbs Time": 384.8,
}


RUNNING = {"TACH (CAN)": 2000, "RPM L": 1995, "RPM R": 2005}


def _row(st: float, **vals) -> str:
    r = [""] * len(COLS)
    r[COLS.index("Session Time")] = f"{st:.2f}"
    for k, v in vals.items():
        r[COLS.index(k)] = "" if v is None else str(v)
    return ",".join(r)


def _session(
    n: int, *, anchor: str | None = "2026-12-12 13:00:00", cadence: float = 1.0, st0: float = 0.06,
    lock_after_s: float = 0.0, gps_time_until_s: float | None = None, system_time: str | None = "",
    values=None,
) -> list[str]:
    """n rows of one power cycle. `anchor` is the UTC time at Session Time 0
    (None: no GPS fix at all); before `lock_after_s` the GPS columns are
    blank; before `gps_time_until_s` the receiver reports GPS time, 18 s
    ahead of UTC. `system_time` is the display clock at Session Time 0
    (default: the anchor's). `values(i, st)` returns the row's readings."""
    a = T(anchor) if anchor else None
    sys0 = (a.strftime("%H:%M:%S") if a is not None else None) if system_time == "" else system_time
    out = []
    for i in range(n):
        st = st0 + i * cadence
        v = dict(ENGINE)
        if values is not None:
            v.update(values(i, st))
        if a is not None and st >= lock_after_s:
            g = a + pd.Timedelta(seconds=int(st))
            if gps_time_until_s is not None and st < gps_time_until_s:
                g += pd.Timedelta(seconds=18)
            v.update({
                "GPS Date & Time": g.strftime("%Y-%m-%d %H:%M:%S"), "GPS Fix Quality": 2,
                "Latitude (deg)": "+27.00000", "Longitude (deg)": "-82.00000",
            })
        if sys0 is not None:
            s = T("2000-01-01 " + sys0) + pd.Timedelta(seconds=int(st))
            v["System Time"] = s.strftime("%H:%M:%S")
        out.append(_row(st, **v))
    return out


def _flight(anchor: str = "2026-12-12 14:00:00", n_cruise: int = 700) -> list[str]:
    """A synthetic flight that clears the airborne gate and the 10-minute
    short-flight rule (the same profile the G3X tests fly)."""
    prof = _flying_rows(n_cruise=n_cruise) + [(2000, 10, 100.0, 0)] * 30 + [(0, 0, 100.0, 0)] * 5

    def values(i, _st):
        rpm, ias, alt, vs = prof[i]
        return {"TACH (CAN)": rpm, "RPM L": rpm, "Indicated Airspeed (knots)": ias, "Pressure Altitude (ft)": alt,
                "Vertical Speed (ft/min)": vs, "FLOW (CAN)": 6.5 if rpm else 0}
    return _session(len(prof), anchor=anchor, values=values)


def _csv(*sessions: list[str], between: list[str] | None = None, tail: str = "") -> bytes:
    """A file of power cycles in order; `between` rows go between them
    (a truncated power-off row, say)."""
    lines = [HEADER]
    for k, s in enumerate(sessions):
        if k and between:
            lines += between
        lines += s
    return ("\r\n".join(lines) + "\r\n" + tail).encode("ascii")


# ── Detection and the file name ──────────────────────────────────────────────

def test_a_dynon_log_is_recognised_and_named_from_its_file_name():
    df, info = L.load_log_bytes(_csv(_session(30)), NAME)
    assert info.source_format == "dynon" and info.product == "SkyView"
    assert (info.aircraft_ident, info.system_id, info.software_version) == ("N000DY", "00001", "17.6.0.30385")
    assert info.raw["download_date"] == "2026-12-12" and info.raw["part"] is None
    assert df["_source_file"].iloc[0] == NAME
    assert L.is_dynon_header(HEADER)
    assert not L.is_dynon_header("Date (yyyy-mm-dd),Time (hh:mm:ss),RPM")


def test_an_alert_file_is_not_read_as_a_log():
    # ALERT_DATA shares the session-clock columns but carries alert text only.
    alert = ("Session Time,GPS Fix Quality,Number of Satellites,GPS Date & Time,Latitude (deg),Longitude (deg),"
             "GPS Altitude (feet),Ground Speed (knots),Ground Track (deg),Mag Var (deg),System Time,"
             "Alert Type (Audio/Text),Action,Description,\r\n"
             "451.38,1,4,2026-12-12 13:07:31,+27.00000,-82.00000,0,1.0,222.6,+6.4,13:07:30,TEXT,HIDE,GPS LOST,\r\n")
    data = alert.encode()
    assert not L.is_dynon_header(alert.split("\r\n")[0])
    assert L.log_units(data, NAME.replace("USER_LOG_DATA", "ALERT_DATA")) == [
        (NAME.replace("USER_LOG_DATA", "ALERT_DATA"), L.source_key(data))]
    with pytest.raises(ValueError, match="unrecognised header format"):
        L.load_log_bytes(data, "renamed alerts.csv")


@pytest.mark.parametrize("name, ident, serial, part", [
    ("2026-12-03-N000DY-SN00001-17.6.0.30385-NEW-USER_LOG_DATA-PART_03.csv", "N000DY", "00001", 3),
    ("2026-12-12-N000DY-SN00001-17.6.0.30385-USER_LOG_DATA-PART_02.csv", "N000DY", "00001", 2),
    ("renamed by the pilot.csv", "", "", None),
])
def test_file_name_variants(name, ident, serial, part):
    _df, info = L.load_log_bytes(_csv(_session(10)), name)
    assert (info.aircraft_ident, info.system_id, info.raw["part"]) == (ident, serial, part)


def test_engine_hours_from_tach_time_else_hobbs():
    tach = _session(20, values=lambda i, st: {"Tach Time": 293.4 if i < 10 else 293.5})
    _df, info = L.load_log_bytes(_csv(tach), NAME)
    assert (info.engine_hours, info.engine_hours_end, info.airframe_hours) == (293.4, 293.5, 384.8)
    hobbs_only = _session(20, values=lambda i, st: {"Tach Time": None})
    _df, info = L.load_log_bytes(_csv(hobbs_only), NAME)
    assert info.engine_hours == 384.8


def test_a_garmin_log_is_one_unit_as_before():
    g3x = b'airframe_hours="1"\nDate (yyyy-mm-dd),Time (hh:mm:ss),RPM\n2026-01-01,12:00:00,0\n'
    assert L.log_units(g3x, "log_20260101_120000_KAWO.csv") == [("log_20260101_120000_KAWO.csv", L.source_key(g3x))]


# ── Ragged rows and power cycles ─────────────────────────────────────────────

def test_rows_cut_short_at_power_off_are_dropped():
    cut = "654.44,1,4,2026-12-12 13:10:54,+27.0"          # the last row written before power-off
    data = _csv(_session(40), _session(30, anchor="2026-12-12 15:00:00"), between=[cut], tail="12.06,1,")
    units = L.log_units(data, NAME)
    assert [u for u, _k in units] == [f"{NAME}#s01", f"{NAME}#s02"]
    df, info = L.load_log_bytes(data, units[0][0])
    assert info.raw["dropped_rows"] == 2 and len(df) == 40


def test_each_power_cycle_is_its_own_log_unit():
    data = _csv(_session(30, anchor="2026-12-10 10:00:00"),
                _session(90, anchor="2026-12-11 11:00:00"),
                _session(60, anchor="2026-12-12 12:00:00"))
    units = L.log_units(data, NAME)
    names = [u for u, _k in units]
    keys = [k for _u, k in units]
    assert names == [f"{NAME}#s01", f"{NAME}#s02", f"{NAME}#s03"]
    assert len(set(keys)) == 3 and L.source_key(data) not in keys
    assert keys == [L.unit_source_key(data, n) for n in names]
    starts = [L.load_log_bytes(data, n)[0]["datetime"].iloc[0] for n in names]
    assert starts == [T("2026-12-10 10:00:00"), T("2026-12-11 11:00:00"), T("2026-12-12 12:00:00")]
    _df, info = L.load_log_bytes(data, names[1])
    assert (info.raw["session"], info.raw["sessions"]) == (2, 3)
    # A plain name on a multi-session file: the longest session, under its unit name.
    df, _info = L.load_log_bytes(data, NAME)
    assert df["datetime"].iloc[0] == T("2026-12-11 11:00:00") and df["_source_file"].iloc[0] == names[1]
    assert [len(df) for df, _i in L.load_log_sessions_bytes(data, NAME)] == [30, 90, 60]
    with pytest.raises(ValueError, match="no session 4"):
        L.load_log_bytes(data, f"{NAME}#s04")


def test_a_single_session_file_is_one_plain_unit():
    data = _csv(_session(30))
    assert L.log_units(data, NAME) == [(NAME, L.source_key(data))]
    assert L.unit_source_key(data, NAME) == L.source_key(data)


def test_a_session_carried_over_from_an_earlier_file_is_marked():
    _df, info = L.load_log_bytes(_csv(_session(30, st0=632.0)), NAME)
    assert info.raw["continues_earlier_log"] is True
    _df, info = L.load_log_bytes(_csv(_session(30)), NAME)
    assert info.raw["continues_earlier_log"] is False


# ── The session clock ─────────────────────────────────────────────────────────

def test_rows_before_gps_lock_are_timed_from_session_time():
    df, info = L.load_log_bytes(_csv(_session(120, lock_after_s=45)), NAME)
    assert len(df) == 120 and df["datetime"].iloc[0] == T("2026-12-12 13:00:00")
    assert df["datetime"].is_monotonic_increasing and info.raw["time_source"] == "gps"
    assert (df["date"].iloc[0], df["time"].iloc[0], df["utc_offset"].iloc[0]) == ("2026-12-12", "13:00:00", "+00:00")


def test_the_leap_second_step_is_read_as_utc():
    # GPS time (UTC + 18 s) for the first 100 s, then UTC: the clock is UTC.
    df, _info = L.load_log_bytes(_csv(_session(400, gps_time_until_s=100)), NAME)
    assert df["datetime"].iloc[0] == T("2026-12-12 13:00:00")


def test_a_session_without_a_fix_takes_its_neighbours_date_and_the_system_time():
    data = _csv(_session(300, anchor="2026-12-11 15:00:00"),
                _session(40, anchor=None, system_time="16:20:24"))
    df, info = L.load_log_bytes(data, f"{NAME}#s02")
    assert df["datetime"].iloc[0] == T("2026-12-11 16:20:24") and len(df) == 40
    assert info.raw["time_source"] == "system_time"


def test_a_file_without_any_fix_takes_the_file_names_date():
    df, _info = L.load_log_bytes(_csv(_session(40, anchor=None, system_time="09:15:00")), NAME)
    assert df["datetime"].iloc[0] == T("2026-12-12 09:15:00")


# ── The 1 Hz grid ─────────────────────────────────────────────────────────────

def test_4hz_rows_become_one_row_per_second():
    df, info = L.load_log_bytes(_csv(_session(400, cadence=0.25)), NAME)
    assert len(df) == 100 and set(df["datetime"].diff().dropna().dt.total_seconds()) == {1.0}
    assert info.filled_share == 0.0 and info.raw["cadence_s"] == pytest.approx(0.25)


def test_5s_rows_are_filled_onto_the_1hz_grid():
    df, info = L.load_log_bytes(_csv(_session(20, cadence=5.0, values=lambda i, st: {"TACH (CAN)": 2000 + 100 * i})), NAME)
    assert len(df) == 96 and df["rpm"].notna().all()
    assert df.loc[df["datetime"] == T("2026-12-12 13:00:02"), "rpm"].iloc[0] == pytest.approx(2040)
    assert info.filled_share == pytest.approx(76 / 96)


def test_a_hole_longer_than_five_seconds_stays_missing():
    rows = _session(30) + _session(30, st0=50.06)          # 20 s with no rows, same power cycle
    df, _info = L.load_log_bytes(_csv(rows), NAME)
    hole = df[(df["datetime"] > T("2026-12-12 13:00:29")) & (df["datetime"] < T("2026-12-12 13:00:50"))]
    assert len(hole) == 20 and hole["rpm"].isna().all() and not hole["_filled"].any()


# ── Engine channels: CAN first, °F registry units ──────────────────────────────

def test_can_channels_are_preferred_and_analog_fills_their_gaps():
    def values(i, _st):
        if i < 5:
            return dict(RUNNING)
        # CAN gone silent: the analog senders carry on.
        return {"TACH (CAN)": None, "OIL TEMP (CAN)": None, "OIL PRES (CAN)": None, "FLOW (CAN)": None,
                "RPM L": 2100, "Oil Temp (deg C)": 90, "Oil Pressure (PSI)": 50, "Total Fuel Flow (gal/hr)": 1.2,
                "Manifold Pressure (inHg)": None, "MAP (CAN)": 12}
    df, info = L.load_log_bytes(_csv(_session(10, values=values)), NAME)
    first, last = df.iloc[0], df.iloc[-1]
    assert (first["rpm"], first["oil_temp_f"], first["oil_press_psi"], first["fuel_flow_gph"]) == (2000, 185, 55, 1.5)
    assert (last["rpm"], last["oil_press_psi"], last["fuel_flow_gph"]) == (2100, 50, 1.2)
    assert last["oil_temp_f"] == pytest.approx(194.0)                     # 90 °C
    # MAP: the analog inHg sender first; the ECU's whole-psi MAP only without it.
    assert first["map_inhg"] == 15.0 and last["map_inhg"] == pytest.approx(12 * 2.036021)
    assert info.raw["can_temp_unit"] == "F"


def test_temperatures_reach_the_registry_in_fahrenheit():
    df, _info = L.load_log_bytes(_csv(_session(10)), NAME)
    r = df.iloc[0]
    assert (r["coolant_temp_f"], r["egt1_f"], r["egt4_f"]) == (160, 1200, 1205)
    assert r["oil_temp_c"] == pytest.approx(85.0) and r["coolant_temp_c"] == pytest.approx(71.11, abs=0.01)
    assert r["egt_spread_f"] == 20 and r["oat_c"] == 20                  # OAT stays °C
    assert r["baro_alt_ft"] == pytest.approx(100 - 0.9, abs=0.05)        # 29.92 set: pressure altitude


@pytest.mark.parametrize("column", ["OIL TEMP (CAN)", "Oil Temp (deg C)"])
@pytest.mark.parametrize("bad", ["ERR", "", "inf"])
@pytest.mark.parametrize("can_value,unit", [(85, "C"), (185, "F")])
def test_bad_oil_reading_does_not_break_a_second_session(column, bad, can_value, unit):
    def values(i, _st):
        row = {"OIL TEMP (CAN)": can_value}
        if i == 1:
            row[column] = bad
        return row

    data = _csv(_session(20, values=values),
                _session(20, anchor="2026-12-12 14:00:00", values=lambda i, st: {"OIL TEMP (CAN)": can_value}))
    assert len(L.log_units(data, NAME)) == 2
    df, info = L.load_log_bytes(data, NAME + "#s02")
    assert (info.raw["can_temp_unit"], info.raw["can_temp_unit_source"]) == (unit, "analog_check")
    assert df["oil_temp_f"].iloc[0] == pytest.approx(185)
    if bad == "ERR":
        assert L._dynon_parse(data).frame[column].iloc[1] == bad


def test_insufficient_valid_temperature_pairs_keep_the_existing_fallback():
    data = _csv(_session(10, values=lambda i, st: {"OIL TEMP (CAN)": "ERR" if i == 0 else 85}))
    _, info = L.load_log_bytes(data, NAME)
    assert (info.raw["can_temp_unit"], info.raw["can_temp_unit_source"]) == ("F", "assumed")


def test_can_temperatures_logged_in_celsius_are_converted():
    celsius = {"OIL TEMP (CAN)": 85, "COOLNT (CAN)": 71, "EGT 1 (CAN)": 650}
    df, info = L.load_log_bytes(_csv(_session(20, values=lambda i, st: celsius)), NAME)
    assert info.raw["can_temp_unit"] == "C"
    assert df["oil_temp_f"].iloc[0] == pytest.approx(185.0) and df["egt1_f"].iloc[0] == pytest.approx(1202.0)


def _throttle(fuel):
    """Rows alternating between idle (15 inHg) and full throttle (28 inHg) at
    100 ft pressure altitude; `fuel(map_inhg)` is the logged fuel pressure."""
    def values(i, _st):
        map_ = 15.0 if (i // 30) % 2 == 0 else 28.0
        return {**RUNNING, "Manifold Pressure (inHg)": map_, "Fuel Pressure (PSI)": round(fuel(map_), 2)}
    return values


def _gap_psi(map_inhg, press_alt_ft=100.0):
    return (29.921 * (1 - 6.8756e-6 * press_alt_ft) ** 5.2559 - map_inhg) * 0.491154


def test_fuel_pressure_logged_against_outside_air_is_referred_to_manifold_pressure():
    # The sensor entry without DIFF: the rail 43.5 psi above the airbox reads
    # 43.5 minus the outside-to-manifold gap.
    df, info = L.load_log_bytes(_csv(_session(240, values=_throttle(lambda m: 43.5 - _gap_psi(m)))), NAME)
    ev = info.raw["fuel_press_evidence"]
    assert info.raw["fuel_press_reference"] == "outside_air"
    assert ev["slope"] == pytest.approx(-1, abs=0.05) and ev["r"] <= -0.99 and ev["n"] == 240
    assert df["fuel_press_psi"].round(1).unique().tolist() == [43.5]
    assert df["fuel_press_logged_psi"].min() == pytest.approx(43.5 - _gap_psi(15.0), abs=0.01)


def test_fuel_pressure_logged_against_manifold_is_kept():
    # The DIFF sensor entry: SkyView already subtracted the gap.
    df, info = L.load_log_bytes(_csv(_session(240, values=_throttle(lambda m: 40.5))), NAME)
    assert info.raw["fuel_press_reference"] == "manifold"
    assert (df["fuel_press_psi"] == 40.5).all() and (df["fuel_press_logged_psi"] == 40.5).all()


def test_fuel_pressure_reference_unknown_without_throttle_changes():
    df, info = L.load_log_bytes(_csv(_session(240)), NAME)          # constant 15 inHg
    assert info.raw["fuel_press_reference"] == "unknown"
    assert (df["fuel_press_psi"] == 40.5).all() and (df["fuel_press_logged_psi"] == 40.5).all()


def test_fuel_pressure_without_rpm_or_manifold_is_not_corrected_as_if_stopped():
    """Review D04: a running row whose rpm or MAP is missing has no
    correction, rather than the logged (outside-air) value."""
    base = _throttle(lambda m: 43.5 - _gap_psi(m))

    def values(i, st):
        v = base(i, st)
        if i == 100:
            v.update({"TACH (CAN)": "", "RPM L": "", "RPM R": ""})
        if i == 101:
            v.update({"Manifold Pressure (inHg)": "", "MAP (CAN)": ""})
        return v
    df, info = L.load_log_bytes(_csv(_session(240, values=values)), NAME)
    assert info.raw["fuel_press_reference"] == "outside_air"
    assert df["fuel_press_psi"].iloc[[100, 101]].isna().all()
    assert df["fuel_press_psi"].dropna().round(1).unique().tolist() == [43.5]


def test_fuel_pressure_reference_needs_a_tight_outside_air_relation():
    """Review D08: a loose or too-shallow relation stays "unknown", as logged."""
    df, info = L.load_log_bytes(_csv(_session(240, values=_throttle(lambda m: 43.5 - 0.5 * _gap_psi(m)))), NAME)
    assert info.raw["fuel_press_reference"] == "unknown" and info.raw["fuel_press_evidence"]["slope"] == pytest.approx(-0.5, abs=0.05)
    assert (df["fuel_press_psi"] == df["fuel_press_logged_psi"]).all()


# ── Altimeter settings and phase detection (review D11) ───────────────────────

def _leg(dep_ft: float, dest_ft: float, *, touch_and_go: bool = False, cruise_s: int = 400) -> list[dict]:
    """One leg at 1 Hz, engine start to shutdown: rpm, IAS, ground speed,
    pressure altitude and vertical speed per row (no altimeter setting)."""
    rows = []

    def add(n, rpm, ias, pa, vs):
        for k in range(n):
            rows.append({"rpm": rpm, "ias": ias(k) if callable(ias) else ias,
                         "pa": pa(k) if callable(pa) else pa, "vs": vs})

    def climb(frm, to, ias=70):
        n = int((to - frm) / 700 * 60)
        add(n, 5500, ias, lambda k: frm + k * 700 / 60, 700)

    def descend(frm, to, ias):
        n = int((frm - to) / 500 * 60)
        add(n, 4000, ias, lambda k: frm - k * 500 / 60, -500)

    add(5, 0, 0, dep_ft, 0)                                    # power on
    add(60, 2000, 0, dep_ft, 0)                                # start, warm-up
    add(60, 2400, 10, dep_ft, 0)                               # taxi
    add(15, 5500, lambda k: 20 + k * 2.5, dep_ft, 0)           # take-off roll
    climb(dep_ft, dep_ft + 3000)
    add(cruise_s, 5000, 100, dep_ft + 3000, 0)
    if touch_and_go:
        descend(dep_ft + 3000, dep_ft, 70)
        add(10, 3000, 55, dep_ft, 0)                           # on the runway, power up again
        climb(dep_ft, dep_ft + 1000)
        add(120, 5000, 90, dep_ft + 1000, 0)
        dest_ft = dep_ft
        descend(dep_ft + 1000, dest_ft, 70)
    else:
        descend(dep_ft + 3000, dest_ft + 1000, 95)
        descend(dest_ft + 1000, dest_ft, 70)
    add(20, 1800, lambda k: 55 - k * 2.5, dest_ft, 0)          # landing roll
    add(60, 2000, 5, dest_ft, 0)                               # taxi in
    add(10, 0, 0, dest_ft, 0)                                  # shutdown
    return rows


def _mission_csv(rows: list[dict], setting=lambda i: 30.00, blank=lambda i: False) -> bytes:
    def values(i, _st):
        r = rows[i]
        gs = r["ias"] if r["ias"] > 0 else 0
        v = {"TACH (CAN)": r["rpm"], "RPM L": r["rpm"], "RPM R": r["rpm"], "Indicated Airspeed (knots)": r["ias"],
             "Ground Speed (knots)": gs, "Vertical Speed (ft/min)": r["vs"], "FLOW (CAN)": 6.5 if r["rpm"] else 0,
             "Pressure Altitude (ft)": round(r["pa"]), "Barometer Setting (inHg)": setting(i)}
        if blank(i):
            v["Pressure Altitude (ft)"] = ""
        return v
    return _csv(_session(len(rows), anchor="2026-12-12 14:00:00", values=values))


def _phased(data):
    df, info = L.load_log_bytes(data, NAME)
    return detect_phases(df, verbose=False), info


def _runs(phases):
    return [p for k, p in enumerate(phases) if k == 0 or phases[k - 1] != p]


ONE_LEG = _leg(100, 100)
TAXI_AT = 5 + 60 + 30                    # a row in the departure taxi
CRUISE_AT = 5 + 60 + 60 + 15 + 257 + 200  # a row in level flight
DESCENT_AT = CRUISE_AT + 200 + 150        # descending through about 1,750 ft above the field


def test_a_flight_flies_its_phases_in_order():
    df, _ = _phased(_mission_csv(ONE_LEG))
    assert _runs(df["phase"].tolist()) == [
        "PRE_START", "ENGINE_START", "WARMUP", "TAXI", "TAKEOFF_ROLL", "CLIMB", "CRUISE", "DESCENT",
        "APPROACH", "LANDING_ROLL", "TAXI", "SHUTDOWN"]
    assert df["phase"].iloc[CRUISE_AT] == "CRUISE"


def test_the_logged_pressure_altitude_and_setting_are_kept_and_the_indication_follows_the_setting():
    df, info = _phased(_mission_csv(ONE_LEG, setting=lambda i: 30.00 if i < CRUISE_AT else 29.70))
    assert df["press_alt_ft"].tolist() == [round(r["pa"]) for r in ONE_LEG]
    assert df["baro_inhg"].iloc[CRUISE_AT - 1] == 30.00 and df["baro_inhg"].iloc[CRUISE_AT] == 29.70
    pa = df["press_alt_ft"].iloc[CRUISE_AT]
    # The cockpit indication, row by row: the subscale offset at every height.
    before, after = df["indicated_alt_ft"].iloc[CRUISE_AT - 1], df["indicated_alt_ft"].iloc[CRUISE_AT]
    assert before == pytest.approx(pa + 73, abs=1) and after == pytest.approx(pa - 205, abs=1)
    # baro_alt_ft: the departure setting throughout, so it never steps.
    assert (df["baro_alt_ft"] - df["press_alt_ft"]).round(6).nunique() == 1
    assert df["baro_alt_ft"].iloc[CRUISE_AT] == pytest.approx(pa + 73, abs=1)
    bs = info.raw["baro_setting"]
    assert (bs["source"], bs["changes"], bs["departure_inhg"], bs["departure_basis"]) == ("logged", 1, 30.00, "takeoff")


def test_a_stale_power_up_setting_is_not_the_departure_setting():
    df, info = _phased(_mission_csv(ONE_LEG, setting=lambda i: 29.80 if i < 40 else 30.10))
    assert info.raw["baro_setting"]["departure_inhg"] == 30.10
    assert df["indicated_alt_ft"].iloc[0] < df["indicated_alt_ft"].iloc[40] == pytest.approx(df["baro_alt_ft"].iloc[0])


def test_without_a_logged_setting_there_is_no_indicated_altitude():
    """Pressure altitude isn't passed off as what the altimeter showed:
    Baro Alt falls back to it (the standard setting), Indicated Alt is
    absent, and the flight says which."""
    df, info = _phased(_mission_csv(ONE_LEG, setting=lambda i: ""))
    assert info.raw["baro_setting"]["source"] == "none" and info.raw["baro_setting"]["departure_inhg"] is None
    assert (df["baro_alt_ft"] == df["press_alt_ft"]).all() and "indicated_alt_ft" not in df.columns
    fa = _analysed(_mission_csv(ONE_LEG, setting=lambda i: ""))
    assert "indicated_alt_ft" not in fa.available_channels and "baro_alt_ft" in fa.available_channels
    note, = [q for q in fa.quality if _code(q) == "ALTITUDE_REFERENCE"]
    assert "No altimeter setting was logged" in _msg(note) and "no Indicated Alt" in _msg(note)


def test_before_the_first_logged_setting_the_indication_is_unknown():
    """Invalid or blank settings at power-up: no indication until the first
    valid one; a blank row later keeps the setting before it."""
    setting = lambda i: "" if i < 30 else (0 if i == 300 else 30.05)     # noqa: E731
    df, info = _phased(_mission_csv(ONE_LEG, setting=setting))
    assert df["indicated_alt_ft"].iloc[:30].isna().all() and df["indicated_alt_ft"].iloc[30:].notna().all()
    assert df["baro_alt_ft"].notna().all()                                  # the fixed reference has no hole
    assert info.raw["baro_setting"]["changes"] == 0
    note, = [q for q in _analysed(_mission_csv(ONE_LEG, setting=setting)).quality if _code(q) == "ALTITUDE_REFERENCE"]
    assert _msg(note).endswith("It has no value for the first 30 s, before the first logged setting.")
    assert info.raw["baro_setting"]["indicated_unknown_s"] == 30


def _analysed(data, name=NAME):
    from slingology_eis.limits import load_engine_config
    from slingology_eis.operations import analyze_flight
    return analyze_flight(data, name, load_engine_config("912iS"), "912iS")


def _code(q):
    return q["code"] if isinstance(q, dict) else q.code


def _msg(q):
    return q["message"] if isinstance(q, dict) else q.message


def test_indicated_altitude_is_its_own_chartable_channel():
    from slingology_eis.channels import CHANNEL_REGISTRY
    ind, baro = CHANNEL_REGISTRY["indicated_alt_ft"], CHANNEL_REGISTRY["baro_alt_ft"]
    assert ind.chartable and (ind.unit, ind.group, ind.source) == ("ft", "flight", "derived")
    assert ind.label == "Indicated Alt (reconstructed)" and ind.label != baro.label
    assert (baro.label, baro.description) == ("Baro Alt", "Baro-corrected altitude")     # Garmin's, unchanged
    fa = _analysed(_mission_csv(ONE_LEG, setting=lambda i: 30.00 if i < CRUISE_AT else 29.70))
    assert {"press_alt_ft", "baro_alt_ft", "indicated_alt_ft"} <= set(fa.available_channels)
    g3x = _analysed(_flying_log_bytes(), "log_20260101_120000_TEST.csv")
    assert "indicated_alt_ft" not in g3x.available_channels
    assert not [q for q in g3x.quality if _code(q) == "ALTITUDE_REFERENCE"]


def test_the_flight_says_which_altitude_is_which_and_the_maximum_uses_the_fixed_reference():
    # A lower setting picked up en route: the indication drops 280 ft, the
    # fixed reference doesn't, and the maximum altitude is the fixed one.
    data = _mission_csv(ONE_LEG, setting=lambda i: 30.00 if i < CRUISE_AT else 30.30)
    df, _ = L.load_log_bytes(data, NAME)
    fa = _analysed(data)
    assert fa.metrics["max_altitude_ft"]["value"] == round(df["baro_alt_ft"].max())
    assert df["indicated_alt_ft"].max() > df["baro_alt_ft"].max() + 250
    note, = [q for q in fa.quality if _code(q) == "ALTITUDE_REFERENCE"]
    assert _msg(note).startswith("Baro Alt holds one altimeter setting for the whole flight, 30.00 inHg "
                                 "(the setting at the take-off run); phases and the maximum altitude use it")
    assert "Indicated Alt (reconstructed) is what the altimeter showed" in _msg(note)
    assert "(1 change this flight)" in _msg(note)
    refs = note["refs"] if isinstance(note, dict) else note.refs
    assert refs == {"setting_source": "logged", "baro_alt_setting_inhg": "30.00", "setting_basis": "takeoff",
                    "setting_changes": "1"}


@pytest.mark.parametrize("case, setting", [
    # SkyView powers up with the setting it was shut down with; the pilot
    # dials in the current one during the warm-up.
    ("stale startup setting", lambda i: 29.80 if i < 40 else 30.10),
    # A setting 45 minutes old from the internet, corrected on the taxiway.
    ("ground adjustment before take-off", lambda i: 30.00 if i < TAXI_AT else 30.40),
    # The destination's setting picked up en route, in level flight.
    ("airborne adjustment in level flight", lambda i: 30.00 if i < CRUISE_AT else 29.70),
    # KSRQ's setting picked up on the way down, before the approach.
    ("airborne adjustment in the descent", lambda i: 30.00 if i < DESCENT_AT else 29.70),
    # Several changes, each of them a step.
    ("changes on the ground and en route", lambda i: [29.80, 30.10, 30.25, 29.90][min(i // 250, 3)]),
])
def test_an_altimeter_setting_change_moves_no_phase(case, setting):
    base, _ = _phased(_mission_csv(ONE_LEG))
    df, _ = _phased(_mission_csv(ONE_LEG, setting=setting))
    assert df["phase"].tolist() == base["phase"].tolist(), case
    assert df["press_alt_ft"].tolist() == base["press_alt_ft"].tolist()


def _by_indication(df):
    """Phases as they would come out with the row-by-row indication in baro_alt_ft."""
    return detect_phases(df.assign(baro_alt_ft=df["indicated_alt_ft"]), verbose=False)["phase"].tolist()


def test_measured_in_the_indication_a_setting_change_would_have_moved_phases():
    """Why baro_alt_ft holds one setting: phase detection reads it, and
    the same ground adjustment (+0.40 inHg, about 370 ft) in the
    indication hides the take-off."""
    df, _ = L.load_log_bytes(_mission_csv(ONE_LEG, setting=lambda i: 30.00 if i < TAXI_AT else 30.40), NAME)
    assert "TAKEOFF_ROLL" not in set(_by_indication(df))
    assert "TAKEOFF_ROLL" in set(detect_phases(df, verbose=False)["phase"])
    # A lower setting on the way down reads about 280 ft lower: an early approach.
    df, _ = L.load_log_bytes(_mission_csv(ONE_LEG, setting=lambda i: 30.00 if i < DESCENT_AT else 29.70), NAME)
    as_loaded = detect_phases(df, verbose=False)["phase"].tolist()
    assert _by_indication(df).index("APPROACH") < as_loaded.index("APPROACH") - 20


def test_arrival_at_a_higher_field_and_a_second_leg_from_it():
    rows = _leg(100, 1600) + _leg(1600, 100)
    setting = lambda i: 30.00 if i < len(rows) // 2 else 29.85      # noqa: E731 — the second field's setting
    df, _ = _phased(_mission_csv(rows, setting=setting))
    runs = _runs(df["phase"].tolist())
    assert runs.count("TAKEOFF_ROLL") == 2 and runs.count("CLIMB") >= 2
    first_shutdown = runs.index("SHUTDOWN")
    assert "TAXI" in runs[:first_shutdown] and runs[first_shutdown - 1] == "TAXI"   # landed, not still descending
    assert runs[-1] == "SHUTDOWN"


def test_a_touch_and_go_stays_in_the_air():
    df, _ = _phased(_mission_csv(_leg(100, 100, touch_and_go=True)))
    runs = _runs(df["phase"].tolist())
    first_approach = runs.index("APPROACH")
    assert runs[first_approach + 1] == "CLIMB"          # power up off the runway, no taxi in between
    assert runs.count("TAKEOFF_ROLL") == 1 and runs[-1] == "SHUTDOWN"


def test_missing_pressure_altitude_readings_move_no_phase():
    """A hole up to 5 s is filled on the 1 Hz grid; a longer one in level
    flight stays a hole and moves nothing. (Below 100 kt in the descent,
    phases.py reads a hole as 0 ft — its behaviour for every format.)"""
    base, _ = _phased(_mission_csv(ONE_LEG))
    gaps = set(range(TAXI_AT, TAXI_AT + 3)) | set(range(CRUISE_AT, CRUISE_AT + 40))
    df, _ = _phased(_mission_csv(ONE_LEG, blank=lambda i: i in gaps))
    assert df["press_alt_ft"].iloc[CRUISE_AT + 10:CRUISE_AT + 30].isna().all()      # a long hole stays a hole
    assert df["phase"].tolist() == base["phase"].tolist()


@pytest.mark.xfail(reason="upstream finding docs/upstream-findings/phases-missing-altitude.md: "
                          "phases.py reads a missing altitude as 0 ft", strict=True)
def test_a_long_altitude_hole_in_the_descent_moves_no_phase():
    """Over 5 s, so it stays a hole on the 1 Hz grid; below 100 kt, so the
    approach gate (height < 1,500 ft and IAS < 100 kt) is in reach."""
    base, _ = _phased(_mission_csv(ONE_LEG))
    df, _ = _phased(_mission_csv(ONE_LEG, blank=lambda i: DESCENT_AT - 100 <= i < DESCENT_AT - 60))
    assert df["baro_alt_ft"].iloc[DESCENT_AT - 90:DESCENT_AT - 70].isna().all()
    assert df["phase"].tolist() == base["phase"].tolist()


@pytest.mark.xfail(reason="upstream finding docs/upstream-findings/phases-log-begins-in-flight.md: "
                          "phases.py has no entry for a log that begins in flight", strict=True)
def test_a_log_that_begins_in_flight():
    """No departure field in the log: it starts in level flight and is
    landed on the on-ground test, which then gives the field reference."""
    rows = ONE_LEG[CRUISE_AT:]
    df, _ = _phased(_mission_csv(rows))
    runs = _runs(df["phase"].tolist())
    assert runs[0] == "CRUISE" and "ENGINE_START" not in runs
    assert runs[-2:] == ["TAXI", "SHUTDOWN"] and "DESCENT" in runs


def test_a_flight_session_flies_and_a_ground_session_does_not():
    data = _csv(_session(120, anchor="2026-12-12 13:00:00"), _flight())
    ground, _ = L.load_log_bytes(data, f"{NAME}#s01")
    flight, _ = L.load_log_bytes(data, f"{NAME}#s02")
    assert not set(detect_phases(ground, verbose=False)["phase"]) & set(AIRBORNE_PHASES)
    assert set(detect_phases(flight, verbose=False)["phase"]) & set(AIRBORNE_PHASES)


# ── Folders: side files, load_directory, the workspace scan ────────────────────

SIDE_FILES = [
    "alert_DATA.csv", "BLACK_BOX_LOG_DATA.csv", "copyBlack_Box_Log_Data_2.CSV",
    "2026-12-12-N000DY-SN00001-17.6.0.30385-ALERT_DATA.csv",
    "2026-12-03-N000DY-SN00001-17.6.0.30385-ALERT_DATA-PART_02.csv",
    "2026-12-12-N000DY-SN00001-17.6.0.30385-BLACK_BOX_LOG_DATA.csv",
    "2026-12-12-N000DY-SN00001-17.6.0.30385-NEW-BLACK_BOX_LOG_DATA.csv",
    "N000DY.sfg", "N000DY.dfg",
]


def test_dynon_side_files_are_not_logs(tmp_path):
    assert is_log_name(NAME.replace(".csv", "-PART_02.csv"))
    assert is_log_name("ALERT_DATA/" + NAME)
    assert is_log_name(NAME) and is_log_name("log_20260101_120000_KAWO.csv")
    assert not any(is_log_name(n) for n in SIDE_FILES)
    for n in SIDE_FILES + [NAME]:
        (tmp_path / n).write_text("x")
    assert [e.name for e in DiskLogSource(str(tmp_path)).list()] == [NAME]
    listing = [{"relative_path": n, "size": 1, "last_modified": 0} for n in SIDE_FILES + [NAME]]
    assert [e.name for e in SuppliedLogSource(listing, read_bytes=lambda p: b"").list()] == [NAME]


def _dynon_folder(path):
    path.mkdir(exist_ok=True)
    data = _csv(_session(120, anchor="2026-12-12 13:00:00"), _flight())
    (path / NAME).write_bytes(data)
    for n in SIDE_FILES:
        (path / n).write_text("Date,Alert\n2026-12-12,whatever\n")
    return data


def test_load_directory_files_each_session(tmp_path):
    _dynon_folder(tmp_path / "logs")
    wsd = tmp_path / "ws"
    wsd.mkdir()
    results = L.load_directory(tmp_path / "logs", workspace_dir=wsd, verbose=False)
    assert [df["_source_file"].iloc[0] for df, _i in results] == [f"{NAME}#s02"]
    entries = X.load_exclusions(wsd)["entries"]
    assert [(e["filename"], e["category"]) for e in entries] == [(f"{NAME}#s01", "ground_session")]


def test_a_workspace_scan_files_each_session_once(tmp_path):
    registry_path, root = tmp_path / "registry.json", tmp_path / "workspaces"
    manifest = ws.create_workspace(registry_path, root, "dynon", "912iS")
    ws_dir = root / manifest.id
    data = _dynon_folder(tmp_path / "logs")
    ws.add_log_folder(ws_dir, str(tmp_path / "logs"), registry_path)

    pending, _stale = ws.pending_work(ws_dir)
    assert sorted(p["filename"] for p in pending) == [f"{NAME}#s01", f"{NAME}#s02"]

    result = ws.scan_workspace(ws_dir, registry_path)
    assert len(result.new_flight_ids) == 1 and result.unreadable == []
    fid, = ws.list_flight_ids(ws_dir)
    imp, = ws.load_sources(ws_dir, fid).imports
    assert (imp.filename, imp.relative_path, imp.via) == (f"{NAME}#s02", NAME, "dynon")
    assert imp.source_key == L.unit_source_key(data, imp.filename)
    fa = ws.load_flight_analysis(ws_dir, fid)
    assert fa.source_keys == [imp.source_key]
    assert fa.header["start_utc"].startswith("2026-12-12T14:00:00")
    assert fa.header["recording_time"]["start_utc"] == "2026-12-12T14:00:00.060000Z"
    assert [e["filename"] for e in X.load_exclusions(ws_dir)["entries"]] == [f"{NAME}#s01"]

    # Nothing left to do, and a rescan changes nothing.
    assert ws.pending_work(ws_dir) == ([], [])
    again = ws.scan_workspace(ws_dir, registry_path)
    assert again.new_flight_ids == [] and again.rematched_flight_ids == [] and again.unreadable == []


def test_repeated_downloads_settle_in_one_scan(tmp_path):
    """Every download repeats the whole log under a new name: a byte-
    identical copy shares its first name's exclusions, and the same flight
    in three different downloads is one flight with three imports."""
    registry_path, root = tmp_path / "registry.json", tmp_path / "workspaces"
    manifest = ws.create_workspace(registry_path, root, "dynon", "912iS")
    ws_dir = root / manifest.id
    logs = tmp_path / "logs"
    data = _dynon_folder(logs)
    (logs / NAME.replace("2026-12-12", "2026-12-13")).write_bytes(data)          # identical copy
    later = _csv(
        _session(120, anchor="2026-12-12 13:00:00"), _flight(), _session(60, anchor="2026-12-14 09:00:00"))
    (logs / NAME.replace("2026-12-12", "2026-12-14")).write_bytes(later)          # the log grew
    (logs / NAME.replace("2026-12-12", "2026-12-15")).write_bytes(later + _row(0.06).encode() + b"\r\n")
    ws.add_log_folder(ws_dir, str(logs), registry_path)

    result = ws.scan_workspace(ws_dir, registry_path)
    assert len(result.new_flight_ids) == 1 and result.excluded == []
    fid, = ws.list_flight_ids(ws_dir)
    assert len(ws.load_sources(ws_dir, fid).imports) == 3
    assert ws.pending_work(ws_dir) == ([], [])
    again = ws.scan_workspace(ws_dir, registry_path)
    assert again.new_flight_ids == [] and again.rematched_flight_ids == []


# ── Review fixes (D01–D09) ────────────────────────────────────────────────────

def test_an_unreadable_file_does_not_stop_load_directory(tmp_path, monkeypatch, capsys):
    """D07: the error is reported against the file, and the rest load."""
    from pathlib import Path
    _dynon_folder(tmp_path)
    bad = tmp_path / "2026-12-13-N000DY-SN00001-17.6.0.30385-USER_LOG_DATA.csv"
    bad.write_bytes(b"x")
    read = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(OSError("unreadable"))
                        if self.name == bad.name else read(self))
    flights = L.load_directory(tmp_path, skip_ground_sessions=False, verbose=True)
    assert f"✗ {bad.name}: unreadable" in capsys.readouterr().out
    assert [df["_source_file"].iloc[0] for df, _i in flights] == [f"{NAME}#s01", f"{NAME}#s02"]


def test_a_corrupt_session_time_is_dropped_not_gridded():
    """D09: one row with an absurd Session Time neither splits the session
    nor asks for millions of 1 Hz rows."""
    for bad in (9_000_000.06, 0.31):
        rows = _session(30)
        rows.insert(10, _row(bad, **{"TACH (CAN)": 2000}))
        df, info = L.load_log_bytes(_csv(rows), NAME)
        assert len(df) == 30 and info.raw["sessions"] == 1 and info.raw["dropped_rows"] == 1


def test_a_session_spanning_days_is_not_resampled():
    """D09: a session whose clock runs past two days isn't one power cycle."""
    rows = _session(10) + [_row(st, **ENGINE) for st in (200_000.0, 200_001.0)]
    assert L.log_units(_csv(rows), NAME) == [(NAME, L.source_key(_csv(rows)))]
    with pytest.raises(ValueError):
        L._resample_1hz(pd.DataFrame({"datetime": [T("2026-01-01"), T("2026-01-05")], "rpm": [1, 2]}), 5)


def _fid(data, name):
    return L.flight_id(L.flight_fingerprint(*L.load_log_bytes(data, name)))


def test_two_power_cycles_in_one_minute_are_two_flights():
    """D05: the Dynon fingerprint has the start to the second."""
    data = _csv(_session(20, anchor="2026-12-12 13:00:05"), _session(20, anchor="2026-12-12 13:00:40"))
    assert _fid(data, f"{NAME}#s01") != _fid(data, f"{NAME}#s02")


def test_the_same_power_cycle_in_two_downloads_is_one_flight():
    """The download-time session is cut short in one download and whole in
    the next; cut before the receiver learnt the leap seconds, its GPS
    clock is 18 s ahead — System Time puts it right."""
    whole = _session(120, gps_time_until_s=90)
    cut = _session(60, gps_time_until_s=90)              # still on GPS time throughout
    early, late = _csv(_session(20, anchor="2026-12-12 12:00:00"), cut), _csv(_session(20, anchor="2026-12-12 12:00:00"), whole)
    a, b = (L.load_log_bytes(d, f"{NAME}#s02")[0]["datetime"].iloc[0] for d in (early, late))
    assert a == b == T("2026-12-12 13:00:00")
    assert _fid(early, f"{NAME}#s02") == _fid(late, f"{NAME}#s02")


def test_the_second_of_two_same_minute_power_cycles_keeps_its_id_across_downloads():
    first, second = _session(20, anchor="2026-12-12 13:00:05"), _session(20, anchor="2026-12-12 13:00:40")
    one, both = _csv(first), _csv(first, second)
    assert _fid(one, NAME) == _fid(both, f"{NAME}#s01") != _fid(both, f"{NAME}#s02")


def test_sessions_without_a_clock_do_not_collide():
    """D05: chained inferred starts, and the session's content in the
    fingerprint when its start was inferred."""
    quiet = dict(anchor=None, system_time=None)
    data = _csv(_session(20), _session(20, **quiet), _session(25, **quiet))
    starts = [L.load_log_bytes(data, f"{NAME}#s0{k}")[0]["datetime"].iloc[0] for k in (2, 3)]
    assert starts[0] < starts[1]
    assert len({_fid(data, f"{NAME}#s0{k}") for k in (1, 2, 3)}) == 3
    _df, info = L.load_log_bytes(data, f"{NAME}#s02")
    assert info.raw["clock_inferred"] and info.raw["time_source"] == "neighbour"


def test_a_partial_scan_leaves_the_files_other_sessions_pending(tmp_path):
    """D06: importing one session doesn't hide the file's others."""
    registry_path, root = tmp_path / "registry.json", tmp_path / "workspaces"
    ws_dir = root / ws.create_workspace(registry_path, root, "dynon", "912iS").id
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / NAME).write_bytes(_csv(_flight("2026-12-12 10:00:00"), _flight("2026-12-12 14:00:00")))
    ws.add_log_folder(ws_dir, str(logs), registry_path)
    pending, _ = ws.pending_work(ws_dir)
    first = next(p["source_key"] for p in pending if p["filename"].endswith("#s01"))
    ws.scan_workspace(ws_dir, registry_path, new_keys={first})
    assert [p["filename"] for p in ws.pending_work(ws_dir)[0]] == [f"{NAME}#s02"]
    ws.scan_workspace(ws_dir, registry_path)
    assert ws.pending_work(ws_dir) == ([], [])


def test_a_session_import_records_its_files_key(tmp_path):
    """D02: a session's import names the physical file's fingerprint, which
    is what Drive stores and checks."""
    registry_path, root = tmp_path / "registry.json", tmp_path / "workspaces"
    ws_dir = root / ws.create_workspace(registry_path, root, "dynon", "912iS").id
    data = _dynon_folder(tmp_path / "logs")
    ws.add_log_folder(ws_dir, str(tmp_path / "logs"), registry_path)
    ws.scan_workspace(ws_dir, registry_path)
    fid, = ws.list_flight_ids(ws_dir)
    imp, = ws.load_sources(ws_dir, fid).imports
    assert imp.filename == f"{NAME}#s02" and imp.file_key == L.source_key(data) != imp.source_key
    assert imp.artifact_key == imp.file_key
    assert ws.ImportRecord.from_dict(imp.to_dict()) == imp
    from slingology_eis.drive import sync
    man = sync.build_manifest(ws_dir)
    assert sync._manifest_keys(man) == {L.source_key(data)}


def test_three_exact_copies_are_one_exact_group():
    data = _csv(_session(30))
    loaded = [L.load_log_bytes(data, NAME.replace("2026-12-12", f"2026-12-1{k + 2}")) for k in range(3)]
    groups = L.find_duplicate_flights(loaded)
    assert [g.match_kind for g in groups] == ["exact"]


# ── The host, by every call path: in-process, HTTP, Pyodide in Node ────────────

def test_a_dynon_folder_by_every_call_path(registry_server, tmp_path):
    """Scan, the Flights list, and the Skipped panel (list with enrich,
    preview, include) find a session inside its file the same way in all
    three hosts."""
    created = rpc(registry_server, "create_workspace", {"name": "N000DY", "engine_model": "912iS"})
    assert created["ok"], created
    folder = tmp_path / "dynon"
    _dynon_folder(folder)
    assert rpc(registry_server, "add_log_folder", {"path": str(folder)})["ok"]

    scanned = rpc(registry_server, "scan_workspace", {})
    assert scanned["ok"], scanned
    result = scanned["result"]
    assert len(result["new_flight_ids"]) == 1 and result["unreadable"] == []
    assert [(e["filename"], e["category"]) for e in result["auto_excluded"]] == [(f"{NAME}#s01", "ground_session")]
    rows = rpc(registry_server, "list_flights_with_status", {})["result"]["rows"]
    assert any(r["filename"] == f"{NAME}#s02" and r["source_format"] == "dynon" for r in rows)
    flight, = rpc(registry_server, "list_flights", {"summary": True})["result"]
    assert flight["summary"]["source"] == "Dynon"

    listed = rpc(registry_server, "list_exclusions", {"enrich": True})
    assert listed["ok"], listed
    entry, = listed["result"]["entries"]
    assert (entry["filename"], entry["category"]) == (f"{NAME}#s01", "ground_session")
    assert (entry["date"], entry["duration_min"], entry["airborne_min"], entry["aircraft_ident"]) == \
        ("2026-12-12", 2, 0, "N000DY")

    preview = rpc(registry_server, "preview_excluded_log", {"filename": f"{NAME}#s01"})
    assert preview["ok"], preview
    assert preview["result"]["source_format"] == "dynon"
    assert preview["result"]["flight_analysis"]["header"]["start_utc"].startswith("2026-12-12T13:00:00")
    assert preview["result"]["flight_analysis"]["header"]["recording_time"]["start_recorded"] is True

    included = rpc(registry_server, "include_excluded_log", {"filename": f"{NAME}#s01", "reason": "run-up"})
    assert included["ok"], included
    assert len(included["result"]["scan_result"]["new_flight_ids"]) == 1

    again = rpc(registry_server, "scan_workspace", {})
    assert again["ok"], again
    assert again["result"]["new_flight_ids"] == [] and again["result"]["unreadable"] == []


def test_side_files_with_user_log_headers_are_rejected_before_import(registry_server):
    import base64
    assert rpc(registry_server, "create_workspace", {"name": "N000DY", "engine_model": "912iS"})["ok"]
    data = _csv(_flight())
    names = ["black_BOX_log_data.csv", "xALERT_DATA.csv", NAME.replace(".csv", "-PART_01.csv")]
    files = [{"filename": name, "content_base64": base64.b64encode(data).decode()} for name in names]
    result = rpc(registry_server, "import_files", {"files": files})["result"]
    assert [r["classification"] for r in result["results"]] == ["unsupported", "unsupported", "new"]
    assert result["flight_count"] == 1
    for item in files[:2]:
        assert "USER_LOG_DATA" in rpc(registry_server, "ingest_log", item)["result"]["reason"]
        with pytest.raises(ValueError, match="USER_LOG_DATA"):
            L.load_log_bytes(data, item["filename"])


def test_source_families_and_investigation_filters_agree():
    from slingology_eis.investigations import mcp_tools
    from slingology_eis.research.slices import source_label
    from slingology_eis.source_formats import VIA_FORMAT

    expected = {"g3x_direct": "G3X", "garmin_pilot": "G3X", "axis": "AXIS",
                "aircraft_log": "AXIS", "dynon": "Dynon", "unknown": "Unknown"}
    tool = next(t for t in mcp_tools.TOOLS if t.name == "flights_list")
    assert set(tool.properties["source"]["enum"]) == set(expected.values())
    flights = []
    for fmt, family in expected.items():
        assert VIA_FORMAT[ws.via_for_source_format(fmt)] == fmt
        assert source_label(fmt) == family
        flights.append({"flight_id": fmt, "summary": {"source": family}})
    assert source_label(None) == source_label("unrecognized") == "Unknown"
    for family in set(expected.values()):
        rows = mcp_tools.shape_flights({"source": family}, flights)["flights"]
        assert {r["flight_id"] for r in rows} == {k for k, v in expected.items() if v == family}


def test_an_uploaded_dynon_file_by_every_call_path(registry_server):
    """D01: an upload is split into its sessions like a folder scan, each
    flight keeps the whole file and reads back its own session."""
    import base64
    created = rpc(registry_server, "create_workspace", {"name": "N000DY", "engine_model": "912iS"})
    assert created["ok"], created
    data = _csv(_flight("2026-12-12 10:00:00", n_cruise=700), _flight("2026-12-12 14:00:00", n_cruise=900))
    imp = rpc(registry_server, "import_files",
              {"files": [{"content_base64": base64.b64encode(data).decode(), "filename": NAME}]})
    assert imp["ok"], imp
    results = imp["result"]["results"]
    assert [(r["filename"], r["classification"]) for r in results] == [(f"{NAME}#s01", "new"), (f"{NAME}#s02", "new")]
    ends = []
    for r in results:
        series = rpc(registry_server, "get_flight_series",
                     {"flight_id": r["flight_id"], "channels": ["rpm", "baro_alt_ft", "indicated_alt_ft"]})
        assert series["ok"], series
        ends.append(series["result"]["rpm"][-1][0])
        assert series["result"]["indicated_alt_ft"] and series["result"]["baro_alt_ft"]
    assert ends[1] - ends[0] == pytest.approx(200, abs=2)          # each its own session
    again = rpc(registry_server, "import_files",
                {"files": [{"content_base64": base64.b64encode(data).decode(), "filename": NAME}]})
    assert [r["classification"] for r in again["result"]["results"]] == ["duplicate", "duplicate"]


def test_upload_promotion_across_transports(registry_server):
    import base64
    assert rpc(registry_server, "create_workspace", {"name": "test", "engine_model": "912iS"})["ok"]
    rows = _flight()
    ids = set()
    for data, expected in [(_csv(rows[:-160]), "new"), (_csv(rows), "updated"), (_csv(rows[:-160]), "duplicate")]:
        result = rpc(registry_server, "import_files", {"files": [
            {"filename": NAME, "content_base64": base64.b64encode(data).decode()}]})
        assert result["ok"], result
        item, = result["result"]["results"]
        assert item["classification"] == expected
        ids.add(item["flight_id"])
    fid, = ids
    series = rpc(registry_server, "get_flight_series", {"flight_id": fid, "channels": ["rpm"]})
    assert series["result"]["rpm"][-1][0] == 789


def test_fuel_remaining_maps_to_its_own_channel():
    """SkyView's 'Fuel Remaining (gal)' is the EFIS estimate, not a tank sender (Spec 01 v0.38)."""
    from slingology_eis import loader
    from slingology_eis.channels import CHANNEL_REGISTRY
    assert loader.DYNON_COLUMN_MAP["Fuel Remaining (gal)"] == "fuel_remaining_gal"
    ch = CHANNEL_REGISTRY["fuel_remaining_gal"]
    assert ch.group == "fuel" and ch.unit == "gal" and "not measured" in ch.description


def test_fuel_preset_includes_fuel_remaining_within_slots():
    import json
    from slingology_eis.resources import resource
    from slingology_eis.channels import MAX_CHART_SLOTS
    fuel = next(p for p in json.loads(resource("chart_presets.json").read_text())["presets"] if p["id"] == "fuel")
    assert "fuel_remaining_gal" in fuel["channels"] and len(fuel["channels"]) <= MAX_CHART_SLOTS


def test_lane_voltages_map_to_registry_channels():
    """Rotax iS ECU lane supply voltages from SkyView's CAN columns (Spec 01 v0.39)."""
    from slingology_eis import loader
    from slingology_eis.channels import CHANNEL_REGISTRY
    assert loader.DYNON_COLUMN_MAP["A VOLTS (CAN)"] == "lane_a_volts"
    assert loader.DYNON_COLUMN_MAP["B VOLTS (CAN)"] == "lane_b_volts"
    for cid in ("lane_a_volts", "lane_b_volts"):
        assert CHANNEL_REGISTRY[cid].group == "electrical" and CHANNEL_REGISTRY[cid].unit == "V"


# ── Recorded start (Spec 19 §5 prerequisite; Spec 01 v0.41) ───────────────────

def test_a_gps_dated_session_has_a_recorded_start():
    _df, info = L.load_log_bytes(_csv(_session(60)), NAME)
    assert info.raw["date_source"] == "gps" and info.raw["start_recorded"] is True


def test_a_neighbours_gps_date_does_not_establish_a_system_clock_zone():
    data = _csv(_session(300, anchor="2026-12-11 15:00:00"),
                _session(40, anchor=None, system_time="16:20:24"))
    _df, info = L.load_log_bytes(data, f"{NAME}#s02")
    assert info.raw["time_source"] == "system_time" and info.raw["date_source"] == "gps"
    assert info.raw["start_recorded"] is False
    timing = _analysed(data, f"{NAME}#s02").header["recording_time"]
    assert timing["start_utc"] is None and timing["end_utc"] is None


def test_a_file_name_date_is_never_a_recorded_start():
    _df, info = L.load_log_bytes(_csv(_session(40, anchor=None, system_time="09:15:00")), NAME)
    assert info.raw["date_source"] == "file_name" and info.raw["start_recorded"] is False


def test_an_inferred_clock_is_never_a_recorded_start():
    quiet = dict(anchor=None, system_time=None)
    data = _csv(_session(20), _session(20, **quiet))
    _df, info = L.load_log_bytes(data, f"{NAME}#s02")
    assert info.raw["clock_inferred"] and info.raw["start_recorded"] is False


def test_recorded_interval_uses_native_rows_across_midnight():
    data = _csv(_session(60, anchor="2026-12-11 23:59:00", st0=55, cadence=0.25))
    timing = _analysed(data).header["recording_time"]
    assert timing["start_recorded"]
    assert T(timing["start_utc"]) == T("2026-12-11T23:59:55Z")
    assert T(timing["end_utc"]) == T("2026-12-12T00:00:09.750Z")
    assert "recording_time" not in _analysed(_flying_log_bytes(), "log_20260101_120000_TEST.csv").header


def test_recorded_interval_includes_out_of_order_native_endpoints():
    rows = _session(60, st0=0, cadence=0.25)
    # A quarter-second reversal is within the loader's session tolerance.
    rows[0], rows[1] = rows[1], rows[0]
    rows[-2], rows[-1] = rows[-1], rows[-2]
    timing = _analysed(_csv(rows)).header["recording_time"]
    assert T(timing["start_utc"]) == T("2026-12-12T13:00:00Z")
    assert T(timing["end_utc"]) == T("2026-12-12T13:00:14.750Z")
