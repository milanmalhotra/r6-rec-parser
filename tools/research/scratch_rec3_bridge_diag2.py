"""Scratch: rec3 bridge diagnosis part 2.

With dedupe threshold 600B we get 3237 ticks vs 3261 packets (24 short), and
there is a single ~50KB BMA-free gap. Locate that gap, then test bridge
alignments (index-from-start vs index-from-end at the true 34.745 ms tick)
against the sharpest ground-truth anchors:
  - fall lands at 29:14 (user log; z discontinuity in the data)
  - walk down stairs starts 29:32 (z leaves 4.20)
  - shooting starts 28:29 (extra-BMA cluster start)
"""
import struct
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
SIG = bytes.fromhex("607385fe")
POS_TAGS = {"b001", "b801", "b803", "bc01"}


def fmt(ms: float) -> str:
    return f"{int(ms)//60000}:{(int(ms)//1000)%60:02d}.{int(ms)%1000:03d}"


def main() -> int:
    stream = load_stream(REC)
    clock = ClockTable(stream)
    ms_vals = [m for _, m in clock._table]
    max_ms, min_ms = max(ms_vals), min(ms_vals)
    n_pkt = len(clock._table)
    tick_ms = (max_ms - min_ms) / (n_pkt - 1)

    raw = [o for o in find_all(stream, BMA) if o < clock.region_start]
    ticks = [o for i, o in enumerate(raw) if i == 0 or o - raw[i - 1] > 600]
    n = len(ticks)
    print(f"ticks(thr=600)={n}  packets={n_pkt}  short by {n_pkt - n}")
    print(f"movement section: first BMA @{ticks[0]}  last @{ticks[-1]}  "
          f"region_start={clock.region_start}")

    # locate big gaps
    print("\ngaps > 3000 bytes:")
    for a, b in zip(ticks, ticks[1:]):
        if b - a > 3000:
            frac = a / ticks[-1]
            print(f"  {a} -> {b}  (gap {b-a}, ~{(b-a)/1318:.0f} ticks worth, "
                  f"at {frac*100:.1f}% through section)")

    # candidate bridges
    def from_start(off):
        import bisect
        i = bisect.bisect_right(ticks, off) - 1
        return max_ms - i * tick_ms

    def from_end(off):
        import bisect
        i = bisect.bisect_right(ticks, off) - 1
        return min_ms + (n - 1 - i) * tick_ms

    # anchor events from the position stream (find by geometry, report offset)
    positions = []
    for o in find_all(stream, SIG):
        tag = stream[o + 4:o + 6].hex()
        if tag in POS_TAGS:
            x, y, z = struct.unpack("<fff", stream[o + 6:o + 18])
            if abs(x) < 2000 and abs(y) < 2000 and abs(z) < 2000:
                positions.append((o, x, y, z))

    # stairs-down start: first keyframe (in offset order) where z drops below
    # 4.0 after having been 4.2, in the x~112 y~-86 area
    stairs_off = None
    for (o, x, y, z), (o2, x2, y2, z2) in zip(positions, positions[1:]):
        if abs(x - 112.5) < 1.5 and abs(y + 86) < 2 and z >= 4.19 and z2 < 4.15:
            stairs_off = o2
            break

    # fall landing: z reaches <= -0.15 having dropped >0.8 within 5 keyframes,
    # near x~103 y~-91
    fall_off = None
    for i in range(5, len(positions)):
        o, x, y, z = positions[i]
        if abs(x - 103.3) < 1.5 and abs(y + 91) < 2 and z <= -0.15:
            if positions[i - 5][3] - z > 0.8:
                fall_off = o
                break

    # shooting start: first extra-BMA (gap<=600) after 60% of section
    shoot_off = None
    for a, b in zip(raw, raw[1:]):
        if b - a <= 600 and a > ticks[-1] * 0.55:
            shoot_off = a
            break

    anchors = [
        ("stairs-down start (log 29:32)", stairs_off),
        ("fall landing     (log 29:14)", fall_off),
        ("shoot extras 1st (log ~28:29, could be melee/launcher)", shoot_off),
    ]
    print("\nanchor timing under each bridge:")
    for label, off in anchors:
        if off is None:
            print(f"  {label}: NOT FOUND")
            continue
        print(f"  {label}: off={off}  from_start={fmt(from_start(off))}  "
              f"from_end={fmt(from_end(off))}")

    # Also: how many extras (gap<=600) total, first/last extra offsets
    extras = [b for a, b in zip(raw, raw[1:]) if b - a <= 600]
    print(f"\nextras total={len(extras)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
