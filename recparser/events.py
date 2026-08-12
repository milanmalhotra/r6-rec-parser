"""Event-stream listeners. Faithful ports of the r6-dissect decoders at the
pinned commit; only the >= Y9S4 code paths exist here (see version floor)."""
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .errors import StreamError
from .header import Header, HeaderPlayer, player_index_by_dissect_id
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
    # Mirrors Go's `lastDefuserPlayerIndex int` zero-value (0), NOT -1: when no
    # defuser-start event resolves a player id, a "0.00" complete event falls
    # back to Players[0]. A -1 here would index Players[-1] in Python and pick
    # the wrong team, flipping the round winner (defuse.go:48 / time.go).
    last_defuser_player_index: int = 0
    players_read: int = 0
    match_feedback: list[MatchUpdate] = field(default_factory=list)
    combat: "CombatState | None" = None
    positions: list = field(default_factory=list)


def read_time(r: ByteReader, st: RoundState) -> None:
    # time.go:11 (Y8S1+): countdown clock as uint32 seconds.
    t = r.uint32()
    st.time = float(t)
    st.time_raw = f"{t // 60}:{t % 60:02d}"


def read_defuser_timer(r: ByteReader, st: RoundState) -> None:
    # defuse.go:9
    timer = r.string()
    r.skip(34)
    dissect_id = r.bytes(4)
    i = player_index_by_dissect_id(st.header, dissect_id)
    action = "DefuserDisableStart" if st.planted else "DefuserPlantStart"
    if i > -1:
        st.match_feedback.append(MatchUpdate(
            type=action, username=st.header.players[i].username,
            time=st.time_raw, time_in_seconds=st.time,
        ))
        st.last_defuser_player_index = i
    if not timer.startswith("0.00"):
        return
    if st.planted:
        action = "DefuserDisableComplete"
    else:
        action = "DefuserPlantComplete"
        st.planted = True
    st.match_feedback.append(MatchUpdate(
        type=action,
        username=st.header.players[st.last_defuser_player_index].username,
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
