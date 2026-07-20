"""Scratch: dump hex context around BMA heartbeat hits in different activity
regions of rec3, hunting for (a) an embedded tick counter we can use as the
true time bridge, (b) content differences that classify real ticks vs
rappel/combat duplicates.

Usage: scratch_rec3_bma_dump.py <offset> [n] [pre] [post]
Dumps n consecutive BMA hits starting at the first hit >= offset.
"""
import sys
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
    start = int(sys.argv[1])
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    pre = int(sys.argv[3]) if len(sys.argv) > 3 else 32
    post = int(sys.argv[4]) if len(sys.argv) > 4 else 48

    stream = load_stream(REC)
    clock = ClockTable(stream)
    hits = [o for o in find_all(stream, BMA) if o < clock.region_start]

    sel = [o for o in hits if o >= start][:n]
    prev = None
    for o in sel:
        gap = "" if prev is None else f"  (gap {o - prev})"
        prev = o
        print(f"\nBMA @ {o}{gap}")
        ctx = stream[o - pre:o + post]
        for i in range(0, len(ctx), 16):
            row = ctx[i:i + 16]
            mark = " <-- sig" if o - pre + i <= o < o - pre + i + 16 else ""
            print(f"  {o - pre + i:8d}  {' '.join(f'{b:02x}' for b in row)}{mark}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
