"""One-off corpus regression check for the issue #6 killstats-bridge fix
(docs/specs/2026-07-30-issue-6-shooter-attribution-fix-design.md). Not a
pytest test - the local .rec corpus isn't available in CI. Run manually
before merging any future change that touches recparser/hits.py's fatal-hit
attribution path, to confirm coverage/stability don't regress from the
design's validated numbers. This script prints whole-corpus coverage
(resolved / all hp0 hits) - compare against the design's whole-corpus
expectation of ~858/988 (86.8%); the actual observed result at ship time
(2026-07-30) was 853/988 (86.3%). The 5-hit gap has not been root-caused;
most plausibly the shipped [-100ms, +2000ms] window or self-exclusion logic
differs slightly from the design's validation prototype, which used ad-hoc
diagnostic scripts rather than this shipped code. Do NOT compare against the design doc's
headline 89.7% - that figure is 810/903, a different denominator (only the
hits the pre-fix timing code could attribute). The design also validated
0 kill-stats entities ever claimed by two different real shooters.

Deliberate limitation: this script re-checks only *coverage* (the fraction
of hp0 hits the bridge resolves), not the design's other two validated
properties - agreement with the kill-feed name, and kill-stats-entity
stability - because those aren't computable from parse_round's public
output without internal instrumentation the design's original ad-hoc
validation scripts had and this merge-gate check doesn't reproduce.

Usage: venv\\Scripts\\python tools\\research\\issue6_corpus_check.py
"""
import json
from pathlib import Path

from recparser.round import parse_round

ROOTS_CONFIG = Path(__file__).parent.parent.parent / "eval" / "roots.local.json"


def main():
    roots = json.loads(ROOTS_CONFIG.read_text())["roots"]
    total_hp0 = 0
    resolved = 0
    for root in roots:
        root_path = Path(root)
        if not root_path.exists():
            print(f"skipping missing root: {root}")
            continue
        for match_dir in sorted(root_path.iterdir()):
            if not match_dir.is_dir():
                continue
            for rec_file in sorted(match_dir.glob("*.rec")):
                try:
                    d = parse_round(rec_file, strict=False)
                except Exception as e:
                    print(f"parse error {rec_file.name}: {e!r}")
                    continue
                for h in d["hits"]:
                    if h["hpAfter"] != 0.0:
                        continue
                    total_hp0 += 1
                    if h["shooter"] is not None:
                        resolved += 1
    print(f"hp0 hits: {total_hp0}")
    print(f"bridge-resolved: {resolved} ({resolved / total_hp0:.1%})" if total_hp0 else "no hp0 hits found")


if __name__ == "__main__":
    main()
