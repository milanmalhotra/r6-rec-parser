"""Regenerate recparser/cause_names.py's corpus-derived entries.

Admission rule (docs/specs/2026-08-12-kill-cause-ship-design.md): intersect the
resolved loadout item names of the killer across every appearance of a cause
id; admit only when that intersection is exactly one name and the id clears a
sample floor of 3+ appearances or 2+ distinct killers.

Intersection, not plurality voting. This mirrors the single-leftover
elimination already trusted for OPERATOR_GADGET_IDS - safe by construction
rather than statistical - and makes every known contamination case fail to
"no name" instead of to a wrong name:

  - a picked-up weapon empties the intersection            -> no name
  - IQ's AR33 (her primary decodes None corpus-wide) keeps
    her gadget and secondary in the intersection            -> no name
  - 70077334926, shared across unrelated loadouts           -> no name

Usage: venv\\Scripts\\python tools/research/derive_cause_names.py [root ...]
Prints an admitted table body and a rejection report. Does not write any file -
paste the body into recparser/cause_names.py deliberately.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.cause_names import CAUSE_ID_TO_NAME  # noqa: E402
from recparser.errors import RecParserError  # noqa: E402
from recparser.round import parse_round  # noqa: E402

# Pseudo-item that _loadout_to_dict appends for every defender. Left in, any
# defender-only cause id would intersect to {REINFORCEMENT} and be admitted
# under that name.
PSEUDO_ITEMS = {"REINFORCEMENT"}

MIN_APPEARANCES = 3
MIN_KILLERS = 2


def item_sets_by_cause(roots: list[Path]):
    """cause_id -> (list of killer item-name sets, set of killer names)."""
    sets = defaultdict(list)
    killers = defaultdict(set)
    rec_files = sorted(f for root in roots for f in root.rglob("*.rec"))
    print(f"scanning {len(rec_files)} .rec files under {len(roots)} root(s)")
    for i, f in enumerate(rec_files, 1):
        if i % 25 == 0:
            print(f"  {i}/{len(rec_files)}")
        try:
            rd = parse_round(f, strict=False)
        except RecParserError as e:
            print(f"  SKIP {f.name}: {e}")
            continue
        loadout_of = {lo["username"]: lo for lo in (rd.get("loadouts") or [])}
        for ev in (rd.get("matchFeedback") or []):
            if ev.get("type", {}).get("name") != "Kill":
                continue
            cause_id = (ev.get("cause") or {}).get("id")
            if not cause_id:
                continue
            lo = loadout_of.get(ev.get("username", ""))
            if lo is None:
                continue
            items = {g for g in (lo.get("gadgets") or []) if g} - PSEUDO_ITEMS
            if not items:
                continue
            sets[cause_id].append(items)
            killers[cause_id].add(ev["username"])
    return sets, killers


def main() -> int:
    if len(sys.argv) > 1:
        roots = [Path(a) for a in sys.argv[1:]]
    else:
        cfg = json.loads((Path(__file__).resolve().parents[2]
                          / "eval" / "roots.local.json").read_text())
        roots = [Path(r) for r in cfg["roots"]]

    sets, killers = item_sets_by_cause(roots)
    admitted, rejected = {}, []
    for cause_id, item_sets in sorted(sets.items()):
        common = set.intersection(*item_sets)
        n, k = len(item_sets), len(killers[cause_id])
        if len(common) != 1:
            rejected.append((cause_id, n, k,
                             f"intersection size {len(common)}: "
                             f"{sorted(common) if common else 'empty'}"))
            continue
        if n < MIN_APPEARANCES and k < MIN_KILLERS:
            rejected.append((cause_id, n, k, "below sample floor"))
            continue
        admitted[cause_id] = next(iter(common))

    print("\n=== admitted (paste into cause_names.py) ===")
    for cause_id, name in sorted(admitted.items()):
        gt = CAUSE_ID_TO_NAME.get(cause_id)
        flag = ""
        if gt and gt != name:
            flag = f"  # CONFLICTS WITH GT {gt!r} - investigate, do not paste"
        elif gt:
            flag = "  # agrees with GT"
        print(f"    {cause_id}: {name!r},{flag}")

    print(f"\n=== rejected ({len(rejected)}) ===")
    for cause_id, n, k, reason in rejected:
        print(f"    {cause_id}: {n} appearances, {k} killer(s) - {reason}")

    print(f"\nadmitted={len(admitted)} rejected={len(rejected)} "
          f"ids_seen={len(sets)}")
    conflicts = [c for c in admitted
                 if CAUSE_ID_TO_NAME.get(c) not in (None, admitted[c])]
    if conflicts:
        print(f"WARNING: {len(conflicts)} id(s) conflict with ground truth: "
              f"{conflicts}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
