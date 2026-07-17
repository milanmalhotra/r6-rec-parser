"""Scratch: extract the full hit-event timeline from the event region.

Hit event grammar (reverse-engineered, see session notes):
  23 <transient4> 00000000 252676c9 04 <hp_after u32>
  followed by 22-form continuations on the same entity:
    22 08bf9dfb 04 <f32 hp_after_frac>
    22 e788f6a5 04 <u32>          (present on some events)
    22 dd7b52c9 04 <f32 hp_before_frac>
    22 99fc61d9 01 <u8>           (present on some events)

Kill events: 23 <t4> 00000000 1cd2b19d 04 <u32> ; the same packet carries the
kill-feed record (5934e58b) with shooter/victim strings.

Also prints roster with operator names for max-HP cross-checks.
Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.combat import CombatState
from recparser.container import decompress_stream, read_header_magic
from recparser.errors import EndOfStream, StreamError
from recparser.events import RoundState
from recparser.header import read_header
from recparser.ids import OPERATORS
from recparser.round import PATTERNS, derive_kill_flags
from recparser.scan import scan
from recparser.stream import ByteReader

CLOCK_PROP = bytes.fromhex("1837466c")
HIT_PROP = bytes.fromhex("252676c9")
KILL_PROP = bytes.fromhex("1cd2b19d")
FRAC_AFTER = bytes.fromhex("08bf9dfb")
FRAC_BEFORE = bytes.fromhex("dd7b52c9")
AUX_U32 = bytes.fromhex("e788f6a5")
AUX_U8 = bytes.fromhex("99fc61d9")
SHOOTER_PROP = bytes.fromhex("d9133cba")
VICTIM_PROP = bytes.fromhex("ac190f70")


def find_all(stream, needle, start=0, end=None):
    end = len(stream) if end is None else end
    i = stream.find(needle, start, end)
    while i != -1:
        yield i
        i = stream.find(needle, i + 1, end)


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

    print("=== roster ===")
    for p in st.header.players:
        print(f"  {p.username!r} team={p.team_index} op={OPERATORS.get(p.operator, p.operator)}")
    print()
    print("=== decoder kill feed ===")
    for hh in st.combat.hits:
        print(f"  {hh.shooter} -> {hh.victim} hit#{hh.hit_number} clock={hh.time_in_seconds} "
              f"headshot={hh.headshot} kill={hh.is_kill}")

    # clock table (23-form + 22-form)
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

    def parse_string(at):
        ln = stream[at]
        raw = stream[at + 1:at + 1 + ln]
        try:
            return raw.decode()
        except UnicodeDecodeError:
            return repr(raw)

    # kill events with names from same packet's kill-feed record
    print()
    print("=== kill events (1cd2b19d) with packet kill-feed names ===")
    kill_rows = []
    for i in find_all(stream, KILL_PROP, start=region_start):
        if not (stream[i - 9] == 0x23 and stream[i - 4:i] == b"\x00\x00\x00\x00"):
            continue
        # look for shooter/victim strings within following 1200 bytes
        win_end = i + 1200
        shooter = victim = None
        for j in find_all(stream, b"\x22" + SHOOTER_PROP, i, win_end):
            shooter = parse_string(j + 5)
            break
        for j in find_all(stream, b"\x22" + VICTIM_PROP, i, win_end):
            victim = parse_string(j + 5)
            break
        ms = ms_at(i)
        kill_rows.append((i, ms, shooter, victim))
        print(f"  off={i-9} ms={ms} shooter={shooter!r} victim={victim!r}")

    print()
    print("=== hit events (252676c9) timeline ===")
    for i in find_all(stream, HIT_PROP, start=region_start):
        if not (stream[i - 9] == 0x23 and stream[i - 4:i] == b"\x00\x00\x00\x00"):
            continue
        if stream[i + 4] != 0x04:
            continue
        handle = stream[i - 8:i - 4].hex()
        hp_after = int.from_bytes(stream[i + 5:i + 9], "little")
        # walk 22-form continuations
        p = i + 9
        frac_after = frac_before = aux32 = aux8 = None
        for _ in range(8):
            if stream[p] != 0x22:
                break
            prop = stream[p + 1:p + 5]
            t = stream[p + 5]
            if t == 0x04:
                vraw = stream[p + 6:p + 10]
                step = 10
            elif t == 0x01:
                vraw = stream[p + 6:p + 7]
                step = 7
            elif t == 0x08:
                vraw = stream[p + 6:p + 14]
                step = 14
            else:
                break
            if prop == FRAC_AFTER:
                frac_after = struct.unpack("<f", vraw)[0]
            elif prop == FRAC_BEFORE:
                frac_before = struct.unpack("<f", vraw)[0]
            elif prop == AUX_U32:
                aux32 = int.from_bytes(vraw, "little")
            elif prop == AUX_U8:
                aux8 = vraw[0]
            p += step
        ms = ms_at(i)
        max_hp = None
        hp_before = None
        if frac_after and frac_after > 0:
            max_hp = hp_after / frac_after
        if frac_before is not None and max_hp:
            hp_before = frac_before * max_hp
        elif frac_before is not None and frac_before > 0 and hp_after == 0:
            pass  # can't recover max_hp from terminal event alone
        dmg = (hp_before - hp_after) if hp_before is not None else None
        # nearest kill event within 700ms
        near_kill = None
        if ms is not None:
            for _, kms, sh, vi in kill_rows:
                if kms is not None and abs(kms - ms) <= 700:
                    near_kill = f"{sh}->{vi}"
        print(f"  ms={ms} clock={ms/1000 if ms else None:.1f}s handle={handle} "
              f"hp_after={hp_after} frac_after={frac_after} frac_before={frac_before} "
              f"max_hp={round(max_hp,1) if max_hp else None} hp_before={round(hp_before,1) if hp_before is not None else None} "
              f"dmg={round(dmg,1) if dmg is not None else None} aux32={aux32} aux8={aux8} "
              f"{'NEAR_KILL:' + near_kill if near_kill else ''}")


if __name__ == "__main__":
    sys.exit(main())
