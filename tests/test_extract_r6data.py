import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from extract_r6data_reference import read_database_url, slim_round  # noqa: E402


def _r6data_round():
    return {
        "header": {"matchID": "u-1", "map": {"name": "Border"}, "roundNumber": 2,
                   "teams": [{"name": "YOUR TEAM"}]},
        "analysis": {
            "hits": [{"shooterIndex": 1, "victimIndex": 2, "damage": 40}],
            "shots": [{"playerIndex": 1, "seq": 7}],
            "shotDamages": [{"shooterIndex": 1, "damage": 40}],
            "weapons": [{"playerIndex": 0, "primary": {"weaponCategory": "AR/SMG"}}],
            "loadouts": [{"playerIndex": 0, "primaryWeapon": "R4-C", "gadgets": []}],
            "equipmentSwitches": [{"playerIndex": 0, "weaponEid": 1, "timeSecs": 5.0}],
            "players": [{"playerIndex": 0, "username": "a", "operator": "Ash",
                         "teamIndex": 0, "isAttacker": True, "entityId": 99,
                         "frames": [{"x": 1.0}] * 500}],
        },
        "locationUpdates": [{"big": "data"}],
        "positions": [{"big": "data"}],
    }


def test_slim_round_keeps_scored_arrays_and_alignment_header():
    slim = slim_round(_r6data_round())
    assert slim["hits"] == [{"shooterIndex": 1, "victimIndex": 2, "damage": 40}]
    assert slim["shots"] and slim["shotDamages"] and slim["weapons"]
    assert slim["loadouts"] and slim["equipmentSwitches"]
    assert slim["header"] == {"matchID": "u-1", "map": "Border", "roundNumber": 2}


def test_slim_round_drops_positions_and_player_frames():
    slim = slim_round(_r6data_round())
    assert "locationUpdates" not in slim and "positions" not in slim
    assert slim["players"] == [{"playerIndex": 0, "username": "a", "operator": "Ash",
                                "teamIndex": 0, "isAttacker": True}]


def test_slim_round_missing_arrays_become_empty():
    slim = slim_round({"header": {}, "analysis": {}})
    assert slim["hits"] == [] and slim["players"] == []


def test_read_database_url(tmp_path):
    env = tmp_path / ".env"
    env.write_text('FOO=1\nDATABASE_URL="postgresql://localhost/x"\n', encoding="utf-8")
    assert read_database_url(env) == "postgresql://localhost/x"
