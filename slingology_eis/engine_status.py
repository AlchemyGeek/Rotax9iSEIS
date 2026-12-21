"""Read-only native SkyView bit 1 evidence (Spec 01 §8.6.2). No mode inference."""
from bisect import bisect_left
from datetime import datetime
import hashlib
import math

from . import loader
from .lane_check import OPPOSITE_DATA_LOST

BUILD = "17.6.0.30385"


def unsupported(reason):
    return dict(supported=False, reason=reason, samples=[], next_cursor=None)


def _number(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _recorded_gps(value):
    # Evidence only. Do not attach a zone, correct clock jumps or use the anchor.
    if not isinstance(value, str) or len(value) != 19:
        return None
    try:
        stamp = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return value if stamp.isoformat(sep=" ") == value else None


def _reason(word, tach, lanes):
    if word is None:
        return "invalid_word"
    if not word:
        return "zero"
    if not tach or tach <= 0:
        return "tach_unavailable"
    if (word >> 20) & 15 != 4:
        return "not_synchronized"
    if word & 0x30:
        return "warning"
    if any(w is None or w & OPPOSITE_DATA_LOST for w in lanes):
        return "lane_uncertain"
    return None


def page(data, name, root, fid, limit, cursor=None, selection=None):
    if loader.dynon_name_info(name)["firmware"] != BUILD or "USER_LOG_DATA" not in name.upper():
        return unsupported("build")
    end = data.find(b"\n")
    header = data if end == -1 else data[:end]
    if not loader.is_dynon_header(header.decode("utf-8-sig", errors="replace")):
        return unsupported("source")
    parsed, base, units, session, _ = loader._dynon_unit(data, name)
    if len(units) > 1 and loader.split_session_name(name)[1] is None:
        return unsupported("ambiguous_session")
    if parsed.status_text is None:
        return unsupported("status_column")
    positions = parsed.rows[session]
    times = parsed.frame["Session Time"].to_numpy()[positions]
    if not len(times) or not all(map(math.isfinite, times)):
        return unsupported("clock")
    cadence, _ = loader.native_sampling(times)
    start = math.floor(min(times))
    _, clock = loader._session_anchors(parsed, base)[session]
    # Version tags are consistency checks, never a substitute for host authorization.
    version = hashlib.sha256(data)
    version.update(repr((str(root), fid, name, session)).encode())

    def token(kind, i):
        h = version.copy()
        h.update(f"{kind}:{i}:{parsed.physical_lines[positions[i]]}".encode())
        return f"{i}.{h.hexdigest()}"

    detail = selection is not None
    offset = 0
    if detail or cursor is not None:
        supplied = selection if detail else cursor
        offset = int(supplied.partition(".")[0])
        if not 0 < offset < len(times) or supplied != token("edge" if detail else "page", offset):
            raise ValueError("stale token")
    stop = min(len(times), offset + (1 if detail else limit))
    # One predecessor is context only. Look both ways for duplicate times at a page cut.
    first = max(0, offset - 1)
    columns = ["TACH (CAN)", *loader.DEVICE_WORDS.values()]
    if detail:
        columns.extend(["GPS Date & Time", "THROTTLE (CAN)", "Manifold Pressure (inHg)", "FLOW (CAN)",
                        *(f"EGT {n} (CAN)" for n in range(1, 5))])
    records = parsed.frame.iloc[positions[first:stop]][parsed.frame.columns.intersection(columns)]
    samples = []
    prev = None
    for i, record in enumerate(records.to_dict("records"), first):
        pos = positions[i]
        t = times[i]
        raw = parsed.status_text[pos]
        word = loader._status_word(raw)
        parse = ("missing" if not raw.strip() else "sentinel" if raw.strip().upper() == "FFFFFFFF"
                 else "malformed" if word is None else "valid")
        tach = _number(record.get("TACH (CAN)"))
        lanes = [loader._status_word(record.get(c)) for c in loader.DEVICE_WORDS.values()]
        reason = "sentinel" if parse == "sentinel" else _reason(word, tach, lanes)
        if (i and times[i-1] >= t) or (i+1 < len(times) and times[i+1] <= t):
            reason = "ambiguous_time"
        state = "unknown" if reason else "set" if word & 2 else "clear"
        row = dict(ordinal=int(parsed.physical_lines[pos]), elapsed_s=float(t-start),
                   raw=raw[:32], truncated=len(raw)>32, word=word, parse=parse,
                   state=state, reason=reason, continuous=False, selection=None)
        if detail:
            ordinal = row["ordinal"]
            row.update(source_record=ordinal - bisect_left(parsed.blank_lines, ordinal),
                       recorded_gps=_recorded_gps(record.get("GPS Date & Time")),
                       session_s=float(t), rpm=tach, throttle=_number(record.get("THROTTLE (CAN)")),
                       map_inhg=_number(record.get("Manifold Pressure (inHg)")),
                       flow_gph=_number(record.get("FLOW (CAN)")), lanes=lanes,
                       egt=[_number(record.get(f"EGT {n} (CAN)")) for n in range(1, 5)])
        if (prev and cadence and not reason and not prev["reason"]
                and row["ordinal"] == prev["ordinal"] + 1
                and abs(t-times[i-1]-cadence) <= 0.010000001
                and not (word ^ prev["word"]) & 5):
            row["continuous"] = True
            if state != prev["state"]:
                row["selection"] = token("edge", i)
        if i >= offset or detail:
            samples.append(row)
        prev = row
    if detail and samples[-1]["selection"] != selection:
        raise ValueError("not a transition")
    return dict(supported=True, hardware_verified=False, build_hint=BUILD, time_source=clock,
                cadence_s=cadence, samples=samples, egt_unit=parsed.can_temp_unit,
                egt_unit_source=parsed.can_temp_unit_source,
                next_cursor=token("page", stop) if not detail and stop < len(times) else None)
