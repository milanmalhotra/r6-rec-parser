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


LOADOUT_ANCHOR_SEARCH = 300  # bounded window from r.offset to find the block's own MeleeWeapon tag
LOADOUT_SLOT_SIZE = 16
LOADOUT_MAX_SCAN = 600  # generous margin over the ~506-byte typical block
PRIMARY_WEAPON_AUX = 0xC2CFDC64
SECONDARY_WEAPON_AUX = 0x70D8A5B4
MELEE_WEAPON_AUX = 0x651A966E
OPERATOR_GADGET_AUX = 0x1DA32C08
SECONDARY_GADGET_AUX = 0xAFB455D8
REINFORCEMENT_AUX = 0x9B559835
MELEE_WEAPON_AUX_BYTES = MELEE_WEAPON_AUX.to_bytes(4, "little")


def read_loadout_spawn(r: ByteReader, st: RoundState) -> None:
    # 2026-08-05: was gated on a fixed counter (SPAWN_COUNTER_LOADOUT == 494)
    # and a fixed distance from r.offset (LOADOUT_BLOCK_OFFSET == 105) to the
    # block's first byte. Both turned out to be untrustworthy: the counter is
    # a running count of some preceding event type that drifts with unrelated
    # prep-phase activity (a controlled custom-game recording needed 498, not
    # 494, for an otherwise perfectly normal block - it wasn't Skopos-
    # specific, any player's block could silently vanish this way), and the
    # fixed distance only held for real matchmaking - bot-filled custom games
    # consistently needed 185 bytes instead of 105. Anchoring on this
    # player's own MeleeWeapon tag (always the block's first slot, off==0)
    # is self-adapting to both and doesn't need either magic number.
    anchor_window = r.data[r.offset:r.offset + LOADOUT_ANCHOR_SEARCH]
    melee_pos = anchor_window.find(MELEE_WEAPON_AUX_BYTES)
    if melee_pos == -1:
        return  # not a real loadout-spawn event (false-positive signature match)
    block_start = r.offset + melee_pos - 8

    lo = Loadout()
    off = 0
    while off < LOADOUT_MAX_SCAN - LOADOUT_SLOT_SIZE:
        if block_start + off + LOADOUT_SLOT_SIZE > len(r.data):
            raise StreamError("loadout block truncated", offset=block_start + off)
        aux = int.from_bytes(r.data[block_start + off + 8:block_start + off + 12], "little")
        if off > 0 and aux == MELEE_WEAPON_AUX:
            break  # entered the next player's block
        # 0 is never a real GameID in this format (confirmed: real corpus data
        # shows a coincidental AUX-tag match inside otherwise-zero padding,
        # same shape as REINFORCEMENT_AUX's existing zero-exclusion below) -
        # treat it the same as "no tag found here", not a real assignment.
        if aux == PRIMARY_WEAPON_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            if gid != 0:
                lo.primary_weapon = GAMEID_TO_WEAPON_NAME.get(gid)
        elif aux == SECONDARY_WEAPON_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            if gid != 0:
                lo.secondary_weapon = GAMEID_TO_WEAPON_NAME.get(gid)
        elif aux == OPERATOR_GADGET_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            if gid != 0:
                lo.operator_gadget_gid = gid
                lo.operator_gadget = GAMEID_TO_GADGET_NAME.get(gid)
        elif aux == SECONDARY_GADGET_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            if gid != 0:
                lo.secondary_gadget = GAMEID_TO_GADGET_NAME.get(gid)
        elif aux == REINFORCEMENT_AUX:
            val = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            if val != 0:
                lo.has_reinforcement = True
        off += 1

    if lo in st.combat.loadouts:
        # A byte-for-byte duplicate of a block already captured - confirmed
        # in real corpus data: the same loadout event can be retransmitted
        # verbatim at a far-away stream offset, not just a nearby false
        # positive re-finding the same block_start.
        return
    st.combat.loadouts.append(lo)
