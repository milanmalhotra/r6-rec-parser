"""Scratch: phase-3 pitch research (docs/specs/2026-07-22-phase-3-pitch-
research-kickoff.md). Decode the BMA head-bone LOCAL quaternion per tick
(literature-claimed layout: 6B magic + [xyz f32 offset][1.0][quat xyzw][1.0],
i.e. quaternion at marker+22:marker+38) and correlate its components against
the ground-truth clamp windows to find which axis (if any) carries pitch.

Match e41cee04-41c6-4de6-8e86-145857922fa2, Border, Zofia (solo).

Usage: scratch_pitch_hunt.py
"""
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.movement import walk_movement, classify_handles  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402
from recparser.positions import build_bridge  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.header import read_header  # noqa: E402

REC = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-22_20-16-17-33372\Match-2026-07-22_20-16-17-33372-R01.rec"
)

BMA = bytes.fromhex("020070889858")
BMB = bytes.fromhex("002c36149b")


def mmss(s: str) -> int:
    m, sec = s.split(":")
    return (int(m) * 60 + int(sec)) * 1000


WINDOWS = [
    # NOTE (session 11): "start looking X" -> "reach the Y" is the RAMP, not
    # a held state. Only the interval AFTER "reach the top/bottom" is a true
    # hold. An earlier pass in this session mislabeled ramps as holds and it
    # produced misleading "flat" readings - keep hold/ramp distinct here.
    ("level(1), stationary",       "29:58", "29:56"),
    ("ramp UP, stationary",        "29:56", "29:54"),
    ("HOLD top, stationary",       "29:54", "29:52"),
    ("ramp DOWN, stationary",      "29:52", "29:51"),
    ("HOLD bottom, stationary",    "29:51", "29:48"),
    ("back to level(2), stationary", "29:48", "29:47"),
    ("walking, up/down cycles",    "29:47", "29:39"),
    ("sprinting, up/down cycles",  "29:37", "29:21"),
    ("ramp UP, ADS",               "29:20", "29:17"),
    ("HOLD top, ADS",              "29:17", "29:15"),
    ("ramp DOWN, ADS",             "29:15", "29:11"),
    ("HOLD bottom, ADS",           "29:11", "29:07"),
    ("back to center, ADS",        "29:07", "29:04"),
    ("walking + ADS, up/down cycles", "29:04", "28:57"),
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
    print(f"pawns found: {len(census.pawns)}")
    pawn = census.pawns[0]
    print(f"pawn handle: {pawn.hex()}")

    def collect(marker: bytes, marker_len: int):
        out = []
        for g in groups:
            ms = bridge.ms_at_frame(g.frame)
            for rec in g.records:
                if rec.handle != pawn:
                    continue
                p = rec.payload_start
                end = p + rec.length
                o = stream.find(marker, p, end)
                qo = o + marker_len + 16  # quat starts after marker+xyz+pad1
                if o == -1 or qo + 16 > end:
                    continue
                x, y, z = struct.unpack("<fff", stream[o + marker_len:o + marker_len + 12])
                pad1 = struct.unpack("<f", stream[o + marker_len + 12:qo])[0]
                qx, qy, qz, qw = struct.unpack("<ffff", stream[qo:qo + 16])
                norm = qx * qx + qy * qy + qz * qz + qw * qw
                out.append((ms, qx, qy, qz, qw, norm, pad1, x, y, z))
        return out

    samples = collect(BMA, 6)
    bmb_samples = collect(BMB, 5)
    print(f"BMA head-bone samples on pawn: {len(samples)}")
    print(f"BMB chest-bone samples on pawn: {len(bmb_samples)}")
    if samples:
        norms = [s[5] for s in samples]
        print(f"quaternion norm: min={min(norms):.4f} max={max(norms):.4f} "
              f"mean={sum(norms)/len(norms):.4f}")
        pads = [s[6] for s in samples]
        print(f"pad-after-xyz field: min={min(pads):.4f} max={max(pads):.4f} "
              f"mean={sum(pads)/len(pads):.4f}")

    def deg(a: float, b: float) -> float:
        return math.degrees(2.0 * math.atan2(a, b))

    def report(name: str, data: list):
        print(f"\n=== {name} ===")
        for label, hi, lo in WINDOWS:
            hi_ms, lo_ms = mmss(hi), mmss(lo)
            win = [s for s in data if lo_ms <= s[0] <= hi_ms]
            n = len(win)
            print(f"\n{label}  [{hi}-{lo}]  n={n}")
            if not n:
                continue
            for nm, idx in (("qx", 1), ("qy", 2), ("qz", 3), ("qw", 4)):
                vals = [s[idx] for s in win]
                print(f"  {nm}: min={min(vals):+.4f} max={max(vals):+.4f} "
                      f"mean={sum(vals)/n:+.4f}")
            for nm, idx in (("angle_x(qx,qw)", 1), ("angle_y(qy,qw)", 2),
                            ("angle_z(qz,qw)", 3)):
                angles = [deg(s[idx], s[4]) for s in win]
                print(f"  {nm}: min={min(angles):+7.2f} max={max(angles):+7.2f} "
                      f"mean={sum(angles)/n:+7.2f}")

    report("BMA (head)", samples)
    report("BMB (chest)", bmb_samples)
    return 0


if __name__ == "__main__":
    sys.exit(main())
