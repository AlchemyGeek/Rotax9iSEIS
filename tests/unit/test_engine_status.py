"""Spec 01 §8.6.2. Synthetic observations only."""
import base64
import pytest

from slingology_eis.engine_status import page
from slingology_eis.loader import DEVICE_WORDS
from .test_dynon_loader import COLS, NAME, _csv, _session
from .test_lane_check import recording
from .test_server import _node_host, isolated_packaged_home, registry_server, rpc  # noqa: F401

SET, CLEAR = "90400007", "90400005"


def example(words, cadence=1):
    return _session(len(words), cadence=cadence, values=lambda i, t: {
        "ENGINE STATUS (CAN)": words[i], "TACH (CAN)": 2500,
        **{column: "00000001" for column in DEVICE_WORDS.values()},
    })


def field(line, key, value):
    cells = line.split(",")
    cells[COLS.index(key)] = value
    return ",".join(cells)


def collect(lines, limit=200):
    cursor = None
    result = []
    while True:
        p = page(_csv(lines), NAME, "workspace", "flight", limit, cursor)
        result.extend(p["samples"])
        cursor = p["next_cursor"]
        if not cursor:
            return result


@pytest.mark.parametrize("cadence", [.25, 1, 2, 5])
def test_pages(cadence):
    lines = example([SET, CLEAR, CLEAR, SET, "00400007", SET], cadence)
    rows = collect(lines)
    assert collect(lines, 1) == collect(lines, 2) == rows
    assert [i for i, row in enumerate(rows) if row["selection"]] == [1, 3]
    assert rows[4]["word"] == 0x00400007 and rows[4]["raw"] == "00400007"
    args = (_csv(lines), NAME, "workspace", "flight")
    edge = rows[1]["selection"]
    detail = page(*args, 1, selection=edge)["samples"]
    assert [r["raw"] for r in detail] == [SET, CLEAR]
    assert detail[1]["elapsed_s"] - detail[0]["elapsed_s"] == pytest.approx(cadence)
    for wrong in [("other", "flight"), ("workspace", "other")]:
        with pytest.raises(ValueError):
            page(*args[:2], *wrong, 2, selection=edge)
    with pytest.raises(ValueError):
        page(*args, 2, cursor=edge)


@pytest.mark.parametrize("bad", ["", "NA", "not_hex!", "FFFFFFFF", "00000000", "00100005",
                                 "00200005", "00300005", "00400015", "00400025", "0x400005", "0400005", "00500005", "0"*60])
def test_invalid(bad):
    rows = collect(example([SET, bad, CLEAR]), 1)
    assert rows[1]["raw"] == bad[:32]
    if bad == "FFFFFFFF":
        assert rows[1]["reason"] == rows[1]["parse"] == "sentinel"
    assert rows[1]["state"] == "unknown" and not rows[2]["continuous"]
    assert not any(r["selection"] for r in rows)


def test_context():
    for key, value in [(DEVICE_WORDS["A"], "00080000"), (DEVICE_WORDS["B"], ""),
                       ("TACH (CAN)", "0"), ("TACH (CAN)", "")]:
        lines = example([SET, CLEAR, SET])
        lines[1] = field(lines[1], key, value)
        rows = collect(lines)
        assert rows[1]["state"] == "unknown"
        assert not any(r["selection"] for r in rows)
    assert not collect(example([SET, "90400001", "90400001"]))[1]["continuous"]


@pytest.mark.parametrize("time", ["3.06", "2.96"])
def test_breaks(time):
    lines = example([SET]*4 + [CLEAR]*4)
    for broken in ["short,row", "", field(lines[3], "Session Time", "ERR"),
                   field(lines[3], "Session Time", "123456")]:
        rows = collect(lines[:4]+[broken]+lines[4:], 2)
        assert rows[4]["raw"] == CLEAR and rows[3]["raw"] == SET
        assert rows[4]["ordinal"] == 6 and not rows[4]["continuous"]
    assert not collect(lines[:3]+lines[4:])[3]["continuous"]
    lines[4] = field(lines[4], "Session Time", time)
    rows = collect(lines, 2)
    assert rows[3]["state"] == rows[4]["state"] == "unknown"
    assert not any(r["selection"] for r in rows)


def test_eligibility():
    data = _csv(example([SET]*10), example([CLEAR]*10))
    assert not page(data, NAME, "", "", 1)["supported"]
    assert page(data, NAME+"#s02", "", "", 1)["samples"][0]["state"] == "clear"
    assert not page(data, NAME.replace("17.6","17.5"), "", "", 1)["supported"]
    assert not page(data.replace(b"ENGINE STATUS", b"UNUSED STATUS"), NAME+"#s02", "", "", 1)["supported"]


def test_transport(registry_server):
    def call(op, **params):
        response = rpc(registry_server, op, params)
        assert response["ok"], response
        return response["result"]

    assert call("get_capabilities")["features"]["engine_status_bit"]
    call("create_workspace", name="Synthetic", engine_model="912iS")
    lines = recording(flight=True).decode().splitlines()
    for i, word in enumerate((SET, CLEAR, SET), 1):
        lines[i] = field(lines[i], "ENGINE STATUS (CAN)", word)
    data = ("\n".join(lines)+"\n").encode()
    fid = call("import_files", files=[dict(filename=NAME, content_base64=base64.b64encode(data).decode())])["results"][0]["flight_id"]
    params = dict(flight_id=fid, limit=1)
    op = "engine_status_samples"
    first = call(op, **params)
    assert call(op, **params, cursor=None) == first
    assert "recorded_gps" not in first["samples"][0] and "source_record" not in first["samples"][0]
    assert first["hardware_verified"] is False and not first["samples"][0]["selection"]
    second = call(op, **params, cursor=first["next_cursor"])
    token = second["samples"][0]["selection"]
    assert token
    detail = call(op, **params, selection=token)
    assert [s["raw"] for s in detail["samples"]] == [SET, CLEAR]
    assert [s["source_record"] for s in detail["samples"]] == [1, 2]
    assert [s["recorded_gps"] for s in detail["samples"]] == [
        line.split(",")[COLS.index("GPS Date & Time")] for line in lines[1:3]]
    assert detail["samples"][1]["rpm"] == 3450 and detail["next_cursor"] is None
    for bad in ({"limit": True}, {"limit": 1001}, {"cursor": "abc"}, {"cursor": ""}, {"selection": None}, {"limit": 0}, {"selection": token, "cursor": token}):
        assert rpc(registry_server, op, {**params, **bad})["error"]["code"] == "BAD_PARAMS"
    assert rpc(registry_server, op, {**params, "cursor": token})["error"]["code"] == "NOT_FOUND"


def test_host_eligibility(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from slingology_eis import host

    fa = SimpleNamespace(lane_check_evidence=None, provenance={})
    monkeypatch.setattr(host.ws, "list_flight_ids", lambda root: ["f"])
    monkeypatch.setattr(host.ws, "load_flight_analysis", lambda root, fid: fa)

    def reason():
        return asyncio.run(host.op_engine_status_samples({"flight_id": "f"}, {"workspace_dir": "."}))["reason"]

    assert reason() == "source"
    fa.lane_check_evidence = {"available": True}
    for profile in ("915iS", "912iS"):
        fa.provenance["engine_profile"] = {"id": profile, "hash": "mismatch"}
        assert reason() == "profile"


def test_positional_page_and_cached_parse(monkeypatch):
    from slingology_eis import loader

    data = _csv(example([SET, CLEAR] * 501, .25))
    parsed = loader._dynon_parse(data)
    monkeypatch.setattr(parsed.frame, "index", range(10, 10 + len(parsed.frame)))
    monkeypatch.setattr(loader, "_parse_dynon_bytes", lambda _: pytest.fail("unexpected reparse"))
    first = page(data, NAME, "", "", 1000)
    second = page(data, NAME, "", "", 1000, first["next_cursor"])
    assert len(first["samples"]) == 1000 and len(second["samples"]) == 2
    assert second["samples"][0]["selection"]


@pytest.mark.parametrize("gps", ["2025-01-01 12:00:03", "2025-01-01 11:59:46", "", "2025-02-31 00:00:00"])
def test_endpoint_provenance(gps):
    # Independent CSV and physical counters across sessions and rejected records.
    lines = example([SET, SET, CLEAR, CLEAR, CLEAR])
    lines[1] = field(lines[1], "GPS Date & Time", "2025-01-01 12:00:03")
    lines[2] = field(lines[2], "GPS Date & Time", gps)
    data = _csv(example([SET] * 5), lines, between=["", "short,row", "  ",
                field(lines[0], "Session Time", "ERR")])
    args = data, NAME+"#s02", "workspace", "flight"
    first = page(*args, 2)
    edge = page(*args, 2, first["next_cursor"])["samples"][0]
    assert edge["selection"] and edge["elapsed_s"] == pytest.approx(2.06)
    pair = page(*args, 2, selection=edge["selection"])["samples"]
    assert [q["ordinal"] for q in pair] == [11, 12]
    assert [q["source_record"] for q in pair] == [9, 10]
    assert [q["recorded_gps"] for q in pair] == [
        "2025-01-01 12:00:03", gps if gps.startswith("2025-01-01") else None]


def test_alternate_composite_word_edges_remain_raw():
    words = ["90400001", "90400003", "90400003", "90400001", SET, CLEAR]
    lines = example(words)
    rows = collect(lines, 1)
    assert [i for i, q in enumerate(rows) if q["selection"]] == [1, 3, 5]
    assert not rows[4]["continuous"]  # bit 2 also changed
    for i in [1, 3, 5]:
        pair = page(_csv(lines), NAME, "workspace", "flight", 1, selection=rows[i]["selection"])["samples"]
        assert [q["raw"] for q in pair] == words[i-1:i+1]
        assert [q["state"] for q in pair] == (["clear", "set"] if i == 1 else ["set", "clear"])


@pytest.mark.parametrize("lag", [0, 1])
def test_lane_loss_timing_and_unpaired_tach_loss(lag):
    lines = example([SET, CLEAR, CLEAR, CLEAR, CLEAR])
    lines[1+lag] = field(lines[1+lag], DEVICE_WORDS["A"], "00080000")
    rows = collect(lines, 1)
    assert bool(rows[1]["selection"]) == bool(lag)
    assert rows[1+lag]["reason"] == "lane_uncertain"
    assert not rows[2+lag]["continuous"]
    lines = example([SET, CLEAR, CLEAR, CLEAR, CLEAR])
    lines[-1] = field(lines[-1], "TACH (CAN)", "")
    rows = collect(lines)
    assert [i for i, q in enumerate(rows) if q["selection"]] == [1]
    assert rows[-1]["state"] == "unknown" and not rows[-1]["continuous"]
