"""Scratch: find where a weapon entity handle is defined/linked to an owner.
Lists all occurrences of the handle across the stream with 64B context around
the first few, and any full-form property records ON that handle.
Usage: scratch_weapon_owner.py <rec> <handle_hex> [limit]
Not committed as product code - throwaway research instrument.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader


def main():
    rec_path = Path(sys.argv[1])
    handle = bytes.fromhex(sys.argv[2])
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else 12

    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    n = len(stream)

    occs = []
    i = stream.find(handle)
    while i != -1:
        occs.append(i)
        i = stream.find(handle, i + 1)
    print(f"{len(occs)} occurrences of {handle.hex()} in {n} bytes")
    print(f"first={occs[0] if occs else None} ({occs[0]/n:.2%}) last={occs[-1] if occs else None}")

    for i in occs[:limit]:
        pre = stream[i - 48:i].hex()
        post = stream[i + 4:i + 52].hex()
        marker = stream[i - 1]
        print(f"\noff={i} ({i/n:.2%}) marker_before={marker:02x}")
        print(f"  pre : ...{pre}")
        print(f"  post: {post}...")


if __name__ == "__main__":
    sys.exit(main())
