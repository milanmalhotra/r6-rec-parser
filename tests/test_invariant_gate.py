import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from invariant_gate import gate_failures  # noqa: E402


def test_clean_run_has_no_failures():
    assert gate_failures(metrics={"killsAccounted": 91.8},
                         floors={"killsAccounted": 91.8},
                         violations={}, known={},
                         pinned_count=21, pinned_floor=21) == []


def test_metric_above_floor_passes():
    # Floors are a minimum, not an equality: improvement must not fail.
    assert gate_failures(metrics={"killsAccounted": 95.3},
                         floors={"killsAccounted": 91.8},
                         violations={}, known={},
                         pinned_count=21, pinned_floor=21) == []


def test_metric_below_floor_fails():
    reasons = gate_failures(metrics={"killsAccounted": 70.0},
                            floors={"killsAccounted": 91.8},
                            violations={}, known={},
                            pinned_count=21, pinned_floor=21)
    assert len(reasons) == 1
    assert "killsAccounted" in reasons[0]
    assert "70.0" in reasons[0] and "91.8" in reasons[0]


def test_unexpected_violation_fails():
    reasons = gate_failures(metrics={}, floors={},
                            violations={"team.winner-count": 3}, known={},
                            pinned_count=21, pinned_floor=21)
    assert len(reasons) == 1
    assert "team.winner-count" in reasons[0] and "3" in reasons[0]


def test_known_violation_at_its_recorded_count_passes():
    assert gate_failures(metrics={}, floors={},
                         violations={"shot.kill-without-killfeed": 12},
                         known={"shot.kill-without-killfeed": 12},
                         pinned_count=21, pinned_floor=21) == []


def test_known_violation_growing_fails():
    reasons = gate_failures(metrics={}, floors={},
                            violations={"shot.kill-without-killfeed": 15},
                            known={"shot.kill-without-killfeed": 12},
                            pinned_count=21, pinned_floor=21)
    assert len(reasons) == 1
    assert "15" in reasons[0] and "12" in reasons[0]


def test_known_violation_shrinking_also_fails():
    # A drop means a defect was fixed and the recorded count is stale. That
    # is good news, but it must be an explicit commit, not a silent pass.
    reasons = gate_failures(metrics={}, floors={},
                            violations={"shot.kill-without-killfeed": 4},
                            known={"shot.kill-without-killfeed": 12},
                            pinned_count=21, pinned_floor=21)
    assert len(reasons) == 1
    assert "stale" in reasons[0].lower()


def test_known_violation_disappearing_entirely_fails():
    reasons = gate_failures(metrics={}, floors={}, violations={},
                            known={"shot.kill-without-killfeed": 12},
                            pinned_count=21, pinned_floor=21)
    assert len(reasons) == 1


def test_missing_floor_for_a_reported_metric_fails():
    # A metric with no floor is an ungated metric, the exact decay this
    # guards against.
    reasons = gate_failures(metrics={"killsAccounted": 91.8}, floors={},
                            violations={}, known={},
                            pinned_count=21, pinned_floor=21)
    assert len(reasons) == 1
    assert "no floor" in reasons[0].lower()


def test_floor_without_a_reported_metric_fails():
    # The mirror of the missing-floor check: a floor whose metric stopped
    # being reported would otherwise pass silently forever.
    reasons = gate_failures(metrics={}, floors={"killsAccounted": 91.8},
                            violations={}, known={},
                            pinned_count=21, pinned_floor=21)
    assert len(reasons) == 1
    assert "killsAccounted" in reasons[0]


def test_pinned_corpus_above_its_floor_passes():
    # The count floor is a minimum too: pinning more matches must not fail.
    assert gate_failures(metrics={}, floors={}, violations={}, known={},
                         pinned_count=25, pinned_floor=21) == []


def test_pinned_corpus_below_its_floor_fails():
    # Deleting a pinned match can RAISE the metric aggregate, so a shrunken
    # corpus must fail on its own count, not on the metrics.
    reasons = gate_failures(metrics={}, floors={}, violations={}, known={},
                            pinned_count=20, pinned_floor=21)
    assert len(reasons) == 1
    assert "pinned" in reasons[0].lower()
    assert "20" in reasons[0] and "21" in reasons[0]


def test_all_problems_are_reported_together():
    reasons = gate_failures(metrics={"killsAccounted": 70.0},
                            floors={"killsAccounted": 91.8},
                            violations={"team.count": 1}, known={},
                            pinned_count=20, pinned_floor=21)
    assert len(reasons) == 3
