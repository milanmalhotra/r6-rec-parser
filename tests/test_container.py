import os
from pathlib import Path

import pytest

from recparser.container import DISSECT_MAGIC, ZSTD_MAGIC, decompress_stream, read_header_magic
from recparser.errors import InvalidRecFile, UnsupportedVersion
from recparser.stream import ByteReader

SAMPLE = Path(os.environ.get(
    "REC_SAMPLE",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"
    r"\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec",
))


def _compress(payload: bytes) -> bytes:
    try:
        from compression.zstd import compress
    except ImportError:
        from pyzstd import compress
    return compress(payload)


def _magic_blob() -> bytes:
    # "dissect" + junk + two runs of seven 0x00 (the unknown version scheme),
    # mirroring what readHeaderMagic skips.
    return DISSECT_MAGIC + b"\x01\x02" + b"\x00" * 7 + b"\x05" + b"\x00" * 7


def test_read_header_magic_positions_after_second_zero_run():
    # Trailing pad byte avoids tripping ByteReader's intentional "consuming
    # the buffer's final byte raises EndOfStream" quirk (see
    # test_reading_final_byte_raises_like_go in test_stream.py) — real
    # files always have property data after this point, so this mirrors
    # that rather than testing an artificial exact-EOF edge case.
    blob = _magic_blob() + b"PROPS" + b"\x00"
    r = ByteReader(blob)
    read_header_magic(r)
    assert r.bytes(5) == b"PROPS"


def test_read_header_magic_rejects_garbage():
    with pytest.raises(InvalidRecFile):
        read_header_magic(ByteReader(b"notdissect" + b"\x00" * 20))


def test_whole_file_zstd_is_unsupported_version():
    with pytest.raises(UnsupportedVersion):
        read_header_magic(ByteReader(ZSTD_MAGIC + b"\x00" * 20))


def test_decompress_stream_concatenates_frames():
    a, b = _compress(b"A" * 100), _compress(b"B" * 50)
    data = b"header-junk" + a + b"gap-bytes" + b
    stream, sections = decompress_stream(data, 0)
    assert stream == b"A" * 100 + b"B" * 50
    assert sections == 2


def test_decompress_stream_skips_false_magic():
    # A stray zstd magic in the uncompressed prefix must not abort the scan.
    data = ZSTD_MAGIC + b"\x99\x99" + _compress(b"REAL")
    stream, sections = decompress_stream(data, 0)
    assert stream == b"REAL"
    assert sections == 1


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_real_file_decompresses():
    data = SAMPLE.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    stream, sections = decompress_stream(data, r.offset)
    assert sections >= 1
    assert len(stream) > 1_000_000  # event streams are tens of MB
