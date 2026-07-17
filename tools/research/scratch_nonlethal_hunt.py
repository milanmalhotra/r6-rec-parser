"""Scratch: hunt for non-lethal hit records in a .rec event stream.

Three probes:
  1. Build an offset->clock table from the time signature, so any stream
     offset can be bracketed to a real round-clock window.
  2. Find every occurrence of given usernames (length-prefixed and raw) in
     the stream, bracket each by clock window, and classify context.
  3. Classify every match_feedback-signature (5934e58b04) record by its
     size byte and following 5-byte indicator, to see whether any indicator
     other than the kill indicator (22d9133cba) exists.

Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.scan import scan
from recparser.stream import ByteReader

TIME_SIG = bytes.fromhex("1f07efc9")
MF_SIG = bytes.fromhex("5934e58b04")
KILL_INDICATOR = bytes.fromhex("22d9133cba")


def load_stream(rec_path: Path) -> bytes:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def build_time_table(stream: bytes) -> list[tuple[int, int]]:
    """[(offset_after_sig, clock_seconds), ...] in stream order."""
    out = []
    for h in scan(stream, [TIME_SIG]):
        off = h.offset
        # read_time: r.uint32() -- ByteReader.uint32 semantics
        r = ByteReader(stream, off)
        try:
            t = r.uint32()
        except Exception:
            continue
        out.append((off, t))
    return out


def clock_at(time_table: list[tuple[int, int]], offset: int) -> tuple[int | None, int | None]:
    """(clock_before, clock_after) bracketing this offset."""
    before = None
    after = None
    for off, t in time_table:
        if off <= offset:
            before = t
        else:
            after = t
            break
    return before, after


def main():
    rec_path = Path(sys.argv[1])
    usernames = sys.argv[2:]
    stream = load_stream(rec_path)
    print(f"stream length {len(stream)}")

    tt = build_time_table(stream)
    print(f"{len(tt)} time records; first={tt[0] if tt else None} last={tt[-1] if tt else None}")
    # sanity: show clock progression summary (min/max, monotonic?)
    clocks = [t for _, t in tt]
    print(f"clock values: min={min(clocks)} max={max(clocks)}")

    print()
    print("=== match_feedback signature classification ===")
    mf_hits = scan(stream, [MF_SIG])
    print(f"{len(mf_hits)} hits for {MF_SIG.hex()}")
    classes = Counter()
    examples = {}
    for h in mf_hits:
        p = h.offset + 38
        if p + 6 > len(stream):
            continue
        size = stream[p]
        ind = stream[p + 1:p + 6]
        key = (size, ind.hex())
        classes[key] += 1
        if key not in examples:
            examples[key] = h.offset
    for (size, ind), n in classes.most_common():
        cb, ca = clock_at(tt, examples[(size, ind)])
        print(f"  size={size:#04x} indicator={ind} count={n} first_at={examples[(size, ind)]} (clock {cb}->{ca})")

    for uname in usernames:
        print()
        print(f"=== occurrences of username {uname!r} ===")
        needle = uname.encode()
        start = 0
        occ = []
        while (i := stream.find(needle, start)) != -1:
            occ.append(i)
            start = i + 1
        print(f"{len(occ)} raw occurrences")
        for i in occ:
            cb, ca = clock_at(tt, i)
            # length-prefix check: preceding byte == len(uname)?
            plen = stream[i - 1] if i >= 1 else None
            # 16 bytes of context before, aligned to preceding-length-byte
            ctx_before = stream[max(0, i - 24):i].hex()
            ctx_after = stream[i + len(needle):i + len(needle) + 24].hex()
            print(f"  off={i} clock=({cb}->{ca}) prefixlen={'Y' if plen == len(needle) else 'n'} "
                  f"before=..{ctx_before} after={ctx_after}..")


if __name__ == "__main__":
    sys.exit(main())
