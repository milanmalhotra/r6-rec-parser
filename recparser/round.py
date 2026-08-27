"""Single-round orchestration: container -> header -> scan -> listeners -> outcome."""
from pathlib import Path

from .combat import CombatState, Loadout, read_loadout_spawn
from .container import decompress_stream, read_header_magic
from .errors import EndOfStream, StreamError
from .events import (
    RoundState, read_atk_op_swap, read_defuser_timer, read_match_feedback,
    read_player, read_spawn, read_time,
)
from .gadget_names import GAMEID_TO_GADGET_NAME
from .header import read_header
from .hits import read_hits
from .operator_gadget_ids import (
    DEFENDER_GENERIC_GADGETS, OPERATOR_GADGET_IDS, SENTRY_ID,
    SOLID_SNAKE_PLACEHOLDER_ID, STRIKER_ID,
)
from .positions import read_positions
from .rays import RayCensus, read_rays
from .shots import read_shots
from .scan import census, scan
from .serialize import round_to_dict
from .stream import ByteReader

# gadget display name -> operator id, inverted from OPERATOR_GADGET_IDS.
# Used only to correct SOLID_SNAKE_PLACEHOLDER_ID misattributions (see that
# constant's docstring) - matched by NAME rather than raw GameID because
# cosmetic skin variants change the GameID but not the displayed name.
_GADGET_NAME_TO_OPERATOR_ID = {
    GAMEID_TO_GADGET_NAME[gid]: op_id
    for op_id, gid in OPERATOR_GADGET_IDS.items()
    if gid in GAMEID_TO_GADGET_NAME
}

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
    """time.go:46 roundEnd, Y9S4+ path only. Won comes from starting scores;
    winCondition is only ever set by defuser events on these versions.

    Deviation from Go (documented, per CLAUDE.md's "demonstrably buggy"
    clause). Go derives both the winning team and the win condition from the
    team of the player its defuser events name. That player is always
    Players[0] (see events.defuser_timer_entity), so the attacker win
    condition landed on the defending team in every plant round, and setting
    `won` on top of the score-derived winner left BOTH teams won in 18 of the
    113 reference rounds.

    A completed plant is decided by whether it was disabled, and the scores
    already record that, so the condition is read off the score-derived
    winner's role instead. This never contradicts `won` and does not depend
    on observing the disable: one corpus round has its disable interrupted
    0.025s from completion with the final tick never recorded, and the score
    still names the defenders correctly.
    """
    t0, t1 = st.header.teams
    team0_won = t0.starting_score < t0.score
    t0.won = team0_won
    t1.won = not team0_won
    if not any(u.type == "DefuserPlantComplete" for u in st.match_feedback):
        return
    winner = t0 if team0_won else t1
    if winner.role == "Attack":
        winner.win_condition = "DefusedBomb"
    elif winner.role == "Defense":
        winner.win_condition = "DisabledDefuser"
    # An underived role (derive_team_roles needs all 10 players) leaves the
    # condition unset rather than guessing which side the plant favoured.


def _try_resolve_sentry_striker(players, teams, unmatched_player_idxs,
                                unmatched_loadouts) -> bool:
    """Exactly-two-leftover case (issue #18): Sentry/Striker have no unique
    gadget, so disambiguate by generic secondary-gadget content cross-checked
    against team role. Returns True if resolved (mutates the loadouts
    in-place), False if the signals don't agree - caller must not guess."""
    ops = {players[i].operator for i in unmatched_player_idxs}
    if ops != {SENTRY_ID, STRIKER_ID}:
        return False
    sentry_idx = next(i for i in unmatched_player_idxs
                      if players[i].operator == SENTRY_ID)
    striker_idx = next(i for i in unmatched_player_idxs
                       if players[i].operator == STRIKER_ID)
    if teams[players[sentry_idx].team_index].role != "Defense":
        return False
    if teams[players[striker_idx].team_index].role != "Attack":
        return False
    defender_blocks = [lo for lo in unmatched_loadouts
                       if lo.secondary_gadget in DEFENDER_GENERIC_GADGETS]
    attacker_blocks = [lo for lo in unmatched_loadouts if lo not in defender_blocks]
    if len(defender_blocks) != 1 or len(attacker_blocks) != 1:
        return False  # both/neither show the signal - can't disambiguate
    defender_blocks[0].username = players[sentry_idx].username
    defender_blocks[0].operator = SENTRY_ID
    attacker_blocks[0].username = players[striker_idx].username
    attacker_blocks[0].operator = STRIKER_ID
    return True


def derive_loadout_attribution(st: RoundState, strict: bool,
                               errors: list[dict]) -> None:
    """Pairs each raw loadout block (recorded in spawn-event stream order,
    unrelated to st.header.players' order - see issue #18 /
    docs/research/phase-2-findings.md session 12) with the correct
    username, using each block's operator-exclusive operator_gadget_gid
    against the corpus-derived OPERATOR_GADGET_IDS table rather than
    positional order. A single remaining leftover pair is safely resolved
    by elimination (mathematically forced, not a guess) - if that leftover
    player's header operator is the SOLID_SNAKE_PLACEHOLDER_ID sentinel, the
    leftover loadout's own gadget name is cross-checked against every other
    operator's known gadget name first, correcting the misfiled cases before
    trusting the sentinel (see that constant's docstring). An exactly-two
    leftover Sentry/Striker pair is resolved via generic-gadget content
    (issue #18). Anything else unresolved is an honest per-player error -
    strict mode raises on the first one found, lenient mode records one
    entry per unresolved player and drops that player from the output."""
    players = st.header.players
    unmatched_loadouts = list(st.combat.loadouts)
    unmatched_idxs = list(range(len(players)))
    resolved: list = []

    for i in list(unmatched_idxs):
        expected_gid = OPERATOR_GADGET_IDS.get(players[i].operator)
        if expected_gid is None:
            continue
        matches = [lo for lo in unmatched_loadouts
                  if lo.operator_gadget_gid == expected_gid]
        if len(matches) != 1:
            continue  # 0 or >1 candidates - do not guess
        lo = matches[0]
        lo.username, lo.operator = players[i].username, players[i].operator
        resolved.append(lo)
        unmatched_loadouts.remove(lo)
        unmatched_idxs.remove(i)

    # A block that resolved nothing at all (combat.py's read_loadout_spawn
    # legitimately captures these - a real duplicate/retransmission artifact,
    # not a real player's data, see its docstring) can never be matched by
    # the gid-based pass above (gid=None never equals a real expected_gid),
    # but it DOES inflate the leftover count below, blocking elimination for
    # an otherwise-resolvable round (confirmed: 2026-08-05 solo custom-game
    # corpus). It carries zero attribution value either way - drop it.
    unmatched_loadouts = [lo for lo in unmatched_loadouts if lo != Loadout()]

    if len(unmatched_idxs) == 1 and len(unmatched_loadouts) == 1:
        i, lo = unmatched_idxs[0], unmatched_loadouts[0]
        if players[i].operator == SOLID_SNAKE_PLACEHOLDER_ID:
            real_op = _GADGET_NAME_TO_OPERATOR_ID.get(lo.operator_gadget)
            if real_op is not None:
                players[i].operator = real_op
        lo.username, lo.operator = players[i].username, players[i].operator
        resolved.append(lo)
        unmatched_loadouts.clear()
        unmatched_idxs.clear()
    elif len(unmatched_idxs) == 2 and len(unmatched_loadouts) == 2:
        if _try_resolve_sentry_striker(players, st.header.teams, unmatched_idxs, unmatched_loadouts):
            resolved.extend(unmatched_loadouts)
            unmatched_loadouts.clear()
            unmatched_idxs.clear()

    for i in unmatched_idxs:
        msg = f"could not attribute loadout for {players[i].username!r}"
        if strict:
            raise StreamError(msg)
        errors.append({"listener": "loadout_attribution", "offset": None,
                       "error": msg})

    st.combat.loadouts = resolved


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
        st.combat.hits = read_hits(
            stream, st.match_feedback, strict, errors,
            team_by_username={p.username: p.team_index for p in header.players},
        )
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
    ray_census = RayCensus().to_dict()
    try:
        st.rays, rc = read_rays(stream, st.positions, st.combat.shots,
                                st.combat.hits, strict, errors)
        ray_census = rc.to_dict()
    except StreamError as e:
        if strict:
            raise
        errors.append({"listener": "rays", "offset": None, "error": str(e)})
        st.rays = []
    derive_round_outcome(st)
    derive_loadout_attribution(st, strict, errors)
    names = [n for n, _, _ in PATTERNS]
    census_d = census(hits, names, len(stream), sections)
    census_d["shotRays"] = ray_census
    return round_to_dict(st, census_d, errors)
