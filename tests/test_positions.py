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
