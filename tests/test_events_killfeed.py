from recparser.events import RoundState, read_match_feedback
from recparser.header import Header
from recparser.stream import ByteReader

KILL_INDICATOR = bytes.fromhex("22d9133cba")


def s(txt):
    b = txt.encode()
    return bytes([len(b)]) + b


def kill_bytes(killer, victim, headshot, tail=b"pad"):
    return (b"\x00" * 38            # Y9S1Update3+ leading skip
            + b"\x00"               # size == 0 -> kill branch
            + KILL_INDICATOR
            + s(killer)
            + b"\x00" * 15          # unknown block
            + s(victim)
            + b"\x00" * 56          # unknown block
            + (b"\x01" if headshot else b"\x00")
            + tail)


CAUSE = "f86cdd65"
_WIDTHS = {0x01: 1, 0x04: 4, 0x08: 8}


def prop(hash_hex, type_byte, value):
    """One `22 <hash4> <type> <value>` tail prop."""
    return (b"\x22" + bytes.fromhex(hash_hex) + bytes([type_byte])
            + value.to_bytes(_WIDTHS[type_byte], "little"))


def _state():
    return RoundState(header=Header(), time=143.0, time_raw="2:23")


def test_kill_with_headshot():
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", True)), st)
    (u,) = st.match_feedback
    assert (u.type, u.username, u.target, u.headshot) == ("Kill", "alice", "bob", True)
    assert (u.time, u.time_in_seconds) == ("2:23", 143.0)


def test_kill_without_headshot():
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False)), st)
    assert st.match_feedback[0].headshot is False


def test_duplicate_kills_dropped():
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False)), st)
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", True)), st)
    assert len(st.match_feedback) == 1


def test_empty_killer_with_target_is_death():
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("", "bob", False)), st)
    (u,) = st.match_feedback
    assert (u.type, u.username, u.target) == ("Death", "bob", "")


def test_empty_killer_and_target_ignored():
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("", "", False)), st)
    assert st.match_feedback == []


def test_wrong_kill_indicator_ignored():
    st = _state()
    data = b"\x00" * 38 + b"\x00" + b"\xde\xad\xbe\xef\x00" + s("x") + b"pad" * 40
    read_match_feedback(ByteReader(data), st)
    assert st.match_feedback == []


def test_nonzero_size_ignored_on_modern_versions():
    st = _state()
    data = b"\x00" * 38 + b"\x0a" + b"whatever--" + b"pad"
    read_match_feedback(ByteReader(data), st)
    assert st.match_feedback == []


def test_cause_id_first_in_chain():
    tail = prop(CAUSE, 0x08, 44316587837) + b"\xff"
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    assert st.match_feedback[0].cause_id == 44316587837


def test_cause_id_after_other_props():
    tail = (prop("c35ba44e", 0x01, 1)
            + prop("8da83dd1", 0x04, 2)
            + prop(CAUSE, 0x08, 3099101909)
            + b"\xff")
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", True, tail)), st)
    assert st.match_feedback[0].cause_id == 3099101909


def test_walk_stops_at_non_tlv_tag():
    # A cause prop sitting behind a byte that is not 0x22 must NOT be reached:
    # the chain has ended, and anything past it belongs to another record.
    tail = b"\x99" + prop(CAUSE, 0x08, 44316587837)
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    assert st.match_feedback[0].cause_id == 0


def test_unknown_type_byte_stops_the_walk():
    # Unrecognised TLV type: the walk must stop rather than guess a width and
    # desynchronise. The cause prop behind it must NOT be reached.
    tail = (b"\x22" + bytes.fromhex(CAUSE) + b"\x07" + b"\x01"
            + prop(CAUSE, 0x08, 44316587837) + b"\xff")
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    (u,) = st.match_feedback
    assert u.cause_id == 0
    assert (u.type, u.username, u.target, u.headshot) == ("Kill", "alice", "bob", False)


def test_chain_without_cause_prop():
    tail = prop("be1f97ea", 0x01, 1) + prop("903ebf37", 0x04, 1) + b"\xff"
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    assert st.match_feedback[0].cause_id == 0


def test_truncated_tail_keeps_the_kill():
    # Value bytes run off the end of the stream mid-prop. The kill event must
    # survive intact - cause is additive and must never be destructive.
    tail = b"\x22" + bytes.fromhex(CAUSE) + b"\x08" + b"\x01\x02"
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    (u,) = st.match_feedback
    assert u.cause_id == 0
    assert (u.type, u.username, u.target, u.headshot) == ("Kill", "alice", "bob", False)


def test_prop_ceiling_bounds_the_walk():
    tail = prop("00000000", 0x01, 1) * 40 + prop(CAUSE, 0x08, 999) + b"\xff"
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    assert st.match_feedback[0].cause_id == 0


def test_dedup_keeps_first_records_cause():
    st = _state()
    for value in (111, 222):
        read_match_feedback(
            ByteReader(kill_bytes("alice", "bob", False,
                                  prop(CAUSE, 0x08, value) + b"\xff")), st)
    (u,) = st.match_feedback
    assert u.cause_id == 111
