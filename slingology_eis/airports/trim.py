"""
Rebuild airports.csv.gz from OurAirports (Spec 16 §9 Q5).

    curl -sSfLO https://davidmegginson.github.io/ourairports-data/airports.csv
    curl -sSfLO https://davidmegginson.github.io/ourairports-data/runways.csv
    python -m slingology_eis.airports.trim airports.csv runways.csv

or, to add the time-zone columns to the table as it stands (D25):

    python -m slingology_eis.airports.trim --zones

Both need `timezonefinder` (a build-time tool only — the app never imports
it; README.md records the version used). Each airport gets its IANA zone
(`tz`) and that zone's standard UTC offset in minutes (`std_offset_min`):
the smaller of its 15 January and 15 July offsets in ZONE_REFERENCE_YEAR,
which is standard time in either hemisphere. Flight identification adds
daylight saving by the airport's region at run time.

The trim: airports of type small/medium/large airport (no heliports,
balloonports, seaplane bases or closed fields) with at least one open
runway at least 300 m (984 ft) long; columns ident, icao, gps, iata, local,
name, municipality, region, lat, lon (5 decimals ≈ 1 m), elev_ft. Then record the
download date in README.md.
"""
from __future__ import annotations

import csv
import gzip
import sys
from pathlib import Path

MIN_RUNWAY_FT = 984          # 300 m
TYPES = {"small_airport", "medium_airport", "large_airport"}
COLUMNS = ("ident", "icao", "gps", "iata", "local", "name", "municipality", "region", "lat", "lon", "elev_ft",
           "tz", "std_offset_min")
ZONE_REFERENCE_YEAR = 2026
TABLE = Path(__file__).with_name("airports.csv.gz")


def zone_of(finder, lat: float, lon: float) -> tuple[str, str]:
    """(IANA zone, standard UTC offset in minutes) of a point; ("", "")
    where the boundaries give none."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = finder.timezone_at(lat=lat, lng=lon) or ""
    if not tz:
        return "", ""
    z = ZoneInfo(tz)
    offsets = [datetime(ZONE_REFERENCE_YEAR, month, 15, 12, tzinfo=z).utcoffset() for month in (1, 7)]
    return tz, str(int(min(offsets).total_seconds() // 60))


def _with_zones(rows: list) -> list:
    from timezonefinder import TimezoneFinder
    finder = TimezoneFinder(in_memory=True)
    return [(*r, *zone_of(finder, float(r[8]), float(r[9]))) for r in rows]


def _write(rows: list, out: Path) -> None:
    with gzip.open(out, "wt", encoding="utf-8", newline="") as g:
        w = csv.writer(g)
        w.writerow(COLUMNS)
        w.writerows(rows)


def add_zones(table: Path = TABLE) -> int:
    """Add (or refresh) the time-zone columns of an existing table."""
    with gzip.open(table, "rt", encoding="utf-8", newline="") as f:
        rows = [tuple(r[c] for c in COLUMNS[:11]) for r in csv.DictReader(f)]
    _write(_with_zones(rows), table)
    return len(rows)


def trim(airports_csv: Path, runways_csv: Path, out: Path) -> int:
    long_enough: set[str] = set()
    with open(runways_csv, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                ft = float(r["length_ft"] or 0)
            except ValueError:
                continue
            if ft >= MIN_RUNWAY_FT and r.get("closed", "0") != "1":
                long_enough.add(r["airport_ref"])
    rows = []
    with open(airports_csv, newline="", encoding="utf-8") as f:
        for a in csv.DictReader(f):
            if a["type"] not in TYPES or a["id"] not in long_enough:
                continue
            rows.append((a["ident"], a.get("icao_code") or "", a["gps_code"] or "", a["iata_code"] or "",
                         a["local_code"] or "",
                         a["name"], a["municipality"] or "", a["iso_region"] or "",
                         f"{float(a['latitude_deg']):.5f}", f"{float(a['longitude_deg']):.5f}",
                         a["elevation_ft"] or ""))
    rows.sort()
    _write(_with_zones(rows), out)
    return len(rows)


if __name__ == "__main__":
    if sys.argv[1:] == ["--zones"]:
        print(f"{add_zones()} airports given time zones")
    else:
        print(f"{trim(Path(sys.argv[1]), Path(sys.argv[2]), TABLE)} airports")
