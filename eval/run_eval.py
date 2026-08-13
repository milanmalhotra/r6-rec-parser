"""Differential eval: recparser vs patched r6-dissect reference JSONs.

Usage: venv\\Scripts\\python eval\\run_eval.py
Reads eval/roots.local.json for match roots; scores only folders that have a
reference JSON; writes eval/results/<utc>.json and prints a table.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare import compare_round  # noqa: E402
from recparser.match import parse_match  # noqa: E402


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

    pct = round(100 * total_points / total_possible, 2) if total_possible else 0.0
    for m in per_match:
        flag = "" if m["pct"] == 100 else f"  <-- {len(m['mismatches'])} mismatches"
        print(f"{m['match']}: {m['points']:.0f}/{m['possible']:.0f} ({m['pct']}%){flag}")
    print(f"\nTOTAL: {total_points:.0f}/{total_possible:.0f} = {pct}% "
          f"across {len(per_match)} matches")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    out = REPO / "eval" / "results" / f"{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(
        {"timestamp": stamp, "totalPct": pct, "totalPoints": total_points,
         "totalPossible": total_possible, "matches": per_match}, indent=2),
        encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
