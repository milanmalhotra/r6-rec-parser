from recparser.combat import CombatState, Hit, Loadout, read_hits, read_loadout_spawn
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


def test_loadout_gadget_fields_default_unset():
    lo = Loadout()
    assert lo.operator_gadget is None
    assert lo.secondary_gadget is None
    assert lo.has_reinforcement is False


def test_loadout_gadget_fields_set():
    lo = Loadout(operator_gadget="BREACHING ROUND", secondary_gadget="FRAG GRENADE",
                 has_reinforcement=True)
    assert lo.operator_gadget == "BREACHING ROUND"
    assert lo.secondary_gadget == "FRAG GRENADE"
    assert lo.has_reinforcement is True


SPAWN_ARCHETYPE = bytes.fromhex("617385fe")
PRIMARY_AUX = 0xC2CFDC64
SECONDARY_AUX = 0x70D8A5B4
MELEE_AUX = 0x651A966E


def _slot(gameid: int, aux: int, category: int = 0x0A) -> bytes:
    return (gameid.to_bytes(8, "little") + aux.to_bytes(4, "little")
            + category.to_bytes(4, "little"))


def _spawn_record(counter: int, block: bytes) -> bytes:
    # entity ref (8 bytes, unused by this decoder) + counter (4) + archetype
    # (4) + 105 bytes of don't-care payload up to the loadout block, then
    # the block itself (see docs/research/phase-2-findings.md session 7 for
    # the +109-from-pattern-start / +105-from-r.offset derivation).
    return (b"\x00" * 8 + counter.to_bytes(4, "little") + SPAWN_ARCHETYPE
            + b"\x00" * 105 + block)


def test_read_loadout_spawn_extracts_primary_and_secondary():
    block = (_slot(0x62BFAA4817, PRIMARY_AUX)
             + _slot(0x62BFAA58FF, SECONDARY_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert (lo.primary_weapon, lo.secondary_weapon) == ("FMG-9", "Glaive-12")


def test_read_loadout_spawn_ignores_non_494_counter():
    block = _slot(0x62BFAA4817, PRIMARY_AUX)
    data = _spawn_record(146, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    assert st.combat.loadouts == []


def test_read_loadout_spawn_stops_at_next_player_block():
    # a second MeleeWeapon record ends the scan - a SecondaryWeapon slot
    # placed after it must NOT be picked up.
    block = (_slot(0x62BFAA4817, PRIMARY_AUX)
             + _slot(0x1111111111, MELEE_AUX)  # next player's block starts here
             + _slot(0x2222222222, SECONDARY_AUX))  # must be ignored
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.primary_weapon == "FMG-9"
    assert lo.secondary_weapon is None


def test_read_loadout_spawn_unresolved_gameid_is_none_not_guessed():
    block = (_slot(0xDEADBEEF00, PRIMARY_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))  # terminating MELEE slot
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.primary_weapon is None


OPERATOR_GADGET_AUX = 0x1DA32C08
SECONDARY_GADGET_AUX = 0xAFB455D8
REINFORCEMENT_AUX = 0x9B559835


def test_read_loadout_spawn_extracts_gadgets_and_reinforcement():
    block = (_slot(0x37802D170A, OPERATOR_GADGET_AUX)
             + _slot(0x37802D170C, SECONDARY_GADGET_AUX)
             + _slot(1, REINFORCEMENT_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget == "LV EXPLOSIVE LANCE"
    assert lo.secondary_gadget == "CLAYMORE"
    assert lo.has_reinforcement is True


def test_read_loadout_spawn_reinforcement_zero_value_stays_false():
    # REINFORCEMENT_AUX tag is present in EVERY player's block (defenders and
    # attackers alike); only a non-zero preceding value means a reinforcement
    # was actually placed. A zero value (attacker, or defender who placed
    # none) must NOT set has_reinforcement.
    block = (_slot(0, REINFORCEMENT_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.has_reinforcement is False


def test_read_loadout_spawn_reinforcement_absent_when_slot_missing():
    block = (_slot(0x37802D170A, OPERATOR_GADGET_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.has_reinforcement is False


def test_read_loadout_spawn_unresolved_gadget_gameid_is_none_not_guessed():
    block = (_slot(0xDEADBEEF00, OPERATOR_GADGET_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget is None


def test_read_loadout_spawn_never_captures_melee_off_zero():
    # Regression guard for the "melee descoped entirely" decision (see
    # design spec) - a MeleeWeapon slot at off==0 (this player's own melee slot,
    # not the next player's boundary sentinel) must never populate any
    # Loadout field.
    block = (_slot(0x62BFAA4825, MELEE_AUX)      # off == 0, this player's own melee slot
             + _slot(0x1111111111, MELEE_AUX))   # off > 0, terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget is None
    assert lo.secondary_gadget is None
    assert lo.has_reinforcement is False
