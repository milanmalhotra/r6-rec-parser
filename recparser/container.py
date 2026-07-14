"""Container handling: dissect magic, header skip, zstd event-stream extraction.

Mirrors reader.go readChunkedData/readHeaderMagic and header.go
testFileCompression at pinned commit e6c2ca8. Deviation from Go (commented
below): on a zstd magic that fails to decompress with zero output (a false
positive inside uncompressed data), we advance the search past it instead of
failing the whole file — Go would error here; robustness win, parity-neutral.
"""
try:
    from compression.zstd import ZstdDecompressor, ZstdError
except ImportError:  # pragma: no cover - stdlib module expected on 3.14
    from pyzstd import ZstdDecompressor, ZstdError

from .errors import InvalidRecFile, UnsupportedVersion
from .stream import ByteReader

DISSECT_MAGIC = b"dissect"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def read_header_magic(r: ByteReader) -> None:
    head = r.bytes(7)
    if head[:4] == ZSTD_MAGIC:
        raise UnsupportedVersion("whole-file zstd (< Y8S4) is not supported")
    if head != DISSECT_MAGIC:
        raise InvalidRecFile("missing 'dissect' magic")
    # Skip the unknown versioning scheme: advance to the end of the SECOND
    # run of seven consecutive 0x00 bytes (readHeaderMagic, header.go:307).
    n = 0
    t = 0
    while t != 2:
        b = r.uint8()
        if b == 0:
            if n != 6:
                n += 1
            else:
                n = 0
                t += 1
        elif n > 0:
            n = 0


def decompress_stream(data: bytes, start: int) -> tuple[bytes, int]:
    """Concatenate every zstd frame found from `start` onward.

    Frame boundaries are discovered exactly like Go: find the magic, hand the
    remainder to the decompressor, then resume searching after the bytes the
    frame actually consumed (so magic-like bytes INSIDE a frame are skipped).
    """
    out = bytearray()
    sections = 0
    pos = data.find(ZSTD_MAGIC, start)
    while pos != -1:
        d = ZstdDecompressor()
        try:
            chunk = d.decompress(data[pos:])
        except ZstdError:
            # False-positive magic in uncompressed bytes; Go errors, we skip.
            pos = data.find(ZSTD_MAGIC, pos + 1)
            continue
        out += chunk
        sections += 1
        consumed = (len(data) - pos) - len(d.unused_data)
        pos = data.find(ZSTD_MAGIC, pos + max(consumed, 1))
    return bytes(out), sections
