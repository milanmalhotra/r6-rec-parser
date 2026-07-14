import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.correlate_counts import gt_quantities, rank_correlations  # noqa: E402


def test_perfect_correlation_ranks_first():
    sig_counts = {"aa": [1, 2, 3, 4], "bb": [4, 1, 1, 9]}
    gt_counts = {"shots": [10, 20, 30, 40]}
    ranked = rank_correlations(sig_counts, gt_counts)
    assert ranked[0][0] == "aa" and ranked[0][1] == "shots"
    assert ranked[0][2] > 0.999


def test_constant_series_skipped_not_crashing():
    ranked = rank_correlations({"aa": [2, 2, 2]}, {"hits": [1, 2, 3]})
    assert ranked == []


def test_below_min_r_excluded():
    ranked = rank_correlations({"aa": [1, 9, 2, 8]}, {"hits": [5, 5, 6, 4]}, min_r=0.99)
    assert ranked == []


def test_gt_quantities_counts_arrays_and_kills():
    ref = {"hits": [{}, {}], "shots": [{}] * 5, "loadouts": [{}] * 9,
           "equipmentSwitches": [{}],
           "shotDamages": [{"isKill": True}, {"isKill": False}, {"isKill": True}]}
    q = gt_quantities(ref)
    assert q == {"hits": 2, "shots": 5, "kills": 2, "equipmentSwitches": 1, "loadouts": 9}
