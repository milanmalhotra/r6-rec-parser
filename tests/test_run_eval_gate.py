import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from run_eval import gate_failures  # noqa: E402


def test_clean_run_has_no_failures():
    assert gate_failures(unexplained_count=0, found=14, floor=14) == []


def test_coverage_above_floor_passes():
    # The floor is a minimum, not an equality: recovering a lost sample must not
    # fail the run.
    assert gate_failures(unexplained_count=0, found=15, floor=14) == []


def test_unexplained_mismatch_fails():
    reasons = gate_failures(unexplained_count=3, found=14, floor=14)
    assert len(reasons) == 1
    assert "3" in reasons[0] and "unexplained" in reasons[0]


def test_coverage_below_floor_fails():
    reasons = gate_failures(unexplained_count=0, found=13, floor=14)
    assert len(reasons) == 1
    assert "13" in reasons[0] and "14" in reasons[0]


def test_both_conditions_report_both():
    reasons = gate_failures(unexplained_count=2, found=12, floor=14)
    assert len(reasons) == 2
