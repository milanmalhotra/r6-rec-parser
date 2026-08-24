import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.recoil_gt import (  # noqa: E402
    LabeledShot, align_shots, labeled_shots, load_ground_truth,
)

GT_PATH = (Path(__file__).resolve().parents[1]
           / "tools" / "research" / "ground_truth" / "recoil"
           / "2026-08-24-oregon-recoil.json")


def test_labeled_shots_picks_only_shot_events():
    gt = load_ground_truth(GT_PATH)
    shots = labeled_shots(gt, "R01")
    assert len(shots) == 14
    assert shots[0].aim == "up-clamp"
    assert shots[0].clock_secs == 1792
    assert shots[2].aim == "level" and shots[2].target == 1


def test_align_matches_nearest_within_tolerance():
    labeled = [LabeledShot(clock_secs=100, aim="up-clamp", target=None,
                           ads=True, spot="P1", block=1),
               LabeledShot(clock_secs=90, aim="down-clamp", target=None,
                           ads=True, spot="P1", block=1)]
    matched, unmatched = align_shots(labeled, [100.6, 90.4])
    assert matched[0].matched_secs == 100.6
    assert matched[1].matched_secs == 90.4
    assert unmatched == []


def test_align_reports_missing_and_extra():
    labeled = [LabeledShot(clock_secs=100, aim="up-clamp", target=None,
                           ads=True, spot="P1", block=1)]
    matched, unmatched = align_shots(labeled, [80.0])
    assert matched[0].matched_secs is None
    assert unmatched == [80.0]


def test_align_does_not_reuse_one_file_shot_twice():
    labeled = [LabeledShot(clock_secs=100, aim="a", target=None, ads=True,
                           spot=None, block=1),
               LabeledShot(clock_secs=101, aim="b", target=None, ads=True,
                           spot=None, block=1)]
    matched, unmatched = align_shots(labeled, [100.5])
    assigned = [m.matched_secs for m in matched if m.matched_secs is not None]
    assert len(assigned) == 1
