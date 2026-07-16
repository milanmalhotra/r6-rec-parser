"""Scratch: attribute weapon EIDs to players via time-correlation against our
own already-trustworthy hit decoder, instead of the magazine-size lookup
(which only resolves ~1/4 of player-rounds and needs r6data GT at research
time). Walks the real event stream in true offset order (reusing round.py's
PATTERNS + shared clock) so ammo events and hit events share the exact same
st.time reference - no r6data needed. Not committed as product code.
"""
import sys
from pathlib import Path
from collections import defaultdict, Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.combat import CombatState, read_hits
from recparser.container import decompress_stream, read_header_magic
from recparser.events import (
    RoundState, read_atk_op_swap, read_defuser_timer, read_match_feedback,
    read_player, read_spawn, read_time,
)
from recparser.header import read_header
from recparser.scan import scan
from recparser.stream import ByteReader
from tools.research.scratch_ammo_shots import parse_tlv_chain

AMMO_SIG = bytes.fromhex("77ca96de")
CURMAG = 0x29C80A40
LOADED = 0x3E6D5B6D


def read_ammo(r: ByteReader, st: RoundState) -> None:
    marker_start = r.offset - 4
    eid_off = marker_start - 8
    if eid_off < 0:
        return
    if r.data[marker_start - 4:marker_start] != b"\x00\x00\x00\x00":
        return
    weapon_eid = int.from_bytes(r.data[eid_off:eid_off + 4], "little")
    entries = parse_tlv_chain(r.data, r.offset)
    st.ammo_events.append((st.time, weapon_eid, entries))


PATTERNS = [
    ("player", bytes.fromhex("2207949bdc"), read_player),
    ("atk_op_swap", bytes.fromhex("22a9260be4"), read_atk_op_swap),
    ("spawn", bytes.fromhex("af9899ca"), read_spawn),
    ("time", bytes.fromhex("1f07efc9"), read_time),
    ("match_feedback", bytes.fromhex("5934e58b04"), read_match_feedback),
    ("hits", bytes.fromhex("5934e58b04"), read_hits),
    ("defuser_timer", bytes.fromhex("22a9c858d9"), read_defuser_timer),
    ("ammo", AMMO_SIG, read_ammo),
]


def parse_with_ammo(rec_path: Path):
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    hits = scan(stream, [sig for _, sig, _ in PATTERNS])
    st = RoundState(header=header)
    st.combat = CombatState()
    st.ammo_events = []
    for h in hits:
        name, _, listener = PATTERNS[h.pattern_index]
        try:
            listener(ByteReader(stream, h.offset), st)
        except Exception:
            continue
    return st


def main():
    rec_path = Path(sys.argv[1])
    st = parse_with_ammo(rec_path)

    print(f"{len(st.combat.hits)} decoded hits, {len(st.ammo_events)} ammo events")

    # For each real hit (known shooter, known time), find weapon EIDs with a
    # curmag decrement at the exact same time value. Vote-count per EID.
    votes = defaultdict(Counter)  # weapon_eid -> Counter(username -> count)
    ammo_decrements_at_time = defaultdict(list)  # time -> [(weapon_eid, is_decrement)]

    # First pass: find, per weapon EID, every timestamp where curmag decreased
    # (a real shot), using the same <=10 noise filter as before.
    by_weapon_seq = defaultdict(list)
    for t, eid, entries in st.ammo_events:
        for h_, ty_, v_ in entries:
            if h_ == CURMAG:
                by_weapon_seq[eid].append((t, v_))

    shot_times = defaultdict(set)  # weapon_eid -> {times at which a real shot happened}
    for eid, seq in by_weapon_seq.items():
        prev = None
        for t, v in seq:
            if prev is not None and v < prev[1] and (prev[1] - v) <= 10:
                shot_times[eid].add(t)
            prev = (t, v)

    for h in st.combat.hits:
        ht = h.time_in_seconds
        for eid, times in shot_times.items():
            if ht in times or (ht - 1) in times or (ht + 1) in times:
                votes[eid][h.shooter] += 1

    print("\nWeapon EID -> shooter votes (from time-correlation with real hits):")
    for eid, counter in sorted(votes.items(), key=lambda kv: -sum(kv[1].values())):
        total = sum(counter.values())
        top = counter.most_common(3)
        print(f"  {eid:#010x}: total_votes={total:3d}  top={top}")


if __name__ == "__main__":
    sys.exit(main())
