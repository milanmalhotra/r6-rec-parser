import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from metrics import aggregate, aggregate_counts, round_metrics  # noqa: E402


def _round(**over):
    d = {"players": [{"username": "Alice"}, {"username": "Bob"}],
         "hits": [], "shots": [], "loadouts": [], "matchFeedback": [],
         "positions": {"players": []}}
    d.update(over)
    return d


def _traced(username, *times):
    """A positions player whose trace ends at the last given timestamp.

    Trace entries are [t, x, y, ...]; only [0] is read by the metric.
    """
    return {"username": username, "attribution": "exact",
            "trace": [[t, 0.0, 0.0] for t in times], "death": None}


def test_kills_accounted_counts_kills_with_a_fatal_hit():
    r = _round(
        matchFeedback=[{"type": {"name": "Kill", "id": 0}, "username": "Alice",
                        "target": "Bob", "timeInSeconds": 30.0}],
        hits=[{"shooter": "Alice", "victim": "Bob", "timeSecs": 30.0,
               "isKill": True}])
    assert round_metrics(r)["killsAccounted"] == (1, 1)


def test_kill_without_a_fatal_hit_is_unaccounted():
    r = _round(matchFeedback=[{"type": {"name": "Kill", "id": 0},
                               "username": "Alice", "target": "Bob",
                               "timeInSeconds": 30.0}])
    assert round_metrics(r)["killsAccounted"] == (0, 1)


def test_cause_extraction_and_resolution_are_separate():
    # One kill with a named cause, one with an id but no name, one with none.
    r = _round(matchFeedback=[
        {"type": {"name": "Kill", "id": 0}, "target": "Bob",
         "cause": {"name": "R4-C", "id": 111}, "timeInSeconds": 1.0},
        {"type": {"name": "Kill", "id": 0}, "target": "Alice",
         "cause": {"name": None, "id": 222}, "timeInSeconds": 2.0},
        {"type": {"name": "Kill", "id": 0}, "target": "Carol",
         "timeInSeconds": 3.0}])
    m = round_metrics(r)
    assert m["causeExtraction"] == (2, 3)
    assert m["causeResolution"] == (1, 3)


def test_loadout_attribution_is_players_with_a_loadout():
    r = _round(loadouts=[{"username": "Alice"}])
    assert round_metrics(r)["loadoutAttribution"] == (1, 2)


def test_shot_attribution_is_shots_with_a_shooter():
    r = _round(shots=[{"shooter": "Alice", "timeSecs": 1.0},
                      {"shooter": None, "timeSecs": 2.0},
                      {"shooter": "Bob", "timeSecs": 3.0}])
    assert round_metrics(r)["shotAttribution"] == (2, 3)


def test_position_attribution_is_traced_players_over_roster():
    r = _round(positions={"players": [_traced("Bob", 1.0)]})
    assert round_metrics(r)["positionAttribution"] == (1, 2)


def test_nameless_entries_are_outside_position_attribution():
    # A nameless roster slot is not an attributable player and a nameless
    # trace is not an attribution: both sides use the same username filter,
    # so the numerator can never exceed the denominator.
    r = _round(players=[{"username": "Alice"}, {"username": ""}],
               positions={"players": [_traced("Alice", 1.0), _traced("", 1.0)]})
    assert round_metrics(r)["positionAttribution"] == (1, 1)


def test_death_alignment_reads_the_last_trace_timestamp():
    # Deliberately NOT the `death` field: run_eval_positions.py:43 uses
    # trace[-1][0], and this metric must stay identical to it.
    r = _round(
        matchFeedback=[{"type": {"name": "Kill", "id": 0}, "target": "Bob",
                        "timeInSeconds": 30.0}],
        positions={"players": [_traced("Bob", 10.0, 30.4)]})
    assert round_metrics(r)["deathAlignment"] == (1, 1)


def test_death_alignment_ignores_the_death_field():
    # `death` is far from the kill time, trace end is close. Trace wins.
    p = _traced("Bob", 10.0, 30.4)
    p["death"] = 900.0
    r = _round(
        matchFeedback=[{"type": {"name": "Kill", "id": 0}, "target": "Bob",
                        "timeInSeconds": 30.0}],
        positions={"players": [p]})
    assert round_metrics(r)["deathAlignment"] == (1, 1)


def test_death_alignment_outside_the_window_does_not_count():
    r = _round(
        matchFeedback=[{"type": {"name": "Kill", "id": 0}, "target": "Bob",
                        "timeInSeconds": 30.0}],
        positions={"players": [_traced("Bob", 10.0, 45.0)]})
    assert round_metrics(r)["deathAlignment"] == (0, 1)


def test_unattributed_victim_leaves_the_denominator_alone():
    # run_eval_positions.py:41 `continue`s before counting: a kill whose
    # victim has no trace is out of the alignment denominator entirely, not
    # a miss within it.
    r = _round(matchFeedback=[{"type": {"name": "Kill", "id": 0},
                               "target": "Bob", "timeInSeconds": 30.0}],
               positions={"players": []})
    assert round_metrics(r)["deathAlignment"] == (0, 0)


def test_victim_with_an_empty_trace_is_also_out_of_the_denominator():
    r = _round(matchFeedback=[{"type": {"name": "Kill", "id": 0},
                               "target": "Bob", "timeInSeconds": 30.0}],
               positions={"players": [_traced("Bob")]})
    assert round_metrics(r)["deathAlignment"] == (0, 0)


def test_aggregate_sums_counts_not_percentages():
    # A 1-of-1 round and a 0-of-9 round is 10%, not the 50% that averaging
    # per-round percentages would give.
    a = {"killsAccounted": (1, 1)}
    b = {"killsAccounted": (0, 9)}
    assert aggregate([a, b])["killsAccounted"] == 10.0


def test_aggregate_reports_zero_denominator_as_zero():
    assert aggregate([{"killsAccounted": (0, 0)}])["killsAccounted"] == 0.0


def test_aggregate_counts_returns_the_raw_sums():
    a = {"killsAccounted": (1, 1)}
    b = {"killsAccounted": (0, 9)}
    assert aggregate_counts([a, b])["killsAccounted"] == (1, 10)


def test_aggregate_counts_sees_denominator_movement_the_ratio_hides():
    # 1 of 2 and 2 of 4 are the same 50%; only the raw counts reveal that
    # half the denominator went missing.
    before = aggregate_counts([{"killsAccounted": (2, 4)}])
    after = aggregate_counts([{"killsAccounted": (1, 2)}])
    assert before["killsAccounted"] != after["killsAccounted"]


def test_ray_metrics_count_attribution_and_links():
    rd = {"shotRays": [
        {"shooter": "A", "shotIndex": 0}, {"shooter": None, "shotIndex": None},
        {"shooter": "B", "shotIndex": None}]}
    m = round_metrics(rd)
    assert m["rayAttribution"] == (2, 3)
    assert m["rayShotLink"] == (1, 3)


def test_ray_handle_share_counts_link_attributions():
    rd = {"shotRays": [
        {"shooter": "A", "attribution": "handle", "shotIndex": None},
        {"shooter": "B", "attribution": "geometric", "shotIndex": None},
        {"shooter": None, "attribution": "geometric", "shotIndex": None}]}
    m = round_metrics(rd)
    assert m["rayAttribution"] == (2, 3)
    assert m["rayHandleShare"] == (1, 2)   # 1 handle of 2 attributed rays


def test_hit_link_is_linked_rays_over_hits():
    r = _round(hits=[{"victim": "A", "timeSecs": 1.0}, {"victim": "B", "timeSecs": 2.0}],
               shotRays=[{"shooter": "X", "hitIndex": 0, "hitLink": "geometric", "target": None},
                         {"shooter": "X", "hitIndex": None, "hitLink": None, "target": None}])
    assert round_metrics(r)["hitLink"] == (1, 2)


def test_ray_target_is_rays_with_a_target_over_rays():
    r = _round(shotRays=[{"shooter": "X", "target": {"player": "A", "missDeg": 1.0, "distanceM": 2.0}},
                         {"shooter": "X", "target": None}])
    assert round_metrics(r)["rayTarget"] == (1, 2)
