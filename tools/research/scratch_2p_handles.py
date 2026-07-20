"""Scratch: 2-player recording analysis - pawn handle discovery + attribution.

Match-2026-07-19_17-09-26-5760 (Border, 1v1 PC+Xbox):
  R01: Xbox=Thermite (attack), PC recorder=Lesion (defense)
  R02: Xbox=Mira (defense),   PC recorder=Osa (attack)

Questions:
  1. How many pawn-like handles (per-tick records with frame-counter tails)?
  2. Which handle is which player? (asymmetric movement windows from the log)
  3. Is 127000f0 the recorder's pawn in BOTH rounds (recorder-relative)?

Usage: scratch_2p_handles.py <R01|R02>
"""
import math
import struct
import sys
from bisect import bisect_right
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402
from tools.research.scratch_rec3_walker2 import walk  # noqa: E402
from tools.research.scratch_packet_frames import find_packets  # noqa: E402

BASE = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_17-09-26-5760"
)

POS_TAGS = {"b001", "b801", "b803", "bc01", "b003"}


def mmss(t):
    m, s = t.split(":")
    return (int(m) * 60 + int(s)) * 1000


def fmt(ms):
    return f"{int(ms)//60000}:{(int(ms)//1000)%60:02d}.{int(ms)%1000:03d}"


def main() -> int:
    rnd = sys.argv[1] if len(sys.argv) > 1 else "R01"
    rec = BASE / f"{BASE.name}-{rnd}.rec"
    data = rec.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    print(f"{rnd}: stream {len(stream)} bytes  match={header.match_id}")

    clock = ClockTable(stream)

    # counter->ms regression from property frames
    pairs = []
    for off, seq, length, payload in find_packets(
            stream, clock.region_start - 17, len(stream)):
        ms = clock.ms_at(off + 17)
        # ms==0 tail: after the round-deciding kill the clock property
        # resets to 0 - those pairs would poison the regression
        if ms is not None and ms > 1000:
            pairs.append((seq, ms))
    n = len(pairs)
    sx = sum(s for s, _ in pairs); sy = sum(m for _, m in pairs)
    sxx = sum(s * s for s, _ in pairs); sxy = sum(s * m for s, m in pairs)
    slope = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    b = (sy - slope * sx) / n
    print(f"bridge: slope={slope:.6f} b={b:.1f} (~{abs(1000/slope):.2f} Hz)")

    # walk movement section
    recs = [it for it in walk(stream, 0, clock.region_start) if it[0] == "rec"]
    hc = Counter(it[2] for it in recs)
    print("\nhandles (top 14):")
    for h, cnt in hc.most_common(14):
        lens = Counter(it[3] for it in recs if it[2] == h)
        print(f"  {h}: n={cnt}  lens: "
              + ", ".join(f"{l}x{c}" for l, c in lens.most_common(3)))

    # tick counters come from the 14B tail blobs - ONE per tick group,
    # assigned to every record in the group (the per-handle tail read only
    # worked in solo recs where the player record was always last)
    all_items = [it for it in walk(stream, 0, clock.region_start)]
    tick_offs, tick_ctrs = [], []
    group_start = 0
    for it in all_items:
        if it[0] == "slack" and 12 <= it[2] <= 50:
            c = int.from_bytes(stream[it[1]:it[1] + 4], "little")
            if c < 100_000 and (not tick_ctrs or 0 <= c - tick_ctrs[-1] <= 20000):
                tick_offs.append(group_start)
                tick_ctrs.append(c)
                group_start = it[1] + it[2]
    print(f"\ntick groups: {len(tick_ctrs)}  counter "
          f"{tick_ctrs[0]}..{tick_ctrs[-1]}")
    deltas = Counter(b2 - a for a, b2 in zip(tick_ctrs, tick_ctrs[1:]))
    print("tick counter deltas:", deltas.most_common(6))

    def ms_at(off):
        i = bisect_right(tick_offs, off) - 1
        return slope * tick_ctrs[max(i, 0)] + b

    pawn_data = {}
    for h, cnt in hc.most_common(20):
        if cnt < 300:
            continue
        poses = []
        for it in recs:
            if it[2] != h:
                continue
            _, off, _, ln, poff = it
            tag = stream[poff + 4:poff + 6].hex()
            if stream[poff:poff + 4].hex() == "607385fe" and tag in POS_TAGS:
                x, y, z = struct.unpack("<fff", stream[poff + 6:poff + 18])
                if all(math.isfinite(v) and abs(v) < 2000 for v in (x, y, z)):
                    poses.append((ms_at(off), x, y, z))
        if not poses:
            continue
        pawn_data[h] = poses
        xs = [p[1] for p in poses]; ys = [p[2] for p in poses]; zs = [p[3] for p in poses]
        print(f"pawn candidate {h}: pos keyframes={len(poses)}  "
              f"x[{min(xs):.0f},{max(xs):.0f}] y[{min(ys):.0f},{max(ys):.0f}] "
              f"z[{min(zs):.1f},{max(zs):.1f}]")

    # attribution windows from the user log
    if rnd == "R01":
        windows = [
            ("Lesion reinforce (29:54-29:48)", "29:54", "29:48"),
            ("Lesion Gu throw  (29:47-29:44)", "29:47", "29:44"),
            ("THERMITE moves   (29:35-29:29)", "29:35", "29:29"),
            ("LESION fwd/back  (29:28-29:20)", "29:28", "29:20"),
            ("Lesion Gu #2     (29:15-29:13)", "29:15", "29:13"),
            ("THERMITE run     (29:12-29:01)", "29:12", "29:01"),
            ("Thermite breach  (29:00-28:47)", "29:00", "28:47"),
            ("both walk around (28:25-28:10)", "28:25", "28:10"),
            ("Thermite shoots  (28:06-28:00)", "28:06", "28:00"),
            ("Lesion shoots    (27:59-27:52)", "27:59", "27:52"),
        ]
    else:
        windows = [
            ("Mira walk+window (29:58-29:52)", "29:58", "29:52"),
            ("Mira nitro       (29:46-29:43)", "29:46", "29:43"),
            ("OSA walks        (29:37-29:30)", "29:37", "29:30"),
            ("Mira walks fwd   (29:30-29:26)", "29:30", "29:26"),
            ("Osa shield out   (29:25-29:15)", "29:25", "29:15"),
            ("Mira window #2   (29:08-29:03)", "29:08", "29:03"),
            ("Mira breaks glass(28:59-28:57)", "28:59", "28:57"),
        ]
    print("\n=== movement per pawn per window (dist m / keyframes) ===")
    hs = list(pawn_data)
    head = "".join(f"{h:>22s}" for h in hs)
    print(f"  {'window':32s}{head}")
    for label, hi, lo in windows:
        cells = []
        for h in hs:
            pts = [p for p in pawn_data[h] if mmss(lo) <= p[0] <= mmss(hi)]
            d = sum(math.dist(a[1:4], b2[1:4]) for a, b2 in zip(pts, pts[1:]))
            cells.append(f"{d:8.1f}m/{len(pts):4d}")
        print(f"  {label:32s}" + "".join(f"{c:>22s}" for c in cells))
    return 0


if __name__ == "__main__":
    sys.exit(main())
