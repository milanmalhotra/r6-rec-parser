"""Phase-2 differential eval: recparser combat output vs r6data references.

Usage: venv\\Scripts\\python eval\\run_eval_r6data.py
Reads eval/reference-r6data/ (Task 1) and eval/mismatch-triage.json; prints
raw agreement, net agreement (excluding triaged r6data bugs), and the count
of unexplained mismatches. Done gate (spec): net >= 95% AND unexplained == 0.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare_r6data import (  # noqa: E402
    apply_triage, compare_hits, compare_loadouts, compare_shots, index_to_name,
)
from recparser.match import parse_match  # noqa: E402

REF_DIR = REPO / "eval" / "reference-r6data"


def score_round(our_round: dict, ref_round: dict, match_id: str,
                round_no: int) -> tuple[float, float, list[dict]]:
    idx2name = index_to_name(ref_round)
    points = possible = 0.0
    mismatches: list[dict] = []
    sections = (
        ("hits", compare_hits(our_round.get("hits") or [],
                              ref_round.get("hits") or [], idx2name)),
        ("shots", compare_shots(our_round.get("shots") or [],
                                ref_round.get("shots") or [], idx2name)),
        ("loadouts", compare_loadouts(our_round.get("loadouts") or [],
                                      ref_round.get("loadouts") or [], idx2name)),
    )
    for field, (p, q, mm) in sections:
        points += p
        possible += q
        mismatches += [{"matchId": match_id, "round": round_no, "field": field,
                        "detail": d} for d in mm]
    return points, possible, mismatches


def main() -> int:
    manifest = json.loads((REF_DIR / "manifest.json").read_text())
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    triage = json.loads((REPO / "eval" / "mismatch-triage.json").read_text())["entries"]

    total_points = total_possible = 0.0
    all_mismatches: list[dict] = []
    per_match = []
    for uuid, folder_name in sorted(manifest["matches"].items()):
        folder = next((Path(r) / folder_name for r in roots
                       if (Path(r) / folder_name).is_dir()), None)
        if folder is None:
            print(f"WARN: folder {folder_name} not under any eval root — skipped")
            continue
        ours = parse_match(folder, strict=False)
        by_number = {r.get("roundNumber"): r for r in ours["rounds"]}
        points = possible = 0.0
        for ref_file in sorted((REF_DIR / uuid).glob("round-*.json")):
            n = int(ref_file.stem.split("-")[1])
            ref_round = json.loads(ref_file.read_text(encoding="utf-8"))
            our_round = by_number.get(n, {})
            p, q, mm = score_round(our_round, ref_round, uuid, n)
            points += p
            possible += q
            all_mismatches += mm
        total_points += points
        total_possible += possible
        pct = round(100 * points / possible, 2) if possible else 0.0
        per_match.append({"match": uuid, "folder": folder_name, "points": points,
                          "possible": possible, "pct": pct})
        print(f"{folder_name}: {points:.0f}/{possible:.0f} ({pct}%)")

    t = apply_triage(all_mismatches, triage)
    raw = round(100 * total_points / total_possible, 2) if total_possible else 0.0
    net_possible = total_possible - t["r6dataBug"]
    net = round(100 * total_points / net_possible, 2) if net_possible else 0.0
    print(f"\nTOTAL raw={raw}% net={net}% "
          f"(r6data-bug excluded: {t['r6dataBug']}, ours-bug: {t['oursBug']}, "
          f"unexplained: {len(t['unexplained'])})")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    out = REPO / "eval" / "results" / f"r6data-{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(
        {"timestamp": stamp, "rawPct": raw, "netPct": net,
         "r6dataBugCount": t["r6dataBug"], "oursBugCount": t["oursBug"],
         "unexplainedCount": len(t["unexplained"]),
         "unexplained": t["unexplained"][:200], "matches": per_match}, indent=2),
        encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
