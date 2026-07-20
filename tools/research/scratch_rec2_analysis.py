"""Scratch: analyze controlled recording 2 (Match-2026-07-19_14-24-49-8216,
Border 2F, solo Vigil) - movement-state vocabulary: slow walk / jog / sprint
speed ladder, ADS, leaning, strafe/backwards (yaw-velocity decouple),
crouch/prone while moving.

Ground truth: user's written action log (game clock, counting down), entered
below before analysis. Same instruments as session 1
(scratch_position_hunt.py et al.), pointed at the new file.

Not committed as product code - throwaway research instrument.
"""
import math
import struct
import sys
from bisect import bisect_right
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.scratch_position_hunt import load_stream  # noqa: E402
from recparser.proplog import ClockTable, find_all  # noqa: E402

REC = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_14-24-49-8216\Match-2026-07-19_14-24-49-8216-R01.rec"
)

SIG = bytes.fromhex("607385fe")
POS_TAGS = {"b001", "b801", "b803", "bc01"}
QUAT_TAG = "b802"

# User action log (mm:ss game clock, counts down) - written before parsing.
ACTIONS = [
    ("29:50", "arrive at testing location"),
    ("29:49", "start SLOW WALK"),
    ("29:37", "arrive wall, turn ~180"),
    ("29:35", "start REGULAR WALK back"),
    ("29:29", "arrive wall, turn around"),
    ("29:26", "start SPRINT"),
    ("29:22", "arrive wall, turn around"),
    ("29:17", "ADS in (stationary hold)"),
    ("29:08", "un-ADS"),
    ("29:04", "ADS in + REGULAR WALK forward"),
    ("28:56", "arrive wall, un-ADS, turn around"),
    ("28:52", "ADS in + SLOW WALK forward"),
    ("28:38", "arrive wall, un-ADS, turn around"),
    ("28:35", "ADS in"),
    ("28:33", "lean LEFT"),
    ("28:27", "center (still ADS)"),
    ("28:25", "lean RIGHT"),
    ("28:21", "center (still ADS)"),
    ("28:19", "lean LEFT"),
    ("28:16", "lean RIGHT"),
    ("28:12", "lean LEFT"),
    ("28:08", "un-ADS, stay leaned left"),
    ("28:06", "center (un-aimed)"),
    ("28:01", "strafe RIGHT"),
    ("28:00", "strafe LEFT"),
    ("27:59", "strafe RIGHT"),
    ("27:58", "move FORWARD"),
    ("27:57", "move RIGHT"),
    ("27:51", "end strafe L/R block"),
    ("27:46", "end forward/back block"),
    ("27:43", "CROUCH, then move forward/back"),
    ("27:38", "crouched: right then left, a couple times"),
    ("27:32", "PRONE"),
    ("27:30", "crawl forward"),
    ("27:26", "crawl back"),
    ("27:23", "crawl right"),
    ("27:21", "crawl left"),
]


def mmss_to_ms(mmss: str) -> int:
    m, s = mmss.split(":")
    return (int(m) * 60 + int(s)) * 1000


def build(stream: bytes):
    """Returns (ms_at, positions, yaws) using the 3001 tick-index bridge."""
    clock = ClockTable(stream)
    max_ms = max(m for _, m in clock._table)
    # Time bridge: BMA bone records are the per-tick heartbeat of the
    # movement section (n matches the property-packet count ~1:1; the 3001
    # tag turned out to be skippable - rec2 falsified the session-1 "one
    # 3001 per tick" assumption). Dedupe near-duplicate BMA hits (<64 bytes
    # apart) before indexing.
    raw = [o for o in find_all(stream, bytes.fromhex("020070889858"))
           if o < clock.region_start]
    ticks = [o for i, o in enumerate(raw) if i == 0 or o - raw[i - 1] > 64]
    n_packets = len(clock._table)
    span_ms = max_ms - min(m for _, m in clock._table)
    tick_ms = span_ms / max(len(ticks) - 1, 1)

    def ms_at(off: int) -> float:
        idx = bisect_right(ticks, off) - 1
        return max_ms - idx * tick_ms

    positions, yaws = [], []
    for o in find_all(stream, SIG):
        tag = stream[o + 4:o + 6].hex()
        if tag in POS_TAGS:
            x, y, z = struct.unpack("<fff", stream[o + 6:o + 18])
            if 50 < x < 150 and -150 < y < 0 and -10 < z < 20:
                positions.append((ms_at(o), x, y, z))
        elif tag == QUAT_TAG:
            qx, qy, qz, qw = struct.unpack("<ffff", stream[o + 6:o + 22])
            if abs(qx) < 0.05 and abs(qy) < 0.05 and abs(qz * qz + qw * qw - 1.0) < 0.05:
                yaws.append((ms_at(o), 2.0 * math.atan2(qz, qw)))
    print(f"ticks={len(ticks)} packets={n_packets} tick_ms={tick_ms:.2f} max_ms={max_ms}")
    return ms_at, positions, yaws


def speed_profile(positions, t_hi_ms, t_lo_ms):
    """Mean speed (m/s) over keyframes inside the window [t_lo, t_hi] (clock
    counts down so t_hi is the earlier moment)."""
    pts = [p for p in positions if t_lo_ms <= p[0] <= t_hi_ms]
    if len(pts) < 2:
        return None, 0.0, len(pts)
    dist = sum(
        math.dist(a[1:4], b[1:4]) for a, b in zip(pts, pts[1:])
    )
    dt = (pts[0][0] - pts[-1][0]) / 1000.0
    return (dist / dt if dt > 0 else None), dist, len(pts)


def main() -> int:
    stream = load_stream(REC)
    print(f"stream length: {len(stream)}")
    ms_at, positions, yaws = build(stream)
    print(f"{len(positions)} position keyframes, {len(yaws)} yaw keyframes")

    print("\n=== Speed ladder (window = user log) ===")
    windows = [
        ("SLOW WALK",        "29:49", "29:37"),
        ("REGULAR WALK",     "29:35", "29:29"),
        ("SPRINT",           "29:26", "29:22"),
        ("ADS+REGULAR WALK", "29:04", "28:56"),
        ("ADS+SLOW WALK",    "28:52", "28:38"),
        ("ADS HOLD (still)", "29:17", "29:08"),
        ("LEAN BLOCK (still)", "28:33", "28:06"),
        ("CROUCH MOVE",      "27:43", "27:33"),
        ("PRONE CRAWL",      "27:30", "27:20"),
    ]
    for label, hi, lo in windows:
        v, dist, n = speed_profile(positions, mmss_to_ms(hi), mmss_to_ms(lo))
        vs = f"{v:.2f} m/s" if v is not None else "  (n<2)  "
        print(f"  {label:20s} {hi}->{lo}: {vs}  dist={dist:6.2f} m  keyframes={n}")

    print("\n=== Yaw during strafe/backwards block (27:58-27:46, facing fixed?) ===")
    for t, yaw in yaws:
        if mmss_to_ms("27:46") <= t <= mmss_to_ms("28:02"):
            print(f"  ms={t:.0f} ({int(t)//60000}:{(int(t)//1000)%60:02d}) yaw={math.degrees(yaw):7.2f} deg")

    print("\n=== Position z during crouch/prone (any change?) ===")
    for t, x, y, z in positions:
        if mmss_to_ms("27:20") <= t <= mmss_to_ms("27:45"):
            pass  # printed compactly below
    zs = [(t, z) for t, x, y, z in positions if mmss_to_ms("27:20") <= t <= mmss_to_ms("27:45")]
    if zs:
        import collections
        print("  z values seen:", sorted(set(round(z, 3) for _, z in zs)))

    return 0


if __name__ == "__main__":
    sys.exit(main())
