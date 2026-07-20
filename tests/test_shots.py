import os
from collections import Counter
from pathlib import Path

import pytest

from recparser.errors import StreamError
from recparser.hits import Hit
from recparser.round import parse_round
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


def test_multiple_shots_in_tolerance_of_one_hit_closest_wins():
    # Three ammo readings -> two shot events at ms=99800 (dist 30 from the
    # hit) and ms=99750 (dist 20, closer). Both are within KILL_MS_TOLERANCE
    # (100ms) of the hit, so pre-fix both would cross-link to it (issue #9);
    # the fix must give the hit to only the closer shot.
    stream = (
        # anchor ms must both be the stream's max ms (ClockTable.region_start
        # is defined by the first occurrence of the max ms - a lower anchor
        # ms would sit before region_start and never resolve via ms_at) and
        # close enough to bracket the burst (a 100000 anchor, as elsewhere in
        # this file, is >100ms from this tighter burst and never maps
        # ALICE_WEAPON to alice at all)
        _kill_anchor("alice", "someone_else", 99900)
        + _clock(ANY_TRACKER, 99850)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)   # shot at ms=99800
        + _clock(ANY_TRACKER, 99750)
        + _ammo_event_record(ALICE_WEAPON, 28)   # shot at ms=99750
    )
    hits = [Hit(
        victim="bob", time="1:39", time_in_seconds=99.77,
        hp_before=100.0, hp_after=76.0, max_hp=100.0, damage=24.0,
        headshot=False, is_kill=False, shooter="alice", shooter_unknown_reason=None,
    )]
    shots = read_shots(stream, hits, strict=True, errors=[])
    by_ms = {round(s.time_in_seconds, 3): s for s in shots}
    assert by_ms[99.8].hit is None
    assert by_ms[99.75].hit is not None
    assert by_ms[99.75].hit.victim == "bob"


def test_one_shot_claims_at_most_one_hit_closest_wins():
    # A single shot at ms=99800 sits within tolerance of two hits (99.75s and
    # 99.85s, both 50ms away) - it must link to only the closer one (here a
    # tie, so the first-encountered hit by construction), never both/neither.
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)   # single shot at ms=99800
    )
    hits = [
        Hit(victim="bob", time="1:40", time_in_seconds=99.85,
            hp_before=100.0, hp_after=76.0, max_hp=100.0, damage=24.0,
            headshot=False, is_kill=False, shooter="alice", shooter_unknown_reason=None),
        Hit(victim="carol", time="1:39", time_in_seconds=99.75,
            hp_before=100.0, hp_after=50.0, max_hp=100.0, damage=26.0,
            headshot=False, is_kill=False, shooter="alice", shooter_unknown_reason=None),
    ]
    shots = read_shots(stream, hits, strict=True, errors=[])
    (s,) = shots
    assert s.hit is not None
    assert s.hit.victim in ("bob", "carol")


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


# --- Integration tests: 3 real footage-verified matches (Task 5) ---
#
# Investigation finding (Task 5 reconciliation, 2026-07-17): Border R01 has
# a confirmed instance of the cross-firefight shooter-attribution leak
# already known from the hits milestone (GitHub issue #6) - but for shots it
# has a materially bigger practical impact than for hits, since it can sweep
# a victim's ENTIRE round of gunfire into an unrelated player's total rather
# than misattributing a single hit event. See the test docstring below for
# the specific confirmed mechanism.

BORDER = Path(os.environ.get(
    "REC_SAMPLE_BORDER",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"
    r"\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec",
))
CALYPSO = Path(os.environ.get(
    "REC_SAMPLE_CALYPSO",
    r"C:\Users\mnm04\Desktop\Saved GT Matches"
    r"\Match-2026-07-12_18-55-16-21844\Match-2026-07-12_18-55-16-21844-R01.rec",
))
TOWER = Path(os.environ.get(
    "REC_SAMPLE_TOWER",
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-14_20-30-47-33860\Match-2026-07-14_20-30-47-33860-R01.rec",
))


@pytest.mark.skipif(not CALYPSO.exists(), reason="Calypso real sample not present")
def test_calypso_r01_clean_shooter_shot_count_and_hit_cross_link():
    d = parse_round(CALYPSO, strict=False)
    assert [e for e in d["_errors"] if e["listener"] == "shots"] == []

    # ItzzSpencee maps to exactly one weapon entity this round (confirmed via
    # direct inspection of proplog.build_weapon_shooter_map's output during
    # Task 5 reconciliation) - an uncontaminated case, unlike Border R01's
    # BallCradler below. His real shot count is trustworthy ground truth here.
    by_shooter = Counter(s["shooter"] for s in d["shots"] if s["shooter"])
    assert by_shooter["ItzzSpencee"] == 40

    # The already footage-verified hit (ItzzSpencee -> alvaggs., 77.967s,
    # tests/test_hits.py) must cross-link to its corresponding shot.
    matching = [
        s for s in d["shots"]
        if s["shooter"] == "ItzzSpencee" and s["hit"] is not None
        and s["hit"]["victim"] == "alvaggs." and abs(s["timeSecs"] - 77.967) < 0.15
    ]
    # ItzzSpencee genuinely fired 3 shots within 150ms of this hit
    # (77.967/78.002/78.037s) - before the closest-ms-wins fix (issue #9),
    # all 3 independently cross-linked to the single real hit. Now exactly
    # one (the closest, at the hit's own timestamp) claims it.
    assert len(matching) == 1


@pytest.mark.skipif(not BORDER.exists(), reason="Border real sample not present")
def test_border_r01_cross_firefight_leak_inflates_shooter_total():
    # Known limitation (GitHub issue #6, inherited from hits.py's shooter-
    # attribution map): build_weapon_shooter_map maps every weapon whose
    # ammo burst brackets a kill anchor within tolerance, not just the true
    # killing weapon. BallCradler has exactly one kill this round (on
    # Xquiset, at 152.507s) but gets TWO weapon entities mapped to him - the
    # second one is almost certainly Xquiset's own weapon, swept in because
    # Xquiset was still firing right up to the moment of his own death.
    # Confirmed by direct inspection during Task 5 reconciliation: one
    # mapped entity has 106 real shots (BallCradler's own gun), the other
    # has exactly 80 (matching the magnitude of Xquiset's shot count from
    # the session-7 research, before this decoder existed). For shots
    # (unlike hits, where issue #6 misattributes a single event) this leak
    # sweeps a victim's ENTIRE round of gunfire into an unrelated player's
    # total - a materially bigger practical impact than issue #6's original
    # scope, though the same root cause. Asserted explicitly (not silently
    # passed over) so any future fix to weapon_to_shooter is forced to
    # consciously address this case rather than let a regression drift in
    # unnoticed.
    d = parse_round(BORDER, strict=False)
    assert [e for e in d["_errors"] if e["listener"] == "shots"] == []
    by_shooter = Counter(s["shooter"] for s in d["shots"] if s["shooter"])
    assert by_shooter["BallCradler"] == 186  # known-contaminated, see comment above
    assert "Xquiset" not in by_shooter  # his real gunfire is fully swept into BallCradler's total


@pytest.mark.skipif(not TOWER.exists(), reason="Tower real sample not present")
def test_tower_r01_shots_decode_without_crashing():
    d = parse_round(TOWER, strict=False)
    assert isinstance(d["shots"], list) and len(d["shots"]) > 0
    assert [e for e in d["_errors"] if e["listener"] == "shots"] == []
