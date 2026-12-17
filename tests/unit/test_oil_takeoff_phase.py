"""oil_temp_takeoff_min must cover the takeoff roll itself.

The engine profiles listed the phase as "TAKEOFF", which is not a phase the
detector produces (it emits TAKEOFF_ROLL), so cold oil during the roll was
never checked. Synthetic frames only."""
import numpy as np
import pandas as pd
import pytest

from slingology_eis.limits import check_exceedances, load_engine_config
from slingology_eis.phases import Phase


@pytest.mark.parametrize("engine", ["912iS", "915iS", "916iS"])
def test_takeoff_limit_names_only_real_phases(engine):
    cfg = load_engine_config(engine)
    names = {p.value for p in Phase}
    for lim in cfg["limits"]:
        for ph in lim.get("phases") or []:
            assert ph in names, (lim["id"], ph)


@pytest.mark.parametrize("engine", ["912iS", "915iS", "916iS"])
def test_cold_oil_during_takeoff_roll_is_an_exceedance(engine):
    cfg = load_engine_config(engine)
    n = 120
    df = pd.DataFrame({
        "elapsed_s": np.arange(n, dtype=float),
        "phase": ["WARMUP"] * 60 + ["TAKEOFF_ROLL"] * 20 + ["CLIMB"] * 40,
        "oil_temp_f": [100.0] * 80 + [150.0] * 40,   # cold through the roll, warm in the climb
        "rpm": [2000.0] * 60 + [5500.0] * 60,
    })
    df["datetime"] = pd.Timestamp("2026-01-01") + pd.to_timedelta(df["elapsed_s"], unit="s")
    ev = [e for e in check_exceedances(df, cfg) if getattr(e, "limit_id", None) == "oil_temp_takeoff_min"
          or getattr(getattr(e, "limit", None), "id", None) == "oil_temp_takeoff_min"]
    assert ev, "cold oil during TAKEOFF_ROLL raised no oil_temp_takeoff_min event"
