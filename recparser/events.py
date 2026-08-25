"""Event-stream listeners. Faithful ports of the r6-dissect decoders at the
pinned commit; only the >= Y9S4 code paths exist here (see version floor)."""
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .errors import StreamError
from .header import Header, HeaderPlayer
from .ids import RECRUIT, role_of
from .stream import ByteReader

if TYPE_CHECKING:
    from .combat import CombatState

CURRENT_SITE_PATTERN = bytes.fromhex("fcc6a86001")


@dataclass
class MatchUpdate:
    type: str
    username: str = ""
    target: str = ""
    headshot: bool | None = None
    time: str = ""
    time_in_seconds: float = 0.0
    operator: int = 0
    cause_id: int = 0


@dataclass
class RoundState:
    header: Header
    time: float = 0.0
    time_raw: str = ""
    planted: bool = False
    # Defuser-channel entities whose countdown has already completed. The
    # final tick is retransmitted in some recordings (one corpus round repeats
    # its "0.002" tick 18KB later); without this the duplicate reads as a
    # second, non-existent defuse event.
    defuser_completed: set = field(default_factory=set)
    held_items: "list | None" = None
    players_read: int = 0
    match_feedback: list[MatchUpdate] = field(default_factory=list)
    combat: "CombatState | None" = None
    positions: list = field(default_factory=list)
    rays: list = field(default_factory=list)


def read_time(r: ByteReader, st: RoundState) -> None:
    # time.go:11 (Y8S1+): countdown clock as uint32 seconds.
    t = r.uint32()
    st.time = float(t)
    st.time_raw = f"{t // 60}:{t % 60:02d}"


DEFUSER_TIMER_PROP = bytes.fromhex("a9c858d9")
HELD_ITEM_PROP = bytes.fromhex("27c08dca")
ENTITY_HEADER_TAG = 0x23
HELD_ITEM_TAG = 0x1B
# A 22-form property follows its entity's 23-form header within one packet;
# the widest observed gap is a 4-byte value plus its 14-byte header.
ENTITY_BACKSCAN = 64


def defuser_timer_entity(stream: bytes, prop_offset: int) -> bytes | None:
    """The entity a 22-form (continuation) defuser-timer property belongs to:
    the nearest preceding 23-form `23 <entity:4> 00000000 <prop:4>` header.

    Deviation from Go (documented, per CLAUDE.md's "demonstrably buggy"
    clause). defuse.go reads a player id at a fixed `skip(34)` and matches it
    against each player's dissect_id; across 11,652 defuser records in the
    201-round local corpus that lookup resolved ZERO times, so no Start event
    was ever emitted and every Complete event fell back to Players[0] - a
    defender in all 113 reference rounds, which is also what stamped the
    attacker win condition onto the defending team.

    The timer property is not defuser-exclusive: a round can carry a second
    entity counting down the same property (an interrupted disable), so the
    owning entity - not the property - is what identifies the channel.
    """
    lo = max(0, prop_offset - ENTITY_BACKSCAN)
    for q in range(prop_offset - 1, lo - 1, -1):
        if stream[q] == ENTITY_HEADER_TAG and stream[q + 5:q + 9] == b"\x00" * 4:
            return stream[q + 1:q + 5]
    return None


def held_item_records(stream: bytes) -> list[tuple[int, bytes, bytes]]:
    """Every `1b <holder:4> 00000000 27c08dca <item:4>` record, in stream
    order, as (offset, holder handle, item entity). The holder handle is the
    same per-player `handle` read_player records - NOT dissect_id, which is
    the same field confusion read_atk_op_swap already had to correct."""
    out = []
    start = 0
    while (i := stream.find(HELD_ITEM_PROP, start)) != -1:
        start = i + 1
        if i < 9 or stream[i - 9] != HELD_ITEM_TAG:
            continue
        if stream[i - 4:i] != b"\x00" * 4:
            continue
        out.append((i, stream[i - 8:i - 4], stream[i + 4:i + 8]))
    return out


def defuser_holder(st: RoundState, stream: bytes, entity: bytes,
                   before: int) -> int:
    """Index of the player holding `entity` at stream offset `before`, or -1.

    The defuser is a carried item: the player holding the plant channel's
    entity is the planter, and the player holding a disable channel's entity
    is the one disabling it. Validated over the 201-round local corpus: 26 of
    26 plants resolve to an attacker and 3 of 3 observed disables to a
    defender (was 0 of 26 and 0 of 4 before this fix)."""
    if st.held_items is None:
        st.held_items = held_item_records(stream)
    holder = None
    for offset, candidate, item in st.held_items:
        if offset > before:
            break
        if item == entity:
            holder = candidate
        elif candidate == holder:
            holder = None  # dropped it, or swapped to something else
    if holder is None:
        return -1
    for i, p in enumerate(st.header.players):
        if p.handle and p.handle == holder:
            return i
    return -1


def _is_countdown(timer: str) -> bool:
    """Defuser-channel ticks are seconds-remaining decimals ("6.986", "0.002")."""
    try:
        float(timer)
    except ValueError:
        return False
    return "." in timer


def read_defuser_timer(r: ByteReader, st: RoundState) -> None:
    # defuse.go:9, re-derived - see defuser_timer_entity for why the Go
    # decode is not ported faithfully here.
    stream = r.data
    prop_offset = r.offset - len(DEFUSER_TIMER_PROP)
    timer = r.string()
    if not _is_countdown(timer):
        # The property is also written empty (4,318 of the corpus's 11,652
        # records) to mean "no channel running"; that is not a tick.
        return
    if not timer.startswith("0.00"):
        # Mid-countdown tick. The channel's first tick is where a
        # Defuser*Start event would belong, but st.time is stale at these
        # records often enough that half of them would date the start after
        # its own completion, so no Start event is emitted from them.
        return
    entity = defuser_timer_entity(stream, prop_offset)
    if entity is None:
        return
    if entity in st.defuser_completed:
        return  # retransmitted final tick, not a second event
    i = defuser_holder(st, stream, entity, prop_offset)
    if i < 0:
        # Nothing in this record names a player; emitting one anyway would be
        # a guess - the exact failure mode that put a defender's name on
        # every plant.
        return
    st.defuser_completed.add(entity)
    action = "DefuserDisableComplete" if st.planted else "DefuserPlantComplete"
    st.planted = True
    st.match_feedback.append(MatchUpdate(
        type=action, username=st.header.players[i].username,
        time=st.time_raw, time_in_seconds=st.time,
    ))


def read_spawn(r: ByteReader, st: RoundState) -> None:
    # site.go:12
    location = r.string()
    r.skip(150)
    pattern = r.bytes(5)
    if "<br/>" not in location:
        return
    if st.header.site == "" or pattern == CURRENT_SITE_PATTERN:
        formatted = location.replace("<br/>", ", ", 1)
        for p in st.header.players:
            defense_team = st.header.teams[p.team_index].role == "Defense"
            defense_role = (
                p.operator not in (0, RECRUIT) and role_of(p.operator) == "Defense"
            )
            if defense_team or defense_role:
                p.spawn = formatted
        st.header.site = formatted


KILL_INDICATOR = bytes.fromhex("22d9133cba")

CAUSE_PROP_HASH = bytes.fromhex("f86cdd65")
TLV_TAG = 0x22
TLV_WIDTHS = {0x01: 1, 0x04: 4, 0x08: 8}
MAX_TAIL_PROPS = 20  # ceiling, not an expected count: observed chains are 12-14


def _read_cause_id(r: ByteReader) -> int:
    """Return the kill-cause item id from the record's tail, or 0 if absent.

    No upstream counterpart: r6-dissect's feedback.go stops at the headshot
    byte and never reads this chain. The tail is a `22 <hash4> <type> <value>`
    prop chain; `f86cdd65` carries the id of the weapon, gadget, or ability
    that caused the kill. Format and semantics were derived corpus-first and
    confirmed against a 12-round controlled match - see
    docs/research/kill-cause-findings.md.

    Content-anchored deliberately: every prop is validated by its 0x22 tag
    rather than reached by a fixed offset. v0.2.5 had to fix exactly that
    failure mode in read_loadout_spawn, where a hardcoded byte offset silently
    dropped data for a whole class of recordings.
    """
    for _ in range(MAX_TAIL_PROPS):
        if r.uint8() != TLV_TAG:
            return 0  # chain ended; anything past here is another record
        prop_hash = r.bytes(4)
        width = TLV_WIDTHS.get(r.uint8())
        if width is None:
            return 0  # unknown type: stop rather than desynchronise the walk
        value = int.from_bytes(r.bytes(width), "little")
        if prop_hash == CAUSE_PROP_HASH:
            return value
    return 0


def read_match_feedback(r: ByteReader, st: RoundState) -> None:
    # feedback.go:60, Y9S1Update3+ path only (older paths not ported).
    r.skip(38)
    size = r.uint8()
    if size != 0:
        # Y9S1+ dropped textual feedback (objective locate, BattlEye, leave);
        # Go returns nil here for modern versions — mirror.
        return
    if r.bytes(5) != KILL_INDICATOR:
        return
    username = r.string()
    r.skip(15)  # unknown (kill type?)
    target = r.string()
    if not username and target:
        st.match_feedback.append(MatchUpdate(
            type="Death", username=target, time=st.time_raw, time_in_seconds=st.time,
        ))
        return
    if not username:
        return
    u = MatchUpdate(
        type="Kill", username=username, target=target,
        time=st.time_raw, time_in_seconds=st.time,
    )
    r.skip(56)  # unknown
    u.headshot = r.uint8() == 1
    try:
        u.cause_id = _read_cause_id(r)
    except StreamError:
        # Cause is additive and must never be destructive: a truncated or
        # malformed tail leaves cause_id at 0 and the kill event is still
        # recorded below. Letting it propagate would be worse than losing the
        # cause - round.py:199 catches EndOfStream with a bare `break`, which
        # would abandon every remaining listener hit for this round, and a
        # non-EOF StreamError would surface as a listener error at round.py:204
        # (or raise, in strict mode). Swallowing it here keeps a malformed tail
        # from costing us the kill feed.
        u.cause_id = 0
    for v in st.match_feedback:
        if v.type == "Kill" and v.username == u.username and v.target == u.target:
            return  # Go dedup rule
    st.match_feedback.append(u)


ID_INDICATOR = bytes.fromhex("33d83d4f23")
SPAWN_INDICATOR = bytes.fromhex("af9899ca")
PROFILE_ID_INDICATOR = bytes.fromhex("8a509bd0")
UI_ID_INDICATOR = bytes.fromhex("38dfee88")
PLAYER_SWAP_INDICATOR = bytes.fromhex("40f21504")
# Per-player entity handle, absent from upstream r6-dissect - see
# read_atk_op_swap's docstring for why this exists.
HANDLE_MARKER = bytes.fromhex("854c3b1e")
SWAP_HANDLE_MARKER = bytes.fromhex("da6914d5")


def derive_team_roles(header: Header) -> None:
    # header.go:539. Deviation (commented): unknown operator roles are skipped
    # instead of panicking — this is the fork-fix that makes new-season
    # operators non-fatal; role inference just moves to the next player.
    header.players = [p for p in header.players if p.operator != 0]
    for p in header.players:
        if p.operator == RECRUIT:
            continue
        role = role_of(p.operator)
        if role is None:
            continue
        opposite = p.team_index ^ 1
        if role == "Attack":
            header.teams[p.team_index].role = "Attack"
            header.teams[opposite].role = "Defense"
        else:
            header.teams[p.team_index].role = "Defense"
            header.teams[opposite].role = "Attack"
        break


def read_player(r: ByteReader, st: RoundState) -> None:
    # player.go:10 (>= Y9S4 branch set only).
    st.players_read += 1
    try:
        _read_player_inner(r, st)
    finally:
        # Go registers a defer after the increment; it runs on every exit.
        if st.players_read == 10:
            derive_team_roles(st.header)


def _read_player_inner(r: ByteReader, st: RoundState) -> None:
    username = r.string()
    r.seek(PLAYER_SWAP_INDICATOR)
    r.skip(8)
    if r.bytes(1)[0] == 0x9D:  # duplicate packet marker
        return
    op = r.uint64()
    if op == 0:  # empty player slot
        return
    if r.bytes(1)[0] != 0x22:
        return  # "strange invalid player"
    r.seek(ID_INDICATOR)
    dissect_id = r.bytes(4)
    r.seek(HANDLE_MARKER)
    r.skip(3)  # flags(2) + tag(1), not meaningful
    handle = r.bytes(4)
    r.seek(SPAWN_INDICATOR)
    spawn = r.string()
    if spawn == "":
        r.skip(10)
        if r.bytes(1) != b"\x1b":
            return
    team_index = 1 if st.players_read > 5 else 0
    r.seek(UI_ID_INDICATOR)
    r.skip(13)
    ui_id = r.uint64()
    profile_id = ""
    unknown_id = 0
    if st.header.recording_profile_id:
        r.seek(PROFILE_ID_INDICATOR)
        profile_id = r.string()
        r.skip(5)
        unknown_id = r.uint64()
    p = HeaderPlayer(
        id=unknown_id, profile_id=profile_id, username=username,
        team_index=team_index, operator=op, spawn=spawn,
        dissect_id=dissect_id, ui_id=ui_id, handle=handle,
    )
    if p.operator != RECRUIT and role_of(p.operator) == "Defense":
        p.spawn = st.header.site  # defender spawn is the site
    for existing in st.header.players:
        if existing.username == p.username or (
            existing.dissect_id and existing.dissect_id == p.dissect_id
        ):
            existing.profile_id = p.profile_id
            existing.username = p.username
            existing.operator = p.operator
            existing.spawn = p.spawn
            existing.dissect_id = p.dissect_id
            existing.ui_id = p.ui_id
            existing.handle = p.handle
            return
    if username:
        st.header.players.append(p)


def read_atk_op_swap(r: ByteReader, st: RoundState) -> None:
    # player.go:173, Y9S3+ path. Deviation from Go (documented, per CLAUDE.md's
    # "demonstrably buggy" clause): Go matches the swapping player by uiID
    # (player.go:96-97's own comment admits it's an incomplete "quick fix"),
    # but uiID is frequently identical across every player in a round (a
    # shared placeholder, not a real per-player value) - verified directly
    # against controlled test recordings where a player's own operator swap
    # never applied because uiID never matched anything, and in a multi-swap
    # round all swap events shared one uiID regardless of who swapped. handle
    # (read the same way here and in _read_player_inner) is the field that's
    # actually unique per player - verified with zero collisions across 104
    # local replay rounds / 968 swap events.
    op = r.uint64()
    if op == 0:  # false-positive signature match, same signal _read_player_inner uses
        return
    r.seek(SWAP_HANDLE_MARKER)
    r.uint64()  # unknown field, meaning not yet decoded - safe to discard
    r.skip(1)  # tag byte (0x23 or 0x1b observed), not meaningful
    handle = r.bytes(4)
    for p in st.header.players:
        if p.handle == handle:
            p.operator = op
            st.match_feedback.append(MatchUpdate(
                type="OperatorSwap", username=p.username,
                time=st.time_raw, time_in_seconds=st.time, operator=op,
            ))
            break
