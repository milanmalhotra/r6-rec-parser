from recparser.events import MatchUpdate, RoundState, read_defuser_timer, read_spawn, read_time
from recparser.header import Header, HeaderPlayer, Team
from recparser.stream import ByteReader


def _state(**kw):
    h = Header(teams=[Team(role="Attack"), Team(role="Defense")])
    return RoundState(header=h, **kw)


def u32(v):  # size byte + LE uint32
    return b"\xff" + v.to_bytes(4, "little")


def s(txt):  # length-prefixed string
    b = txt.encode()
    return bytes([len(b)]) + b


def test_read_time_formats_countdown():
    st = _state()
    read_time(ByteReader(u32(97) + b"pad"), st)
    assert st.time == 97.0
    assert st.time_raw == "1:37"


DEFUSER_SIG = bytes.fromhex("22a9c858d9")
HELD_ITEM_PROP = bytes.fromhex("27c08dca")
DEFUSER = b"\xaa\xbb\xcc\xdd"
DISABLER = b"\xa1\xb1\xc1\xd1"
ATTACKER_HANDLE = b"\x01\x02\x03\x04"
DEFENDER_HANDLE = b"\x05\x06\x07\x08"


def _entity(handle, prop, payload=b""):
    """23-form property header: 23 <entity:4> 00000000 <prop:4> <payload>."""
    return b"\x23" + handle + b"\x00" * 4 + prop + payload


def _held(holder, item):
    """1b-form held-item record: the planter link read_defuser_timer uses."""
    return (b"\x1b" + holder + b"\x00" * 4 + HELD_ITEM_PROP
            + item + b"\x00" * 4)


def _tick(entity, timer):
    """One defuser countdown tick on `entity`, preceded by the 23-form header
    that names it - the tick itself is a bare 22-form continuation."""
    header = _entity(entity, bytes.fromhex("e9a37feb"), b"\x04" + b"\x00" * 4)
    return header + DEFUSER_SIG + s(timer)


def _read_ticks(stream, st):
    """Drive read_defuser_timer over every defuser signature in `stream`, the
    way round.parse_round does. Padded because ByteReader raises on consuming
    the final byte, which parse_round catches as a benign end-of-stream."""
    stream += b"\x00" * 8
    start = 0
    while (i := stream.find(DEFUSER_SIG, start)) != -1:
        start = i + 1
        read_defuser_timer(ByteReader(stream, i + len(DEFUSER_SIG)), st)


def _roster(st):
    st.header.players = [
        HeaderPlayer(username="defender", team_index=1, handle=DEFENDER_HANDLE),
        HeaderPlayer(username="attacker", team_index=0, handle=ATTACKER_HANDLE),
    ]


def test_defuser_plant_names_the_player_holding_the_defuser():
    st = _state()
    _roster(st)
    stream = (_held(ATTACKER_HANDLE, DEFUSER) + _tick(DEFUSER, "6.986")
              + _tick(DEFUSER, "0.002"))
    _read_ticks(stream, st)
    assert [(x.type, x.username) for x in st.match_feedback] == [
        ("DefuserPlantComplete", "attacker"),
    ]
    assert st.planted is True


def test_defuser_mid_countdown_ticks_emit_nothing():
    # st.time is stale at these records, so no Start event is emitted from
    # them; only the completion is reported.
    st = _state()
    _roster(st)
    stream = (_held(ATTACKER_HANDLE, DEFUSER) + _tick(DEFUSER, "6.986")
              + _tick(DEFUSER, "3.500"))
    _read_ticks(stream, st)
    assert st.match_feedback == []


def test_defuser_plant_does_not_fall_back_to_players_zero():
    # Regression: the Go decode resolved no player at all, so every plant
    # was attributed to Players[0] - a defender in all 113 reference
    # rounds. An unresolvable record must name nobody instead.
    st = _state()
    _roster(st)
    _read_ticks(_tick(DEFUSER, "0.002"), st)
    assert st.match_feedback == []


def test_defuser_disable_is_a_separate_entity_and_player():
    st = _state()
    _roster(st)
    stream = (_held(ATTACKER_HANDLE, DEFUSER) + _tick(DEFUSER, "0.002")
              + _held(DEFENDER_HANDLE, DISABLER) + _tick(DISABLER, "0.001"))
    _read_ticks(stream, st)
    assert [(x.type, x.username) for x in st.match_feedback] == [
        ("DefuserPlantComplete", "attacker"),
        ("DefuserDisableComplete", "defender"),
    ]


def test_defuser_retransmitted_final_tick_is_not_a_second_event():
    # One corpus round retransmits its "0.002" tick 18KB later; the sticky
    # planted flag turned that duplicate into a phantom disable.
    st = _state()
    _roster(st)
    stream = (_held(ATTACKER_HANDLE, DEFUSER) + _tick(DEFUSER, "0.002")
              + b"\x00" * 64 + _tick(DEFUSER, "0.002"))
    _read_ticks(stream, st)
    assert [x.type for x in st.match_feedback] == ["DefuserPlantComplete"]


def test_defuser_empty_timer_is_not_a_tick():
    # The property is also written empty to mean "no channel running".
    st = _state()
    _roster(st)
    _read_ticks(_held(ATTACKER_HANDLE, DEFUSER) + _tick(DEFUSER, ""), st)
    assert st.match_feedback == []


def test_defuser_holder_who_dropped_it_is_not_the_planter():
    st = _state()
    _roster(st)
    stream = (_held(DEFENDER_HANDLE, DEFUSER)
              + _held(DEFENDER_HANDLE, b"\x99\x99\x99\x99")
              + _held(ATTACKER_HANDLE, DEFUSER) + _tick(DEFUSER, "0.002"))
    _read_ticks(stream, st)
    assert [(x.type, x.username) for x in st.match_feedback] == [
        ("DefuserPlantComplete", "attacker"),
    ]


def test_read_spawn_sets_site_and_defender_spawns():
    st = _state()
    st.header.players = [
        HeaderPlayer(username="atk", team_index=0),
        HeaderPlayer(username="def", team_index=1),
    ]
    loc = "2F Armory<br/>1F Kitchen"
    read_spawn(ByteReader(s(loc) + b"\x00" * 150 + b"\xfc\xc6\xa8\x60\x01" + b"pad"), st)
    assert st.header.site == "2F Armory, 1F Kitchen"
    assert st.header.players[1].spawn == "2F Armory, 1F Kitchen"
    assert st.header.players[0].spawn == ""


def test_read_spawn_ignores_non_site_strings():
    st = _state()
    read_spawn(ByteReader(s("Attacker Spawn East") + b"\x00" * 150 + b"\x00" * 5 + b"pad"), st)
    assert st.header.site == ""
