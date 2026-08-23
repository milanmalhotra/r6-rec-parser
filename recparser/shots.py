"""Shots decoder: one entry per real trigger pull (not just hits), with
millisecond timing and kill-anchored shooter attribution, cross-linked to
hits.py's Hit output when a shot connects. Format authority: session 7 of
docs/research/phase-2-findings.md (the 77ca96de ammo-decrement mechanism)
and docs/specs/2026-07-17-phase-2-shots-decoder-design.md. Research-derived,
NOT a faithful r6-dissect port. Reuses recparser/proplog.py's ammo-burst/
kill-anchor/weapon-shooter-map primitives (originally built for
recparser/hits.py, promoted 2026-07-17 for this reuse) rather than
re-deriving them - a shot's shooter is looked up directly from the weapon
entity that produced it, not via proplog.attribute_shooter's bracketing/
ranking: a shot event's own firing weapon is never ambiguous (unlike a hit,
where which weapon caused it is the unknown), only whether that weapon has
a known owner."""
from dataclasses import dataclass

from .hits import Hit
from .proplog import (
    KILL_MS_TOLERANCE, NO_KILL_ANCHOR, AmmoEvent, ClockTable,
    build_weapon_shooter_map, extract_ammo_bursts, extract_kill_anchors,
    format_time,
)


@dataclass
class ShotHit:
    victim: str
    damage: float | None
    is_kill: bool


@dataclass
class Shot:
    shooter: str | None
    shooter_unknown_reason: str | None
    time: str
    time_in_seconds: float
    hit: ShotHit | None


def _extract_shot_events(bursts: list[list[AmmoEvent]]) -> list[AmmoEvent]:
    """One entry per real trigger pull: a decrease of 1-10 from the previous
    reading in this weapon's chronological event sequence. Increases and
    larger decreases are reload transitions, dropped.

    A decrease of N yields N shots, not one. Readings are not always
    consecutive - a controlled 1v1 recording (2026-08-23) with counted
    magazines showed sequences stepping 29,28,27,26,24 and 10,9,8,7,6,4 - and
    each skipped value is a real round that left the magazine. Crediting one
    shot per decrease cost 14 of that entity's 62 known shots. The expanded
    shots share the timestamp of the reading that revealed them, which is the
    best available: they all landed between it and the previous reading. They
    are distinct objects because shots.py's cross-link keys on id().

    Known residual, deliberately not corrected here: the magazine counter
    excludes the chambered round, so one real shot per magazine is never
    observed. Against the same recording that leaves totals ~4% low (125 of
    130, 102 of 108). Adding one per magazine start lands within 1 of truth on
    all five known entities but overshoots on two of them, which is a guess
    about weapon mechanics rather than a measurement.

    `bursts` (already split on 2500ms gaps by proplog.extract_ammo_bursts,
    for hit/kill bracketing purposes) is flattened back into one
    chronological sequence first: burst-splitting has nothing to do with
    reload detection, so it must not affect which consecutive readings get
    compared here - only the ammo VALUE tells you whether a reload
    happened, not the time gap between readings."""
    events = [ev for burst in bursts for ev in burst]
    shots: list[AmmoEvent] = []
    for prev, cur in zip(events, events[1:]):
        fired = prev.mag - cur.mag
        if 1 <= fired <= 10:
            shots.extend(AmmoEvent(ms=cur.ms, mag=cur.mag) for _ in range(fired))
    return shots


def _resolve_cross_links(
    events_by_shooter: dict[str, list[AmmoEvent]], hits_by_shooter: dict[str, list[Hit]],
) -> dict[int, ShotHit]:
    """id(shot event) -> its cross-linked ShotHit, closest-ms-wins (issue #9).
    Each hit is resolved against every candidate shot event by the SAME
    shooter (across all of that shooter's weapon entities, not just one
    burst) within KILL_MS_TOLERANCE; the closest wins and is removed from
    the pool so it can't also be claimed by a different hit. Hits are
    processed in chronological order for determinism - same tie-break spirit
    as proplog.attribute_shooter's own closest-candidate ranking."""
    claims: dict[int, ShotHit] = {}
    claimed: set[int] = set()
    for shooter, hit_list in hits_by_shooter.items():
        candidates = events_by_shooter.get(shooter, [])
        for h in sorted(hit_list, key=lambda h: h.time_in_seconds):
            target_ms = h.time_in_seconds * 1000
            best, best_dist = None, None
            for ev in candidates:
                if ev.ms is None or id(ev) in claimed:
                    continue
                dist = abs(ev.ms - target_ms)
                if dist <= KILL_MS_TOLERANCE and (best is None or dist < best_dist):
                    best, best_dist = ev, dist
            if best is not None:
                claimed.add(id(best))
                claims[id(best)] = ShotHit(victim=h.victim, damage=h.damage, is_kill=h.is_kill)
    return claims


def read_shots(
    stream: bytes, hits: list[Hit], strict: bool, errors: list[dict],
) -> list[Shot]:
    clock = ClockTable(stream)
    kill_anchors = extract_kill_anchors(stream, clock)
    bursts_by_entity = extract_ammo_bursts(stream, clock, strict, errors, "shots")
    weapon_to_shooter = build_weapon_shooter_map(kill_anchors, bursts_by_entity)

    hits_by_shooter: dict[str, list[Hit]] = {}
    for h in hits:
        if h.shooter is not None:
            hits_by_shooter.setdefault(h.shooter, []).append(h)

    events_by_entity = {entity: _extract_shot_events(bursts)
                        for entity, bursts in bursts_by_entity.items()}
    events_by_shooter: dict[str, list[AmmoEvent]] = {}
    for entity, events in events_by_entity.items():
        shooter = weapon_to_shooter.get(entity)
        if shooter is not None:
            events_by_shooter.setdefault(shooter, []).extend(events)
    claims = _resolve_cross_links(events_by_shooter, hits_by_shooter)

    shots: list[Shot] = []
    for entity, events in events_by_entity.items():
        shooter = weapon_to_shooter.get(entity)
        reason = None if shooter is not None else NO_KILL_ANCHOR
        for ev in events:
            shots.append(Shot(
                shooter=shooter, shooter_unknown_reason=reason,
                time=format_time(ev.ms),
                time_in_seconds=(ev.ms / 1000) if ev.ms is not None else 0.0,
                hit=claims.get(id(ev)),
            ))
    return shots
