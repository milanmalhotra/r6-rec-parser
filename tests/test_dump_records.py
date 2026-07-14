import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.dump_records import format_record, interpret_windows  # noqa: E402


def test_interpret_windows_decodes_known_float_and_ints():
    payload = struct.pack("<f", 1.5) + bytes([7, 0, 0, 0])
    ws = interpret_windows(payload)
    assert ws[0]["f32"] == 1.5
    assert ws[4]["u32"] == 7
    assert ws[0]["hex"] == "0000c03f"


def test_interpret_windows_slides_by_one_byte():
    ws = interpret_windows(bytes(6))
    assert [w["offset"] for w in ws] == [0, 1, 2]


def test_interpret_windows_signed():
    ws = interpret_windows((-2).to_bytes(4, "little", signed=True))
    assert ws[0]["i32"] == -2
    assert ws[0]["u32"] == 4294967294


def test_format_record_headers_and_rows():
    out = format_record("22d9133cba", 4096, struct.pack("<f", 134.2))
    assert "sig=22d9133cba" in out and "offset=4096" in out
    assert "134.2" in out
