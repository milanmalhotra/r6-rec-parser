import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from compare import compare_round  # noqa: E402


def _round(kills=(("Kill", "a", "b", False),), username_ops=(("a", "Ash", 0), ("b", "Jager", 1))):
    return {
        "matchID": "m", "map": {"name": "BorderY10"}, "gamemode": {"name": "QuickMatchBomb"},
        "matchType": {"name": "QuickMatch"}, "roundNumber": 0, "roundsPerMatch": 4,
        "timestamp": "2026-07-11T19:41:15Z",
        "teams": [
            {"score": 1, "startingScore": 0, "won": True, "role": "Attack"},
            {"score": 0, "startingScore": 0, "won": False, "role": "Defense"},
        ],
        "players": [{"username": u, "operator": {"name": o}, "teamIndex": t}
                    for u, o, t in username_ops],
        "matchFeedback": [
            {"type": {"name": ty}, "username": u, "target": t, "headshot": h,
             "time": "1:00", "timeInSeconds": 60.0}
            for ty, u, t, h in kills
        ],
    }


def test_identical_rounds_score_full():
    points, possible, mism = compare_round(_round(), _round())
    assert points == possible
    assert mism == []


def test_kill_mismatch_costs_points():
    ours = _round(kills=(("Kill", "a", "b", False),))
    ref = _round(kills=(("Kill", "a", "b", False), ("Kill", "b", "a", True)))
    points, possible, mism = compare_round(ours, ref)
    assert points < possible
    assert any(f == "feedback" for f, _ in mism)


def test_operator_mismatch_reported():
    ours = _round(username_ops=(("a", "Ash", 0), ("b", "Thermite", 1)))
    points, possible, mism = compare_round(ours, _round())
    assert any(f == "player.operator" for f, _ in mism)
    assert points == possible - 1


def test_operator_mismatch_puts_username_in_detail_not_field():
    # All operator mismatches must share one field name so triage can group
    # them; the username belongs in the detail.
    ours = _round(username_ops=(("a", "Ash", 0), ("b", "Thermite", 1)))
    _, _, mism = compare_round(ours, _round())
    fields = [f for f, _ in mism]
    assert fields == ["player.operator"]
    (_, detail), = [m for m in mism if m[0] == "player.operator"]
    assert "b" in detail and "Thermite" in detail and "Jager" in detail


def test_scalar_mismatch_field_is_bare_name():
    ours = _round()
    ours["map"] = {"name": "OregonY10"}
    _, _, mism = compare_round(ours, _round())
    assert ("map.name", "ours='OregonY10' ref='BorderY10'") in mism
