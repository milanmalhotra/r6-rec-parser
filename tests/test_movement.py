"""Movement-section format layer. Synthetic fixtures follow the record chain
decoded in phase-3 findings sessions 3-5:
[handle:4, handle[3]==0xF0][00 00 00 00][len u32][payload], groups of records
closed by a 14-byte tick tail whose first u32 is a +5/tick frame counter."""
import pytest

from recparser.errors import StreamError
from recparser.movement import (
    FC_UPDATE, MovementRecord, TickGroup, walk_movement,
)

PAWN = b"\x12\x70\x00\xf0"
OTHER = b"\x99\x7f\x00\xf0"


def _rec(handle: bytes, payload: bytes) -> bytes:
    return handle + b"\x00\x00\x00\x00" + len(payload).to_bytes(4, "little") + payload


def _tail(counter: int) -> bytes:
    # 14-byte tick tail: [frame counter u32][10 unmapped bytes] (findings s3/s4)
    return counter.to_bytes(4, "little") + b"\x00" * 10


PAYLOAD = FC_UPDATE + b"\xb0\x01" + b"\x00" * 12


def test_walks_records_into_counter_delimited_groups():
    stream = (_rec(PAWN, PAYLOAD) + _rec(OTHER, PAYLOAD) + _tail(100)
              + _rec(PAWN, PAYLOAD) + _tail(105))
    errors: list[dict] = []
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=errors)
    assert [g.frame for g in groups] == [100, 105]
    assert [r.handle for r in groups[0].records] == [PAWN, OTHER]
    assert [r.handle for r in groups[1].records] == [PAWN]
    assert groups[0].records[0].offset == 0
    assert groups[0].records[0].length == len(PAYLOAD)
    assert groups[0].records[0].payload_start == 12
    assert errors == []


def test_counter_deltas_zero_and_hiccups_accepted():
    stream = (_rec(PAWN, PAYLOAD) + _tail(100)
              + _rec(PAWN, PAYLOAD) + _tail(100)      # delta 0 (same-tick dup)
              + _rec(PAWN, PAYLOAD) + _tail(116))     # hiccup delta 16
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    assert [g.frame for g in groups] == [100, 100, 116]


def test_slack_without_pending_records_is_not_a_tick_tail():
    # A 15-byte junk blob at stream start whose first u32 is small must NOT
    # be taken as a counter (it would poison the monotonic gate and reject
    # every real counter after it). Rule: a tail only closes a non-empty group.
    junk = (1111).to_bytes(4, "little") + b"\x00" * 11
    stream = junk + _rec(PAWN, PAYLOAD) + _tail(100) + _rec(PAWN, PAYLOAD) + _tail(105)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    assert [g.frame for g in groups] == [100, 105]


def test_non_monotonic_counter_candidate_rejected():
    # second "tail" counter goes backwards -> junk slack, group stays open
    # until the next valid tail
    stream = (_rec(PAWN, PAYLOAD) + _tail(100)
              + _rec(PAWN, PAYLOAD) + _tail(50)       # backwards: not a tail
              + _rec(PAWN, PAYLOAD) + _tail(110))
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    assert [g.frame for g in groups] == [100, 110]
    # the two records after frame 100 both land in the 110 group
    assert len(groups[1].records) == 2


def test_bad_length_header_treated_as_slack():
    corrupt = PAWN + b"\x00\x00\x00\x00" + (200_000).to_bytes(4, "little")
    stream = _rec(PAWN, PAYLOAD) + _tail(100) + corrupt + _rec(PAWN, PAYLOAD) + _tail(105)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    assert [g.frame for g in groups] == [100, 105]


def test_low_coverage_raises_strict_records_lenient():
    stream = b"\x00" * 4000 + _rec(PAWN, PAYLOAD) + _tail(100)
    with pytest.raises(StreamError):
        walk_movement(stream, 0, len(stream), strict=True, errors=[])
    errors: list[dict] = []
    groups = walk_movement(stream, 0, len(stream), strict=False, errors=errors)
    assert [g.frame for g in groups] == [100]
    assert len(errors) == 1
    assert "coverage" in errors[0]["error"]
