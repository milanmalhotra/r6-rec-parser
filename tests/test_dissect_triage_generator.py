import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from generate_dissect_triage import classify  # noqa: E402


def test_map_placeholder_is_a_known_divergence():
    v = classify("map.name", "ours='OregonY10' ref='Map(434715462383)'")
    assert v is not None and v[0] == "reference-bug"


def test_map_real_name_disagreement_is_not_excused():
    # THE discriminator that matters. If the reference carries an actual map name
    # and it disagrees with ours, that is a genuine bug, not a divergence, and it
    # must stay unexplained so the gate catches it.
    assert classify("map.name", "ours='OregonY10' ref='BorderY10'") is None
    # Inverted: OUR value regressed to a placeholder while the reference has the
    # real name. Also a genuine bug. This is what pins the regex's `ref='` prefix
    # and `\Z` anchor - without them a loosened regex would excuse it.
    assert classify("map.name", "ours='Map(1)' ref='OregonY10'") is None


def test_operator_is_a_known_divergence():
    v = classify("player.operator", "player='b' ours='Ash' ref='Thermite'")
    assert v is not None and v[0] == "reference-bug"


def test_operator_placeholder_gets_the_table_gap_note():
    # 25 of the 67 operator divergences are gaps in the reference's own operator
    # table (raw Operator(<id>) placeholder), NOT the atk_op_swap divergence.
    # Same verdict, different stated cause.
    v = classify("player.operator",
                 "player='B3TR.PHTM' ours='SolidSnake' ref='Operator(444310693746)'")
    assert v is not None and v[0] == "reference-bug"
    assert "placeholder" in v[1] and "atk_op_swap" not in v[1]


def test_operator_real_name_gets_the_swap_note():
    v = classify("player.operator", "player='GreasyJam' ours='Zero' ref='Ace'")
    assert v is not None and v[0] == "reference-bug"
    assert "atk_op_swap" in v[1]


def test_other_fields_are_never_auto_classified():
    # Anything outside the two known-divergent fields must surface, not be blessed.
    assert classify("feedback", "missing=[] extra=[1]") is None
    assert classify("teams[0].score", "ours=1 ref=2") is None
    assert classify("players", "ours-only=['x'] ref-only=[]") is None
    assert classify("timestamp", "ours='a' ref='b'") is None
