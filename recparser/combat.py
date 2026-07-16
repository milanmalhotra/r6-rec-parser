"""Research-derived combat decoders — NOT a faithful r6-dissect port (compare
events.py, which is). Format authority: docs/research/phase-2-findings.md.
Byte-level TLV grammar confirmed against real data in that doc's Session 6."""
from dataclasses import dataclass, field

from .errors import StreamError
from .events import RoundState
from .stream import ByteReader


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


@dataclass
class CombatState:
    hits: list[Hit] = field(default_factory=list)
    loadouts: list[Loadout] = field(default_factory=list)


KILL_INDICATOR = bytes.fromhex("22d9133cba")
HIT_NUMBER_HASH = 0x41B24805
TLV_MARKERS = (0x22, 0x23)
MAX_TLV_ENTRIES = 40  # generous margin over the ~20 hash-tagged fields the
                       # findings doc documents in this chain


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
