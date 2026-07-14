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


def test_defuser_plant_start_and_complete():
    st = _state()
    st.header.players = [HeaderPlayer(username="alice", team_index=0, dissect_id=b"\x01\x02\x03\x04")]
    # start: timer "44.00", skip 34, 4-byte dissect id
    read_defuser_timer(ByteReader(s("44.00") + b"\x00" * 34 + b"\x01\x02\x03\x04" + b"pad"), st)
    assert [x.type for x in st.match_feedback] == ["DefuserPlantStart"]
    # complete: timer "0.00"
    read_defuser_timer(ByteReader(s("0.00") + b"\x00" * 34 + b"\x01\x02\x03\x04" + b"pad"), st)
    assert [x.type for x in st.match_feedback] == [
        "DefuserPlantStart", "DefuserPlantStart", "DefuserPlantComplete",
    ]
    assert st.planted is True
    assert st.match_feedback[-1].username == "alice"


def test_defuser_complete_unresolved_id_falls_back_to_first_player():
    # Mirrors r6-dissect: lastDefuserPlayerIndex is a plain int (zero-value 0).
    # When no defuser-start event resolves a player id, a "0.00" complete event
    # attributes to Players[0] -- NOT the last player. (Regression: a -1 default
    # made Python index Players[-1], flipping the round winner. See time.go win
    # derivation, which reads this event's team.)
    st = _state()
    st.header.players = [
        HeaderPlayer(username="first", team_index=0, dissect_id=b"\x01\x02\x03\x04"),
        HeaderPlayer(username="last", team_index=1, dissect_id=b"\x05\x06\x07\x08"),
    ]
    # complete with an id that matches nobody (00 00 00 00)
    read_defuser_timer(ByteReader(s("0.00") + b"\x00" * 34 + b"\x00\x00\x00\x00" + b"pad"), st)
    assert [x.type for x in st.match_feedback] == ["DefuserPlantComplete"]
    assert st.match_feedback[-1].username == "first"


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
