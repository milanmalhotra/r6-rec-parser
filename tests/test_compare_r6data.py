import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from compare_r6data import (  # noqa: E402
    apply_triage, compare_hits, compare_loadouts, compare_shots, index_to_name,
)

IDX = {0: "alice", 1: "bob", 2: "carol"}


def _ref_hit(**kw):
    d = {"shooterIndex": 0, "victimIndex": 1, "damage": 40, "isKill": False,
         "isDBNO": False, "headshot": False, "hitTimeSecs": 30.0}
    d.update(kw)
    return d


def _our_hit(**kw):
    d = {"shooter": "alice", "victim": "bob", "damage": 40, "isKill": False,
         "isDBNO": False, "headshot": False, "hitTimeSecs": 30.2}
    d.update(kw)
    return d


def test_index_to_name():
    ref = {"players": [{"playerIndex": 0, "username": "alice"},
                       {"playerIndex": 1, "username": "bob"}]}
    assert index_to_name(ref) == {0: "alice", 1: "bob"}


def test_identical_hits_full_score_no_mismatches():
    p, q, mm = compare_hits([_our_hit()], [_ref_hit()], IDX)
    assert p == q and mm == []


def test_missing_hit_costs_one_point_one_line():
    p, q, mm = compare_hits([], [_ref_hit()], IDX)
    assert q - p == len(mm) == 1


def test_hit_time_out_of_tolerance_costs_one_point():
    p, q, mm = compare_hits([_our_hit(hitTimeSecs=31.0)], [_ref_hit()], IDX, time_tol=0.5)
    assert q - p == len(mm) == 1
    assert "time" in mm[0]


def test_empty_both_sides_scores_one_free_point():
    p, q, mm = compare_hits([], [], IDX)
    assert (p, q, mm) == (1.0, 1.0, [])


def test_shots_per_player_counts_and_seq_alignment():
    ref = [{"playerIndex": 0, "seq": 1, "timeInSeconds": 10.0, "yaw": 90.0, "pitch": -5.0},
           {"playerIndex": 0, "seq": 2, "timeInSeconds": 11.0, "yaw": 91.0, "pitch": -5.0}]
    ours = [{"shooter": "alice", "seq": 1, "timeSecs": 10.1, "yaw": 90.0, "pitch": -5.0},
            {"shooter": "alice", "seq": 2, "timeSecs": 11.1, "yaw": 91.0, "pitch": -5.0}]
    p, q, mm = compare_shots(ours, ref, IDX)
    assert p == q and mm == []


def test_shot_count_mismatch_costs():
    ref = [{"playerIndex": 0, "seq": 1, "timeInSeconds": 10.0, "yaw": 0.0, "pitch": 0.0}]
    p, q, mm = compare_shots([], ref, IDX)
    assert p < q and mm


def test_shot_seq_unmatched_costs_one_point_even_when_counts_match():
    ref = [{"playerIndex": 0, "seq": 1, "timeInSeconds": 10.0, "yaw": 0.0, "pitch": 0.0}]
    ours = [{"shooter": "alice", "seq": 99, "timeSecs": 10.0, "yaw": 0.0, "pitch": 0.0}]
    p, q, mm = compare_shots(ours, ref, IDX)
    assert q - p == len(mm) == 1
    assert "unmatched" in mm[0]


def test_loadout_field_mismatch_one_line_per_field():
    ref = [{"playerIndex": 0, "operatorName": "Ash", "primaryWeapon": "R4-C",
            "secondaryWeapon": "5.7 USG", "gadgets": ["BREACH CHARGE"]}]
    ours = [{"username": "alice", "operator": "Ash", "primaryWeapon": "G36C",
             "secondaryWeapon": "5.7 USG", "gadgets": ["BREACH CHARGE"]}]
    p, q, mm = compare_loadouts(ours, ref, IDX)
    assert q - p == len(mm) == 1
    assert "primaryWeapon" in mm[0]


def test_gadgets_ignores_ref_raw_hex_leak_for_unresolved_melee_slot():
    ref = [{"playerIndex": 0, "operatorName": "Ash", "primaryWeapon": "FMG-9",
            "secondaryWeapon": "Glaive-12",
            "gadgets": ["BREACHING ROUND", "FRAG GRENADE", "REINFORCEMENT",
                        "0x62BFAA4825", "Glaive-12", "FMG-9"]}]
    ours = [{"username": "alice", "operator": "Ash", "primaryWeapon": "FMG-9",
             "secondaryWeapon": "Glaive-12",
             "gadgets": ["BREACHING ROUND", "FRAG GRENADE", "REINFORCEMENT",
                         "Glaive-12", "FMG-9"]}]
    p, q, mm = compare_loadouts(ours, ref, IDX)
    assert p == q and mm == []


def test_apply_triage_r6data_bug_removed_ours_bug_kept():
    mm = [{"matchId": "u", "round": 0, "field": "hits", "detail": "d1"},
          {"matchId": "u", "round": 0, "field": "hits", "detail": "d2"},
          {"matchId": "u", "round": 0, "field": "hits", "detail": "d3"}]
    triage = [{"matchId": "u", "round": 0, "field": "hits", "detail": "d1",
               "verdict": "r6data-bug", "evidence": "their gadget table is lossy"},
              {"matchId": "u", "round": 0, "field": "hits", "detail": "d2",
               "verdict": "ours-bug", "evidence": "we drop late hits"}]
    out = apply_triage(mm, triage)
    assert out["r6dataBug"] == 1 and out["oursBug"] == 1
    assert [m["detail"] for m in out["unexplained"]] == ["d3"]
