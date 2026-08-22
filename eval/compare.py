"""Field-by-field diff of a recparser round against an r6-dissect reference round."""
from collections import Counter


def _scalar_checks(ours: dict, ref: dict) -> list[tuple[str, object, object]]:
    return [
        ("matchID", ours.get("matchID"), ref.get("matchID")),
        ("map.name", ours.get("map", {}).get("name"), ref.get("map", {}).get("name")),
        ("gamemode.name", ours.get("gamemode", {}).get("name"),
         ref.get("gamemode", {}).get("name")),
        ("matchType.name", ours.get("matchType", {}).get("name"),
         ref.get("matchType", {}).get("name")),
        ("roundNumber", ours.get("roundNumber"), ref.get("roundNumber")),
        ("roundsPerMatch", ours.get("roundsPerMatch"), ref.get("roundsPerMatch")),
        ("timestamp", ours.get("timestamp"), ref.get("timestamp")),
    ]


def _feed_multiset(round_d: dict) -> Counter:
    out = Counter()
    for f in (round_d.get("matchFeedback") or []):
        name = f.get("type", {}).get("name")
        if name in ("Kill", "Death"):
            out[(name, f.get("username", ""), f.get("target", ""),
                 f.get("headshot"))] += 1
    return out


def compare_round(ours: dict, ref: dict) -> tuple[float, float, list[tuple[str, str]]]:
    points = 0.0
    possible = 0.0
    # (field, detail) rather than a preformatted line: eval/run_eval.py needs the
    # field to key triage entries on. See docs/specs/2026-08-12-differential-eval-gate-design.md.
    mismatches: list[tuple[str, str]] = []

    for name, a, b in _scalar_checks(ours, ref):
        possible += 1
        if a == b:
            points += 1
        else:
            mismatches.append((name, f"ours={a!r} ref={b!r}"))

    for i in range(2):
        ot = (ours.get("teams") or [{}, {}])[i]
        rt = (ref.get("teams") or [{}, {}])[i]
        # winCondition went uncovered for a long time, which is how an
        # attacker win condition sat on the defending team in every plant
        # round without the gate noticing.
        for key in ("score", "startingScore", "won", "role", "winCondition"):
            possible += 1
            if ot.get(key) == rt.get(key):
                points += 1
            else:
                mismatches.append((f"teams[{i}].{key}",
                                   f"ours={ot.get(key)!r} ref={rt.get(key)!r}"))

    op = {p["username"]: p for p in ours.get("players", [])}
    rp = {p["username"]: p for p in ref.get("players", [])}
    possible += 1
    if set(op) == set(rp):
        points += 1
    else:
        mismatches.append(("players",
                           f"ours-only={sorted(set(op) - set(rp))} "
                           f"ref-only={sorted(set(rp) - set(op))}"))
    for name in sorted(set(op) & set(rp)):
        for field, getter in (("operator", lambda p: p.get("operator", {}).get("name")),
                              ("teamIndex", lambda p: p.get("teamIndex"))):
            possible += 1
            if getter(op[name]) == getter(rp[name]):
                points += 1
            else:
                # Username goes in the detail, not the field: all operator
                # mismatches must share one field name so triage can group them.
                mismatches.append((f"player.{field}",
                                   f"player={name!r} ours={getter(op[name])!r} "
                                   f"ref={getter(rp[name])!r}"))

    ours_feed, ref_feed = _feed_multiset(ours), _feed_multiset(ref)
    if not ours_feed and not ref_feed:
        possible += 1
        points += 1
    else:
        inter = sum((ours_feed & ref_feed).values())
        top = max(sum(ours_feed.values()), sum(ref_feed.values()))
        possible += top
        points += inter
        if inter != top:
            missing = ref_feed - ours_feed
            extra = ours_feed - ref_feed
            mismatches.append(("feedback",
                               f"missing={sorted(missing)} extra={sorted(extra)}"))

    return points, possible, mismatches
