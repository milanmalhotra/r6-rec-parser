import json
import sys
from pathlib import Path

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


def test_solve_reproduces_known_border_calibration():
    result = solve()
    assert isinstance(result, CalibrationResult)
    assert result.rotation_deg == 90
    assert result.mirror is False
    assert abs(result.scale - 10.0) < 1e-9
    assert abs(result.offset_x - (-50.695026397705078)) < 0.01
    assert abs(result.offset_y - (-447.98414993286133)) < 0.01
    assert abs(result.wall_score - 0.6041666666666666) < 0.001
    assert abs(result.inside_score - 0.9166666666666666) < 0.001
