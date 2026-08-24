import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from invariants import (  # noqa: E402
    check_death_uniqueness, check_loadout_uniqueness)


def _kill(target, t=0.0):
    return {"type": {"name": "Kill", "id": 0}, "username": "Alice",
            "target": target, "timeInSeconds": t}


def _round(**over):
    d = {"players": [{"username": "Alice"}, {"username": "Bob"}],
         "loadouts": [], "matchFeedback": [], "hits": []}
    d.update(over)
    return d


def test_one_loadout_each_is_clean():
    r = _round(loadouts=[{"username": "Alice"}, {"username": "Bob"}])
    assert check_loadout_uniqueness(r) == []


def test_duplicate_loadout_is_a_violation():
    r = _round(loadouts=[{"username": "Alice"}, {"username": "Alice"}])
    v = check_loadout_uniqueness(r)
    assert len(v) == 1
    assert v[0][0] == "loadout.duplicate"
    assert "Alice" in v[0][1] and "2" in v[0][1]


def test_single_death_each_is_clean():
    r = _round(matchFeedback=[_kill("Bob", 30.0)])
    assert check_death_uniqueness(r) == []


def test_double_kill_on_one_victim_is_a_violation():
    r = _round(matchFeedback=[_kill("Bob", 30.0), _kill("Bob", 75.0)])
    v = check_death_uniqueness(r)
    assert len(v) == 1
    assert v[0][0] == "kill.duplicate-victim"
    assert "Bob" in v[0][1]


def test_dbno_down_then_revive_then_death_is_clean():
    # A down is a hit with isDBNO and hpAfter 0, never a Kill event, and a
    # revive returns the player at exactly 20 HP. Only the final death
    # reaches the kill feed, so reading matchFeedback keeps this clean.
    r = _round(
        hits=[{"shooter": "Alice", "victim": "Bob", "timeSecs": 20.0,
               "hpAfter": 0.0, "isDBNO": True, "isKill": False},
              {"shooter": None, "victim": "Bob", "timeSecs": 25.0,
               "hpAfter": 20.0, "isDBNO": False, "isKill": False},
              {"shooter": "Alice", "victim": "Bob", "timeSecs": 40.0,
               "hpAfter": 0.0, "isDBNO": False, "isKill": True}],
        matchFeedback=[_kill("Bob", 40.0)])
    assert check_death_uniqueness(r) == []


def test_non_kill_feedback_entries_are_ignored():
    # Both entries carry the same target: were the type filter to break,
    # they would collide and emit a violation.
    r = _round(matchFeedback=[
        {"type": {"name": "DefuserPlantComplete", "id": 3},
         "username": "Alice", "target": "Bob", "timeInSeconds": 60.0},
        {"type": {"name": "PlayerLeave", "id": 9},
         "username": "Alice", "target": "Bob", "timeInSeconds": 61.0}])
    assert check_death_uniqueness(r) == []


def test_kill_without_a_target_is_ignored():
    # `target` is omitted when unresolved; that is a coverage gap, not a
    # structural violation. Two of them: were the missing targets counted
    # instead of skipped, they would collide and emit a violation.
    r = _round(matchFeedback=[
        {"type": {"name": "Kill", "id": 0},
         "username": "Alice", "timeInSeconds": 5.0},
        {"type": {"name": "Kill", "id": 0},
         "username": "Alice", "timeInSeconds": 9.0}])
    assert check_death_uniqueness(r) == []
