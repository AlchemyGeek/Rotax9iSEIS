"""Issue 9. Synthetic status words, no aircraft data."""
import base64
import json
from pathlib import Path

import jsonschema
import pytest

from slingology_eis.lane_check import detect
from slingology_eis.loader import DEVICE_WORDS, dynon_lane_rows
from slingology_eis.limits import load_engine_config
from .test_dynon_loader import NAME, COLS, _csv, _flight, _analysed, _session
from .test_server import _node_host, isolated_packaged_home, registry_server, rpc  # noqa: F401


def recording(flags=None, cadence=1, flight=False):
    lines = _flight() if flight else _session(80, cadence=cadence)
    for i, line in enumerate(lines):
        fields = line.split(",")
        for lane, column in DEVICE_WORDS.items():
            fields[COLS.index(column)] = "00080001" if lane in (flags or {}).get(i, "") else "00000001"
        if not flight or i < 12:
            for col, val in [("TACH (CAN)", "3450"), ("Ground Speed (knots)", "0"),
                             ("Indicated Airspeed (knots)", "0"), ("A VOLTS (CAN)", "13.5")]:
                fields[COLS.index(col)] = val
        lines[i] = ",".join(fields)
    return _csv(lines)


def read(flags=None, cadence=1, takeoff=60):
    return detect(*dynon_lane_rows(recording(flags, cadence), NAME), load_engine_config("912iS"), takeoff)


@pytest.mark.parametrize("flags,order,outcome", [
    ({2:"B", 9:"A"}, "AB", "both"), ({2:"A", 9:"B"}, "BA", "both"),
    ({2:"B", 6:"B"}, "AA", "one"), ({2:"B", 5:"B"}, "A", "one"),
    ({}, "", "none"), ({61:"A"}, "", "none")])
def test_intervals(flags, order, outcome):
    ev = read(flags)
    assert ev["outcome"] == outcome
    assert "".join(x["lane_off"] for x in ev["intervals"]) == order
    for x in ev["intervals"]:
        assert x["reported_by"] != x["lane_off"]
        assert x["rpm_median"] == 3450 and not x["in_runup_band"]
        assert x["start_utc"].endswith("Z")


def test_coverage():
    rows, origin = dynon_lane_rows(recording({2: "B"}), NAME)
    rows.loc[10, "A"] = float("nan")
    partial = detect(rows, origin, load_engine_config("912iS"), 60)
    assert partial["reason"] == "status_unavailable"
    assert [x["lane_off"] for x in partial["intervals"]] == ["A"]
    assert read({2:"B"}, 5)["reason"] == "coarse_sampling"
    assert read({2:"B", 5:"A"}, 5)["outcome"] == "both"
    assert read(takeoff=None)["reason"] == "no_takeoff"
    assert read({1:"A"}, takeoff=None)["outcome"] == "one"
    assert read(takeoff=29)["reason"] == "no_stationary_run"
    x = read({1:"A"}, .25)["intervals"][0]
    assert x["duration_s"] == .25 and x["rows"] == 1
    rows, origin = dynon_lane_rows(recording({3:"B", 5:"A"}), NAME)
    cfg = load_engine_config("912iS")
    assert detect(rows, origin, {}, 60)["reason"] == "no_decoder"
    assert detect(rows.drop(columns=["A","B"]), origin, cfg, 60)["reason"] == "no_status_channels"
    rows.loc[3, "gs"] = 2
    rows.loc[5, ["gs","ias"]] = [float("nan"),20]
    assert detect(rows, origin, cfg, 60)["outcome"] == "none"
    assert detect(rows.drop(index=10).reset_index(drop=True), origin, cfg, 60)["reason"] == "status_unavailable"


@pytest.mark.parametrize("word", [b"FFFFFFFF", b"", b"ERR"])
def test_unknown(word):
    data = recording().replace(b"00000001", word)
    assert detect(*dynon_lane_rows(data, NAME), load_engine_config("912iS"), 60)["reason"] == "status_unavailable"


def test_transport(registry_server):
    def call(op, **params):
        reply = rpc(registry_server, op, params)
        assert reply["ok"], reply
        return reply["result"]

    data = recording({2:"B", 8:"A"}, flight=True)
    fa = _analysed(data)
    assert fa.lane_check_evidence["outcome"] == "both"
    schema = Path("contract/schema/flight_analysis.schema.json")
    jsonschema.validate(fa.to_dict(), json.loads(schema.read_text()))
    call("create_workspace", name="Synthetic", engine_model="912iS")
    fid = call("import_files", files=[dict(filename=NAME, content_base64=base64.b64encode(data).decode())])["results"][0]["flight_id"]
    assert call("get_flight", flight_id=fid)["flight_analysis"]["lane_check_evidence"] == fa.lane_check_evidence
    for key, bad in (("start_s", False), ("end_s", True), ("offset", True), ("offset", 0.5)):
        params = dict(flight_id=fid, start_s=0, end_s=400, offset=0)
        params[key] = bad
        assert rpc(registry_server, "lane_samples", params)["error"]["code"] == "BAD_PARAMS"
    page = call("lane_samples", flight_id=fid, start_s=0, end_s=400)
    assert len(page["samples"]) == 200 and page["total"] > 200
    assert page["samples"][2]["B"] == "00080001"
    assert page["samples"][2]["volts_a"] == 13.5
    assert call("lane_samples", flight_id=fid, start_s=0, end_s=400, offset=200)["samples"][0]["elapsed_s"] > 200


def test_missing_rpm_channel_and_inferred_clock():
    from math import isnan
    from slingology_eis.loader import DYNON_ENGINE_SOURCES

    data = recording({1: "A"})
    for column, _ in DYNON_ENGINE_SOURCES["rpm"]:
        data = data.replace(column.encode(), b"unused " + column.encode())
    rows, origin = dynon_lane_rows(data, NAME)
    assert isnan(rows.rpm.iloc[0])
    cfg = load_engine_config("912iS")
    assert detect(rows, origin, cfg, 60)["reason"] == "no_stationary_run"
    rows, _ = dynon_lane_rows(recording({1: "A"}), NAME)
    assert detect(rows, None, cfg, 60)["intervals"][0]["start_utc"] is None


def test_context_breaks_a_pulse():
    rows, origin = dynon_lane_rows(recording({2: "A", 3: "A", 4: "A"}), NAME)
    cfg = load_engine_config("912iS")
    rows.loc[3, "rpm"] = cfg["phase_detection"]["idle_rpm_min"]
    ev = detect(rows, origin, cfg, 60)
    assert ev["outcome"] == "one"
    assert [x["duration_s"] for x in ev["intervals"]] == [1, 1]


@pytest.mark.parametrize("depart", [True, False])
def test_runup_roll_before_lane_checks(depart):
    # Use the real phase detector, including its five-second RPM smoothing.
    def values(i, _):
        rpm = 1600 if i < 12 else 2500 if i < 35 else 4900 if i < 43 else 2300
        if 48 <= i < 59:
            rpm = 3450
        airborne = depart and i >= 70
        return {
            "TACH (CAN)": 5600 if depart and i >= 65 else rpm,
            "Indicated Airspeed (knots)": 80 if airborne else 12 if 15 <= i < 35 or 60 <= i else 0,
            "Ground Speed (knots)": 0 if i == 68 else "",
            "Pressure Altitude (ft)": 100 + max(0, i - 70) * 10 if airborne else 100,
            "Vertical Speed (ft/min)": 600 if airborne else 0,
            DEVICE_WORDS["B"]: "00080000" if i in (49, 68) else "00000000",
            DEVICE_WORDS["A"]: "00080000" if i == 55 else "00000000",
        }

    fa = _analysed(_csv(_session(100, values=values)))
    phases = [s["phase"] for s in fa.phases]
    first = phases.index("TAKEOFF_ROLL")
    assert phases[first+1] == "TAXI"
    assert ("CLIMB" in phases) == depart
    assert fa.lane_check_evidence["outcome"] == "both"
    # A stationary-looking sample during the real roll is excluded from
    # its start, even before CLIMB. A ground recording retains that sample.
    assert len(fa.lane_check_evidence["intervals"]) == (2 if depart else 3)
    clear = _analysed(_csv(_session(100, values=values)).replace(b"00080000", b"00000000"))
    if depart:
        assert clear.lane_check_evidence["outcome"] == "none"
    else:
        assert clear.lane_check_evidence["reason"] == "no_takeoff"
