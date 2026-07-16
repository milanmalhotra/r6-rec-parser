"""One-time (re-runnable) triage generator for the gadgets decoder's known
gaps: a gadget GameID absent from the 197-entry table, and gadgets-field
mismatches caused by the weapon-name decoder's already-known unresolved
weapon GameIDs. Dev-only, never imported by shipped code - same category as
eval/generate_loadout_triage.py.

Usage: venv\\Scripts\\python eval\\generate_gadget_triage.py
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare_r6data import compare_loadouts, index_to_name  # noqa: E402
from recparser.gadget_names import GAMEID_TO_GADGET_NAME  # noqa: E402
from recparser.match import parse_match  # noqa: E402
from recparser.weapon_names import GAMEID_TO_WEAPON_NAME  # noqa: E402

REF_DIR = REPO / "eval" / "reference-r6data"
KNOWN_NAMES = set(GAMEID_TO_GADGET_NAME.values()) | set(GAMEID_TO_WEAPON_NAME.values())
MISMATCH_RE = re.compile(r"^loadout (.+) gadgets: ours=(\[.*\]) ref=(\[.*\])$")


def unresolved_names(mismatch_ours: list, mismatch_ref: list) -> list[str]:
    """Names r6data has that we don't - each must be explained (gadget
    table gap or already-known weapon-name gap) to auto-triage this line."""
    return [n for n in mismatch_ref if n not in mismatch_ours]


def main() -> int:
    manifest = json.loads((REF_DIR / "manifest.json").read_text())
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    triage_path = REPO / "eval" / "mismatch-triage.json"
    triage = json.loads(triage_path.read_text())
    existing_keys = {(e.get("matchId"), e.get("round"), e.get("field"), e.get("detail"))
                     for e in triage["entries"]}

    added = 0
    left_unexplained = 0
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
                m = MISMATCH_RE.match(detail)
                if not m:
                    continue  # not a gadgets-field mismatch - leave alone
                ours_list = json.loads(m.group(2).replace("'", '"'))
                ref_list = json.loads(m.group(3).replace("'", '"'))
                missing = unresolved_names(ours_list, ref_list)
                if not missing or not all(
                        name not in KNOWN_NAMES for name in missing):
                    left_unexplained += 1
                    continue  # a real, unexplained mismatch - don't triage it
                key = (uuid, n, "loadouts", detail)
                if key in existing_keys:
                    continue
                triage["entries"].append({
                    "matchId": uuid, "round": n, "field": "loadouts",
                    "detail": detail, "verdict": "ours-bug",
                    "note": f"gadget/weapon name(s) not in static table: {missing}",
                })
                existing_keys.add(key)
                added += 1

    triage_path.write_text(json.dumps(triage, indent=2))
    print(f"added {added} triage entries, left {left_unexplained} unexplained "
          f"for manual investigation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
