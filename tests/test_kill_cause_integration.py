"""Integration against the 12-round controlled kill-cause match, asserting
causes pre-registered in docs/research/kill-cause-findings.md BEFORE the parser
could read them. Skipped when the local sample is absent (never committed)."""
from pathlib import Path

import pytest

from recparser.round import parse_round

_LOCATIONS = [
    Path(r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"),
    Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
    Path(r"C:\Program Files (x86)\Steam\steamapps\common"
         r"\Tom Clancy's Rainbow Six Siege\MatchReplay"),
]

GT_MATCH = "Match-2026-08-10_22-26-50-37808"

# round number -> (cause id, ground-truth description)
GT_CAUSES = {
    1: (44316587837, "PDW9, body"),
    2: (44316587837, "PDW9, headshot"),
    3: (1366019448, "M45 MEUSOC, body"),
    4: (1366019448, "M45 MEUSOC, headshot"),
    5: (3099101909, "melee"),
    6: (133651070436, "frag grenade"),
    7: (133651070294, "nitro cell (C4)"),
    8: (133651070306, "breach charge"),
    9: (70077334926, "Fuze cluster charge"),
    10: (133651069300, "Kapkan EDD trap"),
    11: (133651069306, "Lesion Gu mine"),
    12: (291437347555, "Tachanka Shumikha launcher"),
}


def _find(name: str) -> Path | None:
    for loc in _LOCATIONS:
        if (loc / name).is_dir():
            return loc / name
    return None


GT = _find(GT_MATCH)


@pytest.mark.skipif(GT is None, reason="kill-cause controlled match absent")
@pytest.mark.parametrize("round_no", sorted(GT_CAUSES))
def test_controlled_cause_matches_ground_truth(round_no):
    expected_id, description = GT_CAUSES[round_no]
    rd = parse_round(GT / f"{GT_MATCH}-R{round_no:02d}.rec", strict=False)
    kills = [f for f in rd["matchFeedback"] if f["type"]["name"] == "Kill"]
    assert kills, f"round {round_no} ({description}) decoded no kill events"
    ids = {k.get("cause", {}).get("id") for k in kills}
    # Every one of the 12 ground-truth rounds decodes exactly one kill, so
    # exact-set equality: membership would pass a round that decodes the
    # right cause plus spurious wrong ones.
    assert ids == {expected_id}, (
        f"round {round_no} ({description}): expected cause id {expected_id}, "
        f"got {ids}")


@pytest.mark.skipif(GT is None, reason="kill-cause controlled match absent")
def test_headshot_is_independent_of_cause():
    # R01 and R02 are the same weapon, body then headshot. Same cause id, and
    # the headshot flag - not the cause - is what differs.
    r1 = parse_round(GT / f"{GT_MATCH}-R01.rec", strict=False)
    r2 = parse_round(GT / f"{GT_MATCH}-R02.rec", strict=False)

    def causes_and_headshots(rd):
        kills = [f for f in rd["matchFeedback"] if f["type"]["name"] == "Kill"]
        return ({k.get("cause", {}).get("id") for k in kills},
                {k.get("headshot") for k in kills})

    ids1, hs1 = causes_and_headshots(r1)
    ids2, hs2 = causes_and_headshots(r2)
    assert 44316587837 in ids1 and 44316587837 in ids2
    assert False in hs1, "R01 was a body shot per ground truth"
    assert True in hs2, "R02 was a headshot per ground truth"
