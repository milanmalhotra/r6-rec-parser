import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from invariants import ALL_CHECKS, check_positions_lean  # noqa: E402


def _round(players):
    return {"positions": {"players": players}}


def _player(lean_left, username="alice"):
    return {"username": username, "leanLeft": lean_left}


def test_check_is_registered():
    assert check_positions_lean in ALL_CHECKS


def test_clean_lean_passes():
    assert check_positions_lean(_round([_player([[180.0, True], [179.5, False]])])) == []


def test_missing_key_passes():
    assert check_positions_lean({}) == []


def test_missing_lean_left_key_passes():
    assert check_positions_lean(_round([{"username": "alice"}])) == []


def test_bad_entry_shape_is_flagged():
    names = [n for n, _ in check_positions_lean(_round([_player([[180.0]])]))]
    assert names == ["lean.bad-shape"]


def test_non_bool_flag_is_flagged():
    names = [n for n, _ in check_positions_lean(_round([_player([[180.0, "yes"]])]))]
    assert names == ["lean.bad-type"]


def test_unsorted_entries_are_flagged():
    names = [n for n, _ in check_positions_lean(
        _round([_player([[179.0, False], [180.0, True]])]))]
    assert names == ["lean.unsorted"]
