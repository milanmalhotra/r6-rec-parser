"""Scratch: corpus-wide sanity check for leanLeft before shipping broadly
(spec docs/specs/2026-08-28-lean-left-offset-design.md, "before shipping
broadly"). For every pinned match, per player per round, the fraction of
that player's leanLeft ticks that are True. A held lean is a deliberate,
occasional pose - a high fraction anywhere would mean the detector is
firing outside real lean contexts and needs more work before this ships
past the one validated recording.

Not committed as product code - throwaway research instrument, run with:
  venv\\Scripts\\python tools\\research\\scratch_lean_corpus_check.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.match import parse_match  # noqa: E402

ROOTS = [
    Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
    Path(r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"),
]


def main() -> int:
    rows = []
    for root in ROOTS:
        if not root.is_dir():
            continue
        for folder in sorted(root.iterdir()):
            if not folder.is_dir() or not folder.name.startswith("Match-"):
                continue
            try:
                result = parse_match(folder, strict=False)
            except Exception as exc:
                print(f"{folder.name}: PARSE ERROR {exc}", file=sys.stderr)
                continue
            for ri, r in enumerate(result.get("rounds", [])):
                for p in r.get("positions", {}).get("players", []):
                    lean = p.get("leanLeft") or []
                    if not lean:
                        continue
                    true_n = sum(1 for _, flag in lean if flag)
                    frac = true_n / len(lean)
                    rows.append((frac, folder.name, ri, p["username"], true_n, len(lean)))
    rows.sort(reverse=True)
    print(f"{len(rows)} player-rounds with leanLeft data; top 15 by True fraction:")
    for frac, match, ri, user, true_n, total in rows[:15]:
        print(f"  {frac:6.1%}  {match} r{ri} {user}  {true_n}/{total} ticks")


if __name__ == "__main__":
    sys.exit(main())
