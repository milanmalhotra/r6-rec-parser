import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from run_eval_invariants import split_roots  # noqa: E402


def test_pinned_folders_are_separated_from_rotating_ones():
    folders = [Path(r"C:\Users\x\Desktop\Saved GT Matches\Match-A"),
               Path(r"C:\Games\Siege\MatchReplay\Match-B")]
    pinned, rotating = split_roots(folders, ["Saved GT Matches"])
    assert [p.name for p in pinned] == ["Match-A"]
    assert [p.name for p in rotating] == ["Match-B"]


def test_multiple_pinned_roots_all_count_as_pinned():
    folders = [Path(r"C:\a\Saved GT Matches\Match-A"),
               Path(r"C:\b\Saved Border Match\Match-B"),
               Path(r"C:\c\MatchReplay\Match-C")]
    pinned, rotating = split_roots(
        folders, ["Saved GT Matches", "Saved Border Match"])
    assert sorted(p.name for p in pinned) == ["Match-A", "Match-B"]
    assert [p.name for p in rotating] == ["Match-C"]


def test_no_pinned_roots_leaves_everything_rotating():
    folders = [Path(r"C:\c\MatchReplay\Match-C")]
    pinned, rotating = split_roots(folders, [])
    assert pinned == []
    assert len(rotating) == 1


def test_a_pinned_root_matching_nothing_yields_no_pinned_folders():
    folders = [Path(r"C:\c\MatchReplay\Match-C")]
    pinned, rotating = split_roots(folders, ["Saved GT Matches"])
    assert pinned == []
    assert [p.name for p in rotating] == ["Match-C"]


def test_a_name_under_two_roots_is_counted_once_as_pinned():
    # 8 of the 44 real match names sit under two roots: an archived copy
    # beside the live game directory. Counting both would inflate Tier 1
    # violation counts and corrupt the ratchet.
    folders = [Path(r"C:\Games\MatchReplay\Match-A"),
               Path(r"C:\Users\x\Saved GT Matches\Match-A")]
    pinned, rotating = split_roots(folders, ["Saved GT Matches"])
    assert [str(p) for p in pinned] == [r"C:\Users\x\Saved GT Matches\Match-A"]
    assert rotating == []


def test_pinned_wins_regardless_of_input_order():
    # The rotating copy disappears when the game overwrites it, so Tier 2's
    # denominator must not depend on which copy was discovered first.
    ordered = [Path(r"C:\Users\x\Saved GT Matches\Match-A"),
               Path(r"C:\Games\MatchReplay\Match-A")]
    pinned, rotating = split_roots(ordered, ["Saved GT Matches"])
    assert [str(p) for p in pinned] == [r"C:\Users\x\Saved GT Matches\Match-A"]
    assert rotating == []


def test_two_pinned_roots_holding_the_same_name_yield_one_folder():
    folders = [Path(r"C:\a\Saved Border Match\Match-A"),
               Path(r"C:\b\Saved GT Matches\Match-A")]
    pinned, rotating = split_roots(
        folders, ["Saved GT Matches", "Saved Border Match"])
    assert len(pinned) == 1
    assert rotating == []


def test_distinct_names_are_never_collapsed():
    folders = [Path(r"C:\Games\MatchReplay\Match-A"),
               Path(r"C:\Games\MatchReplay\Match-B"),
               Path(r"C:\Users\x\Saved GT Matches\Match-C")]
    pinned, rotating = split_roots(folders, ["Saved GT Matches"])
    assert len(pinned) + len(rotating) == 3
