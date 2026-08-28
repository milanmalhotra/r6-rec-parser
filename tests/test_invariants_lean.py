import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from invariants import ALL_CHECKS, check_positions_lean  # noqa: E402


def _round(players):
    return {"positions": {"players": players}}


def _planted_round(players):
    return {"positions": {"players": players},
            "matchFeedback": [{"type": {"name": "DefuserPlantComplete", "id": 3}, "timeInSeconds": 44.0}]}


def _player(lean, username="alice"):
    return {"username": username, "lean": lean}


def test_check_is_registered():
    assert check_positions_lean in ALL_CHECKS


def test_clean_lean_passes():
    assert check_positions_lean(_round([_player([[180.0, -1], [179.5, 0], [179.0, 1]])])) == []


def test_missing_key_passes():
    assert check_positions_lean({}) == []


def test_missing_lean_key_passes():
    assert check_positions_lean(_round([{"username": "alice"}])) == []


def test_bad_entry_shape_is_flagged():
    names = [n for n, _ in check_positions_lean(_round([_player([[180.0]])]))]
    assert names == ["lean.bad-shape"]


def test_side_outside_the_three_values_is_flagged():
    names = [n for n, _ in check_positions_lean(_round([_player([[180.0, 2]])]))]
    assert names == ["lean.bad-side"]


def test_bool_side_is_flagged():
    # the retired leanLeft shape must not pass as a side
    names = [n for n, _ in check_positions_lean(_round([_player([[180.0, True]])]))]
    assert names == ["lean.bad-side"]


def test_unsorted_entries_are_flagged():
    names = [n for n, _ in check_positions_lean(
        _round([_player([[179.0, 0], [180.0, -1]])]))]
    assert names == ["lean.unsorted"]


def test_clock_restart_at_a_plant_is_allowed():
    # trace/yaw restart at 45 s on a plant; lean shares their time axis
    assert check_positions_lean(_planted_round(
        [_player([[7.0, 0], [44.9, 0], [44.8, 1]])])) == []


def test_upward_step_without_a_plant_is_still_flagged():
    names = [n for n, _ in check_positions_lean(
        _round([_player([[7.0, 0], [44.9, 0]])]))]
    assert names == ["lean.unsorted"]


def test_upward_step_past_the_bomb_timer_is_flagged_even_with_a_plant():
    names = [n for n, _ in check_positions_lean(
        _planted_round([_player([[7.0, 0], [120.0, 0]])]))]
    assert names == ["lean.unsorted"]
