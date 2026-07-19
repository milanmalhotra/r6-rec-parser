"""Scratch: diagnose the BMA tick-bridge over-count in rec3.

rec3 dedupe (>64B gap) yields 3556 ticks vs 3261 property packets; packets
give exactly 34.75 ms/tick, so packets are the truth and BMA has ~295 false
extras. Questions:
  1. What does the deduped gap distribution look like - is there a natural
     cutoff separating real ticks from extras?
  2. Where do the extras cluster in round time (melee? rappel? shooting?) -
     they may be a discovery, not just noise.
  3. Does a 1:1 tick<->packet mapping (index-aligned) give a better bridge
     than linear interpolation?
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.scratch_position_hunt import load_stream  # noqa: E402
from recparser.proplog import ClockTable, find_all  # noqa: E402

REC = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_15-20-16-8216\Match-2026-07-19_15-20-16-8216-R01.rec"
)

BMA = bytes.fromhex("020070889858")


def main() -> int:
    stream = load_stream(REC)
    clock = ClockTable(stream)
    ms_vals = [m for _, m in clock._table]
    max_ms, min_ms = max(ms_vals), min(ms_vals)
    n_pkt = len(clock._table)
    span = max_ms - min_ms
    true_tick_ms = span / (n_pkt - 1)
    print(f"packets={n_pkt} span={span}ms true_tick_ms={true_tick_ms:.3f}")

    raw = [o for o in find_all(stream, BMA) if o < clock.region_start]
    print(f"raw BMA hits: {len(raw)}")

    ticks = [o for i, o in enumerate(raw) if i == 0 or o - raw[i - 1] > 64]
    print(f"deduped (>64B): {len(ticks)}  (excess vs packets: {len(ticks) - n_pkt})")

    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    hist = Counter()
    for g in gaps:
        if g < 200:
            hist[g // 20 * 20] += 1
        elif g < 2000:
            hist[g // 200 * 200] += 1
        else:
            hist[g // 2000 * 2000] += 1
    print("\ngap histogram (bucket_start: count):")
    for b in sorted(hist):
        print(f"  {b:7d}: {hist[b]}")

    # Where do small-gap ticks (suspected extras) sit in round time?
    # Use the naive linear bridge just to bucket them by approximate clock.
    tick_ms_naive = span / max(len(ticks) - 1, 1)
    print("\nsuspected extras (gap<=600B) by approx clock (mm:ss, naive bridge):")
    extras = Counter()
    for i, g in enumerate(gaps):
        if g <= 600:
            ms = max_ms - i * tick_ms_naive
            extras[f"{int(ms)//60000}:{(int(ms)//1000)%60 // 10}x"] += 1
    for k in sorted(extras, reverse=True):
        print(f"  {k}: {extras[k]}")

    # Distribution of the record length between consecutive real ticks for
    # reference: median gap
    gaps_sorted = sorted(gaps)
    print(f"\ngap quantiles: p5={gaps_sorted[len(gaps)//20]} "
          f"p50={gaps_sorted[len(gaps)//2]} p95={gaps_sorted[len(gaps)*19//20]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
