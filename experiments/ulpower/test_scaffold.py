"""Offline design fixtures. Never register these as production profiles."""
import json
from pathlib import Path

import pytest

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
MODELS = json.loads((HERE / "profiles.json").read_text())
SENSORS = json.loads((HERE / "sensors.json").read_text())
FIXTURES = json.loads((HERE / "fixtures.json").read_text())


def test_models_are_inert():
    assert len(MODELS) == len({p["model"] for p in MODELS}) == 16
    for p in MODELS:
        assert p["production_enabled"] is False
        assert p["qualification"] == "unqualified"
        assert p["limits"] is None and p["source_adapter"] is None
        assert not any(p["capabilities"].values())
        assert not (ROOT / "engines" / (p["model"] + ".json")).exists()


def test_no_guessed_sensor_bindings():
    assert len(SENSORS) == len({s["id"] for s in SENSORS})
    assert all(s["source_binding"] is None for s in SENSORS)
    for kind in ("egt", "cht"):
        assert {s["cylinder"] for s in SENSORS if s["id"].startswith(kind)} == set(range(1, 7))


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda f: f["model"])
def test_synthetic_cylinder_coverage(fixture):
    profile = next(p for p in MODELS if p["model"] == fixture["model"])
    assert fixture["synthetic"] is True
    for row in fixture["samples"]:
        for kind in ("egt", "cht"):
            assert {k for k in row if k.startswith(kind)} == {
                f"{kind}{n}_f" for n in range(1, profile["cylinders"] + 1)
            }
    if profile["cylinders"] == 6:
        assert fixture["samples"][1]["egt6_f"] is None


def test_production_engine_discovery_and_admission_reject_scaffold():
    from slingology_eis.host import op_list_engines
    from slingology_eis.limits import load_engine_config
    from slingology_eis.workspace import check_engine_model

    assert {p["id"] for p in op_list_engines({}, {})} == {"912iS", "915iS", "916iS"}
    for p in MODELS:
        with pytest.raises(ValueError, match="no engine profile"):
            check_engine_model(p["model"])
        with pytest.raises(FileNotFoundError):
            load_engine_config(p["model"])
