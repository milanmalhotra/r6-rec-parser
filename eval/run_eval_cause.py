"""Kill-cause eval: extraction and name-resolution coverage over the corpus.

Usage: venv\\Scripts\\python eval\\run_eval_cause.py

NOT a differential eval. r6-dissect has no cause field and r6data's stored
responses carry no per-kill weapon, so there is no external reference to
compare against. Correctness of the decode is established by
tests/test_kill_cause_integration.py against a controlled match; this runner
measures how much of the corpus the shipped table can name, and guards against
coverage regressions.

Reports:
  extraction    - share of Kill events carrying a non-zero cause id
  resolution    - share of Kill events whose cause id resolves to a name
  unnamed ids   - the most frequent undecoded ids, as a research work-list
"""
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from recparser.cause_names import CAUSE_ID_TO_NAME  # noqa: E402
from recparser.errors import RecParserError  # noqa: E402
from recparser.match import parse_match  # noqa: E402
from metrics import round_metrics  # noqa: E402


def main() -> int:
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    seen_names: set[str] = set()
    folders = []
    skipped_dupes = []
    for r in roots:
        for p in sorted(Path(r).iterdir()):
            if not (p.is_dir() and any(p.glob("*.rec"))):
                continue
            if p.name in seen_names:
                # The same match folder can sit under two roots (a preserved
                # copy alongside the live game directory). Counting it twice
                # would inflate every figure this runner reports.
                skipped_dupes.append(str(p))
                continue
            seen_names.add(p.name)
            folders.append(p)
    if not folders:
        print("no match folders found under eval roots")
        return 1

    print(f"{len(folders)} unique match folders "
          f"({len(skipped_dupes)} duplicate path(s) skipped)")
    for p in skipped_dupes:
        print(f"  dup skipped: {p}")

    kills = with_id = named = 0
    unnamed: Counter = Counter()
    per_match = []
    for folder in folders:
        try:
            ours = parse_match(folder, strict=False)
        except RecParserError as e:
            print(f"SKIP {folder.name}: {e}")
            continue
        m_kills = m_id = m_named = 0
        for rd in ours["rounds"]:
            m = round_metrics(rd)
            extracted, round_kills = m["causeExtraction"]
            m_kills += round_kills
            m_id += extracted
            m_named += m["causeResolution"][0]
            # Research work-list, not a metric: ids seen but not yet named.
            for ev in (rd.get("matchFeedback") or []):
                if ev.get("type", {}).get("name") != "Kill":
                    continue
                cause = ev.get("cause") or {}
                cause_id = cause.get("id")
                if cause_id and not cause.get("name"):
                    unnamed[cause_id] += 1
        kills += m_kills
        with_id += m_id
        named += m_named
        pct = round(100 * m_named / m_kills, 2) if m_kills else 0.0
        per_match.append({"folder": folder.name, "kills": m_kills,
                          "withId": m_id, "named": m_named, "namedPct": pct})
        print(f"{folder.name}: {m_kills} kills, {m_id} with id, "
              f"{m_named} named ({pct}%)")

    extraction = round(100 * with_id / kills, 2) if kills else 0.0
    resolution = round(100 * named / kills, 2) if kills else 0.0
    print(f"\nTOTAL kills={kills}")
    print(f"  cause-id extraction  {with_id}/{kills}  {extraction}%")
    print(f"  name resolution      {named}/{kills}  {resolution}%")
    print(f"  table size           {len(CAUSE_ID_TO_NAME)} ids")
    print(f"\ntop unnamed ids ({len(unnamed)} distinct):")
    for cause_id, n in unnamed.most_common(20):
        print(f"    {cause_id}: {n} kills")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    out = REPO / "eval" / "results" / f"cause-{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(
        {"timestamp": stamp, "kills": kills, "withId": with_id, "named": named,
         "extractionPct": extraction, "resolutionPct": resolution,
         "tableSize": len(CAUSE_ID_TO_NAME),
         "uniqueFolders": len(folders),
         "duplicatePathsSkipped": len(skipped_dupes),
         "unnamedDistinct": len(unnamed),
         "topUnnamed": [{"id": c, "kills": n} for c, n in unnamed.most_common(50)],
         "matches": per_match}, indent=2), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
