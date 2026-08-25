"""Per-bullet aim rays from the weapon-state channel of the movement section.
Format authority: docs/research/phase-5-findings.md sessions 1 to 4 (novel;
no r6-dissect equivalent). Each weapon entity emits a tagged record whose
item list carries one 44-byte ray sample per tick while a bullet is live;
consecutive identical directions on one handle are one bullet."""
import math
import struct
from bisect import bisect_right
from dataclasses import dataclass, field

from .errors import StreamError
from .movement import MovementRecord, TickGroup

RAY_TAG = bytes.fromhex("607385fe38010100")
ITEMS_AT = 122
WEAPON_ID_AT = 106
RAY_KIND = 0x06
RAY_LEN = 44
ITEM_HEAD = 3
ITEM_SIZES = {0x03: 0, 0x04: 4, RAY_KIND: RAY_LEN, 0x0a: 12}
NO_HIT_RANGE_M = 150.0        # no Siege map has a 150 m sightline; caps seen: 150.0, 500.2
MATCH_RADIUS_M = 1.5
RUNNER_UP_MARGIN_M = 2.0
ORIGIN_ABOVE_ROOT_M = 1.18
HEIGHT_TOLERANCE_M = 1.0
SHOT_LINK_TOLERANCE_S = 0.150
YAW_OFFSET_DEG = 90.0         # atan2 heading to the shipped positions[].yaw frame


@dataclass
class RayEntry:
    handle: bytes
    frame: int
    offset: int
    origin: tuple
    direction: tuple
    direction_bytes: bytes
    range: float


@dataclass
class RayCensus:
    tagged_records: int = 0
    ray_items: int = 0
    bullets: int = 0
    remainder_records: int = 0
    unknown_item_kinds: dict = field(default_factory=dict)
    max_range: float | None = None
    max_range_count: int = 0
    weapon_ids: dict = field(default_factory=dict)

    def note_range(self, value: float) -> None:
        if self.max_range is None or value > self.max_range:
            self.max_range, self.max_range_count = value, 1
        elif value == self.max_range:
            self.max_range_count += 1

    def to_dict(self) -> dict:
        return {"taggedRecords": self.tagged_records, "rayItems": self.ray_items,
                "bullets": self.bullets, "remainderRecords": self.remainder_records,
                "unknownItemKinds": dict(self.unknown_item_kinds),
                "maxRange": self.max_range, "maxRangeCount": self.max_range_count,
                "weaponIds": dict(self.weapon_ids)}


def _item_size(p: bytes, i: int) -> int | None:
    kind = p[i]
    if kind == 0x02:
        return 2 * p[i + 2]
    return ITEM_SIZES.get(kind)


def parse_ray_items(stream: bytes, record: MovementRecord, frame: int,
                    census: RayCensus, strict: bool) -> list[RayEntry]:
    """Ray entries of one tagged record. Unknown kinds and a remainder after
    the counted items stop the record and are counted, never raised; only an
    item that overruns the payload is a structural error."""
    p = stream[record.payload_start:record.payload_start + record.length]
    census.tagged_records += 1
    out: list[RayEntry] = []
    if len(p) <= ITEMS_AT:
        census.remainder_records += 1
        return out
    census.weapon_ids.setdefault(record.handle.hex(),
                                 p[WEAPON_ID_AT:WEAPON_ID_AT + 4].hex())
    count = p[ITEMS_AT]
    i = ITEMS_AT + 1
    got = 0
    while got < count and i + ITEM_HEAD <= len(p):
        size = _item_size(p, i)
        if size is None:
            key = f"0x{p[i]:02x}"
            census.unknown_item_kinds[key] = census.unknown_item_kinds.get(key, 0) + 1
            return out
        body = i + ITEM_HEAD
        if body + size > len(p):
            err = StreamError(f"ray item kind 0x{p[i]:02x} overruns its record",
                              offset=record.payload_start + i)
            if strict:
                raise err
            census.remainder_records += 1
            return out
        if p[i] == RAY_KIND:
            ox, oy, oz, _one, dx, dy, dz, _zero, rng = struct.unpack_from(
                "<fffffffff", p, body)
            out.append(RayEntry(handle=record.handle, frame=frame,
                                offset=record.payload_start + body,
                                origin=(ox, oy, oz), direction=(dx, dy, dz),
                                direction_bytes=p[body + 16:body + 28], range=rng))
            census.ray_items += 1
            census.note_range(rng)
        i = body + size
        got += 1
    if got < count or i != len(p):
        census.remainder_records += 1
    return out


def extract_ray_entries(stream: bytes, groups: list[TickGroup],
                        census: RayCensus, strict: bool) -> list[RayEntry]:
    out: list[RayEntry] = []
    for g in groups:
        for r in g.records:
            if stream[r.payload_start:r.payload_start + 8] == RAY_TAG:
                out.extend(parse_ray_items(stream, r, g.frame, census, strict))
    return out


@dataclass
class Bullet:
    handle: bytes
    ms: float
    origin: tuple
    direction: tuple
    range: float
    samples: int


def group_bullets(entries: list[RayEntry], bridge, census: RayCensus) -> list[Bullet]:
    """Consecutive identical direction bytes on one handle are samples of one
    bullet (findings s4: exact against 14, 51 and 94 written-down rounds)."""
    out: list[Bullet] = []
    last_by_handle: dict[bytes, Bullet] = {}
    last_dir: dict[bytes, bytes] = {}
    for e in entries:
        if last_dir.get(e.handle) == e.direction_bytes:
            last_by_handle[e.handle].samples += 1
            continue
        b = Bullet(handle=e.handle, ms=bridge.ms_at_frame(e.frame), origin=e.origin,
                   direction=e.direction, range=e.range, samples=1)
        out.append(b)
        last_by_handle[e.handle] = b
        last_dir[e.handle] = e.direction_bytes
    census.bullets = len(out)
    return out


def yaw_pitch(direction: tuple) -> tuple[float, float]:
    """Yaw in the shipped positions[].yaw frame, normalized to (-180, 180];
    pitch in degrees, positive up."""
    dx, dy, dz = direction
    yaw = math.degrees(math.atan2(dy, dx)) - YAW_OFFSET_DEG
    yaw = (yaw + 180.0) % 360.0 - 180.0
    if yaw == -180.0:
        yaw = 180.0
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, dz))))
    return yaw, pitch


def range_or_none(value: float) -> float | None:
    return None if value >= NO_HIT_RANGE_M else value


def _position_at(pp, t_s: float) -> tuple | None:
    """Last keyframe at or before t_s in real time. Traces are chronological,
    so countdown t descends; the wanted sample is the last one with t >= t_s."""
    trace = pp.trace
    if not trace:
        return None
    if pp.death is not None and t_s < pp.death["timeSecs"]:
        return None
    neg = [-e[0] for e in trace]
    i = bisect_right(neg, -t_s) - 1
    if i < 0:
        return None
    return trace[i]


def attribute_bullet(bullet: Bullet, positions) -> tuple[str | None, str | None]:
    """Shooter whose trace root sits under the firing origin, or None with a
    reason: no_trace_match (nobody within MATCH_RADIUS_M at the right height)
    or ambiguous_origin (runner-up inside RUNNER_UP_MARGIN_M)."""
    t_s = bullet.ms / 1000.0
    ox, oy, oz = bullet.origin
    ranked: list[tuple[float, str]] = []
    for pp in positions:
        sample = _position_at(pp, t_s)
        if sample is None:
            continue
        _, x, y, z = sample
        horizontal = math.hypot(ox - x, oy - y)
        if abs((oz - z) - ORIGIN_ABOVE_ROOT_M) > HEIGHT_TOLERANCE_M:
            continue
        ranked.append((horizontal, pp.username))
    ranked.sort()
    if not ranked or ranked[0][0] > MATCH_RADIUS_M:
        return None, "no_trace_match"
    if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < RUNNER_UP_MARGIN_M:
        return None, "ambiguous_origin"
    return ranked[0][1], None
