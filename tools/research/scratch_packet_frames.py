"""Scratch: parse the live-region packet framing directly
([seq u32 LE][len u32 LE][00 00 00 00 04][innerlen u32 = len-0x11][payload],
per docs/research/phase-2-findings.md session 10) and dump whole packets,
so we can see ALL payload bytes - not just the 22/23-form property updates
already catalogued. Motivation: during stand-still windows the stream shows
a steady 64-byte stride per clock tick but a clock record is only ~18 bytes,
leaving ~46 bytes/packet unaccounted for - position telemetry could be
riding there in a non-property encoding.

Usage:
  venv\\Scripts\\python tools\\research\\scratch_packet_frames.py [--at MS] [--n 10]

Not committed as product code - throwaway research instrument.
"""
import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.scratch_position_hunt import load_stream, REC  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402


def find_packets(stream: bytes, start: int, end: int):
    """Yield (offset, seq, length, payload) for each framed packet.
    Frame: [seq u32][len u32][00 00 00 00 04][innerlen u32 == len-0x11][payload].
    Validation: the 5 marker bytes and the innerlen relationship."""
    i = start
    while i < end - 17:
        if stream[i + 8:i + 13] == b"\x00\x00\x00\x00\x04":
            seq = int.from_bytes(stream[i:i + 4], "little")
            length = int.from_bytes(stream[i + 4:i + 8], "little")
            innerlen = int.from_bytes(stream[i + 13:i + 17], "little")
            if length - innerlen == 0x11 and 0 < innerlen < 100000:
                payload = stream[i + 17:i + 17 + innerlen]
                yield (i, seq, length, payload)
                i = i + 17 + innerlen
                continue
        i += 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--at", type=int, default=None,
                    help="round-clock ms to seek near (e.g. 1792000 for 29:52)")
    ap.add_argument("--n", type=int, default=10, help="packets to dump")
    ap.add_argument("--stats", action="store_true", help="just print framing stats")
    args = ap.parse_args()

    stream = load_stream(REC)
    clock = ClockTable(stream)
    start, end = clock.region_start, len(stream)

    packets = list(find_packets(stream, start - 17, end))
    print(f"framed packets found: {len(packets)} in [{start - 17}, {end})")
    if packets:
        seqs = [p[1] for p in packets]
        lens = [len(p[3]) for p in packets]
        deltas = [b - a for a, b in zip(seqs, seqs[1:])]
        print(f"seq: first={seqs[0]} last={seqs[-1]} "
              f"monotonic={all(d > 0 for d in deltas)} "
              f"delta==1 fraction={sum(1 for d in deltas if d == 1)}/{len(deltas)}")
        import collections
        print("payload length distribution (top 12):",
              collections.Counter(lens).most_common(12))

    if args.stats:
        return 0

    if args.at is not None:
        # find first packet whose ms is <= target (clock counts down)
        sel = []
        for off, seq, length, payload in packets:
            ms = clock.ms_at(off + 17)
            if ms is not None and ms <= args.at:
                sel.append((off, seq, length, payload, ms))
                if len(sel) >= args.n:
                    break
    else:
        sel = [(o, s, l, p, clock.ms_at(o + 17)) for o, s, l, p in packets[:args.n]]

    for off, seq, length, payload, ms in sel:
        print(f"\npacket off={off} seq={seq} len={length} innerlen={len(payload)} ms={ms}")
        for i in range(0, len(payload), 16):
            row = payload[i:i + 16]
            hexs = " ".join(f"{b:02x}" for b in row)
            print(f"  +{i:04d}  {hexs}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
