"""Semantics layer: time bridge, attribution, traces, deaths.
Synthetic fixtures only - real recordings live in the skipif integration
suite (tests/test_positions_integration.py)."""
import struct

import pytest

from recparser.errors import StreamError
from recparser.positions import CLOCK_RESET_FLOOR_MS, TimeBridge, build_bridge
from recparser.proplog import ClockTable

CLOCK_PROP = bytes.fromhex("1837466c")
HANDLE = b"\x11\x22\x33\x44"


def _frame(seq: int, payload: bytes) -> bytes:
    inner = len(payload)
    return (seq.to_bytes(4, "little") + (inner + 0x11).to_bytes(4, "little")
            + b"\x00\x00\x00\x00\x04" + inner.to_bytes(4, "little") + payload)


def _clock_record(ms: int) -> bytes:
    return (b"\x23" + HANDLE + b"\x00\x00\x00\x00" + CLOCK_PROP
            + b"\x04" + ms.to_bytes(4, "little"))


def test_bridge_interpolates_piecewise():
    b = TimeBridge([(100, 5000), (200, 4000), (400, 3900)])
    assert b.ms_at_frame(150) == pytest.approx(4500.0)
    assert b.ms_at_frame(300) == pytest.approx(3950.0)
    assert b.ms_at_frame(200) == pytest.approx(4000.0)


def test_bridge_clamps_at_ends():
    b = TimeBridge([(100, 5000), (200, 4000)])
    assert b.ms_at_frame(50) == pytest.approx(5000.0)
    assert b.ms_at_frame(999) == pytest.approx(4000.0)


def test_bridge_requires_two_pairs():
    with pytest.raises(StreamError):
        TimeBridge([(100, 5000)])


def test_bridge_dedupes_equal_seqs():
    b = TimeBridge([(100, 5000), (100, 4990), (200, 4000)])
    assert b.ms_at_frame(150) == pytest.approx(4500.0)


def test_build_bridge_filters_clock_reset_pairs():
    # frame 0 holds the max-ms clock (defines region_start); the ms<=1000
    # frame is the post-round-kill reset (findings, session 4) and must be
    # excluded or the mapping silently skews.
    stream = (_frame(99, _clock_record(180010))
              + _frame(110, _clock_record(179000))
              + _frame(120, _clock_record(178000))
              + _frame(130, _clock_record(500)))
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    assert bridge.ms_at_frame(115) == pytest.approx(178500.0)
    # the reset pair (130, 500) must not be in the table: clamp at 178000
    assert bridge.ms_at_frame(130) == pytest.approx(178000.0)


from recparser.header import Header, HeaderPlayer
from recparser.positions import attribute_pawns

PAWN_A = b"\xbc\x4a\x06\xf0"
PAWN_B = b"\xe8\xd8\x06\xf0"


def _binding(player_id: int, gap: bytes, handle: bytes) -> bytes:
    # [u64 player-id][2-5 flag bytes][pawn handle] (findings, session 4)
    return struct.pack("<Q", player_id) + gap + handle


def _header(*ids_names) -> Header:
    return Header(players=[HeaderPlayer(id=i, username=n) for i, n in ids_names])


def test_binding_records_attribute_both_players():
    stream = (b"\x00" * 40
              + _binding(1111, b"\x39\x04\x00", PAWN_A)
              + b"\x00" * 20
              + _binding(2222, b"\x01\x04", PAWN_B)
              + b"\x00" * 200)
    h = _header((1111, "alice"), (2222, "bob"))
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[])
    assert out == {PAWN_A: (0, "binding"), PAWN_B: (1, "binding")}


def test_gap_beyond_cap_rejected_then_elimination_resolves():
    # id sits 14 bytes before the handle: the session-5 false-positive shape.
    stream = (_binding(1111, b"\x39\x04\x00", PAWN_A)
              + struct.pack("<Q", 2222) + b"\x00" * 14 + PAWN_B
              + b"\x00" * 200)
    h = _header((1111, "alice"), (2222, "bob"))
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[])
    # PAWN_B's "binding" is rejected (gap 14 > 8) but elimination saves it:
    # one pawn left, one player left.
    assert out == {PAWN_A: (0, "binding"), PAWN_B: (1, "elimination")}


def test_unresolvable_leftovers_strict_raises_lenient_records():
    stream = _binding(1111, b"\x01\x04", PAWN_A) + b"\x00" * 200
    h = _header((1111, "alice"), (2222, "bob"), (3333, "carol"))
    extra = b"\x77\x88\x06\xf0"
    with pytest.raises(StreamError):
        attribute_pawns(stream, h, [PAWN_A, PAWN_B, extra], strict=True, errors=[])
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B, extra],
                          strict=False, errors=errors)
    assert out == {PAWN_A: (0, "binding")}
    assert len(errors) == 2  # two unattributed pawns


def test_duplicate_attribution_invalidated_not_guessed():
    # two pawns bind to the same id -> both invalidated; with only one
    # remaining player, elimination cannot resolve two pawns -> lenient
    # leaves both unattributed with errors.
    stream = (_binding(1111, b"\x01\x04", PAWN_A)
              + _binding(1111, b"\x01\x04", PAWN_B)
              + b"\x00" * 200)
    h = _header((1111, "alice"), (2222, "bob"))
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=False, errors=errors)
    assert out == {}
    assert len(errors) == 2
    with pytest.raises(StreamError):
        attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[])


def test_zero_player_ids_never_match():
    stream = _binding(0, b"\x01\x04", PAWN_A) + b"\x00" * 200
    h = _header((0, "ghost"), (2222, "bob"))
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A], strict=False, errors=errors)
    # id 0 is "absent", not a real id; PAWN_A can't bind, and elimination is
    # ambiguous (two players left for one pawn) -> unattributed.
    assert out == {}
