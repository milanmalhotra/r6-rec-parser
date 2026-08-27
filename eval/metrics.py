"""Tier 2 coverage metrics: how much of reality the parser currently explains.

Each metric is carried as a (numerator, denominator) pair per round so that
aggregation sums counts. Averaging per-round percentages would weight a
two-kill round the same as a ten-kill round.

These are not correctness checks. A metric below 100% is a known limit of
the decode, which is why they gate against a ratcheted floor rather than
against zero.
"""

DEATH_ALIGN_S = 1.0

METRIC_NAMES = ("killsAccounted", "causeExtraction", "causeResolution",
                "loadoutAttribution", "shotAttribution", "positionAttribution",
                "deathAlignment", "rayAttribution", "rayShotLink",
                "rayHandleShare", "hitLink", "rayTarget")


def _kills(round_d: dict) -> list[dict]:
    return [u for u in round_d.get("matchFeedback") or []
            if u.get("type", {}).get("name") == "Kill"]


def round_metrics(round_d: dict) -> dict[str, tuple[int, int]]:
    kills = _kills(round_d)
    fatal_victims = {h.get("victim") for h in round_d.get("hits") or []
                     if h.get("isKill") and h.get("victim")}
    pp = (round_d.get("positions") or {}).get("players") or []
    by_name = {p["username"]: p for p in pp if p.get("username")}
    roster = [p["username"] for p in round_d.get("players") or []
              if p.get("username")]
    loadout_names = {lo.get("username") for lo in round_d.get("loadouts") or []
                     if lo.get("username")}
    shots = round_d.get("shots") or []
    hits = round_d.get("hits") or []
    rays = round_d.get("shotRays") or []
    attributed = [r for r in rays if r.get("shooter")]

    accounted = sum(1 for k in kills
                    if k.get("target") and k["target"] in fatal_victims)
    extracted = sum(1 for k in kills if (k.get("cause") or {}).get("id"))
    resolved = sum(1 for k in kills if (k.get("cause") or {}).get("name"))

    # Alignment reads the last trace timestamp, not the `death` field, and a
    # victim with no trace falls outside the denominator rather than counting
    # as a miss inside it.
    aligned = alignable = 0
    for k in kills:
        victim = by_name.get(k.get("target", ""))
        t = k.get("timeInSeconds")
        if victim is None or not victim.get("trace") or t is None:
            continue
        alignable += 1
        if abs(victim["trace"][-1][0] - t) <= DEATH_ALIGN_S:
            aligned += 1

    return {
        "killsAccounted": (accounted, len(kills)),
        "causeExtraction": (extracted, len(kills)),
        "causeResolution": (resolved, len(kills)),
        "loadoutAttribution": (sum(1 for n in roster if n in loadout_names),
                               len(roster)),
        "shotAttribution": (sum(1 for s in shots if s.get("shooter")),
                            len(shots)),
        "positionAttribution": (sum(1 for p in pp if p.get("username")),
                                len(roster)),
        "deathAlignment": (aligned, alignable),
        "rayAttribution": (sum(1 for r in rays if r.get("shooter")), len(rays)),
        "rayShotLink": (sum(1 for r in rays if r.get("shotIndex") is not None),
                        len(rays)),
        "rayHandleShare": (sum(1 for r in attributed if r.get("attribution") == "handle"),
                           len(attributed)),
        "hitLink": (sum(1 for r in rays if r.get("hitIndex") is not None), len(hits)),
        "rayTarget": (sum(1 for r in rays if r.get("target") is not None), len(rays)),
    }


def aggregate_counts(per_round: list[dict[str, tuple[int, int]]]
                     ) -> dict[str, tuple[int, int]]:
    """Summed (numerator, denominator) per metric, before division.

    Recorded alongside the percentages because a ratio alone hides
    denominator movement: dropping hard cases out of a denominator raises
    the percentage while both raw counts fall.
    """
    return {name: (sum(r.get(name, (0, 0))[0] for r in per_round),
                   sum(r.get(name, (0, 0))[1] for r in per_round))
            for name in METRIC_NAMES}


def aggregate(per_round: list[dict[str, tuple[int, int]]]) -> dict[str, float]:
    """Sum counts across rounds, then divide. Never averages percentages."""
    return {name: round(100 * num / den, 2) if den else 0.0
            for name, (num, den) in aggregate_counts(per_round).items()}
