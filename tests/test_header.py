import os
from pathlib import Path

import pytest

from recparser.container import read_header_magic
from recparser.errors import InvalidRecFile, UnsupportedVersion
from recparser.header import (
    Header,
    HeaderPlayer,
    player_index_by_dissect_id,
    player_index_by_username,
    read_header,
    read_header_string,
)
from recparser.stream import ByteReader

SAMPLE = Path(os.environ.get(
    "REC_SAMPLE",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"
    r"\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec",
))

SEP = b"\x00" * 7


def hstr(s: str) -> bytes:
    b = s.encode()
    return bytes([len(b)]) + SEP + b


def props(*pairs: tuple[str, str]) -> bytes:
    return b"".join(hstr(k) + hstr(v) for k, v in pairs)


BASE = [
    ("version", "Y11S2_Alpha04"), ("code", "9769907"),
    ("datetime", "2026-07-11-19-41-15"), ("matchtype", "1"),
    ("worldid", "407987100456"), ("recordingplayerid", "42"),
    ("recordingprofileid", "prof-uuid"), ("additionaltags", ""),
    ("gamemodeid", "400168582901"), ("roundspermatch", "4"),
    ("roundspermatchovertime", "3"), ("roundnumber", "1"),
    ("overtimeroundnumber", "0"), ("teamname0", "YOUR TEAM"),
    ("teamname1", "ENEMY TEAM"), ("gmsetting", "180"),
    ("id", "match-uuid"), ("playlistcategory", "22"),
]


def test_read_header_string():
    r = ByteReader(hstr("hello") + b"tail")
    assert read_header_string(r) == "hello"


def test_read_header_string_rejects_bad_separator():
    r = ByteReader(b"\x03\x01\x00\x00\x00\x00\x00\x00abc")
    with pytest.raises(InvalidRecFile):
        read_header_string(r)


def _full(player_keys=(), tail=(("startingteamscore0", "0"), ("startingteamscore1", "1"),
                              ("teamscore0", "1"), ("teamscore1", "1"))):
    # NOTE: startingteamscore MUST precede teamscore1 — the header loop
    # terminates the moment teamscore1 lands in props (real files order it so).
    return props(*BASE, *player_keys, *tail) + b"\xff"  # trailing byte so EOS isn't hit


def test_header_scalars():
    h = read_header(ByteReader(_full()))
    assert h.code_version == 9769907
    assert h.map_id == 407987100456
    assert h.match_id == "match-uuid"
    assert h.playlist_category == 22
    assert h.timestamp.strftime("%Y-%m-%dT%H:%M:%SZ") == "2026-07-11T19:41:15Z"
    assert [t.score for t in h.teams] == [1, 1]
    assert [t.starting_score for t in h.teams] == [0, 1]
    assert h.gm_settings == [180]


def test_player_block_and_props_fallthrough():
    # teamscore arrives while a player block is open: unknown player keys must
    # fall through to global props (this terminates the loop) and the open
    # player block is dropped — both mirror header.go:341.
    player = [("playerid", "111"), ("playername", "alice"), ("team", "1"),
              ("heroname", "5"), ("alliance", "3"), ("roleimage", "9"),
              ("rolename", "ACE"), ("roleportrait", "7")]
    h = read_header(ByteReader(props(*BASE, *player,
                                     ("startingteamscore0", "1"),
                                     ("startingteamscore1", "0"),
                                     ("teamscore0", "2"), ("teamscore1", "0")) + b"\xff"))
    assert h.players == []          # open block dropped, like Go
    assert h.teams[0].score == 2    # fallthrough landed in props


def test_closed_player_block_is_kept():
    # A second 'playerid' closes the previous player.
    two = [("playerid", "111"), ("playername", "alice"), ("team", "0"),
           ("playerid", "222"), ("playername", "bob"), ("team", "1")]
    h = read_header(ByteReader(_full(player_keys=two)))
    # In BASE, the 'id' key appears BEFORE the player block, so bob's block
    # stays open and is dropped at loop end, while alice's was closed by
    # bob's 'playerid' — Go-faithful asymmetry.
    assert [p.username for p in h.players] == ["alice"]
    assert h.players[0].id == 111 and h.players[0].team_index == 0


def test_old_version_rejected():
    old = [(k, v) if k != "code" else ("code", "8111697") for k, v in BASE]
    with pytest.raises(UnsupportedVersion):
        read_header(ByteReader(props(*old, ("startingteamscore0", "0"),
                                     ("startingteamscore1", "0"),
                                     ("teamscore0", "0"), ("teamscore1", "0")) + b"\xff"))


def test_player_index_by_username():
    h = Header(players=[HeaderPlayer(username="alice"), HeaderPlayer(username="bob")])
    assert player_index_by_username(h, "bob") == 1
    assert player_index_by_username(h, "nobody") == -1


def test_player_index_by_dissect_id():
    h = Header(players=[
        HeaderPlayer(username="alice", dissect_id=b"aaaa"),
        HeaderPlayer(username="empty", dissect_id=b""),
        HeaderPlayer(username="bob", dissect_id=b"bbbb"),
    ])
    assert player_index_by_dissect_id(h, b"bbbb") == 2
    assert player_index_by_dissect_id(h, b"unknown") == -1
    # A player with an empty dissect_id must never match, even when queried
    # with b"" — otherwise the first empty-id player would always "win".
    assert player_index_by_dissect_id(h, b"") == -1


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_real_file_header():
    data = SAMPLE.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    h = read_header(r)
    assert h.code_version == 9769907
    assert h.game_version == "Y11S2_Alpha04"
    assert h.match_id == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
    assert h.map_id == 407987100456
    assert h.game_mode == 400168582901
    assert h.match_type == 1
    assert (h.teams[0].score, h.teams[1].score) == (1, 1)
    assert r.offset == 2974  # validated by hand 2026-07-13
