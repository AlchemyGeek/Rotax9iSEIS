"""A recording with no GPS fix that never took off is placed where the
aircraft was (Spec 16 E15): before, it showed in UTC with no airport
("16:20 UTC+00:00 · —") beside sessions at 67FL in EST."""
from __future__ import annotations

import json

from slingology_eis import flight_ident as fi


def _doc(ws, fid, utc, *, route=(), source="airport", offset="-05:00", takeoffs=0, minutes=1):
    from datetime import datetime, timedelta
    u = datetime.fromisoformat(utc)
    off_min = 0 if offset == "+00:00" else -300
    loc = u + timedelta(minutes=off_min)
    d = {"version": fi.IDENT_VERSION, "route": list(route), "dep_airport": route[0] if route else None,
         "stops": [], "takeoffs": takeoffs, "landings": takeoffs, "tz_source": source,
         "utc_offset": offset, "end_utc_offset": offset, "utc_start": utc + "Z",
         "start_local": loc.isoformat() + offset, "end_local": (loc + timedelta(minutes=minutes)).isoformat() + offset,
         "tz_abbrev": "EST" if offset != "+00:00" else "UTC+00:00", "key": "k"}
    (ws / "flights" / fid).mkdir(parents=True)
    (ws / "flights" / fid / fi.FILENAME).write_text(json.dumps(d))


def test_a_session_without_a_fix_takes_the_previous_flights_airport_and_zone(tmp_path):
    _doc(tmp_path, "before", "2026-12-08T15:49:42", route=["67FL"])
    _doc(tmp_path, "nofix", "2026-12-08T16:20:24", source="log", offset="+00:00")      # SkyView System Time
    assert fi.place_on_ground(tmp_path) == 1
    d = fi.load(tmp_path, "nofix")
    assert (d["tz_source"], d["placed_from"], d["route"], d["tz_abbrev"]) == ("previous_flight", "before", ["67FL"], "EST")
    assert d["start_local"] == "2026-12-08T11:20:24-05:00" and d["utc_start"] == "2026-12-08T16:20:24Z"
    assert d["local_date"] == "2026-12-08"


def test_with_nothing_earlier_it_takes_the_next_flights_departure(tmp_path):
    _doc(tmp_path, "nofix", "2026-12-08T16:20:24", source="none", offset="+00:00")
    _doc(tmp_path, "after", "2026-12-09T14:00:00", route=["67FL", "48X"], takeoffs=1)
    fi.place_on_ground(tmp_path)
    d = fi.load(tmp_path, "nofix")
    assert (d["tz_source"], d["route"]) == ("next_flight", ["67FL"])


def test_nothing_is_placed_from_far_away_in_time_or_after_a_takeoff(tmp_path):
    _doc(tmp_path, "old", "2026-10-01T15:00:00", route=["67FL"])                     # > 14 days before
    _doc(tmp_path, "nofix", "2026-12-08T16:20:24", source="log", offset="+00:00")
    _doc(tmp_path, "flew", "2026-12-08T18:00:00", source="log", offset="+00:00", takeoffs=1)  # it moved: not placed
    _doc(tmp_path, "g3x", "2026-12-08T19:00:00", source="log", offset="-05:00")       # a real local offset: kept
    assert fi.place_on_ground(tmp_path) == 0
    assert fi.load(tmp_path, "nofix")["tz_source"] == "log"
    assert fi.load(tmp_path, "g3x")["tz_abbrev"] == "EST"


def test_a_placement_goes_back_to_utc_when_its_neighbour_goes(tmp_path):
    _doc(tmp_path, "before", "2026-12-08T15:49:42", route=["67FL"])
    _doc(tmp_path, "nofix", "2026-12-08T16:20:24", source="log", offset="+00:00")
    fi.place_on_ground(tmp_path)
    import shutil
    shutil.rmtree(tmp_path / "flights" / "before")
    fi.place_on_ground(tmp_path)
    d = fi.load(tmp_path, "nofix")
    assert (d["tz_source"], d["route"], d["start_local"]) == ("none", [], "2026-12-08T16:20:24+00:00")
