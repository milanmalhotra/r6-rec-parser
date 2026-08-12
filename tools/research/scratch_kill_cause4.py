"""Scratch: kill-cause research phase A, step 4 - loadout join + match-level
ownership.

Step 3: 82d816b6 killer-owned round-constant; f86cdd65 killer-owned, varies
for 6% of multi-kill killers (candidate cause-item id); 419d9dd7 varies per
kill (candidate victim-side id). Files are per-round, so this step:
  1. Groups rounds into matches (strip -RNN) and re-runs ownership at match
     level (victims die once per round but many times per match).
  2. Decodes each round's loadouts (player/atk_op_swap/loadout_spawn
     listeners + derive_loadout_attribution, lenient) and tests whether each
     f86cdd65 / 82d816b6 / 419d9dd7 value maps consistently to one weapon
     name or operator across its killers/victims.
Usage: scratch_kill_cause4.py [root ...]
Not committed as product code - throwaway research instrument.
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.combat import CombatState, read_loadout_spawn
from recparser.container import decompress_stream, read_header_magic
from recparser.errors import EndOfStream, StreamError
from recparser.events import (
    RoundState, read_atk_op_swap, read_player,
)
from recparser.header import read_header
from recparser.ids import OPERATORS
from recparser.round import derive_loadout_attribution
from recparser.scan import scan
from recparser.stream import ByteReader

from scratch_kill_cause2 import (
    FEEDBACK_SIG, parse_kill_record, parse_tail_props,
)

LISTENERS = [
    ("player", bytes.fromhex("2207949bdc"), read_player),
    ("atk_op_swap", bytes.fromhex("22a9260be4"), read_atk_op_swap),
    ("loadout_spawn", bytes.fromhex("617385fe"), read_loadout_spawn),
]

MATCH_RE = re.compile(r"-R\d+\.rec$")


def parse_round_light(f: Path):
    """Header + players + loadouts + raw kill records. No hits/positions."""
    data = f.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    st = RoundState(header=header)
    st.combat = CombatState()
    hits = scan(stream, [sig for _, sig, _ in LISTENERS])
    for h in hits:
        _, _, listener = LISTENERS[h.pattern_index]
        try:
            listener(ByteReader(stream, h.offset), st)
        except (EndOfStream, StreamError):
            continue
    errors: list[dict] = []
    derive_loadout_attribution(st, False, errors)
    loadout_of = {lo.username: lo for lo in st.combat.loadouts}
    operator_of = {p.username: p.operator for p in st.header.players}
    kills = []
    start = 0
    while (i := stream.find(FEEDBACK_SIG, start)) != -1:
        start = i + 1
        rec = parse_kill_record(stream, i)
        if rec and rec["kind"] == "kill":
            props, _ = parse_tail_props(rec["tail"])
            rec["props"] = {h2: v for h2, t, v in props}
            rec["file"] = f
            kills.append(rec)
    return kills, loadout_of, operator_of


def main():
    args = sys.argv[1:]
    if args:
        roots = [Path(a) for a in args]
    else:
        cfg = json.loads(
            (Path(__file__).resolve().parents[2] / "eval" / "roots.local.json")
            .read_text())
        roots = [Path(r) for r in cfg["roots"]]

    all_kills = []
    for root in roots:
        if not root.is_dir():
            continue
        for f in sorted(root.rglob("*.rec")):
            try:
                kills, loadout_of, operator_of = parse_round_light(f)
            except Exception as e:
                print(f"  SKIP {f.name}: {type(e).__name__}: {e}")
                continue
            match_key = MATCH_RE.sub("", str(f))
            groups = defaultdict(list)
            for rec in kills:
                groups[(rec["username"], rec["target"])].append(rec)
            for (killer, victim), recs in groups.items():
                rec = min(recs, key=lambda r: r["offset"])
                rec["match"] = match_key
                rec["killer_loadout"] = loadout_of.get(killer)
                rec["victim_loadout"] = loadout_of.get(victim)
                rec["killer_op"] = operator_of.get(killer)
                rec["victim_op"] = operator_of.get(victim)
                all_kills.append(rec)
    print(f"{len(all_kills)} deduped kills with loadout context")

    # --- match-level ownership ---
    for field in ("f86cdd65", "419d9dd7", "82d816b6"):
        by_k = defaultdict(set)
        by_v = defaultdict(set)
        for r in all_kills:
            v = r["props"].get(field)
            if v in (None, 0):
                continue
            by_k[(r["match"], r["username"])].add(v)
            by_v[(r["match"], r["target"])].add(v)
        def frac_multi(d):
            multi = sum(1 for s in d.values() if len(s) > 1)
            elig = len(d)
            return f"{multi}/{elig} ({100*multi/max(1,elig):.0f}%)"
        print(f"\n{field}: match-level >1-distinct-value  "
              f"per killer {frac_multi(by_k)}  per victim {frac_multi(by_v)}")

    # --- weapon-name consistency join ---
    def name_join(field, side):
        id_to_names = defaultdict(Counter)
        id_to_ops = defaultdict(Counter)
        for r in all_kills:
            v = r["props"].get(field)
            lo = r[f"{side}_loadout"]
            op = r[f"{side}_op"]
            if v in (None, 0):
                continue
            if lo is not None:
                for slot in ("primary_weapon", "secondary_weapon",
                             "operator_gadget", "secondary_gadget"):
                    nm = getattr(lo, slot)
                    if nm:
                        id_to_names[v][f"{slot}:{nm}"] += 1
            if op:
                id_to_ops[v][OPERATORS.get(op, op)] += 1
        # consistency: for each id, does ONE slot:name cover all its kills?
        consistent = 0
        total = 0
        details = []
        for v, c in id_to_names.items():
            n_kills = max(c.values())
            appearances = sum(1 for r in all_kills if r["props"].get(field) == v)
            total += 1
            top_name, top_n = c.most_common(1)[0]
            if top_n == appearances:
                consistent += 1
            details.append((appearances, v, top_name, top_n, c))
        details.sort(reverse=True)
        print(f"\n--- {field} vs {side} loadout: {consistent}/{total} ids have "
              f"one slot:name covering every appearance ---")
        for appearances, v, top_name, top_n, c in details[:15]:
            alt = ", ".join(f"{k}:{n}" for k, n in c.most_common(4))
            print(f"  id {v} x{appearances}: top {top_name} ({top_n})  [{alt}]")
        # operator consistency
        op_consistent = sum(
            1 for v, c in id_to_ops.items()
            if len(c) == 1
        )
        print(f"  operator-consistency: {op_consistent}/{len(id_to_ops)} ids "
              f"map to exactly one {side} operator")

    name_join("f86cdd65", "killer")
    name_join("82d816b6", "killer")
    name_join("419d9dd7", "victim")
    return 0


if __name__ == "__main__":
    sys.exit(main())
