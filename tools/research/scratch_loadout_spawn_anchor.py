"""Scratch: locate each player's loadout block via the counter=494 SPAWN
record (archetype 61 73 85 FE, counter field == 494 at -4..-1) - a fully
r6data-free anchor. The Nth such record (by stream order) sits exactly 109
bytes before the Nth player's loadout block, where "Nth player" matches
st.header.players order (already resolved by recparser's own header/player
decoding, zero r6data). Combined with the independently-derived
GameID->name table, this resolves real weapon names per player with no
runtime r6data dependency. Not committed as product code - validates the
approach before productionizing into combat.py.
"""
import json
import sys
from pathlib import Path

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

PATTERNS = [
    ("player", bytes.fromhex("2207949bdc"), read_player),
    ("atk_op_swap", bytes.fromhex("22a9260be4"), read_atk_op_swap),
    ("spawn", bytes.fromhex("af9899ca"), read_spawn),
    ("time", bytes.fromhex("1f07efc9"), read_time),
    ("match_feedback", bytes.fromhex("5934e58b04"), read_match_feedback),
    ("hits", bytes.fromhex("5934e58b04"), read_hits),
    ("defuser_timer", bytes.fromhex("22a9c858d9"), read_defuser_timer),
]

SPAWN494_SIG = bytes.fromhex("617385fe")
BLOCK_OFFSET_FROM_SPAWN = 109
PRIMARY_AUX = 0xC2CFDC64
SECONDARY_AUX = 0x70D8A5B4
MELEE_AUX = 0x651A966E


def parse_players_and_stream(rec_path: Path):
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    hits = scan(stream, [sig for _, sig, _ in PATTERNS])
    st = RoundState(header=header)
    st.combat = CombatState()
    for h in hits:
        _, _, listener = PATTERNS[h.pattern_index]
        try:
            listener(ByteReader(stream, h.offset), st)
        except Exception:
            pass
    return st, stream


def find_counter_494_spawns(stream: bytes) -> list[int]:
    offs = []
    start = 0
    while True:
        i = stream.find(SPAWN494_SIG, start)
        if i == -1:
            break
        if i >= 4 and int.from_bytes(stream[i - 4:i], "little") == 494:
            offs.append(i)
        start = i + 1
    return offs


def read_weapon_slots(stream: bytes, block_start: int) -> dict:
    out = {}
    for off in range(0, 600 - 16):
        aux = int.from_bytes(stream[block_start + off + 8:block_start + off + 12], "little")
        if off > 0 and aux == MELEE_AUX:
            break  # entered the next player's block
        if aux == PRIMARY_AUX:
            out["primary"] = int.from_bytes(stream[block_start + off:block_start + off + 8], "little")
        elif aux == SECONDARY_AUX:
            out["secondary"] = int.from_bytes(stream[block_start + off:block_start + off + 8], "little")
    return out


def resolve_loadouts(rec_path: Path, names_table: dict) -> dict:
    """username -> {"primary": name_or_None, "secondary": name_or_None}. No r6data."""
    st, stream = parse_players_and_stream(rec_path)
    usernames = [p.username for p in st.header.players]
    spawns = find_counter_494_spawns(stream)
    result = {}
    if len(spawns) != len(usernames):
        return {"_error": f"{len(spawns)} counter=494 records for {len(usernames)} players"}
    for uname, spawn_off in zip(usernames, spawns):
        slots = read_weapon_slots(stream, spawn_off + BLOCK_OFFSET_FROM_SPAWN)
        result[uname] = {
            slotname: names_table.get(gid)
            for slotname, gid in slots.items()
        }
    return result


if __name__ == "__main__":
    names_table = {int(k, 16): v for k, v in json.load(open("tools/research/derived_weapon_names.json")).items()}
    rec_path = Path(sys.argv[1])
    for uname, loadout in resolve_loadouts(rec_path, names_table).items():
        print(uname, loadout)
