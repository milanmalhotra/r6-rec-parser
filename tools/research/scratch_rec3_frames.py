"""Scratch: does the movement section (before region_start) use the same
packet framing as the live/property region? If yes, frames give us sequence
numbers and exact tick alignment - no BMA-signature heartbeat needed.
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.scratch_position_hunt import load_stream  # noqa: E402
from tools.research.scratch_packet_frames import find_packets  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402

REC = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_15-20-16-8216\Match-2026-07-19_15-20-16-8216-R01.rec"
)


def main() -> int:
    stream = load_stream(REC)
    clock = ClockTable(stream)
    print(f"region_start={clock.region_start}")

    frames = list(find_packets(stream, 0, clock.region_start))
    print(f"movement-section frames: {len(frames)}")
    if not frames:
        return 0
    seqs = [f[1] for f in frames]
    deltas = [b - a for a, b in zip(seqs, seqs[1:])]
    print(f"first frame off={frames[0][0]} seq={seqs[0]}  "
          f"last off={frames[-1][0]} seq={seqs[-1]}")
    print(f"monotonic={all(d > 0 for d in deltas)}  "
          f"delta==1: {sum(1 for d in deltas if d == 1)}/{len(deltas)}")
    print("delta distribution:", Counter(deltas).most_common(10))
    lens = Counter(len(f[3]) for f in frames)
    print("payload length top10:", lens.most_common(10))

    # coverage: do frames tile the section?
    covered = sum(17 + len(f[3]) for f in frames)
    print(f"bytes covered by frames: {covered} / {clock.region_start} "
          f"({covered / clock.region_start * 100:.1f}%)")

    # compare with property-region frames: seq continuity across the boundary?
    prop = list(find_packets(stream, clock.region_start - 17, len(stream)))
    if prop:
        print(f"\nproperty-region frames: {len(prop)}  "
              f"first seq={prop[0][1]}  last seq={prop[-1][1]}")
        print(f"movement last seq={seqs[-1]} -> property first seq={prop[0][1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
