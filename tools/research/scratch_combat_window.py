"""Scratch: hunt for non-lethal hit records in the timestamped event region.

- Parses the round with the real listener pipeline to get players
  (dissect_id, ui_id) and kill records.
- Builds the offset->clock table.
- Searches the stream for every player's dissect_id and ui_id bytes,
  bracketing each occurrence by clock.
- Optionally dumps the raw event-region window for a clock range.

Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.combat import CombatState
from recparser.container import decompress_stream, read_header_magic
from recparser.errors import EndOfStream, StreamError
from recparser.events import RoundState
from recparser.header import read_header
from recparser.round import PATTERNS, derive_kill_flags
from recparser.scan import scan
from recparser.stream import ByteReader

TIME_SIG = bytes.fromhex("1f07efc9")


def main():
    rec_path = Path(sys.argv[1])
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)

    hits = scan(stream, [sig for _, sig, _ in PATTERNS])
    st = RoundState(header=header)
    st.combat = CombatState()
    for h in hits:
        name, _, listener = PATTERNS[h.pattern_index]
        try:
            listener(ByteReader(stream, h.offset), st)
        except EndOfStream:
            break
        except StreamError:
            continue
    derive_kill_flags(st)

    tt = []
    for h in scan(stream, [TIME_SIG]):
        rr = ByteReader(stream, h.offset)
        try:
            t = rr.uint32()
        except Exception:
            continue
        tt.append((h.offset, t))

    def clock_at(offset):
        before = after = None
        for off, t in tt:
            if off <= offset:
                before = t
            else:
                after = t
                break
        return before, after

    print("=== players ===")
    for p in st.header.players:
        print(f"  {p.username!r} team={p.team_index} op={p.operator} "
              f"dissect_id={p.dissect_id.hex() if p.dissect_id else None} ui_id={p.ui_id:#018x}")

    print()
    print("=== kills (raw hit records) ===")
    for hh in st.combat.hits:
        print(f"  {hh.shooter} -> {hh.victim} hit#{hh.hit_number} clock={hh.time_in_seconds} "
              f"headshot={hh.headshot} kill={hh.is_kill}")

    print()
    print("=== dissect_id occurrences across stream ===")
    for p in st.header.players:
        if not p.dissect_id:
            continue
        needle = p.dissect_id
        occs = []
        start = 0
        while (i := stream.find(needle, start)) != -1:
            occs.append(i)
            start = i + 1
        # bucket by clock bracket
        print(f"  {p.username!r} dissect_id={needle.hex()}: {len(occs)} occurrences")
        if len(occs) <= 40:
            for i in occs:
                cb, ca = clock_at(i)
                print(f"    off={i} clock=({cb}->{ca})")
        else:
            # summarize: how many in the event region (post first prep time rec)
            event_start = None
            for off, t in tt:
                if off > 100000:
                    event_start = off
                    break
            n_event = sum(1 for i in occs if event_start and i >= event_start)
            print(f"    (too many; {n_event} in event region >= {event_start})")

    print()
    print("=== ui_id occurrences across stream (8-byte LE) ===")
    for p in st.header.players:
        needle = struct.pack("<Q", p.ui_id)
        occs = []
        start = 0
        while (i := stream.find(needle, start)) != -1:
            occs.append(i)
            start = i + 1
        print(f"  {p.username!r} ui_id={needle.hex()}: {len(occs)} occurrences")
        if len(occs) <= 40:
            for i in occs:
                cb, ca = clock_at(i)
                print(f"    off={i} clock=({cb}->{ca})")


if __name__ == "__main__":
    sys.exit(main())
