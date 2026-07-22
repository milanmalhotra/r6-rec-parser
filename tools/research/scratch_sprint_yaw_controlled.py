"""Scratch: session-9 controlled recording analysis - does b802 (yaw) fire
during sprint when the player deliberately moves the camera, vs. holding it
still through a curving sprint path? Ground truth: the user's written
game-clock action log (docs/research/phase-3-findings.md session 9 draft),
recorded before this analysis ran.

Match-2026-07-22_18-14-58-2080-R01.rec, Border, GreasyJam, Vigil (solo).

Usage: scratch_sprint_yaw_controlled.py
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
    r"\MatchReplay\Match-2026-07-22_18-14-58-2080\Match-2026-07-22_18-14-58-2080-R01.rec"
)

B003 = b"\xb0\x03"

# Ground truth windows (mm:ss -> ms), user's written log, countdown clock.
def mmss(s):
    m, sec = s.split(":")
    return (int(m) * 60 + int(sec)) * 1000

WINDOWS = [
    ("1. sprint straight, camera still",        "29:47", "29:44"),
    ("2. sprint straight + camera sweep",        "29:37", "29:32"),
    ("3. sprint curve/strafe, camera still",     "29:04", "29:01"),
    ("4. sprint then stop then stationary turns","28:51", "28:44"),
    ("5. walk/strafe + camera movement",         "28:35", "28:26"),
    ("6. sprint + snap-turns",                   "28:11", "28:08"),
]


def main() -> int:
    data = REC.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, strict=False, errors=[])
    census = classify_handles(stream, groups)
    print(f"pawns found: {len(census.pawns)} (solo recording, expect 1)")
    pawn = census.pawns[0]
    print(f"pawn handle: {pawn.hex()}")

    events = []  # (ms, tag, x?, y?, z?)
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            if rec.handle != pawn:
                continue
            p = rec.payload_start
            if stream[p:p + 4] != FC_UPDATE:
                continue
            tag = stream[p + 4:p + 6]
            xyz = None
            if tag in POSITION_TAGS and rec.length >= 18:
                xyz = struct.unpack("<fff", stream[p + 6:p + 18])
            events.append((ms, tag.hex(), xyz))

    for label, hi, lo in WINDOWS:
        hi_ms, lo_ms = mmss(hi), mmss(lo)
        win = [e for e in events if lo_ms <= e[0] <= hi_ms]
        win.sort(key=lambda e: -e[0])
        n_b802 = sum(1 for _, tag, _ in win if tag == "b802")
        n_b003 = sum(1 for _, tag, _ in win if tag == "b003")
        n_ticks = len(win)
        # speed profile
        pts = [(ms, xyz) for ms, _, xyz in win if xyz is not None]
        speeds = []
        for i in range(1, len(pts)):
            (ma, pa), (mb, pb) = pts[i - 1], pts[i]
            dt = (ma - mb) / 1000.0
            if dt > 0:
                speeds.append(math.dist(pa, pb) / dt)
        vmax = max(speeds) if speeds else 0.0
        vmean = sum(speeds) / len(speeds) if speeds else 0.0
        print(f"\n{label}  [{hi}-{lo}]")
        print(f"  ticks={n_ticks}  b802={n_b802}  b003(sprint)={n_b003}  "
              f"vmax={vmax:.2f}m/s vmean={vmean:.2f}m/s")
        if n_b802:
            b802_times = [ms for ms, tag, _ in win if tag == "b802"]
            print(f"  b802 at ms: {[round(t) for t in b802_times]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
