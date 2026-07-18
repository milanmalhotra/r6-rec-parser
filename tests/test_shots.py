import pytest

from recparser.errors import StreamError
from recparser.hits import Hit
from recparser.shots import read_shots

CLOCK_PROP = bytes.fromhex("1837466c")
KILL_PROP = bytes.fromhex("1cd2b19d")
AMMO_PROP = bytes.fromhex("77ca96de")
SHOOTER_NAME_PROP = bytes.fromhex("d9133cba")
VICTIM_NAME_PROP = bytes.fromhex("ac190f70")


def _full_form(handle: bytes, prop: bytes, type_byte: int, value: bytes) -> bytes:
    return b"\x23" + handle + b"\x00\x00\x00\x00" + prop + bytes([type_byte]) + value


def _clock(handle: bytes, ms: int) -> bytes:
    return _full_form(handle, CLOCK_PROP, 0x04, ms.to_bytes(4, "little"))


def _shooter_name_record(name: str) -> bytes:
    nb = name.encode()
    return b"\x22" + SHOOTER_NAME_PROP + bytes([len(nb)]) + nb


def _victim_name_record(name: str) -> bytes:
    nb = name.encode()
    return b"\x22" + VICTIM_NAME_PROP + bytes([len(nb)]) + nb


def _kill_event_record(handle: bytes) -> bytes:
    return _full_form(handle, KILL_PROP, 0x04, (0).to_bytes(4, "little"))


def _ammo_event_record(weapon: bytes, mag: int) -> bytes:
    return _full_form(weapon, AMMO_PROP, 0x04, mag.to_bytes(4, "little"))


ALICE_WEAPON = bytes.fromhex("a11ceeee")
ANY_TRACKER = bytes.fromhex("11112222")  # clock-carrier handle only, no player identity needed


def _kill_anchor(shooter: str, victim: str, ms: int, weapon: bytes = ALICE_WEAPON) -> bytes:
    return (
        _clock(ANY_TRACKER, ms)
        + _kill_event_record(weapon)
        + _shooter_name_record(shooter)
        + _victim_name_record(victim)
    )


def test_single_shot_with_no_correlated_hit_is_a_miss():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)  # single-unit decrement -> one real shot
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    (s,) = shots
    assert s.shooter == "alice"
    assert s.shooter_unknown_reason is None
    assert s.time_in_seconds == 99.8
    assert s.hit is None


def test_reload_jump_is_not_a_shot():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 3)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 30)  # reload: big increase, not a shot
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    assert shots == []


def test_decrement_of_exactly_ten_counts_as_one_shot():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 20)  # decrement of exactly 10 - boundary, still kept
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    assert len(shots) == 1


def test_decrement_of_eleven_is_dropped_as_reload_noise():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 19)  # decrement of 11 - just past the boundary
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    assert shots == []


def test_multiple_shots_from_one_burst():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)
        + _clock(ANY_TRACKER, 99700)
        + _ammo_event_record(ALICE_WEAPON, 28)
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    assert len(shots) == 2
    assert [round(s.time_in_seconds, 1) for s in shots] == [99.8, 99.7]
    assert all(s.shooter == "alice" for s in shots)


def test_weapon_with_no_kill_anchor_stays_unknown():
    weapon = bytes.fromhex("deadbeef")
    stream = (
        _clock(ANY_TRACKER, 100000)
        + _ammo_event_record(weapon, 30)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(weapon, 29)
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    (s,) = shots
    assert s.shooter is None
    assert s.shooter_unknown_reason == "no_kill_anchor"
    assert s.hit is None  # never attempted - no shooter to cross-link against


def test_shot_cross_links_to_correlated_hit():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)  # shot lands at ms=99800
    )
    hits = [Hit(
        victim="bob", time="1:39", time_in_seconds=99.8,
        hp_before=100.0, hp_after=76.0, max_hp=100.0, damage=24.0,
        headshot=False, is_kill=False, shooter="alice", shooter_unknown_reason=None,
    )]
    shots = read_shots(stream, hits, strict=True, errors=[])
    (s,) = shots
    assert s.hit is not None
    assert s.hit.victim == "bob"
    assert s.hit.damage == 24.0
    assert s.hit.is_kill is False


def test_shot_outside_tolerance_does_not_cross_link():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)  # shot lands at ms=99800
    )
    hits = [Hit(
        victim="bob", time="1:39", time_in_seconds=99.65,  # 150ms away - outside 100ms tolerance
        hp_before=100.0, hp_after=76.0, max_hp=100.0, damage=24.0,
        headshot=False, is_kill=False, shooter="alice", shooter_unknown_reason=None,
    )]
    shots = read_shots(stream, hits, strict=True, errors=[])
    (s,) = shots
    assert s.hit is None


def test_hit_with_different_shooter_does_not_cross_link():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)
    )
    hits = [Hit(
        victim="bob", time="1:39", time_in_seconds=99.8,
        hp_before=100.0, hp_after=76.0, max_hp=100.0, damage=24.0,
        headshot=False, is_kill=False, shooter="someone_totally_different",
        shooter_unknown_reason=None,
    )]
    shots = read_shots(stream, hits, strict=True, errors=[])
    (s,) = shots
    assert s.hit is None


def test_truncated_ammo_record_lenient_records_error_and_continues():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 50000)
        + b"\x23" + ALICE_WEAPON + b"\x00\x00\x00\x00" + AMMO_PROP  # type byte missing, at EOF
    )
    errors = []
    shots = read_shots(stream, [], strict=False, errors=errors)
    assert shots == []  # only one real reading recorded - nothing to diff yet
    assert len(errors) == 1
    assert errors[0]["listener"] == "shots"


def test_truncated_ammo_record_raises_strict():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + b"\x23" + ALICE_WEAPON + b"\x00\x00\x00\x00" + AMMO_PROP
    )
    with pytest.raises(StreamError):
        read_shots(stream, [], strict=True, errors=[])


def test_no_clock_entries_raises_unconditionally():
    with pytest.raises(StreamError):
        read_shots(b"\x00" * 50, [], strict=False, errors=[])
