"""Integration against the phase-5 controlled Oregon recording, asserting
facts written down before parsing (docs/research/phase-5-findings.md,
sessions 1, 2 and 4). Skipped when the local samples are absent."""
from pathlib import Path

import pytest

from recparser.round import parse_round

_LOCATIONS = [
    Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
    Path(r"C:\Program Files (x86)\Steam\steamapps\common"
         r"\Tom Clancy's Rainbow Six Siege\MatchReplay"),
]
RECORDER = "GreasyJam"


def _find(name: str) -> Path | None:
    for loc in _LOCATIONS:
        if (loc / name).is_dir():
            return loc / name
    return None


OREGON = _find("Match-2026-08-24_17-44-55-48452")
skip = pytest.mark.skipif(OREGON is None, reason="phase-5 Oregon recording absent")


def _round(n: int) -> dict:
    return parse_round(OREGON / f"{OREGON.name}-R{n:02d}.rec", strict=False)


@skip
@pytest.mark.parametrize("n,bullets", [(1, 14), (2, 51), (3, 94)])
def test_bullet_counts_match_written_ground_truth(n, bullets):
    rd = _round(n)
    assert len(rd["shotRays"]) == bullets
    assert rd["_census"]["shotRays"]["bullets"] == bullets


@skip
def test_r01_clamped_shots_decode_to_the_engine_pitch_limit():
    # Findings session 1 burst table: bursts 1, 7, 13 at +75.00 and 2, 8 at
    # -75.00; the other nine are within a few degrees of level.
    pitches = sorted(round(r["pitchDeg"]) for r in _round(1)["shotRays"])
    assert pitches.count(75) == 3 and pitches.count(-75) == 2


@skip
def test_r01_up_clamps_into_open_sky_have_no_range():
    rays = _round(1)["shotRays"]
    up = [r for r in rays if round(r["pitchDeg"]) == 75]
    assert any(r["rangeM"] is None for r in up)
    assert all(r["rangeM"] is None or r["rangeM"] < 150.0 for r in rays)


@skip
def test_rays_are_sorted_by_descending_time_and_sane():
    rays = _round(3)["shotRays"]
    times = [r["timeSecs"] for r in rays]
    assert times == sorted(times, reverse=True)
    for r in rays:
        x, y, z = r["direction"]
        assert abs((x * x + y * y + z * z) ** 0.5 - 1.0) < 1e-3


@skip
def test_oregon_bullets_still_attributed_to_the_recorder():
    for n in (1, 2, 3):
        rays = _round(n)["shotRays"]
        assert all(r["shooter"] == RECORDER for r in rays), n
        # every attribution is one of the two allowed methods
        assert all(r["attribution"] in ("handle", "geometric") for r in rays), n


@skip
def test_oregon_link_covers_the_recorder():
    # the solo round has one weapon channel; the link should map it and
    # attribute at least some bullets by handle
    c = _round(1)["_census"]["shotRays"]
    assert c["linkCensus"]["mapped"] >= 1
    assert c["attributedByHandle"] >= 1


ONE_V_ONE = _find("Match-2026-08-23_18-32-46-18252")
CHALET = _find("Match-2026-07-18_19-32-53-22740")
skip_1v1 = pytest.mark.skipif(ONE_V_ONE is None, reason="controlled 1v1 recording absent")
skip_chalet = pytest.mark.skipif(CHALET is None, reason="Chalet ranked match absent")

# measured 2026-08-27 when the floors were seeded
GEOMETRIC_LINKS_R01 = 23


def _parse(folder: Path, n: int) -> dict:
    return parse_round(folder / f"{folder.name}-R{n:02d}.rec", strict=False)


@skip_1v1
def test_1v1_every_hit_with_a_ray_links_geometrically_to_its_victim():
    # Written ground truth: 5 hits in R01, 3 in R02. Four of the eight have no
    # ray of any shooter in the file (the ray channel gap recorded in the
    # findings, session 6); the other four must all link.
    linked = unlinked = 0
    for n in (1, 2):
        rd = _parse(ONE_V_ONE, n)
        hits, rays = rd["hits"], rd["shotRays"]
        for r in rays:
            if r["hitIndex"] is not None:
                assert r["hitLink"] == "geometric"
                assert r["target"]["player"] == hits[r["hitIndex"]]["victim"]
                linked += 1
        for i, h in enumerate(hits):
            if any(r["hitIndex"] == i for r in rays):
                continue
            unlinked += 1
            near = [r for r in rays if abs(r["timeSecs"] - h["timeSecs"]) <= 0.3]
            assert near == [], f"R{n} hit at {h['timeSecs']} unlinked with a ray nearby"
    assert (linked, unlinked) == (4, 4)


@skip
def test_oregon_solo_rounds_have_no_links_and_no_targets():
    for n in (1, 2, 3):
        rd = _round(n)
        assert all(r["hitIndex"] is None and r["target"] is None for r in rd["shotRays"])


@skip_chalet
def test_chalet_r01_geometric_link_count_regression_pin():
    rd = _parse(CHALET, 1)
    census = rd["_census"]["shotRays"]["hitLink"]
    assert census["hitsTotal"] == 30
    assert census["geometric"] == GEOMETRIC_LINKS_R01
    for r in rd["shotRays"]:
        assert r["target"] is None or r["target"]["player"] != r["shooter"]
