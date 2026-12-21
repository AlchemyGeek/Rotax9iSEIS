"""
loader.py — Garmin G3X EIS log parser and normaliser.

Loads one or more G3X CSV files into typed, normalised DataFrames.
Handles the two-row header format (row 0: airframe metadata,
row 1: column names, row 2+: 1-second data records).

Usage
-----
    from slingology_eis.loader import load_log, load_directory

    df = load_log("data/logs/log_20260518_195524_KAWO.csv")
    all_flights = load_directory("data/logs/")
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import pandas as pd
import numpy as np

from . import exclusions as _exclusions
from .channels import GP_ANALOG_MAX
from .limits import resolve_min_flight_duration_min
from .log_sources import unsupported_log_reason
from .phases import detect_phases


# ── Column renaming: G3X names → short aliases ───────────────────────────────

COLUMN_MAP = {
    "Date (yyyy-mm-dd)":          "date",
    "Time (hh:mm:ss)":            "time",
    "UTC Time (hh:mm:ss)":        "utc_time",
    "UTC Offset (hh:mm)":         "utc_offset",
    "Latitude (deg)":             "lat",
    "Longitude (deg)":            "lon",
    "GPS Altitude (ft)":          "gps_alt_ft",
    "GPS Ground Speed (kt)":      "gnd_spd_kt",
    "GPS Ground Track (deg)":     "track_deg",
    "Pressure Altitude (ft)":     "press_alt_ft",
    "Baro Altitude (ft)":         "baro_alt_ft",
    "Vertical Speed (ft/min)":    "vs_fpm",
    "Indicated Airspeed (kt)":    "ias_kt",
    "True Airspeed (kt)":         "tas_kt",
    "Pitch (deg)":                "pitch_deg",
    "Roll (deg)":                 "roll_deg",
    "Lateral Acceleration (G)":   "lat_g",
    "Normal Acceleration (G)":    "norm_g",
    "AOA Cp":                     "aoa_cp",
    "AOA":                        "aoa",
    "Outside Air Temp (deg C)":   "oat_c",
    "Density Altitude (ft)":      "da_ft",
    "Baro Setting (inch Hg)":     "baro_inhg",
    "Wind Speed (kt)":            "wind_spd_kt",
    "Wind Direction (deg)":       "wind_dir_deg",
    # ── Engine parameters ──────────────────────────────────────────────────────
    "RPM":                        "rpm",
    "Engine Power (%)":           "power_pct",
    "Manifold Press (inch Hg)":   "map_inhg",
    "Oil Press (PSI)":            "oil_press_psi",
    "Oil Temp (deg F)":           "oil_temp_f",
    "Coolant Temp (deg F)":       "coolant_temp_f",
    "Fuel Qty L (gal)":           "fuel_qty_l_gal",
    "Fuel Qty R (gal)":           "fuel_qty_r_gal",
    "Fuel Flow (gal/hour)":       "fuel_flow_gph",
    "Fuel Press (PSI)":           "fuel_press_psi",
    "EGT1 (deg F)":               "egt1_f",
    "EGT2 (deg F)":               "egt2_f",
    "EGT3 (deg F)":               "egt3_f",
    "EGT4 (deg F)":               "egt4_f",
    "Flap Position":              "flap_pos",
    "Elevator Trim":              "elev_trim",
    "Efis Bkup Volts":            "efis_bkup_v",
    "Nav Bkup Volts":             "nav_bkup_v",
    "Main Volts":                 "main_volts",
    "Batt Amps":                  "batt_amps",
    "Co Ppm":                     "co_ppm",
    # ── Discrete channels ─────────────────────────────────────────────────────
    "EFIS ON BKUP (discrete)":    "efis_on_bkup",
    "NAV ON BKUP (discrete)":     "nav_on_bkup",
    "ARM BKUP (discrete)":        "arm_bkup",
    "PITOT HEAT (discrete)":      "pitot_heat",
    "FPCM FAULT (discrete)":      "fpcm_fault",
    "CHECK FUEL (discrete)":      "check_fuel",
    "ALT FAIL (discrete)":        "alt_fail",
    "EARTH X FAIL (discrete)":    "earth_x_fail",
    "CAS Alert":                  "cas_alert",
    "Terrain Alert":              "terrain_alert",
    "Autopilot State":            "ap_state",
    "Active Nav Source":          "nav_source",
    "Network Status":             "network_status",
}

# Numeric columns (attempt float conversion)
NUMERIC_COLS = [
    "lat", "lon", "gps_alt_ft", "gnd_spd_kt", "track_deg",
    "press_alt_ft", "baro_alt_ft", "vs_fpm", "ias_kt", "tas_kt",
    "pitch_deg", "roll_deg", "lat_g", "norm_g", "aoa_cp", "aoa",
    "oat_c", "da_ft", "baro_inhg", "wind_spd_kt", "wind_dir_deg",
    "rpm", "power_pct", "map_inhg", "oil_press_psi", "oil_temp_f",
    "coolant_temp_f", "fuel_qty_l_gal", "fuel_qty_r_gal",
    "fuel_flow_gph", "fuel_press_psi",
    "egt1_f", "egt2_f", "egt3_f", "egt4_f",
    "main_volts", "batt_amps", "co_ppm", "elev_trim",
    "efis_bkup_v", "nav_bkup_v", "flap_pos",
]

# ── Garmin AXIS (Spec 01 v0.23 §6.5) → the same registry ids ───────────────────
# Every AXIS column with a registry equivalent; the rest keep their AXIS
# names (like unmapped G3X columns) and are not part of the contract.
AXIS_COLUMN_MAP = {
    "localDate":                         "date",
    "localTime":                         "time",
    "utcOffset":                         "utc_offset",
    "latitudePosition":                  "lat",
    "longitudePosition":                 "lon",
    "gpsWgs84Altitude":                  "gps_alt_ft",
    "groundSpeed":                       "gnd_spd_kt",
    "trueGpsGroundTrack":                "track_deg",
    "trueTrack":                         "track_deg",   # the aircraft log's name for it (v0.25)
    "pressureAltitude":                  "press_alt_ft",
    "indicatedBarometricAltitude":       "baro_alt_ft",
    "verticalSpeed":                     "vs_fpm",
    "indicatedAirspeed":                 "ias_kt",
    "trueAirspeed":                      "tas_kt",
    "attitudePitchAngle":                "pitch_deg",
    "attitudeRollAngle":                 "roll_deg",
    "lateralYAcceleration":              "lat_g",
    "verticalZAcceleration":             "norm_g",
    "aoa":                               "aoa",
    "outsideAirTemperature":             "oat_c",
    "densityAltitude":                   "da_ft",
    "selectedBarometricPressureSetting": "baro_inhg",
    "windSpeed":                         "wind_spd_kt",
    "windDirection":                     "wind_dir_deg",
    # Engine
    "engine1RevolutionsPerMinute":       "rpm",
    "engine1PowerPercent":               "power_pct",
    "engine1ManifoldPressure":           "map_inhg",
    "engine1OilPressure":                "oil_press_psi",
    "engine1OilTemperature":             "oil_temp_f",
    "engine1CoolantTemp":                "coolant_temp_f",
    "fuelLevel1":                        "fuel_qty_l_gal",
    "fuelLevel2":                        "fuel_qty_r_gal",
    "engine1FuelFlow":                   "fuel_flow_gph",
    "engine1FuelPressure":               "fuel_press_psi",
    "engine1ThrottlePosition":           "throttle_pct",   # aircraft log (v0.25); raw, not charted by default
    "engine1ExhaustGasTemperature1":     "egt1_f",
    "engine1ExhaustGasTemperature2":     "egt2_f",
    "engine1ExhaustGasTemperature3":     "egt3_f",
    "engine1ExhaustGasTemperature4":     "egt4_f",
    "flapPosition":                      "flap_pos",
    "elevatorTrim":                      "elev_trim",
    # Electrical: Volts1 is the main bus (13.7–13.9 V in flight, as the
    # G3X "Main Volts"); Amps2 is the only current sensor, as the G3X's
    # single "Batt Amps". Volts2 has no registry equivalent and stays raw.
    "engine1Volts1":                     "main_volts",
    "engine1Amps2":                      "batt_amps",
    # Annunciations
    "crewAlertingSystemAlert":           "cas_alert",
    "autopilotState":                    "ap_state",
    "activeNavSource":                   "nav_source",
    # AXIS-only, carried raw; not used by phase detection or admission (Q10)
    "onGroundState":                     "on_ground",
    "flightTime":                        "flight_time_h",
    "e1TachTime":                        "tach_time_h",
}
_AXIS_GP_ANALOG = re.compile(r"^engine1GeneralPurposeAnalog(\d+)$")
AXIS_NUMERIC_COLS = ["flight_time_h", "tach_time_h", "throttle_pct"]
# The Garmin Pilot "aircraft log" (Spec 01 v0.25 §6.5): its name carries the
# ident, `aircraft-log-<IDENT>-<UTC start>.csv`; a renamed file has none.
_AIRCRAFT_LOG_NAME = re.compile(r"^aircraft-log-(.+)-\d{4}-\d{2}-\d{2}T\d{6}(?:\s*\(\d+\))?\.csv$", re.IGNORECASE)
AXIS_FORMATS = ("axis", "aircraft_log")
# Never resampled-in by interpolation: text, booleans and annunciations.
# AXIS CAS wording that differs from the G3X's (Spec 01 v0.24 §6.5), so a
# CAS event, filter or Journal entry has one name per alert. Unknown tokens
# pass through. `TER N/A` holds a "/" — the separator AXIS joins alerts with
# — so it is matched before the string is split and gets a slash-free name
# (the G3X logs no terrain alerts to borrow one from).
AXIS_CAS_ALIASES = {
    "EFIS ON BACKUP": "EFIS ON BKUP",
    "NAV ON BACKUP": "NAV ON BKUP",
    "TER N/A": "TER NA",
}
_AXIS_CAS_SLASHED = sorted((k for k in AXIS_CAS_ALIASES if "/" in k), key=len, reverse=True)


def _normalise_axis_cas(value):
    """An AXIS CAS string in G3X form: aliases applied, tokens joined with
    " / " (AXIS joins them with a bare "/")."""
    if not isinstance(value, str) or not value.strip():
        return value
    for raw in _AXIS_CAS_SLASHED:
        value = value.replace(raw, AXIS_CAS_ALIASES[raw])
    tokens = [t.strip() for t in value.split("/") if t.strip()]
    return " / ".join(AXIS_CAS_ALIASES.get(t, t) for t in tokens)


_CARRY_FORWARD_COLS = {"date", "time", "utc_offset", "cas_alert", "ap_state", "nav_source", "on_ground"}

EGT_COLS   = ["egt1_f", "egt2_f", "egt3_f", "egt4_f"]
ENGINE_COLS = ["rpm", "power_pct", "map_inhg", "oil_press_psi", "oil_temp_f",
               "coolant_temp_f", "fuel_flow_gph", "fuel_press_psi"] + EGT_COLS


# ── Airframe metadata parser ──────────────────────────────────────────────────

@dataclass
class AirframeInfo:
    """Metadata from row 0 of the G3X CSV."""
    aircraft_ident: str = ""
    product: str = ""
    software_version: str = ""
    system_id: str = ""
    unit: str = ""
    airframe_hours: Optional[float] = None
    engine_hours: Optional[float] = None
    # The hour meter at the last row, when the header records it (the
    # aircraft log's tach1In, Spec 01 v0.26); else the end is estimated.
    engine_hours_end: Optional[float] = None
    log_version: str = ""
    source_format: str = "unknown"   # "g3x_direct" | "garmin_pilot" | "axis" | "aircraft_log" | "dynon" | "unknown"
    # AXIS frames are put on a 1 s grid (Spec 01 §6.5); share of rows filled.
    filled_share: float = 0.0
    raw: dict = field(default_factory=dict)
    # Every hour meter the log records (#8, Spec 01 v0.34 §8.3.1):
    # [{"meter", "label", "start", "end", "primary"}]. The primary meter, if
    # any, comes first and engine_hours/engine_hours_end are read from it.
    # Empty where only engine_hours/airframe_hours are known (G3X:
    # operations fills in).
    meters: list = field(default_factory=list)
    # How the log was sampled (#8, Spec 01 v0.36): the median interval
    # between its own rows, in seconds, before any resampling; and whether
    # it was put on the 1-second grid (AXIS, aircraft log, SkyView).
    sample_interval_s: Optional[float] = None
    sample_count: Optional[int] = None        # the log's own rows, before any grid
    resampled: bool = False
    # The primary meter's end reading was present but rejected (reset,
    # fault): engine_hours_end is then unknown, not estimated (#8 R07).
    engine_hours_end_rejected: bool = False

    @classmethod
    def from_row(cls, row_text: str) -> "AirframeInfo":
        """Parse the metadata row into an AirframeInfo."""
        # Format: key="value", key="value", ...
        pairs = re.findall(r'(\w+)="([^"]*)"', row_text)
        d = {k: v for k, v in pairs}
        try:
            af_h = _hours_value(d.get("airframe_hours", "").replace(",", "."))   # #8 R08
        except ValueError:
            af_h = None
        try:
            eng_h = _hours_value(d.get("engine_hours", "").replace(",", "."))   # #8 R08
        except ValueError:
            eng_h = None
        return cls(
            # AXIS writes the ident as tail_number and the product key
            # capitalised (Spec 01 §6.5).
            aircraft_ident=d.get("aircraft_ident", "") or d.get("tail_number", ""),
            product=d.get("product", "") or d.get("Product", ""),
            software_version=d.get("software_version", ""),
            system_id=d.get("system_id", ""),
            unit=d.get("unit", ""),
            airframe_hours=af_h,
            engine_hours=eng_h,
            log_version=d.get("log_version", ""),
            raw=d,
        )
# ── Source format detection ────────────────────────────────────────────────────

def _detect_source_format(header_row: str, meta: Optional[dict] = None, third_row: str = "") -> str:
    """
    Identify which export path produced this CSV.

    g3x_direct   — downloaded straight from the G3X SD card; header row
                   starts directly with 'Date (yyyy-mm-dd)'
    garmin_pilot — exported/shared via the Garmin Pilot app; header row
                   is prefixed with '#', e.g. '#Date (yyyy-mm-dd)'
    axis         — a Garmin AXIS SD-card log: Product="AXIS", a '#' units
                   row, then camelCase column names including localDate/localTime
    aircraft_log — the log the AXIS hands to Garmin Pilot / flyGarmin:
                   '#hobbsOut=…' metadata, a '#' units row, then column
                   names beginning 'timestamp,localDate,' (Spec 01 v0.25)
    unknown      — no pattern matched (flag for manual inspection
                   rather than silently guessing)
    """
    stripped = header_row.lstrip("\ufeff")  # tolerate a UTF-8 BOM from Excel re-saves
    if (meta or {}).get("_aircraft_log") and stripped.startswith("#") \
            and third_row.lstrip("\ufeff").startswith("timestamp,localDate,"):
        return "aircraft_log"
    # Garmin AXIS (Spec 01 §6.5): Product="AXIS" in the metadata, a
    # '#'-prefixed units row, then camelCase column names.
    product = ((meta or {}).get("Product") or (meta or {}).get("product") or "").strip()
    # The column set varies between AXIS logs (v0.24), so the column row is
    # recognised by the names it holds, never by their position.
    columns = {c.strip().lstrip("#") for c in third_row.split(",")}
    if product.upper() == "AXIS" and stripped.startswith("#") and {"localDate", "localTime"} <= columns:
        return "axis"
    if stripped.startswith("#Date"):
        return "garmin_pilot"
    if stripped.startswith("Date "):
        return "g3x_direct"
    return "unknown"


# ── Dynon SkyView USER_LOG_DATA ────────────────────────────────────────────────
# One header row (no metadata row), ~127 columns, a `Session Time` clock that
# restarts at every power-up — so one file holds many power cycles — and
# rows at 4 Hz, 1 Hz or 5 s depending on the unit's logging setting. A row
# cut short at power-off is dropped; each session becomes its own log unit,
# addressed as `<file>.csv#sNN` (see log_units). Engine channels prefer the
# Rotax ECU's CAN columns over the analog sensors; the CAN temperature
# columns carry no unit in the header and arrive in °F on the logs seen so
# far (checked per file against the analog oil temperature, which is °C).

DYNON_FORMATS = ("dynon",)
DYNON_MAX_FILL_GAP_S = 5
SESSION_MARK = "#s"
_SESSION_SUFFIX = re.compile(r"^(.*)#s(\d+)$")
_DYNON_HEADER_KEYS = ("Session Time", "GPS Date & Time", "System Time")
# <YYYY-MM-DD>-<IDENT>-SN<serial>-<firmware>[-NEW]-USER_LOG_DATA[-PART_nn].csv;
# the date is the day the log was downloaded, not the day it was flown.
_DYNON_NAME = re.compile(
    r"(\d{4}-\d{2}-\d{2})-(.+?)-SN(\w+?)-(\d[\d.]*)(?:-[A-Za-z]+)*-USER_LOG_DATA(?:-PART_(\d+))?(?:\.csv)?$",
    re.IGNORECASE)
_PSI_TO_INHG = 2.036021

DYNON_COLUMN_MAP = {
    "Latitude (deg)":             "lat",
    "Longitude (deg)":            "lon",
    "GPS Altitude (feet)":        "gps_alt_ft",
    "Ground Speed (knots)":       "gnd_spd_kt",
    "Ground Track (deg)":         "track_deg",
    "Pitch (deg)":                "pitch_deg",
    "Roll (deg)":                 "roll_deg",
    "Indicated Airspeed (knots)": "ias_kt",
    "Pressure Altitude (ft)":     "press_alt_ft",
    "Lateral Accel (g)":          "lat_g",
    "Vertical Accel(g)":          "norm_g",
    "Vertical Accel (g)":         "norm_g",
    "Vertical Speed (ft/min)":    "vs_fpm",
    "OAT (deg C)":                "oat_c",
    "True Airspeed (knots)":      "tas_kt",
    "Barometer Setting (inHg)":   "baro_inhg",
    "Density Altitude (ft)":      "da_ft",
    "Wind Direction (deg)":       "wind_dir_deg",
    "Wind Speed (knots)":         "wind_spd_kt",
    "Percent Power":              "power_pct",
    "Fuel Level L (gal)":         "fuel_qty_l_gal",
    "Fuel Level R (gal)":         "fuel_qty_r_gal",
    "Fuel Remaining (gal)":       "fuel_remaining_gal",   # SkyView's estimate: the pilot's entry less fuel flow (not a tank sender)
    "Volts 1":                    "main_volts",
    "Amps":                       "batt_amps",
    "A VOLTS (CAN)":              "lane_a_volts",
    "B VOLTS (CAN)":              "lane_b_volts",
    "Hobbs Time":                 "flight_time_h",
    "Tach Time":                  "tach_time_h",
    "THROTTLE (CAN)":             "throttle_pct",
}

# Registry id → source columns in order of preference; each row takes the
# first that has a reading. Converters: "can_temp" (the file's CAN unit,
# see _can_temp_unit), "c_to_f", "psi_to_inhg". MAP prefers the analog
# sender: MAP (CAN) is logged in whole psi (≈2 inHg steps).
DYNON_ENGINE_SOURCES = {
    "rpm":            [("TACH (CAN)", None), ("RPM L", None), ("RPM R", None)],
    "map_inhg":       [("Manifold Pressure (inHg)", None), ("MAP (CAN)", "psi_to_inhg")],
    "oil_press_psi":  [("OIL PRES (CAN)", None), ("Oil Pressure (PSI)", None)],
    "oil_temp_f":     [("OIL TEMP (CAN)", "can_temp"), ("Oil Temp (deg C)", "c_to_f")],
    "coolant_temp_f": [("COOLNT (CAN)", "can_temp"), ("Coolant Temp (deg C)", "c_to_f")],
    "fuel_flow_gph":  [("FLOW (CAN)", None), ("Total Fuel Flow (gal/hr)", None), ("Fuel Flow 1 (gal/hr)", None)],
    "fuel_press_psi": [("Fuel Pressure (PSI)", None), ("FUEL PRESSURE (PSI)", None)],
    **{f"egt{n}_f": [(f"EGT {n} (CAN)", "can_temp")] for n in range(1, 5)},
}
# Raw columns kept as text (bit fields written in hex) rather than numbers.
_DYNON_GP_INPUT = re.compile(r"^GP Input (\d+)$")
_DYNON_TEXT_COLS = re.compile(r"STS \(CAN|STATUS \(CAN|GPS Date|System Time|Waypoint|Transponder Code|Contacts")


def _c_to_f(x):
    return x * 9 / 5 + 32


def is_dynon_header(first_line: str) -> bool:
    """A USER_LOG_DATA (or BLACK_BOX_LOG_DATA) header: the session clock
    columns and flight data. The ALERT_DATA file shares the clock columns
    but holds alert text only."""
    cols = {c.strip() for c in first_line.lstrip("\ufeff").split(",")}
    return all(k in cols for k in _DYNON_HEADER_KEYS) and "Indicated Airspeed (knots)" in cols


def split_session_name(filename: str) -> tuple[str, Optional[int]]:
    """`X.csv#s03` → ("X.csv", 3); a plain name → (name, None)."""
    m = _SESSION_SUFFIX.match(filename)
    return (m.group(1), int(m.group(2))) if m else (filename, None)


def dynon_name_info(filename: str) -> dict:
    """Ident, serial, firmware and download date from a Dynon log's name
    (empty when the file was renamed)."""
    m = _DYNON_NAME.search(Path(split_session_name(filename)[0]).name)
    if not m:
        return {"date": "", "ident": "", "serial": "", "firmware": "", "part": None}
    return {"date": m.group(1), "ident": m.group(2), "serial": m.group(3), "firmware": m.group(4),
            "part": int(m.group(5)) if m.group(5) else None}


@dataclass
class _DynonParse:
    frame: pd.DataFrame            # every complete row, numeric where it parses; `_session` = 0-based run
    sessions: list                 # kept session ids (≥ 2 rows), in file order
    dropped_rows: int              # short/ragged rows, rows without a Session Time, Session Time spikes
    can_temp_unit: str             # "F" | "C"
    can_temp_unit_source: str = "assumed"   # "analog_check" when compared with the analog oil temperature
    rows: dict = field(default_factory=dict)          # session id -> row positions in `frame`
    anchors: dict = field(default_factory=dict)       # file-name date -> _session_anchors result

    row_hashes: np.ndarray = field(repr=False, default=None)
    header_hash: str = ""
    # Issue 23. Parallel metadata only, excluded from identity and analytical frames.
    blank_lines: tuple[int, ...] = field(repr=False, default=())
    physical_lines: np.ndarray = field(repr=False, default=None)
    status_text: np.ndarray = field(repr=False, default=None)

    def session(self, s: int) -> pd.DataFrame:
        return self.frame.iloc[self.rows[s]]


# A Session Time step beyond this is not a pause in logging but a corrupt
# value; a session spanning more than _MAX_SESSION_S isn't a power cycle.
_MAX_STEP_S = 600.0
_MAX_SESSION_S = 48 * 3600.0


# The last file parsed (a scan loads every session of one file from the same
# bytes). The server answers each request on its own thread, so the cache
# and every parse's anchor memo are read and published under one lock
# (D23): a lookup can't meet a half-replaced cache, and every caller of one
# file gets one parse and one memo. Parsing itself runs outside the lock.
_DYNON_CACHE: dict = {}
_DYNON_LOCK = threading.Lock()


def _dynon_parse(data: bytes) -> _DynonParse:
    """The file's rows split into sessions, cached for the last file seen."""
    key = (len(data), hashlib.sha1(data).digest())
    with _DYNON_LOCK:
        hit = _DYNON_CACHE.get(key)
    if hit is not None:
        return hit
    parsed = _parse_dynon_bytes(data)
    with _DYNON_LOCK:
        # Another thread may have published the same file meanwhile: keep
        # theirs, so the file's callers share one parse and its memo.
        hit = _DYNON_CACHE.get(key)
        if hit is not None:
            return hit
        _DYNON_CACHE.clear()
        _DYNON_CACHE[key] = parsed
    return parsed


def _parse_dynon_bytes(data: bytes) -> _DynonParse:
    """The file's rows split into sessions (uncached; see _dynon_parse)."""
    import csv
    import io

    text = data.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    header_line = lines[0] if lines else ""
    header = next(csv.reader([header_line]))
    n_fields, n_commas = len(header), header_line.count(",")
    good, dropped = [], 0
    ordinals = []
    blanks = []
    for ordinal, line in enumerate(lines[1:], 1):
        if not line.strip():
            blanks.append(ordinal)
            continue
        # The common case is decided by counting commas; anything else
        # (a quoted comma, a cut-off row) is parsed properly.
        if line.count(",") == n_commas or len(next(csv.reader([line]))) == n_fields:
            good.append(line)
            ordinals.append(ordinal)
        else:
            dropped += 1
    df = pd.read_csv(io.StringIO("\n".join([header_line] + good)), dtype=str, low_memory=False)
    # Fingerprint original records before pandas normalises values. Fixed-size
    # hashes keep boundaries unambiguous, independent of line numbers and CRLF.
    hashes = np.fromiter((hashlib.sha256(line.encode()).digest() for line in good), dtype="V32")
    df = df.loc[:, [c for c in df.columns if not str(c).startswith("Unnamed:")]]
    df.columns = [str(c).strip() for c in df.columns]
    status = "ENGINE STATUS (CAN)"
    raw_status = None
    if len(df) == len(good) and [c.strip() for c in header].count(status) == 1:
        # Keep original text even for tokens pandas treats as NA. Never replace
        # values in the shared frame or reconstruct ordinals after filtering.
        if status in df:
            raw_status = df[status].to_numpy(copy=True)
            col = [c.strip() for c in header].index(status)
            for i in np.flatnonzero(pd.isna(raw_status)):
                cells = next(csv.reader([good[i]]))
                raw_status[i] = cells[col] if len(cells) == n_fields else ""
    st = pd.to_numeric(df["Session Time"], errors="coerce")
    if raw_status is not None:
        kept = st.notna().to_numpy()
        raw_status = raw_status[kept]
        ordinals = np.asarray(ordinals)[kept]
    hashes = hashes[st.notna().to_numpy()]
    dropped += int(st.isna().sum())
    df = df[st.notna()].reset_index(drop=True)
    st = st.dropna().reset_index(drop=True)
    for c in df.columns:
        if _DYNON_TEXT_COLS.search(c):
            continue
        num = pd.to_numeric(df[c], errors="coerce")
        # Keep a column as text only if it has entries that aren't numbers.
        if num.notna().sum() == df[c].notna().sum():
            df[c] = num
    # One row far ahead of its neighbours (or far behind them) that the
    # next row ignores is a corrupt Session Time, not hours of logging or
    # a power cycle; it is dropped before the file is split.
    prev, nxt = st.shift(1), st.shift(-1)
    rejoins = (nxt - prev).between(-0.5, _MAX_STEP_S)
    spike = rejoins & (((st - prev) > _MAX_STEP_S) | ((prev - st) > 0.5))
    dropped += int(spike.sum())
    df, st = df[~spike].reset_index(drop=True), st[~spike].reset_index(drop=True)
    df = df.copy()
    df["Session Time"] = st
    df["_session"] = (st.diff() < -0.5).cumsum().astype(int)
    rows = {int(k): v for k, v in df.groupby("_session").indices.items()}
    sessions = []
    for k, idx in sorted(rows.items()):
        span = float(st.iloc[idx[-1]] - st.iloc[idx[0]])
        if len(idx) >= 2 and span <= _MAX_SESSION_S:
            sessions.append(k)
        else:
            dropped += len(idx) if span > _MAX_SESSION_S else 0
    unit, unit_source = _can_temp_unit(df)
    parsed = _DynonParse(frame=df, sessions=sessions, dropped_rows=dropped, can_temp_unit=unit,
                         can_temp_unit_source=unit_source, rows=rows, row_hashes=hashes[~spike.to_numpy()],
                         header_hash=hashlib.sha256(header_line.encode()).hexdigest())
    if raw_status is not None:
        parsed.blank_lines = tuple(blanks)
        parsed.physical_lines = ordinals[~spike.to_numpy()]
        parsed.status_text = raw_status[~spike.to_numpy()]
    return parsed


def _can_temp_unit(df: pd.DataFrame) -> tuple[str, str]:
    """(unit, how it was decided): °F unless the CAN oil temperature reads
    like the analog (°C) one; "assumed" when there was nothing to compare."""
    if "OIL TEMP (CAN)" in df.columns and "Oil Temp (deg C)" in df.columns:
        can = pd.to_numeric(df["OIL TEMP (CAN)"], errors="coerce")
        ana = pd.to_numeric(df["Oil Temp (deg C)"], errors="coerce")
        both = np.isfinite(can) & np.isfinite(ana) & (ana > 30)
        if both.sum() >= 10:
            d_f = (can[both] - _c_to_f(ana[both])).abs().median()
            d_c = (can[both] - ana[both]).abs().median()
            return ("C" if d_c < d_f else "F"), "analog_check"
    return "F", "assumed"


_GPS_UTC_LEAP_S = 18


def _gps_anchor(sess: pd.DataFrame) -> Optional[pd.Timestamp]:
    """Session start (UTC) from the GPS clock: `GPS Date & Time` minus
    `Session Time`, from the later GPS rows — a receiver still on GPS time
    (18 s ahead of UTC until it learns the leap seconds) corrects itself
    mid-session with a backwards step."""
    if "GPS Date & Time" not in sess.columns:
        return None
    g = pd.to_datetime(
        sess["GPS Date & Time"].astype(str).str.strip(), format="%Y-%m-%d %H:%M:%S", errors="coerce")
    ok = g.notna() & (g.dt.year >= 2000)
    if not ok.any():
        return None
    off = (g[ok] - pd.to_timedelta(sess.loc[ok, "Session Time"], unit="s")).reset_index(drop=True)
    tail = off.iloc[(3 * len(off)) // 4:]
    return pd.Timestamp(tail.median()).round("1s")


def _system_time_anchor(sess: pd.DataFrame) -> Optional[int]:
    """(seconds of day at Session Time 0, from the display's `System Time`)."""
    if "System Time" not in sess.columns:
        return None
    t = pd.to_datetime(sess["System Time"].astype(str).str.strip(), format="%H:%M:%S", errors="coerce")
    ok = t.notna()
    if not ok.any():
        return None
    i = ok.idxmax()
    sod = t[i].hour * 3600 + t[i].minute * 60 + t[i].second - float(sess.loc[i, "Session Time"])
    return int(round(sod))


def _session_anchors(p: _DynonParse, filename: str) -> dict:
    """{session id: (start timestamp, "gps" | "system_time" | "neighbour" | "file_name")}.
    A session without a GPS fix takes the date of its neighbours in the
    file (the file name's date is when the log was downloaded) and the
    time of day from System Time; one without either starts a second after
    the session before it (the clock is then inferred, see
    flight_fingerprint). Computed once per file and file-name date."""
    return _anchor_memo(p, filename)[0]


def _session_date_sources(p: _DynonParse, filename: str) -> dict:
    """{session id: "gps" | "file_name"}: where each session's calendar date
    came from, apart from where its time of day did (C1). A session timed
    by System Time takes its date from a neighbour or the file name; only a
    date that traces back to a GPS clock is the date it was flown."""
    return _anchor_memo(p, filename)[1]


def _anchor_memo(p: _DynonParse, filename: str) -> tuple:
    name_date = dynon_name_info(filename)["date"]
    with _DYNON_LOCK:
        memo = p.anchors.get(name_date)
    if memo is None:
        computed = _compute_session_anchors(p, name_date)   # reads the parse only
        with _DYNON_LOCK:
            memo = p.anchors.setdefault(name_date, computed)   # the first published wins
    return memo


def _gps_start(sess: pd.DataFrame) -> Optional[pd.Timestamp]:
    """A session's start from its GPS clock (_gps_anchor), on UTC."""
    a = _gps_anchor(sess)
    if a is None:
        return None
    # A session that ended before the receiver learnt the leap seconds is
    # still on GPS time: 18 s ahead of the display's System Time (UTC).
    # Seen on a log downloaded mid-session.
    sod = _system_time_anchor(sess)
    if sod is not None:
        ahead = ((a - a.normalize()).total_seconds() - sod + 43200) % 86400 - 43200
        if abs(ahead - _GPS_UTC_LEAP_S) <= 2:
            a -= pd.Timedelta(seconds=_GPS_UTC_LEAP_S)
    return a


def _compute_session_anchors(p: _DynonParse, name_date: str) -> tuple[dict, dict]:
    out = {}
    spans = {}
    dated = {}   # session -> where its calendar date came from (C1)
    for s in p.sessions:
        sess = p.session(s)
        a = _gps_start(sess)
        if a is not None:
            out[s] = (a, "gps")
            dated[s] = "gps"
            spans[s] = (a, a + pd.Timedelta(seconds=float(sess["Session Time"].iloc[-1])))
    for k, s in enumerate(p.sessions):
        if s in out:
            continue
        sess = p.session(s)
        length = pd.Timedelta(seconds=float(sess["Session Time"].iloc[-1]))
        sod = _system_time_anchor(sess)
        pq = next((q for q in reversed(p.sessions[:k]) if q in spans), None)
        nq = next((q for q in p.sessions[k + 1:] if q in spans), None)
        prev = spans[pq] if pq is not None else None
        nxt = spans[nq] if nq is not None else None
        if sod is None:
            # No clock at all: after the session before it (chained, so two
            # such sessions in a row don't share a start), else the file's date.
            if prev is not None:
                t, how, dated[s] = (prev[1] + pd.Timedelta(seconds=1)).ceil("s"), "neighbour", dated[pq]
            elif name_date:
                t, how, dated[s] = pd.Timestamp(name_date), "file_name", "file_name"
            else:
                continue
            out[s] = (t, how)
            spans[s] = (t, t + length)
            continue
        tod = pd.Timedelta(seconds=sod)
        if prev is not None:
            t, dated[s] = prev[1].normalize() + tod, dated[pq]
            if t < prev[1]:
                t += pd.Timedelta(days=1)
        elif nxt is not None:
            t, dated[s] = nxt[0].normalize() + tod, dated[nq]
            if t > nxt[0]:
                t -= pd.Timedelta(days=1)
        elif name_date:
            # The time of day is the display's; the date is the download's.
            t, dated[s] = pd.Timestamp(name_date) + tod, "file_name"
        else:
            continue
        out[s] = (t, "system_time")
        spans[s] = (t, t + length)
    return out, dated


def _first_reading(sess: pd.DataFrame, sources: list, can_unit: str) -> Optional[pd.Series]:
    out = None
    for col, conv in sources:
        if col not in sess.columns:
            continue
        s = pd.to_numeric(sess[col], errors="coerce")
        if conv == "c_to_f" or (conv == "can_temp" and can_unit == "C"):
            s = _c_to_f(s)
        elif conv == "psi_to_inhg":
            s = s * _PSI_TO_INHG
        out = s if out is None else out.where(out.notna(), s)
    return out


# Fuel pressure reference (912iS/915iS/916iS): the Rotax regulator holds the
# rail a fixed pressure above airbox (manifold) pressure, and the OM limits are
# that difference. The Kavlico sender reads against outside air; SkyView's
# "DIFF" sensor entry subtracts the manifold gap in software, the plain entry
# doesn't. A log made with the plain entry moves one-for-one with the gap
# between outside and manifold pressure; one made with "DIFF" doesn't move
# with it at all. Decided per session from the running rows, so a change of
# sensor entry between flights is followed.
_INHG_TO_PSI = 0.491154
_FUEL_REF_MIN_ROWS = 30
_FUEL_REF_MIN_SPREAD_PSI = 2.0     # the gap must vary this much (p5–p95) to tell
_FUEL_REF_OUTSIDE_SLOPE = (-1.15, -0.75)   # psi of fuel pressure per psi of gap, read against outside air
_FUEL_REF_OUTSIDE_MAX_R = -0.9


# Barometer settings outside this range are not a setting (blank, 0, a glitch).
_BARO_SETTING_RANGE_INHG = (27.5, 31.5)



def _baro_settings(cols: dict) -> tuple[Optional[pd.Series], int]:
    """(the altimeter setting in the window on each row, number of changes).
    The setting is the instrument's state, so a row with a blank or
    invalid one keeps the setting before it; rows before the first valid
    setting have none (NaN): what the altimeter showed then isn't known.
    None when the log has no valid setting at all."""
    if "baro_inhg" not in cols:
        return None, 0
    s = pd.to_numeric(cols["baro_inhg"], errors="coerce")
    lo, hi = _BARO_SETTING_RANGE_INHG
    s = s.where((s > lo) & (s < hi))
    if not s.notna().any():
        return None, 0
    s = s.ffill()
    return s, int((s.round(2).diff().fillna(0) != 0).sum())


def _departure_setting(settings: pd.Series, ias) -> tuple[float, str]:
    """(setting, "takeoff" | "last"): the setting in the window when the
    aircraft first passes 50 kt (the first one logged, if that is later),
    else the last one: SkyView powers up with the setting it was shut
    down with, and the pilot dials the current one in on the ground."""
    settings = settings.bfill()
    fast = (pd.to_numeric(ias, errors="coerce") > 50) if ias is not None else pd.Series(False, index=settings.index)
    fast = fast.reindex(settings.index, fill_value=False)
    if fast.any():
        return float(settings[fast].iloc[0]), "takeoff"
    return float(settings.iloc[-1]), "last"


def _indicated_altitude(press_alt_ft: pd.Series, setting_inhg) -> pd.Series:
    """The altimeter's reading: pressure altitude less the pressure
    altitude of the set pressure (the subscale offsets the dial by it, at
    every height; ISA). 30.00 inHg adds 73 ft; about 925 ft per inHg near
    the standard setting, not the rule-of-thumb 1,000."""
    return press_alt_ft - 145442.16 * (1 - (setting_inhg / 29.921) ** 0.190263)


def _static_inhg(press_alt_ft):
    return 29.921 * (1 - 6.8756e-6 * press_alt_ft) ** 5.2559


def _fuel_press_reference(cols: dict) -> tuple[Optional[pd.Series], str, dict]:
    """(fuel pressure above manifold pressure or None, reference, evidence).

    reference: "outside_air" (corrected here), "manifold" (logged as such)
    or "unknown" (not enough throttle variation, or a relation that fits
    neither; left as logged). A gauge sender read against outside air
    falls about 1 psi for each psi the manifold sits below outside air
    (slope near -1, tightly correlated); one read against the airbox
    doesn't move (slope near 0). evidence: slope, r and n of that fit."""
    need = ("fuel_press_psi", "map_inhg", "press_alt_ft", "rpm")
    if any(k not in cols for k in need):
        return None, "unknown", {}
    fuel, map_, pa, rpm = (pd.to_numeric(cols[k], errors="coerce") for k in need)
    gap = (_static_inhg(pa) - map_) * _INHG_TO_PSI          # outside above manifold, psi
    run = (rpm >= 1000) & fuel.notna() & gap.notna()
    n = int(run.sum())
    if n < _FUEL_REF_MIN_ROWS:
        return None, "unknown", {"n": n}
    g, f = gap[run], fuel[run]
    if g.quantile(0.95) - g.quantile(0.05) < _FUEL_REF_MIN_SPREAD_PSI:
        return None, "unknown", {"n": n}
    slope = float(np.polyfit(g, f, 1)[0])
    r = float(np.corrcoef(g, f)[0, 1]) if f.std() > 0 else 0.0   # a flat reading has no correlation
    evidence = {"slope": round(slope, 2), "r": round(r, 2), "n": n}
    if _FUEL_REF_OUTSIDE_SLOPE[0] <= slope <= _FUEL_REF_OUTSIDE_SLOPE[1] and r <= _FUEL_REF_OUTSIDE_MAX_R:
        # Engine stopped: the airbox is at outside pressure, no gap. Running
        # but without a manifold or altitude reading, or rpm unknown: the
        # correction isn't available for that row, so it has no reading.
        stopped = rpm < 1000
        corrected = (fuel + gap).where(~stopped, fuel)
        corrected = corrected.where(stopped | (rpm.notna() & gap.notna()))
        return corrected, "outside_air", evidence
    if abs(slope) <= 0.3:
        return None, "manifold", evidence
    return None, "unknown", evidence


def _dynon_session_frame(p: _DynonParse, s: int, anchor: pd.Timestamp, max_fill_gap_s: float) -> pd.DataFrame:
    sess = p.session(s).reset_index(drop=True)
    st = sess["Session Time"].astype(float)
    # Whole seconds since the anchor: a 4 Hz log keeps the first row of
    # each second, a 5 s log is filled across its holes by _resample_1hz.
    dt = anchor + pd.to_timedelta(np.floor(st), unit="s")
    cols = {"datetime": dt}
    used = {"Session Time", "_session"}
    for src, rid in DYNON_COLUMN_MAP.items():
        if src in sess.columns and rid not in cols:
            cols[rid] = pd.to_numeric(sess[src], errors="coerce")
            used.add(src)
    for rid, sources in DYNON_ENGINE_SOURCES.items():
        series = _first_reading(sess, sources, p.can_temp_unit)
        if series is not None:
            cols[rid] = series
        used.update(c for c, _ in sources)
    # SkyView logs pressure altitude and the altimeter setting, not the
    # altitude it showed; both stay as logged (press_alt_ft, baro_inhg).
    #
    # baro_alt_ft, which phase detection reads (phases.py, shared with the
    # G3X and AXIS), is pressure altitude under ONE setting for the whole
    # session — the departure setting — so it never steps: a setting
    # dialled in on the ground or en route moves no phase boundary, a
    # stale power-up setting doesn't put the field 100+ ft off, and height
    # differences are pressure-altitude differences. It matches the
    # cockpit from the departure until the first change in flight.
    #
    # The maximum-altitude summary (fleet.py) reads baro_alt_ft, so it is
    # in the same fixed reference.
    #
    # indicated_alt_ft ("Indicated Alt (reconstructed)") is the indication
    # itself, rebuilt row by row from the setting in the window then: it
    # steps where the pilot turned the knob. Where no setting is known
    # (before the first one logged) it has no value, and a log with no
    # valid setting at all has no indicated altitude; baro_alt_ft is then
    # pressure altitude (the standard setting), and the flight says so
    # (operations: ALTITUDE_REFERENCE).
    baro_setting = {"source": None, "changes": 0, "departure_inhg": None, "departure_basis": None,
                    "indicated_unknown_s": None}
    if "press_alt_ft" in cols:
        pa = cols["press_alt_ft"].astype(float)
        settings, changes = _baro_settings(cols)
        if settings is None:
            baro_setting["source"] = "none"
            cols["baro_alt_ft"] = pa
        else:
            dep, basis = _departure_setting(settings, cols.get("ias_kt"))
            baro_setting.update(source="logged", changes=changes, departure_inhg=dep, departure_basis=basis)
            cols["baro_alt_ft"] = _indicated_altitude(pa, dep)
            cols["indicated_alt_ft"] = _indicated_altitude(pa, settings)
    corrected, fuel_ref, fuel_evidence = _fuel_press_reference(cols)
    if "fuel_press_psi" in cols:
        # As SkyView logged it, always; fuel_press_psi is relative to
        # manifold pressure (the regulator's reference) when that is known.
        cols["fuel_press_logged_psi"] = cols["fuel_press_psi"]
    if corrected is not None:
        cols["fuel_press_psi"] = corrected
    # A general-purpose input the SkyView logs as "GP Input N" enters raw as
    # gp_analog_<N>, as an AXIS one does (Spec 01 §6.5; D24): what it carries
    # is set by the installation, so it reaches a registry channel only
    # through the workspace's channel assignment. A GP input given a sensor
    # name is logged under that name instead (FUEL PRESSURE (PSI), say) and
    # is kept as below.
    for c in sess.columns:
        m = _DYNON_GP_INPUT.match(c)
        if m and int(m.group(1)) <= GP_ANALOG_MAX and sess[c].notna().any():
            cols[f"gp_analog_{int(m.group(1))}"] = pd.to_numeric(sess[c], errors="coerce")
            used.add(c)
    for c in sess.columns:   # everything else with a reading keeps its Dynon name, like unmapped G3X columns
        if c not in used and c not in cols and sess[c].notna().any():
            cols[c] = sess[c]
    df = pd.DataFrame(cols)
    df = df.drop_duplicates(subset="datetime", keep="first").reset_index(drop=True)
    df["utc_offset"] = "+00:00"   # the GPS clock is UTC; the zone comes from the position
    with warnings.catch_warnings():
        # The raw Dynon columns are many and partly text; resampling them
        # column by column is correct but pandas warns about both.
        warnings.simplefilter("ignore", FutureWarning)
        warnings.simplefilter("ignore", pd.errors.PerformanceWarning)
        df, filled_share = _resample_1hz(df, max(max_fill_gap_s, DYNON_MAX_FILL_GAP_S))
    df = df.copy()
    df["date"] = df["datetime"].dt.strftime("%Y-%m-%d")
    df["time"] = df["datetime"].dt.strftime("%H:%M:%S")
    df["utc_offset"] = "+00:00"
    df["elapsed_s"] = (df["datetime"] - df["datetime"].iloc[0]).dt.total_seconds()
    df.attrs["filled_share"] = filled_share
    df.attrs["fuel_press_reference"] = (fuel_ref, fuel_evidence)
    if "indicated_alt_ft" in df.columns:
        # Seconds at the start with no setting known yet (SkyView's first
        # row after power-up usually has none): no indication there.
        known = df["indicated_alt_ft"].notna().to_numpy()
        baro_setting["indicated_unknown_s"] = int(known.argmax()) if known.any() else len(df)
    df.attrs["baro_setting"] = baro_setting
    return df


def _dynon_units(p: _DynonParse, filename: str) -> list[tuple[int, str]]:
    """(session id, unit name) for the sessions that can be put on a clock."""
    base = split_session_name(filename)[0]
    anchors = _session_anchors(p, filename)
    kept = [s for s in p.sessions if s in anchors]
    if len(kept) <= 1:
        return [(s, base) for s in kept]
    return [(s, f"{base}{SESSION_MARK}{k:02d}") for k, s in enumerate(kept, start=1)]


def log_units(data: bytes, filename: str) -> list[tuple[str, str]]:
    """The log units one file holds, as (unit name, source_key): one —
    the file itself — for every format but a Dynon file with more than
    one power cycle, which yields one unit per session, named
    `<file>#sNN` and keyed by a hash of the file and that suffix. A file
    that can't be split is one unit, so its error surfaces where a
    single log's would."""
    head = data[:4096].decode("utf-8-sig", errors="replace").split("\n", 1)[0]
    if unsupported_log_reason(filename, head) or not is_dynon_header(head):
        return [(filename, source_key(data))]
    try:
        units = _dynon_units(_dynon_parse(data), filename)
    except Exception:
        return [(filename, source_key(data))]
    if not units:
        return [(filename, source_key(data))]
    return [(name, unit_source_key(data, name)) for _s, name in units]


def log_unit_dates(data: bytes, filename: str) -> dict[str, str]:
    """{unit name: "YYYY-MM-DD"} for the sessions of a SkyView file that
    the log's own clock dates: a GPS fix, or a neighbour whose date traces
    back to one (System Time gives only the time of day). That is the date
    the session's analysis carries, its first row's UTC date. A session
    whose date comes from the file name (when the log was downloaded) is
    left out,
    as is every other format, whose file names are read elsewhere. Costs
    nothing more when log_units has just read the same bytes (D21)."""
    head = data[:4096].decode("utf-8-sig", errors="replace").split("\n", 1)[0]
    if unsupported_log_reason(filename, head) or not is_dynon_header(head):
        return {}
    try:
        p = _dynon_parse(data)
        anchors = _session_anchors(p, filename)
        out = {}
        dated = _session_date_sources(p, filename)
        for s, name in _dynon_units(p, filename):
            start, _clock = anchors[s]
            if dated.get(s) != "gps":
                continue   # its date is the download's, however its time of day was found (C1)
            first = np.floor(float(p.session(s)["Session Time"].iloc[0]))
            out[name] = (start + pd.Timedelta(seconds=first)).strftime("%Y-%m-%d")
        return out
    except Exception:
        return {}


def unit_source_key(data: bytes, filename: str) -> str:
    """source_key of one log unit (see log_units): the file's own key, or
    for a session of a split file a key of the file plus its suffix."""
    base, idx = split_session_name(filename)
    if idx is None:
        return source_key(data)
    return hashlib.sha256(data + f"{SESSION_MARK}{idx:02d}".encode()).hexdigest()[:16]


DYNON_ROWS_ATTR = "dynon_row_hashes"


def _dynon_versions(flights: list, idxs: list[int]) -> list[list[int]]:
    """Flights of one Dynon session id (flight_fingerprint), grouped into
    versions of one recording: a shorter version joins a longer one only
    when every recorded row of it is the longer one's first rows (the rule
    workspace.match_recording applies), and only when exactly one longer
    version qualifies. Equal digests are one version; anything divergent,
    ambiguous or without row fingerprints stays apart. Longest first."""
    def rows(i):
        return flights[i][0].attrs.get(DYNON_ROWS_ATTR)

    def digest(i):
        return flights[i][1].raw["recording"]["digest"]

    order = sorted(idxs, key=lambda i: -flights[i][1].raw["recording"]["rows"])
    groups: list[list[int]] = []
    for i in order:
        same = [g for g in groups if digest(g[0]) == digest(i)]
        if same:
            same[0].append(i)
            continue
        h = rows(i)
        parents = [g for g in groups if h is not None and rows(g[0]) is not None
                   and len(rows(g[0])) > len(h) and rows(g[0]).startswith(h)] if h else []
        if len(parents) == 1:
            parents[0].append(i)
        else:
            groups.append([i])
    return groups


# 2: the lookup head of a GPS-timed session leaves out its start (B1). A
# stored version without "v" has the older head; its digest is unchanged.
RECORDING_VERSION = 2


def same_recording(a: Optional[dict], b: Optional[dict]) -> bool:
    """Two version records describe the same recording: same rows, same
    digest. The lookup head is a hint and may predate RECORDING_VERSION."""
    return bool(a and b) and a["rows"] == b["rows"] and a["digest"] == b["digest"]


def dynon_version(data: bytes, filename: str, count: Optional[int] = None) -> dict:
    """Evidence for one version, or for verifying a shorter version's entire prefix.

    Never use the head alone to conclude two recordings agree. Keep original
    file/unit keys unchanged for existing workspaces, exports and Drive.
    """
    p = _dynon_parse(data)
    base, idx = split_session_name(filename)
    units = _dynon_units(p, base)
    if idx is None:
        if len(units) != 1:
            raise ValueError("An explicit Dynon session is required")
        idx = 1
    if not 1 <= idx <= len(units):
        raise ValueError("Invalid Dynon session")
    s = units[idx - 1][0]
    rows = p.rows[s]
    start, clock = _session_anchors(p, base)[s]
    if count is not None and clock == "gps":
        # Checking whether a shorter download is this one's beginning: its
        # start came from its own (fewer) GPS rows, so take it from the same
        # rows here (B1). Elsewhere the start stays the whole session's.
        start = _gps_start(p.session(s).iloc[:count]) or start
    names = dynon_name_info(base)
    context = (names["ident"], names["serial"], p.header_hash, p.can_temp_unit, start.isoformat())
    # Repeated identical starts in a single artifact cannot safely be
    # reconciled by prefix. Keep their file-local selectors distinct.
    if any(other != s and anchor == start for other, (anchor, _) in _session_anchors(p, base).items()):
        context += (unit_source_key(data, filename),)
    # Do not infer an extension from an unanchored clock, a continuation,
    # a short fragment, or a recording with no aircraft/device identity.
    strong = (clock == "gps" and names["serial"] and len(rows) >= 32
              and p.frame["Session Time"].iat[rows[0]] <= 10)
    head_rows = p.row_hashes[rows[:32]].tobytes()
    digest = hashlib.sha256(repr(context).encode())
    digest.update(head_rows)
    digest.update(p.row_hashes[rows[32:count]].tobytes())
    full = digest.hexdigest()
    if not strong:
        return {"session": full, "rows": len(rows), "digest": full, "v": RECORDING_VERSION}
    # The lookup head leaves out the GPS start (B1): it is rounded from the
    # median of the session's later GPS rows, so it can move by a second as
    # a download grows, and a partial and a complete download would never
    # be compared. The first rows' own GPS times still tell recordings
    # apart; the digest, which proves identity, keeps the start.
    head = hashlib.sha256(repr(context[:4] + ("gps",) + context[5:]).encode())
    head.update(head_rows)
    return {"session": head.hexdigest(), "rows": len(rows), "digest": full, "v": RECORDING_VERSION}


def _dynon_unit(data: bytes, filename: str):
    p = _dynon_parse(data)
    base, idx = split_session_name(filename)
    units = _dynon_units(p, base)
    if not units:
        raise ValueError(
            f"{filename}: no usable session in this Dynon log "
            f"({len(p.frame)} rows, {p.dropped_rows} dropped as incomplete)")
    if idx is not None:
        if len(units) == 1 or idx < 1 or idx > len(units):
            raise ValueError(f"{filename}: this Dynon log has {len(units)} session(s); no session {idx}")
        s, unit_name = units[idx - 1]
    else:
        # A plain name on a multi-session file: the longest session.
        counts = p.frame["_session"].value_counts()
        s, unit_name = max(units, key=lambda u: int(counts[u[0]]))
    return p, base, units, s, unit_name


DEVICE_WORDS = {"A": "A DEVICE STS (CAN 1508)", "B": "B DEVICE STS (CAN 1528)"}


def _status_word(value):
    text = str(value).strip().upper()
    if text != "FFFFFFFF" and re.fullmatch(r"[0-9A-F]{8}", text):
        return int(text, 16)
    return None


def dynon_lane_rows(data: bytes, filename: str):
    """Native timestamps and measurements only. No engine interpretation or chart filling."""
    p, base, _, s, _ = _dynon_unit(data, filename)
    session = p.session(s)
    anchor, clock = _session_anchors(p, base)[s]
    seconds = session["Session Time"].astype(float)
    rows = pd.DataFrame({"elapsed_s": seconds - np.floor(seconds.min())})
    rpm = _first_reading(session, DYNON_ENGINE_SOURCES["rpm"], p.can_temp_unit)
    rows["rpm"] = rpm if rpm is not None else np.nan
    for column, key in (("Ground Speed (knots)", "gs"), ("Indicated Airspeed (knots)", "ias"),
                        ("A VOLTS (CAN)", "volts_a"), ("B VOLTS (CAN)", "volts_b")):
        rows[key] = pd.to_numeric(session[column], errors="coerce") if column in session else np.nan
    rows = rows.replace([np.inf, -np.inf], np.nan)
    for lane, column in DEVICE_WORDS.items():
        if column in session:
            rows[lane] = session[column].map(_status_word)
    origin = anchor + pd.Timedelta(seconds=float(np.floor(seconds.min())))
    return rows.sort_values("elapsed_s", kind="stable").reset_index(drop=True), origin if clock == "gps" else None


def _load_dynon(data: bytes, filename: str, max_fill_gap_s: float,
                channel_assignments: Optional[dict]) -> tuple[pd.DataFrame, AirframeInfo]:
    p, base, units, s, unit_name = _dynon_unit(data, filename)
    anchors = _session_anchors(p, base)
    anchor, time_source = anchors[s]
    date_source = _session_date_sources(p, base)[s]
    df = _dynon_session_frame(p, s, anchor, max_fill_gap_s)

    _apply_channel_assignments(df, channel_assignments)

    sess = p.session(s)
    st = sess["Session Time"].astype(float)
    names = dynon_name_info(base)

    def _hours(col, last=False):
        if col not in sess.columns:
            return None
        v = pd.to_numeric(sess[col], errors="coerce").map(_hours_value).dropna()   # #8 R08
        return float(v.iloc[-1] if last else v.iloc[0]) if len(v) else None

    # Primary meter (#8 R02): Tach, else Hobbs, as engine_hours always was;
    # CAN engine time is shown but never primary.
    meters = [_channel_meter(m, label, st, sess[col])
              for m, label, col in (("tach", "Tach", "Tach Time"), ("engine_time", "CAN engine", "ENGINE TIME (CAN)"),
                                    ("hobbs", "Hobbs", "Hobbs Time"))
              if col in sess.columns]
    has = {m["meter"] for m in meters if m and m["start"] is not None}
    info = AirframeInfo(
        aircraft_ident=names["ident"], product="SkyView", software_version=names["firmware"],
        system_id=names["serial"], source_format="dynon",
        airframe_hours=_hours("Hobbs Time"),
        filled_share=float(df.attrs.get("filled_share", 0.0)),
        # The session's own cadence (Session Time), before the 1-second grid.
        # The session's own cadence (Session Time); None when it repeats (H03).
        sample_interval_s=native_sampling(st)[0], resampled=True,
        sample_count=int(len(st)),
        raw={
            "session": units.index((s, unit_name)) + 1, "sessions": len(units),
            "session_start_s": float(st.iloc[0]),
            # A session that doesn't start near Session Time 0 began in an
            # earlier file (the log rolls over into -PART_nn files).
            "continues_earlier_log": bool(st.iloc[0] > 10.0),
            "cadence_s": float(st.diff().median()) if len(st) > 1 else None,
            "time_source": time_source,
            "clock_inferred": time_source not in ("gps", "system_time"),
            # A neighbouring GPS date does not establish the zone of System Time.
            # Keep the native bounds, including fractions lost on the chart grid.
            "date_source": date_source,
            "start_recorded": time_source == "gps",
            "start_utc": (anchor + pd.Timedelta(seconds=float(st.min()))).isoformat() + "Z" if time_source == "gps" else None,
            "end_utc": (anchor + pd.Timedelta(seconds=float(st.max()))).isoformat() + "Z" if time_source == "gps" else None,
            "recording": dynon_version(data, unit_name),
            "can_temp_unit": p.can_temp_unit, "can_temp_unit_source": p.can_temp_unit_source,
            "fuel_press_reference": df.attrs.get("fuel_press_reference", ("unknown", {}))[0],
            "fuel_press_evidence": df.attrs.get("fuel_press_reference", ("unknown", {}))[1],
            # source "logged": indicated_alt_ft follows the logged setting row
            # by row; "none": no valid setting, so baro_alt_ft is pressure
            # altitude and there is no indicated altitude. departure_inhg:
            # the one setting baro_alt_ft is referred to ("takeoff" or the
            # "last" logged). See _dynon_session_frame.
            "baro_setting": dict(df.attrs.get("baro_setting") or {}),
            "dropped_rows": p.dropped_rows, "download_date": names["date"], "part": names["part"],
        },
    )
    _set_meters(info, meters, "tach" if "tach" in has else "hobbs")
    df = _finish_frame(df, unit_name)
    # The session's recorded rows, fingerprinted (dynon_version's row
    # hashes, 32 bytes each, in order): what find_duplicate_flights needs
    # to tell a shorter download of this session from a different one.
    df.attrs[DYNON_ROWS_ATTR] = p.row_hashes[p.rows[s]].tobytes()
    return df, info


def load_log_sessions_bytes(
    data: bytes, filename: str, max_fill_gap_s: float = 2, channel_assignments: Optional[dict] = None,
) -> list[tuple[pd.DataFrame, AirframeInfo]]:
    """Every log unit of one file (see log_units) loaded — a list of one
    for every format but a multi-session Dynon log."""
    return [load_log_bytes(data, name, max_fill_gap_s=max_fill_gap_s, channel_assignments=channel_assignments)
            for name, _key in log_units(data, filename)]


# ── Core loader ───────────────────────────────────────────────────────────────

def load_log_bytes(
    data: bytes,
    filename: str,
    tz_aware: bool = False,
    max_fill_gap_s: float = 2,
    channel_assignments: Optional[dict] = None,
) -> tuple[pd.DataFrame, AirframeInfo]:
    """
    Load a single G3X EIS log from raw bytes — no filesystem access.

    This is the core parser. `load_log(path)` is a thin wrapper that
    reads a file's bytes and calls this. Hosts that don't have a local
    path (a browser `File`, an HTTP upload) call this directly.

    Supports both export paths transparently:
        • g3x_direct   — CSV downloaded directly from the G3X SD card
        • garmin_pilot — CSV exported/shared through the Garmin Pilot app
                        (header row prefixed with '#')

    The detected format is recorded on `info.source_format` so you can
    confirm which path produced a given file, but no other behaviour
    differs between the two — both normalise to identical columns.

    Parameters
    ----------
    data : bytes
        Raw file contents.
    filename : str
        Name to record as `_source_file` and to use in error messages —
        purely descriptive, not read from disk.

    Returns
    -------
    df : pd.DataFrame
        1-row-per-second data, typed and normalised.
        Includes derived columns: `datetime`, `elapsed_s`,
        `egt_spread_f`, `egt_max_f`, `egt_min_f`, `egt_mean_f`,
        `fuel_flow_lph` (litres/hour for OM limit comparisons).
    info : AirframeInfo
        Parsed metadata from the file header, including `source_format`.
    """
    import io

    text = data.decode("utf-8-sig", errors="replace")
    reason = unsupported_log_reason(split_session_name(filename)[0], text.split("\n", 1)[0])
    if reason:
        raise ValueError(reason)
    if is_dynon_header(text.split("\n", 1)[0]):
        return _load_dynon(data, filename, max_fill_gap_s, channel_assignments)
    buf = io.StringIO(text)
    meta_row   = buf.readline()
    header_row = buf.readline()
    third_row  = buf.readline()

    if meta_row.lstrip("\ufeff").startswith("#hobbsOut="):
        info = _aircraft_log_info(meta_row, filename)
    else:
        info = AirframeInfo.from_row(meta_row)
    info.source_format = _detect_source_format(header_row, info.raw, third_row)
    info.raw.pop("_aircraft_log", None)

    if info.source_format == "unknown":
        raise ValueError(
            f"{filename}: unrecognised header format — expected a G3X-direct "
            f"download ('Date (yyyy-mm-dd)...'), a Garmin Pilot export "
            f"('#Date (yyyy-mm-dd)...'), a Garmin AXIS SD-card log (Product=\"AXIS\", "
            f"a '#' units row, then 'localDate,...') or a Garmin Pilot aircraft log "
            f"('#hobbsOut=...', a '#' units row, then 'timestamp,localDate,...'). "
            f"Got: {header_row[:60]!r}. "
            f"This file may be corrupted or from an unsupported source."
        )

    if info.source_format in AXIS_FORMATS:
        return _load_axis(text, filename, info, max_fill_gap_s, channel_assignments)

    # Read data (skip metadata row, row 1 is headers)
    df = pd.read_csv(io.StringIO(text), skiprows=1, low_memory=False)

    # Garmin Pilot exports prefix the header row with '#' (e.g. "#Date (yyyy-mm-dd)")
    # while direct G3X SD-card downloads do not. Strip it — along with any stray
    # whitespace from spreadsheet round-trips — so both formats normalise to the
    # same column names regardless of source_format.
    df.columns = [str(c).lstrip("#").strip() for c in df.columns]

    # Drop the sub-header row if present (some firmware versions insert one)
    first_col = df.columns[0]
    mask = df[first_col].astype(str).str.contains("Lcl Date|Date", na=False)
    df = df[~mask].reset_index(drop=True)

    # Rename columns
    df = df.rename(columns=COLUMN_MAP)

    # Drop columns not in our map (keep them for completeness but don't rename)
    # (Any unmapped columns stay with their original name)

    # ── Datetime ──────────────────────────────────────────────────────────────
    df["datetime"] = pd.to_datetime(
        df["date"].astype(str) + " " + df["time"].astype(str),
        format="%Y-%m-%d %H:%M:%S",
        errors="coerce"
    )
    df = df.dropna(subset=["datetime"]).reset_index(drop=True)
    df["elapsed_s"] = (df["datetime"] - df["datetime"].iloc[0]).dt.total_seconds()

    # ── Numeric conversion ────────────────────────────────────────────────────
    for col in NUMERIC_COLS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    # A G3X log is used as written, not resampled (#8).
    (info.sample_interval_s, info.sample_count), info.resampled = native_sampling(df["datetime"]), False
    return _finish_frame(df, filename), info


def _finish_frame(df: pd.DataFrame, filename: str) -> pd.DataFrame:
    """Derived columns and source metadata — the same for every source."""
    # ── Derived columns ───────────────────────────────────────────────────────
    # EGT analytics
    egt_avail = [c for c in EGT_COLS if c in df.columns]
    if egt_avail:
        df["egt_max_f"]    = df[egt_avail].max(axis=1)
        df["egt_min_f"]    = df[egt_avail].min(axis=1)
        df["egt_mean_f"]   = df[egt_avail].mean(axis=1)
        df["egt_spread_f"] = df["egt_max_f"] - df["egt_min_f"]

    # Fuel flow in litres/hour (for OM EGT-split limit which uses L/hr)
    if "fuel_flow_gph" in df.columns:
        df["fuel_flow_lph"] = df["fuel_flow_gph"] * 3.78541

    # OAT in Fahrenheit
    if "oat_c" in df.columns:
        df["oat_f"] = df["oat_c"] * 9/5 + 32

    # MAP in hPa (for OM limit comparisons which use hPa)
    if "map_inhg" in df.columns:
        df["map_hpa"] = df["map_inhg"] * 33.8639

    # Oil temp in Celsius
    if "oil_temp_f" in df.columns:
        df["oil_temp_c"] = (df["oil_temp_f"] - 32) * 5/9

    # Coolant temp in Celsius
    if "coolant_temp_f" in df.columns:
        df["coolant_temp_c"] = (df["coolant_temp_f"] - 32) * 5/9

    # EGT in Celsius
    for col in egt_avail:
        df[col.replace("_f", "_c")] = (df[col] - 32) * 5/9

    # Source file metadata
    df["_source_file"] = filename

    return df


def _load_axis(text: str, filename: str, info: AirframeInfo, max_fill_gap_s: float,
               channel_assignments: Optional[dict]) -> tuple[pd.DataFrame, AirframeInfo]:
    """A Garmin AXIS export (Spec 01 §6.5): metadata · units · column names ·
    ~0.83 Hz rows. Normalised to the registry ids and put on a 1-second
    grid so that every downstream module sees the same frame as for a G3X
    log. General-purpose analog inputs enter raw (`gp_analog_<n>`) and are
    exposed under a registry id only through a channel assignment."""
    import io

    # Skip the metadata and units rows; row 3 holds the column names.
    df = pd.read_csv(io.StringIO(text), skiprows=2, low_memory=False)
    df.columns = [str(c).lstrip("#").strip() for c in df.columns]
    renames = dict(AXIS_COLUMN_MAP)
    gp_ids = []
    for c in df.columns:
        m = _AXIS_GP_ANALOG.match(c)
        if m:
            renames[c] = f"gp_analog_{int(m.group(1))}"
            gp_ids.append(renames[c])
    df = df.rename(columns=renames)
    # A column name mapped twice (an SD-card and an aircraft-log alias in one
    # file) keeps its first occurrence.
    df = df.loc[:, ~df.columns.duplicated()]

    if info.source_format == "aircraft_log":
        # Measured on the log's own millisecond clock, before it is rounded
        # to the second and duplicates dropped (#8, review H02).
        info.sample_interval_s, info.sample_count = native_sampling(
            pd.to_datetime(df["timestamp"], utc=True, errors="coerce", format="ISO8601").dt.tz_localize(None))
        df["datetime"] = _aircraft_log_datetime(df)
    else:
        df["datetime"] = pd.to_datetime(
            df["date"].astype(str) + " " + df["time"].astype(str),
            format="%Y-%m-%d %H:%M:%S",
            errors="coerce",
        )
    df = df.dropna(subset=["datetime"]).reset_index(drop=True)
    if info.source_format != "aircraft_log":
        # Every row the SD card wrote, before duplicate seconds are dropped (H02).
        info.sample_interval_s, info.sample_count = native_sampling(df["datetime"])
    if info.source_format == "aircraft_log":
        # The local columns are unreliable in this format (they lag and
        # drift against `timestamp`); rewrite them from the clock in use.
        df["date"] = df["datetime"].dt.strftime("%Y-%m-%d")
        df["time"] = df["datetime"].dt.strftime("%H:%M:%S")
    for col in NUMERIC_COLS + AXIS_NUMERIC_COLS + gp_ids:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    if "on_ground" in df.columns:
        df["on_ground"] = df["on_ground"].astype(str).str.strip().str.lower().map({"true": True, "false": False})

    if "cas_alert" in df.columns:
        df["cas_alert"] = df["cas_alert"].map(_normalise_axis_cas)

    df, filled_share = _resample_1hz(df, max_fill_gap_s)
    info.resampled = True                         # sampling was measured above, before the grid
    df = df.copy()   # one block, not dozens of per-column inserts
    df["elapsed_s"] = (df["datetime"] - df["datetime"].iloc[0]).dt.total_seconds()
    info.filled_share = filled_share

    # Engine hours: the tach meter (the same hour meter the G3X wrote into
    # its header); there is no airframe-hours field. The aircraft log's
    # header carries its readings as tach1Out/tach1In; a reading the header
    # lacks comes from the e1TachTime channel, as for an SD-card log (#8
    # R01/R03). engine_hours and engine_hours_end are read from that meter.
    chan = (_channel_meter("tach", "Tach", df["elapsed_s"], df["tach_time_h"])
            if "tach_time_h" in df.columns else None)
    head = {m["meter"]: m for m in info.meters}
    tach = head.get("tach")
    if tach is None:
        tach = chan
    elif chan is not None:
        # A header reading wins; a missing one comes from the channel. A
        # rejected header end stays rejected rather than being replaced.
        use_chan_end = tach["end"] is None and not tach["end_rejected"]
        tach = _meter("tach", "Tach", tach["start"] if tach["start"] is not None else chan["start"],
                      chan["end"] if use_chan_end else tach["end"],
                      end_rejected=chan["end_rejected"] if use_chan_end else tach["end_rejected"])
    _set_meters(info, [tach, head.get("hobbs")], "tach")
    info.airframe_hours = None

    _apply_channel_assignments(df, channel_assignments)
    return _finish_frame(df, filename), info


# A meter read from a channel gives a flight-boundary reading only when it
# was seen within this many seconds of the recording's first/last row
# (#8 R04). 180 s is 0.05 h, half the 0.1 h a reading is shown to, so a
# kept reading cannot differ from the boundary's by a shown digit. (SkyView
# CAN engine time appears when the ECU starts reporting, 15–145 s after
# boot on the owner's 27 flights.)
METER_EDGE_S = 180.0


def _hours_value(x) -> Optional[float]:
    """A usable hour-meter reading: finite and above zero (0 is an unset
    meter). One rule for every format (#8 R08)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) and v > 0 else None


def _present(x) -> bool:
    """Whether the log has a reading at all (an unusable one included)."""
    return x is not None and str(x).strip() != "" and not (isinstance(x, float) and x != x)


def _meter(meter: str, label: str, start, end, end_rejected: bool = False) -> Optional[dict]:
    """One meter entry; None with neither end. A reading that is present but
    unusable, or an end below the start (a reset), is *rejected*, which is
    not the same as *missing*: a missing primary end is estimated, a
    rejected one never is (#8 R07). A rejected start leaves no start."""
    s_v, e_v = _hours_value(start), _hours_value(end)
    end_rejected = end_rejected or (_present(end) and e_v is None)
    if s_v is not None and e_v is not None and e_v < s_v:
        e_v, end_rejected = None, True
    if s_v is None and e_v is None:
        return None
    return {"meter": meter, "label": label, "start": s_v, "end": e_v, "primary": False, "end_rejected": end_rejected}


def _channel_meter(meter: str, label: str, t, values) -> Optional[dict]:
    """A meter from a channel: its first and last usable readings, each kept
    only if seen within METER_EDGE_S of the recording's start or end.
    A meter never runs backwards, so any drop between usable readings is a
    reset or a fault and the end is rejected (R07). One observation is one
    reading: it is the start (or, failing that, the end), never both (R09)."""
    raw = pd.to_numeric(pd.Series(list(values)), errors="coerce")
    v = raw.map(_hours_value)
    t = pd.to_numeric(pd.Series(list(t)), errors="coerce")
    ok = v.notna() & t.notna()
    if not ok.any():
        return None
    first, last = ok.idxmax(), ok[::-1].idxmax()
    t0, t1 = t.dropna().iloc[0], t.dropna().iloc[-1]
    start = v[first] if t[first] - t0 <= METER_EDGE_S else None
    end = v[last] if t1 - t[last] <= METER_EDGE_S else None
    if first == last and start is not None:
        end = None
    reset = bool((v[ok].diff() < 0).any())
    # A non-zero, unusable reading after the last usable one (inf, a
    # negative) is a fault at the end too; trailing zeros are an unset meter.
    tail = raw[last + 1:]
    faulty_tail = bool((tail.notna() & (tail != 0) & tail.map(_hours_value).isna()).any())
    return _meter(meter, label, start, None if reset or faulty_tail else end, end_rejected=reset or faulty_tail)


def _set_meters(info: "AirframeInfo", meters: list, primary: Optional[str]) -> None:
    """Record the meters, the primary one first, and read engine_hours and
    engine_hours_end from it. The primary needs a start reading; without one
    there is none, and engine_hours stays unknown."""
    meters = [m for m in meters if m]
    prim = next((m for m in meters if m["meter"] == primary and m["start"] is not None), None)
    for m in meters:
        m["primary"] = m is prim
    meters.sort(key=lambda m: not m["primary"])
    info.meters = meters
    info.engine_hours = prim["start"] if prim else None
    info.engine_hours_end = prim["end"] if prim else None
    # A rejected primary end is not estimated (R07): operations reads this.
    info.engine_hours_end_rejected = bool(prim and prim.get("end_rejected"))


def _aircraft_log_info(meta_row: str, filename: str) -> AirframeInfo:
    """The aircraft log's metadata row (Spec 01 v0.25 §6.5): only hour-meter
    readings, `#hobbsOut=,hobbsIn=,tach1Out=127.3,…`. engine_hours is
    tach1Out; the ident comes from the file name; the product is AXIS."""
    d = {}
    for part in meta_row.strip().lstrip("\ufeff").lstrip("#").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            d[k.strip()] = v.strip()
    m = _AIRCRAFT_LOG_NAME.match(Path(filename).name)
    # Header readings only; _load_axis completes the tach meter from the
    # channel and sets engine_hours from it.
    info = AirframeInfo(
        aircraft_ident=m.group(1) if m else "",
        product="AXIS",
        airframe_hours=None,
        raw={**d, "_aircraft_log": True},
    )
    _set_meters(info, [_meter("tach", "Tach", d.get("tach1Out"), d.get("tach1In")),
                       _meter("hobbs", "Hobbs", d.get("hobbsOut"), d.get("hobbsIn"))], "tach")
    return info


def _aircraft_log_datetime(df: pd.DataFrame) -> pd.Series:
    """The aircraft log's clock (Spec 01 v0.25 §6.5): `timestamp` (ISO-8601
    UTC, milliseconds), never `localDate`/`localTime`. Shifted by the log's
    constant `utcOffset` so the frame is on the same local basis as the
    SD-card log and the G3X, and rounded to the second; the 1 s reindexing
    then absorbs the ±30 ms jitter."""
    ts = pd.to_datetime(df["timestamp"], utc=True, errors="coerce", format="ISO8601")
    offset = pd.Timedelta(0)
    if "utc_offset" in df.columns:
        vals = df["utc_offset"].dropna().astype(str).str.strip()
        vals = vals[vals.str.match(r"^[+-]\d{2}:\d{2}$")]
        if len(vals):
            o = vals.mode().iloc[0]
            sign = -1 if o[0] == "-" else 1
            offset = sign * pd.Timedelta(hours=int(o[1:3]), minutes=int(o[4:6]))
    return (ts + offset).dt.tz_localize(None).dt.round("1s")


def assignment_target(value) -> Optional[str]:
    """The registry channel of one channel assignment: a bare id
    ("co_ppm") or {"channel": "co_ppm", "ignore_value": 254} (Spec 01 v0.25)."""
    if isinstance(value, dict):
        return value.get("channel") or None
    return value or None


def assignment_ignore_value(value) -> Optional[float]:
    """The one sentinel an assignment treats as "not a reading", if any."""
    if isinstance(value, dict) and value.get("ignore_value") is not None:
        try:
            return float(value["ignore_value"])
        except (TypeError, ValueError):
            return None
    return None


def _apply_channel_assignments(df: pd.DataFrame, channel_assignments: Optional[dict]) -> None:
    """Spec 01 §6.5: a host-supplied {raw_id: registry_id} exposes a raw
    general-purpose channel under a registry id — only for a raw channel
    this frame has, and only for a registry channel it lacks natively. An
    assignment may carry one ignore value (v0.25): rows holding it are
    missing under the assigned name; the raw channel keeps them."""
    for raw, value in (channel_assignments or {}).items():
        target = assignment_target(value)
        if not str(raw).startswith("gp_analog_") or raw not in df.columns:
            continue
        if not target or target in df.columns:
            continue
        series = df[raw]
        ignore = assignment_ignore_value(value)
        if ignore is not None:
            series = series.where(series != ignore)
        df[target] = series


def _resample_1hz(df: pd.DataFrame, max_fill_gap_s: float) -> tuple[pd.DataFrame, float]:
    """Reindex onto a 1-second grid from the first to the last timestamp
    (Spec 01 §6.5 decision 1). Numeric channels are interpolated across
    holes of at most `max_fill_gap_s`; text, boolean and CAS channels carry
    the previous value forward across the same holes; longer holes stay
    missing. Filled rows are marked in `_filled`. Returns (frame, share)."""
    df = df.drop_duplicates(subset="datetime", keep="first").set_index("datetime")
    native = _median_interval_s(df.index.to_series())
    span_s = (df.index[-1] - df.index[0]).total_seconds()
    if span_s > _MAX_SESSION_S:
        # A corrupt clock would otherwise ask for millions of rows.
        raise ValueError(f"the log's timestamps span {span_s / 3600:.0f} hours — not one session; "
                         f"its clock looks corrupt")
    grid = pd.date_range(df.index[0], df.index[-1], freq="1s")
    out = df.reindex(grid)
    missing = ~out.index.isin(df.index)
    # Length of each run of missing seconds, per row.
    run_id = (missing != np.roll(missing, 1)).cumsum()
    run_len = pd.Series(missing).groupby(run_id).transform("sum").to_numpy()
    fillable = missing & (run_len <= max_fill_gap_s)
    limit = max(int(max_fill_gap_s), 0)
    for col in out.columns:
        numeric = pd.api.types.is_numeric_dtype(df[col]) and not pd.api.types.is_bool_dtype(df[col])
        if col in _CARRY_FORWARD_COLS or not numeric or not pd.api.types.is_numeric_dtype(out[col]):
            filled = out[col].ffill(limit=limit) if limit else out[col]
        else:
            filled = out[col].interpolate(method="time", limit=limit, limit_area="inside") if limit else out[col]
        # Only holes up to the limit are filled; rows of longer holes stay missing.
        out[col] = out[col].where(~fillable, filled)
    out["_filled"] = fillable
    out = out.rename_axis("datetime").reset_index()
    out.attrs["native_interval_s"] = native       # the log's own sampling, before this grid
    out.attrs["native_rows"] = int(len(df))
    share = float(fillable.mean()) if len(fillable) else 0.0
    return out, share


# A gap longer than this between two rows is a pause in logging, not its rate.
_SAMPLING_GAP_S = 10.0


def native_sampling(seconds) -> tuple[Optional[float], int]:
    """How a log was written (#8, review H02/H03): (interval in seconds, rows),
    from its ORIGINAL timestamps — before any rounding, deduplication or grid.
    `seconds`: the rows' times as seconds (floats) or datetimes; blanks are
    dropped. A clock with sub-second precision gives the median positive
    interval; a whole-second clock (an AXIS SD card at about 0.83 Hz steps by
    1 or 2 s, and may repeat a second) gives the mean interval, pauses longer
    than _SAMPLING_GAP_S left out. The interval is None unless it is finite
    and positive (repeated times, a single row)."""
    s = pd.Series(list(seconds))
    if pd.api.types.is_datetime64_any_dtype(s) or (len(s) and isinstance(s.dropna().iloc[0] if s.notna().any() else None, pd.Timestamp)):
        t = pd.to_datetime(s, errors="coerce").dropna()
        secs = (t - t.iloc[0]).dt.total_seconds() if len(t) else pd.Series(dtype=float)
    else:
        secs = pd.to_numeric(s, errors="coerce").dropna()
    count = int(len(secs))
    if count < 2:
        return None, count
    d = secs.diff().dropna()
    d = d[(d >= 0) & (d <= _SAMPLING_GAP_S)]
    whole = bool(((secs % 1).abs() < 1e-6).all())
    if whole and len(d):
        v = float(d.mean())
    else:
        pos = d[d > 0]
        v = float(pos.median()) if len(pos) else float("nan")
    return (round(v, 3) if v == v and v not in (float("inf"),) and v > 0 else None), count


def _median_interval_s(t: pd.Series) -> Optional[float]:
    """native_sampling's interval (kept for the grid's own record)."""
    return native_sampling(t)[0]


def load_log(
    path: str | Path,
    tz_aware: bool = False,
) -> tuple[pd.DataFrame, AirframeInfo]:
    """
    Load a single G3X EIS log file from disk.

    Thin wrapper around `load_log_bytes()` — reads the file's bytes and
    delegates. See `load_log_bytes()` for parsing details.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Log not found: {path}")
    return load_log_bytes(path.read_bytes(), path.name, tz_aware=tz_aware)


def load_directory(
    directory: str | Path,
    pattern: str = "*.csv",
    skip_ground_sessions: bool = True,
    workspace_dir: Optional[Path] = None,
    verbose: bool = True,
) -> list[tuple[pd.DataFrame, AirframeInfo]]:
    """
    Load all G3X log files from a directory.

    Matches the given pattern case-insensitively (so '*.csv' also picks up
    '.CSV', '.Csv', etc. — Garmin Pilot and some OS file pickers vary in
    the case they save with). Files are de-duplicated by resolved path so
    a case-insensitive match never double-counts the same file.

    Parameters
    ----------
    skip_ground_sessions : bool, default True
        Exclude ground-only sessions, short flights, and files with a
        large internal time gap (see workspace_dir below) — none of these
        have useful flight analytics, and including them produces
        misleading results in every downstream module (false temperature
        outliers, meaningless phase labels, blank cells across most
        analytics columns; short flights and ground sessions also inflate
        counts and degrade trend quality with x-axis points at identical
        engine-hours).

        Ground-session detection (Spec 02 §5.11.2): a file
        is excluded if and only if `detect_phases()` finds no row in an
        airborne phase (`phases.AIRBORNE_PHASES` — CLIMB, CRUISE, DESCENT,
        APPROACH, LANDING_ROLL; deliberately not TAKEOFF_ROLL, which is
        reachable from a ground run-up alone with no confirmed liftoff —
        see the comment on AIRBORNE_PHASES). This replaced an earlier
        RPM/IAS threshold approximation that was a proxy for what the phase
        detector already answers definitively — same state machine that
        labels the rest of the flight, not a second, cruder opinion.

        Pass skip_ground_sessions=False only if you specifically need to
        examine ground sessions (e.g. for ENGINE ECU start-up behavior
        in isolation from flight operations — but note that full flights
        contain all the same GROUND_START/LANE_CHECK/GROUND_SHUTDOWN patterns and are
        sufficient to establish those baselines without the noise). This
        also disables the short-flight and time-gap checks below, and
        exclusions.json is neither read nor written.

    workspace_dir : Path, optional
        Spec 02 §5.11. When given (and
        skip_ground_sessions is True), every exclusion decision is looked
        up and recorded in `workspace_dir/exclusions.json` (see
        `exclusions.py`) instead of being silently dropped:
          - A file with an existing entry (any category, auto or user) is
            skipped without re-parsing or re-running phase detection —
            the answer is already on record.
          - A newly-detected ground session, short flight (airborne time
            below `min_flight_duration_min` from the toolkit's
            config.json, default 10 min, 0 disables the check), or file
            with an internal time gap over 5 minutes (a strong signal of
            a mid-session avionics restart or SD card error —
            `corrupt_log`) gets a fresh auto-exclusion entry written
            before being skipped.
          - Ground session takes priority over short flight, which takes
            priority over the time-gap check, when more than one would
            apply — one entry per file, not a pile-up.
        A `user_override: true` entry (set via
        `exclusions.set_user_override`) always keeps its flight in the
        results despite matching one of the rules above. When
        workspace_dir is None (the default), only the ground-session rule
        applies (Spec 02 §5.11.2): auto-detect and skip, but don't persist
        anything.

    Returns a list of (DataFrame, AirframeInfo) tuples, sorted
    chronologically by the datetime of the first record. Every DataFrame
    carries a populated `phase` column (`detect_phases()` runs on every
    file regardless of `skip_ground_sessions`) — downstream callers that
    already re-run `detect_phases()` on the result get the same answer,
    just redundantly; nothing breaks either way.
    """
    directory = Path(directory)

    exclusions_data = _exclusions.load_exclusions(workspace_dir) if workspace_dir is not None else None
    min_flight_duration_min = resolve_min_flight_duration_min()

    # Case-insensitive glob: build a regex from the pattern and scan once,
    # rather than relying on Path.glob (which is case-sensitive on
    # Linux/Mac and would silently skip e.g. '.CSV' files).
    import re as _re
    regex = _re.compile(
        "^" + _re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$",
        _re.IGNORECASE,
    )
    from .log_sources import is_log_name
    seen: set[Path] = set()
    files = []
    for f in directory.iterdir():
        # A Dynon folder's ALERT_DATA / BLACK_BOX_LOG_DATA files are not logs.
        if f.is_file() and regex.match(f.name) and (pattern != "*.csv" or is_log_name(f.name)):
            resolved = f.resolve()
            if resolved not in seen:
                seen.add(resolved)
                files.append(f)
    files.sort()

    if not files:
        raise ValueError(f"No files matching '{pattern}' (case-insensitive) in {directory}")

    if verbose:
        print(f"Found {len(files)} file(s) matching '{pattern}' in {directory}")

    results = []
    failed  = []
    skipped = []

    # A file is one log unit, or — a Dynon log with several power cycles —
    # one unit per session, named `<file>#sNN` (log_units); exclusions are
    # recorded per unit.
    # Files are read one at a time; only the current file's bytes are held.
    n_units = [0]

    def _units():
        for f in files:
            try:
                data = f.read_bytes()
                units = log_units(data, f.name)
            except Exception as e:
                failed.append((f.name, str(e)))
                if verbose:
                    print(f"  ✗ {f.name}: {e}")
                continue
            for name, key in units:
                n_units[0] += 1
                yield f, data, name, key

    for f, data, filename, key in _units():
        try:
            if (skip_ground_sessions and exclusions_data is not None
                    and is_dynon_header(data[:4096].decode("utf-8-sig", errors="replace").split("\n", 1)[0])):
                _exclusions.bind_recording(workspace_dir, filename, key, dynon_version(data, filename))
                exclusions_data = _exclusions.load_exclusions(workspace_dir)
            # An existing exclusions.json entry (auto or user) is
            # authoritative — don't re-parse or re-run phase detection to
            # confirm what's already on record (Spec 02 §5.11.3).
            if (skip_ground_sessions and exclusions_data is not None
                    and _exclusions.is_excluded(filename, exclusions_data, key)):
                skipped.append(filename)
                if verbose:
                    print(f"  · {filename}  already excluded — skipped")
                continue

            df, info = load_log_bytes(data, filename)

            # ── Phase detection ──────────────────────────────────────────────
            # Runs regardless of skip_ground_sessions so every returned
            # DataFrame carries a populated 'phase' column (Spec 02
            # §5.11.2) — ground-session status is then read
            # directly off it rather than approximated separately.
            df = detect_phases(df, verbose=False)

            if skip_ground_sessions:
                category, reason = _exclusions.classify_for_auto_exclusion(
                    df, min_flight_duration_min, check_short_flight_and_gap=workspace_dir is not None,
                )

                if category is not None and workspace_dir is not None:
                    _exclusions.add_auto_exclusion(workspace_dir, filename, category, reason, key=key,
                                                    recording=info.raw.get("recording"))
                    # add_auto_exclusion() is a no-op if an entry already
                    # exists — which includes one a user already overrode
                    # (e.g. a prior run's auto-exclusion since flagged
                    # user_override: true). Re-check against the current
                    # on-disk state rather than the stale copy loaded at
                    # the top of this call, so that override wins here
                    # too, not just on this file's *next* run.
                    if not _exclusions.is_excluded(filename, _exclusions.load_exclusions(workspace_dir), key):
                        category = None

                if category is not None:
                    skipped.append(filename)
                    if verbose:
                        print(f"  · {filename}  [{df['datetime'].iloc[0]:%Y-%m-%d %H:%M}]  "
                              f"{reason} — skipped")
                    continue

            results.append((df, info))
            if verbose:
                start = df["datetime"].iloc[0]
                end   = df["datetime"].iloc[-1]
                dur   = (end - start).total_seconds() / 60
                fmt   = {"g3x_direct": "G3X", "garmin_pilot": "GarminPilot", "axis": "AXIS",
                         "aircraft_log": "AircraftLog", "dynon": "Dynon"}.get(
                    info.source_format, info.source_format)
                print(f"  ✓ {filename}  [{start:%Y-%m-%d %H:%M}]  {dur:.0f} min  "
                      f"{len(df)} rows  {info.aircraft_ident}  ({fmt})")
        except Exception as e:
            failed.append((filename, str(e)))
            if verbose:
                print(f"  ✗ {filename}: {e}")

    # Sort by first timestamp
    results.sort(key=lambda r: r[0]["datetime"].iloc[0])
    if verbose:
        print(f"\nLoaded {len(results)} flight(s)"
              + (f", skipped {len(skipped)} ground session(s)" if skipped else "")
              + (f", {len(failed)} failed" if failed else "")
              + f"  (total files found: {len(files)}, log units: {n_units[0]})")
        if failed:
            print(f"⚠ Failed files:")
            for name, err in failed:
                print(f"    {name}: {err}")
    return results


# ── Quick summary ─────────────────────────────────────────────────────────────

def log_summary(df: pd.DataFrame, info: AirframeInfo) -> dict:
    """Return a flat summary dict for a single flight."""
    start = df["datetime"].iloc[0]
    end   = df["datetime"].iloc[-1]
    dur_s = (end - start).total_seconds()

    airborne = df[df["rpm"].fillna(0) > 3000]

    summary = {
        "aircraft":      info.aircraft_ident,
        "date":          start.date(),
        "local_start":   start,
        "local_end":     end,
        "duration_min":  dur_s / 60,
        "rows":          len(df),
        "interval_s":    df["elapsed_s"].diff().mode()[0] if len(df) > 1 else None,
        "airborne_rows": len(airborne),
        "airborne_min":  len(airborne) / 60,
        "engine_hours_at_log": info.engine_hours,
        "source_file":   df["_source_file"].iloc[0],
        "source_format": info.source_format,
    }

    # Engine peaks (airborne)
    for col, label in [
        ("rpm",          "max_rpm"),
        ("power_pct",    "max_power_pct"),
        ("egt_max_f",    "max_egt_f"),
        ("egt_spread_f", "max_egt_spread_f"),
        ("oil_temp_f",   "max_oil_temp_f"),
        ("coolant_temp_f", "max_coolant_temp_f"),
        ("map_inhg",     "max_map_inhg"),
        ("fuel_flow_gph","max_fuel_flow_gph"),
    ]:
        if col in airborne.columns:
            summary[label] = airborne[col].dropna().max() if len(airborne) else None

    # Mean fuel flow in cruise (rough: airborne, VS settled)
    cruise = airborne[
        (airborne["vs_fpm"].abs() < 300) &
        (airborne["ias_kt"] > 60)
    ] if "vs_fpm" in airborne.columns and "ias_kt" in airborne.columns else pd.DataFrame()
    summary["cruise_fuel_flow_gph"] = cruise["fuel_flow_gph"].mean() if len(cruise) else None

    return summary


# ── Duplicate flight detection ─────────────────────────────────────────────────

@dataclass
class DuplicateGroup:
    """A set of files judged to represent the same physical flight."""
    files: list[str]
    aircraft_ident: str
    overlap_start: pd.Timestamp
    overlap_end: pd.Timestamp
    match_kind: str    # "exact" | "overlap"
    detail: str

    def __str__(self):
        names = ", ".join(self.files)
        return (f"[{self.match_kind}] {self.aircraft_ident}  "
                f"{self.overlap_start:%Y-%m-%d %H:%M}–{self.overlap_end:%H:%M}  "
                f"({names})  — {self.detail}")


def source_key(data: bytes) -> str:
    """
    Identifies one exported file (Spec 01 §6.1): SHA-256 of the file
    bytes, hex, first 16 characters.
    """
    return hashlib.sha256(data).hexdigest()[:16]


def flight_id(fingerprint: tuple) -> str:
    """
    Identifies one physical flight across export paths (Spec 01 §6.1):
    an opaque hash of `flight_fingerprint()`'s output. Two files with the
    same fingerprint (e.g. an SD-card export and a Garmin Pilot export of
    the same flight) share a flight_id but differ in source_key.

    Not an anonymization mechanism — the underlying fingerprint fields
    are low-entropy. Identifying fields are carried separately in
    FlightAnalysis.header and are what the `anonymize` option strips.
    """
    aircraft_ident, system_id, start_minute = fingerprint
    canonical = f"{aircraft_ident}|{system_id}|{start_minute.isoformat() if start_minute is not None else ''}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def flight_fingerprint(df: pd.DataFrame, info: AirframeInfo) -> tuple:
    """
    A coarse identity key for a flight: same aircraft, same G3X unit,
    same start minute. Two files sharing this fingerprint are almost
    certainly the same physical flight exported through different paths
    (e.g. SD-card download vs. Garmin Pilot export) — start time alone
    can't distinguish them since both preserve the original timestamps.

    Truncated to the minute (not the second) deliberately: some export
    paths round or drop the first partial second, so an exact-second
    match is too strict and would miss genuine duplicates.
    """
    if info.source_format in DYNON_FORMATS:
        # Candidate identity only. Workspace reconciliation checks the full
        # overlap before attaching any different version to this flight.
        return (info.aircraft_ident, info.raw["recording"]["session"], None)
    start_minute = df["datetime"].iloc[0].floor("min") if len(df) else None
    # Source identity (Spec 01 §6.1/§6.5): the G3X system_id, or the
    # product name ("AXIS") for both AXIS formats, which carry no system id.
    source_identity = info.product if info.source_format in AXIS_FORMATS else info.system_id
    return (info.aircraft_ident, source_identity, start_minute)


def find_duplicate_flights(
    flights: list[tuple[pd.DataFrame, AirframeInfo]],
    overlap_threshold: float = 0.8,
) -> list[DuplicateGroup]:
    """
    Detect flights in a loaded batch that represent the same physical
    flight, via two passes:

    1. EXACT — same aircraft + same G3X unit + same start minute.
       This catches the common case: the same flight exported once
       directly from the SD card and once via Garmin Pilot.

    2. OVERLAP — same aircraft + time windows overlap by more than
       `overlap_threshold` of the shorter flight's duration, even if
       start times differ (e.g. one export is missing the first few
       minutes of avionics-on time that the other captured).

    Returns a list of DuplicateGroup objects. An empty list means no
    duplicates were found. This does NOT decide which file to keep —
    that's a judgement call (e.g. prefer the higher row-count / more
    complete export), left to the caller.
    """
    groups: list[DuplicateGroup] = []
    seen_pairs: set[frozenset] = set()

    # ── Pass 1: exact fingerprint match ──────────────────────────────────────
    by_fingerprint: dict[tuple, list[int]] = {}
    for idx, (df, info) in enumerate(flights):
        by_fingerprint.setdefault(flight_fingerprint(df, info), []).append(idx)
    # A Dynon session id is a lookup, not proof: within it, only versions
    # of one recording (equal, or a verified shorter download) are a group.
    exact_sets: list[tuple[tuple, list[int], str]] = []
    for fp, idxs in by_fingerprint.items():
        if len(idxs) > 1 and all(flights[i][1].source_format == "dynon" for i in idxs):
            for version in _dynon_versions(flights, idxs):
                exact_sets.append((fp, version, "same SkyView recording; the shorter downloads are its first rows"))
        else:
            exact_sets.append((fp, idxs, "identical start minute"))

    for fp, idxs, why in exact_sets:
        if len(idxs) > 1:
            names = [flights[i][0]["_source_file"].iloc[0] for i in idxs]
            starts = [flights[i][0]["datetime"].iloc[0] for i in idxs]
            ends   = [flights[i][0]["datetime"].iloc[-1] for i in idxs]
            row_counts = [len(flights[i][0]) for i in idxs]
            groups.append(DuplicateGroup(
                files=names,
                aircraft_ident=fp[0],
                overlap_start=min(starts),
                overlap_end=max(ends),
                match_kind="exact",
                detail=f"{why}; row counts: {row_counts}",
            ))
            seen_pairs.add(frozenset(idxs))
            # Every pair within the group, too: with three or more copies
            # (each Dynon download repeats every flight) the overlap pass
            # must not pair them up again and drop all but one.
            seen_pairs.update(frozenset((a, b)) for a in idxs for b in idxs if a != b)

    # ── Pass 2: time-window overlap (catches near-matches the exact pass missed) ──
    n = len(flights)
    for i in range(n):
        for j in range(i + 1, n):
            key = frozenset([i, j])
            if key in seen_pairs:
                continue   # already caught by exact match

            df_a, info_a = flights[i]
            df_b, info_b = flights[j]
            # Time overlap is not evidence of an identical SkyView session.
            if info_a.source_format == "dynon" or info_b.source_format == "dynon":
                continue
            if info_a.aircraft_ident != info_b.aircraft_ident:
                continue
            if not info_a.aircraft_ident:
                continue   # can't compare unknown aircraft

            a_start, a_end = df_a["datetime"].iloc[0], df_a["datetime"].iloc[-1]
            b_start, b_end = df_b["datetime"].iloc[0], df_b["datetime"].iloc[-1]

            overlap_start = max(a_start, b_start)
            overlap_end   = min(a_end, b_end)
            overlap_s = (overlap_end - overlap_start).total_seconds()
            if overlap_s <= 0:
                continue   # no time overlap at all

            a_dur = (a_end - a_start).total_seconds()
            b_dur = (b_end - b_start).total_seconds()
            shorter_dur = min(a_dur, b_dur)
            if shorter_dur <= 0:
                continue

            overlap_frac = overlap_s / shorter_dur
            if overlap_frac >= overlap_threshold:
                groups.append(DuplicateGroup(
                    files=[df_a["_source_file"].iloc[0], df_b["_source_file"].iloc[0]],
                    aircraft_ident=info_a.aircraft_ident,
                    overlap_start=overlap_start,
                    overlap_end=overlap_end,
                    match_kind="overlap",
                    detail=f"{overlap_frac*100:.0f}% time overlap "
                           f"(rows: {len(df_a)} vs {len(df_b)})",
                ))

    return groups


def deduplicate_flights(
    flights: list[tuple[pd.DataFrame, AirframeInfo]],
    prefer: str = "most_rows",
    verbose: bool = True,
) -> list[tuple[pd.DataFrame, AirframeInfo]]:
    """
    Remove duplicate flights from a loaded batch, keeping one
    representative per duplicate group.

    prefer:
        "most_rows" (default) — keep the file with more data rows,
            on the theory that a more complete capture (e.g. SD-card
            download that wasn't truncated) is the better source.
        "g3x_direct" — prefer a G3X-direct download over a Garmin
            Pilot export when both are present in the group.

    This is a convenience wrapper around find_duplicate_flights() for
    callers (like 03_multi_flight_insights.py) that just want a clean
    deduplicated list without examining the groups themselves.
    """
    dup_groups = find_duplicate_flights(flights)
    if not dup_groups:
        return flights

    # Map source_file -> index for quick lookup
    file_to_idx = {df["_source_file"].iloc[0]: i for i, (df, _) in enumerate(flights)}

    def rows(i: int) -> int:
        # A SkyView version by its native rows (R07): two downloads can
        # differ in samples yet project onto the same 1 Hz seconds.
        recording = flights[i][1].raw.get("recording") if flights[i][1].source_format in DYNON_FORMATS else None
        return recording["rows"] if recording else len(flights[i][0])

    drop_indices: set[int] = set()
    for group in dup_groups:
        idxs = [file_to_idx[f] for f in group.files if f in file_to_idx]
        if len(idxs) < 2:
            continue

        if prefer == "g3x_direct":
            g3x_idxs = [i for i in idxs if flights[i][1].source_format == "g3x_direct"]
            keep = g3x_idxs[0] if g3x_idxs else max(idxs, key=rows)
        else:  # most_rows, after the source preference (Spec 01 v0.25 §6.5):
            # an aircraft log beats the AXIS SD-card log of the same flight.
            keep = max(idxs, key=lambda i: (flights[i][1].source_format == "aircraft_log", rows(i)))

        for i in idxs:
            if i != keep:
                drop_indices.add(i)

        if verbose:
            kept_name = flights[keep][0]["_source_file"].iloc[0]
            dropped_names = [flights[i][0]["_source_file"].iloc[0] for i in idxs if i != keep]
            print(f"  ⚠ Duplicate flight detected ({group.match_kind}): "
                  f"keeping '{kept_name}', dropping {dropped_names}")

    return [f for i, f in enumerate(flights) if i not in drop_indices]
