import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from invariants import ALL_CHECKS, check_positions_pitch  # noqa: E402


def _round(players):
    return {"positions": {"players": players}}


def _planted_round(players):
    return {"positions": {"players": players},
            "matchFeedback": [{"type": {"name": "DefuserPlantComplete", "id": 3}, "timeInSeconds": 44.0}]}


def _player(pitch, username="alice"):
    return {"username": username, "pitch": pitch}


def test_check_is_registered():
    assert check_positions_pitch in ALL_CHECKS


def test_clean_pitch_passes():
    assert check_positions_pitch(_round([_player([[180.0, -75.0], [179.5, 0.0], [179.0, 75.0]])])) == []


def test_missing_key_passes():
    assert check_positions_pitch({}) == []


def test_missing_pitch_key_passes():
    assert check_positions_pitch(_round([{"username": "alice"}])) == []


def test_bad_entry_shape_is_flagged():
    names = [n for n, _ in check_positions_pitch(_round([_player([[180.0]])]))]
    assert names == ["pitch.bad-shape"]


def test_value_beyond_the_engine_clamp_is_flagged():
    names = [n for n, _ in check_positions_pitch(_round([_player([[180.0, 90.0]])]))]
    assert names == ["pitch.out-of-clamp"]


def test_the_measured_clamp_overshoot_passes():
    # the field reads 75.0001 at the clamp; that is the engine, not a defect
    assert check_positions_pitch(_round([_player([[180.0, 75.0001], [179.0, -75.0001]])])) == []


def test_non_numeric_pitch_is_flagged():
    names = [n for n, _ in check_positions_pitch(_round([_player([[180.0, "up"]])]))]
    assert names == ["pitch.bad-value"]


def test_bool_pitch_is_flagged():
    names = [n for n, _ in check_positions_pitch(_round([_player([[180.0, True]])]))]
    assert names == ["pitch.bad-value"]


def test_unsorted_timestamps_are_flagged():
    names = [n for n, _ in check_positions_pitch(_round([_player([[179.0, 0.0], [180.0, 0.0]])]))]
    assert names == ["pitch.unsorted"]


def test_plant_clock_restart_inside_the_bomb_timer_passes():
    assert check_positions_pitch(_planted_round([_player([[10.0, 0.0], [44.0, 0.0]])])) == []


def test_plant_clock_restart_beyond_the_bomb_timer_is_flagged():
    names = [n for n, _ in check_positions_pitch(_planted_round([_player([[10.0, 0.0], [90.0, 0.0]])]))]
    assert names == ["pitch.unsorted"]


def test_restart_without_a_plant_is_flagged():
    names = [n for n, _ in check_positions_pitch(_round([_player([[10.0, 0.0], [44.0, 0.0]])]))]
    assert names == ["pitch.unsorted"]
