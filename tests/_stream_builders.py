"""Shared synthetic byte-stream builders (issue #15): framed property packets,
clock records, and movement-section records/tails, used by test_positions.py,
test_round.py, and test_match.py alike. Not a test_*.py module itself, so
pytest never collects it as a test file."""
import struct

from recparser.movement import FC_UPDATE

CLOCK_PROP = bytes.fromhex("1837466c")
HANDLE = b"\x11\x22\x33\x44"


def _frame(seq: int, payload: bytes) -> bytes:
    inner = len(payload)
    return (seq.to_bytes(4, "little") + (inner + 0x11).to_bytes(4, "little")
            + b"\x00\x00\x00\x00\x04" + inner.to_bytes(4, "little") + payload)


def _clock_record(ms: int) -> bytes:
    return (b"\x23" + HANDLE + b"\x00\x00\x00\x00" + CLOCK_PROP
            + b"\x04" + ms.to_bytes(4, "little"))


def _rec(handle: bytes, payload: bytes) -> bytes:
    return handle + b"\x00\x00\x00\x00" + len(payload).to_bytes(4, "little") + payload


def _tail(counter: int) -> bytes:
    return counter.to_bytes(4, "little") + b"\x00" * 10


def _pos_payload(tag: bytes, x: float, y: float, z: float) -> bytes:
    return FC_UPDATE + tag + struct.pack("<fff", x, y, z)


LEAN_ANCHOR = bytes.fromhex("b7f1e0ca0000000024eac4db")


def _lean_payload(value: float) -> bytes:
    """A per-tick body-record payload carrying the signed lean float 12
    bytes before LEAN_ANCHOR (findings s15), padded like a real record."""
    body = bytearray(64)
    struct.pack_into("<f", body, 20, value)
    body[32:32 + len(LEAN_ANCHOR)] = LEAN_ANCHOR
    return bytes(body)


def _pitch_payload(value: float, lean: float = 0.0) -> bytes:
    """Same body record as _lean_payload, with the pitch float 16 bytes
    AFTER the anchor (findings s16). The word between them at anchor+12
    varies per match in real files, so it is filled with junk here."""
    body = bytearray(_lean_payload(lean))
    struct.pack_into("<I", body, 32 + len(LEAN_ANCHOR), 0x5DC5E600)
    struct.pack_into("<f", body, 32 + len(LEAN_ANCHOR) + 4, value)
    return bytes(body)
