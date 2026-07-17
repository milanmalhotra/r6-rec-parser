"""Hits/kills decoder: real per-hit HP tracking, millisecond timing, and
kill-anchored shooter attribution. Supersedes the TLV-based hit_number field
this project shipped 2026-07-15 (see GitHub issue #3 for why it was wrong).
Format authority: docs/research/phase-2-findings.md, session 10. Research-
derived, NOT a faithful r6-dissect port (compare events.py, which is). A
different grammar from recparser/combat.py's loadout TLV chain - built on
recparser/proplog.py's packet-level property-update primitives instead."""
import struct
from dataclasses import dataclass

from .errors import StreamError
from .events import MatchUpdate
from .proplog import ClockTable, find_all, full_form_handle, is_continuation_form, read_typed_value

HIT_PROP = bytes.fromhex("252676c9")
KILL_PROP = bytes.fromhex("1cd2b19d")
FRAC_AFTER_PROP = bytes.fromhex("08bf9dfb")
FRAC_BEFORE_PROP = bytes.fromhex("dd7b52c9")
AMMO_PROP = bytes.fromhex("77ca96de")
SHOOTER_NAME_PROP = bytes.fromhex("d9133cba")
VICTIM_NAME_PROP = bytes.fromhex("ac190f70")
UUID_PROP = bytes.fromhex("8a509bd0")
TRACKER_PTR_PROP = bytes.fromhex("4154dcc4")
PLAYER_SIG = bytes.fromhex("2207949bdc")

KILL_MS_TOLERANCE = 100
BURST_GAP_MS = 2500
KILL_NAME_WINDOW = 1200

NO_GUNFIRE_CORRELATED = "no_gunfire_correlated"
NO_KILL_ANCHOR = "no_kill_anchor"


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


@dataclass
class _RawHit:
    offset: int
    ms: int | None
    tracker_handle: bytes
    hp_after: int
    frac_after: float | None
    frac_before: float | None


@dataclass
class _AmmoEvent:
    ms: int | None
    mag: int


def _read_length_prefixed_string(stream: bytes, at: int) -> tuple[str, int]:
    """Reads a 1-byte length prefix followed by that many UTF-8 bytes,
    starting at `at` (the length-byte position). Returns (decoded string,
    offset just past the string body). Shared by every length-prefixed
    string read in this file (kill-event shooter/victim names, player-record
    names, the uuid record's content) instead of three separate hand-rolled
    versions.

    Bytes slicing silently clips instead of raising when a claimed length
    runs past the end of the stream, which would otherwise let a truncated
    record return a corrupted-but-"successful" string with no error signal
    at all - exactly the failure this project's error contract exists to
    prevent. Raises StreamError in both truncation cases (missing length
    byte, or body running past EOF) so every call site can react
    consistently - whether that means raise/record-an-error, or, for scans
    that treat a bad candidate as simply "not a match" (mirroring
    full_form_handle returning None elsewhere in this file), just skip it.

    Note: this only catches truncation relative to the *whole* stream. If a
    length byte is simply wrong (not truncated) but enough trailing stream
    data happens to exist from other records to satisfy it, this can't
    detect that - the format has no independent record-boundary marker to
    check against. That's a structural limit of a length-prefixed encoding,
    not something a bounds check alone can close.
    """
    if at >= len(stream):
        raise StreamError("truncated length-prefixed string (missing length byte)", offset=at)
    ln = stream[at]
    end = at + 1 + ln
    if end > len(stream):
        raise StreamError(
            f"truncated length-prefixed string (need {ln} bytes, "
            f"{len(stream) - at - 1} available)", offset=at,
        )
    return stream[at + 1:end].decode("utf-8", errors="replace"), end


def _build_identity_chain(stream: bytes) -> dict[bytes, str]:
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
            name, _ = _read_length_prefixed_string(stream, i + 5)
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
            uuid_str, _ = _read_length_prefixed_string(stream, i + 4)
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
        for o, target in ptrs:
            if o == owner:
                tracker_to_username[target] = preceding
    return tracker_to_username


def _extract_kill_anchors(stream: bytes, clock: ClockTable) -> list[dict]:
    """Also a structural scan without its own strict/errors plumbing (see
    _build_identity_chain's docstring for the general reasoning). A
    truncated shooter/victim name candidate is skipped in favor of trying
    the next occurrence in the window; if none pan out, the anchor simply
    isn't recorded at all - never a corrupted name."""
    anchors = []
    for i in find_all(stream, KILL_PROP, start=clock.region_start):
        if full_form_handle(stream, i) is None:
            continue
        window_end = i + KILL_NAME_WINDOW
        shooter = victim = None
        for j in find_all(stream, b"\x22" + SHOOTER_NAME_PROP, i, window_end):
            try:
                shooter, _ = _read_length_prefixed_string(stream, j + 5)
            except StreamError:
                continue
            break
        for j in find_all(stream, b"\x22" + VICTIM_NAME_PROP, i, window_end):
            try:
                victim, _ = _read_length_prefixed_string(stream, j + 5)
            except StreamError:
                continue
            break
        ms = clock.ms_at(i)
        if shooter and victim and ms is not None:
            anchors.append({"ms": ms, "shooter": shooter, "victim": victim})
    return anchors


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


def _extract_ammo_bursts(
    stream: bytes, clock: ClockTable, strict: bool, errors: list[dict],
) -> dict[bytes, list[list[_AmmoEvent]]]:
    by_entity: dict[bytes, list[_AmmoEvent]] = {}
    for i in find_all(stream, AMMO_PROP, start=clock.region_start):
        handle = full_form_handle(stream, i)
        if handle is None:
            continue
        if i + 4 >= len(stream):
            err = StreamError("truncated ammo record (missing type byte)", offset=i)
            if strict:
                raise err
            errors.append({"listener": "hits", "offset": i, "error": str(err)})
            continue
        if stream[i + 4] != 0x04:
            continue
        try:
            mag_raw, _ = read_typed_value(stream, i + 5, 0x04)
        except StreamError as e:
            if strict:
                raise
            errors.append({"listener": "hits", "offset": i, "error": str(e)})
            continue
        mag = int.from_bytes(mag_raw, "little")
        by_entity.setdefault(handle, []).append(_AmmoEvent(ms=clock.ms_at(i), mag=mag))
    return {handle: _group_bursts(events) for handle, events in by_entity.items()}


def _group_bursts(events: list[_AmmoEvent]) -> list[list[_AmmoEvent]]:
    bursts: list[list[_AmmoEvent]] = []
    current: list[_AmmoEvent] = []
    for ev in events:
        if (current and current[-1].ms is not None and ev.ms is not None
                and current[-1].ms - ev.ms > BURST_GAP_MS):
            bursts.append(current)
            current = []
        current.append(ev)
    if current:
        bursts.append(current)
    return bursts


def _burst_brackets(burst: list[_AmmoEvent], ms: int) -> bool:
    ms_values = [e.ms for e in burst if e.ms is not None]
    if not ms_values:
        return False
    return min(ms_values) - KILL_MS_TOLERANCE <= ms <= max(ms_values) + KILL_MS_TOLERANCE


def _build_weapon_shooter_map(
    kill_anchors: list[dict], bursts_by_entity: dict[bytes, list[list[_AmmoEvent]]],
) -> dict[bytes, str]:
    weapon_to_shooter: dict[bytes, str] = {}
    for anchor in kill_anchors:
        for entity, bursts in bursts_by_entity.items():
            if entity in weapon_to_shooter:
                continue
            if any(_burst_brackets(b, anchor["ms"]) for b in bursts):
                weapon_to_shooter[entity] = anchor["shooter"]
    return weapon_to_shooter


def _closest_event_ms_distance(bursts: list[list[_AmmoEvent]], ms: int) -> int:
    """Smallest |event.ms - ms| across every individual ammo event in these
    bursts (not the burst's overall span) - used to rank competing weapons
    when more than one brackets the same hit, not to decide bracketing
    itself (that stays _burst_brackets's looser, already-validated span
    check)."""
    return min(abs(e.ms - ms) for b in bursts for e in b if e.ms is not None)


def _attribute_shooter(
    ms: int | None, victim: str | None,
    bursts_by_entity: dict[bytes, list[list[_AmmoEvent]]],
    weapon_to_shooter: dict[bytes, str],
) -> tuple[str | None, str | None]:
    if ms is None:
        return None, NO_GUNFIRE_CORRELATED
    bracketing = [
        entity for entity, bursts in bursts_by_entity.items()
        if any(_burst_brackets(b, ms) for b in bursts)
    ]
    if not bracketing:
        return None, NO_GUNFIRE_CORRELATED
    # Rank every candidate weapon by how close its nearest individual shot
    # actually landed to this hit's own ms, instead of just returning
    # whichever mapped entity happens to be encountered first in dict-
    # iteration order. Real data showed this matters even outside the
    # self-attribution case below: in one match, a bystander's weapon
    # (dist ~350ms) was returned as the shooter of a kill ahead of the
    # actual killer's weapon, which had an ammo event at the *exact* kill
    # ms (dist 0) - purely because it was inserted into the dict first.
    # Preferring the closest candidate fixes that class of mis-attribution
    # too, not just the self-hit case.
    candidates: list[tuple[int, str]] = []
    for entity in bracketing:
        shooter = weapon_to_shooter.get(entity)
        if shooter is None:
            continue
        # A weapon's ammo-fire burst is never legitimate evidence a player
        # shot themselves - this HIT_PROP channel tracks bullet damage, and
        # Siege has no self-inflicted-gunfire mechanic. This matters because
        # _build_weapon_shooter_map can map MULTIPLE weapons to the same
        # kill's shooter when two combatants trade shots near-simultaneously
        # (both weapons' bursts bracket the kill's ms within tolerance) - if
        # one of those weapons is actually the *other* combatant's gun, and
        # that other combatant's own hit on the killer lands in the same
        # window, the old "first mapped bracketing entity wins" logic
        # attributed the killer as shooting themselves. Excluding any
        # candidate whose mapped shooter equals this hit's own victim
        # catches that collision here, without needing to fully
        # disambiguate the map itself (see recparser/hits.py module docs
        # and docs/research/phase-2-findings.md session 10 for the
        # alvaggs./GodIyWrx case this was found from).
        if shooter == victim:
            continue
        candidates.append((_closest_event_ms_distance(bursts_by_entity[entity], ms), shooter))
    if not candidates:
        return None, NO_KILL_ANCHOR
    # Stable sort on distance alone: an exact tie between two DIFFERENT
    # shooters (seen in real data - Border's GreasyJam kill has two weapons
    # tied at 35ms) resolves by whichever entity came first in
    # bursts_by_entity's scan order, not a deliberate tie-break rule. Known,
    # accepted imprecision - not silently guessed, just not disambiguated
    # further; a real fix would need a tighter signal than ms-distance alone.
    candidates.sort(key=lambda c: c[0])
    return candidates[0][1], None


def _time_str(ms: int | None) -> str:
    if ms is None:
        return ""
    secs = ms // 1000
    return f"{secs // 60}:{secs % 60:02d}"


def read_hits(
    stream: bytes, match_feedback: list[MatchUpdate], strict: bool, errors: list[dict],
) -> list[Hit]:
    clock = ClockTable(stream)
    tracker_to_username = _build_identity_chain(stream)
    kill_anchors = _extract_kill_anchors(stream, clock)
    raw_hits = _extract_hit_events(stream, clock, strict, errors)
    bursts_by_entity = _extract_ammo_bursts(stream, clock, strict, errors)
    weapon_to_shooter = _build_weapon_shooter_map(kill_anchors, bursts_by_entity)
    kill_pairs = {(u.username, u.target) for u in match_feedback if u.type == "Kill"}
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
        shooter, reason = _attribute_shooter(raw.ms, victim, bursts_by_entity, weapon_to_shooter)
        pair = (shooter, victim)
        is_kill = raw.hp_after == 0 and shooter is not None and pair in kill_pairs
        headshot = headshot_by_pair.get(pair, False) if is_kill else False
        hits.append(Hit(
            victim=victim, time=_time_str(raw.ms),
            time_in_seconds=(raw.ms / 1000) if raw.ms is not None else 0.0,
            hp_before=hp_before, hp_after=float(raw.hp_after), max_hp=max_hp, damage=damage,
            headshot=headshot, is_kill=is_kill, shooter=shooter, shooter_unknown_reason=reason,
        ))
    return hits
