"""Semantics layer: time bridge, attribution, traces, deaths.
Synthetic fixtures only - real recordings live in the skipif integration
suite (tests/test_positions_integration.py)."""
import math
import struct

import pytest

from _stream_builders import (
    LEAN_ANCHOR, _clock_record, _frame, _lean_payload, _pitch_payload,
    _pos_payload, _rec, _tail,
)
from recparser.errors import StreamError
from recparser.events import MatchUpdate
from recparser.header import Header, HeaderPlayer
from recparser.movement import FC_UPDATE, walk_movement
from recparser.positions import (
    CLOCK_RESET_FLOOR_MS,
    TimeBridge, attribute_pawns, build_bridge, extract_lean, extract_pitch,
    extract_traces,
    read_positions, resample_trace,
)
from recparser.proplog import ClockTable

PAWN = b"\x12\x70\x00\xf0"
PAWN_A = b"\xbc\x4a\x06\xf0"
PAWN_B = b"\xe8\xd8\x06\xf0"


def test_bridge_interpolates_piecewise():
    b = TimeBridge([(100, 5000), (200, 4000), (400, 3900)])
    assert b.ms_at_frame(150) == pytest.approx(4500.0)
    assert b.ms_at_frame(300) == pytest.approx(3950.0)
    assert b.ms_at_frame(200) == pytest.approx(4000.0)


def test_bridge_clamps_at_ends():
    b = TimeBridge([(100, 5000), (200, 4000)])
    assert b.ms_at_frame(50) == pytest.approx(5000.0)
    assert b.ms_at_frame(999) == pytest.approx(4000.0)


def test_bridge_requires_two_pairs():
    with pytest.raises(StreamError):
        TimeBridge([(100, 5000)])


def test_bridge_dedupes_equal_seqs():
    b = TimeBridge([(100, 5000), (100, 4990), (200, 4000)])
    assert b.ms_at_frame(150) == pytest.approx(4500.0)


def test_build_bridge_filters_clock_reset_pairs():
    # frame 0 holds the max-ms clock (defines region_start); the ms<=1000
    # frame is the post-round-kill reset (findings, session 4) and must be
    # excluded or the mapping silently skews.
    stream = (_frame(99, _clock_record(180010))
              + _frame(110, _clock_record(179000))
              + _frame(120, _clock_record(178000))
              + _frame(130, _clock_record(500)))
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    assert bridge.ms_at_frame(115) == pytest.approx(178500.0)
    # the reset pair (130, 500) must not be in the table: clamp at 178000
    assert bridge.ms_at_frame(130) == pytest.approx(178000.0)


def test_build_bridge_includes_first_clock_frame():
    # region_start sits 26 bytes into its own frame (17-byte packet header +
    # 9-byte record preamble), not 17 (issue #13): a -17 scan start lands
    # mid-header and misses this frame's marker entirely, silently losing
    # the first (seq, ms) pair.
    stream = (_frame(99, _clock_record(180010))
              + _frame(110, _clock_record(179000)))
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    assert bridge.ms_at_frame(99) == pytest.approx(180010.0)


def test_bridge_exposes_end_ms():
    b = TimeBridge([(100, 5000), (200, 4000), (400, 3900)])
    assert b.end_ms == pytest.approx(3900.0)


def _binding(player_id: int, gap: bytes, handle: bytes) -> bytes:
    # [u64 player-id][2-5 flag bytes][pawn handle] (findings, session 4)
    return struct.pack("<Q", player_id) + gap + handle


def _header(*ids_names) -> Header:
    return Header(players=[HeaderPlayer(id=i, username=n) for i, n in ids_names])


def test_binding_records_attribute_both_players():
    stream = (b"\x00" * 40
              + _binding(1111, b"\x39\x04\x00", PAWN_A)
              + b"\x00" * 20
              + _binding(2222, b"\x01\x04", PAWN_B)
              + b"\x00" * 200)
    h = _header((1111, "alice"), (2222, "bob"))
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[])
    assert out == {PAWN_A: (0, "binding"), PAWN_B: (1, "binding")}


def test_recording_player_id_binds_when_roster_id_does_not():
    # alice's roster-declared id (PLACEHOLDER) has no binding record in the
    # stream at all, but her recording_player_id (REAL_ID) does - the needle
    # this task adds should resolve her via binding, same as any other id.
    PLACEHOLDER = 0x5859B42200000000
    REAL_ID = 4660
    stream = _binding(REAL_ID, b"\x39\x04\x00", PAWN_A) + b"\x00" * 200
    h = Header(players=[
        HeaderPlayer(id=PLACEHOLDER, username="alice", profile_id="prof-A"),
    ], recording_profile_id="prof-A", recording_player_id=REAL_ID)
    out = attribute_pawns(stream, h, [PAWN_A], strict=True, errors=[])
    assert out == {PAWN_A: (0, "binding")}


def test_recording_player_id_noop_when_profile_not_set():
    # header.recording_profile_id empty (older format / not captured): the
    # needle must never be added, even if recording_player_id is nonzero -
    # there is no reliable way to know which player it belongs to. Two
    # players/pawns, neither otherwise bindable, so single-remainder
    # elimination can't mask a missing-guard bug (with only one player left
    # over, elimination would resolve it regardless of whether the needle
    # was (wrongly) added - this shape forces the assertion to depend on
    # binding actually failing).
    stream = _binding(4660, b"\x39\x04\x00", PAWN_A) + b"\x00" * 200
    h = Header(players=[
        HeaderPlayer(id=0x5859B42200000000, username="alice"),
        HeaderPlayer(id=2222, username="bob"),
    ], recording_profile_id="", recording_player_id=4660)
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=False, errors=errors)
    assert out == {}
    assert len(errors) == 2


def test_extra_ids_by_idx_binds_fresh_pawn():
    PLACEHOLDER = 0x5859B42200000000
    ALT_ID = 7777
    stream = _binding(ALT_ID, b"\x39\x04\x00", PAWN_A) + b"\x00" * 200
    h = _header((PLACEHOLDER, "alice"))
    out = attribute_pawns(stream, h, [PAWN_A], strict=True, errors=[],
                          extra_ids_by_idx={0: {ALT_ID}})
    assert out == {PAWN_A: (0, "binding")}


def test_extra_ids_by_idx_never_overrides_roster_id():
    # ALT_ID collides with bob's OWN roster id. The roster-built id_needles
    # entry must win (setdefault) - the extra-ids pass must not steal bob's
    # needle and hand it to alice.
    ALT_ID = 2222   # == bob's roster id below
    stream = _binding(ALT_ID, b"\x01\x04", PAWN_B) + b"\x00" * 200
    h = _header((1111, "alice"), (2222, "bob"))
    out = attribute_pawns(stream, h, [PAWN_B], strict=True, errors=[],
                          extra_ids_by_idx={0: {ALT_ID}})
    assert out == {PAWN_B: (1, "binding")}   # bob, not alice


def test_gap_beyond_cap_rejected_then_elimination_resolves():
    # id sits 14 bytes before the handle: the session-5 false-positive shape.
    stream = (_binding(1111, b"\x39\x04\x00", PAWN_A)
              + struct.pack("<Q", 2222) + b"\x00" * 14 + PAWN_B
              + b"\x00" * 200)
    h = _header((1111, "alice"), (2222, "bob"))
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[])
    # bob's id (8 B) + 14 B of padding = 22 B before PAWN_B's handle, past
    # BINDING_WINDOW (16 B), so the id never even enters the search window
    # (not the BINDING_MAX_GAP check - see #14) and "binding" is rejected;
    # elimination saves it instead: one pawn left, one player left.
    assert out == {PAWN_A: (0, "binding"), PAWN_B: (1, "elimination")}


def test_unresolvable_leftovers_strict_raises_lenient_records():
    stream = _binding(1111, b"\x01\x04", PAWN_A) + b"\x00" * 200
    h = _header((1111, "alice"), (2222, "bob"), (3333, "carol"))
    extra = b"\x77\x88\x06\xf0"
    with pytest.raises(StreamError):
        attribute_pawns(stream, h, [PAWN_A, PAWN_B, extra], strict=True, errors=[])
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B, extra],
                          strict=False, errors=errors)
    assert out == {PAWN_A: (0, "binding")}
    assert len(errors) == 2  # two unattributed pawns


def test_duplicate_attribution_invalidated_not_guessed():
    # two pawns bind to the same id -> both invalidated; with only one
    # remaining player, elimination cannot resolve two pawns -> lenient
    # leaves both unattributed with errors.
    stream = (_binding(1111, b"\x01\x04", PAWN_A)
              + _binding(1111, b"\x01\x04", PAWN_B)
              + b"\x00" * 200)
    h = _header((1111, "alice"), (2222, "bob"))
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=False, errors=errors)
    assert out == {}
    assert len(errors) == 2
    with pytest.raises(StreamError):
        attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[])


def test_zero_player_ids_never_match():
    stream = _binding(0, b"\x01\x04", PAWN_A) + b"\x00" * 200
    h = _header((0, "ghost"), (2222, "bob"))
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A], strict=False, errors=errors)
    # id 0 is "absent", not a real id; PAWN_A can't bind, and elimination is
    # ambiguous (two players left for one pawn) -> unattributed.
    assert out == {}


def _yaw_payload(deg: float) -> bytes:
    half = math.radians(deg) / 2.0
    return FC_UPDATE + b"\xb8\x02" + struct.pack(
        "<ffff", 0.0, 0.0, math.sin(half), math.cos(half))


def test_extracts_position_keyframes_timestamped_by_group_frame():
    stream = (_rec(PAWN, _pos_payload(b"\xb0\x01", 95.88, -62.24, 4.2)) + _tail(100)
              + _rec(PAWN, _pos_payload(b"\xb8\x03", 96.0, -62.3, 4.2)) + _tail(105))
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 180000), (200, 179000)])
    pos, yaw = extract_traces(stream, groups, [PAWN], bridge)
    assert len(pos[PAWN]) == 2
    ms0, x0, y0, z0 = pos[PAWN][0]
    assert ms0 == pytest.approx(180000.0)
    assert (x0, y0, z0) == pytest.approx((95.88, -62.24, 4.2), abs=1e-4)
    assert pos[PAWN][1][0] == pytest.approx(179950.0)
    assert yaw[PAWN] == []


def test_extracts_yaw_degrees():
    stream = _rec(PAWN, _yaw_payload(88.0)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 5000), (200, 4000)])
    pos, yaw = extract_traces(stream, groups, [PAWN], bridge)
    assert pos[PAWN] == []
    assert len(yaw[PAWN]) == 1
    assert yaw[PAWN][0][1] == pytest.approx(88.0, abs=0.01)


def _sprint_yaw_payload(x: float, y: float, z: float, deg: float,
                        tail: bytes | None = None) -> bytes:
    # b803's trailing 16 bytes (payload[len-17:len-1]) carry a second
    # (0, 0, sin th/2, cos th/2) quaternion, populated only while the camera
    # moves during a sprint (findings s10) - the only yaw source b802 misses.
    half = math.radians(deg) / 2.0
    quat = tail or struct.pack("<ffff", 0.0, 0.0, math.sin(half), math.cos(half))
    return (FC_UPDATE + b"\xb8\x03" + struct.pack("<fff", x, y, z)
            + b"\x00" * 50 + quat + b"\x00")


def test_extracts_yaw_from_b803_tail_quaternion_during_sprint():
    stream = _rec(PAWN, _sprint_yaw_payload(10.0, 20.0, 4.2, 45.0)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 5000), (200, 4000)])
    pos, yaw = extract_traces(stream, groups, [PAWN], bridge)
    assert len(pos[PAWN]) == 1   # b803 still carries the position triple too
    assert len(yaw[PAWN]) == 1
    assert yaw[PAWN][0][1] == pytest.approx(45.0, abs=0.01)


def test_b803_tail_quaternion_rejects_non_unit_norm():
    # b001/b801 don't populate this slot reliably (findings s10); garbage
    # bytes in an unrelated record must never be misread as yaw.
    stream = (_rec(PAWN, _sprint_yaw_payload(1.0, 2.0, 3.0, 0.0,
                                             tail=b"\x01" * 16))
              + _tail(100))
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 5000), (200, 4000)])
    _, yaw = extract_traces(stream, groups, [PAWN], bridge)
    assert yaw[PAWN] == []


def test_non_finite_and_absurd_coords_skipped():
    stream = (_rec(PAWN, _pos_payload(b"\xb0\x01", float("nan"), 0.0, 0.0)) + _tail(100)
              + _rec(PAWN, _pos_payload(b"\xb0\x01", 5000.0, 0.0, 0.0)) + _tail(105)
              + _rec(PAWN, _pos_payload(b"\xb0\x01", 1.0, 2.0, 3.0)) + _tail(110))
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 5000), (200, 4000)])
    pos, _ = extract_traces(stream, groups, [PAWN], bridge)
    assert len(pos[PAWN]) == 1
    assert pos[PAWN][0][1] == pytest.approx(1.0)


def test_unknown_tags_and_foreign_handles_ignored():
    other = b"\x55\x66\x00\xf0"
    stream = (_rec(PAWN, FC_UPDATE + b"\x30\x06" + b"\x00" * 4)      # idle marker
              + _rec(other, _pos_payload(b"\xb0\x01", 9.0, 9.0, 9.0))  # not a pawn we asked for
              + _rec(PAWN, b"\x11\x22\x33\x44\x55\x66")               # non-FC-UPDATE payload
              + _tail(100))
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 5000), (200, 4000)])
    pos, yaw = extract_traces(stream, groups, [PAWN], bridge)
    assert pos[PAWN] == [] and yaw[PAWN] == []


def _lean_stream(values: list[float], gap_ms: float = 500.0):
    """One anchored body record per value, `gap_ms` apart."""
    parts = []
    for i, v in enumerate(values):
        parts.append(_rec(PAWN, _lean_payload(v)))
        parts.append(_tail(100 + i))
    stream = b"".join(parts)
    n = max(len(values) - 1, 1)
    bridge = TimeBridge([(100, 10000.0), (100 + n, 10000.0 - n * gap_ms)])
    return stream, bridge


def test_extract_lean_maps_the_three_values_to_sides():
    stream, bridge = _lean_stream([0.0, -90.0, 90.0, 0.0])
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert [side for _, side in lean[PAWN]] == [0, -1, 1, 0]
    assert [ms for ms, _ in lean[PAWN]] == [10000.0, 9500.0, 9000.0, 8500.0]


def test_extract_lean_switches_on_the_tick_with_no_hold_filter():
    stream, bridge = _lean_stream([0.0, 90.0, 0.0])
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert [side for _, side in lean[PAWN]] == [0, 1, 0]


def test_extract_lean_skips_an_unknown_value_instead_of_rounding_it():
    stream, bridge = _lean_stream([0.0, 45.0, -90.0])
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert [side for _, side in lean[PAWN]] == [0, -1]


def test_extract_lean_records_without_the_anchor_are_ignored():
    stream = _rec(PAWN, FC_UPDATE + b"\x30\x06" + b"\x00" * 40) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 10000.0), (200, 9000.0)])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert lean[PAWN] == []


def test_extract_lean_anchor_too_early_for_a_value_is_ignored():
    stream = _rec(PAWN, LEAN_ANCHOR + b"\x00" * 20) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 10000.0), (200, 9000.0)])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert lean[PAWN] == []


def test_extract_lean_foreign_handle_ignored():
    other = b"\x55\x66\x00\xf0"
    stream = _rec(other, _lean_payload(-90.0)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 10000.0), (200, 9000.0)])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert lean[PAWN] == []


PAWN_V = b"\x12\x70\x00\xf0"   # victim pawn
PAWN_S = b"\x34\x70\x00\xf0"   # survivor pawn


def _build_round_stream(extra_per_tick: bytes = b"") -> bytes:
    """Synthetic full stream: binding region, 600-tick movement section
    (victim's keyframes stop at tick 400 = the death), then a property
    region of framed clock packets sharing the counters' sequence space.
    `extra_per_tick` is appended inside every tick group (Task 9a phantoms)."""
    parts = [
        struct.pack("<Q", 1111) + b"\x39\x04\x00" + PAWN_V,
        struct.pack("<Q", 2222) + b"\x01\x04" + PAWN_S,
    ]
    for i in range(600):
        if i < 400:
            parts.append(_rec(PAWN_V, _pos_payload(b"\xb0\x01",
                                                   90.0 + 0.01 * i, -60.0, 4.2)))
        else:
            parts.append(_rec(PAWN_V, FC_UPDATE + b"\x30\x06" + b"\x00" * 4))
        parts.append(_rec(PAWN_S, _pos_payload(b"\xb0\x01",
                                               50.0, 30.0 + 0.01 * i, -0.2)))
        parts.append(extra_per_tick)
        parts.append(_tail(100 + 5 * i))
    # property region: seq 99 carries max ms (defines region_start), then a
    # dense (seq, ms) table over the same 100..3100 sequence range:
    # ms = 180000 - (seq - 100) * 10
    parts.append(_frame(99, _clock_record(180010)))
    for seq in range(100, 3101, 10):
        parts.append(_frame(seq, _clock_record(180000 - (seq - 100) * 10)))
    return b"".join(parts)


def _round_header() -> Header:
    return _header((1111, "alice"), (2222, "bob"))


def _kill_feed() -> list[MatchUpdate]:
    # victim's last keyframe: tick 399, counter 2095, ms 160050 -> 160.05 s
    return [MatchUpdate(type="Kill", username="bob", target="alice",
                        time_in_seconds=160.0)]


def test_read_positions_end_to_end():
    stream = _build_round_stream()
    errors: list[dict] = []
    out = read_positions(stream, _round_header(), _kill_feed(),
                         strict=True, errors=errors)
    assert errors == []
    by_name = {pp.username: pp for pp in out}
    assert set(by_name) == {"alice", "bob"}
    alice, bob = by_name["alice"], by_name["bob"]
    assert alice.attribution == "binding" and bob.attribution == "binding"
    # alice: 400 keyframes, t counts down from 180.0
    assert len(alice.trace) == 400
    assert alice.trace[0][0] == pytest.approx(180.0, abs=0.01)
    assert alice.trace[0][1] == pytest.approx(90.0, abs=0.01)
    assert alice.trace[-1][0] == pytest.approx(160.05, abs=0.01)
    # death: last keyframe within tolerance of the kill time
    assert alice.death is not None
    assert alice.death["timeSecs"] == pytest.approx(160.0)
    assert alice.death["x"] == pytest.approx(93.99, abs=0.01)
    assert alice.death["z"] == pytest.approx(4.2, abs=0.01)
    # bob survives: 600 keyframes, no death
    assert len(bob.trace) == 600
    assert bob.death is None


def test_read_positions_includes_lean():
    # Reuses the single-pawn round-stream builder with an anchored body
    # record injected via extra_per_tick, leaning right the whole stream.
    extra = _rec(PAWN_V, _lean_payload(90.0))
    stream = _build_round_stream(extra_per_tick=extra)
    header = _round_header()
    pp = read_positions(stream, header, [], strict=False, errors=[])
    victim = next(p for p in pp if p.username == "alice")
    assert victim.lean
    assert all(side == 1 for _, side in victim.lean)


def test_read_positions_sets_the_pawn_handle():
    stream = _build_round_stream()
    out = read_positions(stream, _round_header(), _kill_feed(),
                         strict=True, errors=[])
    assert out
    assert all(len(p.pawn) == 4 for p in out)
    # the two players resolve to the two distinct pawn handles
    assert {p.pawn for p in out} == {PAWN_V, PAWN_S}


def test_read_positions_threads_bridge_end_s(monkeypatch):
    import recparser.positions as positions_mod
    captured = {}
    orig = positions_mod.attribute_pawns

    def spy(*args, **kwargs):
        captured.update(kwargs)
        return orig(*args, **kwargs)

    monkeypatch.setattr(positions_mod, "attribute_pawns", spy)
    stream = _build_round_stream()
    read_positions(stream, _round_header(), _kill_feed(), strict=True, errors=[])
    # end of this stream's clock table: seq 3100 -> ms 180000-(3100-100)*10=150000
    assert captured["bridge_end_s"] == pytest.approx(150.0)


def test_death_null_when_no_keyframe_within_tolerance():
    stream = _build_round_stream()
    # kill logged long after alice's trace stopped (160.05 - 150.0 > 2 s)
    feed = [MatchUpdate(type="Kill", username="bob", target="alice",
                        time_in_seconds=150.0)]
    errors: list[dict] = []
    out = read_positions(stream, _round_header(), feed,
                         strict=True, errors=errors)
    alice = next(pp for pp in out if pp.username == "alice")
    assert alice.death is None
    assert any("death" in e["error"] for e in errors)


def test_elimination_attribution_flagged():
    # strip bob's binding record (bytes 15..29 of the stream head)
    stream = _build_round_stream()
    stream = stream[:15] + b"\x00" * 14 + stream[29:]
    out = read_positions(stream, _round_header(), [], strict=True, errors=[])
    by_name = {pp.username: pp for pp in out}
    assert by_name["alice"].attribution == "binding"
    assert by_name["bob"].attribution == "elimination"


def test_no_pawns_raises_stream_error():
    # property region only - a walkable movement section never forms
    parts = [_frame(99, _clock_record(180010))]
    for seq in range(100, 200, 10):
        parts.append(_frame(seq, _clock_record(180000 - (seq - 100) * 10)))
    stream = b"".join(parts)
    with pytest.raises(StreamError):
        read_positions(stream, _round_header(), [], strict=False, errors=[])


# --- Task 8: fixed-rate resampling -----------------------------------------


def test_resample_interpolates_within_movement():
    trace = [(10.0, 0.0, 0.0, 4.2), (9.9, 1.0, 0.0, 4.2), (9.8, 2.0, 0.0, 4.2)]
    out = resample_trace(trace, 20.0)   # step 0.05 s
    t_x = {t: x for t, x, _, _ in out}
    assert t_x[10.0] == pytest.approx(0.0)
    assert t_x[9.95] == pytest.approx(0.5, abs=0.01)
    assert t_x[9.8] == pytest.approx(2.0)


def test_resample_holds_across_silent_gaps():
    # keyframes stop at 9.8 (player stationary) and resume at 5.0:
    # interpolating would invent a glide; the position must HOLD.
    trace = [(10.0, 0.0, 0.0, 4.2), (9.8, 2.0, 0.0, 4.2), (5.0, 2.0, 5.0, 4.2)]
    out = resample_trace(trace, 10.0)
    t_map = {t: (x, y) for t, x, y, _ in out}
    assert t_map[7.0] == (pytest.approx(2.0), pytest.approx(0.0))
    assert t_map[5.1] == (pytest.approx(2.0), pytest.approx(0.0))


def test_resample_short_or_disabled_returns_copy():
    trace = [(10.0, 1.0, 2.0, 3.0)]
    assert resample_trace(trace, 4.0) == trace
    assert resample_trace([], 4.0) == []


def test_read_positions_sample_hz_wired():
    stream = _build_round_stream()
    out = read_positions(stream, _round_header(), [], strict=True, errors=[],
                         sample_hz=1.0)
    bob = next(pp for pp in out if pp.username == "bob")
    # 600 raw keyframes over ~30 s resample down to ~30 points at 1 Hz
    assert len(bob.trace) < 40
    dts = [round(a[0] - b[0], 3) for a, b in zip(bob.trace, bob.trace[1:])]
    assert all(dt == pytest.approx(1.0) for dt in dts)


# --- Task 9a: phantom-pawn filter + death-time attribution ------------------

PAWN_PHANTOM = b"\x56\x70\x00\xf0"
# Observed anonymized placeholder id (2026-07-20 diagnostic: shared by 4 of 5
# Border-R01 enemy players; low 32 bits zeroed).
DUP_ID = 0x5859B42200000000
PAWN_D1 = b"\x9a\x70\x00\xf0"
PAWN_D2 = b"\xbc\x70\x00\xf0"


def test_phantom_pawns_filtered():
    # A handle with b-family tags but ZERO valid xyz keyframes is a
    # non-player trackable (2026-07-20 Border/Calypso diagnostic). It must
    # vanish silently - no output entry, no error, no attribution damage.
    stream = _build_round_stream(
        extra_per_tick=_rec(PAWN_PHANTOM, FC_UPDATE + b"\xb0\x01"))
    errors: list[dict] = []
    out = read_positions(stream, _round_header(), _kill_feed(),
                         strict=True, errors=errors)
    assert errors == []
    by_name = {pp.username: pp for pp in out}
    assert set(by_name) == {"alice", "bob"}
    assert by_name["alice"].attribution == "binding"
    assert by_name["bob"].attribution == "binding"


def _build_dup_id_stream() -> bytes:
    """Anonymized-roster shape: BOTH binding records carry the same
    placeholder id, so binding attribution collapses to a duplicate and
    both pawns are invalidated. D1's keyframes stop at tick 400 (last at
    160.05 s), D2's at tick 200 (last at 170.05 s)."""
    parts = [
        struct.pack("<Q", DUP_ID) + b"\x39\x04\x00" + PAWN_D1,
        struct.pack("<Q", DUP_ID) + b"\x01\x04" + PAWN_D2,
    ]
    for i in range(600):
        if i < 400:
            parts.append(_rec(PAWN_D1, _pos_payload(b"\xb0\x01",
                                                    90.0 + 0.01 * i, -60.0, 4.2)))
        else:
            parts.append(_rec(PAWN_D1, FC_UPDATE + b"\x30\x06" + b"\x00" * 4))
        if i < 200:
            parts.append(_rec(PAWN_D2, _pos_payload(b"\xb0\x01",
                                                    50.0, 30.0 + 0.01 * i, -0.2)))
        else:
            parts.append(_rec(PAWN_D2, FC_UPDATE + b"\x30\x06" + b"\x00" * 4))
        parts.append(_tail(100 + 5 * i))
    parts.append(_frame(99, _clock_record(180010)))
    for seq in range(100, 3101, 10):
        parts.append(_frame(seq, _clock_record(180000 - (seq - 100) * 10)))
    return b"".join(parts)


def test_death_time_attribution_unique_match():
    # End-to-end: dup-id roster (binding impossible), two pawns whose traces
    # end near two DISTINCT kill-feed times -> both resolve via death-time.
    stream = _build_dup_id_stream()
    header = _header((DUP_ID, "carol"), (DUP_ID, "dave"))
    feed = [MatchUpdate(type="Kill", username="x", target="carol",
                        time_in_seconds=160.0),
            MatchUpdate(type="Kill", username="x", target="dave",
                        time_in_seconds=170.0)]
    errors: list[dict] = []
    out = read_positions(stream, header, feed, strict=True, errors=errors)
    assert errors == []
    by_name = {pp.username: pp for pp in out}
    assert set(by_name) == {"carol", "dave"}
    assert by_name["carol"].attribution == "death-time"
    assert by_name["dave"].attribution == "death-time"
    assert len(by_name["carol"].trace) == 400
    assert len(by_name["dave"].trace) == 200
    assert by_name["carol"].death is not None
    assert by_name["carol"].death["timeSecs"] == pytest.approx(160.0)
    assert by_name["dave"].death is not None
    assert by_name["dave"].death["timeSecs"] == pytest.approx(170.0)


def test_read_positions_extra_ids_by_username_resolves_by_round():
    # carol's roster id this round is the anonymized DUP_ID (binding
    # impossible, shared with dave - see _build_dup_id_stream), but her
    # stream ALSO carries a binding record for her real id from another
    # round, which extra_ids_by_username surfaces here.
    REAL_CAROL_ID = 9999
    stream = (struct.pack("<Q", REAL_CAROL_ID) + b"\x39\x04\x00" + PAWN_D1
              + _build_dup_id_stream())
    header = _header((DUP_ID, "carol"), (DUP_ID, "dave"))
    errors: list[dict] = []
    out = read_positions(stream, header, [], strict=True, errors=errors,
                         extra_ids_by_username={"carol": {REAL_CAROL_ID}})
    by_name = {pp.username: pp for pp in out}
    assert by_name["carol"].attribution == "binding"


def test_death_time_ambiguous_not_guessed():
    # Both kill times are within tolerance of BOTH trace ends: no
    # bidirectionally-unique edge exists, so nothing may be matched.
    stream = b"\x00" * 200   # no binding records anywhere
    h = _header((DUP_ID, "carol"), (DUP_ID, "dave"))
    death = {0: 150.0, 1: 150.5}
    ends = {PAWN_A: 150.1, PAWN_B: 150.4}
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=False,
                          errors=errors, death_s_by_player=death,
                          trace_end_s=ends)
    assert out == {}
    assert len(errors) == 2
    with pytest.raises(StreamError):
        attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[],
                        death_s_by_player=death, trace_end_s=ends)


def test_death_time_then_elimination():
    # Stationary-victim shape (Border R01 5th player): D2's trace ends 3.3 s
    # before the kill -> deliberately NOT death-time matched; after D1
    # resolves uniquely, single-remainder elimination picks D2 up.
    stream = b"\x00" * 200
    h = _header((DUP_ID, "carol"), (DUP_ID, "dave"))
    death = {0: 150.0, 1: 70.0}
    ends = {PAWN_A: 150.1, PAWN_B: 66.7}
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True,
                          errors=errors, death_s_by_player=death,
                          trace_end_s=ends)
    assert out == {PAWN_A: (0, "death-time"), PAWN_B: (1, "elimination")}
    assert errors == []


def test_death_time_gate_rejects_round_end_coincidence():
    # Reproduces issue #11's false-positive shape: alice's TRUE pawn (PAWN_A)
    # stopped early (stationary before death, 4 s short - outside tolerance
    # either way), so she is legitimately unmatched on her own pawn. An
    # unrelated SURVIVING player's pawn (PAWN_B, frank) naturally stops
    # tracking near round end (51.9 s) - which, without the gate, coincidentally
    # falls within DEATH_TOLERANCE_S of alice's much-earlier death (50.0 s) and
    # gets accepted as a confident but wrong "death-time" match. The gate must
    # reject it: PAWN_B's trace-end is near round_end_s (53.0, from bridge_end_s)
    # while alice's own death (50.0) is not.
    stream = b"\x00" * 200   # no binding records anywhere
    h = _header((1111, "alice"), (2222, "frank"))
    death = {0: 50.0}   # only alice died; frank survives (never in this dict)
    ends = {PAWN_A: 46.0, PAWN_B: 51.9}
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=False,
                          errors=errors, death_s_by_player=death,
                          trace_end_s=ends, bridge_end_s=53.0)
    # Neither pawn is attributed: PAWN_B's edge is gated out (round-end
    # coincidence), PAWN_A never matched (outside tolerance either way), and
    # elimination cannot resolve 2 leftover pawns against 2 leftover players.
    assert out == {}
    assert len(errors) == 2


def test_death_time_gate_allows_genuine_round_ending_death():
    # Regression guard: when the death itself genuinely IS near round end
    # (alice is the round-deciding kill, her own pawn's trace naturally stops
    # right there too), the gate must NOT reject the match.
    stream = b"\x00" * 200
    h = _header((1111, "alice"),)
    death = {0: 170.0}
    ends = {PAWN_A: 170.05}
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A], strict=True, errors=errors,
                          death_s_by_player=death, trace_end_s=ends,
                          bridge_end_s=170.1)
    assert out == {PAWN_A: (0, "death-time")}
    assert errors == []


def test_attribute_pawns_defaults_unchanged():
    # Guard: calling WITHOUT the new kwargs behaves exactly like Task 5.
    stream = (b"\x00" * 40
              + _binding(1111, b"\x39\x04\x00", PAWN_A)
              + b"\x00" * 20
              + _binding(2222, b"\x01\x04", PAWN_B)
              + b"\x00" * 200)
    h = _header((1111, "alice"), (2222, "bob"))
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[])
    assert out == {PAWN_A: (0, "binding"), PAWN_B: (1, "binding")}
    # No bindings + two leftovers each side: no elimination, honest errors.
    errors: list[dict] = []
    out = attribute_pawns(b"\x00" * 200, h, [PAWN_A, PAWN_B],
                          strict=False, errors=errors)
    assert out == {}
    assert len(errors) == 2


def _pitch_stream(values: list[float], gap_ms: float = 500.0):
    """One anchored body record per pitch value, `gap_ms` apart."""
    parts = []
    for i, v in enumerate(values):
        parts.append(_rec(PAWN, _pitch_payload(v)))
        parts.append(_tail(100 + i))
    stream = b"".join(parts)
    n = max(len(values) - 1, 1)
    bridge = TimeBridge([(100, 10000.0), (100 + n, 10000.0 - n * gap_ms)])
    return stream, bridge


def test_extract_pitch_reads_degrees_positive_up():
    stream, bridge = _pitch_stream([0.0, 75.0, -75.0, 12.5])
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    pitch = extract_pitch(stream, groups, [PAWN], bridge)
    assert [round(d, 2) for _, d in pitch[PAWN]] == [0.0, 75.0, -75.0, 12.5]
    assert [ms for ms, _ in pitch[PAWN]] == [10000.0, 9500.0, 9000.0, 8500.0]


def test_extract_pitch_skips_a_value_outside_the_engine_clamp():
    # beyond +-75 the site is not carrying a pitch; dropping beats clamping,
    # which would invent an angle the file never recorded
    stream, bridge = _pitch_stream([0.0, 130.0, -75.0])
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    pitch = extract_pitch(stream, groups, [PAWN], bridge)
    assert [round(d, 2) for _, d in pitch[PAWN]] == [0.0, -75.0]


def test_extract_pitch_accepts_the_measured_clamp_overshoot():
    stream, bridge = _pitch_stream([75.0001, -75.0001])
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    pitch = extract_pitch(stream, groups, [PAWN], bridge)
    assert len(pitch[PAWN]) == 2


def test_extract_pitch_is_located_by_anchor_not_by_offset():
    # same value at two different record shapes: a fixed-offset read would
    # find it in only one of them (findings s16, why session 11 missed it)
    short = _rec(PAWN, _pitch_payload(40.0))
    long_body = bytearray(_pitch_payload(40.0))
    long_body[0:0] = bytes(24)        # shift the whole record
    parts = [short, _tail(100), _rec(PAWN, bytes(long_body)), _tail(101)]
    stream = b"".join(parts)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 10000.0), (101, 9500.0)])
    pitch = extract_pitch(stream, groups, [PAWN], bridge)
    assert [round(d, 2) for _, d in pitch[PAWN]] == [40.0, 40.0]


def test_extract_pitch_records_without_the_anchor_are_ignored():
    stream = _rec(PAWN, FC_UPDATE + bytes([0x30, 0x06]) + bytes(40)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 10000.0), (200, 9000.0)])
    pitch = extract_pitch(stream, groups, [PAWN], bridge)
    assert pitch[PAWN] == []


def test_extract_pitch_anchor_too_late_for_a_value_is_ignored():
    body = bytearray(48)
    body[36:36 + len(LEAN_ANCHOR)] = LEAN_ANCHOR   # anchor+16 runs past the end
    stream = _rec(PAWN, bytes(body)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 10000.0), (200, 9000.0)])
    pitch = extract_pitch(stream, groups, [PAWN], bridge)
    assert pitch[PAWN] == []


def test_extract_pitch_and_lean_read_the_same_record_independently():
    stream = _rec(PAWN, _pitch_payload(30.0, lean=-90.0)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 10000.0), (200, 9000.0)])
    assert [s for _, s in extract_lean(stream, groups, [PAWN], bridge)[PAWN]] == [-1]
    assert [round(d, 2) for _, d in extract_pitch(stream, groups, [PAWN], bridge)[PAWN]] == [30.0]
