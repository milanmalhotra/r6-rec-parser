"""Tier 1 structural invariants over serialized round output.

Every check takes a round dict from recparser/serialize.py's round_to_dict
and returns (invariant_name, detail) pairs. Pure: no file or replay access,
so each invariant is unit-testable against synthetic dicts.

Within-module properties are deliberately absent. `damage` is defined as
hp_before - hp_after and `isKill` as hp_after == 0 with a known shooter, so
asserting either cannot fail. What ships here is cross-cutting only: the
defects this project actually shipped were visible only when two modules
were read together.
"""

import math
from collections import Counter


def _roster(round_d: dict) -> set[str]:
    return {p["username"] for p in round_d.get("players", []) if p.get("username")}


def check_referential_integrity(round_d: dict) -> list[tuple[str, str]]:
    """Every username mentioned anywhere resolves to a roster player.

    A null name is an honest unknown (an unattributed shooter), not a
    dangling reference, so only non-empty names are checked.
    """
    roster = _roster(round_d)
    out: list[tuple[str, str]] = []

    def check(name, invariant: str, detail: str) -> None:
        if name and name not in roster:
            out.append((invariant, detail))

    for h in round_d.get("hits") or []:
        t = h.get("timeSecs")
        check(h.get("shooter"), "hit.shooter-not-in-roster",
              f"hit shooter={h.get('shooter')!r} t={t}")
        check(h.get("victim"), "hit.victim-not-in-roster",
              f"hit victim={h.get('victim')!r} t={t}")

    for s in round_d.get("shots") or []:
        t = s.get("timeSecs")
        check(s.get("shooter"), "shot.shooter-not-in-roster",
              f"shot shooter={s.get('shooter')!r} t={t}")
        hit = s.get("hit")
        if hit:
            check(hit.get("victim"), "shot.hit-victim-not-in-roster",
                  f"shot hit victim={hit.get('victim')!r} t={t}")

    for lo in round_d.get("loadouts") or []:
        check(lo.get("username"), "loadout.username-not-in-roster",
              f"loadout username={lo.get('username')!r}")

    for pp in (round_d.get("positions") or {}).get("players") or []:
        check(pp.get("username"), "positions.username-not-in-roster",
              f"positions username={pp.get('username')!r}")

    return out


def check_loadout_uniqueness(round_d: dict) -> list[tuple[str, str]]:
    """A player carries one loadout per round."""
    counts = Counter(lo.get("username") for lo in round_d.get("loadouts") or []
                     if lo.get("username"))
    return [("loadout.duplicate", f"{name!r} has {n} loadouts in one round")
            for name, n in sorted(counts.items()) if n > 1]


def check_death_uniqueness(round_d: dict) -> list[tuple[str, str]]:
    """A player dies at most once per round.

    Sourced from the kill feed, not hits: a DBNO down is a hit with hpAfter 0
    and never a Kill event, so reading hits would flag every down, revive,
    die sequence. A Kill with no resolved target is a coverage gap, not a
    structural violation, and is skipped.
    """
    counts = Counter(
        u.get("target") for u in round_d.get("matchFeedback") or []
        if u.get("type", {}).get("name") == "Kill" and u.get("target"))
    return [("kill.duplicate-victim",
             f"{name!r} is the victim of {n} kill-feed events in one round")
            for name, n in sorted(counts.items()) if n > 1]


def check_team_consistency(round_d: dict) -> list[tuple[str, str]]:
    """Exactly one winner, disjoint roles, and winCondition on the winner.

    The last clause is the one that matters: a win condition belonging to the
    losing team is invisible to every individual decoder and only shows up
    when teams and conditions are read together.
    """
    teams = round_d.get("teams") or []
    out: list[tuple[str, str]] = []

    if len(teams) != 2:
        out.append(("team.count", f"{len(teams)} teams, expected 2"))

    winners = [t for t in teams if t.get("won")]
    if len(winners) != 1:
        out.append(("team.winner-count",
                    f"{len(winners)} winning teams, expected exactly 1"))

    roles = [t.get("role") for t in teams if t.get("role")]
    if len(roles) == 2 and roles[0] == roles[1]:
        out.append(("team.role-collision", f"both teams are {roles[0]!r}"))

    for t in teams:
        if t.get("winCondition") and not t.get("won"):
            out.append(("team.wincondition-on-loser",
                        f"team {t.get('name')!r} did not win but carries "
                        f"winCondition={t['winCondition']!r}"))

    return out


def check_shot_kill_agreement(round_d: dict) -> list[tuple[str, str]]:
    """A shot recorded as fatal has a matching kill-feed victim."""
    victims = {u.get("target") for u in round_d.get("matchFeedback") or []
               if u.get("type", {}).get("name") == "Kill" and u.get("target")}
    out: list[tuple[str, str]] = []
    for s in round_d.get("shots") or []:
        hit = s.get("hit")
        if not hit or not hit.get("isKill"):
            continue
        victim = hit.get("victim")
        if victim and victim not in victims:
            out.append(("shot.kill-without-killfeed",
                        f"shot at t={s.get('timeSecs')} records {victim!r} "
                        f"killed, but no Kill event names them"))
    return out


RAY_SENTINEL_M = 150.0
RAY_ATTRIBUTIONS = ("handle", "geometric")
RAY_REASONS = (None, "no_trace_match", "ambiguous_origin", "unnamed_owner")
RAY_HIT_LINKS = {"geometric", "time-only"}
RAY_TARGET_WINDOW_DEG = 20.0


def check_shot_rays(round_d: dict) -> list[tuple[str, str]]:
    """Structural sanity of shotRays and its link into shots[]."""
    out: list[tuple[str, str]] = []
    rays = round_d.get("shotRays") or []
    shots = round_d.get("shots") or []
    hits = round_d.get("hits") or []
    roster = _roster(round_d)
    seen_hits: set[int] = set()
    prev_t = None
    for i, r in enumerate(rays):
        t = r.get("timeSecs")
        if prev_t is not None and t is not None and t > prev_t:
            out.append(("ray.unsorted", f"ray {i} at t={t} follows t={prev_t}"))
        prev_t = t
        d = r.get("direction") or []
        if len(d) != 3 or abs(math.sqrt(sum(v * v for v in d)) - 1.0) > 1e-3:
            out.append(("ray.direction-not-unit", f"ray {i} direction {d}"))
        o = r.get("origin") or []
        if len(o) != 3 or not all(math.isfinite(v) for v in o):
            out.append(("ray.origin-not-finite", f"ray {i} origin {o}"))
        rng = r.get("rangeM")
        if rng is not None and rng >= RAY_SENTINEL_M:
            out.append(("ray.range-is-sentinel", f"ray {i} rangeM {rng}"))
        idx = r.get("shotIndex")
        if idx is not None:
            if idx < 0 or idx >= len(shots) or shots[idx].get("shooter") != r.get("shooter"):
                out.append(("ray.shot-index-shooter-mismatch",
                            f"ray {i} shooter {r.get('shooter')!r} -> shots[{idx}]"))
        if r.get("attribution") not in RAY_ATTRIBUTIONS:
            out.append(("ray.bad-attribution", f"ray {i} attribution {r.get('attribution')!r}"))
        if r.get("shooterUnknownReason") not in RAY_REASONS:
            out.append(("ray.bad-unknown-reason", f"ray {i} reason {r.get('shooterUnknownReason')!r}"))
        if r.get("attribution") == "handle" and not r.get("shooter"):
            out.append(("ray.handle-without-shooter", f"ray {i} handle attribution with no shooter"))
        hi, link = r.get("hitIndex"), r.get("hitLink")
        if (hi is None) != (link is None):
            out.append(("ray.hit-link-mismatch", f"ray {i} hitIndex {hi!r} hitLink {link!r}"))
        if link is not None and link not in RAY_HIT_LINKS:
            out.append(("ray.bad-hit-link", f"ray {i} hitLink {link!r}"))
        tgt = r.get("target")
        if hi is not None:
            if hi < 0 or hi >= len(hits):
                out.append(("ray.hit-index-out-of-range", f"ray {i} hitIndex {hi} of {len(hits)} hits"))
            else:
                if hi in seen_hits:
                    out.append(("ray.hit-index-repeated", f"ray {i} hitIndex {hi} claimed twice"))
                seen_hits.add(hi)
                # find_targets sets the victim, so this guards the serializer's shape, it measures nothing
                if link == "geometric" and (tgt is None or tgt.get("player") != hits[hi].get("victim")):
                    out.append(("ray.geometric-link-target-mismatch",
                                f"ray {i} target {tgt!r} but hits[{hi}] victim {hits[hi].get('victim')!r}"))
        if tgt is not None:
            if tgt.get("missDeg") is None or tgt["missDeg"] > RAY_TARGET_WINDOW_DEG:
                out.append(("ray.target-outside-window", f"ray {i} target {tgt!r}"))
            if tgt.get("player") not in roster:
                out.append(("ray.target-not-in-roster", f"ray {i} target {tgt!r}"))
    return out


BOMB_TIMER_S = 45.0   # a defuser plant restarts the round clock at 45 s


def check_positions_lean(round_d: dict) -> list[tuple[str, str]]:
    """Structural sanity of positions.players[].lean. Timestamps count down
    like trace/yaw, and like them restart at a defuser plant, so an upward
    step is allowed only in a round with a plant and only to a value inside
    the bomb timer."""
    out: list[tuple[str, str]] = []
    planted = any((u.get("type") or {}).get("name") == "DefuserPlantComplete"
                  for u in round_d.get("matchFeedback") or [])
    for p in (round_d.get("positions") or {}).get("players", []):
        lean = p.get("lean") or []
        prev_t = None
        for i, e in enumerate(lean):
            if not (isinstance(e, list) and len(e) == 2):
                out.append(("lean.bad-shape", f"{p.get('username')} entry {i}: {e!r}"))
                continue
            t, side = e
            if not isinstance(side, int) or isinstance(side, bool) or side not in (-1, 0, 1):
                out.append(("lean.bad-side", f"{p.get('username')} entry {i} side {side!r}"))
            if prev_t is not None and t > prev_t and not (planted and t <= BOMB_TIMER_S):
                out.append(("lean.unsorted", f"{p.get('username')} entry {i} at t={t} follows t={prev_t}"))
            prev_t = t
    return out


PITCH_CLAMP_DEG = 75.0    # engine vertical aim limit, measured independently
PITCH_CLAMP_TOL = 0.001   # from the ray channel (phase 5) and the per-tick
                          # field (findings s16); they agree to 0.00 median


def check_positions_pitch(round_d: dict) -> list[tuple[str, str]]:
    """Structural sanity of positions.players[].pitch. Degrees, positive up,
    bounded by the engine clamp. Timestamps count down like trace/yaw/lean,
    and like them restart at a defuser plant, so an upward step is allowed
    only in a round with a plant and only inside the bomb timer."""
    out: list[tuple[str, str]] = []
    planted = any((u.get("type") or {}).get("name") == "DefuserPlantComplete"
                  for u in round_d.get("matchFeedback") or [])
    for p in (round_d.get("positions") or {}).get("players", []):
        prev_t = None
        for i, e in enumerate(p.get("pitch") or []):
            if not (isinstance(e, list) and len(e) == 2):
                out.append(("pitch.bad-shape", f"{p.get('username')} entry {i}: {e!r}"))
                continue
            t, deg = e
            if isinstance(deg, bool) or not isinstance(deg, (int, float)):
                out.append(("pitch.bad-value", f"{p.get('username')} entry {i} pitch {deg!r}"))
            elif abs(deg) > PITCH_CLAMP_DEG + PITCH_CLAMP_TOL:
                out.append(("pitch.out-of-clamp", f"{p.get('username')} entry {i} pitch {deg}"))
            if prev_t is not None and t > prev_t and not (planted and t <= BOMB_TIMER_S):
                out.append(("pitch.unsorted", f"{p.get('username')} entry {i} at t={t} follows t={prev_t}"))
            prev_t = t
    return out


ALL_CHECKS = (
    check_referential_integrity,
    check_loadout_uniqueness,
    check_death_uniqueness,
    check_team_consistency,
    check_shot_kill_agreement,
    check_shot_rays,
    check_positions_lean,
    check_positions_pitch,
)


def check_round(round_d: dict) -> list[tuple[str, str]]:
    """Every Tier 1 invariant, concatenated."""
    out: list[tuple[str, str]] = []
    for check in ALL_CHECKS:
        out.extend(check(round_d))
    return out
