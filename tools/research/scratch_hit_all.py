"""Scratch: dump ALL 23-form 252676c9 hit events across the whole stream with
offsets, relative position, hp values, and fraction props.
Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader

HIT_PROP = bytes.fromhex("252676c9")
FRAC_AFTER = bytes.fromhex("08bf9dfb")
FRAC_BEFORE = bytes.fromhex("dd7b52c9")


def find_all(stream, needle, start=0):
    i = stream.find(needle, start)
    while i != -1:
        yield i
        i = stream.find(needle, i + 1)


def main():
    rec_path = Path(sys.argv[1])
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    n = len(stream)

    for i in find_all(stream, HIT_PROP):
        if not (i >= 9 and stream[i - 9] == 0x23 and stream[i - 4:i] == b"\x00\x00\x00\x00"):
            continue
        if stream[i + 4] != 0x04:
            continue
        handle = stream[i - 8:i - 4].hex()
        hp_after = int.from_bytes(stream[i + 5:i + 9], "little")
        p = i + 9
        fa = fb = None
        for _ in range(8):
            if p >= n or stream[p] != 0x22:
                break
            prop = stream[p + 1:p + 5]
            t = stream[p + 5]
            step = {0x01: 7, 0x04: 10, 0x08: 14}.get(t)
            if step is None:
                break
            if prop == FRAC_AFTER and t == 0x04:
                fa = struct.unpack("<f", stream[p + 6:p + 10])[0]
            elif prop == FRAC_BEFORE and t == 0x04:
                fb = struct.unpack("<f", stream[p + 6:p + 10])[0]
            p += step
        print(f"off={i-9} ({(i-9)/n:.2%}) handle={handle} hp_after={hp_after} "
              f"frac_after={fa} frac_before={fb}")


if __name__ == "__main__":
    sys.exit(main())
