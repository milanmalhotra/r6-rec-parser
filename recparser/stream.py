"""Byte-stream primitives mirroring r6-dissect's Reader (reader.go:290-345).

Faithful-port notes:
- skip/bytes raise EndOfStream when the offset lands at or past the end,
  which means consuming the final byte raises - exactly like Go's
  `offset >= len(b)` check. Listeners rely on this behaving identically.
- uint32/uint64 skip one leading size byte (the format always writes it).
- seek uses the same naive matcher as Go: on mismatch the pattern index
  resets to 0 without re-testing the current byte as a new start.
"""
from .errors import EndOfStream


class ByteReader:
    def __init__(self, data: bytes, offset: int = 0):
        self.data = data
        self.offset = offset

    def skip(self, n: int) -> None:
        self.offset += n
        if self.offset >= len(self.data):
            raise EndOfStream("end of stream", self.offset)

    def bytes(self, n: int) -> bytes:
        self.skip(n)
        return self.data[self.offset - n : self.offset]

    def uint8(self) -> int:
        return self.bytes(1)[0]

    def string(self) -> str:
        size = self.uint8()
        return self.bytes(size).decode("utf-8", errors="replace")

    def uint32(self) -> int:
        self.skip(1)
        return int.from_bytes(self.bytes(4), "little")

    def uint64(self) -> int:
        self.skip(1)
        return int.from_bytes(self.bytes(8), "little")

    def seek(self, pattern: bytes) -> None:
        i = 0
        while True:
            b = self.bytes(1)[0]
            if b != pattern[i]:
                i = 0
                continue
            i += 1
            if i == len(pattern):
                return
