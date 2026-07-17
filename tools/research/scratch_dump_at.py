"""Scratch: dump raw hex around given absolute stream offsets, with a simple
TLV annotation pass ([22|23][hash4][type][value] chains where they parse).
Usage: scratch_dump_at.py <file.rec> <offset[:before:after]> ...
Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader


def load_stream(rec_path: Path) -> bytes:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def hexdump(stream, start, end, mark=None):
    for base in range(start, end, 16):
        chunk = stream[base:base + 16]
        hx = " ".join(f"{b:02x}" for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        star = " <" if mark is not None and base <= mark < base + 16 else ""
        print(f"  {base:>10}  {hx:<48}  {asc}{star}")


def main():
    rec_path = Path(sys.argv[1])
    stream = load_stream(rec_path)
    for spec in sys.argv[2:]:
        parts = spec.split(":")
        off = int(parts[0])
        before = int(parts[1]) if len(parts) > 1 else 160
        after = int(parts[2]) if len(parts) > 2 else 320
        print(f"=== offset {off} (window {off-before}..{off+after}) ===")
        hexdump(stream, off - before, off + after, mark=off)
        print()


if __name__ == "__main__":
    sys.exit(main())
