"""Scratch: ammo-event timeline in the event region — every 23-form 77ca96de
update as (ms, weapon_entity, mag). Groups by entity and checks which entities
fire within a window of given anchor ms values.
Usage: scratch_ammo_timeline.py <rec> [anchor_ms,anchor_ms,...]
Not committed as product code - throwaway research instrument.
"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader

CLOCK_PROP = bytes.fromhex("1837466c")
AMMO_PROP = bytes.fromhex("77ca96de")


def find_all(stream, needle, start=0, end=None):
    end = len(stream) if end is None else end
    i = stream.find(needle, start, end)
    while i != -1:
        yield i
        i = stream.find(needle, i + 1, end)


def main():
    rec_path = Path(sys.argv[1])
    anchors = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else []

    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)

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

    events = []
    for i in find_all(stream, AMMO_PROP, start=region_start):
        if not (stream[i - 9] == 0x23 and stream[i - 4:i] == b"\x00\x00\x00\x00"):
            continue
        if stream[i + 4] != 0x04:
            continue
        ent = stream[i - 8:i - 4].hex()
        mag = int.from_bytes(stream[i + 5:i + 9], "little")
        events.append((ms_at(i), ent, mag, i))

    by_ent = defaultdict(list)
    for ms, ent, mag, off in events:
        by_ent[ent].append((ms, mag))
    print(f"{len(events)} ammo events, {len(by_ent)} weapon entities")
    for ent, seq in sorted(by_ent.items(), key=lambda kv: -len(kv[1])):
        span = f"{seq[0][0]}..{seq[-1][0]}" if seq else ""
        # summarize bursts: gaps > 2500ms start new burst
        bursts = []
        cur = [seq[0]]
        for x in seq[1:]:
            if cur[-1][0] is not None and x[0] is not None and cur[-1][0] - x[0] > 2500:
                bursts.append(cur)
                cur = []
            cur.append(x)
        bursts.append(cur)
        bsum = ", ".join(f"{b[0][0]}->{b[-1][0]}(n={len(b)},mag {b[0][1]}->{b[-1][1]})" for b in bursts)
        print(f"  ent={ent} n={len(seq)}: {bsum}")

    for a in anchors:
        print(f"\nanchor ms={a}: entities firing within +-400ms:")
        near = defaultdict(list)
        for ms, ent, mag, off in events:
            if ms is not None and abs(ms - a) <= 400:
                near[ent].append((ms, mag))
        for ent, seq in near.items():
            print(f"  ent={ent}: {seq}")


if __name__ == "__main__":
    sys.exit(main())
