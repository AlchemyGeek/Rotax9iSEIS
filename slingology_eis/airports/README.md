# Airport table (Spec 16 D10, §4.4, §9 Q5)

`airports.csv.gz` — the airports flight identification resolves GPS fixes
against (`slingology_eis/flight_ident.py`).

- **Source:** OurAirports (public domain), `airports.csv` and `runways.csv`
  from https://davidmegginson.github.io/ourairports-data/
- **Downloaded:** 2026-11-15
- **Trim** (`trim.py`): small, medium and large airports (no heliports,
  balloonports, seaplane bases or closed fields) with at least one open
  runway of 300 m (984 ft) or more — 28 916 airports, 0.98 MB gzipped.
  Columns: ident, icao, gps, iata, local, name, municipality, region, lat,
  lon (5 decimals), elev_ft, tz, std_offset_min.
- **Time zones (D25):** `tz` is the IANA zone at the airport's position and
  `std_offset_min` its standard UTC offset in minutes (the smaller of its
  15 January and 15 July offsets in 2026, so standard time in either
  hemisphere). Generated with **timezonefinder 8.2.0** (its bundled
  boundary data) and Python's `zoneinfo`, a **build-time tool only**: the
  app never imports it and makes no network request. Flight identification
  uses the standard offset plus daylight saving by the airport's region
  (US, Canada, EU/UK; none in Arizona, Hawaii, Saskatchewan, Yukon), the
  same in every host (server, browser, CLI). The IANA name is kept for
  reference and future exact rules: 36 KB of the 0.98 MB gzipped table,
  not used at run time because the browser runtime has no time-zone
  database. All 28 916 airports have a zone (401 distinct).
- **Refresh:** by hand with a release — download the two files, then

      pip install timezonefinder==8.2.0      # in a scratch environment
      python -m slingology_eis.airports.trim airports.csv runways.csv

  and update the date and tool version above. To recompute only the time
  zones of the table as it stands: `python -m slingology_eis.airports.trim --zones`.
  Check that the time-zone tests (`tests/unit/test_flight_ident_zones.py`)
  still pass.
