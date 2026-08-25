"""Unit tests for recparser/rays.py on synthetic bytes."""
import struct

import pytest

from _stream_builders import _clock_record, _frame, _rec, _tail
from recparser.errors import StreamError
from recparser.movement import MovementRecord, walk_movement
from recparser.positions import TimeBridge
from recparser.rays import (
    ITEMS_AT, RAY_TAG, Bullet, RayCensus, RayEntry, extract_ray_entries,
    group_bullets, parse_ray_items,
)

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
    assert parse_ray_items(stream, rec, 500, census, strict=True) == []
    assert census.tagged_records == 1
    assert census.ray_items == 0
    assert census.remainder_records == 0
    assert census.weapon_ids == {H1.hex(): WEAPON.hex()}


def test_ray_item_decodes_fields_and_offset():
    payload = _ray_payload([_ray_item((1.5, -2.5, 3.25), (0.0, 0.0, 1.0), 20.0, 1),
                            EMPTY, TAIL_ITEM])
    stream, rec = _stream_for(payload)
    census = RayCensus()
    [e] = parse_ray_items(stream, rec, 700, census, strict=True)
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
    assert len(parse_ray_items(stream, rec, 1, census, strict=True)) == 1
    assert census.remainder_records == 0


def test_kind_0a_is_twelve_bytes():
    item = b"\x0a\x05\x00" + b"\x00" * 4 + struct.pack("<ff", -82.2, 0.047)
    payload = _ray_payload([item, _ray_item(), TAIL_ITEM])
    stream, rec = _stream_for(payload)
    assert len(parse_ray_items(stream, rec, 1, RayCensus(), strict=True)) == 1


def test_remainder_after_counted_items_is_census_not_error():
    item = b"\x0a\x05\x00" + b"\x00" * 4 + struct.pack("<ff", -82.2, 0.047)
    payload = _ray_payload([item], count=1) + struct.pack("<f", 1.0) + b"\x00" * 4
    stream, rec = _stream_for(payload)
    census = RayCensus()
    assert parse_ray_items(stream, rec, 1, census, strict=True) == []
    assert census.remainder_records == 1


def test_unknown_kind_stops_record_keeps_earlier_rays_and_is_census():
    payload = _ray_payload([_ray_item(), b"\x77\x00\x00", _ray_item()])
    stream, rec = _stream_for(payload)
    census = RayCensus()
    entries = parse_ray_items(stream, rec, 1, census, strict=True)
    assert len(entries) == 1
    assert census.unknown_item_kinds == {"0x77": 1}
    assert census.remainder_records == 0


def test_item_overrunning_payload_raises_in_strict_with_offset():
    # count says 2 items: one empty slot, then a ray head with only 10 bytes behind it
    truncated_ray = b"\x06\x00\x00" + b"\x00" * 10
    payload = _ray_payload([EMPTY, truncated_ray], count=2)
    stream, rec = _stream_for(payload)
    with pytest.raises(StreamError) as ei:
        parse_ray_items(stream, rec, 1, RayCensus(), strict=True)
    assert ei.value.offset is not None
    census = RayCensus()
    assert parse_ray_items(stream, rec, 1, census, strict=False) == []
    assert census.remainder_records == 1


def test_short_payload_is_a_remainder_record_not_an_error():
    stream, rec = _stream_for(RAY_TAG + b"\x00" * 20)
    census = RayCensus()
    assert parse_ray_items(stream, rec, 1, census, strict=True) == []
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
    entries = extract_ray_entries(stream, groups, census, strict=True)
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
