"""Hits/kills decoder: real per-hit HP tracking, millisecond timing, and
kill-anchored shooter attribution. Supersedes the TLV-based hit_number field
this project shipped 2026-07-15 (see GitHub issue #3 for why it was wrong).
Format authority: docs/research/phase-2-findings.md, session 10. Research-
derived, NOT a faithful r6-dissect port (compare events.py, which is). A
different grammar from recparser/combat.py's loadout TLV chain - built on
recparser/proplog.py's packet-level property-update primitives instead.
Ammo-burst extraction, kill anchoring, and shooter attribution now live in
proplog.py (promoted 2026-07-17 for reuse by recparser/shots.py) - this
module owns only what's specific to the hit/HP-tracking signal itself."""
import struct
from dataclasses import dataclass

from .errors import StreamError
from .events import MatchUpdate
from .proplog import (
    NO_GUNFIRE_CORRELATED, NO_KILL_ANCHOR, ClockTable, attribute_kill_shooter,
    attribute_shooter, build_killstats_bridge, build_weapon_shooter_map,
    extract_ammo_bursts, extract_kill_anchors, find_all, find_killstats_relations,
    format_time, full_form_handle, is_continuation_form, read_length_prefixed_string,
    read_typed_value, resolve_kill_shooters,
)

HIT_PROP = bytes.fromhex("252676c9")
# Per-player state transition. Fires within 0-1s of the death in 189 of the 202
# corpus kills that never get an hpAfter==0 record, so it supplies a precise
# death timestamp where the kill feed only has whole seconds. NOT a death
# marker on its own: it also fires on 280 of 385 kills that DO record zero HP,
# and on 12 players never killed at all (downed, then revived).
STATE_PROP = bytes.fromhex("e788f6a5")
# How far a zero-HP record may sit from its kill-feed entry and still be that
# death. Budgeted, not fitted: KILL_BRIDGE_MAX_LAG_MS already establishes that
# a kill-confirm trails its terminal hit by up to 2s (a DBNO down IS that
# terminal hit - see attribute_kill_shooter), and the kill feed truncates its
# time to whole seconds, adding up to 1s more. An earlier 1.5s cut fitted to
# the raw gap histogram was wrong: it split 36 real deaths whose records sit
# 1.7-2.2s from the feed entry, flagging them as downs while is_kill still
# called them kills.
DBNO_KILL_TOLERANCE_S = 3.0
FRAC_AFTER_PROP = bytes.fromhex("08bf9dfb")
FRAC_BEFORE_PROP = bytes.fromhex("dd7b52c9")
UUID_PROP = bytes.fromhex("8a509bd0")
TRACKER_PTR_PROP = bytes.fromhex("4154dcc4")
PLAYER_SIG = bytes.fromhex("2207949bdc")


@dataclass
class Hit:
    victim: str
    time: str
    time_in_seconds: float
    hp_before: float | None
    hp_after: float
    max_hp: float | None
    damage: float | None
    headshot: bool
    is_kill: bool
    shooter: str | None
    shooter_unknown_reason: str | None
    # False for a hit decoded from a real HP-change record. True for a fatal
    # hit reconstructed from the kill feed because the source stream never
    # emitted one (issue #30) - such a hit has no measured `damage`.
    derived: bool = False
    # hp_after==0 means downed-or-dead, not died (issue #31). True when the
    # kill feed confirms no death for this victim at this moment, so the
    # record is a DBNO down: revivable, and 23 corpus cases provably were.
    is_dbno: bool = False


@dataclass
class _RawHit:
    offset: int
    ms: int | None
    tracker_handle: bytes
    hp_after: int
    frac_after: float | None
    frac_before: float | None


@dataclass
class IdentityChain:
    tracker_to_username: dict[bytes, str]
    state_entity_to_username: dict[bytes, str]


def _build_identity_chain(stream: bytes) -> IdentityChain:
    """Structural scan with no per-item strict/errors plumbing of its own
    (unlike the hit/ammo event loops below). A malformed candidate here
    (player record, uuid record, or tracker-pointer record) is treated as
    "not actually a valid record" and skipped - the same way full_form_handle
    returning None is already treated elsewhere in this file. This is NOT
    the same as "found a match but failed to parse it" (the actual bug class
    this sweep fixes: skipping a non-match is fine, silently fabricating a
    name/handle from truncated bytes is not). If a real hit later references
    a tracker whose identity failed to resolve because of a skip here, that
    surfaces through read_hits's own existing "did not resolve to a known
    player" strict/errors handling - so no data is ever silently corrupted,
    even though this function itself never raises or appends to an errors
    list."""
    players: list[tuple[int, str]] = []
    for i in find_all(stream, PLAYER_SIG):
        try:
            name, _ = read_length_prefixed_string(stream, i + 5)
        except StreamError:
            continue
        players.append((i, name))

    # Every uuid record is collected here (not deduped by owner yet) - the
    # join step below picks, per owner, the first occurrence that actually
    # resolves to a preceding player record, rather than assuming the
    # earliest occurrence always resolves. See the join loop's own comment
    # for why a recycled owner slot (task-4-investigation-report-3.md) still
    # can't leak through despite not deduping here.
    uuid_owners: list[tuple[int, bytes]] = []
    for i in find_all(stream, UUID_PROP):
        if i + 4 >= len(stream) or stream[i + 4] != 0x24:
            continue
        try:
            uuid_str, _ = read_length_prefixed_string(stream, i + 4)
        except StreamError:
            continue
        if uuid_str.count("-") != 4:
            continue
        owner = full_form_handle(stream, i)
        if owner is None:
            continue
        uuid_owners.append((i, owner))

    ptrs: list[tuple[bytes, bytes]] = []
    seen_ptr_owners: set[bytes] = set()
    for i in find_all(stream, TRACKER_PTR_PROP):
        # Deliberately NOT full_form_handle here: unlike every other owner
        # lookup in this file, tracker-pointer records don't reliably carry
        # the 0x23 new-entity marker nine bytes back - confirmed against real
        # data by tools/research/scratch_tracker_identity.py (the script that
        # originally validated this identity chain against footage), whose
        # own docstring calls this out explicitly as "(any marker)". Only the
        # zero-padding immediately before the prop hash, and the handle bytes
        # before that, are load-bearing for this record type.
        #
        # `i < 8` is defense-in-depth against a negative-start wraparound on
        # `stream[i-8:i-4]` below, not currently load-bearing: for i in [0,3]
        # the zero-padding check alone already rejects (that slice is
        # structurally empty), and for i in [4,7] a TRACKER_PTR_PROP match
        # forces len(stream) >= i+4, which forces stream[i-8:i-4] to also be
        # empty - never equal to a real (always 4-byte) owner handle. Kept
        # anyway since a future change to either surrounding check could make
        # it reachable again, and removing it buys nothing.
        if i < 8 or stream[i - 4:i] != b"\x00\x00\x00\x00":
            continue
        owner = stream[i - 8:i - 4]
        if i + 8 > len(stream):
            continue
        # Same "first occurrence per owner wins" rule as uuid_owners above,
        # and for the same reason: a recycled owner slot gets a fresh
        # tracker-pointer record too (Border: 2aab1ff0 -> 00000000, then ->
        # a different real tracker f3f51df0, both well after Yuusha_440's
        # own death). Trusting only the first keeps this loop's output
        # scoped to each owner's original, real assignment.
        if owner in seen_ptr_owners:
            continue
        seen_ptr_owners.add(owner)
        ptrs.append((owner, stream[i + 4:i + 8]))

    tracker_to_username: dict[bytes, str] = {}
    state_entity_to_username: dict[bytes, str] = {}
    resolved_owners: set[bytes] = set()
    for uoff, owner in uuid_owners:
        # Only the FIRST uuid record per owner (state-entity) handle that
        # actually resolves to a preceding player is trusted - not simply
        # the first occurrence, full stop. Confirmed against three real
        # matches (Border, Tower; see task-4-investigation-report-3.md) that
        # a state-entity's owner handle gets RECYCLED after its original
        # player dies: the same 4-byte owner slot is later reused for an
        # entirely different trackable entity (not necessarily even a
        # player - Tower's case never resolves to any of that match's 10
        # rostered names), first zeroed then reassigned a genuinely
        # different real uuid. Locking on `resolved_owners` as soon as one
        # occurrence resolves, rather than on raw first-occurrence, means a
        # uuid record that happens to precede its own player's record in
        # stream order (structurally unresolvable, `preceding is None`)
        # doesn't sink the whole owner - the join keeps looking for the
        # next occurrence instead. This can't accidentally reach into
        # recycled territory: recycled records only ever appear deep in the
        # event region, long after the player's real death, while any
        # legitimate second occurrence would still be near the init region -
        # confirmed no case in the checked corpus needs this fallback at
        # all (every owner's literal first occurrence already resolves).
        if owner in resolved_owners:
            continue
        preceding = None
        for poff, name in players:
            if poff <= uoff:
                preceding = name
            else:
                break
        if preceding is None:
            continue
        resolved_owners.add(owner)
        state_entity_to_username[owner] = preceding
        for o, target in ptrs:
            if o == owner:
                tracker_to_username[target] = preceding
    return IdentityChain(tracker_to_username, state_entity_to_username)


def _extract_hit_events(
    stream: bytes, clock: ClockTable, strict: bool, errors: list[dict],
) -> list[_RawHit]:
    events = []
    for i in find_all(stream, HIT_PROP, start=clock.region_start):
        handle = full_form_handle(stream, i)
        if handle is None:
            continue
        if i + 4 >= len(stream):
            err = StreamError("truncated hit record (missing type byte)", offset=i)
            if strict:
                raise err
            errors.append({"listener": "hits", "offset": i, "error": str(err)})
            continue
        if stream[i + 4] != 0x04:
            continue
        try:
            hp_after_raw, p = read_typed_value(stream, i + 5, 0x04)
        except StreamError as e:
            if strict:
                raise
            errors.append({"listener": "hits", "offset": i, "error": str(e)})
            continue
        hp_after = int.from_bytes(hp_after_raw, "little")
        frac_after = frac_before = None
        for _ in range(8):
            # is_continuation_form only checks the byte just before
            # prop_offset - the caller must confirm p itself is in bounds
            # first (mirrors every other call site of this primitive).
            if p >= len(stream) or not is_continuation_form(stream, p + 1):
                break
            prop_offset = p + 1
            if prop_offset + 5 > len(stream):
                err = StreamError(
                    "truncated hit continuation (missing type byte)", offset=p,
                )
                if strict:
                    raise err
                errors.append({"listener": "hits", "offset": i, "error": str(err)})
                break
            prop = stream[prop_offset:prop_offset + 4]
            type_byte = stream[prop_offset + 4]
            if type_byte != 0x04:
                break
            try:
                raw, next_p = read_typed_value(stream, prop_offset + 5, type_byte)
            except StreamError as e:
                if strict:
                    raise
                errors.append({"listener": "hits", "offset": i, "error": str(e)})
                break
            if prop == FRAC_AFTER_PROP:
                frac_after = struct.unpack("<f", raw)[0]
            elif prop == FRAC_BEFORE_PROP:
                frac_before = struct.unpack("<f", raw)[0]
            p = next_p
        events.append(_RawHit(
            offset=i, ms=clock.ms_at(i), tracker_handle=handle, hp_after=hp_after,
            frac_after=frac_after, frac_before=frac_before,
        ))
    return events


def read_hits(
    stream: bytes, match_feedback: list[MatchUpdate], strict: bool, errors: list[dict],
    team_by_username: dict[str, int] | None = None,
) -> list[Hit]:
    clock = ClockTable(stream)
    identity = _build_identity_chain(stream)
    tracker_to_username = identity.tracker_to_username
    kill_anchors = extract_kill_anchors(stream, clock)
    raw_hits = _extract_hit_events(stream, clock, strict, errors)
    bursts_by_entity = extract_ammo_bursts(stream, clock, strict, errors, "hits")
    weapon_to_shooter = build_weapon_shooter_map(kill_anchors, bursts_by_entity)
    killstats_relations = find_killstats_relations(stream)
    killstats_bridge = build_killstats_bridge(
        identity.state_entity_to_username, killstats_relations,
    )
    kill_shooters = resolve_kill_shooters(kill_anchors, killstats_bridge)
    kill_pairs = {(u.username, u.target) for u in match_feedback if u.type == "Kill"}
    # A "Death" feed event is a death with no killer - falling, or otherwise
    # self-inflicted - and it names the victim in `username`, not `target`
    # (see events.read_match_feedback). It must count here, or an
    # environmental death gets flagged as a down.
    kill_times: dict[str, list[float]] = {}
    for u in match_feedback:
        victim_name = u.target if u.type == "Kill" else u.username
        if u.type in ("Kill", "Death") and victim_name:
            kill_times.setdefault(victim_name, []).append(u.time_in_seconds)
    headshot_by_pair = {
        (u.username, u.target): bool(u.headshot)
        for u in match_feedback if u.type == "Kill"
    }

    hits: list[Hit] = []
    for raw in raw_hits:
        victim = tracker_to_username.get(raw.tracker_handle)
        if victim is None:
            err = StreamError(
                f"hit tracker {raw.tracker_handle.hex()} did not resolve to a known player",
                offset=raw.offset,
            )
            if strict:
                raise err
            errors.append({"listener": "hits", "offset": raw.offset, "error": str(err)})
            continue
        max_hp = raw.hp_after / raw.frac_after if raw.frac_after else None
        hp_before = (
            raw.frac_before * max_hp if (raw.frac_before is not None and max_hp) else None
        )
        damage = (hp_before - raw.hp_after) if hp_before is not None else None
        if raw.hp_after == 0:
            # Fatal hit: bridge-only attribution (issue #6 fix), never the
            # weapon-timing path below - see attribute_kill_shooter's
            # docstring for why there's no fallback.
            shooter, reason = attribute_kill_shooter(raw.ms, victim, kill_shooters)
        else:
            shooter, reason = attribute_shooter(
                raw.ms, victim, bursts_by_entity, weapon_to_shooter, team_by_username)
        pair = (shooter, victim)
        secs = (raw.ms / 1000) if raw.ms is not None else 0.0
        # A record the feed does not corroborate as a death at this moment is
        # a down, and a down is never itself the kill. kill_pairs alone is not
        # time-scoped, so without this a down whose victim was finished much
        # later by the same shooter was reported as the kill.
        is_dbno = raw.hp_after == 0 and not any(
            abs(t - secs) <= DBNO_KILL_TOLERANCE_S for t in kill_times.get(victim, ()))
        is_kill = (raw.hp_after == 0 and shooter is not None
                   and pair in kill_pairs and not is_dbno)
        headshot = headshot_by_pair.get(pair, False) if is_kill else False
        hits.append(Hit(
            victim=victim, time=format_time(raw.ms),
            time_in_seconds=(raw.ms / 1000) if raw.ms is not None else 0.0,
            hp_before=hp_before, hp_after=float(raw.hp_after), max_hp=max_hp, damage=damage,
            headshot=headshot, is_kill=is_kill, shooter=shooter,
            shooter_unknown_reason=reason, is_dbno=is_dbno,
        ))
    hits = _drop_non_combat(hits)
    hits.extend(_derive_missing_fatal_hits(
        stream, clock, hits, match_feedback, tracker_to_username, kill_shooters,
    ))
    return hits


def _drop_non_combat(hits: list[Hit]) -> list[Hit]:
    """Remove HP changes that are not damage (issue found by the 2026-08-23
    controlled Doc recording).

    A hit is damage, so an HP INCREASE is never one: it is a revive, a Doc
    stim, a Rook plate. Corpus-wide 302 of 3370 records were increases. Above
    a player's own max HP, Doc's overheal also decays one point at a time, and
    each tick was being reported as a hit as well - 34 corpus records, but 8
    in a single round of the recording, which alone took that round from ~14
    real hits to 23.

    Only those two shapes are dropped. Real damage while overhealed is kept:
    it is a normal weapon-sized drop, not a 1-point tick. Small damage-over-
    time ticks below max HP (gas, gu mines) are real damage and stay."""
    by_victim: dict[str, list[Hit]] = {}
    for h in hits:
        by_victim.setdefault(h.victim, []).append(h)
    dropped: set[int] = set()
    for victim, hs in by_victim.items():
        hs = sorted(hs, key=lambda h: -h.time_in_seconds)   # chronological
        # MINIMUM, not maximum: an overheal record carries the raised max as
        # its own max_hp (a Doc stim reported 130 against a real 110), so
        # taking the max makes the overheal its own baseline and nothing ever
        # looks overhealed. Only healing raises it, so the floor is the base.
        max_hp = min((h.max_hp for h in hs if h.max_hp), default=None)
        prev = max_hp
        for h in hs:
            if prev is not None and h.hp_after > prev:
                dropped.add(id(h))
                prev = h.hp_after       # the heal still moved their real HP
                continue
            if (max_hp is not None and prev is not None
                    and h.hp_after > max_hp and prev - h.hp_after == 1):
                dropped.add(id(h))
            prev = h.hp_after
    return [h for h in hits if id(h) not in dropped]


def _last_state_ms(stream: bytes, clock: ClockTable, tracker: bytes) -> int | None:
    """ms of the victim's final STATE_PROP transition, or None."""
    best = None
    for i in find_all(stream, STATE_PROP, start=clock.region_start):
        if full_form_handle(stream, i) != tracker:
            continue
        if i + 5 > len(stream) or stream[i + 4] != 0x04:
            continue
        ms = clock.ms_at(i)
        # Clock counts DOWN, so the LAST transition has the smallest ms.
        if ms is not None and (best is None or ms < best):
            best = ms
    return best


def _derive_missing_fatal_hits(
    stream: bytes, clock: ClockTable, decoded: list[Hit],
    match_feedback: list[MatchUpdate], tracker_to_username: dict[bytes, str],
    kill_shooters: list[dict],
) -> list[Hit]:
    """One fatal Hit per kill whose victim never got an hpAfter==0 record
    (issue #30).

    This is a gap in the source, not in the decoder: corpus-wide all 3576
    in-region HIT_PROP occurrences are 23-form/type 0x04 and every one is
    already decoded, yet 202 of 1055 kills still have no zero-HP record. The
    victim's HP trace runs right up to the kill (186 of 193 within 5s) and
    simply stops at a nonzero value. Diagnosed against three other candidate
    causes, all ruled out: the killstats bridge (1022/1022 anchors resolve),
    replication relevance (no difference by proximity to the recorder), and
    gadget/melee kills (64.4% gun-caused vs 62.9% for normal rows).

    Deriving is not guessing about WHETHER the blow landed - the kill feed
    establishes the death and the killer independently. It is only filling in
    a record the stream withheld, so the parts that genuinely aren't measured
    stay absent: `damage` is None because the missing span can cover several
    bullets, and every such hit is flagged `derived=True` so a consumer can
    exclude it. Shooter resolution still prefers the killstats bridge over the
    feed's displayed name, matching attribute_kill_shooter's policy on DBNO
    kills (the bridge credits the downer, footage-confirmed)."""
    # Scoped to the kill's own moment, not the whole round. A victim can hold
    # a zero-HP record that is a DOWN rather than the death (issue #31): the
    # controlled recording has one downed at 40s who bled out at 3s, 37s
    # apart. Keying on "has any zero-HP record" left that death unrepresented,
    # and 68 corpus kills with it.
    fatal_times: dict[str, list[float]] = {}
    for h in decoded:
        if h.hp_after == 0:
            fatal_times.setdefault(h.victim, []).append(h.time_in_seconds)

    def already_recorded(victim: str, at: float) -> bool:
        return any(abs(t - at) <= DBNO_KILL_TOLERANCE_S
                   for t in fatal_times.get(victim, ()))
    tracker_of = {name: t for t, name in tracker_to_username.items()}
    last_hp: dict[str, float] = {}
    max_hp: dict[str, float] = {}
    for h in sorted(decoded, key=lambda h: -h.time_in_seconds):
        last_hp[h.victim] = h.hp_after          # clock counts down: last wins
        if h.max_hp is not None:
            max_hp.setdefault(h.victim, h.max_hp)

    out: list[Hit] = []
    for u in match_feedback:
        if u.type != "Kill" or not u.target:
            continue
        if already_recorded(u.target, u.time_in_seconds):
            continue
        if u.target not in tracker_to_username.values():
            continue      # victim never resolved to a tracker; nothing to anchor
        # A repeated feed entry must not double up.
        fatal_times.setdefault(u.target, []).append(u.time_in_seconds)
        tracker = tracker_of.get(u.target)
        ms = _last_state_ms(stream, clock, tracker) if tracker else None
        # Only trust the state timestamp when it belongs to THIS kill; after a
        # down the last transition can sit a long way from the death.
        if ms is not None and abs(ms / 1000 - u.time_in_seconds) > DBNO_KILL_TOLERANCE_S:
            ms = None
        secs = (ms / 1000) if ms is not None else u.time_in_seconds
        shooter = None
        if ms is not None:
            shooter, _ = attribute_kill_shooter(ms, u.target, kill_shooters)
        if shooter is None:
            shooter = u.username or None
        out.append(Hit(
            victim=u.target, time=format_time(int(secs * 1000)),
            time_in_seconds=secs,
            hp_before=last_hp.get(u.target, max_hp.get(u.target)),
            hp_after=0.0, max_hp=max_hp.get(u.target), damage=None,
            headshot=bool(u.headshot), is_kill=True, shooter=shooter,
            shooter_unknown_reason=None, derived=True,
        ))
    return out
