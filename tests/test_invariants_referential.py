import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from invariants import check_referential_integrity  # noqa: E402


def _round(**over):
    """Minimal valid round dict. Overrides replace whole top-level keys."""
    d = {
        "players": [{"username": "Alice"}, {"username": "Bob"}],
        "hits": [], "shots": [], "loadouts": [],
        "positions": {"players": []},
    }
    d.update(over)
    return d


def test_clean_round_has_no_violations():
    assert check_referential_integrity(_round()) == []


def test_hit_shooter_off_roster_is_a_violation():
    r = _round(hits=[{"shooter": "Ghost", "victim": "Bob", "timeSecs": 12.5}])
    v = check_referential_integrity(r)
    assert len(v) == 1
    assert v[0][0] == "hit.shooter-not-in-roster"
    assert "Ghost" in v[0][1]


def test_hit_victim_off_roster_is_a_violation():
    r = _round(hits=[{"shooter": "Alice", "victim": "Ghost", "timeSecs": 1.0}])
    v = check_referential_integrity(r)
    assert [x[0] for x in v] == ["hit.victim-not-in-roster"]


def test_null_shooter_is_not_a_violation():
    # An unattributed shooter is an honest unknown, not a dangling reference.
    r = _round(hits=[{"shooter": None, "victim": "Bob", "timeSecs": 1.0}])
    assert check_referential_integrity(r) == []


def test_shot_shooter_and_hit_victim_are_both_checked():
    r = _round(shots=[{"shooter": "Ghost", "timeSecs": 3.0,
                       "hit": {"victim": "Phantom", "damage": 20,
                               "isKill": False}}])
    assert sorted(x[0] for x in check_referential_integrity(r)) == [
        "shot.hit-victim-not-in-roster", "shot.shooter-not-in-roster"]


def test_shot_without_a_hit_is_not_a_violation():
    r = _round(shots=[{"shooter": "Alice", "timeSecs": 3.0, "hit": None}])
    assert check_referential_integrity(r) == []


def test_loadout_and_positions_usernames_are_checked():
    r = _round(loadouts=[{"username": "Ghost"}],
               positions={"players": [{"username": "Phantom"}]})
    assert sorted(x[0] for x in check_referential_integrity(r)) == [
        "loadout.username-not-in-roster", "positions.username-not-in-roster"]


def test_every_violation_detail_names_the_offender():
    r = _round(hits=[{"shooter": "Ghost", "victim": "Bob", "timeSecs": 9.0}],
               loadouts=[{"username": "Phantom"}])
    for _, detail in check_referential_integrity(r):
        assert "Ghost" in detail or "Phantom" in detail
