"""Scratch: locate the 0x4171D3C3 block in absolute stream offsets, bracket by
round clock, and dump raw context around representative units.
Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.scan import scan
from recparser.stream import ByteReader

HEALTH_HASH = bytes.fromhex("c3d37141")  # 0x4171D3C3 LE
TIME_SIG = bytes.fromhex("1f07efc9")


def load_stream(rec_path: Path) -> bytes:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def main():
    rec_path = Path(sys.argv[1])
    stream = load_stream(rec_path)

    tt = []
    for h in scan(stream, [TIME_SIG]):
        r = ByteReader(stream, h.offset)
        try:
            t = r.uint32()
        except Exception:
            continue
        tt.append((h.offset, t))

    hits = scan(stream, [HEALTH_HASH])
    print(f"{len(hits)} health-hash hits")
    offs = [h.offset - 4 for h in hits]  # hash start
    print(f"offset range: {offs[0]} .. {offs[-1]}")
    # gaps > 64 bytes between consecutive units
    print("cluster boundaries (gap > 200 bytes):")
    prev = offs[0]
    cluster_start = offs[0]
    for o in offs[1:]:
        if o - prev > 200:
            print(f"  cluster {cluster_start}..{prev} ({prev - cluster_start} bytes)")
            cluster_start = o
        prev = o
    print(f"  cluster {cluster_start}..{prev} ({prev - cluster_start} bytes)")

    # bracket the whole block by clock
    def clock_at(offset):
        before = after = None
        for off, t in tt:
            if off <= offset:
                before = (off, t)
            else:
                after = (off, t)
                break
        return before, after

    print(f"first unit clock bracket: {clock_at(offs[0])}")
    print(f"last unit clock bracket: {clock_at(offs[-1])}")

    # dump raw hex context around the first 3 units and the climbing entity
    print()
    print("=== raw context: 96 bytes before first unit, first 160 bytes of block ===")
    o = offs[0]
    pre = stream[o - 96:o]
    blk = stream[o:o + 160]
    print(f"pre  ({o-96}..{o}): {pre.hex()}")
    print(f"block({o}..{o+160}): {blk.hex()}")

    # gaps BETWEEN consecutive units inside the block (are they 16-byte packed?)
    print()
    print("=== inter-unit gaps histogram ===")
    from collections import Counter
    gaps = Counter(offs[i + 1] - offs[i] for i in range(len(offs) - 1))
    for g, n in sorted(gaps.items()):
        print(f"  gap {g}: {n}")

    # dump full raw bytes for the first few units with wider window to check
    # the [hash][f32][entity][tag] frame assumption against surrounding bytes
    print()
    print("=== first 4 units, 64 bytes each from hash start ===")
    for o in offs[:4]:
        chunk = stream[o:o + 64]
        print(f"off={o}: {chunk.hex()}")
        vals = struct.unpack_from("<f", chunk, 4)[0]
        print(f"   f32@+4={vals:.4f} entity={chunk[8:12].hex()} tag={int.from_bytes(chunk[12:16], 'little')}")


if __name__ == "__main__":
    sys.exit(main())
