"""Unit tests for recparser/rays.py on synthetic bytes."""
import math
import struct

import pytest

from _stream_builders import _clock_record, _frame, _rec, _tail
from recparser.errors import StreamError
from recparser.hits import Hit
from recparser.movement import MovementRecord, walk_movement
from recparser.positions import PlayerPositions, TimeBridge
from recparser.rays import (
    BODY_HEIGHT_M, ITEMS_AT, NO_HIT_RANGE_M, RAY_TAG, Bullet, RayCensus,
    RayEntry, ShotRay, attribute_bullet, body_angle, extract_ray_entries,
    find_targets, group_bullets, interp_position, link_hits, link_shots,
    parse_ray_items, range_or_none, read_rays, yaw_pitch,
)
from recparser.serialize import _ray_to_dict
from recparser.shots import Shot

WEAPON = b"\xd3\x9b\x68\x09"
H1 = b"\x59\xe5\x02\xf0"
H2 = b"\x6b\x58\x02\xf0"


def _ray_item(origin=(1.0, 2.0, 3.0), direction=(0.0, 1.0, 0.0), rng=12.5, tail=1):
    return (b"\x06\x00\x00" + struct.pack("<fff", *origin) + struct.pack("<f", 1.0)
            + struct.pack("<fff", *direction) + struct.pack("<f", 0.0)
            + struct.pack("<ffI", rng, rng - 0.65, tail))


EMPTY = b"\x03\x10\x00"
TAIL_ITEM = b"\x04\x00\x01" + struct.pack("<f", 1.0)


def _ray_payload(items: list[bytes], weapon=WEAPON, count=None):
    n = len(items) if count is None else count
    header = RAY_TAG + b"\x00" * (ITEMS_AT - 8 - 16) + weapon + b"\x00" * 12
    assert len(header) == ITEMS_AT
    return header + bytes([n]) + b"".join(items)


def _record(payload: bytes, offset=0, handle=H1) -> MovementRecord:
    return MovementRecord(handle=handle, offset=offset, length=len(payload),
                          payload_start=offset + 12)


def _stream_for(payload: bytes, handle=H1) -> tuple[bytes, MovementRecord]:
    stream = _rec(handle, payload)
    return stream, _record(payload, 0, handle)


def test_idle_record_yields_no_entries_and_counts():
    stream, rec = _stream_for(_ray_payload([EMPTY] * 5 + [TAIL_ITEM]))
    census = RayCensus()
    assert parse_ray_items(stream, rec, 500, census, strict=True, errors=[]) == []
    assert census.tagged_records == 1
    assert census.ray_items == 0
    assert census.remainder_records == 0
    assert census.weapon_ids == {H1.hex(): WEAPON.hex()}


def test_ray_item_decodes_fields_and_offset():
    payload = _ray_payload([_ray_item((1.5, -2.5, 3.25), (0.0, 0.0, 1.0), 20.0, 1),
                            EMPTY, TAIL_ITEM])
    stream, rec = _stream_for(payload)
    census = RayCensus()
    [e] = parse_ray_items(stream, rec, 700, census, strict=True, errors=[])
    assert e.handle == H1 and e.frame == 700
    assert e.origin == (1.5, -2.5, 3.25)
    assert e.direction == (0.0, 0.0, 1.0)
    assert e.direction_bytes == struct.pack("<fff", 0.0, 0.0, 1.0)
    assert e.range == 20.0
    # the 44-byte payload starts 3 bytes after the item head, which follows the count byte
    assert e.offset == rec.payload_start + ITEMS_AT + 1 + 3
    assert census.ray_items == 1


def test_kind_02_is_sized_by_its_third_byte():
    quad = b"\x02\x04\x10" + b"\xaa" * 32
    payload = _ray_payload([quad, b"\x02\x04\x00", _ray_item(), TAIL_ITEM])
    stream, rec = _stream_for(payload)
    census = RayCensus()
    assert len(parse_ray_items(stream, rec, 1, census, strict=True, errors=[])) == 1
    assert census.remainder_records == 0


def test_kind_0a_is_twelve_bytes():
    item = b"\x0a\x05\x00" + b"\x00" * 4 + struct.pack("<ff", -82.2, 0.047)
    payload = _ray_payload([item, _ray_item(), TAIL_ITEM])
    stream, rec = _stream_for(payload)
    assert len(parse_ray_items(stream, rec, 1, RayCensus(), strict=True, errors=[])) == 1


def test_remainder_after_counted_items_is_census_not_error():
    item = b"\x0a\x05\x00" + b"\x00" * 4 + struct.pack("<ff", -82.2, 0.047)
    payload = _ray_payload([item], count=1) + struct.pack("<f", 1.0) + b"\x00" * 4
    stream, rec = _stream_for(payload)
    census = RayCensus()
    assert parse_ray_items(stream, rec, 1, census, strict=True, errors=[]) == []
    assert census.remainder_records == 1


def test_unknown_kind_stops_record_keeps_earlier_rays_and_is_census():
    payload = _ray_payload([_ray_item(), b"\x77\x00\x00", _ray_item()])
    stream, rec = _stream_for(payload)
    census = RayCensus()
    entries = parse_ray_items(stream, rec, 1, census, strict=True, errors=[])
    assert len(entries) == 1
    assert census.unknown_item_kinds == {"0x77": 1}
    assert census.remainder_records == 0


def test_item_overrunning_payload_raises_in_strict_with_offset():
    # count says 2 items: one empty slot, then a ray head with only 10 bytes behind it
    truncated_ray = b"\x06\x00\x00" + b"\x00" * 10
    payload = _ray_payload([EMPTY, truncated_ray], count=2)
    stream, rec = _stream_for(payload)
    with pytest.raises(StreamError) as ei:
        parse_ray_items(stream, rec, 1, RayCensus(), strict=True, errors=[])
    overrun_at = rec.payload_start + ITEMS_AT + 1 + len(EMPTY)
    assert ei.value.offset == overrun_at
    census = RayCensus()
    errors: list[dict] = []
    assert parse_ray_items(stream, rec, 1, census, strict=False, errors=errors) == []
    [err] = errors
    assert err["listener"] == "rays" and err["offset"] == overrun_at
    assert "overruns" in err["error"]
    assert census.overrun_records == 1
    assert census.remainder_records == 0
    assert census.to_dict()["overrunRecords"] == 1


def test_short_payload_is_a_remainder_record_not_an_error():
    stream, rec = _stream_for(RAY_TAG + b"\x00" * 20)
    census = RayCensus()
    assert parse_ray_items(stream, rec, 1, census, strict=True, errors=[]) == []
    assert census.tagged_records == 1
    assert census.remainder_records == 1
    assert census.weapon_ids == {}


def test_extract_ray_entries_selects_only_tagged_records_in_order():
    other = b"\x60\x73\x85\xfe\xb8\x08\x00\x06" + b"\x00" * 120
    p1 = _ray_payload([_ray_item(direction=(1.0, 0.0, 0.0)), TAIL_ITEM])
    p2 = _ray_payload([_ray_item(direction=(0.0, 1.0, 0.0)), TAIL_ITEM])
    movement = (_rec(H1, p1) + _rec(b"\x01\x02\x03\xf0", other) + _tail(100)
                + _rec(H2, p2) + _tail(105))
    stream = movement + _frame(99, _clock_record(180010)) + _frame(110, _clock_record(179000))
    groups = walk_movement(stream, 0, len(movement), True, [])
    assert [g.frame for g in groups] == [100, 105]
    census = RayCensus()
    entries = extract_ray_entries(stream, groups, census, strict=True, errors=[])
    assert [(e.handle, e.frame) for e in entries] == [(H1, 100), (H2, 105)]
    assert census.tagged_records == 2


def _entry(handle, frame, offset, direction, origin=(0.0, 0.0, 0.0), rng=10.0):
    return RayEntry(handle=handle, frame=frame, offset=offset, origin=origin,
                    direction=direction, direction_bytes=struct.pack("<fff", *direction),
                    range=rng)


BRIDGE = TimeBridge([(100, 180000), (200, 170000)])


def test_identical_direction_on_one_handle_is_one_bullet_across_ticks():
    d = (0.0, 1.0, 0.0)
    entries = [_entry(H1, 100, 10, d, origin=(1.0, 1.0, 1.0)),
               _entry(H1, 100, 60, d, origin=(1.01, 1.0, 1.0)),
               _entry(H1, 105, 300, d, origin=(1.02, 1.0, 1.0))]
    census = RayCensus()
    [b] = group_bullets(entries, BRIDGE, census)
    assert b.samples == 3
    assert b.origin == (1.0, 1.0, 1.0)      # first sample
    assert b.ms == pytest.approx(180000.0)  # first sample's frame
    assert census.bullets == 1


def test_direction_change_starts_a_new_bullet():
    entries = [_entry(H1, 100, 10, (0.0, 1.0, 0.0)),
               _entry(H1, 100, 60, (0.0, 0.99, 0.01)),
               _entry(H1, 105, 300, (0.0, 0.99, 0.01))]
    bullets = group_bullets(entries, BRIDGE, RayCensus())
    assert [b.samples for b in bullets] == [1, 2]


def test_handles_group_independently_even_when_interleaved():
    d = (0.0, 1.0, 0.0)
    entries = [_entry(H1, 100, 10, d), _entry(H2, 100, 60, d),
               _entry(H1, 105, 300, d), _entry(H2, 105, 350, d)]
    bullets = group_bullets(entries, BRIDGE, RayCensus())
    assert sorted((b.handle, b.samples) for b in bullets) == [(H1, 2), (H2, 2)]


def test_same_direction_again_after_another_direction_is_a_new_bullet():
    a, b = (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)
    entries = [_entry(H1, 100, 10, a), _entry(H1, 101, 60, b), _entry(H1, 102, 300, a)]
    assert len(group_bullets(entries, BRIDGE, RayCensus())) == 3


def test_yaw_matches_positions_convention_and_pitch_is_positive_up():
    # heading atan2(1, 0) = 90 deg; shipped yaw is heading minus 90
    yaw, pitch = yaw_pitch((0.0, 1.0, 0.0))
    assert yaw == pytest.approx(0.0) and pitch == pytest.approx(0.0)
    yaw, pitch = yaw_pitch((1.0, 0.0, 0.0))
    assert yaw == pytest.approx(-90.0)
    yaw, _ = yaw_pitch((-1.0, 0.0, 0.0))
    assert yaw == pytest.approx(90.0)
    yaw, _ = yaw_pitch((0.0, -1.0, 0.0))
    assert yaw == pytest.approx(180.0)          # normalized to (-180, 180]
    _, pitch = yaw_pitch((0.0, 0.0, 1.0))
    assert pitch == pytest.approx(90.0)
    s = math.sin(math.radians(-75.0)); c = math.cos(math.radians(-75.0))
    _, pitch = yaw_pitch((0.0, c, s))
    assert pitch == pytest.approx(-75.0)


def test_range_sentinel_becomes_none():
    assert range_or_none(12.34) == 12.34
    assert range_or_none(NO_HIT_RANGE_M) is None
    assert range_or_none(500.2000732421875) is None
    assert range_or_none(149.99) == 149.99


def _pp(name, trace, death=None):
    return PlayerPositions(username=name, attribution="binding", trace=trace,
                           yaw=[], death=death)


def _bullet(ms, origin):
    return Bullet(handle=H1, ms=ms, origin=origin, direction=(0.0, 1.0, 0.0),
                  range=10.0, samples=5)


def test_nearest_trace_within_radius_and_margin_is_the_shooter():
    a = _pp("A", [(100.0, 0.0, 0.0, 0.0), (90.0, 0.5, 0.0, 0.0)])
    b = _pp("B", [(100.0, 10.0, 0.0, 0.0)])
    # bullet at 95 s uses A's sample at 100 s (the last keyframe at or before)
    assert attribute_bullet(_bullet(95000.0, (0.3, 0.2, 1.2)), [a, b]) == ("A", None)


def test_no_trace_within_radius():
    a = _pp("A", [(100.0, 0.0, 0.0, 0.0)])
    assert attribute_bullet(_bullet(95000.0, (3.0, 0.0, 1.2)), [a]) == (None, "no_trace_match")


def test_runner_up_inside_margin_is_ambiguous():
    a = _pp("A", [(100.0, 0.0, 0.0, 0.0)])
    b = _pp("B", [(100.0, 1.0, 0.0, 0.0)])
    assert attribute_bullet(_bullet(95000.0, (0.4, 0.0, 1.2)), [a, b]) == (None, "ambiguous_origin")


def test_height_outside_tolerance_is_not_a_match():
    a = _pp("A", [(100.0, 0.0, 0.0, 0.0)])
    assert attribute_bullet(_bullet(95000.0, (0.0, 0.0, 4.0)), [a]) == (None, "no_trace_match")


def test_bullet_before_first_keyframe_uses_the_first_keyframe():
    a = _pp("A", [(90.0, 0.0, 0.0, 0.0)])
    assert attribute_bullet(_bullet(95000.0, (0.0, 0.0, 1.2)), [a]) == ("A", None)
    assert attribute_bullet(_bullet(95000.0, (3.0, 0.0, 1.2)), [a]) == (None, "no_trace_match")


def test_dead_player_is_not_a_candidate_after_death():
    a = _pp("A", [(100.0, 0.0, 0.0, 0.0)], death={"timeSecs": 97.0, "x": 0.0, "y": 0.0, "z": 0.0})
    assert attribute_bullet(_bullet(95000.0, (0.0, 0.0, 1.2)), [a]) == (None, "no_trace_match")
    assert attribute_bullet(_bullet(98000.0, (0.0, 0.0, 1.2)), [a]) == ("A", None)


def _ray(t, shooter):
    return ShotRay(time_in_seconds=t, shooter=shooter, shooter_unknown_reason=None,
                   attribution="geometric", origin=(0.0, 0.0, 0.0), direction=(0.0, 1.0, 0.0),
                   yaw_deg=0.0, pitch_deg=0.0, range_m=None, shot_index=None)


def _shot(t, shooter):
    return Shot(shooter=shooter, shooter_unknown_reason=None, time="", time_in_seconds=t, hit=None)


def test_link_nearest_same_shooter_within_tolerance_once():
    rays = [_ray(100.000, "A"), _ray(99.950, "A"), _ray(99.900, "B"), _ray(50.0, "A")]
    shots = [_shot(100.020, "A"), _shot(99.940, "A"), _shot(99.900, "A"), _shot(99.90, "B")]
    link_shots(rays, shots)
    assert [r.shot_index for r in rays] == [0, 1, 3, None]


def test_link_null_shooter_never_links():
    rays = [_ray(100.0, None)]
    link_shots(rays, [_shot(100.0, "A")])
    assert rays[0].shot_index is None


def test_read_rays_end_to_end_on_synthetic_stream():
    direction = (0.0, 1.0, 0.0)
    p = _ray_payload([_ray_item(origin=(1.0, 2.0, 1.2), direction=direction, rng=500.2),
                      EMPTY, TAIL_ITEM])
    movement = _rec(H1, p) + _tail(100) + _rec(H1, p) + _tail(105)
    stream = movement + _frame(99, _clock_record(180010)) + _frame(110, _clock_record(179000))
    positions = [_pp("A", [(181.0, 1.0, 2.0, 0.0)])]
    shots = [_shot(179.93, "A")]
    errors: list[dict] = []
    rays, census = read_rays(stream, positions, shots, [], strict=True, errors=errors)
    assert errors == []
    [r] = rays
    assert r.time_in_seconds == pytest.approx(179.918, abs=0.002)   # frame 100 on the bridge
    assert r.shooter == "A" and r.shooter_unknown_reason is None
    assert r.attribution == "geometric"
    assert r.range_m is None
    assert r.yaw_deg == pytest.approx(0.0) and r.pitch_deg == pytest.approx(0.0)
    assert r.shot_index == 0
    assert census.bullets == 1 and census.ray_items == 2 and census.tagged_records == 2


def test_read_rays_tolerates_empty_positions_and_shots():
    p = _ray_payload([_ray_item(origin=(1.0, 2.0, 1.2)), TAIL_ITEM])
    movement = _rec(H1, p) + _tail(100)
    stream = movement + _frame(99, _clock_record(180010)) + _frame(110, _clock_record(179000))
    rays, _ = read_rays(stream, [], [], [], strict=True, errors=[])
    [r] = rays
    assert (r.shooter, r.shooter_unknown_reason, r.shot_index) == (None, "no_trace_match", None)


def test_ray_to_dict_has_exactly_the_contract_fields():
    r = _ray(100.0, "A")
    r.range_m = 12.34
    r.shot_index = 3
    r.hit_index = 7
    r.hit_link = "geometric"
    r.target = {"player": "V", "missDeg": 1.2, "distanceM": 9.87}
    d = _ray_to_dict(r)
    assert d == {"timeSecs": 100.0, "shooter": "A", "shooterUnknownReason": None,
                 "attribution": "geometric", "origin": [0.0, 0.0, 0.0],
                 "direction": [0.0, 1.0, 0.0], "yawDeg": 0.0, "pitchDeg": 0.0,
                 "rangeM": 12.34, "shotIndex": 3, "hitIndex": 7,
                 "hitLink": "geometric",
                 "target": {"player": "V", "missDeg": 1.2, "distanceM": 9.87}}


def test_range_within_output_precision_of_the_cap_is_none():
    # The cap arrives as a float32 and can serialize as 150.0 while still
    # comparing below it.
    assert range_or_none(149.99996948242188) is None
    assert range_or_none(149.99) == 149.99


def test_max_range_counts_bullets_not_samples():
    a, b = (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)
    entries = [_entry(H1, 100, 10, a, rng=40.0), _entry(H1, 100, 60, a, rng=40.0),
               _entry(H1, 101, 110, a, rng=40.0),
               _entry(H1, 102, 200, b, rng=40.0), _entry(H1, 102, 250, b, rng=40.0),
               _entry(H2, 102, 300, a, rng=12.0)]
    census = RayCensus()
    bullets = group_bullets(entries, BRIDGE, census)
    assert [x.samples for x in bullets] == [3, 2, 1]
    assert census.max_range == 40.0
    assert census.max_range_count == 2


def test_zero_direction_sample_is_dropped_and_counted():
    d = (0.0, 1.0, 0.0)
    entries = [_entry(H1, 100, 10, d),
               _entry(H1, 101, 60, (0.0, 0.0, 0.0), rng=0.0),
               _entry(H1, 102, 300, d)]
    census = RayCensus()
    [b] = group_bullets(entries, BRIDGE, census)
    assert b.samples == 2
    assert census.zero_direction_items == 1
    assert census.to_dict()["zeroDirectionItems"] == 1


from recparser.rays import CHANNEL_TAG, build_ownership_map

RAYH = b"\x58\x08\x00\xf0"
PAWNH = b"\x4c\x0a\x00\xf0"
RAYH2 = b"\xb3\x09\x00\xf0"
PAWNH2 = b"\x0d\x0a\x00\xf0"


def _owner_payload(pawn=PAWNH, ray=RAYH, length=175, subtag=b"\xf0\x14"):
    # f014-family payload owned by the ray-item channel; the pawn handle is
    # repeated at +12 and +50 so it is the unique non-self repeated handle. The
    # map key is the handle passed to _rec, not anything in the payload.
    p = bytearray(b"\x00" * max(length, 54))
    p[0:4] = CHANNEL_TAG
    p[4:6] = subtag
    p[6:8] = b"\x01\x01"
    p[12:16] = pawn
    p[50:54] = pawn
    return bytes(p)


def _owner_groups(payloads, handles=None):
    handles = handles or [RAYH] * len(payloads)
    stream = b"".join(_rec(h, p) for h, p in zip(handles, payloads)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), True, [])
    return stream, groups


def test_ownership_map_reads_pawn_as_repeated_handle_keyed_by_record_handle():
    stream, groups = _owner_groups([_owner_payload(PAWNH)])
    census = RayCensus()
    assert build_ownership_map(stream, groups, census) == {RAYH: PAWNH}
    assert census.link_records == 1
    assert census.link_mapped == 1
    assert census.link_form_lengths == {175: 1}


def test_ownership_map_majority_vote_drops_an_off_form_outlier():
    # two records for RAYH resolve PAWNH, one resolves PAWNH2; majority wins
    payloads = [_owner_payload(PAWNH), _owner_payload(PAWNH),
                _owner_payload(PAWNH2)]
    stream, groups = _owner_groups(payloads)
    assert build_ownership_map(stream, groups, RayCensus()) == {RAYH: PAWNH}


def test_ownership_map_separates_two_ray_channels():
    payloads = [_owner_payload(PAWNH), _owner_payload(PAWNH2)]
    stream, groups = _owner_groups(payloads, handles=[RAYH, RAYH2])
    m = build_ownership_map(stream, groups, RayCensus())
    assert m == {RAYH: PAWNH, RAYH2: PAWNH2}


def test_ownership_map_counts_an_unresolved_record():
    # f014 family but no handle repeated: unresolved, not mapped, not guessed
    p = CHANNEL_TAG + b"\xf0\x14\x01\x01" + b"\x00" * 8
    stream, groups = _owner_groups([p])
    census = RayCensus()
    assert build_ownership_map(stream, groups, census) == {}
    assert census.link_unresolved_records == 1
    assert census.link_mapped == 0


def test_ownership_map_ignores_non_owner_records():
    # a real ray-tag record (sub-tag 38010100) is not f014 family
    ray_payload = _ray_payload([_ray_item(), TAIL_ITEM])
    stream = _rec(RAYH, ray_payload) + _rec(RAYH, _owner_payload(PAWNH)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), True, [])
    assert build_ownership_map(stream, groups, RayCensus()) == {RAYH: PAWNH}


@pytest.mark.parametrize("subtag", [b"\xd0\x14", b"\xc0\x10", b"\xe0\x14",
                                    b"\xc0\x18", b"\xc0\x1c", b"\xf8\x14"])
def test_ownership_map_reads_the_broader_owner_subtag_family(subtag):
    # findings s6: many weapon/gadget slots carry an owner record whose
    # subtag's low byte is 0x10/0x14/0x18/0x1c/0x1f (f014 is one instance),
    # with a variable high byte per slot. Verified against 6 real matches
    # (ranked, custom, controlled 1v1, Border) with zero disagreements
    # against f014-resolved handles on the same weapon.
    stream, groups = _owner_groups([_owner_payload(PAWNH, subtag=subtag)])
    assert build_ownership_map(stream, groups, RayCensus()) == {RAYH: PAWNH}


def test_ownership_map_ignores_a_subtag_outside_the_owner_family():
    # low byte 0x20 is not in the confirmed owner-family set - never guessed
    stream, groups = _owner_groups([_owner_payload(PAWNH, subtag=b"\xf0\x20")])
    assert build_ownership_map(stream, groups, RayCensus()) == {}


def test_read_rays_prefers_the_link_when_pawn_is_named():
    direction = (0.0, 1.0, 0.0)
    ray_p = _ray_payload([_ray_item(origin=(1.0, 2.0, 1.2), direction=direction), EMPTY, TAIL_ITEM])
    owner_p = _owner_payload(PAWNH, H1)          # H1 is the ray record handle used by _ray_payload tests
    movement = (_rec(H1, ray_p) + _rec(H1, owner_p) + _tail(100)
                + _rec(H1, ray_p) + _tail(105))
    stream = movement + _frame(99, _clock_record(180010)) + _frame(110, _clock_record(179000))
    # positions: a player whose pawn is PAWNH, positioned far from the origin so
    # geometry would NOT attribute them; the link must still name them.
    named = PlayerPositions("Zoya", "binding", [(181.0, 99.0, 99.0, 0.0)], [], None, pawn=PAWNH)
    rays, census = read_rays(stream, [named], [], [], strict=True, errors=[])
    assert [r.shooter for r in rays] == ["Zoya"]
    assert [r.attribution for r in rays] == ["handle"]
    assert census.attributed_by_handle == 1
    assert census.attributed_by_geometry == 0


def test_read_rays_falls_back_to_geometry_when_no_ownership_record():
    direction = (0.0, 1.0, 0.0)
    ray_p = _ray_payload([_ray_item(origin=(1.0, 2.0, 1.2), direction=direction), EMPTY, TAIL_ITEM])
    movement = _rec(H1, ray_p) + _tail(100) + _rec(H1, ray_p) + _tail(105)
    stream = movement + _frame(99, _clock_record(180010)) + _frame(110, _clock_record(179000))
    near = PlayerPositions("Ash", "binding", [(181.0, 1.0, 2.0, 0.0)], [], None, pawn=PAWNH)
    rays, census = read_rays(stream, [near], [], [], strict=True, errors=[])
    assert rays[0].shooter == "Ash"
    assert rays[0].attribution == "geometric"
    assert census.attributed_by_geometry == 1


def test_read_rays_unnamed_owner_when_link_resolves_but_pawn_not_named():
    direction = (0.0, 1.0, 0.0)
    ray_p = _ray_payload([_ray_item(origin=(1.0, 2.0, 1.2), direction=direction), EMPTY, TAIL_ITEM])
    owner_p = _owner_payload(PAWNH, H1)
    movement = _rec(H1, ray_p) + _rec(H1, owner_p) + _tail(100) + _rec(H1, ray_p) + _tail(105)
    stream = movement + _frame(99, _clock_record(180010)) + _frame(110, _clock_record(179000))
    # a player exists but with a DIFFERENT pawn, and positioned far away, so neither
    # the link naming nor geometry resolves the linked pawn PAWNH
    other = PlayerPositions("Ela", "binding", [(181.0, 99.0, 99.0, 0.0)], [], None, pawn=b"\xaa\xbb\xcc\xf0")
    rays, census = read_rays(stream, [other], [], [], strict=True, errors=[])
    assert rays[0].shooter is None
    assert rays[0].shooter_unknown_reason == "unnamed_owner"
    assert census.unattributed == 1


def test_version_is_0_4_3():
    from recparser import PARSER_VERSION
    assert PARSER_VERSION == "0.4.3"


def test_interp_position_interpolates_between_bracketing_keyframes():
    trace = [(100.0, 0.0, 0.0, 0.0), (90.0, 10.0, 0.0, 0.0)]
    assert interp_position(trace, 95.0) == pytest.approx((5.0, 0.0, 0.0))


def test_interp_position_clamps_to_the_trace_ends():
    trace = [(100.0, 0.0, 0.0, 0.0), (90.0, 10.0, 0.0, 0.0)]
    assert interp_position(trace, 120.0) == pytest.approx((0.0, 0.0, 0.0))
    assert interp_position(trace, 80.0) == pytest.approx((10.0, 0.0, 0.0))


def test_interp_position_empty_trace_is_none():
    assert interp_position([], 95.0) is None


def test_body_angle_is_zero_anywhere_along_the_segment():
    origin = (0.0, 0.0, 1.2)
    root = (0.0, 10.0, 0.0)
    # aim at the feet, the chest, and the top of the head
    for z in (0.0, 1.2, BODY_HEIGHT_M):
        d = (0.0, 10.0, z - 1.2)
        n = math.sqrt(sum(v * v for v in d))
        angle, dist = body_angle(origin, tuple(v / n for v in d), root)
        assert angle == pytest.approx(0.0, abs=0.5)
        assert dist == pytest.approx(n, abs=0.1)


def test_body_angle_above_the_head_is_measured_to_the_head():
    origin = (0.0, 0.0, 1.2)
    root = (0.0, 10.0, 0.0)
    d = (0.0, 10.0, 4.0 - 1.2)
    n = math.sqrt(sum(v * v for v in d))
    angle, _ = body_angle(origin, tuple(v / n for v in d), root)
    expected = math.degrees(math.atan2(4.0 - 1.2, 10.0) - math.atan2(BODY_HEIGHT_M - 1.2, 10.0))
    assert angle == pytest.approx(expected, abs=0.5)


def test_body_angle_downward_shot_at_the_legs_is_inside_the_link_window():
    # the 1v1 round-1 case: 3.3 m away, pitch -12.6 degrees, aim below the hips
    origin = (0.0, 0.0, 1.23)
    root = (0.0, 3.3, 0.0)
    pitch = math.radians(-12.6)
    d = (0.0, math.cos(pitch), math.sin(pitch))
    angle, _ = body_angle(origin, d, root)
    assert angle < 10.0


def _hit(t, victim):
    return Hit(victim=victim, time="", time_in_seconds=t, hp_before=None, hp_after=50.0,
               max_hp=100.0, damage=None, headshot=False, is_kill=False, shooter=None,
               shooter_unknown_reason=None, derived=False, is_dbno=False)


def _aimed(t, origin, at, shooter="A"):
    """A ray at t from origin whose direction points at the world point `at`."""
    d = (at[0] - origin[0], at[1] - origin[1], at[2] - origin[2])
    n = math.sqrt(sum(v * v for v in d))
    r = _ray(t, shooter)
    r.origin = origin
    r.direction = tuple(v / n for v in d)
    return r


def test_link_hits_picks_the_ray_pointing_at_the_victim_not_the_nearest_in_time():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    on = _aimed(99.8, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))        # points at V's chest
    off = _aimed(99.95, (0.0, 0.0, 1.2), (10.0, 0.0, 1.0))      # 90 degrees away
    rays = [off, on]
    census = RayCensus()
    link_hits(rays, [_hit(99.9, "V")], [victim], census)
    assert (on.hit_index, on.hit_link) == (0, "geometric")
    assert (off.hit_index, off.hit_link) == (None, None)
    assert census.hits_linked_geometric == 1 and census.hits_total == 1


def test_link_hits_claims_each_hit_and_each_ray_once_nearest_time_wins_ties():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    a = _aimed(99.7, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    b = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    rays = [b, a]
    link_hits(rays, [_hit(99.9, "V"), _hit(99.7, "V")], [victim], RayCensus())
    assert b.hit_index == 0 and a.hit_index == 1


def test_link_hits_outside_the_angle_window_is_unlinked_traced():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (3.0, 10.0, 1.0))         # about 17 degrees off
    census = RayCensus()
    link_hits([r], [_hit(99.9, "V")], [victim], census)
    assert r.hit_index is None
    assert census.hits_unlinked_traced == 1


def test_link_hits_outside_the_time_window_is_no_ray():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(98.0, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    census = RayCensus()
    link_hits([r], [_hit(99.9, "V")], [victim], census)
    assert r.hit_index is None and census.hits_no_ray == 1


def test_link_hits_time_only_for_untraced_victim_with_exactly_one_ray():
    r = _ray(99.9, "A")
    census = RayCensus()
    link_hits([r], [_hit(100.0, "V")], [], census)
    assert (r.hit_index, r.hit_link) == (0, "time-only")
    assert census.hits_linked_time_only == 1


def test_link_hits_untraced_victim_with_two_rays_is_ambiguous():
    rays = [_ray(100.05, "A"), _ray(99.95, "B")]
    census = RayCensus()
    link_hits(rays, [_hit(100.0, "V")], [], census)
    assert [r.hit_index for r in rays] == [None, None]
    assert census.hits_ambiguous == 1


def test_link_hits_links_a_ray_whose_shooter_is_null_and_counts_it():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0), shooter=None)
    census = RayCensus()
    link_hits([r], [_hit(99.9, "V")], [victim], census)
    assert r.hit_index == 0
    assert census.links_on_unattributed_rays == 1


def test_link_hits_fatal_hit_after_the_last_keyframe_uses_the_last_keyframe():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0), (99.5, 0.0, 12.0, 0.0)],
                 death={"timeSecs": 99.4, "x": 0.0, "y": 12.0, "z": 0.0})
    r = _aimed(99.3, (0.0, 0.0, 1.2), (0.0, 12.0, 1.0))
    link_hits([r], [_hit(99.3, "V")], [victim], RayCensus())
    assert r.hit_index == 0


def test_ray_census_dict_carries_the_hit_link_counts():
    d = RayCensus().to_dict()
    assert d["hitLink"] == {"hitsTotal": 0, "geometric": 0, "timeOnly": 0, "ambiguous": 0,
                            "noRay": 0, "unlinkedTraced": 0, "onUnattributedRays": 0,
                            "linkedVictimNotClosest": 0}
    assert d["raysWithTarget"] == 0


def test_find_targets_names_the_player_the_aim_points_closest_to():
    a = _pp("A", [(100.0, 0.0, 10.0, 0.0)])
    b = _pp("B", [(100.0, 4.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.5, 10.0, 1.0), shooter="S")
    census = RayCensus()
    find_targets([r], [], [a, b], census)
    assert r.target["player"] == "A"
    assert r.target["missDeg"] == pytest.approx(2.9, abs=0.2)
    assert r.target["distanceM"] == pytest.approx(10.0, abs=0.1)
    assert census.rays_with_target == 1


def test_find_targets_excludes_the_shooters_own_trace_by_origin_not_name():
    me = _pp("A", [(100.0, 0.0, 0.0, 0.0)])
    r = _aimed(99.9, (0.3, 0.2, 1.2), (0.0, 0.0, 1.0), shooter="somebody else")
    find_targets([r], [], [me], RayCensus())
    assert r.target is None


def test_find_targets_is_null_beyond_the_window():
    a = _pp("A", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (5.0, 10.0, 1.0), shooter="S")   # about 27 degrees
    find_targets([r], [], [a], RayCensus())
    assert r.target is None


def test_find_targets_ignores_a_player_after_their_death():
    a = _pp("A", [(100.0, 0.0, 10.0, 0.0)],
            death={"timeSecs": 99.95, "x": 0.0, "y": 10.0, "z": 0.0})
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0), shooter="S")
    find_targets([r], [], [a], RayCensus())
    assert r.target is None


def test_find_targets_rounds_to_the_contract_precision():
    a = _pp("A", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.123, 10.0, 1.0), shooter="S")
    find_targets([r], [], [a], RayCensus())
    assert r.target["missDeg"] == round(r.target["missDeg"], 1)
    assert r.target["distanceM"] == round(r.target["distanceM"], 2)


def test_find_targets_never_targets_the_rays_own_shooter():
    # a moving shooter's interpolated root can sit outside MATCH_RADIUS_M
    me = _pp("A", [(100.0, 0.0, 3.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 3.0, 1.0), shooter="A")
    census = RayCensus()
    find_targets([r], [], [me], census)
    assert r.target is None
    assert census.rays_with_target == 0


def test_find_targets_counts_a_linked_victim_that_was_not_the_closest():
    v = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    w = _pp("W", [(100.0, 0.2, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.2, 10.0, 1.0), shooter="A")
    census = RayCensus()
    link_hits([r], [_hit(99.9, "V")], [v, w], census)
    find_targets([r], [_hit(99.9, "V")], [v, w], census)
    assert r.target["player"] == "V"
    assert census.linked_victim_not_closest == 1


def test_find_targets_linked_victim_is_the_closest_when_nobody_else_is_traced():
    v = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0), shooter="A")
    census = RayCensus()
    link_hits([r], [_hit(99.9, "V")], [v], census)
    find_targets([r], [_hit(99.9, "V")], [v], census)
    assert r.target["player"] == "V"
    assert census.linked_victim_not_closest == 0


def test_find_targets_uses_the_linked_hits_victim_over_a_smaller_angle_rival():
    v = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    w = _pp("W", [(100.0, 0.2, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    census = RayCensus()
    link_hits([r], [_hit(99.9, "V")], [v, w], census)
    find_targets([r], [_hit(99.9, "V")], [v, w], census)
    assert r.hit_link == "geometric"
    assert r.target["player"] == "V"


def test_find_targets_uses_the_linked_hits_victim_despite_a_stale_death_time():
    v = _pp("V", [(100.0, 0.0, 10.0, 0.0)],
            death={"timeSecs": 100.0, "x": 0.0, "y": 10.0, "z": 0.0})
    r = _aimed(99.95, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    census = RayCensus()
    link_hits([r], [_hit(99.95, "V")], [v], census)
    find_targets([r], [_hit(99.95, "V")], [v], census)
    assert r.hit_link == "geometric"
    assert r.target["player"] == "V"


def test_find_targets_unnamed_shooter_excludes_only_the_nearest_trace():
    shooter = _pp("A", [(100.0, 0.3, 0.0, 0.0)])
    other = _pp("B", [(100.0, 1.4, 0.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (1.4, 0.0, 1.0), shooter=None)
    find_targets([r], [], [shooter, other], RayCensus())
    assert r.target["player"] == "B"


def test_find_targets_ignores_an_unnamed_traces_pawn():
    unnamed = _pp("", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    census = RayCensus()
    find_targets([r], [], [unnamed], census)
    assert r.target is None
    assert census.rays_with_target == 0


def test_link_hits_ignores_an_unnamed_trace_and_still_links_the_named_victim():
    unnamed = _pp("", [(100.0, 5.0, 5.0, 0.0)])
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    census = RayCensus()
    link_hits([r], [_hit(99.9, "V")], [unnamed, victim], census)
    assert (r.hit_index, r.hit_link) == (0, "geometric")
    assert census.hits_linked_geometric == 1


def test_read_rays_end_to_end_links_a_hit_and_a_target():
    origin, direction = (1.0, 2.0, 1.2), (0.0, 1.0, 0.0)
    p = _ray_payload([_ray_item(origin=origin, direction=direction, rng=500.2),
                      EMPTY, TAIL_ITEM])
    movement = _rec(H1, p) + _tail(100) + _rec(H1, p) + _tail(105)
    stream = movement + _frame(99, _clock_record(180010)) + _frame(110, _clock_record(179000))
    t_ray = 179.918
    root = (origin[0] + 10 * direction[0], origin[1] + 10 * direction[1],
            origin[2] + 10 * direction[2] - 1.0)
    positions = [_pp("A", [(181.0, 1.0, 2.0, 0.0)]), _pp("V", [(181.0, *root)])]
    shots = [_shot(179.93, "A")]
    errors: list[dict] = []
    rays, census = read_rays(stream, positions, shots, [_hit(t_ray, "V")],
                             strict=True, errors=errors)
    assert errors == []
    ray = rays[0]
    assert (ray.hit_index, ray.hit_link) == (0, "geometric")
    assert ray.target["player"] == "V"
    assert census.hits_linked_geometric == 1 and census.rays_with_target == 1
