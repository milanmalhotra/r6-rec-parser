"""Scratch: phase-5 aim-ray record framing, the reproduction path for session 4
of `docs/research/phase-5-findings.md`.

Selects movement-section records (recparser.movement.walk_movement) whose
payload starts with the tag 607385fe 38010100, parses the item list that
begins at payload offset +122 (count byte, then kind-sized items), and
collapses consecutive byte-identical directions per handle into bullets.
Reports the grammar coverage, the handle census, the bullet count per handle,
the +32 distance sentinel candidates, and the untagged byte-shape matches
that the tag test excludes.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\scratch_rays_framing.py <file.rec> [--bullets]
"""
import argparse
import bisect
import math
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.movement import walk_movement  # noqa: E402
from recparser.positions import build_bridge  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402
from tools.research.dump_records import load_stream  # noqa: E402
from tools.research.scratch_phase5_rays import extract_entries  # noqa: E402

TAG = bytes.fromhex("607385fe38010100")
ITEMS_AT = 122
RAY_KIND = 0x06
ITEM_SIZES = {0x03: 0, 0x04: 4, 0x06: 44, 0x0a: 12}


def item_size(p: bytes, i: int) -> int | None:
    k = p[i]
    if k == 0x02:
        return 2 * p[i + 2]
    return ITEM_SIZES.get(k)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rec", type=Path)
    ap.add_argument("--bullets", action="store_true",
                    help="print one line per bullet (clock, samples, pitch)")
    args = ap.parse_args()

    stream = load_stream(args.rec)
    clock = ClockTable(stream)
    end = clock.region_start
    groups = walk_movement(stream, 0, end, False, [])
    bridge = build_bridge(stream, clock)
    recs = [r for g in groups for r in g.records]
    starts = [r.offset for r in recs]

    tagged = 0
    clean = 0
    remainders: Counter = Counter()
    unknown: Counter = Counter()
    handles: Counter = Counter()
    f106: Counter = Counter()
    rays = []   # (handle, frame, direction bytes, origin, dist1, dist2, tail u32)
    for g in groups:
        for r in g.records:
            p = stream[r.payload_start:r.payload_start + r.length]
            if p[:8] != TAG:
                continue
            tagged += 1
            handles[r.handle.hex()] += 1
            f106[(r.handle.hex(), p[106:110].hex())] += 1
            n = p[ITEMS_AT]
            i = ITEMS_AT + 1
            got = 0
            ok = True
            while i < len(p) and got < n:
                sz = item_size(p, i)
                if sz is None:
                    unknown[p[i]] += 1
                    ok = False
                    break
                if p[i] == RAY_KIND:
                    o = i + 3
                    ox, oy, oz = struct.unpack_from("<fff", p, o)
                    d1, d2, tail = struct.unpack_from("<ffI", p, o + 32)
                    rays.append((r.handle, g.frame, p[o + 16:o + 28],
                                 (ox, oy, oz), d1, d2, tail))
                i += 3 + sz
                got += 1
            if ok and got == n and i == len(p):
                clean += 1
            else:
                remainders[p[i:].hex()] += 1

    print("stream=%d movement end=%d records=%d" % (len(stream), end, len(recs)))
    print("tagged records=%d clean=%d remainder=%d unknown kinds=%s"
          % (tagged, clean, sum(remainders.values()),
             {"%02x" % k: v for k, v in unknown.items()}))
    print("remainders:", remainders.most_common(3))
    print("handles:", handles.most_common(16))
    print("+106 u32 by handle:", f106.most_common(16))

    by_h: dict = defaultdict(list)
    for x in rays:
        by_h[x[0]].append(x)
    bullets = []
    for h, xs in by_h.items():
        prev = None
        for x in xs:
            if x[2] != prev:
                bullets.append([h, x[1], 1, x])
            else:
                bullets[-1][2] += 1
            prev = x[2]
    per_h = Counter(b[0].hex() for b in bullets)
    print("ray items=%d bullets=%d per handle=%s"
          % (len(rays), len(bullets), per_h.most_common(16)))
    print("samples per bullet:", sorted(Counter(b[2] for b in bullets).items()))
    d1 = Counter(x[4] for x in rays)
    print("top +32 values:", [(round(v, 4), c) for v, c in d1.most_common(4)],
          "max=%r" % max(d1))
    print("+32 minus +36:", Counter(round(x[4] - x[5], 2) for x in rays).most_common(4))
    print("+40 u32:", Counter(x[6] for x in rays).most_common(6))

    entries = extract_entries(stream, end)
    where: Counter = Counter()
    for e in entries:
        k = bisect.bisect_right(starts, e["off"]) - 1
        r = recs[k] if k >= 0 else None
        if r is None or not (r.payload_start <= e["off"] < r.payload_start + r.length):
            where["outside records"] += 1
        else:
            where[stream[r.payload_start:r.payload_start + 8].hex()] += 1
    print("byte-shape entries=%d by enclosing tag:" % len(entries), where.most_common(6))

    if args.bullets:
        for h, frame, n, x in bullets:
            dz = struct.unpack("<fff", x[2])[2]
            pitch = math.degrees(math.asin(max(-1.0, min(1.0, dz))))
            ms = bridge.ms_at_frame(frame)
            print("  %s clock=%9.3f samples=%2d pitch=%+7.2f range=%.2f"
                  % (h.hex(), ms / 1000.0, n, pitch, x[4]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
