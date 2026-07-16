"""Research-derived combat decoders — NOT a faithful r6-dissect port (compare
events.py, which is). Format authority: docs/research/phase-2-findings.md.
Byte-level TLV grammar confirmed against real data in that doc's Session 6."""
from dataclasses import dataclass, field

from .errors import StreamError
from .events import RoundState
from .stream import ByteReader
from .gadget_names import GAMEID_TO_GADGET_NAME
from .weapon_names import GAMEID_TO_WEAPON_NAME


@dataclass
class Hit:
    shooter: str
    victim: str
    hit_number: int
    time: str = ""
    time_in_seconds: float = 0.0
    headshot: bool = False
    is_kill: bool = False


@dataclass
class Loadout:
    username: str = ""
    operator: int = 0
    primary_weapon: str | None = None
    secondary_weapon: str | None = None
    operator_gadget: str | None = None
    secondary_gadget: str | None = None
    has_reinforcement: bool = False


@dataclass
class CombatState:
    hits: list[Hit] = field(default_factory=list)
    loadouts: list[Loadout] = field(default_factory=list)


KILL_INDICATOR = bytes.fromhex("22d9133cba")
HIT_NUMBER_HASH = 0x41B24805
TLV_MARKERS = (0x22, 0x23)
MAX_TLV_ENTRIES = 40  # generous margin over the ~20 hash-tagged fields the
                       # findings doc documents in this chain

SPAWN_COUNTER_LOADOUT = 494
LOADOUT_BLOCK_OFFSET = 105  # from r.offset to the loadout block's first byte
LOADOUT_SLOT_SIZE = 16
LOADOUT_MAX_SCAN = 600  # generous margin over the ~506-byte typical block
PRIMARY_WEAPON_AUX = 0xC2CFDC64
SECONDARY_WEAPON_AUX = 0x70D8A5B4
MELEE_WEAPON_AUX = 0x651A966E
OPERATOR_GADGET_AUX = 0x1DA32C08
SECONDARY_GADGET_AUX = 0xAFB455D8
REINFORCEMENT_AUX = 0x9B559835


def _read_tlv_value(r: ByteReader, type_byte: int) -> int:
    # Raw N-byte reads, no leading skip byte — confirmed against real data in
    # docs/research/phase-2-findings.md Session 6. Do NOT use
    # ByteReader.uint32()/uint64() here; they assume an extra leading byte
    # that this TLV grammar does not have.
    if type_byte == 0x01:
        return r.uint8()
    if type_byte == 0x04:
        return int.from_bytes(r.bytes(4), "little")
    if type_byte == 0x08:
        return int.from_bytes(r.bytes(8), "little")
    raise StreamError(f"unrecognized TLV type byte {type_byte:#x}", offset=r.offset)


def read_hits(r: ByteReader, st: RoundState) -> None:
    r.skip(38)
    if r.uint8() != 0:
        return
    if r.bytes(5) != KILL_INDICATOR:
        return
    shooter = r.string()
    r.skip(15)
    victim = r.string()
    if not shooter:
        return
    r.skip(56)
    headshot = r.uint8() == 1

    hit_number = None
    for _ in range(MAX_TLV_ENTRIES):
        marker = r.uint8()
        if marker not in TLV_MARKERS:
            raise StreamError(f"unexpected TLV marker byte {marker:#x}", offset=r.offset)
        tlv_hash = int.from_bytes(r.bytes(4), "little")
        type_byte = r.uint8()
        value = _read_tlv_value(r, type_byte)
        if tlv_hash == HIT_NUMBER_HASH:
            hit_number = value
            break
    if hit_number is None:
        raise StreamError("hit-sequence hash not found in TLV chain", offset=r.offset)

    st.combat.hits.append(Hit(
        shooter=shooter, victim=victim, hit_number=hit_number,
        time=st.time_raw, time_in_seconds=st.time, headshot=headshot,
    ))


def read_loadout_spawn(r: ByteReader, st: RoundState) -> None:
    counter = int.from_bytes(r.data[r.offset - 8:r.offset - 4], "little")
    if counter != SPAWN_COUNTER_LOADOUT:
        return

    block_start = r.offset + LOADOUT_BLOCK_OFFSET
    lo = Loadout()
    off = 0
    while off < LOADOUT_MAX_SCAN - LOADOUT_SLOT_SIZE:
        if block_start + off + LOADOUT_SLOT_SIZE > len(r.data):
            raise StreamError("loadout block truncated", offset=block_start + off)
        aux = int.from_bytes(r.data[block_start + off + 8:block_start + off + 12], "little")
        if off > 0 and aux == MELEE_WEAPON_AUX:
            break  # entered the next player's block
        if aux == PRIMARY_WEAPON_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.primary_weapon = GAMEID_TO_WEAPON_NAME.get(gid)
        elif aux == SECONDARY_WEAPON_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.secondary_weapon = GAMEID_TO_WEAPON_NAME.get(gid)
        elif aux == OPERATOR_GADGET_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.operator_gadget = GAMEID_TO_GADGET_NAME.get(gid)
        elif aux == SECONDARY_GADGET_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.secondary_gadget = GAMEID_TO_GADGET_NAME.get(gid)
        elif aux == REINFORCEMENT_AUX:
            val = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            if val != 0:
                lo.has_reinforcement = True
        off += 1
    st.combat.loadouts.append(lo)
