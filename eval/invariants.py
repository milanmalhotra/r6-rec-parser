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
