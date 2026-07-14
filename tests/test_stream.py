import pytest
from recparser.stream import ByteReader
from recparser.errors import EndOfStream


def test_bytes_and_offset():
    r = ByteReader(b"abcdef")
    assert r.bytes(2) == b"ab"
    assert r.offset == 2
    assert r.bytes(3) == b"cde"


def test_reading_final_byte_raises_like_go():
    # Go's Skip errors when offset >= len(b): consuming the last byte is EOF.
    r = ByteReader(b"ab")
    assert r.bytes(1) == b"a"
    with pytest.raises(EndOfStream):
        r.bytes(1)


def test_uint8_string():
    r = ByteReader(b"\x03abcX")
    assert r.string() == "abc"
    assert r.offset == 4


def test_uint32_uint64_skip_size_byte_little_endian():
    r = ByteReader(b"\xff\x01\x00\x00\x00" + b"\xff" + (2**40).to_bytes(8, "little") + b"pad")
    assert r.uint32() == 1
    assert r.uint64() == 2**40


def test_seek_positions_after_pattern():
    r = ByteReader(b"xxNEEDLEyy")
    r.seek(b"NEEDLE")
    assert r.bytes(1) == b"y"


def test_seek_mirrors_go_naive_restart():
    # Go's Seek resets its index on mismatch WITHOUT re-testing the current
    # byte as a new pattern start, so "aab" is NOT found in "aaab".
    r = ByteReader(b"aaab....")
    with pytest.raises(EndOfStream):
        r.seek(b"aab")


def test_seek_raises_end_of_stream_when_absent():
    r = ByteReader(b"hay")
    with pytest.raises(EndOfStream):
        r.seek(b"needle")
