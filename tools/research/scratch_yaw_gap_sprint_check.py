"""Scratch: does b802 (yaw) ever co-occur with b003 (session-2's sprint-only
tag) for the SAME pawn, anywhere in the round? If never, sprint suppressing
b802 emission is a strong root-cause candidate for the session-8 yaw gap
(the gap window's tags rotate through b003 and the bone composite doubles -
consistent with session-2's "sprint: bone-sub-record count 6->7, b003 tag
appears only around sprint").

Also reports: speed (m/s) across the gap window itself, to independently
corroborate "sprinting" via velocity, not just tag presence.

Usage: scratch_yaw_gap_sprint_check.py
"""
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.movement import walk_movement, classify_handles, FC_UPDATE  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402
from recparser.positions import build_bridge, POSITION_TAGS, YAW_TAG  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.header import read_header  # noqa: E402

REC = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-18_17-08-15-30520\Match-2026-07-18_17-08-15-30520-R01.rec"
)

PAWN_HANDLE = bytes.fromhex("0abd18f0")
GAP_LO_MS, GAP_HI_MS = 169036, 173121   # this script's own bridge (see diag script)
B003 = b"\xb0\x03"


def main() -> int:
    data = REC.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, strict=False, errors=[])

    # Per tick group, record which tag families fired for this pawn (whole round).
    b003_ticks = []
    b802_ticks = []
    events = []  # (ms, tag, x, y, z or None)
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            if rec.handle != PAWN_HANDLE:
                continue
            p = rec.payload_start
            if stream[p:p + 4] != FC_UPDATE:
                continue
            tag = stream[p + 4:p + 6]
            if tag == B003:
                b003_ticks.append(ms)
            if tag == YAW_TAG:
                b802_ticks.append(ms)
            if tag in POSITION_TAGS and rec.length >= 18:
                x, y, z = struct.unpack("<fff", stream[p + 6:p + 18])
                events.append((ms, tag.hex(), x, y, z))

    print(f"whole-round: {len(b003_ticks)} b003 ticks, {len(b802_ticks)} b802 ticks")

    # Nearest-neighbor check: for every b003 tick, is there a b802 tick for
    # this pawn within +/- 200ms (roughly 6 ticks)?
    b802_sorted = sorted(b802_ticks)

    def nearest_gap(ms):
        import bisect
        i = bisect.bisect_left(b802_sorted, ms)
        best = None
        for j in (i - 1, i):
            if 0 <= j < len(b802_sorted):
                d = abs(b802_sorted[j] - ms)
                if best is None or d < best:
                    best = d
        return best

    dists = [nearest_gap(ms) for ms in b003_ticks]
    dists = [d for d in dists if d is not None]
    if dists:
        close = sum(1 for d in dists if d <= 200)
        print(f"b003 ticks with a b802 tick for this pawn within 200ms: "
              f"{close}/{len(dists)} (min dist {min(dists):.0f}ms, "
              f"max dist {max(dists):.0f}ms)")
    else:
        print("no b802 ticks at all for this pawn (unexpected)")

    # Speed across the gap window from position keyframes.
    win = [(ms, x, y, z) for ms, tag, x, y, z in events
           if GAP_LO_MS - 500 <= ms <= GAP_HI_MS + 500]
    win.sort(key=lambda e: -e[0])
    print(f"\nposition keyframes in/around gap window: {len(win)}")
    for i in range(1, len(win)):
        (ma, xa, ya, za), (mb, xb, yb, zb) = win[i - 1], win[i]
        dt = (ma - mb) / 1000.0
        if dt <= 0:
            continue
        dist = math.dist((xa, ya, za), (xb, yb, zb))
        v = dist / dt
        tag_marker = "  <-- GAP" if GAP_LO_MS <= mb <= GAP_LO_MS or True else ""
        in_gap = GAP_LO_MS <= mb <= GAP_LO_MS
        print(f"  {mb:8.0f}ms -> {ma:8.0f}ms  dt={dt*1000:5.0f}ms  "
              f"dist={dist:5.2f}m  v={v:5.2f} m/s"
              f"{'  <-- GAP' if GAP_LO_MS <= mb <= GAP_HI_MS else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
