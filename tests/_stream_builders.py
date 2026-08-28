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


BMA_TAG = bytes.fromhex("020070889858")


def _bma_payload(value: float, offset: int = 30) -> bytes:
    """A per-tick BMA bone-record payload (findings s5, s12) with a
    controllable float at `offset` bytes from the start of the tag, matching
    how extract_lean measures LEAN_LEFT_OFFSET."""
    body = bytearray(max(offset + 4, 40))
    body[:len(BMA_TAG)] = BMA_TAG
    struct.pack_into("<f", body, offset, value)
    return bytes(body)
