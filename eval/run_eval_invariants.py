"""Invariants eval: the project's primary quality gate.

Usage: venv\\Scripts\\python eval\\run_eval_invariants.py

Two tiers. Tier 1 is structural: cross-module invariants that must hold of
any correct output, gated at zero violations except for counts explicitly
recorded in eval/invariant-floors.json. Tier 2 is coverage: how much of
reality the decode explains, gated against ratcheted floors.

Tier 1 scores every folder found, because a structural violation is a
violation whichever match produced it. Tier 2 scores only folders under a
pinned root: MatchReplay rotates at 30 folders, and a rotating denominator
would produce false floor failures.

NOT a differential eval. There is no external reference. Correctness of the
decode is established by controlled recordings with facts written down
before parsing; this runner guards the properties those recordings proved.
"""
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from invariant_gate import gate_failures  # noqa: E402
from invariants import check_round  # noqa: E402
from metrics import aggregate, aggregate_counts, round_metrics  # noqa: E402
from recparser.errors import RecParserError  # noqa: E402
from recparser.match import parse_match  # noqa: E402


def _is_pinned(folder: Path, pinned_roots: list[str]) -> bool:
    """Pinned when a pinned root name appears among the parent directories.

    Matching on the directory name rather than a full path keeps
    eval/invariant-floors.json machine-independent.
    """
    return bool({p.name for p in folder.parents} & set(pinned_roots))


def split_roots(folders: list[Path],
                pinned_roots: list[str]) -> tuple[list[Path], list[Path]]:
    """Partition match folders into (pinned, rotating), unique by name.

    The same match commonly sits under two roots: an archived copy alongside
    the live game directory. Counting it twice would inflate Tier 1 violation
    counts and corrupt the ratchet, so names are deduplicated here.

    When a name appears under both, the PINNED copy wins. The rotating copy
    disappears when the game overwrites it, and Tier 2's denominator must not
    shrink when that happens.
    """
    chosen: dict[str, Path] = {}
    for f in sorted(folders):
        prev = chosen.get(f.name)
        if prev is None or (_is_pinned(f, pinned_roots)
                            and not _is_pinned(prev, pinned_roots)):
            chosen[f.name] = f

    pinned, rotating = [], []
    for f in sorted(chosen.values()):
        (pinned if _is_pinned(f, pinned_roots) else rotating).append(f)
    return pinned, rotating


def _score(folders: list[Path]) -> tuple[Counter, dict[str, list[dict]],
                                         list[dict]]:
    """Returns (violation counts, per-folder metric pairs, violation details).

    Metrics are keyed by folder name so Tier 2 can aggregate the pinned
    subset without reparsing. Parsing dominates this runner's runtime, so
    every folder is parsed exactly once.

    strict=False matches every other runner in eval/: a lenient parse records
    per-record errors instead of raising, which is what a corpus sweep needs.
    """
    counts: Counter = Counter()
    by_folder: dict[str, list[dict]] = {}
    details: list[dict] = []
    for folder in sorted(folders):
        try:
            match = parse_match(folder, strict=False)
        except RecParserError as exc:
            details.append({"match": folder.name, "round": None,
                            "invariant": "parse.failed", "detail": str(exc)})
            counts["parse.failed"] += 1
            continue
        rounds = []
        for round_d in match["rounds"]:
            rounds.append(round_metrics(round_d))
            for name, detail in check_round(round_d):
                counts[name] += 1
                details.append({"match": folder.name,
                                "round": round_d.get("roundNumber"),
                                "invariant": name, "detail": detail})
        by_folder[folder.name] = rounds
    return counts, by_folder, details


def main() -> int:
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    floors_path = REPO / "eval" / "invariant-floors.json"
    if not floors_path.exists():
        print(f"FAIL: {floors_path} is missing. A silently absent floor file "
              f"is the exact decay this guards against - restore it.")
        return 1
    cfg = json.loads(floors_path.read_text())

    folders = [f for root in roots for f in Path(root).glob("Match-*")
               if f.is_dir()]
    if not folders:
        print("no match folders found; check eval/roots.local.json")
        return 1

    pinned, rotating = split_roots(folders, cfg.get("pinnedRoots", []))
    print(f"corpus: {len(pinned)} pinned, {len(rotating)} rotating")

    all_counts, by_folder, all_details = _score(pinned + rotating)
    pinned_names = {f.name for f in pinned}
    pinned_rounds = [r for name, rounds in by_folder.items()
                     if name in pinned_names for r in rounds]
    scored = aggregate(pinned_rounds)
    scored_counts = aggregate_counts(pinned_rounds)

    print("\nTier 1 (all folders):")
    if all_counts:
        for name, n in sorted(all_counts.items()):
            print(f"  {name}: {n}")
    else:
        print("  no violations")

    print("\nTier 2 (pinned folders only):")
    for name, pct in sorted(scored.items()):
        floor = cfg.get("metrics", {}).get(name)
        print(f"  {name}: {pct}%" + (f" (floor {floor})" if floor is not None
                                     else " (NO FLOOR)"))

    reasons = gate_failures(metrics=scored,
                            floors=cfg.get("metrics", {}),
                            violations=dict(all_counts),
                            known=cfg.get("knownViolations", {}),
                            pinned_count=len(pinned),
                            pinned_floor=cfg["pinnedMatches"])

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    out = REPO / "eval" / "results" / f"invariants-{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(
        {"timestamp": stamp,
         "corpus": {"pinned": len(pinned), "rotating": len(rotating)},
         "violations": dict(all_counts), "metrics": scored,
         "metricCounts": {name: {"numerator": num, "denominator": den}
                          for name, (num, den) in scored_counts.items()},
         "gate": {"passed": not reasons, "reasons": reasons},
         "violationDetails": all_details[:200]}, indent=2), encoding="utf-8")
    print(f"\nwrote {out}")

    if reasons:
        print("\nGATE FAILED:")
        for r in reasons:
            print(f"  - {r}")
        return 1
    print("\nGATE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
