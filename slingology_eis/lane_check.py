"""Spec 01 §8.6.1. Retrospective evidence only. No CAS events or pass/fail."""
from __future__ import annotations

import pandas as pd

from .loader import native_sampling

OPPOSITE_DATA_LOST = 1 << 19


def detect(rows, origin, profile, takeoff):
    times = rows.elapsed_s
    cadence, _ = native_sampling(times)
    intervals = []
    result = dict(source="skyview_device_status", recording_interval_s=cadence, intervals=intervals)

    def unable(reason):
        return dict(result, outcome="unable_to_assess", reason=reason)

    if profile.get("ecu_status") != "rotax_is":
        return unable("no_decoder")
    if not {"A", "B"} & set(rows):
        return unable("no_status_channels")
    limits = profile["phase_detection"]
    stationary = (rows.gs < 2).where(rows.gs.notna(), rows.ias < 20)
    eligible = stationary & (rows.rpm > limits["idle_rpm_min"])
    if takeoff is not None:
        eligible &= times < takeoff
    if not eligible.any():
        return unable("no_stationary_run")
    step = cadence or 0.0
    # Never bridge missing samples, invalid words or changes of context.
    gap = times.diff().gt(max(step * 1.5, step + 0.05))
    incomplete = bool((gap & (eligible | eligible.shift(fill_value=False))).any())
    for reporter, off in (("B", "A"), ("A", "B")):
        if reporter not in rows:
            incomplete = True
            continue
        words = rows[reporter]
        valid = eligible & words.notna()
        incomplete |= bool((eligible & ~valid).any())
        flagged = valid & ((words.fillna(0).astype("int64") & OPPOSITE_DATA_LOST) != 0)
        segment = (gap | ~valid).cumsum()
        indices = rows.index[flagged]
        if not len(indices):
            continue
        # Test the gap from the end of the last sample's nominal coverage.
        # Clear samples may split short pulses; count only flagged rows.
        stamps = times.loc[indices]
        starts = segment.loc[indices].diff().ne(0) | ((indices.to_series().diff() > 1) &
                                                       ((stamps.diff() - step).round(6) >= 3))
        for _, run in rows.loc[indices].groupby(starts.cumsum()):
            start, last = float(run.elapsed_s.iloc[0]), float(run.elapsed_s.iloc[-1])
            rpm = float(run.rpm.median())
            end = last + step
            if run.index[-1] + 1 < len(times):
                end = min(end, float(times.iloc[run.index[-1] + 1]))
            if takeoff is not None:
                end = min(end, takeoff)
            intervals.append(dict(lane_off=off, reported_by=reporter,
                                  start_utc=(origin + pd.Timedelta(seconds=start)).isoformat() + "Z" if origin is not None else None,
                                  elapsed_s=start, duration_s=round(end - start, 6), rows=len(run),
                                  rpm_median=rpm, in_runup_band=limits["runup_rpm_min"] <= rpm <= limits["runup_rpm_max"]))
    intervals.sort(key=lambda r: r["elapsed_s"])
    if len({r["lane_off"] for r in intervals}) == 2:
        return dict(result, outcome="both")
    if cadence is None or cadence > 1:
        return unable("coarse_sampling")
    if incomplete:
        return unable("status_unavailable")
    if intervals:
        return dict(result, outcome="one")
    if takeoff is None:
        return unable("no_takeoff")
    coverage = (times.shift(-1) - times).fillna(step).clip(upper=step)
    if coverage[eligible].sum() < 30 - 1e-6:
        return unable("no_stationary_run")
    return dict(result, outcome="none")
