"""Differential eval gate: recparser vs patched r6-dissect reference JSONs.

Usage: venv\\Scripts\\python eval\\run_eval.py
Reads eval/roots.local.json for match roots and scores every folder that has a
reference JSON. Reports coverage against the committed floor in
eval/reference-floor.json, scores raw and net parity using the committed
triage file eval/dissect-triage.json (reference-bug divergences are excluded
from the net denominator; ours-bug entries are counted against us), and writes
eval/results/<utc>.json including the gate verdict. Exits non-zero on any
unexplained mismatch, any orphaned triage entry (a known divergence that
disappeared - possibly a reverted deliberate fix), or coverage below the
floor.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare import compare_round  # noqa: E402
from triage import apply_triage  # noqa: E402
from recparser.match import parse_match  # noqa: E402


def gate_failures(unexplained_count: int, orphaned_count: int, found: int,
                  floor: int) -> list[str]:
    """Reasons this run should fail, empty when it passes.

    Pure and separate from main() so the gate is testable without parsing real
    replays. The floor is a MINIMUM: recovering a lost sample raises `found` and
    must not fail the run. `orphaned_count` is REQUIRED with no default - a
    default of 0 would let a future caller silently disable the check, the
    same trap `known_verdicts` already closed once.
    """
    reasons = []
    if unexplained_count:
        reasons.append(
            f"{unexplained_count} unexplained mismatch(es) - either a real "
            f"regression, or a new divergence that needs a deliberate triage "
            f"entry")
    if orphaned_count:
        reasons.append(
            f"{orphaned_count} triage entry/entries matched no mismatch - a known "
            f"divergence disappeared. Either our output changed (check whether a "
            f"deliberate fix was reverted), or the entries are stale and should be "
            f"deleted deliberately")
    if found < floor:
        reasons.append(
            f"reference coverage {found} is below the recorded floor {floor} - "
            f"a replay sample was lost; see eval/reference-floor.json")
    return reasons


def main() -> int:
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    ref_dir = REPO / "eval" / "reference"
    folders = {
        f.name: f
        for root in roots
        for f in Path(root).glob("Match-*")
        if f.is_dir() and (ref_dir / (f.name + ".json")).exists()
    }
    if not folders:
        print("no matches with references found; run tools/generate_references.ps1")
        return 1

    all_refs = sorted(p.stem for p in ref_dir.glob("*.json"))
    missing = [r for r in all_refs if r not in folders]
    floor_path = REPO / "eval" / "reference-floor.json"
    if not floor_path.exists():
        print(f"FAIL: {floor_path} is missing. A silently absent coverage floor "
              f"is the exact decay this guards against - restore it.")
        return 1
    floor = json.loads(floor_path.read_text())["expectedMatches"]

    print(f"reference coverage: {len(folders)}/{len(all_refs)} replays present")
    if missing:
        print(f"  {len(missing)} reference(s) have no local replay:")
        for r in missing:
            print(f"    {r}")
    print(f"floor: {floor} expected, {len(folders)} found")

    total_points = total_possible = 0.0
    per_match = []
    for name, folder in sorted(folders.items()):
        ref = json.loads((ref_dir / (name + ".json")).read_text(encoding="utf-8"))
        try:
            ours = parse_match(folder, strict=False)
        except Exception as e:
            per_match.append({"match": name, "points": 0, "possible": 1, "pct": 0.0,
                              "mismatches": [{"match": name, "round": 0,
                                              "field": "parse",
                                              "detail": f"parse failed: {e}"}]})
            total_possible += 1
            continue
        points = possible = 0.0
        mismatches: list[dict] = []
        ref_rounds = ref.get("rounds", [])
        for i, ref_round in enumerate(ref_rounds):
            our_round = ours["rounds"][i] if i < len(ours["rounds"]) else {}
            p, q, mm = compare_round(our_round, ref_round)
            points += p
            possible += q
            # round is 1-based to match the R1/R2 labels printed below and the
            # keys in eval/dissect-triage.json.
            mismatches += [{"match": name, "round": i + 1, "field": f, "detail": d}
                           for f, d in mm]
        total_points += points
        total_possible += possible
        per_match.append({"match": name, "points": points, "possible": possible,
                          "pct": round(100 * points / possible, 2) if possible else 0,
                          "mismatches": mismatches})

    triage_path = REPO / "eval" / "dissect-triage.json"
    if not triage_path.exists():
        print(f"FAIL: {triage_path} is missing. Treating it as empty would report "
              f"every known divergence as unexplained - restore it.")
        return 1
    triage_entries = json.loads(triage_path.read_text())["entries"]
    all_mismatches = [m for pm in per_match for m in pm["mismatches"]]
    t = apply_triage(all_mismatches, triage_entries,
                     ("match", "round", "field", "detail"),
                     ("reference-bug", "ours-bug"))
    reference_bug = t["counts"].get("reference-bug", 0)
    ours_bug = t["counts"].get("ours-bug", 0)

    raw = round(100 * total_points / total_possible, 2) if total_possible else 0.0
    # Assumes one mismatch costs exactly one point. The kill-feed comparison
    # can cost several points while emitting a single mismatch line, so this
    # under-excludes - conservative: net can never read higher than the true net.
    net_possible = total_possible - reference_bug
    net = round(100 * total_points / net_possible, 2) if net_possible else 0.0
    for m in per_match:
        flag = "" if m["pct"] == 100 else f"  <-- {len(m['mismatches'])} mismatches"
        print(f"{m['match']}: {m['points']:.0f}/{m['possible']:.0f} ({m['pct']}%){flag}")
    print(f"\nTOTAL raw={raw}% net={net}% across {len(per_match)} matches "
          f"({total_points:.0f}/{total_possible:.0f})")
    print(f"  reference-bug excluded: {reference_bug}, ours-bug: {ours_bug}, "
          f"unexplained: {len(t['unexplained'])}, orphaned: {len(t['unmatched'])}")
    for m in t["unexplained"][:50]:
        print(f"    UNEXPLAINED {m['match']} R{m['round']} {m['field']}: {m['detail']}")
    for k in t["unmatched"][:50]:
        print(f"    ORPHANED {k}")

    failures = gate_failures(len(t["unexplained"]), len(t["unmatched"]),
                             len(folders), floor)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    out = REPO / "eval" / "results" / f"{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(
        {"timestamp": stamp, "rawPct": raw, "netPct": net,
         "totalPoints": total_points, "totalPossible": total_possible,
         "referenceBugCount": reference_bug, "oursBugCount": ours_bug,
         "unexplainedCount": len(t["unexplained"]),
         "unexplained": t["unexplained"][:200],
         "orphanedCount": len(t["unmatched"]),
         "unmatched": t["unmatched"][:200],
         "gate": {"passed": not failures, "reasons": failures},
         "coverage": {"present": len(folders), "referencesTotal": len(all_refs),
                      "floor": floor, "missing": missing},
         "matches": per_match}, indent=2),
        encoding="utf-8")
    print(f"wrote {out}")
    for reason in failures:
        print(f"FAIL: {reason}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
