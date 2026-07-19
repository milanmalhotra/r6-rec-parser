"""Scratch: examine the slack blobs between walked records in rec3 - which
record handle precedes each slack size, and where does the frame counter sit
inside 14B vs 42B blobs? Also: what do early-round (EXT sprint) player
records look like?
"""
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.scratch_position_hunt import load_stream  # noqa: E402
from tools.research.scratch_rec3_walker2 import walk  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402

REC = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_15-20-16-8216\Match-2026-07-19_15-20-16-8216-R01.rec"
)


def main() -> int:
    stream = load_stream(REC)
    clock = ClockTable(stream)
    items = list(walk(stream, 0, clock.region_start))

    # slack size by preceding record handle
    combo = Counter()
    samples = defaultdict(list)
    prev = None
    for it in items:
        if it[0] == "slack" and prev is not None:
            key = (prev[2], prev[3] if prev[3] < 8 else -1, it[2])
            combo[key] += 1
            if len(samples[key]) < 3:
                samples[key].append((it[1], stream[it[1]:it[1] + min(it[2], 48)]))
        prev = it if it[0] == "rec" else prev
    print("(prev handle, prev len [-1 if >=8], slack size) -> count:")
    for key, cnt in combo.most_common(15):
        print(f"  {key}: {cnt}")

    for key in list(samples)[:8]:
        print(f"\nsamples for {key}:")
        for off, blob in samples[key]:
            print(f"  @{off}: {' '.join(f'{b:02x}' for b in blob)}")

    # early-round player records: first 10 with their lens and following item
    print("\nfirst 12 items of the walk:")
    for it in items[:12]:
        if it[0] == "rec":
            print(f"  rec @{it[1]} handle={it[2]} len={it[3]}")
        else:
            blob = stream[it[1]:it[1] + min(it[2], 32)]
            print(f"  slack @{it[1]} size={it[2]}: "
                  f"{' '.join(f'{b:02x}' for b in blob)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
