"""Explained-parity comparators: our combat output vs r6data slim references.

Scoring invariant: ONE mismatch string == ONE lost point, so triage entries
(eval/mismatch-triage.json) can adjust scores per-entry. r6data references
players by playerIndex; map through the ref round's players before comparing.
Position fields (manifest knownBadFields) are never compared here by
construction — comparators only read the fields listed in the keys below.
"""
from collections import Counter


def index_to_name(ref_round: dict) -> dict[int, str]:
    return {p["playerIndex"]: p["username"] for p in ref_round.get("players") or []}


def _hit_key(shooter: str, victim: str, h: dict) -> tuple:
    return (shooter, victim, h.get("damage"), bool(h.get("isKill")),
            bool(h.get("isDBNO")), bool(h.get("headshot")))


def compare_hits(ours: list[dict], ref: list[dict], idx2name: dict[int, str],
                 time_tol: float = 0.5) -> tuple[float, float, list[str]]:
    points = possible = 0.0
    mismatches: list[str] = []
    our_groups: dict[tuple, list[dict]] = {}
    for h in ours:
        our_groups.setdefault(_hit_key(h.get("shooter", ""), h.get("victim", ""), h), []).append(h)
    ref_groups: dict[tuple, list[dict]] = {}
    for h in ref:
        key = _hit_key(idx2name.get(h.get("shooterIndex"), "?"),
                       idx2name.get(h.get("victimIndex"), "?"), h)
        ref_groups.setdefault(key, []).append(h)
    if not ours and not ref:
        return 1.0, 1.0, []
    for key in set(our_groups) | set(ref_groups):
        og = sorted(our_groups.get(key, []), key=lambda h: h.get("hitTimeSecs", 0.0))
        rg = sorted(ref_groups.get(key, []), key=lambda h: h.get("hitTimeSecs", 0.0))
        for our_h, ref_h in zip(og, rg):
            possible += 2  # identity + time
            points += 1
            dt = abs(our_h.get("hitTimeSecs", 0.0) - ref_h.get("hitTimeSecs", 0.0))
            if dt <= time_tol:
                points += 1
            else:
                mismatches.append(f"hit {key}: time off by {dt:.2f}s")
        for extra in og[len(rg):]:
            possible += 1
            mismatches.append(f"hit extra (ours only): {key} t={extra.get('hitTimeSecs')}")
        for missing in rg[len(og):]:
            possible += 1
            mismatches.append(f"hit missing (ref only): {key} t={missing.get('hitTimeSecs')}")
    return points, possible, mismatches


def compare_shots(ours: list[dict], ref: list[dict], idx2name: dict[int, str],
                  time_tol: float = 0.5) -> tuple[float, float, list[str]]:
    points = possible = 0.0
    mismatches: list[str] = []
    our_counts = Counter(s.get("shooter", "") for s in ours)
    ref_counts = Counter(idx2name.get(s.get("playerIndex"), "?") for s in ref)
    if not ours and not ref:
        return 1.0, 1.0, []
    for name in set(our_counts) | set(ref_counts):
        a, b = our_counts[name], ref_counts[name]
        possible += max(a, b)
        points += min(a, b)
        if a != b:
            mismatches.extend([f"shots count {name}: ours={a} ref={b}"] * abs(a - b))
    our_by_seq = {s.get("seq"): s for s in ours if s.get("seq") is not None}
    for r in ref:
        s = our_by_seq.get(r.get("seq"))
        possible += 1
        if s is None:
            mismatches.append(f"shot seq={r.get('seq')}: unmatched (ref only)")
            continue
        dt = abs(s.get("timeSecs", 0.0) - r.get("timeInSeconds", 0.0))
        aim_ok = (abs(s.get("yaw", 0.0) - r.get("yaw", 0.0)) <= 0.01
                  and abs(s.get("pitch", 0.0) - r.get("pitch", 0.0)) <= 0.01)
        if dt <= time_tol and aim_ok:
            points += 1
        else:
            mismatches.append(f"shot seq={r.get('seq')}: dt={dt:.2f}s aim_ok={aim_ok}")
    return points, possible, mismatches


_LOADOUT_FIELDS = ("operator", "primaryWeapon", "secondaryWeapon")
_REF_LOADOUT_FIELDS = {"operator": "operatorName", "primaryWeapon": "primaryWeapon",
                       "secondaryWeapon": "secondaryWeapon"}


def compare_loadouts(ours: list[dict], ref: list[dict],
                     idx2name: dict[int, str]) -> tuple[float, float, list[str]]:
    points = possible = 0.0
    mismatches: list[str] = []
    our_by_name = {lo.get("username", ""): lo for lo in ours}
    ref_by_name = {idx2name.get(lo.get("playerIndex"), "?"): lo for lo in ref}
    if not ours and not ref:
        return 1.0, 1.0, []
    for name in set(our_by_name) | set(ref_by_name):
        o, r = our_by_name.get(name), ref_by_name.get(name)
        if o is None or r is None:
            possible += 1
            side = "ref only" if o is None else "ours only"
            mismatches.append(f"loadout {name}: {side}")
            continue
        for f in _LOADOUT_FIELDS:
            possible += 1
            a, b = o.get(f), r.get(_REF_LOADOUT_FIELDS[f])
            if f == "operator" and isinstance(a, dict):
                a = a.get("name")
            if a == b:
                points += 1
            else:
                mismatches.append(f"loadout {name} {f}: ours={a!r} ref={b!r}")
        possible += 1
        # Strips any r6data-unresolved raw-hex leak (currently only ever
        # MeleeWeapon, which we permanently never emit) - widens to any
        # other slot r6data can't resolve either, which is fine: neither
        # side can meaningfully compare a slot neither of us resolved.
        ref_gadgets = [g for g in (r.get("gadgets") or []) if not g.startswith("0x")]
        if sorted(o.get("gadgets") or []) == sorted(ref_gadgets):
            points += 1
        else:
            mismatches.append(f"loadout {name} gadgets: ours={sorted(o.get('gadgets') or [])} "
                              f"ref={sorted(ref_gadgets)}")
    return points, possible, mismatches


def apply_triage(mismatches: list[dict], triage_entries: list[dict]) -> dict:
    def key(e: dict) -> tuple:
        return (e.get("matchId"), e.get("round"), e.get("field"), e.get("detail"))

    verdicts = {key(t): t.get("verdict") for t in triage_entries}
    out = {"r6dataBug": 0, "oursBug": 0, "unexplained": []}
    for m in mismatches:
        v = verdicts.get(key(m))
        if v == "r6data-bug":
            out["r6dataBug"] += 1
        elif v == "ours-bug":
            out["oursBug"] += 1
        else:
            out["unexplained"].append(m)
    return out
