import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.match_fields import field_scores, value_at  # noqa: E402


def _record(damage: int, time: float) -> bytes:
    # 5 junk bytes, u8 damage at +5, 3 junk, f32 time at +9
    return b"\x51\x52\x53\x54\x55" + bytes([damage]) + b"\x61\x62\x63" + struct.pack("<f", time)


def test_value_at_kinds():
    payload = struct.pack("<f", 2.5)
    assert value_at(payload, 0, "f32") == 2.5
    assert value_at(b"\x07", 0, "u8") == 7
    assert value_at(b"\x01\x02", 0, "u16") == 513
    assert value_at(b"\x01", 0, "u32") is None


def test_field_scores_finds_planted_fields():
    records = [_record(38, 134.2), _record(100, 12.5), _record(1, 99.0)]
    damage_scores = field_scores(records, [38, 100, 1], "u8")
    assert damage_scores[5] == 1.0
    time_scores = field_scores(records, [134.2, 12.5, 99.0], "f32", tol=0.001)
    assert time_scores[9] == 1.0


def test_field_scores_no_false_full_match_on_junk_offsets():
    records = [_record(38, 134.2), _record(100, 12.5), _record(1, 99.0)]
    scores = field_scores(records, [38, 100, 1], "u8")
    full = [o for o, s in scores.items() if s == 1.0]
    assert full == [5]
