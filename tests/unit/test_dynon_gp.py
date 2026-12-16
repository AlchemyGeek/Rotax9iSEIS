"""D24 (issue #3): SkyView general-purpose inputs enter raw as gp_analog_<n>,
as AXIS ones do, and reach a registry channel only through the workspace's
channel assignment (Spec 01 §6.5, Spec 14 §5.3). Synthetic logs only."""
from __future__ import annotations

import base64

from slingology_eis import loader as L

from .test_dynon_loader import NAME, _csv, _session
from .test_server import _flying_rows, _node_host, isolated_packaged_home, registry_server, rpc  # noqa: F401


def _gp_flight(gp, anchor: str = "2026-12-11 14:00:00") -> list[str]:
    """The synthetic flight of test_dynon_loader._flight, with GP Input 3
    reading gp(i) (a string, as SkyView writes it, or None for blank)."""
    prof = _flying_rows(n_cruise=700) + [(2000, 10, 100.0, 0)] * 30 + [(0, 0, 100.0, 0)] * 5

    def values(i, _st):
        rpm, ias, alt, vs = prof[i]
        return {"TACH (CAN)": rpm, "RPM L": rpm, "Indicated Airspeed (knots)": ias, "Pressure Altitude (ft)": alt,
                "Vertical Speed (ft/min)": vs, "FLOW (CAN)": 6.5 if rpm else 0, "GP Input 3": gp(i)}
    return _session(len(prof), anchor=anchor, values=values)


def test_a_gp_input_with_readings_enters_raw_under_its_number():
    df, _info = L.load_log_bytes(_csv(_gp_flight(lambda i: f"+{2 + i % 5}.0")), NAME)
    assert df["gp_analog_3"].dtype.kind == "f" and (df["gp_analog_3"].min(), df["gp_analog_3"].max()) == (2.0, 6.0)
    assert "GP Input 3" not in df.columns                       # one name for one reading
    # The empty inputs bring nothing, under either name.
    assert [c for c in df.columns if c.startswith(("gp_analog_", "GP Input"))] == ["gp_analog_3"]


def test_a_gp_input_is_never_named_by_assumption():
    df, _info = L.load_log_bytes(_csv(_gp_flight(lambda i: "5.0")), NAME)
    assert "co_ppm" not in df.columns


def test_a_channel_assignment_names_it_with_its_ignore_value():
    data = _csv(_gp_flight(lambda i: "254.0" if i < 20 else f"{2 + i % 5}.0"))
    df, _ = L.load_log_bytes(data, NAME, channel_assignments={"gp_analog_3": "co_ppm"})
    assert df["co_ppm"].equals(df["gp_analog_3"].rename("co_ppm"))
    df, _ = L.load_log_bytes(data, NAME, channel_assignments={"gp_analog_3": {"channel": "co_ppm", "ignore_value": 254}})
    assert df["co_ppm"].max() == 6.0 and df["gp_analog_3"].max() == 254.0
    # Never over a channel the log has natively (fuel pressure here).
    df, _ = L.load_log_bytes(data, NAME, channel_assignments={"gp_analog_3": "fuel_press_psi"})
    assert df["fuel_press_psi"].max() < 100


def test_each_session_keeps_its_own_gp_readings():
    data = _csv(_session(120, anchor="2026-12-11 13:00:00"), _gp_flight(lambda i: "3.5"))
    first, _ = L.load_log_bytes(data, f"{NAME}#s01")
    second, _ = L.load_log_bytes(data, f"{NAME}#s02")
    assert "gp_analog_3" not in first.columns and second["gp_analog_3"].eq(3.5).all()


def test_skyview_gp_inputs_are_assignable_in_settings(registry_server):
    """The AXIS round trip (test_server.test_log_channel_assignment_round_trip)
    on a SkyView log: listed with its source and range, a native channel
    refused as a target, the flight re-analysed and carrying the channel."""
    url = registry_server
    rpc(url, "create_workspace", {"name": "SkyView", "engine_model": "912iS"})
    data = _csv(_gp_flight(lambda i: f"{2 + i % 5}.0"))
    imported = rpc(url, "import_files", {"files": [{"content_base64": base64.b64encode(data).decode(), "filename": NAME}]})
    assert imported["ok"], imported
    fid = imported["result"]["results"][0]["flight_id"]
    fa = rpc(url, "get_flight", {"flight_id": fid})["result"]["flight_analysis"]
    assert "gp_analog_3" in fa["available_channels"] and "co_ppm" not in fa["available_channels"]

    a3, = rpc(url, "get_log_channels", {})["result"]["channels"]
    assert (a3["raw"], a3["label"], a3["sources"], a3["flights"]) == ("gp_analog_3", "analog 3", ["Dynon SkyView"], 1)
    assert (a3["min"], a3["max"]) == (2.0, 6.0)
    offered = {o["channel"] for o in a3["options"]}
    assert "co_ppm" in offered and "rpm" not in offered and "fuel_press_psi" not in offered
    assert not rpc(url, "set_channel_assignment", {"raw": "gp_analog_3", "target": "fuel_press_psi"})["ok"]

    done = rpc(url, "set_channel_assignment", {"raw": "gp_analog_3", "target": "co_ppm"})
    assert done["ok"], done
    assert rpc(url, "scan_workspace", {"analyze": False})["result"]["pending_reanalysis_flight_ids"] == [fid]
    rpc(url, "scan_workspace", {})
    fa = rpc(url, "get_flight", {"flight_id": fid})["result"]["flight_analysis"]
    assert "co_ppm" in fa["available_channels"]
    assert fa["provenance"]["channel_assignments"] == {"gp_analog_3": "co_ppm"}
    series = rpc(url, "get_flight_series", {"flight_id": fid, "channels": ["co_ppm"]})["result"]
    assert {p[1] for p in series["co_ppm"] if p[1] is not None} == {2.0, 3.0, 4.0, 5.0, 6.0}
