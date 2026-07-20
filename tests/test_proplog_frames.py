"""Live-region packet framing: [seq u32][len u32][00 00 00 00 04]
[innerlen u32 == len - 0x11][payload]. Findings: phase-2 session 10 framing,
promoted to product code for the phase-3 time bridge."""
from recparser.proplog import PacketFrame, iter_packet_frames


def _frame(seq: int, payload: bytes) -> bytes:
    inner = len(payload)
    return (seq.to_bytes(4, "little") + (inner + 0x11).to_bytes(4, "little")
            + b"\x00\x00\x00\x00\x04" + inner.to_bytes(4, "little") + payload)


def test_yields_frames_with_correct_fields():
    stream = _frame(152, b"AAAA") + _frame(153, b"BBBBBB")
    frames = list(iter_packet_frames(stream, 0, len(stream)))
    assert [f.seq for f in frames] == [152, 153]
    assert frames[0].offset == 0
    assert frames[0].payload_start == 17
    assert frames[0].payload_len == 4
    assert frames[1].offset == 17 + 4
    assert frames[1].payload_len == 6


def test_skips_junk_between_frames():
    stream = b"\x99" * 23 + _frame(500, b"XY")
    frames = list(iter_packet_frames(stream, 0, len(stream)))
    assert len(frames) == 1
    assert frames[0].seq == 500
    assert frames[0].offset == 23


def test_rejects_bad_innerlen_relationship():
    good = _frame(1, b"ZZ")
    # corrupt the innerlen so length - innerlen != 0x11
    bad = bytearray(good)
    bad[13] = 99
    frames = list(iter_packet_frames(bytes(bad), 0, len(bad)))
    assert frames == []


def test_rejects_frame_whose_payload_runs_past_end():
    stream = _frame(7, b"PPPP")
    # truncate the last payload byte; the frame must not be yielded
    frames = list(iter_packet_frames(stream[:-1], 0, len(stream) - 1))
    assert frames == []


def test_start_clamped_to_zero():
    stream = _frame(9, b"QQ")
    frames = list(iter_packet_frames(stream, -17, len(stream)))
    assert [f.seq for f in frames] == [9]


def test_end_clamped_to_stream_length():
    # end inflated past the real stream length (issue #16): without clamping
    # end to len(stream), the bounds check `i + 17 + innerlen <= end` would
    # pass against the inflated end and yield a frame whose payload actually
    # runs past real data - bytes-slicing would silently clip it instead of
    # this ever-fabricate guarantee catching it.
    stream = _frame(7, b"PPPP")[:-1]   # truncate the last payload byte
    frames = list(iter_packet_frames(stream, 0, len(stream) + 100))
    assert frames == []
