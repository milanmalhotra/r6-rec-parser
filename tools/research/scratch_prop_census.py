"""Scratch: census all 23-form property updates in the event region, and rank
properties by how well their occurrence times cluster at known ground-truth
combat seconds (kills + verified non-kill hit).

23-form: 23 <handle4> 00000000 <prop4> <type in 01/04/08> <value>

Usage:
  scratch_prop_census.py <rec> --gt 83,77,72,38,35,34,32
Not committed as product code - throwaway research instrument.
"""
import argparse
import struct
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader

CLOCK_PROP = bytes.fromhex("1837466c")


def load_stream(rec_path: Path) -> bytes:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def find_all(stream: bytes, needle: bytes, start=0, end=None):
    end = len(stream) if end is None else end
    i = stream.find(needle, start, end)
    while i != -1:
        yield i
        i = stream.find(needle, i + 1, end)


def clock_table(stream: bytes):
    out = []
    for i in find_all(stream, CLOCK_PROP):
        if stream[i + 4] == 0x04:
            prev_ok = (i >= 9 and stream[i - 9] == 0x23 and stream[i - 4:i] == b"\x00\x00\x00\x00") or \
                      (i >= 1 and stream[i - 1] == 0x22)
            if prev_ok:
                out.append((i, int.from_bytes(stream[i + 5:i + 9], "little")))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rec", type=Path)
    ap.add_argument("--gt", default="", help="known combat clock-seconds, comma-separated")
    ap.add_argument("--tol", type=int, default=900, help="ms tolerance")
    ap.add_argument("--max-count", type=int, default=3000)
    ap.add_argument("--min-count", type=int, default=2)
    args = ap.parse_args()

    gts = [int(x) * 1000 for x in args.gt.split(",") if x] if args.gt else []
    stream = load_stream(args.rec)
    tt = clock_table(stream)
    # event region: from first occurrence of the max ms value onward
    max_ms = max(m for _, m in tt)
    region_start = next(o for o, m in tt if m == max_ms)
    print(f"clock table {len(tt)} entries, max_ms={max_ms}, region_start={region_start} "
          f"({region_start/len(stream):.1%} of {len(stream)})")
    tt_region = [(o, m) for o, m in tt if o >= region_start]

    def ms_at(offset):
        # binary search on tt_region
        lo, hi = 0, len(tt_region)
        while lo < hi:
            mid = (lo + hi) // 2
            if tt_region[mid][0] <= offset:
                lo = mid + 1
            else:
                hi = mid
        return tt_region[lo - 1][1] if lo else None

    # scan region for 23-form updates
    data = stream
    n = len(data)
    props = defaultdict(list)  # prop_hex -> list of (offset, handle_hex, type, value)
    i = data.find(b"\x23", region_start)
    count = 0
    while i != -1 and i + 14 <= n:
        if data[i + 5:i + 9] == b"\x00\x00\x00\x00":
            t = data[i + 13]
            if t in (0x01, 0x04, 0x08):
                handle = data[i + 1:i + 5].hex()
                prop = data[i + 9:i + 13].hex()
                if t == 0x01:
                    v = data[i + 14] if i + 15 <= n else None
                elif t == 0x04:
                    v = int.from_bytes(data[i + 14:i + 18], "little")
                else:
                    v = int.from_bytes(data[i + 14:i + 22], "little")
                props[prop].append((i, handle, t, v))
                count += 1
        i = data.find(b"\x23", i + 1)
    print(f"{count} 23-form updates, {len(props)} distinct props")

    if not gts:
        for prop, ups in sorted(props.items(), key=lambda kv: -len(kv[1]))[:40]:
            print(f"  prop={prop} n={len(ups)}")
        return

    # rank props by GT coverage
    scored = []
    for prop, ups in props.items():
        if not (args.min_count <= len(ups) <= args.max_count):
            continue
        mss = [ms_at(o) for o, _, _, _ in ups]
        mss = [m for m in mss if m is not None]
        if not mss:
            continue
        covered = sum(1 for g in gts if any(abs(m - g) <= args.tol for m in mss))
        # penalize props that fire all the time: fraction of updates near GT
        near = sum(1 for m in mss if any(abs(m - g) <= args.tol for g in gts))
        scored.append((covered, near / len(mss), prop, len(ups), mss))
    scored.sort(key=lambda s: (-s[0], -s[1]))
    print(f"\n=== props ranked by GT coverage (gt={args.gt}, tol={args.tol}ms) ===")
    for covered, frac, prop, cnt, mss in scored[:25]:
        uniq_s = sorted({round(m / 1000) for m in mss}, reverse=True)
        print(f"prop={prop} covered={covered}/{len(gts)} near_frac={frac:.2f} n={cnt} secs={uniq_s[:30]}")


if __name__ == "__main__":
    sys.exit(main())
