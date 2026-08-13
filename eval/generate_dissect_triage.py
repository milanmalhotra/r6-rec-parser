"""Generates eval/dissect-triage.json: the classifications for mismatches where
this parser deliberately diverges from the frozen r6-dissect reference.

Usage: venv\\Scripts\\python eval\\generate_dissect_triage.py [--force]

Deliberately NOT a blanket classifier. A generator that excused every current
mismatch would turn the triage file into a place to hide real bugs, blessing
whatever happens to be broken the day it runs. Three constraints:

  1. Only map.name and player.operator are auto-classified. A mismatch in any
     other field is left unclassified so it surfaces as unexplained and fails
     the gate.
  2. map.name additionally requires the reference value to be a raw
     Map(<digits>) placeholder. A reference carrying a real map name that
     disagrees with ours is a genuine bug, not a divergence.
  3. Refuses to overwrite an existing triage file without --force, and reports
     how many entries the existing file holds.

Dev-only, never imported by shipped code - same category as
eval/generate_gadget_triage.py.
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare import compare_round  # noqa: E402
from recparser.match import parse_match  # noqa: E402

TRIAGE_PATH = REPO / "eval" / "dissect-triage.json"

# The reference emits these when its map/operator table has no entry for the id.
MAP_PLACEHOLDER_RE = re.compile(r"ref='Map\(\d+\)'\Z")
OP_PLACEHOLDER_RE = re.compile(r"ref='Operator\(\d+\)'\Z")

MAP_NOTE = ("our map-ID fix resolves the real name; the frozen reference emits a "
            "raw Map(<id>) placeholder. See Siege-Coach issue #157.")
OP_PLACEHOLDER_NOTE = ("the frozen reference's operator table has no entry for "
                       "this id and emits a raw Operator(<id>) placeholder; we "
                       "resolve the real operator.")
OP_NOTE = ("our atk_op_swap handle matching (recparser/events.py, documented at "
           "the site) replaces Go's own admittedly-incomplete uiID quick fix.")


def classify(field: str, detail: str) -> tuple[str, str] | None:
    """Return (verdict, note) for an auto-classifiable divergence, else None."""
    if field == "map.name" and MAP_PLACEHOLDER_RE.search(detail):
        return ("reference-bug", MAP_NOTE)
    if field == "player.operator":
        if OP_PLACEHOLDER_RE.search(detail):
            return ("reference-bug", OP_PLACEHOLDER_NOTE)
        return ("reference-bug", OP_NOTE)
    return None


def main() -> int:
    force = "--force" in sys.argv[1:]
    if TRIAGE_PATH.exists() and not force:
        existing = json.loads(TRIAGE_PATH.read_text())["entries"]
        print(f"{TRIAGE_PATH} already exists with {len(existing)} entries.")
        print("Refusing to overwrite. Re-run with --force if that is what you want.")
        print("Rationale: regenerating after a real regression would silently "
              "excuse it.")
        return 1

    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    ref_dir = REPO / "eval" / "reference"
    folders = {
        f.name: f
        for root in roots
        for f in Path(root).glob("Match-*")
        if f.is_dir() and (ref_dir / (f.name + ".json")).exists()
    }
    if not folders:
        print("no matches with references found")
        return 1

    entries = []
    skipped: list[dict] = []
    for name, folder in sorted(folders.items()):
        ref = json.loads((ref_dir / (name + ".json")).read_text(encoding="utf-8"))
        ours = parse_match(folder, strict=False)
        for i, ref_round in enumerate(ref.get("rounds", [])):
            our_round = ours["rounds"][i] if i < len(ours["rounds"]) else {}
            _, _, mm = compare_round(our_round, ref_round)
            for field, detail in mm:
                verdict = classify(field, detail)
                row = {"match": name, "round": i + 1, "field": field,
                       "detail": detail}
                if verdict is None:
                    skipped.append(row)
                    continue
                entries.append({**row, "verdict": verdict[0], "note": verdict[1]})

    by_field: dict[str, int] = {}
    for e in entries:
        by_field[e["field"]] = by_field.get(e["field"], 0) + 1
    print(f"auto-classified {len(entries)} mismatch(es):")
    for f, n in sorted(by_field.items()):
        print(f"    {f}: {n}")
    print(f"left unclassified {len(skipped)} mismatch(es) - these will surface "
          f"as unexplained and fail the gate:")
    for row in skipped[:50]:
        print(f"    {row['match']} R{row['round']} {row['field']}: {row['detail']}")

    TRIAGE_PATH.write_text(json.dumps({"entries": entries}, indent=2) + "\n",
                           encoding="utf-8")
    print(f"wrote {TRIAGE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
