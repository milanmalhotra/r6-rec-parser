"""Scratch: enumerate ALL 22-form continuation properties in the live-tick
region of the controlled Border 2F recording, tabulate by (prop, type) pair
frequency. Structural filter only (valid type byte after the 4-byte prop) -
some false positives from incidental 0x22 bytes in unrelated data are
expected; real per-tick properties should stand out by very high, steady
frequency (near the ~2600-packet cadence) and a single consistent type byte.

Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.scratch_position_hunt import load_stream, REC  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402


def main() -> int:
    stream = load_stream(REC)
    clock = ClockTable(stream)
    start, end = clock.region_start, len(stream)
    print(f"live region: [{start}, {end})  ({end - start} bytes)\n")

    counts: Counter = Counter()
    for i in range(start, end - 9):
        if stream[i] != 0x22:
            continue
        prop = stream[i + 1:i + 5]
        t = stream[i + 5]
        if t not in (0x01, 0x04, 0x08):
            continue
        counts[(prop.hex(), t)] += 1

    print("Top 30 (prop, type) pairs by count:")
    for (prop, t), c in counts.most_common(30):
        print(f"  prop={prop} type={t:#04x} n={c}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
