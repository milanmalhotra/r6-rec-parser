from recparser.events import RoundState, derive_team_roles, read_atk_op_swap, read_player
from recparser.header import Header, HeaderPlayer, Team
from recparser.stream import ByteReader

JAGER = 92270642604   # Defense
ASH = 92270642656     # Attack


def s(txt):
    b = txt.encode()
    return bytes([len(b)]) + b


def u64(v):
    return b"\xff" + v.to_bytes(8, "little")


def player_bytes(username, op, dissect_id=b"\xaa\xbb\xcc\xdd", spawn="Spawn A",
                 ui_id=777, profile="prof-1", handle=b"\x11\x22\x33\x44"):
    return (s(username)
            + b"\x40\xf2\x15\x04" + b"\x00" * 8 + b"\x00"   # swap indicator + skip8 + not-0x9D
            + u64(op)
            + b"\x22"                                        # valid-player byte
            + b"\x33\xd8\x3d\x4f\x23" + dissect_id           # id indicator + 4-byte id
            + b"\x85\x4c\x3b\x1e" + b"\x01\x00\x23" + handle  # handle marker + flags/tag + 4-byte handle
            + b"\xaf\x98\x99\xca" + s(spawn)                 # spawn indicator + spawn
            + b"\x38\xdf\xee\x88" + b"\x00" * 13 + u64(ui_id)  # Y9S3+ uiID
            + b"\x8a\x50\x9b\xd0" + s(profile)               # profile id indicator
            + b"\x00" * 5 + u64(4242)                        # unknown id
            + b"pad")


def _state():
    h = Header(recording_profile_id="rec-prof", teams=[Team(), Team()])
    return RoundState(header=h)


def swap_bytes(op, handle, mystery=0, tag=0x23):
    return (u64(op)
            + b"\xda\x69\x14\xd5" + u64(mystery)  # swap handle marker + unknown field
            + bytes([tag]) + handle + b"\x00" * 4  # tag byte + 4-byte handle + zero pad
            + b"pad")


def test_read_player_appends_new_player():
    st = _state()
    read_player(ByteReader(player_bytes("alice", ASH)), st)
    (p,) = st.header.players
    assert (p.username, p.operator, p.dissect_id, p.ui_id, p.profile_id, p.id, p.handle) == (
        "alice", ASH, b"\xaa\xbb\xcc\xdd", 777, "prof-1", 4242, b"\x11\x22\x33\x44")
    assert p.team_index == 0
    assert st.players_read == 1


def test_read_player_team_index_after_five():
    st = _state()
    for i in range(6):
        read_player(ByteReader(player_bytes(f"p{i}", ASH, dissect_id=bytes([i] * 4))), st)
    assert st.header.players[5].team_index == 1


def test_read_player_merges_into_header_player_by_username():
    st = _state()
    st.header.players.append(HeaderPlayer(username="alice", team_index=1, role_name="ASH"))
    read_player(ByteReader(player_bytes("alice", ASH)), st)
    (p,) = st.header.players
    assert p.operator == ASH and p.role_name == "ASH" and p.team_index == 1


def test_defender_spawn_overwritten_with_site():
    st = _state()
    st.header.site = "2F Armory, 1F Kitchen"
    read_player(ByteReader(player_bytes("jag", JAGER)), st)
    assert st.header.players[0].spawn == "2F Armory, 1F Kitchen"


def test_tenth_player_triggers_role_derivation():
    st = _state()
    for i in range(9):
        read_player(ByteReader(player_bytes(f"a{i}", ASH, dissect_id=bytes([i] * 4))), st)
    assert st.header.teams[0].role == ""
    read_player(ByteReader(player_bytes("j", JAGER, dissect_id=b"\x09\x09\x09\x09")), st)
    assert st.header.teams[0].role == "Attack"
    assert st.header.teams[1].role == "Defense"


def test_derive_team_roles_skips_unknown_operators():
    h = Header(teams=[Team(), Team()])
    h.players = [
        HeaderPlayer(username="mystery", team_index=0, operator=999999,
                     dissect_id=b"\x01\x01\x01\x01"),
        HeaderPlayer(username="jag", team_index=1, operator=JAGER,
                     dissect_id=b"\x02\x02\x02\x02"),
    ]
    derive_team_roles(h)  # must not raise (r6-dissect panics here)
    assert h.teams[1].role == "Defense"
    assert h.teams[0].role == "Attack"


def test_derive_team_roles_drops_operator_zero_players():
    h = Header(teams=[Team(), Team()])
    h.players = [
        HeaderPlayer(username="ghost", operator=0),
        HeaderPlayer(username="jag", operator=JAGER, dissect_id=b"\x01\x01\x01\x01"),
    ]
    derive_team_roles(h)
    assert [p.username for p in h.players] == ["jag"]


def test_atk_op_swap_by_handle():
    st = _state()
    st.header.players.append(HeaderPlayer(username="alice", operator=ASH, handle=b"\xaa\xaa\xaa\xaa"))
    data = swap_bytes(JAGER, handle=b"\xaa\xaa\xaa\xaa")
    read_atk_op_swap(ByteReader(data), st)
    assert st.header.players[0].operator == JAGER
    (u,) = st.match_feedback
    assert (u.type, u.username, u.operator) == ("OperatorSwap", "alice", JAGER)


def test_atk_op_swap_ignores_false_positive_signature_match():
    # Real replays contain byte sequences that coincidentally match the 5-byte
    # atk_op_swap signature without being a real swap event - op decodes as 0
    # in that case (same "empty slot" signal _read_player_inner already
    # guards on) and there's no real marker/handle to find nearby, so seeking
    # for one would run off the end of the stream. Must no-op instead.
    st = _state()
    st.header.players.append(HeaderPlayer(username="alice", operator=ASH, handle=b"\xaa\xaa\xaa\xaa"))
    data = u64(0) + b"garbage that is not a real swap event at all, no marker in here"
    read_atk_op_swap(ByteReader(data), st)
    assert st.header.players[0].operator == ASH
    assert st.match_feedback == []


def test_atk_op_swap_ignores_shared_ui_id_and_uses_handle():
    # Regression for the real bug (verified against controlled test recordings):
    # ui_id is frequently identical across every player in a round (a shared
    # placeholder, not a real per-player value), so matching on it applies a
    # swap to whichever player happens to be first in the list. handle is the
    # field that's actually unique per player.
    st = _state()
    st.header.players.append(HeaderPlayer(
        username="alice", operator=ASH, ui_id=370549116822, handle=b"\xaa\xaa\xaa\xaa"))
    st.header.players.append(HeaderPlayer(
        username="bob", operator=JAGER, ui_id=370549116822, handle=b"\xbb\xbb\xbb\xbb"))
    data = swap_bytes(ASH, handle=b"\xbb\xbb\xbb\xbb")  # bob swaps to Ash
    read_atk_op_swap(ByteReader(data), st)
    assert st.header.players[0].operator == ASH    # alice untouched
    assert st.header.players[1].operator == ASH    # bob updated
    (u,) = st.match_feedback
    assert (u.type, u.username, u.operator) == ("OperatorSwap", "bob", ASH)
