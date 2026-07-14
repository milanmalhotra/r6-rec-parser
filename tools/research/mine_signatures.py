"""Mine candidate record signatures: frequent byte n-grams in the event
stream that are NOT part of the six known signatures. Bridges "we know six
signatures" and "which unknown one fires 362x in a 362-shot round" (spec:
research tooling). Feed the winners to correlate_counts.py.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\mine_signatures.py <file.rec> [--n 4] [--top 40] [--min-count 10]
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.dump_records import load_stream  # noqa: E402

KNOWN_SIGNATURES = tuple(bytes.fromhex(s) for s in (
    "2207949bdc", "22a9260be4", "af9899ca", "1f07efc9", "5934e58b04", "22a9c858d9",
))


def mine_ngrams(stream: bytes, n: int = 4, known: tuple[bytes, ...] = ()) -> Counter:
    excluded = set()
    for sig in known:
        for i in range(len(sig) - n + 1):
            excluded.add(sig[i:i + n])
    counts: Counter = Counter()
    for i in range(len(stream) - n + 1):
        g = stream[i:i + n]
        if g in excluded or g.count(g[0]) == n:
            continue
        counts[g] += 1
    return counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rec", type=Path)
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--min-count", type=int, default=10)
    args = ap.parse_args()

    counts = mine_ngrams(load_stream(args.rec), n=args.n, known=KNOWN_SIGNATURES)
    for gram, c in counts.most_common(args.top):
        if c < args.min_count:
            break
        print(f"{gram.hex()}  {c}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
