"""Research-derived loadout decoder - NOT a faithful r6-dissect port (compare
events.py, which is). Format authority: docs/research/phase-2-findings.md.
Byte-level TLV grammar confirmed against real data in that doc's Session 6.
Hits/kills live in recparser/hits.py - a different grammar entirely (see
that module's docstring)."""
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .errors import StreamError
from .events import RoundState
from .gadget_names import GAMEID_TO_GADGET_NAME
from .stream import ByteReader
from .weapon_names import GAMEID_TO_WEAPON_NAME

if TYPE_CHECKING:
    from .hits import Hit
    from .shots import Shot


@dataclass
class Loadout:
    username: str = ""
    operator: int = 0
    primary_weapon: str | None = None
    secondary_weapon: str | None = None
    operator_gadget: str | None = None
    operator_gadget_gid: int | None = None
    secondary_gadget: str | None = None
    has_reinforcement: bool = False


@dataclass
class CombatState:
    hits: list["Hit"] = field(default_factory=list)
    shots: list["Shot"] = field(default_factory=list)
    loadouts: list[Loadout] = field(default_factory=list)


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
            lo.operator_gadget_gid = gid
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
