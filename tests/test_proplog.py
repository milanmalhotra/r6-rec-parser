import pytest

from recparser.errors import StreamError
from recparser.proplog import (
    ClockTable, find_all, full_form_handle, is_continuation_form, read_typed_value,
)

CLOCK_PROP = bytes.fromhex("1837466c")


def _full_form(handle: bytes, prop: bytes, type_byte: int, value: bytes) -> bytes:
    return b"\x23" + handle + b"\x00\x00\x00\x00" + prop + bytes([type_byte]) + value


def test_find_all_yields_every_occurrence():
    stream = b"ab" + b"XY" + b"cd" + b"XY" + b"ef"
    assert list(find_all(stream, b"XY")) == [2, 6]


def test_find_all_empty_when_absent():
    assert list(find_all(b"abcdef", b"XY")) == []


def test_full_form_handle_returns_handle_bytes():
    handle = bytes.fromhex("11223344")
    rec = _full_form(handle, CLOCK_PROP, 0x04, (5000).to_bytes(4, "little"))
    prop_offset = 9  # marker(1) + handle(4) + zero(4)
    assert full_form_handle(rec, prop_offset) == handle


def test_full_form_handle_none_when_marker_wrong():
    rec = b"\x99\x11\x22\x33\x44\x00\x00\x00\x00" + CLOCK_PROP
    assert full_form_handle(rec, 9) is None


def test_full_form_handle_none_when_padding_not_zero():
    rec = b"\x23\x11\x22\x33\x44\x01\x00\x00\x00" + CLOCK_PROP
    assert full_form_handle(rec, 9) is None


def test_full_form_handle_none_when_too_close_to_start():
    assert full_form_handle(b"\x23\x00\x00\x00\x00", 3) is None


def test_is_continuation_form_true_when_preceded_by_0x22():
    rec = b"\x22" + CLOCK_PROP
    assert is_continuation_form(rec, 1) is True


def test_is_continuation_form_false_otherwise():
    rec = b"\x23" + CLOCK_PROP
    assert is_continuation_form(rec, 1) is False


def test_read_typed_value_u8():
    raw, next_pos = read_typed_value(b"\x2a" + b"rest", 0, 0x01)
    assert raw == b"\x2a" and next_pos == 1


def test_read_typed_value_u32():
    stream = (1000).to_bytes(4, "little") + b"rest"
    raw, next_pos = read_typed_value(stream, 0, 0x04)
    assert raw == (1000).to_bytes(4, "little") and next_pos == 4


def test_read_typed_value_u64():
    stream = (123456789).to_bytes(8, "little") + b"rest"
    raw, next_pos = read_typed_value(stream, 0, 0x08)
    assert raw == (123456789).to_bytes(8, "little") and next_pos == 8


def test_read_typed_value_raises_on_unknown_type():
    with pytest.raises(StreamError):
        read_typed_value(b"\x00\x00\x00\x00", 0, 0xFF)


def test_read_typed_value_u8_at_exact_end_succeeds():
    raw, next_pos = read_typed_value(b"\x2a", 0, 0x01)
    assert raw == b"\x2a" and next_pos == 1


def test_read_typed_value_u32_at_exact_end_succeeds():
    stream = (1000).to_bytes(4, "little")
    raw, next_pos = read_typed_value(stream, 0, 0x04)
    assert raw == stream and next_pos == 4


def test_read_typed_value_u64_at_exact_end_succeeds():
    stream = (123456789).to_bytes(8, "little")
    raw, next_pos = read_typed_value(stream, 0, 0x08)
    assert raw == stream and next_pos == 8


def test_read_typed_value_raises_on_truncated_u8():
    # 0 bytes available where 1 is required.
    with pytest.raises(StreamError):
        read_typed_value(b"", 0, 0x01)


def test_read_typed_value_raises_on_truncated_u32():
    # Only 2 of the 4 required value bytes exist. Slicing never raises on its
    # own, so a naive read would silently fabricate a short "value" and an
    # overshooting next_pos instead of signaling the truncation.
    with pytest.raises(StreamError):
        read_typed_value(b"\x11\x22", 0, 0x04)


def test_read_typed_value_raises_on_truncated_u64():
    # Only 4 of the 8 required value bytes exist.
    with pytest.raises(StreamError):
        read_typed_value(b"\x11\x22\x33\x44", 0, 0x08)


def _clock(handle: bytes, ms: int) -> bytes:
    return _full_form(handle, CLOCK_PROP, 0x04, ms.to_bytes(4, "little"))


def test_clock_table_ms_at_resolves_nearest_preceding_entry():
    h = bytes.fromhex("aabbccdd")
    entries = [_clock(h, 5000), _clock(h, 4965), _clock(h, 4930)]
    stream = b"".join(entries)
    clock = ClockTable(stream)
    off0 = 9
    off1 = len(entries[0]) + 9
    off2 = len(entries[0]) + len(entries[1]) + 9
    assert clock.ms_at(off0) == 5000
    assert clock.ms_at(off1) == 4965
    assert clock.ms_at(off1 + 3) == 4965  # between two entries -> most recent one
    assert clock.ms_at(off2) == 4930


def test_clock_table_region_start_skips_earlier_coincidental_lower_value():
    h = bytes.fromhex("aabbccdd")
    junk = _clock(h, 1000)  # lower than the real region's starting value
    real = [_clock(h, 5000), _clock(h, 4965)]
    stream = junk + b"\x00" * 20 + b"".join(real)
    clock = ClockTable(stream)
    assert clock.region_start == len(junk) + 20 + 9
    assert clock.ms_at(clock.region_start) == 5000


def test_clock_table_raises_when_no_entries():
    with pytest.raises(StreamError):
        ClockTable(b"\x00" * 50)


def test_clock_table_ignores_truncated_match_at_tail():
    # CLOCK_PROP occurring with no room left for a trailing type byte must
    # be treated as noise (silently skipped), not crash with IndexError.
    stream = b"\x00" * 20 + CLOCK_PROP
    with pytest.raises(StreamError):
        ClockTable(stream)


def test_clock_table_ignores_truncated_match_but_finds_real_entry():
    h = bytes.fromhex("aabbccdd")
    real = _clock(h, 5000)
    stream = real + b"\x00" * 20 + CLOCK_PROP  # trailing truncated match
    clock = ClockTable(stream)
    assert clock.ms_at(9) == 5000


def test_clock_table_ignores_match_with_truncated_value_bytes():
    # Type byte (0x04) is present and in bounds, but only 2 of the 4 trailing
    # value bytes exist before the stream ends. Slicing never raises, so a
    # naive read would silently fabricate ms from a short/zero-padded slice
    # and insert it into the table (worse: here the fabricated value is
    # larger than the real max, which would hijack region_start and hide the
    # real entry entirely). This must be skipped as noise instead.
    h = bytes.fromhex("aabbccdd")
    real = _clock(h, 5000)
    truncated = b"\x22" + CLOCK_PROP + b"\x04" + b"\x11\x22"  # only 2/4 value bytes
    stream = real + truncated
    clock = ClockTable(stream)
    assert len(clock._table) == 1
    assert clock.ms_at(9) == 5000
