"""Small follow-ups from the Stage A review (issue #3). Synthetic logs only."""
from __future__ import annotations

import pytest

from slingology_eis import loader as L
from slingology_eis.log_sources import is_log_name, unsupported_log_reason
from slingology_eis.research.questions import _fixed_caveats

from .test_dynon_loader import NAME, _csv, _flight
from .test_server import _flying_log_bytes


# ── Side-file names reject SkyView side files, not a Garmin log so named ─────

def test_a_garmin_log_named_like_a_side_file_still_loads():
    name = "log_20260101_120000_ALERT_DATA.csv"
    df, info = L.load_log_bytes(_flying_log_bytes(), name)
    assert info.source_format == "g3x_direct" and len(df)


@pytest.mark.parametrize("tag", ["ALERT_DATA", "BLACK_BOX_LOG_DATA"])
def test_skyview_bytes_under_a_side_file_name_are_still_rejected(tag):
    with pytest.raises(ValueError, match="unsupported"):
        L.load_log_bytes(_csv(_flight()), NAME.replace("USER_LOG_DATA", tag))


def test_alert_files_are_rejected_by_their_session_clock_column():
    # Real ALERT_DATA headers don't pass is_dynon_header, but start with the session clock.
    head = "Session Time,GPS Fix Quality,Number of Satellites,Alert Message"
    assert unsupported_log_reason(NAME.replace("USER_LOG_DATA", "ALERT_DATA"), head)
    assert unsupported_log_reason(NAME.replace("USER_LOG_DATA", "ALERT_DATA"), '"Session Time",x')
    assert unsupported_log_reason("ALERT_DATA.csv", "#airframe_info, log_version=\"1.00\"") is None


def test_folder_discovery_keeps_the_name_rule():
    assert not is_log_name(NAME.replace("USER_LOG_DATA", "BLACK_BOX_LOG_DATA"))
    assert unsupported_log_reason("x-ALERT_DATA.csv")


# ── The research caveat for a G3X and AXIS mix reads as it always did ────────

GARMIN_PAIR = ("The set mixes G3X and AXIS slices. The G3X records some channels damped (manifold pressure "
               "ripple is smaller on G3X than on AXIS for the same oscillation), so results are given per "
               "source and a damped channel is not pooled across sources without saying so.")


def _slices(*sources):
    return [{"context": {"source": s}, "quality": {}} for s in sources]


def _source_caveats(*sources):
    return [c for c in _fixed_caveats("summary", _slices(*sources), [], {}) if "source" in c.lower()]


def test_a_g3x_and_axis_mix_keeps_its_specific_caveat_word_for_word():
    assert _source_caveats("G3X", "AXIS") == [GARMIN_PAIR]


def test_a_mix_with_skyview_gets_the_general_caveat_too():
    caveats = _source_caveats("G3X", "AXIS", "Dynon")
    assert caveats[0] == GARMIN_PAIR and caveats[1].startswith("Sources in this set include AXIS, Dynon, G3X.")
    assert _source_caveats("G3X", "Dynon") == [
        "Sources in this set include Dynon, G3X. Differences in recording and channel damping can affect "
        "comparisons across sources."]
    assert _source_caveats("G3X") == []
