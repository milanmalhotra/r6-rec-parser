"""Scratch: decode the event-region property-update grammar.

Extracts, across the whole stream:
  - clock-ms property (0x6C463718 / bytes 1837466c) updates -> offset->ms map
  - username-bridge records (property bytes 5be84728): handle -> username
  - a target property (default b6f474a3) updates: (offset, handle, value)
then correlates: per-handle value sequences with ms timestamps and usernames.

Grammar (reverse-engineered from raw dumps, Tower R01):
  23 <handle4> 00000000 <prop4> <type> <value>   full-form update
  22 <prop4> <type> <value>                       continuation (current handle)
  type: 01=u8, 04=u32, 08=u64; strings: <len><bytes> directly after prop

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
NAME_PROP = bytes.fromhex("5be84728")


def load_stream(rec_path: Path) -> bytes:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def find_all(stream: bytes, needle: bytes, start=0, end=None):
    end = len(stream) if end is None else end
    i = start
    while (i := stream.find(needle, i, end)) != -1:
        yield i
        i += 1


def clock_ms_table(stream: bytes) -> list[tuple[int, int]]:
    """All (offset, ms) from full-form clock updates: 23 <h4> 00000000 1837466c 04 <u32>."""
    out = []
    for i in find_all(stream, CLOCK_PROP):
        # full form: prop at i, handle at i-8, marker 23 at i-9, pad check
        if i >= 9 and stream[i - 9] == 0x23 and stream[i - 4:i] == b"\x00\x00\x00\x00":
            if stream[i + 4] == 0x04:
                ms = int.from_bytes(stream[i + 5:i + 9], "little")
                out.append((i, ms))
        elif i >= 1 and stream[i - 1] == 0x22 and stream[i + 4] == 0x04:
            ms = int.from_bytes(stream[i + 5:i + 9], "little")
            out.append((i, ms))
    return out


def bridges(stream: bytes) -> list[tuple[int, str, str]]:
    """All (offset, handle_hex, username) from name-property records."""
    out = []
    for i in find_all(stream, NAME_PROP):
        ln = stream[i + 4]
        if not (1 <= ln <= 20):
            continue
        raw = stream[i + 5:i + 5 + ln]
        try:
            name = raw.decode()
        except UnicodeDecodeError:
            continue
        if not all(31 < ord(c) < 127 for c in name):
            continue
        # handle: full form has <h4> 00000000 immediately before prop
        handle = None
        if stream[i - 4:i] == b"\x00\x00\x00\x00":
            handle = stream[i - 8:i - 4].hex()
        out.append((i, handle, name))
    return out


def prop_updates(stream: bytes, prop: bytes, type_byte_expected=None):
    """All (offset, handle_hex_or_None, type, value_int) for a property hash."""
    out = []
    for i in find_all(stream, prop):
        t = stream[i + 4]
        if t == 0x01:
            v = stream[i + 5]
        elif t == 0x04:
            v = int.from_bytes(stream[i + 5:i + 9], "little")
        elif t == 0x08:
            v = int.from_bytes(stream[i + 5:i + 13], "little")
        else:
            continue
        handle = None
        if i >= 9 and stream[i - 9] in (0x23, 0x18, 0x1b) and stream[i - 4:i] == b"\x00\x00\x00\x00":
            handle = stream[i - 8:i - 4].hex()
        elif i >= 1 and stream[i - 1] not in (0x22, 0x26):
            continue  # not a recognizable update form
        out.append((i, handle, t, v))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rec", type=Path)
    ap.add_argument("--prop", default="b6f474a3", help="property hash bytes hex (as they appear in stream)")
    args = ap.parse_args()

    stream = load_stream(args.rec)
    tt = clock_ms_table(stream)
    print(f"{len(tt)} clock-ms updates; range "
          f"{tt[0] if tt else None} .. {tt[-1] if tt else None}")
    if tt:
        ms_vals = [m for _, m in tt]
        print(f"ms min={min(ms_vals)} max={max(ms_vals)}")

    def ms_at(offset):
        before = after = None
        for off, m in tt:
            if off <= offset:
                before = m
            else:
                after = m
                break
        return before, after

    br = bridges(stream)
    print(f"\n{len(br)} username-bridge records")
    by_handle = defaultdict(set)
    for off, h, name in br:
        by_handle[h].add(name)
    for h, names in sorted(by_handle.items(), key=lambda kv: str(kv[0])):
        offs = [off for off, hh, _ in br if hh == h]
        mss = sorted({ms_at(o)[0] for o in offs})
        print(f"  handle={h} names={sorted(names)} n={len(offs)} ms_before={mss[:8]}")

    prop = bytes.fromhex(args.prop)
    ups = prop_updates(stream, prop)
    print(f"\n{len(ups)} updates for prop {args.prop}")
    by_h = defaultdict(list)
    for off, h, t, v in ups:
        by_h[h].append((off, t, v))
    for h, seq in sorted(by_h.items(), key=lambda kv: -len(kv[1]))[:30]:
        print(f"  handle={h} n={len(seq)}")
        for off, t, v in seq[:60]:
            mb, ma = ms_at(off)
            print(f"    off={off} ms=({mb}->{ma}) type={t:#04x} value={v}")


if __name__ == "__main__":
    sys.exit(main())
