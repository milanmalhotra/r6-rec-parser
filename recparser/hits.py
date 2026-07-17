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


def _parse_string(stream: bytes, at: int) -> str:
    ln = stream[at]
    return stream[at + 1:at + 1 + ln].decode("utf-8", errors="replace")


def _build_identity_chain(stream: bytes) -> dict[bytes, str]:
    players: list[tuple[int, str]] = []
    for i in find_all(stream, PLAYER_SIG):
        ln = stream[i + 5]
        players.append((i, stream[i + 6:i + 6 + ln].decode("utf-8", errors="replace")))

    uuid_owners: list[tuple[int, bytes]] = []
    for i in find_all(stream, UUID_PROP):
        if stream[i + 4] != 0x24:
            continue
        raw = stream[i + 5:i + 5 + 36]
        try:
            uuid_str = raw.decode("ascii")
        except UnicodeDecodeError:
            continue
        if uuid_str.count("-") != 4:
            continue
        owner = full_form_handle(stream, i)
        if owner is None:
            continue
        uuid_owners.append((i, owner))

    ptrs: list[tuple[bytes, bytes]] = []
    for i in find_all(stream, TRACKER_PTR_PROP):
        owner = full_form_handle(stream, i)
        if owner is None:
            continue
        ptrs.append((owner, stream[i + 4:i + 8]))

    tracker_to_username: dict[bytes, str] = {}
    for uoff, owner in uuid_owners:
        preceding = None
        for poff, name in players:
            if poff <= uoff:
                preceding = name
            else:
                break
        if preceding is None:
            continue
        for o, target in ptrs:
            if o == owner:
                tracker_to_username[target] = preceding
    return tracker_to_username


def _extract_kill_anchors(stream: bytes, clock: ClockTable) -> list[dict]:
    anchors = []
    for i in find_all(stream, KILL_PROP, start=clock.region_start):
        if full_form_handle(stream, i) is None:
            continue
        window_end = i + KILL_NAME_WINDOW
        shooter = victim = None
        for j in find_all(stream, b"\x22" + SHOOTER_NAME_PROP, i, window_end):
            shooter = _parse_string(stream, j + 5)
            break
        for j in find_all(stream, b"\x22" + VICTIM_NAME_PROP, i, window_end):
            victim = _parse_string(stream, j + 5)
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
        if handle is None or stream[i + 4] != 0x04:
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
        if handle is None or stream[i + 4] != 0x04:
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


def _attribute_shooter(
    ms: int | None, bursts_by_entity: dict[bytes, list[list[_AmmoEvent]]],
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
    for entity in bracketing:
        if entity in weapon_to_shooter:
            return weapon_to_shooter[entity], None
    return None, NO_KILL_ANCHOR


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
        shooter, reason = _attribute_shooter(raw.ms, bursts_by_entity, weapon_to_shooter)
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
