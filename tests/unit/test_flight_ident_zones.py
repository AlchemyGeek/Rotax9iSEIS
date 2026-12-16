"""D25: a flight's local time from the time zone of its airports (the
bundled table's IANA zone and standard offset), not the longitude — with
daylight saving by region, the arrival shown in the arrival's zone, and the
longitude only as a labelled fallback. UTC stays the recorded time."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from slingology_eis import flight_ident as FI


def _at(code: str) -> tuple[float, float, float]:
    a = FI.airports()
    i = next(i for i in range(len(a["ident"])) if code in (a["icao"][i], a["ident"][i], a["gps"][i]))
    return float(a["lat"][i]), float(a["lon"][i]), float(a["elev"][i])


def _flight(dep, arr, utc_start: str, minutes: int = 40, gps: bool = True, offset: str | None = None):
    """A flight from `dep` to `arr` (airport codes, or (lat, lon, elev)),
    on a UTC clock as AXIS and Dynon logs keep it (no utc_offset column,
    unless `offset` is given, as a G3X log's), 1 Hz."""
    (la0, lo0, e0), (la1, lo1, e1) = (d if isinstance(d, tuple) else _at(d) for d in (dep, arr))
    rows, phases = [], []

    def seg(n, a, b, alt0, alt1, phase):
        s = len(rows)
        for k in range(n):
            f = k / max(1, n - 1)
            rows.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, alt0 + (alt1 - alt0) * f))
        phases.append({"phase": phase, "start_s": float(s), "end_s": float(len(rows))})
    air = minutes * 60 - 260
    seg(120, (la0, lo0), (la0, lo0), e0, e0, "TAXI")
    seg(10, (la0, lo0), (la0, lo0), e0, e0, "TAKEOFF_ROLL")
    seg(air, (la0, lo0), (la1, lo1), e0 + 20, e1 + 40, "CRUISE")
    seg(10, (la1, lo1), (la1, lo1), e1, e1, "LANDING_ROLL")
    seg(120, (la1, lo1), (la1, lo1), e1, e1, "TAXI")
    df = pd.DataFrame(rows, columns=["lat", "lon", "baro_alt_ft"])
    if not gps:
        df["lat"] = np.nan
        df["lon"] = np.nan
    df["elapsed_s"] = np.arange(len(df), dtype=float)
    df["datetime"] = pd.Timestamp(utc_start) + pd.to_timedelta(df["elapsed_s"], unit="s")
    if offset is not None:
        df["utc_offset"] = offset
    return FI.compute(df, phases)


def test_ksrq_is_eastern_not_the_longitudes_central():
    f = _flight("KSRQ", "KSRQ", "2026-01-15 14:00:00")             # 82.55° W: longitude said UTC−06:00
    assert (f["tz_source"], f["tz_zone"], f["utc_offset"], f["tz_abbrev"]) == \
        ("airport", "America/New_York", "-05:00", "EST")
    assert f["start_local"] == "2026-01-15T09:00:00-05:00" and f["utc_start"] == "2026-01-15T14:00:00Z"


def test_67fl_in_summer_is_edt():
    f = _flight("67FL", "KSRQ", "2026-07-04 13:00:00")
    assert (f["utc_offset"], f["tz_abbrev"], f["start_local"]) == ("-04:00", "EDT", "2026-07-04T09:00:00-04:00")


@pytest.mark.parametrize("utc,offset,abbr", [("2026-01-15 15:00:00", "-06:00", "CST"),
                                              ("2026-07-15 15:00:00", "-05:00", "CDT")])
def test_the_western_panhandle_is_central(utc, offset, abbr):
    f = _flight("KPNS", "KECP", utc)
    assert (f["tz_zone"], f["utc_offset"], f["tz_abbrev"]) == ("America/Chicago", offset, abbr)


@pytest.mark.parametrize("utc", ["2026-01-15 17:00:00", "2026-07-15 17:00:00"])
def test_arizona_keeps_mountain_standard_time_all_year(utc):
    f = _flight("KPHX", "KGCN", utc)
    assert (f["tz_zone"], f["utc_offset"], f["tz_abbrev"]) == ("America/Phoenix", "-07:00", "MST")


@pytest.mark.parametrize("utc,abbr", [
    ("2026-03-07 15:00:00", "EST"),     # the day before daylight saving begins (2nd Sunday of March)
    ("2026-03-08 15:00:00", "EDT"),     # the day it begins
    ("2026-10-31 15:00:00", "EDT"),     # the day before it ends (1st Sunday of November)
    ("2026-11-01 15:00:00", "EST"),     # the day it ends
])
def test_daylight_saving_transitions(utc, abbr):
    assert _flight("KSRQ", "KSRQ", utc)["tz_abbrev"] == abbr


def test_the_arrival_is_shown_in_the_arrivals_zone():
    # Tallahassee (Eastern) to Pensacola (Central).
    f = _flight("KTLH", "KPNS", "2026-01-15 14:00:00", minutes=60)
    assert (f["utc_offset"], f["tz_abbrev"], f["tz_zone"]) == ("-05:00", "EST", "America/New_York")
    assert (f["end_utc_offset"], f["end_tz_abbrev"], f["end_tz_zone"]) == ("-06:00", "CST", "America/Chicago")
    assert f["start_local"] == "2026-01-15T09:00:00-05:00"
    assert f["end_local"] == "2026-01-15T08:59:59-06:00"            # 15:00 UTC, in Central time
    assert f["local_date"] == "2026-01-15"
    # The timeline stays in the departure's zone throughout.
    assert FI.local_clock(f, None, 3599) == "2026-01-15 09:59:59 EST"


def test_without_gps_the_time_stays_utc():
    f = _flight("KSRQ", "KSRQ", "2026-01-15 14:00:00", gps=False)
    assert (f["tz_source"], f["utc_offset"], f["tz_zone"]) == ("none", "+00:00", None)
    assert f["start_local"] == "2026-01-15T14:00:00+00:00" and f["utc_start"] == "2026-01-15T14:00:00Z"


def test_far_from_any_airport_the_longitude_is_a_labelled_fallback():
    mid_atlantic = (35.0, -45.0, 0.0)                                # > 150 km from any airport
    f = _flight(mid_atlantic, mid_atlantic, "2026-01-15 14:00:00")
    assert (f["tz_source"], f["utc_offset"], f["tz_zone"]) == ("longitude", "-03:00", None)


def test_a_logs_own_zone_is_kept():
    # A G3X log carries its zone: used as it is, for start and end alike.
    f = _flight("KTLH", "KPNS", "2026-01-15 09:00:00", minutes=60, offset="-05:00")
    assert (f["tz_source"], f["utc_offset"], f["end_utc_offset"]) == ("log", "-05:00", "-05:00")
    assert f["start_local"] == "2026-01-15T09:00:00-05:00" and f["utc_start"] == "2026-01-15T14:00:00Z"


def test_every_airport_in_the_table_has_a_zone():
    a = FI.airports()
    assert np.isfinite(a["std"]).all() and all(a["tz"])


# ── Daylight saving switches at its hour, not its date ───────────────────────

@pytest.mark.parametrize("utc,local,abbr", [
    # 8 March 2026: clocks go from 02:00 EST to 03:00 EDT (07:00 UTC).
    ("2026-03-08 06:15:00", "2026-03-08T01:15:00-05:00", "EST"),
    ("2026-03-08 06:59:00", "2026-03-08T01:59:00-05:00", "EST"),
    ("2026-03-08 07:00:00", "2026-03-08T03:00:00-04:00", "EDT"),
    # 1 November 2026: clocks go from 02:00 EDT back to 01:00 EST (06:00 UTC).
    ("2026-11-01 05:15:00", "2026-11-01T01:15:00-04:00", "EDT"),
    ("2026-11-01 05:59:00", "2026-11-01T01:59:00-04:00", "EDT"),
    ("2026-11-01 06:00:00", "2026-11-01T01:00:00-05:00", "EST"),
    ("2026-12-12 14:00:00", "2026-12-12T09:00:00-05:00", "EST"),
])
def test_us_daylight_saving_switches_at_two_in_the_morning(utc, local, abbr):
    f = _flight("KSRQ", "KSRQ", utc)
    assert (f["start_local"], f["tz_abbrev"]) == (local, abbr)


def test_a_flight_across_the_switch_lands_in_the_new_time():
    # Departs 01:30 EST, lands 40 min later at 03:10 EDT.
    f = _flight("KSRQ", "KSRQ", "2026-03-08 06:30:00")
    assert (f["start_local"], f["tz_abbrev"]) == ("2026-03-08T01:30:00-05:00", "EST")
    assert (f["end_local"], f["end_tz_abbrev"]) == ("2026-03-08T03:09:59-04:00", "EDT")


@pytest.mark.parametrize("utc,offset", [
    ("2026-03-29 00:59:00", "+00:00"), ("2026-03-29 01:00:00", "+01:00"),   # UK: 01:00 UTC, last Sunday of March
    ("2026-10-25 00:59:00", "+01:00"), ("2026-10-25 01:00:00", "+00:00"),   # and of October
])
def test_european_daylight_saving_switches_at_one_utc(utc, offset):
    assert _flight("EGLL", "EGLL", utc)["utc_offset"] == offset


def test_the_answer_agrees_with_the_iana_database_around_every_2026_switch():
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo
    for code, tz, days in (("KSRQ", "America/New_York", ("2026-03-08", "2026-11-01")),
                           ("KPNS", "America/Chicago", ("2026-03-08", "2026-11-01")),
                           ("EGLL", "Europe/London", ("2026-03-29", "2026-10-25"))):
        for day in days:
            for minutes in range(0, 12 * 60, 15):
                utc = datetime.fromisoformat(day) + timedelta(minutes=minutes)
                want = utc.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz)).utcoffset()
                got = _flight(code, code, utc.isoformat(sep=" "), minutes=5)["utc_offset"]
                sign = -1 if got[0] == "-" else 1
                assert sign * (int(got[1:3]) * 60 + int(got[4:])) == want.total_seconds() // 60, (code, utc)


def test_the_longitude_fallback_also_puts_the_arrival_past_a_switch(monkeypatch):
    # Only reached when no airport near the flight has a zone (none in the
    # table today): a copy of the table without zones stands in for it.
    a = dict(FI.airports())
    a["std"] = np.full(len(a["std"]), np.nan)
    monkeypatch.setattr(FI, "airports", lambda: a)
    f = _flight("KSRQ", "KSRQ", "2026-03-08 07:30:00")              # 82.55° W: the longitude says Central; it switches at 08:00 UTC
    assert f["tz_source"] == "longitude"
    assert (f["utc_offset"], f["end_utc_offset"]) == ("-06:00", "-05:00")   # CST at departure, CDT on landing
