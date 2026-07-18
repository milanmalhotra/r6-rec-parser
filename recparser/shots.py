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
    reading in this weapon's chronological event sequence (session 7's
    validated filter, applied as-is - not retuned this slice). Increases and
    larger decreases are reload transitions, dropped. The kept event is the
    LATER reading in each pair - its ms is the shot's timestamp.

    `bursts` (already split on 2500ms gaps by proplog.extract_ammo_bursts,
    for hit/kill bracketing purposes) is flattened back into one
    chronological sequence first: burst-splitting has nothing to do with
    reload detection, so it must not affect which consecutive readings get
    compared here - only the ammo VALUE tells you whether a reload
    happened, not the time gap between readings."""
    events = [ev for burst in bursts for ev in burst]
    return [cur for prev, cur in zip(events, events[1:]) if 1 <= prev.mag - cur.mag <= 10]


def _find_cross_linked_hit(
    shooter: str, ms: int | None, hits_by_shooter: dict[str, list[Hit]],
) -> ShotHit | None:
    if ms is None:
        return None
    for h in hits_by_shooter.get(shooter, []):
        if abs(h.time_in_seconds * 1000 - ms) <= KILL_MS_TOLERANCE:
            return ShotHit(victim=h.victim, damage=h.damage, is_kill=h.is_kill)
    return None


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

    shots: list[Shot] = []
    for entity, bursts in bursts_by_entity.items():
        shooter = weapon_to_shooter.get(entity)
        reason = None if shooter is not None else NO_KILL_ANCHOR
        for ev in _extract_shot_events(bursts):
            hit = _find_cross_linked_hit(shooter, ev.ms, hits_by_shooter) if shooter else None
            shots.append(Shot(
                shooter=shooter, shooter_unknown_reason=reason,
                time=format_time(ev.ms),
                time_in_seconds=(ev.ms / 1000) if ev.ms is not None else 0.0,
                hit=hit,
            ))
    return shots
