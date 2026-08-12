"""Scratch: kill-cause research phase A, step 3 - identity correlation.

Step 2 found 12-14 continuation props after the headshot byte. This step
tests ownership hypotheses on the three big-ID fields:
  f86cdd65 (u64, never 0)  - follows killer? varies per kill for one killer?
  419d9dd7 (u64, 0 in ~22%) - follows killer?
  82d816b6 (u64, 0 in ~22%) - follows victim?
plus duplicate-record behavior (same (file,killer,victim) group): which
fields change across retransmissions (b592028f, 0548b241, 10ec1922)?
Finally, per-killer f86cdd65 value counts vs that killer's kill count -
if one killer shows multiple values, the field varies by something per-kill
(candidate: the weapon/gadget used).
Usage: scratch_kill_cause3.py [root ...]
Not committed as product code - throwaway research instrument.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scratch_kill_cause2 import (
    FEEDBACK_SIG, load_stream_and_header, parse_kill_record, parse_tail_props,
)


def collect(roots):
    kills = []
    for root in roots:
        if not root.is_dir():
            continue
        for f in sorted(root.rglob("*.rec")):
            try:
                stream, header = load_stream_and_header(f)
            except Exception:
                continue
            start = 0
            while (i := stream.find(FEEDBACK_SIG, start)) != -1:
                start = i + 1
                rec = parse_kill_record(stream, i)
                if rec and rec["kind"] == "kill":
                    rec["file"] = f
                    props, _ = parse_tail_props(rec["tail"])
                    rec["props"] = {h: v for h, t, v in props}
                    kills.append(rec)
    return kills


def main():
    args = sys.argv[1:]
    if args:
        roots = [Path(a) for a in args]
    else:
        cfg = json.loads(
            (Path(__file__).resolve().parents[2] / "eval" / "roots.local.json")
            .read_text())
        roots = [Path(r) for r in cfg["roots"]]
    kills = collect(roots)
    print(f"{len(kills)} raw kill records")

    # --- dedup groups: same (file, killer, victim) = retransmissions of one kill
    groups = defaultdict(list)
    for rec in kills:
        groups[(rec["file"], rec["username"], rec["target"])].append(rec)
    sizes = Counter(len(v) for v in groups.values())
    print(f"{len(groups)} unique (file,killer,victim) kills; "
          f"dup-count histogram: {dict(sorted(sizes.items()))}")

    # which props differ across duplicates of the same kill?
    diff_fields = Counter()
    for recs in groups.values():
        if len(recs) < 2:
            continue
        keys = set()
        for r in recs:
            keys.update(r["props"].keys())
        for k in keys:
            vals = {r["props"].get(k) for r in recs}
            if len(vals) > 1:
                diff_fields[k] += 1
        if len({r["headshot"] for r in recs}) > 1:
            diff_fields["headshot_byte"] += 1
    print(f"\nprops that differ across duplicates of the same kill "
          f"(groups affected): {dict(diff_fields.most_common())}")

    # --- ownership tests on deduped kills (take FIRST record per group,
    #     mirroring the Go dedup rule)
    first = [min(recs, key=lambda r: r["offset"]) for recs in groups.values()]

    def ownership(field):
        by_killer = defaultdict(set)
        by_victim = defaultdict(set)
        for r in first:
            v = r["props"].get(field)
            if v in (None, 0):
                continue
            by_killer[(r["file"], r["username"])].add(v)
            by_victim[(r["file"], r["target"])].add(v)
        def summarize(d, label):
            multi = {k: len(v) for k, v in d.items() if len(v) > 1}
            n_multi = len(multi)
            print(f"  {label}: {len(d)} groups, {n_multi} with >1 distinct value "
                  f"({100*n_multi/max(1,len(d)):.0f}%)")
            return multi
        print(f"\n--- ownership: {field} ---")
        km = summarize(by_killer, "per (file,killer)")
        vm = summarize(by_victim, "per (file,victim)")
        return by_killer, by_victim

    f86_k, f86_v = ownership("f86cdd65")
    ownership("419d9dd7")
    ownership("82d816b6")

    # cross-field: does 419d9dd7 of killer X's kills == 82d816b6 when X is victim?
    val_as_killer = defaultdict(set)
    val_as_victim = defaultdict(set)
    for r in first:
        f = r["file"]
        a, b = r["props"].get("419d9dd7"), r["props"].get("82d816b6")
        if a:
            val_as_killer[(f, r["username"])].add(a)
        if b:
            val_as_victim[(f, r["target"])].add(b)
    both = set(val_as_killer) & set(val_as_victim)
    agree = sum(1 for k in both if val_as_killer[k] & val_as_victim[k])
    print(f"\n419d9dd7(as killer) intersects 82d816b6(as victim) for same "
          f"(file,player): {agree}/{len(both)}")

    # multi-value killers: how many f86cdd65 values vs kills, few examples
    print("\n--- killers with multiple f86cdd65 values (candidate: per-weapon) ---")
    shown = 0
    for (f, killer), vals in f86_k.items():
        if len(vals) < 2:
            continue
        their = [r for r in first if r["file"] == f and r["username"] == killer]
        if shown < 8:
            print(f"  {f.name} {killer}: {len(their)} kills, "
                  f"{len(vals)} values: {sorted(vals)}")
            shown += 1
    n_multi = sum(1 for v in f86_k.values() if len(v) > 1)
    n_kills_multi = Counter()
    for (f, killer), vals in f86_k.items():
        their = sum(1 for r in first if r["file"] == f and r["username"] == killer)
        n_kills_multi[(their, len(vals))] += 1
    print(f"  (kills, distinct-values) histogram: "
          f"{dict(sorted(n_kills_multi.items()))}")

    # does 0548b241 (count 1-5) correlate with... trade/assist? vs headshot?
    print("\n--- 0548b241 (small counter) vs headshot, on deduped LAST records ---")
    last = [max(recs, key=lambda r: r["offset"]) for recs in groups.values()]
    c = Counter((r["props"].get("0548b241"), r["headshot"]) for r in last)
    for k, n in sorted(c.items(), key=lambda kv: -kv[1])[:12]:
        print(f"  (counter, hs) {k}: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
