"""Single-round orchestration: container -> header -> scan -> listeners -> outcome."""
from pathlib import Path

from .combat import CombatState, Loadout, read_loadout_spawn
from .container import decompress_stream, read_header_magic
from .errors import EndOfStream, StreamError
from .events import (
    RoundState, read_atk_op_swap, read_defuser_timer, read_match_feedback,
    read_player, read_spawn, read_time,
)
from .header import player_index_by_username, read_header
from .hits import read_hits
from .positions import read_positions
from .shots import read_shots
from .scan import census, scan
from .serialize import round_to_dict
from .stream import ByteReader

PATTERNS = [
    ("player", bytes.fromhex("2207949bdc"), read_player),
    ("atk_op_swap", bytes.fromhex("22a9260be4"), read_atk_op_swap),
    ("spawn", bytes.fromhex("af9899ca"), read_spawn),
    ("time", bytes.fromhex("1f07efc9"), read_time),
    ("match_feedback", bytes.fromhex("5934e58b04"), read_match_feedback),
    ("defuser_timer", bytes.fromhex("22a9c858d9"), read_defuser_timer),
    ("loadout_spawn", bytes.fromhex("617385fe"), read_loadout_spawn),
]


def read_header_only(path: str | Path):
    """Read just a .rec file's header (magic + header props); no stream
    decompression. Used by parse_match to build the cross-round id union
    (issue #12.2) without paying for a full round parse."""
    data = Path(path).read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    return read_header(r)


def derive_round_outcome(st: RoundState) -> None:
    # time.go:46 roundEnd, Y9S4+ path only. Won comes from starting scores;
    # winCondition is only ever set by defuser events on these versions.
    t0, t1 = st.header.teams
    team0_won = t0.starting_score < t0.score
    t0.won = team0_won
    t1.won = not team0_won
    planter = -1
    for u in st.match_feedback:
        if u.type == "DefuserPlantComplete":
            planter = player_index_by_username(st.header, u.username)
        elif u.type == "DefuserDisableComplete":
            i = player_index_by_username(st.header, u.username)
            # Deviation from Go: time.go:83 indexes Players[-1] and panics when
            # the username is unresolved (e.g. player dropped by
            # derive_team_roles); we no-op instead.
            if i > -1:
                ti = st.header.players[i].team_index
                st.header.teams[ti].won = True
                st.header.teams[ti].win_condition = "DisabledDefuser"
            return
    if planter > -1:
        ti = st.header.players[planter].team_index
        st.header.teams[ti].won = True
        st.header.teams[ti].win_condition = "DefusedBomb"


def derive_loadout_attribution(st: RoundState) -> None:
    loadouts = st.combat.loadouts
    players = st.header.players
    if len(loadouts) != len(players):
        raise StreamError(
            f"loadout count mismatch: {len(loadouts)} loadout spawn "
            f"records for {len(players)} players"
        )
    for lo, p in zip(loadouts, players):
        lo.username = p.username
        lo.operator = p.operator


def parse_round(path: str | Path, strict: bool = True,
                sample_hz: float | None = None,
                extra_ids_by_username: dict[str, set[int]] | None = None,
                ) -> dict:
    data = Path(path).read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, sections = decompress_stream(data, r.offset)
    hits = scan(stream, [sig for _, sig, _ in PATTERNS])
    st = RoundState(header=header)
    st.combat = CombatState()
    errors: list[dict] = []
    for h in hits:
        name, _, listener = PATTERNS[h.pattern_index]
        try:
            listener(ByteReader(stream, h.offset), st)
        except EndOfStream:
            break  # benign near stream end; mirrors Go's Ok(io.EOF)
        except StreamError as e:
            if strict:
                raise
            errors.append({"listener": name, "offset": h.offset, "error": str(e)})
    try:
        st.combat.hits = read_hits(stream, st.match_feedback, strict, errors)
    except StreamError as e:
        # read_hits raises unconditionally (regardless of `strict`) when
        # ClockTable finds no round-clock entries at all - nothing in this
        # decoder is resolvable without it, not a per-hit case. That's a
        # deliberate hard-failure inside read_hits (see the design spec), but
        # parse_round's own lenient contract still applies at this boundary:
        # every other decode failure here degrades to an _errors entry in
        # lenient mode rather than crashing the whole round.
        if strict:
            raise
        errors.append({"listener": "hits", "offset": None, "error": str(e)})
        st.combat.hits = []
    try:
        st.combat.shots = read_shots(stream, st.combat.hits, strict, errors)
    except StreamError as e:
        # Same unconditional-ClockTable-failure shape as read_hits above.
        if strict:
            raise
        errors.append({"listener": "shots", "offset": None, "error": str(e)})
        st.combat.shots = []
    try:
        st.positions = read_positions(
            stream, st.header, st.match_feedback, strict, errors, sample_hz,
            extra_ids_by_username=extra_ids_by_username)
    except StreamError as e:
        # Same unconditional-hard-failure shape as read_hits/read_shots above:
        # no clock, no (seq, ms) table, or no pawns is a whole-decoder failure,
        # but parse_round's lenient contract still degrades it to an _errors
        # entry rather than crashing the round.
        if strict:
            raise
        errors.append({"listener": "positions", "offset": None, "error": str(e)})
        st.positions = []
    derive_round_outcome(st)
    try:
        derive_loadout_attribution(st)
    except StreamError as e:
        if strict:
            raise
        errors.append({"listener": "loadout_attribution", "offset": None, "error": str(e)})
        st.combat.loadouts = []
    names = [n for n, _, _ in PATTERNS]
    return round_to_dict(st, census(hits, names, len(stream), sections), errors)
