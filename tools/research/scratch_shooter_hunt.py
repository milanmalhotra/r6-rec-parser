"""Scratch: hunt for shooter identity around a specific hit event.

Locates 23-form hit events (252676c9) for a given tracker handle, prints the
enclosing packet (via [seq][len][00000000 04][innerlen] framing walked
backward/forward), and inventories every full-form handle reference in the
packet, resolving each handle to the init-region player blob where it first
appears (blob = span between consecutive player records).
Usage: scratch_shooter_hunt.py <rec> <tracker_hex> [<only_ms>]
Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader

CLOCK_PROP = bytes.fromhex("1837466c")
HIT_PROP = bytes.fromhex("252676c9")
PLAYER_SIG = bytes.fromhex("2207949bdc")


def find_all(stream, needle, start=0, end=None):
    end = len(stream) if end is None else end
    i = stream.find(needle, start, end)
    while i != -1:
        yield i
        i = stream.find(needle, i + 1, end)


def main():
    rec_path = Path(sys.argv[1])
    tracker = bytes.fromhex(sys.argv[2])
    only_ms = int(sys.argv[3]) if len(sys.argv) > 3 else None

    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)

    # player blobs
    players = []
    for i in find_all(stream, PLAYER_SIG):
        ln = stream[i + 5]
        try:
            nm = stream[i + 6:i + 6 + ln].decode()
        except UnicodeDecodeError:
            nm = "?"
        players.append((i, nm))
    init_players = [(o, n) for o, n in players if o < 1_000_000]

    def blob_of(handle: bytes):
        """first occurrence of handle in init region -> owning player blob"""
        first = stream.find(handle, 0, init_players[-1][0] + 500_000)
        if first == -1:
            return None, None
        owner = None
        for o, n in init_players:
            if o <= first:
                owner = n
            else:
                break
        return first, owner

    # clock table
    tt = []
    for i in find_all(stream, CLOCK_PROP):
        if stream[i + 4] == 0x04 and (
            (i >= 9 and stream[i - 9] == 0x23 and stream[i - 4:i] == b"\x00\x00\x00\x00")
            or (i >= 1 and stream[i - 1] == 0x22)
        ):
            tt.append((i, int.from_bytes(stream[i + 5:i + 9], "little")))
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
        return ttr[lo - 1][1] if lo else None

    needle = b"\x23" + tracker + b"\x00\x00\x00\x00" + HIT_PROP
    for i in find_all(stream, needle, start=region_start):
        ev_off = i
        ms = ms_at(i)
        if only_ms is not None and (ms is None or abs(ms - only_ms) > 200):
            continue
        print(f"=== hit event at off={ev_off} ms={ms} ===")
        # find packet start: scan backward for the framing header
        # header: [seq u32][len u32][0,0,0,0,4][innerlen u32] and offset relation
        pkt_start = None
        for back in range(17, 4000):
            p = ev_off - back
            if p < 0:
                break
            # candidate header at p: bytes p+8..p+13 == 00 00 00 00 04
            if stream[p + 8:p + 13] == b"\x00\x00\x00\x00\x04":
                ln = int.from_bytes(stream[p + 4:p + 8], "little")
                inner = int.from_bytes(stream[p + 13:p + 17], "little")
                if ln - inner == 0x11 and 0 < inner < 4000:
                    pkt_start = p
                    pkt_end = p + 17 + inner
                    break
        if pkt_start is None:
            print("  (packet framing not found; dumping +-400)")
            pkt_start, pkt_end = ev_off - 400, ev_off + 400
        seq = int.from_bytes(stream[pkt_start:pkt_start + 4], "little")
        print(f"packet {pkt_start}..{pkt_end} seq={seq}")
        # hexdump
        for base in range(pkt_start, pkt_end, 16):
            chunk = stream[base:base + 16]
            hx = " ".join(f"{b:02x}" for b in chunk)
            asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
            mark = " <" if base <= ev_off < base + 16 else ""
            print(f"  {base:>10}  {hx:<48}  {asc}{mark}")
        # handle inventory: full-form updates 23/18/1b/1a <h> 00000000 <prop>
        print("  handle references in packet:")
        seen = set()
        p = pkt_start + 17
        while p < pkt_end - 13:
            m = stream[p]
            if m in (0x23, 0x18, 0x1b, 0x1a) and stream[p + 5:p + 9] == b"\x00\x00\x00\x00":
                h = stream[p + 1:p + 5]
                prop = stream[p + 9:p + 13].hex()
                if (h, prop) not in seen:
                    seen.add((h, prop))
                    first, owner = blob_of(h)
                    print(f"    marker={m:02x} handle={h.hex()} prop={prop} "
                          f"init_first={first} blob_owner={owner}")
            # 1e-form indexed entity refs: 1e <prop4> <idx4> <handle4> 00000000
            if m == 0x1e:
                prop = stream[p + 1:p + 5].hex()
                h = stream[p + 9:p + 13]
                if stream[p + 13:p + 17] == b"\x00\x00\x00\x00":
                    first, owner = blob_of(h)
                    print(f"    1e-ref prop={prop} idx={int.from_bytes(stream[p+5:p+9],'little')} "
                          f"handle={h.hex()} init_first={first} blob_owner={owner}")
            p += 1
        print()


if __name__ == "__main__":
    sys.exit(main())
