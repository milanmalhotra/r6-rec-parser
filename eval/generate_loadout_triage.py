"""One-time (re-runnable) triage generator for the weapon-name decoder's
known gaps: every 'gadgets' field mismatch (not in this slice's scope), the
one characterized loadout-spawn count-mismatch match, and (after the
compare_loadouts() operator-dict-vs-string comparison bug was fixed in
eval/compare_r6data.py) the three residual, table-completeness-only gap
categories confirmed in Task 7's post-fix investigation:
  - "ours only" entries: r6data's own reference is missing the loadout
    entry entirely for a player we resolved correctly.
  - primaryWeapon/secondaryWeapon mismatches where our side is None: the
    weapon GameID isn't yet in recparser/weapon_names.py's static table.
  - remaining operator mismatches: the operator id isn't yet in
    recparser/ids.py's OPERATORS table (lenient fallback renders it as
    "Operator(<id>)"), a pre-existing table gap unrelated to this plan.
Dev-only, never imported by shipped code - same category as
eval/extract_r6data_reference.py.

Usage: venv\\Scripts\\python eval\\generate_loadout_triage.py
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare_r6data import compare_loadouts, index_to_name  # noqa: E402
from recparser.match import parse_match  # noqa: E402

REF_DIR = REPO / "eval" / "reference-r6data"


def main() -> int:
    manifest = json.loads((REF_DIR / "manifest.json").read_text())
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    triage_path = REPO / "eval" / "mismatch-triage.json"
    triage = json.loads(triage_path.read_text())
    existing_keys = {(e.get("matchId"), e.get("round"), e.get("field"), e.get("detail"))
                     for e in triage["entries"]}

    added = 0
    for uuid, folder_name in sorted(manifest["matches"].items()):
        folder = next((Path(r) / folder_name for r in roots
                       if (Path(r) / folder_name).is_dir()), None)
        if folder is None:
            continue
        ours = parse_match(folder, strict=False)
        by_number = {r.get("roundNumber"): r for r in ours["rounds"]}
        for ref_file in sorted((REF_DIR / uuid).glob("round-*.json")):
            n = int(ref_file.stem.split("-")[1])
            ref_round = json.loads(ref_file.read_text(encoding="utf-8"))
            our_round = by_number.get(n, {})
            idx2name = index_to_name(ref_round)
            _, _, mismatches = compare_loadouts(
                our_round.get("loadouts") or [], ref_round.get("loadouts") or [], idx2name)
            for detail in mismatches:
                is_gadgets_gap = " gadgets:" in detail
                is_count_mismatch_gap = detail.endswith(": ref only")
                is_ours_only = detail.endswith(": ours only")
                is_unresolved_weapon = (
                    (" primaryWeapon:" in detail or " secondaryWeapon:" in detail)
                    and "ours=None" in detail)
                stale_operator_match = (
                    re.search(r"ours='Operator\((\d+)\)' ref='([^']*)'", detail)
                    if " operator:" in detail else None)
                is_stale_operator = stale_operator_match is not None

                if is_gadgets_gap or is_count_mismatch_gap:
                    verdict, note = "ours-bug", (
                        "gadgets not in this slice's scope (session 7)" if is_gadgets_gap
                        else "known loadout-spawn count mismatch, session 7 - not root-caused")
                elif is_ours_only:
                    verdict, note = "r6data-bug", (
                        "r6data reference missing this player's loadout entry entirely, "
                        "confirmed incomplete on their side (session 7)")
                elif is_unresolved_weapon:
                    verdict, note = "ours-bug", (
                        "weapon GameID not yet in recparser/weapon_names.py's static table "
                        "(session 7 post-fix triage)")
                elif is_stale_operator:
                    op_id, op_name = stale_operator_match.groups()
                    verdict, note = "ours-bug", (
                        f"operator id {op_id} ({op_name!r} per r6data) not yet in "
                        "recparser/ids.py's OPERATORS table (session 7 post-fix triage)")
                else:
                    continue  # a real, unexplained mismatch - leave untriaged

                key = (uuid, n, "loadouts", detail)
                if key in existing_keys:
                    continue
                triage["entries"].append({
                    "matchId": uuid, "round": n, "field": "loadouts",
                    "detail": detail, "verdict": verdict, "note": note,
                })
                existing_keys.add(key)
                added += 1

    triage_path.write_text(json.dumps(triage, indent=2))
    print(f"added {added} triage entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
