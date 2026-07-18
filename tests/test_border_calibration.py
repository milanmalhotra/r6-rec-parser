import json
import sys
from pathlib import Path

import pytest

numpy = pytest.importorskip("numpy")
PIL = pytest.importorskip("PIL")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # noqa: E402

BORDER_DIR = (
    Path(__file__).resolve().parents[1]
    / "tools" / "research" / "ground_truth" / "border"
)


def test_border_points_data_has_expected_shape():
    with open(BORDER_DIR / "points.json", encoding="utf-8") as f:
        data = json.load(f)
    assert data["map"] == "Border (Y10)"
    assert len(data["kills"]) == 5
    assert len(data["deaths"]) == 19
    assert len(data["reinforcements"]) == 71
    # spot check one full record shape on each list
    assert set(data["deaths"][0]) == {"round", "user", "x", "y", "z"}
    assert set(data["reinforcements"][0]) == {"round", "user", "order", "t", "x", "y", "z"}


def test_border_blueprint_image_present():
    from PIL import Image

    im = Image.open(BORDER_DIR / "r6-maps-border-blueprint-1.jpg")
    assert im.size[0] > 0 and im.size[1] > 0


from tools.research.ground_truth.border_calibration import CalibrationResult, solve  # noqa: E402


@pytest.fixture(scope="module")
def solved():
    from tools.research.ground_truth.border_calibration import solve

    return solve()


def test_solve_reproduces_known_border_calibration(solved):
    result = solved
    assert isinstance(result, CalibrationResult)
    assert result.rotation_deg == 90
    assert result.mirror is False
    assert abs(result.scale - 10.0) < 1e-9
    assert abs(result.offset_x - (-50.695026397705078)) < 0.01
    assert abs(result.offset_y - (-447.98414993286133)) < 0.01
    assert abs(result.wall_score - 0.6041666666666666) < 0.001
    assert abs(result.inside_score - 0.9166666666666666) < 0.001


from tools.research.ground_truth.border_calibration import (  # noqa: E402
    load_calibration,
    pixel_to_world,
    world_to_pixel,
)


def test_load_calibration_matches_solve_output(solved):
    loaded = load_calibration()
    assert loaded.rotation_deg == solved.rotation_deg
    assert loaded.mirror == solved.mirror
    assert abs(loaded.scale - solved.scale) < 1e-9
    assert abs(loaded.offset_x - solved.offset_x) < 0.01
    assert abs(loaded.offset_y - solved.offset_y) < 0.01


def test_calibration_json_documents_fit_confidence():
    import json

    from tools.research.ground_truth.border_calibration import DEFAULT_CALIBRATION

    with open(DEFAULT_CALIBRATION, encoding="utf-8") as f:
        raw = json.load(f)
    assert raw["confidence"] == "low"
    assert len(raw["confidence_note"]) > 0


def test_pixel_world_round_trip():
    calib = load_calibration()
    for x, y in [(98.24, -81.53), (103.24, -73.51), (86.95, -83.81)]:
        px, py = world_to_pixel(x, y, calib)
        rx, ry = pixel_to_world(px, py, calib)
        assert abs(rx - x) < 1e-6
        assert abs(ry - y) < 1e-6
