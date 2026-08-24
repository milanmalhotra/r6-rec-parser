import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from invariants import (  # noqa: E402
    ALL_CHECKS, check_round, check_shot_kill_agreement,
    check_team_consistency)


def _teams(a_won=False, d_won=True, a_cond=None, d_cond=None):
    a = {"name": "ATK", "role": "Attack", "score": 0, "won": a_won}
    d = {"name": "DEF", "role": "Defense", "score": 1, "won": d_won}
    if a_cond:
        a["winCondition"] = a_cond
    if d_cond:
        d["winCondition"] = d_cond
    return [a, d]


def _round(**over):
    d = {"players": [{"username": "Alice"}, {"username": "Bob"}],
         "teams": _teams(), "shots": [], "matchFeedback": [],
         "hits": [], "loadouts": [], "positions": {"players": []}}
    d.update(over)
    return d


def test_normal_round_is_clean():
    assert check_team_consistency(_round()) == []


def test_win_condition_on_the_losing_team_is_a_violation():
    # The historical defect: an attacker win condition on the defending team
    # in every plant round. See eval/compare.py's note on winCondition.
    r = _round(teams=_teams(a_won=True, d_won=False,
                            d_cond="DefuserPlanted"))
    v = check_team_consistency(r)
    assert len(v) == 1
    assert v[0][0] == "team.wincondition-on-loser"
    assert "DEF" in v[0][1] and "DefuserPlanted" in v[0][1]


def test_win_condition_on_the_winner_is_clean():
    r = _round(teams=_teams(a_won=True, d_won=False, a_cond="DefuserPlanted"))
    assert check_team_consistency(r) == []


def test_two_winners_is_a_violation():
    r = _round(teams=_teams(a_won=True, d_won=True))
    assert [x[0] for x in check_team_consistency(r)] == ["team.winner-count"]


def test_no_winner_is_a_violation():
    r = _round(teams=_teams(a_won=False, d_won=False))
    assert [x[0] for x in check_team_consistency(r)] == ["team.winner-count"]


def test_wrong_team_count_is_a_violation():
    r = _round(teams=[{"name": "ATK", "role": "Attack", "won": True}])
    assert "team.count" in [x[0] for x in check_team_consistency(r)]


def test_both_teams_sharing_a_role_is_a_violation():
    t = _teams()
    t[1]["role"] = "Attack"
    r = _round(teams=t)
    assert "team.role-collision" in [x[0] for x in check_team_consistency(r)]


def test_shot_kill_matching_the_feed_is_clean():
    r = _round(shots=[{"shooter": "Alice", "timeSecs": 5.0,
                       "hit": {"victim": "Bob", "damage": 100,
                               "isKill": True}}],
               matchFeedback=[{"type": {"name": "Kill", "id": 0},
                               "username": "Alice", "target": "Bob",
                               "timeInSeconds": 5.0}])
    assert check_shot_kill_agreement(r) == []


def test_shot_kill_absent_from_the_feed_is_a_violation():
    r = _round(shots=[{"shooter": "Alice", "timeSecs": 5.0,
                       "hit": {"victim": "Bob", "damage": 100,
                               "isKill": True}}],
               matchFeedback=[])
    v = check_shot_kill_agreement(r)
    assert len(v) == 1
    assert v[0][0] == "shot.kill-without-killfeed"
    assert "Bob" in v[0][1]


def test_non_fatal_shot_hit_is_not_checked():
    r = _round(shots=[{"shooter": "Alice", "timeSecs": 5.0,
                       "hit": {"victim": "Bob", "damage": 20,
                               "isKill": False}}],
               matchFeedback=[])
    assert check_shot_kill_agreement(r) == []


def test_check_round_runs_every_check():
    assert len(ALL_CHECKS) == 5
    r = _round(teams=_teams(a_won=True, d_won=True),
               loadouts=[{"username": "Alice"}, {"username": "Alice"}])
    names = [x[0] for x in check_round(r)]
    assert "team.winner-count" in names
    assert "loadout.duplicate" in names


def test_check_round_on_a_clean_round_is_empty():
    assert check_round(_round()) == []
