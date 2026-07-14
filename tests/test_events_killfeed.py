from recparser.events import RoundState, read_match_feedback
from recparser.header import Header
from recparser.stream import ByteReader

KILL_INDICATOR = bytes.fromhex("22d9133cba")


def s(txt):
    b = txt.encode()
    return bytes([len(b)]) + b


def kill_bytes(killer, victim, headshot):
    return (b"\x00" * 38            # Y9S1Update3+ leading skip
            + b"\x00"               # size == 0 -> kill branch
            + KILL_INDICATOR
            + s(killer)
            + b"\x00" * 15          # unknown block
            + s(victim)
            + b"\x00" * 56          # unknown block
            + (b"\x01" if headshot else b"\x00")
            + b"pad")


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
