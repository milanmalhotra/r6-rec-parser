"""Packet-level property-update stream primitives - the packed record
grammar underlying the phase-0/1 known-format signatures and the phase-2
hits/kills/ammo signals alike. Format authority:
docs/research/phase-2-findings.md, session 10. Not r6-dissect: this grammar
was never previously documented by that project."""
from collections.abc import Iterator
from dataclasses import dataclass

from .errors import StreamError

CLOCK_PROP = bytes.fromhex("1837466c")


def find_all(stream: bytes, needle: bytes, start: int = 0, end: int | None = None):
    end = len(stream) if end is None else end
    i = stream.find(needle, start, end)
    while i != -1:
        yield i
        i = stream.find(needle, i + 1, end)


def full_form_handle(stream: bytes, prop_offset: int) -> bytes | None:
    """If the 4-byte property hash at `prop_offset` is preceded by a valid
    23-form header (`23 <handle:4> 00000000`), return the 4-byte owning
    entity handle. Otherwise None."""
    if prop_offset < 9:
        return None
    if stream[prop_offset - 9] != 0x23:
        return None
    if stream[prop_offset - 4:prop_offset] != b"\x00\x00\x00\x00":
        return None
    return stream[prop_offset - 8:prop_offset - 4]


def is_continuation_form(stream: bytes, prop_offset: int) -> bool:
    """22-form: a bare `22 <prop:4>` continuation on the current entity."""
    return prop_offset >= 1 and stream[prop_offset - 1] == 0x22


def read_typed_value(stream: bytes, pos: int, type_byte: int) -> tuple[bytes, int]:
    """Returns (raw value bytes, offset just past the value). The type byte
    is ambiguous between int/float purposes - callers decode the raw bytes
    themselves (int.from_bytes or struct.unpack('<f', ...)) once they know
    which specific property they're reading."""
    if type_byte == 0x01:
        width = 1
    elif type_byte == 0x04:
        width = 4
    elif type_byte == 0x08:
        width = 8
    else:
        raise StreamError(f"unrecognized property type byte {type_byte:#x}", offset=pos)
    # Bytes slicing silently clips instead of raising, so a truncated stream
    # would otherwise fabricate a short value and an overshooting next_pos
    # with no signal anything was wrong. Unlike ClockTable (which scans many
    # candidate matches and can just skip a bad one), this is a single direct
    # call with no "skip and keep going" option - the caller asked for a
    # specific value at a specific position, so truncation here must raise.
    if pos + width > len(stream):
        raise StreamError(f"truncated property value (need {width} bytes)", offset=pos)
    return stream[pos:pos + width], pos + width


class ClockTable:
    """Millisecond round-clock lookup (`1837466c`), binary-searchable by
    stream offset. The clock counts DOWN, so the real per-tick region starts
    at the first occurrence of the maximum ms value seen anywhere in the
    stream - earlier coincidental byte matches (e.g. in the init/loadout
    region) are excluded from the lookup table."""

    def __init__(self, stream: bytes):
        entries = []
        for i in find_all(stream, CLOCK_PROP):
            # Type byte lives at i+4; the 4-byte value spans i+5..i+8
            # inclusive, so the stream must have length >= i + 9. This one
            # check covers the type-byte bounds too, since i+9 > len(stream)
            # implies i+4 could still be in bounds but the value bytes
            # would not be - and if the value region is in bounds, the type
            # byte position necessarily is too (it comes before it).
            if i + 9 > len(stream):
                continue
            if stream[i + 4] != 0x04:
                continue
            if full_form_handle(stream, i) is None and not is_continuation_form(stream, i):
                continue
            ms = int.from_bytes(stream[i + 5:i + 9], "little")
            entries.append((i, ms))
        if not entries:
            raise StreamError("no round-clock entries found in stream", offset=0)
        max_ms = max(ms for _, ms in entries)
        self.region_start = next(o for o, ms in entries if ms == max_ms)
        self._table = [(o, ms) for o, ms in entries if o >= self.region_start]

    def ms_at(self, offset: int) -> int | None:
        lo, hi = 0, len(self._table)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._table[mid][0] <= offset:
                lo = mid + 1
            else:
                hi = mid
        return self._table[lo - 1][1] if lo else None


@dataclass
class PacketFrame:
    """One live-region framed packet. Framing (phase-2 findings, session 10):
    [seq u32 LE][len u32 LE][00 00 00 00 04][innerlen u32 == len - 0x11][payload].
    The seq counter shares sequence space with the movement section's tick
    frame counters (phase-3 findings, session 3) - that shared space is what
    makes the positions time bridge possible."""
    offset: int
    seq: int
    payload_start: int
    payload_len: int


def iter_packet_frames(stream: bytes, start: int, end: int) -> Iterator[PacketFrame]:
    """Yield each framed packet in [start, end). Validation: the 5 marker
    bytes, the innerlen relationship, and (unlike the research instrument,
    where bytes-slicing silently clipped) that the payload lies fully within
    the stream - a truncated final frame is skipped, not fabricated."""
    i = max(start, 0)
    end = min(end, len(stream))
    while i < end - 17:
        if stream[i + 8:i + 13] == b"\x00\x00\x00\x00\x04":
            length = int.from_bytes(stream[i + 4:i + 8], "little")
            innerlen = int.from_bytes(stream[i + 13:i + 17], "little")
            if length - innerlen == 0x11 and 0 < innerlen < 100000 \
                    and i + 17 + innerlen <= end:
                yield PacketFrame(
                    offset=i,
                    seq=int.from_bytes(stream[i:i + 4], "little"),
                    payload_start=i + 17,
                    payload_len=innerlen,
                )
                i += 17 + innerlen
                continue
        i += 1


KILL_PROP = bytes.fromhex("1cd2b19d")
AMMO_PROP = bytes.fromhex("77ca96de")
SHOOTER_NAME_PROP = bytes.fromhex("d9133cba")
VICTIM_NAME_PROP = bytes.fromhex("ac190f70")
KILLSTATS_RELATION_PROP = bytes.fromhex("eb219b38")

KILL_MS_TOLERANCE = 100
BURST_GAP_MS = 2500
KILL_NAME_WINDOW = 1200
KILL_BRIDGE_MAX_LEAD_MS = 100
KILL_BRIDGE_MAX_LAG_MS = 2000

NO_GUNFIRE_CORRELATED = "no_gunfire_correlated"
NO_KILL_ANCHOR = "no_kill_anchor"
# Every weapon that could have caused the hit belongs to the victim's own
# team. Real friendly fire exists, but the candidate pool is the weapons we
# managed to identify rather than the plausible shooters, so a same-team
# result is far more often a bystander winning by default (issue #28).
SAME_TEAM_ONLY = "same_team_only"


@dataclass
class AmmoEvent:
    ms: int | None
    mag: int


def read_length_prefixed_string(stream: bytes, at: int) -> tuple[str, int]:
    """Reads a 1-byte length prefix followed by that many UTF-8 bytes,
    starting at `at` (the length-byte position). Returns (decoded string,
    offset just past the string body). Shared by every length-prefixed
    string read in this project (kill-event shooter/victim names, player-
    record names, the uuid record's content) instead of separate hand-rolled
    versions.

    Bytes slicing silently clips instead of raising when a claimed length
    runs past the end of the stream, which would otherwise let a truncated
    record return a corrupted-but-"successful" string with no error signal
    at all - exactly the failure this project's error contract exists to
    prevent. Raises StreamError in both truncation cases (missing length
    byte, or body running past EOF) so every call site can react
    consistently - whether that means raise/record-an-error, or, for scans
    that treat a bad candidate as simply "not a match", just skip it.

    Note: this only catches truncation relative to the *whole* stream. If a
    length byte is simply wrong (not truncated) but enough trailing stream
    data happens to exist from other records to satisfy it, this can't
    detect that - the format has no independent record-boundary marker to
    check against. That's a structural limit of a length-prefixed encoding,
    not something a bounds check alone can close."""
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


def format_time(ms: int | None) -> str:
    if ms is None:
        return ""
    secs = ms // 1000
    return f"{secs // 60}:{secs % 60:02d}"


def extract_kill_anchors(stream: bytes, clock: ClockTable) -> list[dict]:
    """Structural scan with no strict/errors plumbing of its own - a
    truncated shooter/victim name candidate is skipped in favor of trying
    the next occurrence in the window; if none pan out, the anchor simply
    isn't recorded at all - never a corrupted name."""
    anchors = []
    for i in find_all(stream, KILL_PROP, start=clock.region_start):
        handle = full_form_handle(stream, i)
        if handle is None:
            continue
        window_end = i + KILL_NAME_WINDOW
        shooter = victim = None
        for j in find_all(stream, b"\x22" + SHOOTER_NAME_PROP, i, window_end):
            try:
                shooter, _ = read_length_prefixed_string(stream, j + 5)
            except StreamError:
                continue
            break
        for j in find_all(stream, b"\x22" + VICTIM_NAME_PROP, i, window_end):
            try:
                victim, _ = read_length_prefixed_string(stream, j + 5)
            except StreamError:
                continue
            break
        ms = clock.ms_at(i)
        if shooter and victim and ms is not None:
            anchors.append({"ms": ms, "shooter": shooter, "victim": victim, "handle": handle})
    return anchors


def resolve_kill_shooters(
    kill_anchors: list[dict], killstats_bridge: dict[bytes, str],
) -> list[dict]:
    """Re-derives each kill anchor's shooter from the killstats bridge
    (issue #6 fix) instead of trusting the KILL_NAME_WINDOW feed-name scan
    directly - corpus validation (2026-07-30) showed the two agree 97.2% of
    the time on joined anchors, with the bridge independently correct on
    the disagreements. An anchor whose owner handle isn't in the bridge is
    dropped entirely (not kept with the old feed name) - callers must treat
    a dropped anchor the same as no anchor at all.

    Deliberate: on DBNO kills the bridge credits the *downer*, not the
    finisher named in the kill feed (footage-confirmed, Calypso R02) - so
    the ~6 corpus cases where the bridge disagrees with the feed's displayed
    name are correct behavior, not a bug to fix."""
    resolved = []
    for anchor in kill_anchors:
        shooter = killstats_bridge.get(anchor["handle"])
        if shooter is None:
            continue
        resolved.append({"ms": anchor["ms"], "victim": anchor["victim"], "shooter": shooter})
    return resolved


def find_killstats_relations(stream: bytes) -> list[tuple[bytes, bytes]]:
    """Each '1b <state-handle:4> 00000000 eb219b38 <killstats-handle:4>
    00000000' relation bridges a player's identity-resolved state entity
    (the same handle _build_identity_chain resolves to a username) to their
    per-shooter kill-stats entity - the entity that owns their KILL_PROP
    records (issue #6 fix). Same 1b-form record family as the rejected
    a57aaa29 lead investigated for issues #4/#6 (2026-07-20) - marker-byte
    handling mirrors _build_identity_chain's TRACKER_PTR_PROP loop, which
    established that this record family's marker byte isn't reliably 0x23
    like a full_form_handle record."""
    relations = []
    for i in find_all(stream, KILLSTATS_RELATION_PROP):
        # i - 9 is the marker byte: its value goes unchecked (see docstring)
        # but a genuine record still needs room for it ahead of the handle
        # and zero padding, so a prop hash any closer to the start of the
        # stream can't be a real relation.
        if i < 9 or stream[i - 4:i] != b"\x00\x00\x00\x00":
            continue
        if i + 8 > len(stream):
            continue
        state_handle = stream[i - 8:i - 4]
        killstats_handle = stream[i + 4:i + 8]
        relations.append((state_handle, killstats_handle))
    return relations


def build_killstats_bridge(
    state_entity_to_username: dict[bytes, str],
    relations: list[tuple[bytes, bytes]],
) -> dict[bytes, str]:
    """Maps each kill-stats entity handle to the real username of the
    player it belongs to, via the state-entity relation. A relation whose
    state handle never resolved to a real player (e.g. a non-player entity
    coincidentally matching the byte pattern) is silently excluded here -
    not a guess, just absence of a resolvable identity, matching how
    _build_identity_chain already treats unresolvable owners."""
    bridge: dict[bytes, str] = {}
    for state_handle, killstats_handle in relations:
        username = state_entity_to_username.get(state_handle)
        if username is not None:
            bridge[killstats_handle] = username
    return bridge


def extract_ammo_bursts(
    stream: bytes, clock: ClockTable, strict: bool, errors: list[dict], listener: str,
) -> dict[bytes, list[list[AmmoEvent]]]:
    by_entity: dict[bytes, list[AmmoEvent]] = {}
    for i in find_all(stream, AMMO_PROP, start=clock.region_start):
        handle = full_form_handle(stream, i)
        if handle is None:
            continue
        if i + 4 >= len(stream):
            err = StreamError("truncated ammo record (missing type byte)", offset=i)
            if strict:
                raise err
            errors.append({"listener": listener, "offset": i, "error": str(err)})
            continue
        if stream[i + 4] != 0x04:
            continue
        try:
            mag_raw, _ = read_typed_value(stream, i + 5, 0x04)
        except StreamError as e:
            if strict:
                raise
            errors.append({"listener": listener, "offset": i, "error": str(e)})
            continue
        mag = int.from_bytes(mag_raw, "little")
        by_entity.setdefault(handle, []).append(AmmoEvent(ms=clock.ms_at(i), mag=mag))
    return {handle: _group_bursts(events) for handle, events in by_entity.items()}


def _group_bursts(events: list[AmmoEvent]) -> list[list[AmmoEvent]]:
    bursts: list[list[AmmoEvent]] = []
    current: list[AmmoEvent] = []
    for ev in events:
        if (current and current[-1].ms is not None and ev.ms is not None
                and current[-1].ms - ev.ms > BURST_GAP_MS):
            bursts.append(current)
            current = []
        current.append(ev)
    if current:
        bursts.append(current)
    return bursts


def _burst_brackets(burst: list[AmmoEvent], ms: int) -> bool:
    ms_values = [e.ms for e in burst if e.ms is not None]
    if not ms_values:
        return False
    return min(ms_values) - KILL_MS_TOLERANCE <= ms <= max(ms_values) + KILL_MS_TOLERANCE


def _shot_times(bursts: list[list[AmmoEvent]]) -> list[int]:
    """ms of every trigger pull across this entity's bursts. Same 1-10
    decrease filter shots.py applies; burst boundaries are irrelevant to
    reload detection so the sequence is flattened first."""
    events = [ev for burst in bursts for ev in burst]
    return [cur.ms for prev, cur in zip(events, events[1:])
            if cur.ms is not None and 1 <= prev.mag - cur.mag <= 10]


def _fires_near(shot_ms: list[int], anchor_ms: int) -> bool:
    """A trigger pull within KILL_MS_TOLERANCE of the kill, either side.
    Physically the shot precedes the kill, but both timestamps are read off
    the same ~70-140ms round clock, so quantization routinely puts the shot
    on the tick after the anchor. Measured over 161 rounds: a one-sided
    window leaves 25.8% of anchors with no candidate at all, symmetric only
    8.9%, and symmetric also isolates a single weapon more often (58.9% vs
    46.4%)."""
    return any(abs(m - anchor_ms) <= KILL_MS_TOLERANCE for m in shot_ms)


def _burst_intervals(bursts: list[list[AmmoEvent]]) -> list[tuple[int, int]]:
    """(start, end) per burst, in countdown ms so start >= end."""
    out = []
    for b in bursts:
        ms = [e.ms for e in b if e.ms is not None]
        if ms:
            out.append((max(ms), min(ms)))
    return out


def _intervals_overlap(a: list[tuple[int, int]], b: list[tuple[int, int]]) -> bool:
    return any(min(s1, s2) - max(e1, e2) > 0 for s1, e1 in a for s2, e2 in b)


def build_weapon_shooter_map(
    kill_anchors: list[dict], bursts_by_entity: dict[bytes, list[list[AmmoEvent]]],
) -> dict[bytes, str]:
    """weapon entity -> the username that fired it, or absent when the
    evidence does not single one out (GitHub issue #28).

    Until 2026-08-23 this walked the anchors and gave each one every
    still-unassigned entity whose burst merely BRACKETED the anchor's ms.
    Bracketing tolerates BURST_GAP_MS between readings, so a victim still
    shooting as they died sat inside their own killer's window and had their
    entire round of gunfire credited to the killer (the Border
    BallCradler/Xquiset leak). Corpus measurement over 181 rounds: 74% of
    entity pairs sharing a shooter were firing simultaneously, which one
    player cannot do, and only 3.1 of 10 players per round got any weapon.

    Nothing in the packet stream names a weapon's owner - seven structural
    avenues were ruled out (see the 2026-08-23 spec) - so ownership can only
    be inferred, and the inference has to be conservative.

    A kill is caused by a bullet fired at essentially the same moment, so the
    killer's weapon must have a real trigger pull within KILL_MS_TOLERANCE of
    the anchor, not merely a burst spanning it. That alone does not identify
    an owner, because a firefight has several guns going off within 100ms of
    any kill. What breaks the tie is resolving the confident anchors first:
    an anchor with exactly one candidate names that candidate's owner
    outright, and each entity so named then explains away its own coincidental
    appearances at other anchors. Iterating that to a fixpoint recovers the
    true owner in cases a one-shot majority vote throws away as ambiguous -
    Border R01's BallCradler is the worked example, where his real 106-shot
    weapon also fires within 100ms of refrag..'s kill.

    An anchor that already has a candidate belonging to its own shooter is
    considered explained and yields nothing further, which is what stops a
    second, unrelated weapon being swept in behind the real one. One player
    also cannot fire two weapons at once, so an assignment overlapping an
    entity that shooter already holds is refused. Anything still unresolved is
    left absent: an honest unknown, never a guess."""
    shot_ms = {e: _shot_times(b) for e, b in bursts_by_entity.items()}
    intervals = {e: _burst_intervals(b) for e, b in bursts_by_entity.items()}
    # Deterministic anchor order; ms descends with real time (clock counts down).
    anchors = sorted(kill_anchors, key=lambda a: (-a["ms"], a["shooter"], a["victim"]))
    candidates = {
        id(a): sorted(e for e in bursts_by_entity if _fires_near(shot_ms[e], a["ms"]))
        for a in anchors
    }
    weapon_to_shooter: dict[bytes, str] = {}

    def claim(entity: bytes, shooter: str) -> bool:
        if any(held == shooter and _intervals_overlap(intervals[entity], intervals[other])
               for other, held in weapon_to_shooter.items()):
            return False
        weapon_to_shooter[entity] = shooter
        return True

    def unexplained(a: dict) -> bool:
        return not any(weapon_to_shooter.get(e) == a["shooter"]
                       for e in candidates[id(a)])

    def sole_free_candidate(a: dict) -> bytes | None:
        free = [e for e in candidates[id(a)] if e not in weapon_to_shooter]
        return free[0] if len(free) == 1 else None

    changed = True
    while changed:
        changed = False
        for a in anchors:
            if not unexplained(a):
                continue
            entity = sole_free_candidate(a)
            if entity is None:
                continue
            # The same weapon cannot have fired the killing shot for two
            # different players. If it is the only explanation left for
            # rival shooters' kills too, the evidence contradicts itself and
            # nothing is claimed.
            rivals = {b["shooter"] for b in anchors
                      if unexplained(b) and sole_free_candidate(b) == entity}
            if len(rivals) > 1:
                continue
            if claim(entity, a["shooter"]):
                changed = True
    return weapon_to_shooter


def _closest_event_ms_distance(bursts: list[list[AmmoEvent]], ms: int) -> int:
    """Smallest |event.ms - ms| across every individual ammo event in these
    bursts (not the burst's overall span) - used to rank competing weapons
    when more than one brackets the same hit, not to decide bracketing
    itself (that stays _burst_brackets's looser, already-validated span
    check)."""
    return min(abs(e.ms - ms) for b in bursts for e in b if e.ms is not None)


def attribute_shooter(
    ms: int | None, victim: str | None,
    bursts_by_entity: dict[bytes, list[list[AmmoEvent]]],
    weapon_to_shooter: dict[bytes, str],
    team_by_username: dict[str, int] | None = None,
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
        # Siege has no self-inflicted-gunfire mechanic. See
        # docs/research/phase-2-findings.md session 10 and
        # recparser/hits.py's module docs for the alvaggs./GodIyWrx case
        # this exclusion was found from. A no-op when victim is None (shots
        # have no victim of their own to exclude against).
        if shooter == victim:
            continue
        candidates.append((_closest_event_ms_distance(bursts_by_entity[entity], ms), shooter))
    if not candidates:
        return None, NO_KILL_ANCHOR
    # Same-team candidates are dropped after the pool is built, so a hit that
    # had a real opponent firing still resolves to them; only a pool that is
    # entirely teammates falls through to unknown.
    if team_by_username:
        victim_team = team_by_username.get(victim) if victim is not None else None
        if victim_team is not None:
            # A shooter absent from the map keeps its candidacy: unknown is
            # not the same as same-team.
            opposing = [c for c in candidates
                        if team_by_username.get(c[1]) != victim_team]
            if not opposing:
                return None, SAME_TEAM_ONLY
            candidates = opposing
    # Stable sort on distance alone: an exact tie between two DIFFERENT
    # shooters resolves by whichever entity came first in
    # bursts_by_entity's scan order, not a deliberate tie-break rule. Known,
    # accepted imprecision - not silently guessed, just not disambiguated
    # further; a real fix would need a tighter signal than ms-distance alone.
    candidates.sort(key=lambda c: c[0])
    return candidates[0][1], None


def attribute_kill_shooter(
    ms: int | None, victim: str | None, kill_shooters: list[dict],
) -> tuple[str | None, str | None]:
    """Fatal-hit (hp_after==0) shooter attribution via the killstats bridge
    (issue #6 fix) - deliberately has NO fallback to attribute_shooter's
    weapon-timing map. Corpus data (2026-07-30) showed that map is wrong
    ~15% of the time on the cases where it's checkable against this bridge,
    so trusting it silently on the ~10% of hits the bridge can't reach
    isn't justified - an honest NO_KILL_ANCHOR is preferred, matching how
    issue #4's no-kill-anchor cases already degrade.

    Window is directional: a kill-confirm record trails the terminal hit by
    0-2s for DBNO downs (numerically LOWER ms, this codebase's clock counts
    down - see ClockTable), with a small 100ms slack for the anchor landing
    a tick earlier due to clock-table granularity. Anything outside that,
    including same-victim anchors from an entirely different round-earlier
    kill, is excluded rather than guessed at."""
    if ms is None or victim is None:
        return None, NO_KILL_ANCHOR
    candidates = [
        (abs(ms - a["ms"]), a["shooter"])
        for a in kill_shooters
        if a["victim"] == victim
        and a["shooter"] != victim
        and -KILL_BRIDGE_MAX_LEAD_MS <= ms - a["ms"] <= KILL_BRIDGE_MAX_LAG_MS
    ]
    if not candidates:
        return None, NO_KILL_ANCHOR
    candidates.sort(key=lambda c: c[0])
    return candidates[0][1], None
