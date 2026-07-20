"""Scratch: analyze controlled recording 3 (Match-2026-07-19_15-20-16-8216,
Border, solo Zofia, match 7c6c40b7-...-7010b10218a3).

Session-3 targets: floor transitions (stairs + fall), rappel (incl. lateral
move, corner swing, rappel-sprint, swing-in), melee, launcher shot, hard
breach, ADS shooting/recoil, leans.

Ground truth: user's written action log (game clock, counting down), entered
below before analysis. Same instruments as sessions 1-2
(scratch_position_hunt.load_stream, BMA tick bridge from rec2).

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
    r"\MatchReplay\Match-2026-07-19_15-20-16-8216\Match-2026-07-19_15-20-16-8216-R01.rec"
)

SIG = bytes.fromhex("607385fe")
POS_TAGS = {"b001", "b801", "b803", "bc01"}
QUAT_TAG = "b802"

# User action log (mm:ss game clock, counts down) - written before parsing.
ACTIONS = [
    ("29:5x", "spawn EXT Valley, sprint toward building"),
    ("29:45", "reach barricade, start melee-ing it"),
    ("29:33", "arrive at stairs (was sprinting)"),
    ("29:32", "start REGULAR WALK down stairs"),
    ("29:29", "reach bottom, turn around"),
    ("29:25", "start REGULAR WALK up stairs"),
    ("29:22", "reach top, walk to ledge"),
    ("29:15", "fall off ledge"),
    ("29:14", "land"),
    ("29:11", "run up stairs"),
    ("29:06", "equip Zofia launcher"),
    ("29:05", "fire launcher (breaks barricade)"),
    ("29:00", "pull out + use hard breach gadget"),
    ("28:53", "go into rappel"),
    ("28:5x", "rappel down then up"),
    ("28:45", "start moving RIGHT on rappel"),
    ("28:42", "reach corner, swing around"),
    ("28:4x", "back around corner same direction came from"),
    ("28:38", "start SPRINTING along wall on rappel"),
    ("28:35", "swing in over ledge, off rappel"),
    ("28:29", "start shooting ADS, no recoil control"),
    ("28:26", "reload"),
    ("28:2x", "ADS + lean a couple times"),
    ("28:20", "start shooting ADS with recoil control"),
    ("28:1x", "hold trigger, stop 1s, shoot again"),
    ("28:16", "reload, then shoot again"),
]


def mmss_to_ms(mmss: str) -> int:
    m, s = mmss.split(":")
    return (int(m) * 60 + int(s)) * 1000


def fmt_ms(ms: float) -> str:
    return f"{int(ms)//60000}:{(int(ms)//1000)%60:02d}.{int(ms)%1000:03d}"


def build(stream: bytes):
    """Returns (ms_at, positions, yaws, extras_ms) using the FRAME-COUNTER
    bridge discovered via the record walker (scratch_rec3_walker2.py):

    The movement section is a chain of [handle xxxx00f0][0u32][len][payload]
    records; each 127000f0 (player pawn) record is followed by a 14-byte
    tail whose first u32 is a frame counter incrementing by 5 per tick
    (~144Hz sim, every 5th frame recorded). Counter -> ms is linear; the
    slope comes from regressing property-region frame seqs against the
    exact property clock, and the offset is fixed with ONE anchor (the
    launcher ammo event at 29:05.995). Gun bursts + user log stay held out
    for validation.
    """
    from tools.research.scratch_rec3_walker2 import walk
    from tools.research.scratch_packet_frames import find_packets

    clock = ClockTable(stream)

    # slope: property frames [seq][len][00x4 04][innerlen] with exact clock ms
    pairs = []
    for off, seq, length, payload in find_packets(
            stream, clock.region_start - 17, len(stream)):
        ms = clock.ms_at(off + 17)
        if ms is not None:
            pairs.append((seq, ms))
    n = len(pairs)
    sx = sum(s for s, _ in pairs)
    sy = sum(m for _, m in pairs)
    sxx = sum(s * s for s, _ in pairs)
    sxy = sum(s * m for s, m in pairs)
    slope = (n * sxy - sx * sy) / (n * sxx - sx * sx)  # ms per seq unit (<0)
    intercept = (sy - slope * sx) / n
    print(f"frame-seq regression: n={n} slope={slope:.6f} ms/unit "
          f"(~{abs(1000/slope):.2f} Hz)  intercept={intercept:.1f}")

    # player tick records + counters from the movement-section walk
    ticks = []          # (offset, counter)
    extras_off = []     # extra BMA hits inside firing-tick payloads
    BMA = bytes.fromhex("020070889858")
    for it in walk(stream, 0, clock.region_start):
        if it[0] != "rec":
            continue
        _, off, handle, ln, poff = it
        if handle != "127000f0" or ln < 8:
            continue  # len-4 stubs have a 42B tail with different layout
        ctr = int.from_bytes(stream[poff + ln:poff + ln + 4], "little")
        ticks.append((off, ctr))
        # count BMA sigs inside the payload; >1 means extra bone sub-record
        n_bma = stream.count(BMA, poff, poff + ln)
        if n_bma > 1:
            extras_off.append(off)

    # keep only counters forming a sane monotonic chain. Measured delta
    # distribution: 5 (x3257), 0 (x68, same-tick duplicate records), rare
    # 1-16 frame hiccups, plus garbage at spawn and in the post-round tail.
    # Longest non-decreasing chain over candidate starts handles all of it.
    clean = [t for t in ticks if t[1] < 100_000]
    best = []
    for s in range(min(20, len(clean))):
        chain = [clean[s]]
        for off, c in clean[s + 1:]:
            if 0 <= c - chain[-1][1] <= 20000:
                chain.append((off, c))
        if len(chain) > len(best):
            best = chain
    ticks = best
    tick_offs = [o for o, _ in ticks]
    tick_ctrs = [c for _, c in ticks]

    # The movement counter shares the property frames' sequence space
    # (movement 16..16431 vs property 152..16429; regression puts seq 152 at
    # 29:59.944 = round start). So the regression line IS the bridge - no
    # anchor fitting. Validated: fall landing decoded 29:14.66 (logged
    # 29:14); reload/melee/equip animation clusters match the log (see
    # extras section - the "extra BMA" is an upper-body animation overlay
    # sub-record, NOT per-shot).
    def ms_at(off: int) -> float:
        i = bisect_right(tick_offs, off) - 1
        return slope * tick_ctrs[max(i, 0)] + intercept

    extras_ms = [ms_at(o) for o in extras_off]
    positions, yaws = [], []
    for o in find_all(stream, SIG):
        tag = stream[o + 4:o + 6].hex()
        if tag in POS_TAGS:
            x, y, z = struct.unpack("<fff", stream[o + 6:o + 18])
            # Wide sanity filter: rec3 roams EXT Valley, not just the 2F box.
            if all(math.isfinite(v) and abs(v) < 2000 for v in (x, y, z)):
                positions.append((ms_at(o), x, y, z))
        elif tag == QUAT_TAG:
            qx, qy, qz, qw = struct.unpack("<ffff", stream[o + 6:o + 22])
            if abs(qx) < 0.05 and abs(qy) < 0.05 and abs(qz * qz + qw * qw - 1.0) < 0.05:
                yaws.append((ms_at(o), 2.0 * math.atan2(qz, qw)))
    print(f"player ticks={len(ticks)} counter {tick_ctrs[0]}..{tick_ctrs[-1]} "
          f"packets={len(clock._table)} firing-ticks={len(extras_off)}")
    return ms_at, positions, yaws, extras_ms


def speed_profile(positions, t_hi_ms, t_lo_ms):
    pts = [p for p in positions if t_lo_ms <= p[0] <= t_hi_ms]
    if len(pts) < 2:
        return None, 0.0, len(pts)
    dist = sum(math.dist(a[1:4], b[1:4]) for a, b in zip(pts, pts[1:]))
    dt = (pts[0][0] - pts[-1][0]) / 1000.0
    return (dist / dt if dt > 0 else None), dist, len(pts)


def main() -> int:
    stream = load_stream(REC)
    print(f"stream length: {len(stream)}")
    ms_at, positions, yaws, extras_ms = build(stream)
    print(f"{len(positions)} position keyframes, {len(yaws)} yaw keyframes")

    if positions:
        xs = [p[1] for p in positions]
        ys = [p[2] for p in positions]
        zs = [p[3] for p in positions]
        print(f"coord ranges: x [{min(xs):.1f}, {max(xs):.1f}]  "
              f"y [{min(ys):.1f}, {max(ys):.1f}]  z [{min(zs):.1f}, {max(zs):.1f}]")

    print("\n=== Speed windows (from user log) ===")
    windows = [
        ("SPRINT to building",   "29:56", "29:46"),
        ("MELEE barricade",      "29:45", "29:36"),
        ("SPRINT to stairs",     "29:35", "29:33"),
        ("WALK DOWN stairs",     "29:32", "29:29"),
        ("turn at bottom",       "29:29", "29:26"),
        ("WALK UP stairs",       "29:25", "29:22"),
        ("walk to ledge",        "29:22", "29:16"),
        ("FALL off ledge",       "29:15", "29:13"),
        ("run to stairs + up",   "29:13", "29:07"),
        ("launcher equip+shot",  "29:06", "29:04"),
        ("hard breach",          "29:00", "28:55"),
        ("RAPPEL down/up",       "28:53", "28:46"),
        ("RAPPEL move right",    "28:45", "28:42"),
        ("RAPPEL corner+back",   "28:42", "28:39"),
        ("RAPPEL sprint",        "28:38", "28:35"),
        ("shoot uncontrolled",   "28:29", "28:26"),
        ("lean block",           "28:25", "28:21"),
        ("shoot controlled",     "28:20", "28:17"),
        ("reload + shoot",       "28:16", "28:12"),
    ]
    for label, hi, lo in windows:
        v, dist, n = speed_profile(positions, mmss_to_ms(hi), mmss_to_ms(lo))
        vs = f"{v:.2f} m/s" if v is not None else "  (n<2)  "
        print(f"  {label:22s} {hi}->{lo}: {vs}  dist={dist:6.2f} m  keyframes={n}")

    print("\n=== z profile: stairs down (29:33-29:28) ===")
    for t, x, y, z in positions:
        if mmss_to_ms("29:28") <= t <= mmss_to_ms("29:33"):
            print(f"  {fmt_ms(t)}  x={x:8.2f} y={y:8.2f} z={z:7.2f}")

    print("\n=== z profile: stairs up (29:26-29:21) ===")
    for t, x, y, z in positions:
        if mmss_to_ms("29:21") <= t <= mmss_to_ms("29:26"):
            print(f"  {fmt_ms(t)}  x={x:8.2f} y={y:8.2f} z={z:7.2f}")

    print("\n=== z profile: FALL (29:17-29:12) ===")
    for t, x, y, z in positions:
        if mmss_to_ms("29:12") <= t <= mmss_to_ms("29:17"):
            print(f"  {fmt_ms(t)}  x={x:8.2f} y={y:8.2f} z={z:7.2f}")

    print("\n=== z profile: RAPPEL (28:54-28:34) ===")
    for t, x, y, z in positions:
        if mmss_to_ms("28:34") <= t <= mmss_to_ms("28:54"):
            print(f"  {fmt_ms(t)}  x={x:8.2f} y={y:8.2f} z={z:7.2f}")

    # === extras vs exact-ms ammo events (property log) ===
    clock = ClockTable(stream)
    AMMO = bytes.fromhex("77ca96de")
    ammo = []
    for i in find_all(stream, AMMO, start=clock.region_start):
        if stream[i - 9] == 0x23 and stream[i - 4:i] == b"\x00\x00\x00\x00" \
                and stream[i + 4] == 0x04:
            ent = stream[i - 8:i - 4].hex()
            mag = int.from_bytes(stream[i + 5:i + 9], "little")
            ammo.append((clock.ms_at(i), ent, mag))
    print(f"\n=== extras ({len(extras_ms)}) vs ammo events ({len(ammo)}) ===")
    from collections import Counter
    buckets = Counter()
    for t in extras_ms:
        buckets[f"{int(t)//60000}:{(int(t)//1000)%60:02d}"] += 1
    print("extras per second (mm:ss: count):")
    for k in sorted(buckets, reverse=True):
        print(f"  {k}: {buckets[k]}")
    # nearest-extra delta for each ammo event
    ex = sorted(extras_ms)
    deltas = []
    for ms, ent, mag in ammo:
        if ms is None:
            continue
        j = bisect_right(ex, ms)
        cand = [ex[k] for k in (j - 1, j) if 0 <= k < len(ex)]
        if cand:
            deltas.append(min(abs(c - ms) for c in cand))
    if deltas:
        ds = sorted(deltas)
        print(f"nearest-extra delta per ammo event: p50={ds[len(ds)//2]:.0f}ms "
              f"p90={ds[len(ds)*9//10]:.0f}ms max={ds[-1]:.0f}ms  (n={len(ds)})")

    return 0


if __name__ == "__main__":
    sys.exit(main())
