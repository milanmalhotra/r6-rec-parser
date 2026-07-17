"""Scratch: dump every 23-form update of given property hashes with handle,
exact ms bracket, value, and optional raw context.
Usage: scratch_prop_detail.py <rec> prop1,prop2 [--ctx 48]
Not committed as product code - throwaway research instrument.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.scratch_prop_census import load_stream, clock_table, find_all


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rec", type=Path)
    ap.add_argument("props")
    ap.add_argument("--ctx", type=int, default=0)
    args = ap.parse_args()

    stream = load_stream(args.rec)
    tt = clock_table(stream)
    max_ms = max(m for _, m in tt)
    region_start = next(o for o, m in tt if m == max_ms)
    ttr = [(o, m) for o, m in tt if o >= region_start]

    def ms_at(offset):
        lo, hi = 0, len(ttr)
        while lo < hi:
            mid = (lo + hi) // 2
            if ttr[mid][0] <= offset:
                lo = mid + 1
            else:
                hi = mid
        b = ttr[lo - 1][1] if lo else None
        a = ttr[lo][1] if lo < len(ttr) else None
        return b, a

    for prop_hex in args.props.split(","):
        prop = bytes.fromhex(prop_hex)
        print(f"=== prop {prop_hex} (23-form updates in event region) ===")
        for i in find_all(stream, prop, start=region_start):
            if not (i >= 9 and stream[i - 9] == 0x23 and stream[i - 4:i] == b"\x00\x00\x00\x00"):
                continue
            t = stream[i + 4]
            if t == 0x01:
                v = stream[i + 5]
            elif t == 0x04:
                v = int.from_bytes(stream[i + 5:i + 9], "little")
            elif t == 0x08:
                v = int.from_bytes(stream[i + 5:i + 13], "little")
            else:
                continue
            handle = stream[i - 8:i - 4].hex()
            mb, ma = ms_at(i)
            line = f"  off={i-9} ms=({mb}->{ma}) handle={handle} type={t:#04x} value={v} ({v:#x})"
            print(line)
            if args.ctx:
                print(f"    ctx after: {stream[i:i + args.ctx].hex()}")
        print()


if __name__ == "__main__":
    sys.exit(main())
