import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from run_eval_r6data import score_round  # noqa: E402

REF = {
    "players": [{"playerIndex": 0, "username": "alice"},
                {"playerIndex": 1, "username": "bob"}],
    "hits": [{"shooterIndex": 0, "victimIndex": 1, "damage": 100, "isKill": True,
              "isDBNO": False, "headshot": True, "hitTimeSecs": 39.4}],
    "shots": [],
    "loadouts": [],
}


def test_score_round_missing_hits_produces_structured_mismatch():
    p, q, mm = score_round({}, REF, "uuid-1", 0)
    assert p < q
    hit_mm = [m for m in mm if m["field"] == "hits"]
    assert hit_mm and hit_mm[0]["matchId"] == "uuid-1" and hit_mm[0]["round"] == 0
    assert all(set(m) == {"matchId", "round", "field", "detail"} for m in mm)


def test_score_round_perfect_when_ours_matches():
    ours = {"hits": [{"shooter": "alice", "victim": "bob", "damage": 100, "isKill": True,
                      "isDBNO": False, "headshot": True, "hitTimeSecs": 39.5}],
            "shots": [], "loadouts": []}
    p, q, mm = score_round(ours, REF, "uuid-1", 0)
    assert p == q and mm == []
