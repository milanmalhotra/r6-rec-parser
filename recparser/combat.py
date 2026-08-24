"""Research-derived loadout decoder - NOT a faithful r6-dissect port (compare
events.py, which is). Format authority: docs/research/phase-2-findings.md.
Byte-level TLV grammar confirmed against real data in that doc's Session 6.
Hits/kills live in recparser/hits.py - a different grammar entirely (see
that module's docstring)."""
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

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


# A block ends at the next spawn signature; this only caps how far we look for
# one. Corpus-measured: the last slot tag sits at most 437 bytes past a
# signature, and the next signature at most 520, so 640 clears both.
LOADOUT_BLOCK_SEARCH = 640
LOADOUT_SLOT_SIZE = 16
PRIMARY_WEAPON_AUX = 0xC2CFDC64
SECONDARY_WEAPON_AUX = 0x70D8A5B4
MELEE_WEAPON_AUX = 0x651A966E
OPERATOR_GADGET_AUX = 0x1DA32C08
SECONDARY_GADGET_AUX = 0xAFB455D8
REINFORCEMENT_AUX = 0x9B559835
SPAWN_SIGNATURE = bytes.fromhex("617385fe")


def read_loadout_spawn(r: ByteReader, st: RoundState) -> None:
    # Slot order within a block is not fixed: four orders occur in the corpus
    # and the MeleeWeapon slot is first in only two of them (custom games put
    # it last), so it cannot serve as the block anchor and a second one does
    # not mean the next player's block. The block is the span between two
    # spawn signatures instead - every signature-bounded span in the corpus
    # holds exactly one of each of the six slot tags, so order never matters.
    # Neither the spawn counter nor a fixed distance from r.offset is
    # trustworthy either; both vary with game type and prep-phase activity.
    end = r.data.find(SPAWN_SIGNATURE, r.offset,
                      min(r.offset + LOADOUT_BLOCK_SEARCH, len(r.data)))
    if end == -1:
        end = min(r.offset + LOADOUT_BLOCK_SEARCH, len(r.data))

    lo = Loadout()
    found_melee = False
    off = r.offset
    while off + LOADOUT_SLOT_SIZE <= end:
        aux = int.from_bytes(r.data[off + 8:off + 12], "little")
        # 0 is never a real GameID in this format (confirmed: real corpus data
        # shows a coincidental AUX-tag match inside otherwise-zero padding,
        # same shape as REINFORCEMENT_AUX's existing zero-exclusion below) -
        # treat it the same as "no tag found here", not a real assignment.
        gid = int.from_bytes(r.data[off:off + 8], "little")
        if aux == MELEE_WEAPON_AUX:
            found_melee = True
        elif aux == PRIMARY_WEAPON_AUX:
            if gid != 0:
                lo.primary_weapon = GAMEID_TO_WEAPON_NAME.get(gid)
        elif aux == SECONDARY_WEAPON_AUX:
            if gid != 0:
                lo.secondary_weapon = GAMEID_TO_WEAPON_NAME.get(gid)
        elif aux == OPERATOR_GADGET_AUX:
            if gid != 0:
                lo.operator_gadget_gid = gid
                lo.operator_gadget = GAMEID_TO_GADGET_NAME.get(gid)
        elif aux == SECONDARY_GADGET_AUX:
            if gid != 0:
                lo.secondary_gadget = GAMEID_TO_GADGET_NAME.get(gid)
        elif aux == REINFORCEMENT_AUX:
            if gid != 0:
                lo.has_reinforcement = True
        off += 1

    if not found_melee:
        return  # not a real loadout-spawn event (false-positive signature match)

    if lo in st.combat.loadouts:
        # A byte-for-byte duplicate of a block already captured - confirmed
        # in real corpus data: the same loadout event can be retransmitted
        # verbatim at a far-away stream offset, not just a nearby false
        # positive re-finding the same block_start.
        return
    st.combat.loadouts.append(lo)
