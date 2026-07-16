from recparser.combat import CombatState, Hit, Loadout, read_hits
from recparser.errors import StreamError
from recparser.events import RoundState
from recparser.header import Header
from recparser.stream import ByteReader


def test_combat_state_defaults_empty():
    assert CombatState().hits == []


def test_round_state_has_combat_field_defaulting_to_none():
    st = RoundState(header=Header())
    assert st.combat is None


def test_hit_dataclass_fields():
    h = Hit(shooter="alice", victim="bob", hit_number=0, time="2:23",
             time_in_seconds=143.0, headshot=True, is_kill=True)
    assert (h.shooter, h.victim, h.hit_number) == ("alice", "bob", 0)
    assert (h.time, h.time_in_seconds, h.headshot, h.is_kill) == ("2:23", 143.0, True, True)


KILL_INDICATOR = bytes.fromhex("22d9133cba")
HIT_NUMBER_HASH = 0x41B24805


def s(txt):
    b = txt.encode()
    return bytes([len(b)]) + b


def _tlv_u32(hash_val: int, value: int) -> bytes:
    return (b"\x22" + hash_val.to_bytes(4, "little") + b"\x04"
            + value.to_bytes(4, "little"))


def _tlv_u8(hash_val: int, value: int) -> bytes:
    return b"\x22" + hash_val.to_bytes(4, "little") + b"\x01" + bytes([value])


def kill_bytes_with_tlv(killer, victim, headshot, hit_number, extra_tlv=b""):
    return (b"\x00" * 38
            + b"\x00"
            + KILL_INDICATOR
            + s(killer)
            + b"\x00" * 15
            + s(victim)
            + b"\x00" * 56
            + (b"\x01" if headshot else b"\x00")
            + extra_tlv
            + _tlv_u32(HIT_NUMBER_HASH, hit_number)
            + b"pad")


def _round_state(time_=143.0, time_raw="2:23"):
    st = RoundState(header=Header(), time=time_, time_raw=time_raw)
    st.combat = CombatState()
    return st


def test_single_hit_kill_decoded():
    st = _round_state()
    read_hits(ByteReader(kill_bytes_with_tlv("alice", "bob", True, 0)), st)
    (h,) = st.combat.hits
    assert (h.shooter, h.victim, h.hit_number, h.headshot) == ("alice", "bob", 0, True)
    assert (h.time, h.time_in_seconds) == ("2:23", 143.0)


def test_two_occurrences_both_kept_no_dedup():
    st = _round_state()
    read_hits(ByteReader(kill_bytes_with_tlv("alice", "bob", False, 0)), st)
    read_hits(ByteReader(kill_bytes_with_tlv("alice", "bob", True, 1)), st)
    assert len(st.combat.hits) == 2
    assert [h.hit_number for h in st.combat.hits] == [0, 1]
    assert [h.headshot for h in st.combat.hits] == [False, True]


def test_unrelated_tlv_fields_are_skipped():
    st = _round_state()
    extra = _tlv_u8(0x8F0292B5, 1)  # not-first-hit flag, must not confuse the walker
    read_hits(ByteReader(kill_bytes_with_tlv("alice", "bob", True, 1, extra_tlv=extra)), st)
    (h,) = st.combat.hits
    assert h.hit_number == 1


def test_unrecognized_type_byte_raises_strict():
    bad = b"\x22" + (0x99999999).to_bytes(4, "little") + b"\xFF"
    data = (b"\x00" * 38 + b"\x00" + KILL_INDICATOR + s("alice") + b"\x00" * 15
            + s("bob") + b"\x00" * 56 + b"\x01" + bad)
    st = _round_state()
    try:
        read_hits(ByteReader(data), st)
        assert False, "expected StreamError"
    except StreamError:
        pass


def test_non_kill_match_feedback_ignored():
    st = _round_state()
    data = b"\x00" * 38 + b"\x0a" + b"whatever--" + b"pad"
    read_hits(ByteReader(data), st)
    assert st.combat.hits == []


def test_combat_state_loadouts_defaults_empty():
    assert CombatState().loadouts == []


def test_loadout_dataclass_fields():
    lo = Loadout(username="Xquiset", operator=41, primary_weapon="FMG-9",
                 secondary_weapon="Glaive-12")
    assert lo.username == "Xquiset"
    assert lo.operator == 41
    assert (lo.primary_weapon, lo.secondary_weapon) == ("FMG-9", "Glaive-12")


def test_loadout_defaults_unresolved_to_none():
    lo = Loadout()
    assert (lo.username, lo.operator) == ("", 0)
    assert (lo.primary_weapon, lo.secondary_weapon) == (None, None)
