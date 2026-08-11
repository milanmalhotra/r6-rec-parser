"""Scratch: kill-cause research phase A, step 5 - the exceptions.

Step 4 established f86cdd65 as the kill-cause item id (75/90 ids map to one
weapon name over every appearance). This step examines the rest:
  1. Full id -> best-covering slot:name table, flagging ids whose best cover
     is a GADGET slot (organic gadget kills!) or that have no full cover
     (candidates: melee, generic gadgets shared across loadout slots,
     ability kills, misattributed loadouts).
  2. Per-kill listing for every kill whose cause id is NOT a full-cover
     weapon id - file, killer, victim, headshot, killer loadout.
  3. Numeric-relation check: cause id vs the loadout GameID of the matched
     weapon (offset/shift arithmetic), in case the spaces are related.
Usage: scratch_kill_cause5.py [root ...]
Not committed as product code - throwaway research instrument.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.weapon_names import GAMEID_TO_WEAPON_NAME
from recparser.gadget_names import GAMEID_TO_GADGET_NAME

from scratch_kill_cause4 import MATCH_RE, parse_round_light

SLOTS = ("primary_weapon", "secondary_weapon", "operator_gadget",
         "secondary_gadget")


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
            except Exception:
                continue
            groups = defaultdict(list)
            for rec in kills:
                groups[(rec["username"], rec["target"])].append(rec)
            for (killer, victim), recs in groups.items():
                rec = min(recs, key=lambda r: r["offset"])
                rec["killer_loadout"] = loadout_of.get(killer)
                all_kills.append(rec)
    print(f"{len(all_kills)} deduped kills")

    id_cover = defaultdict(Counter)   # id -> slot:name -> count
    id_count = Counter()
    id_kills = defaultdict(list)
    for r in all_kills:
        v = r["props"].get("f86cdd65")
        if v in (None, 0):
            continue
        id_count[v] += 1
        id_kills[v].append(r)
        lo = r["killer_loadout"]
        if lo is None:
            continue
        for slot in SLOTS:
            nm = getattr(lo, slot)
            if nm:
                id_cover[v][f"{slot}:{nm}"] += 1

    weapon_ids, gadget_ids, uncovered_ids = {}, {}, {}
    for v, n in id_count.items():
        c = id_cover.get(v, Counter())
        top_name, top_n = c.most_common(1)[0] if c else ("(no loadout)", 0)
        full = top_n == n
        slot = top_name.split(":")[0]
        if full and slot in ("primary_weapon", "secondary_weapon"):
            weapon_ids[v] = (top_name, n)
        elif full:
            gadget_ids[v] = (top_name, n)
        else:
            uncovered_ids[v] = (top_name, top_n, n, c)

    print(f"\n{len(weapon_ids)} full-cover WEAPON ids, "
          f"{len(gadget_ids)} full-cover GADGET ids, "
          f"{len(uncovered_ids)} uncovered ids")

    print("\n--- full-cover GADGET-slot ids (organic gadget kills?) ---")
    for v, (name, n) in sorted(gadget_ids.items(), key=lambda kv: -kv[1][1]):
        hs = sum(r["headshot"] for r in id_kills[v])
        print(f"  id {v} x{n} (hs {hs}/{n}): {name}")
        for r in id_kills[v][:4]:
            print(f"      {r['file'].name} {r['username']} -> {r['target']}")

    print("\n--- uncovered ids (melee? generic? ability?) ---")
    for v, (top, top_n, n, c) in sorted(uncovered_ids.items(),
                                        key=lambda kv: -kv[1][2]):
        hs = sum(r["headshot"] for r in id_kills[v])
        alt = ", ".join(f"{k}:{cnt}" for k, cnt in c.most_common(5))
        print(f"  id {v} x{n} (hs {hs}/{n}) best {top} ({top_n}/{n})  [{alt}]")
        for r in id_kills[v][:6]:
            lo = r["killer_loadout"]
            lod = (f"p={lo.primary_weapon} s={lo.secondary_weapon} "
                   f"og={lo.operator_gadget} sg={lo.secondary_gadget}"
                   if lo else "no-loadout")
            print(f"      {r['file'].name} {r['username']} -> {r['target']} "
                  f"hs={r['headshot']}  [{lod}]")

    # numeric relation check: cause id vs matched weapon's loadout GameIDs
    print("\n--- numeric relation: cause id vs loadout GameIDs of same name ---")
    name_to_gids = defaultdict(set)
    for gid, nm in GAMEID_TO_WEAPON_NAME.items():
        name_to_gids[nm].add(gid)
    for gid, nm in GAMEID_TO_GADGET_NAME.items():
        name_to_gids[nm].add(gid)
    shown = 0
    for v, (top_name, n) in sorted(weapon_ids.items(), key=lambda kv: -kv[1][1]):
        nm = top_name.split(":", 1)[1]
        gids = name_to_gids.get(nm, set())
        if gids and shown < 10:
            diffs = sorted(gid - v for gid in gids)
            print(f"  {nm}: cause {v}  loadout gids {sorted(gids)}  "
                  f"diffs {diffs[:4]}")
            shown += 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
