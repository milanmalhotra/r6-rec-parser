"""Packet-level property-update stream primitives - the packed record
grammar underlying the phase-0/1 known-format signatures and the phase-2
hits/kills/ammo signals alike. Format authority:
docs/research/phase-2-findings.md, session 10. Not r6-dissect: this grammar
was never previously documented by that project."""
from .errors import StreamError

CLOCK_PROP = bytes.fromhex("1837466c")


def find_all(stream: bytes, needle: bytes, start: int = 0, end: int | None = None):
    end = len(stream) if end is None else end
    i = stream.find(needle, start, end)
    while i != -1:
        yield i
        i = stream.find(needle, i + 1, end)


def full_form_handle(stream: bytes, prop_offset: int) -> bytes | None:
    """If the 4-byte property hash at `prop_offset` is preceded by a valid
    23-form header (`23 <handle:4> 00000000`), return the 4-byte owning
    entity handle. Otherwise None."""
    if prop_offset < 9:
        return None
    if stream[prop_offset - 9] != 0x23:
        return None
    if stream[prop_offset - 4:prop_offset] != b"\x00\x00\x00\x00":
        return None
    return stream[prop_offset - 8:prop_offset - 4]


def is_continuation_form(stream: bytes, prop_offset: int) -> bool:
    """22-form: a bare `22 <prop:4>` continuation on the current entity."""
    return prop_offset >= 1 and stream[prop_offset - 1] == 0x22


def read_typed_value(stream: bytes, pos: int, type_byte: int) -> tuple[bytes, int]:
    """Returns (raw value bytes, offset just past the value). The type byte
    is ambiguous between int/float purposes - callers decode the raw bytes
    themselves (int.from_bytes or struct.unpack('<f', ...)) once they know
    which specific property they're reading."""
    if type_byte == 0x01:
        width = 1
    elif type_byte == 0x04:
        width = 4
    elif type_byte == 0x08:
        width = 8
    else:
        raise StreamError(f"unrecognized property type byte {type_byte:#x}", offset=pos)
    # Bytes slicing silently clips instead of raising, so a truncated stream
    # would otherwise fabricate a short value and an overshooting next_pos
    # with no signal anything was wrong. Unlike ClockTable (which scans many
    # candidate matches and can just skip a bad one), this is a single direct
    # call with no "skip and keep going" option - the caller asked for a
    # specific value at a specific position, so truncation here must raise.
    if pos + width > len(stream):
        raise StreamError(f"truncated property value (need {width} bytes)", offset=pos)
    return stream[pos:pos + width], pos + width


class ClockTable:
    """Millisecond round-clock lookup (`1837466c`), binary-searchable by
    stream offset. The clock counts DOWN, so the real per-tick region starts
    at the first occurrence of the maximum ms value seen anywhere in the
    stream - earlier coincidental byte matches (e.g. in the init/loadout
    region) are excluded from the lookup table."""

    def __init__(self, stream: bytes):
        entries = []
        for i in find_all(stream, CLOCK_PROP):
            # Type byte lives at i+4; the 4-byte value spans i+5..i+8
            # inclusive, so the stream must have length >= i + 9. This one
            # check covers the type-byte bounds too, since i+9 > len(stream)
            # implies i+4 could still be in bounds but the value bytes
            # would not be - and if the value region is in bounds, the type
            # byte position necessarily is too (it comes before it).
            if i + 9 > len(stream):
                continue
            if stream[i + 4] != 0x04:
                continue
            if full_form_handle(stream, i) is None and not is_continuation_form(stream, i):
                continue
            ms = int.from_bytes(stream[i + 5:i + 9], "little")
            entries.append((i, ms))
        if not entries:
            raise StreamError("no round-clock entries found in stream", offset=0)
        max_ms = max(ms for _, ms in entries)
        self.region_start = next(o for o, ms in entries if ms == max_ms)
        self._table = [(o, ms) for o, ms in entries if o >= self.region_start]

    def ms_at(self, offset: int) -> int | None:
        lo, hi = 0, len(self._table)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._table[mid][0] <= offset:
                lo = mid + 1
            else:
                hi = mid
        return self._table[lo - 1][1] if lo else None
