"""Lens A: rank candidate byte signatures by how strongly they cluster around
known trigger pulls. A record that fires once per shot appears about as many
times as there were shots, so --min-count/--max-count does most of the
filtering before enrichment is even computed.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\recoil_census.py <file.rec> --shots <parsed.json> [--window-ms 500]
"""
import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.proplog import ClockTable, find_all  # noqa: E402
from tools.research.dump_records import load_stream  # noqa: E402
from tools.research.mine_signatures import KNOWN_SIGNATURES, mine_ngrams  # noqa: E402


@dataclass
class Candidate:
    sig: bytes
    total: int
    in_window: int
    frac: float
    baseline: float
    enrichment: float


def window_coverage(shot_ms: list[int], window_ms: int,
                    span: tuple[int, int]) -> float:
    """Fraction of the round covered by the union of the shot windows. This is
    the null hypothesis a signature's in-window fraction is scored against."""
    lo, hi = span
    if hi <= lo:
        return 0.0
    spans = sorted((max(lo, m - window_ms), min(hi, m + window_ms))
                   for m in shot_ms)
    covered, cur_lo, cur_hi = 0, None, None
    for a, b in spans:
        if b <= a:
            continue
        if cur_hi is None or a > cur_hi:
            if cur_hi is not None:
                covered += cur_hi - cur_lo
            cur_lo, cur_hi = a, b
        else:
            cur_hi = max(cur_hi, b)
    if cur_hi is not None:
        covered += cur_hi - cur_lo
    return covered / (hi - lo)


def census(stream: bytes, clock: ClockTable, shot_ms: list[int],
           sigs: list[bytes], window_ms: int = 500) -> list[Candidate]:
    span = (clock.ms_at(len(stream) - 1), clock.ms_at(clock.region_start))
    baseline = window_coverage(shot_ms, window_ms, span)
    out = []
    for sig in sigs:
        offsets = list(find_all(stream, sig, start=clock.region_start))
        stamps = [clock.ms_at(o) for o in offsets]
        stamps = [m for m in stamps if m is not None]
        hits = sum(1 for m in stamps
                   if any(abs(m - s) <= window_ms for s in shot_ms))
        total = len(stamps)
        frac = (hits / total) if total else 0.0
        enrich = (frac / baseline) if (baseline and total) else 0.0
        out.append(Candidate(sig, total, hits, frac, baseline, enrich))
    out.sort(key=lambda c: (c.enrichment, c.in_window), reverse=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rec", type=Path)
    ap.add_argument("--shots", type=Path, required=True,
                    help="parsed round JSON, for its shots[].timeSecs")
    ap.add_argument("--window-ms", type=int, default=500)
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--min-count", type=int, default=8)
    ap.add_argument("--max-count", type=int, default=60)
    ap.add_argument("--top", type=int, default=40)
    args = ap.parse_args()

    stream = load_stream(args.rec)
    clock = ClockTable(stream)
    parsed = json.loads(args.shots.read_text(encoding="utf-8"))
    shot_ms = [int(round(s["timeSecs"] * 1000)) for s in parsed["shots"]]

    counts = mine_ngrams(stream, n=args.n, known=KNOWN_SIGNATURES)
    sigs = [g for g, c in counts.items()
            if args.min_count <= c <= args.max_count]
    print("shots: %d | candidate signatures in count band: %d"
          % (len(shot_ms), len(sigs)))
    for c in census(stream, clock, shot_ms, sigs, args.window_ms)[:args.top]:
        print("  %s  total=%4d  in_window=%4d  frac=%.3f  baseline=%.3f  enrich=%6.2f"
              % (c.sig.hex(), c.total, c.in_window, c.frac, c.baseline, c.enrichment))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
