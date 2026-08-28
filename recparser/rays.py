"""Per-bullet aim rays from the weapon-state channel of the movement section.
Format authority: docs/research/phase-5-findings.md sessions 1 to 4 (novel;
no r6-dissect equivalent). Each weapon entity emits a tagged record whose
item list carries one 44-byte ray sample per tick while a bullet is live;
consecutive identical directions on one handle are one bullet."""
import math
import struct
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field

from .errors import StreamError
from .movement import MovementRecord, TickGroup, walk_movement
from .positions import build_bridge
from .proplog import ClockTable

RAY_TAG = bytes.fromhex("607385fe38010100")
CHANNEL_TAG = bytes.fromhex("607385fe")
# Owner-record family (findings s5, widened s6): the sub-tag's low byte is
# one of these values, with a variable high byte per weapon/gadget slot.
# f014 (the original instance this decoder recognized) is one member.
# Verified against 6 real matches - ranked, custom, controlled 1v1, Border -
# with zero disagreements against f014-resolved handles on the same weapon.
OWNER_SUBTAG_LOW_BYTES = frozenset({0x10, 0x14, 0x18, 0x1c, 0x1f})
ZERO_HANDLE = bytes.fromhex("000000f0")
ITEMS_AT = 122
WEAPON_ID_AT = 106
RAY_KIND = 0x06
RAY_LEN = 44
ITEM_HEAD = 3
ITEM_SIZES = {0x03: 0, 0x04: 4, RAY_KIND: RAY_LEN, 0x0a: 12}
NO_HIT_RANGE_M = 150.0        # no Siege map has a 150 m sightline; caps seen: 150.0, 500.2
MATCH_RADIUS_M = 1.5
HIT_LINK_WINDOW_S = 0.5
BODY_HEIGHT_M = 1.8
HIT_LINK_ANGLE_DEG = 10.0
TIME_ONLY_WINDOW_S = 0.150
TARGET_ANGLE_DEG = 20.0
_BODY_STEPS = 18        # 0.1 m sampling of the body segment
RUNNER_UP_MARGIN_M = 2.0
ORIGIN_ABOVE_ROOT_M = 1.18
HEIGHT_TOLERANCE_M = 1.0
SHOT_LINK_TOLERANCE_S = 0.150
YAW_OFFSET_DEG = 90.0         # atan2 heading to the shipped positions[].yaw frame
UNNAMED_OWNER = "unnamed_owner"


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
    overrun_records: int = 0
    zero_direction_items: int = 0
    unknown_item_kinds: dict = field(default_factory=dict)
    max_range: float | None = None
    max_range_count: int = 0
    weapon_ids: dict = field(default_factory=dict)
    link_records: int = 0
    link_mapped: int = 0
    link_unresolved_records: int = 0
    link_form_lengths: dict = field(default_factory=dict)
    attributed_by_handle: int = 0
    attributed_by_geometry: int = 0
    unattributed: int = 0
    hits_total: int = 0
    hits_linked_geometric: int = 0
    hits_linked_time_only: int = 0
    hits_ambiguous: int = 0
    hits_no_ray: int = 0
    hits_unlinked_traced: int = 0
    links_on_unattributed_rays: int = 0
    linked_victim_not_closest: int = 0
    rays_with_target: int = 0

    def note_range(self, value: float) -> None:
        if self.max_range is None or value > self.max_range:
            self.max_range, self.max_range_count = value, 1
        elif value == self.max_range:
            self.max_range_count += 1

    def to_dict(self) -> dict:
        return {"taggedRecords": self.tagged_records, "rayItems": self.ray_items,
                "bullets": self.bullets, "remainderRecords": self.remainder_records,
                "overrunRecords": self.overrun_records,
                "zeroDirectionItems": self.zero_direction_items,
                "unknownItemKinds": dict(self.unknown_item_kinds),
                "maxRange": self.max_range, "maxRangeCount": self.max_range_count,
                "weaponIds": dict(self.weapon_ids),
                "linkCensus": {"records": self.link_records,
                               "mapped": self.link_mapped,
                               "unresolvedRecords": self.link_unresolved_records,
                               "formLengths": dict(self.link_form_lengths)},
                "attributedByHandle": self.attributed_by_handle,
                "attributedByGeometry": self.attributed_by_geometry,
                "unattributed": self.unattributed,
                "hitLink": {"hitsTotal": self.hits_total,
                            "geometric": self.hits_linked_geometric,
                            "timeOnly": self.hits_linked_time_only,
                            "ambiguous": self.hits_ambiguous,
                            "noRay": self.hits_no_ray,
                            "unlinkedTraced": self.hits_unlinked_traced,
                            "onUnattributedRays": self.links_on_unattributed_rays,
                            "linkedVictimNotClosest": self.linked_victim_not_closest},
                "raysWithTarget": self.rays_with_target}


def _item_size(p: bytes, i: int) -> int | None:
    kind = p[i]
    if kind == 0x02:
        return 2 * p[i + 2]
    return ITEM_SIZES.get(kind)


def parse_ray_items(stream: bytes, record: MovementRecord, frame: int,
                    census: RayCensus, strict: bool,
                    errors: list[dict]) -> list[RayEntry]:
    """Ray entries of one tagged record. Unknown kinds and a remainder after
    the counted items stop the record and are counted, never raised; only an
    item that overruns the payload is a structural error (raised in strict
    mode, an errors entry plus overrun_records in lenient mode)."""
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
            errors.append({"listener": "rays", "offset": record.payload_start + i,
                           "error": str(err)})
            census.overrun_records += 1
            return out
        if p[i] == RAY_KIND:
            ox, oy, oz, _one, dx, dy, dz, _zero, rng = struct.unpack_from(
                "<fffffffff", p, body)
            out.append(RayEntry(handle=record.handle, frame=frame,
                                offset=record.payload_start + body,
                                origin=(ox, oy, oz), direction=(dx, dy, dz),
                                direction_bytes=p[body + 16:body + 28], range=rng))
            census.ray_items += 1
        i = body + size
        got += 1
    if got < count or i != len(p):
        census.remainder_records += 1
    return out


def extract_ray_entries(stream: bytes, groups: list[TickGroup],
                        census: RayCensus, strict: bool,
                        errors: list[dict]) -> list[RayEntry]:
    out: list[RayEntry] = []
    for g in groups:
        for r in g.records:
            if stream[r.payload_start:r.payload_start + 8] == RAY_TAG:
                out.extend(parse_ray_items(stream, r, g.frame, census, strict, errors))
    return out


def _repeated_pawn(p: bytes, own: bytes) -> bytes | None:
    """The pawn is the handle repeated in the payload. Every f014 form names
    the pawn twice (at +12/+50 or +16/+54) while other entities appear once, so
    scan the whole payload for handle-like values (byte i+3 == 0xf0) and take the
    unique one that repeats and is neither the record's own handle nor the null
    handle. Ambiguous or absent means no map from this record."""
    counts: Counter = Counter()
    for i in range(len(p) - 3):
        if p[i + 3] == 0xF0:
            counts[p[i:i + 4]] += 1
    pawns = [h for h, n in counts.items()
             if n >= 2 and h != own and h != ZERO_HANDLE]
    return pawns[0] if len(pawns) == 1 else None


def build_ownership_map(stream: bytes, groups, census: RayCensus) -> dict[bytes, bytes]:
    """ray channel handle -> pawn handle, from the 607385fe owner-family records
    each ray channel owns (findings s5, family widened s6 - f014 is the one
    instance this decoder originally recognized; OWNER_SUBTAG_LOW_BYTES covers
    the rest). The record's own movement handle is the ray-item channel the
    bullets are keyed by, so the map keys by it; the pawn is the handle
    repeated in the payload, which is sub-tag-form independent. Majority vote
    per ray handle guards an off-form record; a record that names no single
    repeated pawn is counted, never guessed."""
    votes: dict[bytes, Counter] = {}
    for g in groups:
        for r in g.records:
            s = r.payload_start
            if (stream[s:s + 4] != CHANNEL_TAG
                    or stream[s + 5] not in OWNER_SUBTAG_LOW_BYTES):
                continue
            p = stream[s:s + r.length]
            census.link_records += 1
            census.link_form_lengths[r.length] = census.link_form_lengths.get(r.length, 0) + 1
            pawn = _repeated_pawn(p, r.handle)
            if pawn is None:
                census.link_unresolved_records += 1
                continue
            votes.setdefault(r.handle, Counter())[pawn] += 1
    out = {ray: c.most_common(1)[0][0] for ray, c in votes.items()}
    census.link_mapped = len(out)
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
        # Zero-direction samples appear between bullets; counted, never grouped.
        if e.direction == (0.0, 0.0, 0.0):
            census.zero_direction_items += 1
            continue
        if last_dir.get(e.handle) == e.direction_bytes:
            last_by_handle[e.handle].samples += 1
            continue
        b = Bullet(handle=e.handle, ms=bridge.ms_at_frame(e.frame), origin=e.origin,
                   direction=e.direction, range=e.range, samples=1)
        out.append(b)
        census.note_range(b.range)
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
    """The cap arrives as a float32 that can sit a hair under 150 and still
    serialize as 150.0, so compare at output precision."""
    return None if round(value, 2) >= NO_HIT_RANGE_M else value


def _position_at(pp, t_s: float) -> tuple | None:
    """Last keyframe at or before t_s in real time, or the first keyframe for
    a bullet earlier than the trace starts. Traces are chronological, so
    countdown t descends; the wanted sample is the last one with t >= t_s."""
    trace = pp.trace
    if not trace:
        return None
    if pp.death is not None and t_s < pp.death["timeSecs"]:
        return None
    neg = [-e[0] for e in trace]
    i = bisect_right(neg, -t_s) - 1
    return trace[max(i, 0)]


def interp_position(trace: list, t_s: float) -> tuple | None:
    """Linear interpolation on a countdown trace (descending t), clamped to
    its ends. A trace is silent while a player stands still, so the clamp
    is the player's real position, not a guess."""
    if not trace:
        return None
    neg = [-e[0] for e in trace]
    i = bisect_right(neg, -t_s)
    if i == 0:
        return trace[0][1:4]
    if i >= len(trace):
        return trace[-1][1:4]
    a, b = trace[i - 1], trace[i]
    span = a[0] - b[0]
    f = (a[0] - t_s) / span if span else 0.0
    return tuple(a[k] + f * (b[k] - a[k]) for k in (1, 2, 3))


def body_angle(origin, direction, root) -> tuple[float, float]:
    """Angle from the aim direction to the nearest point of the player's
    vertical body segment (feet at root), and the distance to that point."""
    best = (360.0, 0.0)
    for k in range(_BODY_STEPS + 1):
        p = (root[0], root[1], root[2] + BODY_HEIGHT_M * k / _BODY_STEPS)
        v = (p[0] - origin[0], p[1] - origin[1], p[2] - origin[2])
        n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
        if n == 0.0:
            return 0.0, 0.0
        cos = (v[0] * direction[0] + v[1] * direction[1] + v[2] * direction[2]) / n
        ang = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
        if ang < best[0]:
            best = (ang, n)
    return best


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


@dataclass
class ShotRay:
    time_in_seconds: float
    shooter: str | None
    shooter_unknown_reason: str | None
    attribution: str
    origin: tuple
    direction: tuple
    yaw_deg: float
    pitch_deg: float
    range_m: float | None
    shot_index: int | None
    hit_index: int | None = None
    hit_link: str | None = None
    target: dict | None = None


def link_shots(rays: list[ShotRay], shots) -> None:
    """Nearest same-shooter shots[] entry within tolerance, each claimed once.
    Time alone would cross-link players in a ten-player firefight."""
    by_shooter: dict[str, list[tuple[float, int]]] = {}
    for i, s in enumerate(shots):
        if s.shooter:
            by_shooter.setdefault(s.shooter, []).append((s.time_in_seconds, i))
    claimed: set[int] = set()
    for r in rays:
        if r.shooter is None:
            continue
        best = None
        for t, i in by_shooter.get(r.shooter, ()):
            if i in claimed:
                continue
            d = abs(t - r.time_in_seconds)
            if d <= SHOT_LINK_TOLERANCE_S and (best is None or d < best[0]):
                best = (d, i)
        if best is not None:
            claimed.add(best[1])
            r.shot_index = best[1]


def link_hits(rays: list[ShotRay], hits, positions, census: RayCensus) -> None:
    """Each hit claims the unclaimed ray inside HIT_LINK_WINDOW_S whose aim
    points closest to the victim's body; no names are consulted, because
    both hits[].shooter and the ray's pawn name are known to be wrong at
    times. An untraced victim gets a time-only link only when one ray is
    in the window; two rays would be a coin flip. An unattributed pawn's
    trace has an empty username, so it is excluded as a candidate."""
    traces = {pp.username: pp.trace for pp in positions if pp.trace and pp.username}
    claimed: set[int] = set()
    for hit_i, h in enumerate(hits):
        census.hits_total += 1
        t = h.time_in_seconds
        trace = traces.get(h.victim)
        if trace is None:
            near = [i for i, r in enumerate(rays)
                    if i not in claimed and abs(r.time_in_seconds - t) <= TIME_ONLY_WINDOW_S]
            if len(near) == 1:
                _claim(rays[near[0]], hit_i, "time-only", claimed, near[0], census)
                census.hits_linked_time_only += 1
            elif near:
                census.hits_ambiguous += 1
            else:
                census.hits_no_ray += 1
            continue
        best = None
        for i, r in enumerate(rays):
            if i in claimed:
                continue
            dt = abs(r.time_in_seconds - t)
            if dt > HIT_LINK_WINDOW_S:
                continue
            root = interp_position(trace, r.time_in_seconds)
            angle, _ = body_angle(r.origin, r.direction, root)
            key = (angle, dt)
            if best is None or key < best[0]:
                best = (key, i)
        if best is None:
            census.hits_no_ray += 1
        elif best[0][0] <= HIT_LINK_ANGLE_DEG:
            _claim(rays[best[1]], hit_i, "geometric", claimed, best[1], census)
            census.hits_linked_geometric += 1
        else:
            census.hits_unlinked_traced += 1


def _claim(ray: ShotRay, hit_i: int, kind: str, claimed: set[int], ray_i: int,
           census: RayCensus) -> None:
    ray.hit_index = hit_i
    ray.hit_link = kind
    claimed.add(ray_i)
    if ray.shooter is None:
        census.links_on_unattributed_rays += 1


def _closest_candidate(ray: ShotRay, traced, t: float,
                       extra_excluded: set) -> tuple | None:
    """Living named trace whose body the aim points closest to, within
    TARGET_ANGLE_DEG. The shooter is excluded by name when the ray has one,
    and by the single nearest trace within MATCH_RADIUS_M in either case: a
    moving shooter's interpolated root can sit well outside that radius."""
    nearest = None
    for pp in traced:
        root = interp_position(pp.trace, t)
        d = math.hypot(root[0] - ray.origin[0], root[1] - ray.origin[1])
        if nearest is None or d < nearest[0]:
            nearest = (d, pp.username)
    excluded = set(extra_excluded)
    if nearest is not None and nearest[0] < MATCH_RADIUS_M:
        excluded.add(nearest[1])
    if ray.shooter is not None:
        excluded.add(ray.shooter)
    best = None
    for pp in traced:
        if pp.username in excluded:
            continue
        if pp.death is not None and t < pp.death["timeSecs"]:
            continue
        root = interp_position(pp.trace, t)
        angle, dist = body_angle(ray.origin, ray.direction, root)
        if angle <= TARGET_ANGLE_DEG and (best is None or angle < best[0]):
            best = (angle, dist, pp.username)
    return best


def find_targets(rays: list[ShotRay], hits, positions, census: RayCensus) -> None:
    """The living player each bullet's aim points closest to, within
    TARGET_ANGLE_DEG. A ray already claimed by link_hits targets that hit's
    victim directly, skipping both the death check and self-exclusion: the
    hit record outranks trace interpolation. That makes the target of a linked
    ray true by construction, so the census counts separately how often some
    other candidate was at a smaller angle than the victim. An unattributed
    pawn's trace has an empty username, so it is excluded as a candidate."""
    traces = {pp.username: pp.trace for pp in positions if pp.trace and pp.username}
    traced = [pp for pp in positions if pp.trace and pp.username]
    for r in rays:
        t = r.time_in_seconds
        if r.hit_link == "geometric":
            victim = hits[r.hit_index].victim
            trace = traces.get(victim)
            if trace is None:
                continue
            root = interp_position(trace, t)
            angle, dist = body_angle(r.origin, r.direction, root)
            r.target = {"player": victim, "missDeg": round(angle, 1),
                        "distanceM": round(dist, 2)}
            census.rays_with_target += 1
            rival = _closest_candidate(r, traced, t, {victim})
            if rival is not None and rival[0] < angle:
                census.linked_victim_not_closest += 1
            continue
        best = _closest_candidate(r, traced, t, set())
        if best is not None:
            r.target = {"player": best[2], "missDeg": round(best[0], 1),
                        "distanceM": round(best[1], 2)}
            census.rays_with_target += 1


def read_rays(stream: bytes, positions, shots, hits, strict: bool,
              errors: list[dict]) -> tuple[list[ShotRay], RayCensus]:
    """Decode shotRays for one round. Same hard failures as read_positions
    (no clock, no bridge table). Walks the movement section again; the walk
    takes about 0.2 s on the 47 MB ranked stream."""
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, strict, errors)
    census = RayCensus()
    entries = extract_ray_entries(stream, groups, census, strict, errors)
    bullets = group_bullets(entries, bridge, census)
    ownership = build_ownership_map(stream, groups, census)
    pawn_to_user = {pp.pawn: pp.username for pp in positions if pp.pawn}
    rays: list[ShotRay] = []
    for b in bullets:
        shooter = reason = None
        attribution = "geometric"
        pawn = ownership.get(b.handle)
        linked = pawn_to_user.get(pawn) if pawn is not None else None
        if linked:
            shooter = linked
            attribution = "handle"
            census.attributed_by_handle += 1
        else:
            shooter, reason = attribute_bullet(b, positions)
            if shooter is not None:
                census.attributed_by_geometry += 1
            else:
                census.unattributed += 1
                if pawn is not None:
                    reason = UNNAMED_OWNER
        yaw, pitch = yaw_pitch(b.direction)
        rng = range_or_none(b.range)
        rays.append(ShotRay(
            time_in_seconds=round(b.ms / 1000.0, 3), shooter=shooter,
            shooter_unknown_reason=reason, attribution=attribution,
            origin=tuple(round(v, 2) for v in b.origin),
            direction=tuple(round(v, 4) for v in b.direction),
            yaw_deg=round(yaw, 1), pitch_deg=round(pitch, 2),
            range_m=None if rng is None else round(rng, 2), shot_index=None))
    rays.sort(key=lambda r: -r.time_in_seconds)
    link_shots(rays, shots)
    link_hits(rays, hits, positions, census)
    find_targets(rays, hits, positions, census)
    return rays, census
