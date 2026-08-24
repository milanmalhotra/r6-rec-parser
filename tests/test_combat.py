from recparser.combat import CombatState, Loadout, read_loadout_spawn
from recparser.events import RoundState
from recparser.header import Header
from recparser.stream import ByteReader


def test_combat_state_defaults_empty():
    assert CombatState().hits == []


def test_round_state_has_combat_field_defaulting_to_none():
    st = RoundState(header=Header())
    assert st.combat is None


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


def _spawn_record(counter: int, block: bytes, padding: int = 105) -> bytes:
    # entity ref (8 bytes, unused by this decoder) + counter (4) + archetype
    # (4) + `padding` bytes of don't-care payload up to the loadout block,
    # then the block itself. `block`'s own first slot must be this player's
    # own MeleeWeapon slot (off==0) - that's the anchor read_loadout_spawn
    # searches for; the counter and padding amount are no longer load-bearing
    # for validity (see combat.py's read_loadout_spawn docstring - real
    # matches use padding=105/counter usually 494, but bot-filled custom
    # games were found to use padding=185, and the counter can drift to other
    # values too, so neither is trustworthy on its own anymore).
    return (b"\x00" * 8 + counter.to_bytes(4, "little") + SPAWN_ARCHETYPE
            + b"\x00" * padding + block)


def _own_melee(gid: int = 0x62BFAA4825) -> bytes:
    return _slot(gid, MELEE_AUX)  # off==0 - this player's own melee, never captured


def test_read_loadout_spawn_extracts_primary_and_secondary():
    block = (_own_melee()
             + _slot(0x62BFAA4817, PRIMARY_AUX)
             + _slot(0x62BFAA58FF, SECONDARY_AUX)
             + _slot(0x1111111111, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert (lo.primary_weapon, lo.secondary_weapon) == ("FMG-9", "Glaive-12")


def test_read_loadout_spawn_ignores_counter_value():
    # Root cause of the "Skopos loadout sometimes missing entirely" bug
    # (2026-08-05): SPAWN_COUNTER_LOADOUT isn't a fixed protocol constant -
    # it's a running count of some preceding event type that drifts with
    # unrelated prep-phase activity (verified: a real custom-game round
    # needed 498, not 494, for an otherwise perfectly normal block). The
    # counter must not gate whether a block is captured.
    block = _own_melee() + _slot(0x62BFAA4817, PRIMARY_AUX) + _slot(0x1111111111, MELEE_AUX)
    data = _spawn_record(998, block)  # arbitrary, deliberately not 494
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.primary_weapon == "FMG-9"


def test_read_loadout_spawn_finds_block_at_custom_game_padding():
    # Root cause of "gadget GID never resolves in custom/bot games"
    # (2026-08-05): the fixed 105-byte offset from r.offset to the block's
    # first byte only holds for real matchmaking. Controlled custom-game
    # recordings consistently needed 185 bytes instead - the block anchor
    # must be found by content (the MeleeWeapon tag), not a fixed distance.
    block = _own_melee() + _slot(0x62BFAA4817, PRIMARY_AUX) + _slot(0x1111111111, MELEE_AUX)
    data = _spawn_record(494, block, padding=185)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.primary_weapon == "FMG-9"


def test_read_loadout_spawn_ignores_hit_with_no_melee_nearby():
    # A false-positive signature match (no real block structure follows) must
    # not fabricate a Loadout entry.
    data = (b"\x00" * 8 + (494).to_bytes(4, "little") + SPAWN_ARCHETYPE
            + b"\xff" * 300)  # no MELEE_AUX bytes anywhere in this window
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    assert st.combat.loadouts == []


def test_read_loadout_spawn_dedupes_same_block_from_nearby_false_positive():
    # Real corpus finding: a false-positive signature match shortly before a
    # real player's block can have that real block fall inside its own
    # forward search window, so the SAME block gets found twice from two
    # different raw signature hits. Must not create a duplicate Loadout.
    block = _own_melee() + _slot(0x62BFAA4817, PRIMARY_AUX) + _slot(0x1111111111, MELEE_AUX)
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)          # the real hit
    read_loadout_spawn(ByteReader(data, 16 + 40), st)     # a nearby false positive, 40 bytes later, same block still in range
    assert len(st.combat.loadouts) == 1


def test_read_loadout_spawn_dedupes_identical_block_at_far_offset():
    # Real corpus finding (2026-08-05, solo custom-game Skopos round): the
    # SAME loadout event was genuinely retransmitted verbatim at a second,
    # far-away stream offset (thousands of bytes apart, not a nearby
    # collision) - byte-for-byte identical content, distinct block_start.
    # Dedup must be content-based, not just proximity-based.
    block = _own_melee() + _slot(0x62BFAA4817, PRIMARY_AUX) + _slot(0x1111111111, MELEE_AUX)
    record = _spawn_record(494, block)
    far_gap = b"\x00" * 2000
    data = record + far_gap + record
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    read_loadout_spawn(ByteReader(data, len(record) + len(far_gap) + 16), st)
    assert len(st.combat.loadouts) == 1


def test_read_loadout_spawn_zero_gid_block_still_captured_uninformative():
    # Real corpus finding (2026-08-05, solo custom-game Iana round): a second
    # loadout-spawn hit anchored on a real MeleeWeapon tag but the rest of
    # its window was zero-padding that coincidentally matched an AUX tag with
    # a gid of exactly 0. This decoder's job is honest low-level extraction -
    # it still captures the block (matching how an unresolved-but-nonzero gid
    # or a genuinely off reinforcement flag are captured elsewhere in this
    # file), it just leaves the zero field unset rather than faking a value.
    # Filtering an uninformative block out of ATTRIBUTION consideration is
    # derive_loadout_attribution's job (see test_round.py), not this one's.
    block = _own_melee() + _slot(0, OPERATOR_GADGET_AUX) + _slot(0x1111111111, MELEE_AUX)
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo == Loadout()


def test_read_loadout_spawn_gid_zero_not_treated_as_real_value():
    # Same finding as above, isolated: a zero gid for one slot must not
    # suppress extraction of other, genuinely populated slots in the same
    # block, and must leave that one field unset (None) rather than 0.
    block = (_own_melee() + _slot(0x62BFAA4817, PRIMARY_AUX)
             + _slot(0, OPERATOR_GADGET_AUX) + _slot(0x1111111111, MELEE_AUX))
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.primary_weapon == "FMG-9"
    assert lo.operator_gadget_gid is None


def test_read_loadout_spawn_does_not_treat_second_melee_slot_as_a_boundary():
    # A second MeleeWeapon slot used to end the scan, on the assumption that
    # it began the next player's block. Falsified 2026-08-23: slot order
    # varies, and in two of the four corpus orders the melee slot is not
    # first, so a melee tag says nothing about where a block starts. Every
    # signature-bounded span holds exactly one melee tag, so a second one is
    # not a boundary - only the next spawn signature is. Slots after it and
    # before that signature still belong to this block.
    block = (_own_melee()
             + _slot(0x62BFAA4817, PRIMARY_AUX)
             + _slot(0x1111111111, MELEE_AUX)
             + _slot(0x62BFAA58FF, SECONDARY_AUX))
    data = _spawn_record(494, block) + _next_spawn() + _TAIL
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.primary_weapon == "FMG-9"
    assert lo.secondary_weapon == "Glaive-12"


def test_read_loadout_spawn_unresolved_gameid_is_none_not_guessed():
    block = (_own_melee()
             + _slot(0xDEADBEEF00, PRIMARY_AUX)
             + _slot(0x1111111111, MELEE_AUX))  # terminating MELEE slot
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
    block = (_own_melee()
             + _slot(0x37802D170A, OPERATOR_GADGET_AUX)
             + _slot(0x37802D170C, SECONDARY_GADGET_AUX)
             + _slot(1, REINFORCEMENT_AUX)
             + _slot(0x1111111111, MELEE_AUX))  # terminates the scan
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
    block = (_own_melee()
             + _slot(0, REINFORCEMENT_AUX)
             + _slot(0x1111111111, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.has_reinforcement is False


def test_read_loadout_spawn_reinforcement_absent_when_slot_missing():
    block = (_own_melee()
             + _slot(0x37802D170A, OPERATOR_GADGET_AUX)
             + _slot(0x1111111111, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.has_reinforcement is False


def test_read_loadout_spawn_unresolved_gadget_gameid_is_none_not_guessed():
    block = (_own_melee()
             + _slot(0xDEADBEEF00, OPERATOR_GADGET_AUX)
             + _slot(0x1111111111, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget is None


def test_loadout_gadget_gid_field_default_unset():
    lo = Loadout()
    assert lo.operator_gadget_gid is None


def test_read_loadout_spawn_extracts_operator_gadget_gid():
    block = (_own_melee()
             + _slot(0x37802D170A, OPERATOR_GADGET_AUX)
             + _slot(0x1111111111, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget_gid == 0x37802D170A


def test_read_loadout_spawn_gid_set_even_when_name_unresolved():
    # The raw GID must survive even for a GameID not yet in
    # gadget_names.py's static table - the attribution match in Task 3
    # needs it regardless of whether the name resolved.
    block = (_own_melee()
             + _slot(0xDEADBEEF00, OPERATOR_GADGET_AUX)
             + _slot(0x1111111111, MELEE_AUX))
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget is None          # name still unresolved
    assert lo.operator_gadget_gid == 0xDEADBEEF00  # but raw gid is kept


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


def _next_spawn() -> bytes:
    # Real streams always place another spawn signature immediately after a
    # loadout block; that signature, not a second MeleeWeapon slot, is what
    # bounds the block (verified corpus-wide: every one of 1524 spawn-bounded
    # spans holds exactly one of each of the six slot tags).
    return b"\x00" * 8 + (0).to_bytes(4, "little") + SPAWN_ARCHETYPE


_TAIL = b"\x00" * 700  # keeps a bounded scan from running off the end of synthetic data


def test_read_loadout_spawn_reads_block_with_melee_slot_last():
    # Custom games (matchType 4) emit the slots in a different order, with
    # this player's own MeleeWeapon slot LAST rather than first. Anchoring on
    # the melee tag and scanning forward found nothing but padding, so every
    # field came back None and the round had no loadouts at all.
    block = (_slot(0x62BFAA58FF, SECONDARY_AUX)
             + _slot(0x37802D170A, OPERATOR_GADGET_AUX)
             + _slot(1, REINFORCEMENT_AUX)
             + _slot(0x62BFAA4817, PRIMARY_AUX)
             + _slot(0x37802D170C, SECONDARY_GADGET_AUX)
             + _own_melee())
    data = _spawn_record(494, block, padding=93) + _next_spawn() + _TAIL
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert (lo.primary_weapon, lo.secondary_weapon) == ("FMG-9", "Glaive-12")
    assert lo.operator_gadget_gid == 0x37802D170A
    assert lo.has_reinforcement is True


def test_read_loadout_spawn_reads_block_with_melee_slot_in_middle():
    # A third corpus order puts the melee slot third. Scanning forward from
    # it silently dropped the two slots sitting before it rather than failing.
    block = (_slot(0x62BFAA58FF, SECONDARY_AUX)
             + _slot(0x37802D170C, SECONDARY_GADGET_AUX)
             + _own_melee()
             + _slot(0x62BFAA4817, PRIMARY_AUX)
             + _slot(0x37802D170A, OPERATOR_GADGET_AUX)
             + _slot(1, REINFORCEMENT_AUX))
    data = _spawn_record(494, block) + _next_spawn() + _TAIL
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.secondary_weapon == "Glaive-12"
    assert lo.secondary_gadget is not None


def test_read_loadout_spawn_stops_at_next_spawn_signature():
    # The block ends at the next spawn signature. A slot belonging to the
    # following player's block must not be picked up.
    block = _own_melee() + _slot(0x62BFAA4817, PRIMARY_AUX)
    data = (_spawn_record(494, block) + _next_spawn()
            + _slot(0x62BFAA58FF, SECONDARY_AUX)  # next player's - must be ignored
            + _TAIL)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.primary_weapon == "FMG-9"
    assert lo.secondary_weapon is None
