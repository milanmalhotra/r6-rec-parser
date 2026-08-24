import os
import struct
from pathlib import Path

import pytest

from recparser.errors import StreamError
from recparser.events import MatchUpdate
from recparser.hits import _build_identity_chain, read_hits
from recparser.proplog import (
    NO_GUNFIRE_CORRELATED, NO_KILL_ANCHOR, SAME_TEAM_ONLY, AmmoEvent,
    attribute_kill_shooter, attribute_shooter,
    build_killstats_bridge, find_killstats_relations, resolve_kill_shooters,
)
from recparser.round import parse_round

CLOCK_PROP = bytes.fromhex("1837466c")
HIT_PROP = bytes.fromhex("252676c9")
KILL_PROP = bytes.fromhex("1cd2b19d")
FRAC_AFTER_PROP = bytes.fromhex("08bf9dfb")
FRAC_BEFORE_PROP = bytes.fromhex("dd7b52c9")
AMMO_PROP = bytes.fromhex("77ca96de")
SHOOTER_NAME_PROP = bytes.fromhex("d9133cba")
VICTIM_NAME_PROP = bytes.fromhex("ac190f70")
UUID_PROP = bytes.fromhex("8a509bd0")
TRACKER_PTR_PROP = bytes.fromhex("4154dcc4")
PLAYER_SIG = bytes.fromhex("2207949bdc")


def _full_form(handle: bytes, prop: bytes, type_byte: int, value: bytes) -> bytes:
    return b"\x23" + handle + b"\x00\x00\x00\x00" + prop + bytes([type_byte]) + value


def _continuation(prop: bytes, type_byte: int, value: bytes) -> bytes:
    return b"\x22" + prop + bytes([type_byte]) + value


def _clock(handle: bytes, ms: int) -> bytes:
    return _full_form(handle, CLOCK_PROP, 0x04, ms.to_bytes(4, "little"))


def _player_record(name: str) -> bytes:
    nb = name.encode()
    return PLAYER_SIG + bytes([len(nb)]) + nb


def _uuid_record(owner: bytes, uuid_str: str) -> bytes:
    ub = uuid_str.encode()
    assert len(ub) == 0x24
    return b"\x23" + owner + b"\x00\x00\x00\x00" + UUID_PROP + bytes([0x24]) + ub


def _tracker_ptr_record(owner: bytes, target: bytes, marker: int = 0x23) -> bytes:
    # Real tracker-pointer records don't reliably carry the 0x23 marker byte
    # nine bytes back like every other owner lookup in this file - confirmed
    # against real data by tools/research/scratch_tracker_identity.py, whose
    # docstring calls this "(any marker)". Default kept at 0x23 so every
    # existing call site is unaffected; pass a different byte to exercise the
    # marker-relaxation the fix was for (see tests below).
    return bytes([marker]) + owner + b"\x00\x00\x00\x00" + TRACKER_PTR_PROP + target


def _shooter_name_record(name: str) -> bytes:
    nb = name.encode()
    return b"\x22" + SHOOTER_NAME_PROP + bytes([len(nb)]) + nb


def _victim_name_record(name: str) -> bytes:
    nb = name.encode()
    return b"\x22" + VICTIM_NAME_PROP + bytes([len(nb)]) + nb


def _kill_event_record(handle: bytes) -> bytes:
    return _full_form(handle, KILL_PROP, 0x04, (0).to_bytes(4, "little"))


def _hit_event_record(tracker: bytes, hp_after: int, frac_after=None, frac_before=None) -> bytes:
    rec = _full_form(tracker, HIT_PROP, 0x04, hp_after.to_bytes(4, "little"))
    if frac_after is not None:
        rec += _continuation(FRAC_AFTER_PROP, 0x04, struct.pack("<f", frac_after))
    if frac_before is not None:
        rec += _continuation(FRAC_BEFORE_PROP, 0x04, struct.pack("<f", frac_before))
    return rec


def _ammo_event_record(weapon: bytes, mag: int) -> bytes:
    return _full_form(weapon, AMMO_PROP, 0x04, mag.to_bytes(4, "little"))


KILLSTATS_RELATION_PROP = bytes.fromhex("eb219b38")


def _killstats_relation_record(state_handle: bytes, killstats_handle: bytes) -> bytes:
    return (
        b"\x1b" + state_handle + b"\x00\x00\x00\x00"
        + KILLSTATS_RELATION_PROP + killstats_handle + b"\x00\x00\x00\x00"
    )


BOB_UUID = "11111111-1111-1111-1111-111111111111"
BOB_OWNER = bytes.fromhex("b0b00001")
BOB_TRACKER = bytes.fromhex("b0b0beef")
ALICE_WEAPON = bytes.fromhex("a11ceeee")


def _init_region(names=("alice", "bob")) -> bytes:
    # "bob" is the only player whose identity chain we need in these tests -
    # shooter names come from the kill event's own co-located strings, not
    # from the tracker chain.
    return (
        b"".join(_player_record(n) for n in names)
        + _uuid_record(BOB_OWNER, BOB_UUID)
        + _tracker_ptr_record(BOB_OWNER, BOB_TRACKER)
    )


def test_build_identity_chain_also_resolves_state_entity_to_username():
    stream = _init_region()
    identity = _build_identity_chain(stream)
    assert identity.state_entity_to_username == {BOB_OWNER: "bob"}
    assert identity.tracker_to_username == {BOB_TRACKER: "bob"}


# --- New: killstats bridge (GitHub issue #6 fix) ---
# Each identity-resolved player's state entity carries a "1b <state:4>
# 00000000 eb219b38 <killstats:4> 00000000" relation to a per-shooter
# kill-stats entity - the entity that owns their KILL_PROP records. This is
# an independent, structural shooter signal (no weapon-fire timing
# involved), corpus-validated 2026-07-30 - see
# docs/specs/2026-07-30-issue-6-shooter-attribution-fix-design.md.

def test_find_killstats_relations_extracts_state_to_killstats_pairs():
    state = bytes.fromhex("11112222")
    killstats = bytes.fromhex("33334444")
    stream = b"\x00" * 20 + _killstats_relation_record(state, killstats)
    assert find_killstats_relations(stream) == [(state, killstats)]


def test_find_killstats_relations_skips_bad_zero_padding():
    state = bytes.fromhex("11112222")
    killstats = bytes.fromhex("33334444")
    rec = bytearray(_killstats_relation_record(state, killstats))
    rec[8] = 0xFF  # corrupts the zero-padding immediately before the prop hash
    stream = b"\x00" * 20 + bytes(rec)
    assert find_killstats_relations(stream) == []


def test_find_killstats_relations_skips_when_too_close_to_start():
    state = bytes.fromhex("11112222")
    killstats = bytes.fromhex("33334444")
    stream = _killstats_relation_record(state, killstats)[1:]  # no room for the 8 leading bytes
    assert find_killstats_relations(stream) == []


def test_build_killstats_bridge_resolves_via_identity():
    state = bytes.fromhex("11112222")
    killstats = bytes.fromhex("33334444")
    bridge = build_killstats_bridge({state: "alice"}, [(state, killstats)])
    assert bridge == {killstats: "alice"}


def test_build_killstats_bridge_skips_unresolvable_state_entity():
    state = bytes.fromhex("11112222")
    killstats = bytes.fromhex("33334444")
    bridge = build_killstats_bridge({}, [(state, killstats)])
    assert bridge == {}


def test_resolve_kill_shooters_uses_bridge_not_feed_name():
    killstats = bytes.fromhex("33334444")
    kill_anchors = [
        {"ms": 100000, "shooter": "wrong_feed_name", "victim": "bob", "handle": killstats},
    ]
    resolved = resolve_kill_shooters(kill_anchors, {killstats: "alice"})
    assert resolved == [{"ms": 100000, "victim": "bob", "shooter": "alice"}]


def test_resolve_kill_shooters_drops_anchor_bridge_cant_resolve():
    killstats = bytes.fromhex("33334444")
    kill_anchors = [
        {"ms": 100000, "shooter": "alice", "victim": "bob", "handle": killstats},
    ]
    assert resolve_kill_shooters(kill_anchors, {}) == []


def test_attribute_kill_shooter_matches_victim_within_window():
    kill_shooters = [{"ms": 99900, "victim": "bob", "shooter": "alice"}]
    shooter, reason = attribute_kill_shooter(100000, "bob", kill_shooters)
    assert shooter == "alice"
    assert reason is None


def test_attribute_kill_shooter_outside_window_returns_unknown():
    # anchor trails the hit by 3000ms (numerically 3000 LOWER, matching this
    # codebase's countdown clock convention - see ClockTable) - beyond the
    # +2000ms bridge join window (long DBNO bleedouts fall outside this
    # deliberately, same as today's NO_KILL_ANCHOR for anchor-less hits).
    kill_shooters = [{"ms": 97000, "victim": "bob", "shooter": "alice"}]
    shooter, reason = attribute_kill_shooter(100000, "bob", kill_shooters)
    assert shooter is None
    assert reason == NO_KILL_ANCHOR


def test_attribute_kill_shooter_excludes_self_hit():
    kill_shooters = [{"ms": 100000, "victim": "bob", "shooter": "bob"}]
    shooter, reason = attribute_kill_shooter(100000, "bob", kill_shooters)
    assert shooter is None
    assert reason == NO_KILL_ANCHOR


def test_attribute_kill_shooter_closest_ms_wins_among_multiple_candidates():
    kill_shooters = [
        {"ms": 99000, "victim": "bob", "shooter": "far_candidate"},
        {"ms": 99950, "victim": "bob", "shooter": "close_candidate"},
    ]
    shooter, reason = attribute_kill_shooter(100000, "bob", kill_shooters)
    assert shooter == "close_candidate"


def test_attribute_kill_shooter_no_victim_match_returns_unknown():
    kill_shooters = [{"ms": 100000, "victim": "someone_else", "shooter": "alice"}]
    shooter, reason = attribute_kill_shooter(100000, "bob", kill_shooters)
    assert shooter is None
    assert reason == NO_KILL_ANCHOR


def test_attribute_kill_shooter_none_ms_returns_unknown():
    shooter, reason = attribute_kill_shooter(None, "bob", [{"ms": 100000, "victim": "bob", "shooter": "alice"}])
    assert shooter is None
    assert reason == NO_KILL_ANCHOR


def test_identity_chain_uses_nearest_preceding_player_record():
    charlie_owner = bytes.fromhex("c0c0c0c0")
    charlie_tracker = bytes.fromhex("c0c0beef")
    stream = (
        _player_record("alice")
        + _player_record("bob")
        + _player_record("charlie")
        + _uuid_record(charlie_owner, "22222222-2222-2222-2222-222222222222")
        + _tracker_ptr_record(charlie_owner, charlie_tracker)
        + _clock(charlie_tracker, 100000)
        + _hit_event_record(charlie_tracker, hp_after=60, frac_after=0.6, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "charlie"


# --- Regression tests: recycled owner-entity slot must not inherit the
# original player's name (Task 4 investigation) ---
# (bug report: a player's state-entity "owner" handle is only guaranteed to
# identify them for its FIRST uuid/tracker-ptr record. Real data (Border and
# Tower R01) shows the SAME owner handle gets reused later in the round for
# an unrelated, non-player trackable entity (a drone/gadget, in both
# observed cases - never resolving to any of that round's actual rostered
# players) after the original player's tracker zeroes out on death: first a
# zeroed uuid/ptr reset, then a genuinely different real uuid and tracker
# target on that SAME owner handle. The old code joined every uuid/ptr
# record for an owner, not just the first, so the recycled entity's hits
# were misattributed to the original player - fabricating events like a
# second "death" long after the real one. See
# .superpowers/sdd/task-4-investigation-report-3.md for the full byte-level
# trace.)


def test_recycled_owner_slot_does_not_resolve_to_original_player():
    recycled_tracker = bytes.fromhex("dead0af0")
    stream = (
        _init_region()  # bob's real uuid/tracker-ptr on BOB_OWNER -> BOB_TRACKER
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=0)  # bob's real, only death
        # Recycling: BOB_OWNER's uuid resets to zero, then gets reassigned a
        # different real uuid and a different tracker target - exactly the
        # shape observed in Border R01 (owner 2aab1ff0: Yuusha_440's real
        # uuid, then all-zero, then a different real uuid) and Tower R01
        # (owner 9a450bf0, recycled multiple times).
        + _uuid_record(BOB_OWNER, "00000000-0000-0000-0000-000000000000")
        + _tracker_ptr_record(BOB_OWNER, bytes.fromhex("00000000"))
        + _uuid_record(BOB_OWNER, "33333333-3333-3333-3333-333333333333")
        + _tracker_ptr_record(BOB_OWNER, recycled_tracker)
        + _clock(BOB_TRACKER, 50000)
        + _hit_event_record(recycled_tracker, hp_after=0)  # the recycled entity's own hit
    )
    errors: list[dict] = []
    hits = read_hits(stream, [], strict=False, errors=errors)
    # bob's real death still resolves correctly...
    assert len(hits) == 1
    assert hits[0].victim == "bob"
    assert hits[0].hp_after == 0.0
    # ...and the recycled entity's hit is honestly unresolved, never
    # fabricated as bob's (or anyone else's) name.
    assert len(errors) == 1
    assert errors[0]["listener"] == "hits"
    assert "did not resolve to a known player" in errors[0]["error"]
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])


def test_basic_hit_resolves_victim_damage_and_shooter():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        # a kill elsewhere in the round anchors ALICE_WEAPON -> alice
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _ammo_event_record(ALICE_WEAPON, 30)  # the killing trigger pull itself
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 29)  # fires right at the kill above
        + _clock(BOB_TRACKER, 50000)
        + _ammo_event_record(ALICE_WEAPON, 28)  # separate burst, near the hit below
        + _clock(BOB_TRACKER, 49950)
        + _hit_event_record(BOB_TRACKER, hp_after=76, frac_after=0.76, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "bob"
    assert h.shooter == "alice"
    assert h.hp_after == 76.0
    assert round(h.max_hp, 2) == 100.0
    assert round(h.hp_before, 2) == 100.0
    assert round(h.damage, 2) == 24.0
    assert h.is_kill is False
    assert h.headshot is False
    assert h.shooter_unknown_reason is None


def test_hit_with_no_gunfire_correlated_stays_unattributed():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=77, frac_after=0.77, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter is None
    assert h.shooter_unknown_reason == NO_GUNFIRE_CORRELATED


def test_hit_with_gunfire_but_no_kill_anchor():
    weapon = bytes.fromhex("deadbeef")
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _ammo_event_record(weapon, 29)
        + _clock(BOB_TRACKER, 99950)
        + _hit_event_record(BOB_TRACKER, hp_after=80, frac_after=0.8, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter is None
    assert h.shooter_unknown_reason == NO_KILL_ANCHOR


def test_kill_hit_marks_is_kill_and_headshot_from_match_feedback():
    # WHY this fixture changed (issue #6 fix, Task 5): fatal (hp_after==0)
    # hits are now attributed via the eb219b38 killstats bridge only, with
    # no fallback to the weapon/ammo-timing path this stream originally
    # relied on. The test's actual subject - is_kill/headshot flags derived
    # from match_feedback once a shooter is named - is unchanged; the stream
    # just establishes alice as the shooter through the new mechanism
    # (identity-resolved state entity -> killstats relation -> KILL_PROP
    # owner) instead of the old one. Helpers used here are defined later in
    # this file (resolved at call time, not collection time).
    stream = (
        _init_region_with_alice_and_bob()
        + _killstats_relation_record(ALICE_OWNER, ALICE_KILLSTATS)
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_KILLSTATS)
        + _shooter_name_record("alice")
        + _victim_name_record("bob")
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=0)
    )
    # time_in_seconds must match the hit: a zero-HP record the feed does not
    # corroborate at that moment is a down, not the kill (issue #31).
    match_feedback = [MatchUpdate(type="Kill", username="alice", target="bob",
                                  headshot=True, time_in_seconds=99.9)]
    hits = read_hits(stream, match_feedback, strict=True, errors=[])
    (h,) = hits
    assert h.is_kill is True
    assert h.is_dbno is False
    assert h.headshot is True
    assert h.shooter == "alice"
    assert h.hp_after == 0.0
    assert h.max_hp is None  # no frac data on this terminal event - not recoverable
    assert h.hp_before is None
    assert h.damage is None


def test_dbno_then_revive_hp_zero_without_kill_stays_not_a_kill():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 1)
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=0)  # DBNO, not a real kill
    )
    hits = read_hits(stream, [], strict=True, errors=[])  # bob never actually dies
    (h,) = hits
    assert h.hp_after == 0.0
    assert h.is_kill is False
    assert h.is_dbno is True   # now named explicitly, not just "not a kill"


def test_bracket_tolerance_exactly_at_boundary_still_attributes():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _ammo_event_record(ALICE_WEAPON, 2)  # the killing trigger pull itself
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 1)
        + _clock(BOB_TRACKER, 99800)  # exactly 100ms after the ammo event's ms
        + _hit_event_record(BOB_TRACKER, hp_after=70, frac_after=0.7, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter == "alice"


def test_bracket_tolerance_just_outside_boundary_stays_unattributed():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 1)
        + _clock(BOB_TRACKER, 99799)  # 101ms after the ammo event's ms
        + _hit_event_record(BOB_TRACKER, hp_after=70, frac_after=0.7, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter is None
    assert h.shooter_unknown_reason == NO_GUNFIRE_CORRELATED


def test_ammo_events_within_gap_threshold_form_one_burst():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _ammo_event_record(ALICE_WEAPON, 3)  # the killing trigger pull itself
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 2)
        + _clock(BOB_TRACKER, 98000)  # 1900ms later - within the 2500ms continuation gap
        + _ammo_event_record(ALICE_WEAPON, 1)
        + _clock(BOB_TRACKER, 99000)  # outside either single event's own +-100ms window,
                                      # only bracketed because both events merged into one burst
        + _hit_event_record(BOB_TRACKER, hp_after=65, frac_after=0.65, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter == "alice"


# --- Regression tests: trade-kill self-attribution bug ---
# (bug report: two players trading shots near-simultaneously - one lands a
# kill while the other's weapon separately hits the killer within the same
# tolerance window - could have BOTH weapons' bursts bracket the same kill
# anchor's ms, so _build_weapon_shooter_map mapped both to the kill's
# shooter. _attribute_shooter then returned the first *mapped* bracketing
# entity for the hit on the killer himself, without checking whether that
# shooter was also the hit's own victim - i.e. the killer was reported as
# shooting himself. Real-world case: Calypso R01, alvaggs. kills GodIyWrx at
# 51.256s; GodIyWrx's own earlier shot (51.502s, 42 dmg) was misattributed
# to alvaggs. instead of staying unknown (GodIyWrx has zero kills anywhere
# in the match, so kill-anchoring alone can't name him - see
# docs/research/phase-2-findings.md session 10 and
# .superpowers/sdd/task-4-investigation-report.md for the full trace).)

ALICE_TRACKER = bytes.fromhex("a11cbeef")
ALICE_OWNER = bytes.fromhex("a11ce001")
ALICE_UUID = "22222222-2222-2222-2222-222222222222"
BOB_WEAPON = bytes.fromhex("b0bb0000")
CHARLIE_WEAPON = bytes.fromhex("c4a271e0")


def _init_region_with_alice_and_bob() -> bytes:
    # Both alice and bob need resolvable trackers here (unlike the default
    # _init_region, which only wires up bob) - alice is the hit's victim in
    # these tests, and her identity has to come from the same tracker chain
    # as any other player for read_hits to resolve her name at all.
    return (
        # Each player's uuid/tracker-ptr pair must come immediately after
        # THEIR OWN player record - the identity chain resolves a uuid
        # record's owner to the nearest *preceding* player record in stream
        # order (see _build_identity_chain), so interleaving is load-bearing
        # here, not cosmetic.
        _player_record("alice")
        + _uuid_record(ALICE_OWNER, ALICE_UUID)
        + _tracker_ptr_record(ALICE_OWNER, ALICE_TRACKER)
        + _player_record("bob")
        + _uuid_record(BOB_OWNER, BOB_UUID)
        + _tracker_ptr_record(BOB_OWNER, BOB_TRACKER)
    )


def test_self_attribution_from_trade_kill_excluded_falls_back_to_unknown():
    # alice kills someone_else with ALICE_WEAPON at ms=100000 (anchors
    # ALICE_WEAPON -> alice). BOB_WEAPON fires once at ms=99900 - only 100ms
    # from the kill's ms, exactly at KILL_MS_TOLERANCE's inclusive boundary -
    # so its burst ALSO brackets the kill anchor and gets mapped to alice
    # too (both weapons -> alice, not just ALICE_WEAPON; confirmed by
    # instrumenting _build_weapon_shooter_map directly). BOB_WEAPON's same
    # single event is also what brackets the actual hit on alice at
    # ms=99900. Before the fix: whichever weapon dict-iteration returned
    # first (ALICE_WEAPON, mapped to alice) was credited as the shooter of a
    # hit whose victim is also alice - "alice shot herself". Fixed code
    # excludes any candidate mapped to the same name as the hit's own
    # victim; here BOTH candidates get excluded on that basis (not because
    # one of them was absent from the map), so the honest result is unknown.
    stream = (
        _init_region_with_alice_and_bob()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 10)  # alice's kill shot
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(BOB_WEAPON, 5)  # the trade shot that actually hit alice
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(ALICE_TRACKER, hp_after=70, frac_after=0.7, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "alice"
    assert h.shooter is None
    assert h.shooter_unknown_reason == NO_KILL_ANCHOR


def test_self_attribution_excluded_falls_through_to_other_mapped_weapon():
    # Same trade-kill setup, but this time a THIRD weapon (CHARLIE_WEAPON,
    # anchored by charlie's own separate kill elsewhere in the round) also
    # brackets the hit on alice. The self-match (ALICE_WEAPON -> alice) must
    # be skipped, but a genuinely different, correctly-mapped shooter should
    # still be returned rather than falling all the way through to unknown.
    # ms values decrease monotonically through the stream (matching the
    # real round-clock countdown every other test in this file relies on) -
    # load-bearing here, since _group_bursts's gap check only splits a burst
    # on a *decreasing* ms jump; getting the direction wrong silently merges
    # bursts that should stay separate.
    stream = (
        _init_region_with_alice_and_bob()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 10)  # alice's kill shot - anchors ALICE_WEAPON -> alice
        + _clock(BOB_TRACKER, 99500)
        + _ammo_event_record(ALICE_WEAPON, 9)  # alice's weapon still firing (one continuous burst)
        + _clock(BOB_TRACKER, 99000)
        + _ammo_event_record(ALICE_WEAPON, 8)  # burst now spans 99000..99950, brackets the trade hit below
        + _clock(BOB_TRACKER, 99000)
        + _ammo_event_record(CHARLIE_WEAPON, 2)  # charlie's weapon, exactly at the trade hit's ms
        + _clock(BOB_TRACKER, 99000)
        + _hit_event_record(ALICE_TRACKER, hp_after=70, frac_after=0.7, frac_before=1.0)
        + _clock(BOB_TRACKER, 50000)
        + _kill_event_record(CHARLIE_WEAPON)
        + _shooter_name_record("charlie")
        + _victim_name_record("someone_else_again")
        + _clock(BOB_TRACKER, 49950)
        + _ammo_event_record(CHARLIE_WEAPON, 1)  # charlie's own separate kill shot, far from the trade
                                                   # window (gap > BURST_GAP_MS keeps it a separate burst)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "alice"
    assert h.shooter == "charlie"
    assert h.shooter_unknown_reason is None


def test_unresolvable_victim_tracker_lenient_records_error_and_skips():
    unknown_tracker = bytes.fromhex("ffffffff")
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(unknown_tracker, hp_after=50, frac_after=0.5, frac_before=1.0)
        + _clock(BOB_TRACKER, 99950)
        + _hit_event_record(BOB_TRACKER, hp_after=90, frac_after=0.9, frac_before=1.0)
    )
    errors = []
    hits = read_hits(stream, [], strict=False, errors=errors)
    assert len(hits) == 1
    assert hits[0].victim == "bob"
    assert len(errors) == 1
    assert errors[0]["listener"] == "hits"


def test_unresolvable_victim_tracker_raises_strict():
    unknown_tracker = bytes.fromhex("ffffffff")
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(unknown_tracker, hp_after=50, frac_after=0.5, frac_before=1.0)
    )
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])


# --- Regression tests: hits.py must reuse proplog's hardened primitives ---
# (bug report: recparser/hits.py hand-rolled raw byte slicing in three places
# instead of calling proplog.read_typed_value / is_continuation_form /
# full_form_handle, silently fabricating values or crashing with bare
# struct.error/IndexError on truncated streams.)


def test_truncated_hp_after_raises_strict():
    # Bug 1: hp_after value truncated to 2 of 4 bytes, at the true end of the
    # stream. Old code: int.from_bytes(stream[i+5:i+9], "little") silently
    # clips and fabricates a value with no error at all.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _full_form(BOB_TRACKER, HIT_PROP, 0x04, b"\x00\x00")
    )
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])


def test_truncated_hp_after_lenient_records_error_and_keeps_earlier_hit():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=90, frac_after=0.9, frac_before=1.0)
        + _clock(BOB_TRACKER, 99950)
        + _full_form(BOB_TRACKER, HIT_PROP, 0x04, b"\x00\x00")
    )
    errors = []
    hits = read_hits(stream, [], strict=False, errors=errors)
    assert len(hits) == 1
    assert hits[0].hp_after == 90.0
    assert len(errors) == 1
    assert errors[0]["listener"] == "hits"


def test_truncated_ammo_mag_raises_strict():
    # Bug 1 (ammo variant): mag value truncated to 2 of 4 bytes, at EOF.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _full_form(ALICE_WEAPON, AMMO_PROP, 0x04, b"\x00\x00")
    )
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])


def test_truncated_ammo_mag_lenient_records_error_and_continues():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _ammo_event_record(ALICE_WEAPON, 29)
        + _clock(BOB_TRACKER, 50000)
        + _full_form(ALICE_WEAPON, AMMO_PROP, 0x04, b"\x00\x00")
    )
    errors = []
    hits = read_hits(stream, [], strict=False, errors=errors)  # no hit events - just must not crash
    assert hits == []
    assert len(errors) == 1
    assert errors[0]["listener"] == "hits"


def test_truncated_frac_continuation_float_raises_strict():
    # Bug 2 (variant A): a 22-form continuation's float value is truncated to
    # 2 of 4 bytes, at EOF. Old code: struct.unpack("<f", raw) raises a bare
    # struct.error, uncaught, in both strict and lenient mode.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _full_form(BOB_TRACKER, HIT_PROP, 0x04, (76).to_bytes(4, "little"))
        + _continuation(FRAC_AFTER_PROP, 0x04, b"\x00\x00")
    )
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])


def test_continuation_type_byte_past_end_raises_strict():
    # Bug 2 (variant B): a 22-form continuation's marker+prop hash are
    # present but the stream ends before the type byte. Old code:
    # type_byte = stream[p + 5] raises a bare IndexError, uncaught, in both
    # strict and lenient mode.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _full_form(BOB_TRACKER, HIT_PROP, 0x04, (76).to_bytes(4, "little"))
        + b"\x22" + FRAC_AFTER_PROP
    )
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])


def test_truncated_frac_continuation_lenient_records_error_and_keeps_hit():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=90, frac_after=0.9, frac_before=1.0)
        + _clock(BOB_TRACKER, 99950)
        + _full_form(BOB_TRACKER, HIT_PROP, 0x04, (76).to_bytes(4, "little"))
        + _continuation(FRAC_AFTER_PROP, 0x04, b"\x00\x00")
    )
    errors = []
    hits = read_hits(stream, [], strict=False, errors=errors)
    assert len(hits) == 2
    assert hits[0].hp_after == 90.0
    assert hits[1].hp_after == 76.0
    # continuation walk stopped at the error - the hit itself (already
    # successfully parsed) is kept, but its frac data (and anything derived
    # from it) is unavailable, same as the existing "no frac data" case.
    assert hits[1].max_hp is None
    assert hits[1].hp_before is None
    assert hits[1].damage is None
    assert len(errors) == 1
    assert errors[0]["listener"] == "hits"


# --- Regression tests: systematic bounds-safety sweep (round 2) ---
# (bug report: 5 more raw-byte-slicing bugs found in hits.py after the first
# fix cycle - bare IndexErrors escaping uncaught, and one that never raises
# at all: a truncated PLAYER_SIG name record silently corrupted a real
# Hit.victim value with errors == [] in both strict and lenient mode.)


def test_hit_record_type_byte_missing_at_eof_raises_strict():
    # HIT_PROP match's full-form header ends exactly at the buffer's end -
    # no type byte at all. Old code: `stream[i + 4] != 0x04` raised a bare
    # IndexError, uncaught, in both strict and lenient mode.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + b"\x23" + BOB_TRACKER + b"\x00\x00\x00\x00" + HIT_PROP
    )
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])


def test_hit_record_type_byte_missing_at_eof_lenient_records_error():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=90, frac_after=0.9, frac_before=1.0)
        + _clock(BOB_TRACKER, 99950)
        + b"\x23" + BOB_TRACKER + b"\x00\x00\x00\x00" + HIT_PROP
    )
    errors = []
    hits = read_hits(stream, [], strict=False, errors=errors)
    assert len(hits) == 1
    assert hits[0].hp_after == 90.0
    assert len(errors) == 1
    assert errors[0]["listener"] == "hits"


def test_ammo_record_type_byte_missing_at_eof_raises_strict():
    # AMMO_PROP variant of the same bug.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + b"\x23" + ALICE_WEAPON + b"\x00\x00\x00\x00" + AMMO_PROP
    )
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])


def test_ammo_record_type_byte_missing_at_eof_lenient_records_error():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _ammo_event_record(ALICE_WEAPON, 29)
        + _clock(BOB_TRACKER, 50000)
        + b"\x23" + ALICE_WEAPON + b"\x00\x00\x00\x00" + AMMO_PROP
    )
    errors = []
    hits = read_hits(stream, [], strict=False, errors=errors)  # no hit events - just must not crash
    assert hits == []
    assert len(errors) == 1
    assert errors[0]["listener"] == "hits"


def test_kill_anchor_shooter_name_length_byte_missing_at_eof_no_crash():
    # `_parse_string`'s `ln = stream[at]` raised a bare IndexError if the
    # string's length byte itself is past the end of the stream. Fixed code
    # treats this shooter-name candidate as not-a-match (no more occurrences
    # to try in the window) - the kill anchor simply never materializes.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + b"\x22" + SHOOTER_NAME_PROP  # no length byte, no name - literal EOF
    )
    hits = read_hits(stream, [], strict=False, errors=[])
    assert hits == []
    hits = read_hits(stream, [], strict=True, errors=[])
    assert hits == []


def test_kill_anchor_truncated_shooter_name_drops_anchor_not_corrupted():
    # `_parse_string`'s body slice silently clipped/overran when the claimed
    # name length ran past the stream instead of raising. Fixed code must
    # not fabricate a garbled shooter string from this - the kill anchor is
    # dropped (shooter stays None), so the eventual hit is correctly
    # "no kill anchor" rather than attributed to corrupted text.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + b"\x22" + SHOOTER_NAME_PROP + bytes([255]) + b"ali"  # claims 255 bytes, ~3 given
        + _victim_name_record("bob")
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 1)
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=70, frac_after=0.7, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=False, errors=[])
    (h,) = hits
    assert h.shooter is None
    assert h.shooter_unknown_reason == NO_KILL_ANCHOR
    # this is a "not a match" skip in a structural scan with no strict/errors
    # plumbing of its own (see _extract_kill_anchors's docstring) - strict
    # mode does not raise for it either.
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter is None


def test_identity_chain_player_record_length_byte_missing_at_eof_no_crash():
    # `_build_identity_chain`'s player-record loop: `ln = stream[i + 5]`
    # raised a bare IndexError if a PLAYER_SIG match sits at EOF with no
    # length byte following. Fixed code treats it as not a valid player
    # record and skips it - no players resolved, but no crash either.
    stream = _clock(BOB_TRACKER, 100000) + PLAYER_SIG  # PLAYER_SIG right at EOF
    hits = read_hits(stream, [], strict=False, errors=[])
    assert hits == []
    hits = read_hits(stream, [], strict=True, errors=[])
    assert hits == []


def test_identity_chain_truncated_player_name_skips_record_not_corrupts():
    # The worst bug: `_build_identity_chain`'s player-name body slice
    # (`stream[i + 6:i + 6 + ln]`) never raises - bytes slicing silently
    # clips/overruns instead. A record declaring a far-too-long name with
    # only a few real bytes present, at EOF, used to be silently accepted:
    # the (corrupted) decoded text became a real player name in the
    # identity chain, and if it happened to be "nearest preceding" for some
    # tracker, that corrupted text became an actual Hit.victim value - with
    # errors == [] in both strict and lenient mode. Fixed code must instead
    # treat this player record as unusable, so bob's tracker never resolves
    # and the *existing* "did not resolve to a known player" error path
    # fires - proving no corrupted string is ever handed back as data.
    stream = (
        PLAYER_SIG + bytes([200]) + b"bob1"  # claims 200 bytes, only "bob1" (4) given
        + _uuid_record(BOB_OWNER, BOB_UUID)
        + _tracker_ptr_record(BOB_OWNER, BOB_TRACKER)
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=90, frac_after=0.9, frac_before=1.0)
    )
    errors = []
    hits = read_hits(stream, [], strict=False, errors=errors)
    assert hits == []
    assert len(errors) == 1
    assert errors[0]["listener"] == "hits"
    assert "did not resolve" in errors[0]["error"]
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])


def test_uuid_content_truncated_but_coincidentally_dash_valid_still_rejected():
    # `stream[i + 5:i + 5 + 36]` silently clipped when the uuid content ran
    # past EOF instead of raising - and the existing "4 dashes" validation
    # doesn't check *length*, only dash count, so a truncated uuid string
    # cut right after its 4th dash still passes that check. Old code:
    # "11111111-1111-1111-1111" (24 of the real 36 chars, but still exactly
    # 4 dashes) was silently accepted as a legitimate uuid_owners candidate -
    # this is the "found a match but the record is actually truncated,
    # accepted anyway" bug class, not a legitimate "not a match" skip. Fixed
    # code's length bounds check correctly rejects it as truncated, so bob's
    # tracker fails to resolve and surfaces via the existing "did not
    # resolve to a known player" error path instead of quietly succeeding
    # off the back of an incomplete record.
    truncated_uuid = BOB_UUID[:24].encode()  # "11111111-1111-1111-1111"
    assert truncated_uuid.count(b"-") == 4  # confirms the coincidence this test relies on
    stream = (
        _clock(BOB_TRACKER, 100000)
        + _player_record("bob")
        + _tracker_ptr_record(BOB_OWNER, BOB_TRACKER)
        + _hit_event_record(BOB_TRACKER, hp_after=90, frac_after=0.9, frac_before=1.0)
        + b"\x23" + BOB_OWNER + b"\x00\x00\x00\x00"
        + UUID_PROP + bytes([0x24]) + truncated_uuid  # claims 36 bytes, only 24 given, at EOF
    )
    errors = []
    hits = read_hits(stream, [], strict=False, errors=errors)
    assert hits == []
    assert len(errors) == 1
    assert "did not resolve" in errors[0]["error"]
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])


def test_tracker_ptr_truncated_target_handle_skipped_no_crash():
    # `stream[i + 4:i + 8]` (the tracker-pointer's own target handle) was
    # left as a raw slice even after the round-1 fix cycle (noted explicitly
    # as out of scope then). It silently clips if the target handle bytes
    # run past EOF. Fixed code skips this ptr candidate instead of accepting
    # a short/corrupted handle - no crash, and no ptr entry gets recorded.
    stream = (
        _clock(BOB_TRACKER, 100000)
        + _player_record("bob")
        + _uuid_record(BOB_OWNER, BOB_UUID)
        + b"\x23" + BOB_OWNER + b"\x00\x00\x00\x00" + TRACKER_PTR_PROP + b"\xbe\xef"  # only 2/4 bytes
    )
    hits = read_hits(stream, [], strict=False, errors=[])
    assert hits == []
    hits = read_hits(stream, [], strict=True, errors=[])
    assert hits == []


def test_identity_chain_rejects_uuid_owner_without_23_marker():
    # Bug 3: the manual uuid_owners check only verified 4 bytes of zero
    # padding before the record, never the leading 0x23 full-form marker
    # byte that full_form_handle also checks. Construct a record with valid
    # zero-padding but a wrong marker byte - old code accepts it anyway and
    # wrongly resolves bob's tracker; full_form_handle correctly rejects it.
    stream = (
        _player_record("bob")
        + b"\xff" + BOB_OWNER + b"\x00\x00\x00\x00"
        + UUID_PROP + bytes([0x24]) + BOB_UUID.encode()
        + _tracker_ptr_record(BOB_OWNER, BOB_TRACKER)
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=90, frac_after=0.9, frac_before=1.0)
    )
    errors = []
    hits = read_hits(stream, [], strict=False, errors=errors)
    assert hits == []
    assert len(errors) == 1
    assert errors[0]["listener"] == "hits"


# --- Regression tests: tracker-pointer marker-byte relaxation (Task 3 fix) ---
# (bug report: _build_identity_chain's ptrs loop used full_form_handle, which
# requires a leading 0x23 marker byte nine bytes back - but real tracker-
# pointer records don't reliably carry 0x23 there. Fixed code only checks the
# zero-padding immediately before the prop hash, per
# tools/research/scratch_tracker_identity.py's "(any marker)" finding. The
# fix also added a bounds guard - the research script's own approach had no
# protection against a match too close to the start of the stream - covered
# here too.)


def test_tracker_ptr_with_non_0x23_marker_still_resolves_victim():
    # Real-world observed marker byte (0x1b), not the 0x23 every other owner
    # lookup in this file relies on. Old code (full_form_handle-based) would
    # reject this record outright - stream[prop_offset - 9] != 0x23 - so
    # bob's tracker would never resolve and this hit would instead hit the
    # existing "did not resolve to a known player" error path. Fixed code
    # must still produce a correct Hit for bob through the full read_hits
    # entry point.
    stream = (
        _player_record("bob")
        + _uuid_record(BOB_OWNER, BOB_UUID)
        + _tracker_ptr_record(BOB_OWNER, BOB_TRACKER, marker=0x1b)
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=90, frac_after=0.9, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "bob"
    assert h.hp_after == 90.0


def test_tracker_ptr_small_offset_does_not_crash():
    # Smoke test only - NOT a regression test for the `i < 8` guard in
    # hits.py's ptrs loop. That guard is confirmed dead code under current
    # invariants (see the comment above it in hits.py): for i in [0,3] the
    # zero-padding check alone already rejects, and for i in [4,7] a
    # TRACKER_PTR_PROP match forces stream[i-8:i-4] to be empty too, so it
    # can never equal a real 4-byte owner handle - no byte layout can make
    # `i < 8` the deciding factor, so no test can exercise it as
    # load-bearing. This just confirms a small-offset match doesn't crash,
    # with no HIT_PROP present so the identity chain's output is unobserved
    # either way.
    i = 6
    stream = b"\x00" * i + TRACKER_PTR_PROP + BOB_TRACKER + _clock(BOB_TRACKER, 100000)
    hits = read_hits(stream, [], strict=False, errors=[])
    assert hits == []
    hits = read_hits(stream, [], strict=True, errors=[])
    assert hits == []


# --- New: fatal-hit attribution via killstats bridge (GitHub issue #6 fix) ---

ALICE_KILLSTATS = bytes.fromhex("a11c5000")


def test_fatal_hit_shooter_resolved_via_killstats_bridge():
    # alice is the TRUE shooter of bob's fatal hit, established purely via
    # the eb219b38 kill-stats bridge (identity-resolved state entity ->
    # kill-stats entity that owns the KILL_PROP anchoring this kill) - no
    # weapon/ammo-burst timing correlation is involved for hp_after==0 hits
    # after this fix.
    stream = (
        _init_region_with_alice_and_bob()
        + _killstats_relation_record(ALICE_OWNER, ALICE_KILLSTATS)
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_KILLSTATS)
        + _shooter_name_record("alice")
        + _victim_name_record("bob")
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "bob"
    assert h.shooter == "alice"
    assert h.shooter_unknown_reason is None


def test_fatal_hit_without_killstats_relation_stays_honest_unknown():
    # KILL_PROP anchor exists (with a correct, victim-matched feed name) but
    # no eb219b38 relation links its owner to any identity-resolved player -
    # per this fix there is no fallback to weapon-timing for fatal hits, so
    # this must be an honest unknown, not the old feed-name guess.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_KILLSTATS)  # no relation record for this owner at all
        + _shooter_name_record("alice")
        + _victim_name_record("bob")
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "bob"
    assert h.shooter is None
    assert h.shooter_unknown_reason == NO_KILL_ANCHOR


def test_non_fatal_hit_still_uses_weapon_timing_path_unchanged():
    # hp_after > 0 (chip damage, no kill) must still go through the
    # existing attribute_shooter/weapon-timing path - this fix's scope is
    # fatal hits only (out of scope: non-fatal hits, per the design doc).
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _ammo_event_record(ALICE_WEAPON, 6)  # the killing trigger pull itself
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 5)
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=65, frac_after=0.65, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.hp_after == 65.0
    assert h.shooter == "alice"  # via the unchanged weapon-timing path, not the bridge


# --- Integration tests: 3 real footage-verified matches (Task 4) ---
#
# Ground truth for these assertions comes from two sources, cross-checked
# against each other:
#  - docs/research/phase-2-findings.md session 10's footage-verified findings
#    (Calypso R01's alvaggs./ItzzSpencee/GodIyWrx/Patistrixs sequence, Tower
#    R01's Xquiset/xELiTE NINJAx19 sequence and its two known gaps).
#  - the project owner re-watching the actual replay footage during this
#    plan's Task 4 (not just trusting the research doc's prose transcription)
#    for everything not already covered above, including two real bugs this
#    reconciliation surfaced and fixed (see GitHub issues and
#    task-4-investigation-report-2.md / -3.md): the cross-firefight shooter-
#    attribution leak (accepted as a known limit, GitHub issue #6) and the
#    identity-chain owner-slot recycling bug (fixed, commits 38625b5/7b719de).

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
BORDER = Path(os.environ.get(
    "REC_SAMPLE_BORDER",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"
    r"\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec",
))


def _find(hits, victim, time_secs):
    for h in hits:
        if h["victim"] == victim and abs(h["timeSecs"] - time_secs) < 0.01:
            return h
    raise AssertionError(f"no hit found for victim={victim!r} at t={time_secs}")


@pytest.mark.skipif(not CALYPSO.exists(), reason="Calypso real sample not present")
def test_calypso_r01_hits_match_footage():
    d = parse_round(CALYPSO, strict=False)
    assert d["_errors"] == []
    hits = d["hits"]
    assert len(hits) == 11
    assert sum(1 for h in hits if not h["derived"]) == 10
    assert sum(1 for h in hits if h["derived"]) == 1

    # One record that used to be counted here was YoJansen going 0 -> 20 HP at
    # t=12.493: his revive after the down at 51.791, not damage. Dropped since
    # 2026-08-23, so the decoded count is 10 rather than 11.
    (yo_down,) = [h for h in hits if h["victim"] == "YoJansen" and h["hpAfter"] == 0]
    assert yo_down["isDBNO"] is True
    assert not any(h["victim"] == "YoJansen" and h["hpAfter"] == 20 for h in hits)

    h = _find(hits, "alvaggs.", 77.967)
    assert h["shooter"] == "ItzzSpencee"
    assert h["hpAfter"] == 76.0
    assert h["isKill"] is False

    # Issues #7 / #30: the kill feed reports ItzzSpencee -> Konqcr (headshot)
    # as a real kill, but no hp_after=0 record exists anywhere in the stream
    # for Konqcr's tracker - the signal is absent, not mis-decoded. The
    # non-lethal hit is still all the stream actually carries, so it stays
    # isKill=False; the kill itself is now represented by a derived hit.
    h = _find(hits, "Konqcr", 157.482)
    assert h["shooter"] == "ItzzSpencee"
    assert h["hpAfter"] == 76.0
    assert h["isKill"] is False
    assert h["derived"] is False

    (konqcr_kill,) = [h for h in hits if h["victim"] == "Konqcr" and h["derived"]]
    assert konqcr_kill["shooter"] == "ItzzSpencee"
    assert konqcr_kill["isKill"] is True
    assert konqcr_kill["headshot"] is True
    assert konqcr_kill["hpAfter"] == 0.0
    assert konqcr_kill["hpBefore"] == 76.0   # last HP the stream did record
    assert konqcr_kill["damage"] is None     # missing span may be several bullets

    # Every kill the feed reports is now represented.
    feed_kills = sum(1 for m in d["matchFeedback"]
                     if (m.get("type") or {}).get("name") == "Kill")
    assert sum(1 for h in hits if h["isKill"]) == feed_kills == 4

    h = _find(hits, "GodIyWrx", 51.502)
    assert h["shooter"] == "alvaggs."
    assert h["isKill"] is True
    assert h["headshot"] is True

    h = _find(hits, "alvaggs.", 4.705)
    assert h["shooter"] == "Patistrixs"
    assert h["isKill"] is True

    h = _find(hits, "KuuipolaniK", 39.161)
    assert h["shooter"] == "GreasyJam"
    assert h["isKill"] is True
    assert h["headshot"] is True

    # Known limitation (GitHub issue #4): GodIyWrx has zero kills anywhere in
    # this round, so kill-anchored attribution structurally can't name him -
    # the decoder correctly reports "unknown" here rather than a guess, even
    # though footage confirms he's the real shooter of this 42-damage hit on
    # alvaggs. (this was the original session-10 research's flagship
    # validation, before the trade-kill self-attribution bug existed - see
    # docs/research/phase-2-findings.md session 10 and
    # task-4-investigation-report-2.md for why fixing that bug correctly
    # downgrades this from "confidently wrong" to "honestly unknown" rather
    # than restoring the old guess).
    h = _find(hits, "alvaggs.", 51.502)
    assert h["shooter"] is None
    assert h["shooterUnknownReason"] == "no_kill_anchor"
    assert round(h["damage"], 1) == 42.0

    # Fixed (GitHub issue #6, 2026-07-30): the cross-firefight leak that
    # confidently named alvaggs. as this hit's shooter is gone - fatal-hit
    # attribution now goes through the killstats bridge (an entity relation
    # independent of weapon-fire timing), not the timing map that produced
    # the wrong name. The real shooter was KuuipolaniK, DBNO'ing YoJansen in
    # a different location - but that specific down never got a KILL_PROP
    # at all (YoJansen was later revived, so there's genuinely no kill to
    # anchor from), so the honest result is now "unknown", not a guess.
    h = _find(hits, "YoJansen", 51.791)
    assert h["shooter"] is None
    assert h["shooterUnknownReason"] == "no_kill_anchor"
    assert h["isKill"] is False


@pytest.mark.skipif(not TOWER.exists(), reason="Tower real sample not present")
def test_tower_r01_hits_match_footage():
    d = parse_round(TOWER, strict=False)
    hits = d["hits"]
    assert len(hits) == 10

    # 2 hits belong to a recycled owner-entity slot (a drone/gadget, not a
    # real player) and correctly surface as lenient errors instead of being
    # misattributed to a real roster name - see
    # task-4-investigation-report-3.md.
    hit_errors = [e for e in d["_errors"] if e["listener"] == "hits"]
    assert len(hit_errors) == 2

    h = _find(hits, "xELiTE NINJAx19", 95.09)
    assert h["shooter"] == "Xquiset"
    assert h["hpAfter"] == 78.0

    h = _find(hits, "im.sad", 94.776)
    assert h["shooter"] == "Xquiset"
    assert h["isKill"] is True
    assert h["headshot"] is True

    h = _find(hits, "TalonTerror69", 94.078)
    assert h["shooter"] == "Xquiset"
    assert round(h["damage"], 1) == 28.0

    h = _find(hits, "Ghostie6767", 91.595)
    assert h["shooter"] == "TalonTerror69"
    assert h["isKill"] is True

    h = _find(hits, "Rollerfor_life", 69.901)
    assert h["shooter"] == "Doz3rr"
    assert h["isKill"] is True

    # Known gap (session-10 research): this hit has zero correlated gunfire
    # within tolerance on any weapon - the decoder correctly reports
    # "unknown" rather than guessing.
    h = _find(hits, "Xquiset", 97.077)
    assert h["shooter"] is None
    assert h["shooterUnknownReason"] == "no_gunfire_correlated"

    # Known gap (session-10 research, unrelated to issues #4/#6): this is a
    # footage-confirmed real kill by Xquiset, but no weapon's ammo-burst
    # brackets this hit's ms at all ("no_gunfire_correlated" - checked and
    # short-circuited before shooter/match_feedback pair-matching ever runs,
    # see _attribute_shooter), so it surfaces as an unattributed non-kill
    # instead of a real kill, rather than a guess. Per the session-10
    # findings doc: "no correlated ammo decrement at all... not yet
    # root-caused" - a decode gap in the ammo-fire signal itself, not the
    # separate kill-feed-spelling mismatch that affects this same victim's
    # OTHER name ("ELiTENINJA00989" vs "xELiTE NINJAx19") elsewhere.
    h = _find(hits, "xELiTE NINJAx19", 59.393)
    assert h["shooter"] is None
    assert h["isKill"] is False
    assert h["shooterUnknownReason"] == "no_gunfire_correlated"


@pytest.mark.skipif(not BORDER.exists(), reason="Border real sample not present")
def test_border_r01_hits_match_footage():
    d = parse_round(BORDER, strict=False)
    hits = d["hits"]
    assert len(hits) == 24
    assert sum(1 for h in hits if not h["derived"]) == 23
    assert sum(1 for h in hits if h["derived"]) == 1

    kills = [h for h in hits if h["isKill"]]
    assert len(kills) == 9

    # This round's trusted phase-1 kill-feed reports 9 real kills, and all 9
    # are now represented. The gap used to be 8: GreasyJam -> wiseIdea
    # (headshot, ~134s) has no hp_after=0 record anywhere in the stream for
    # wiseIdea's tracker - the signal is absent, not mis-decoded (issues #7 /
    # #30) - so that kill is now a derived hit rather than a silent omission.
    # The other former gap here (Yuusha_440 -> xXnice_NinjaXx credited to
    # BallCradler) was fixed by the killstats bridge (issue #6, 2026-07-30).
    (wise,) = [h for h in hits if h["derived"]]
    assert wise["victim"] == "wiseIdea"
    assert wise["shooter"] == "GreasyJam"
    assert wise["headshot"] is True
    assert wise["hpAfter"] == 0.0
    assert wise["damage"] is None
    h = _find(hits, "xXnice_NinjaXx", 70.972)
    assert h["shooter"] == "Yuusha_440"
    assert h["hpAfter"] == 0.0
    assert h["isKill"] is True
    assert h["headshot"] is True

    # Footage-confirmed by the project owner (2026-07-17): of GreasyJam's 5
    # non-kill hits, 4 (t=134.763/134.658/134.518/94.95) are real gunfire
    # from two shooters (wiseIdea x3, then WonderWaffles16 x1) - both have
    # zero kills anywhere in this round, so kill-anchored attribution
    # correctly can't name either one ("no_kill_anchor": a weapon brackets
    # the hit, but that weapon never appears in a kill anchor). Confirmed
    # correct, not a bug: the hit count and grouping (3 then 1) match
    # exactly what the project owner saw on replay. The 5th, earlier hit
    # (t=139.303) is a different, already-honest gap the project owner
    # wasn't asked about - no weapon at all brackets its timestamp
    # ("no_gunfire_correlated") - so it doesn't need footage confirmation,
    # just correct accounting here.
    greasyjam_hits = [h for h in hits if h["victim"] == "GreasyJam" and not h["isKill"]]
    assert len(greasyjam_hits) == 5
    assert sum(h["shooterUnknownReason"] == "no_kill_anchor" for h in greasyjam_hits) == 4
    assert sum(h["shooterUnknownReason"] == "no_gunfire_correlated" for h in greasyjam_hits) == 1
    assert all(h["shooter"] is None for h in greasyjam_hits)

    h = _find(hits, "Xquiset", 152.507)
    assert h["shooter"] == "BallCradler"
    assert h["isKill"] is True
    assert h["headshot"] is True

    h = _find(hits, "Effectss.", 111.009)
    assert h["shooter"] == "xXnice_NinjaXx"
    assert h["isKill"] is True

    h = _find(hits, "WonderWaffles16", 94.88)
    assert h["shooter"] == "GreasyJam"
    assert h["isKill"] is True

    h = _find(hits, "GreasyJam", 86.182)
    assert h["shooter"] == "xXnice_NinjaXx"
    assert h["isKill"] is True

    h = _find(hits, "Yuusha_440", 47.476)
    assert h["shooter"] == "marshmei"
    assert h["isKill"] is True

    h = _find(hits, "marshmei", 29.89)
    assert h["shooter"] == "refrag.."
    assert h["isKill"] is True

    h = _find(hits, "BallCradler", 12.276)
    assert h["shooter"] == "refrag.."
    assert h["isKill"] is True
    assert h["headshot"] is True

    # Recycled owner-entity slot (a drone/gadget) correctly surfaces as an
    # honest lenient error instead of fabricating a second, impossible
    # "death" for Yuusha_440 (Siege has no mid-round respawn) - see
    # task-4-investigation-report-3.md.
    hit_errors = [e for e in d["_errors"] if e["listener"] == "hits"]
    assert len(hit_errors) == 1


# --- Derived fatal hits (GitHub issue #30) ---
# About 20% of kills carry no hpAfter==0 record at all. This is a source-data
# gap, not a decode gap: corpus-wide every one of 3576 in-region 252676c9
# occurrences is 23-form/type 0x04 and already decoded, and the victim's HP
# trace runs right up to the kill (186 of 193 within 5s) before stopping at a
# nonzero value. The kill feed independently establishes that a fatal blow
# landed and who landed it, so a fatal Hit is derived from it - flagged
# `derived=True`, with `damage` left None because the missing span may cover
# several bullets. STATE_PROP (e788f6a5) fires within 0-1s of the death in 189
# of 202 such kills and supplies a precise timestamp when present.

STATE_PROP = bytes.fromhex("e788f6a5")
BORDER_MATCH = BORDER.parent


def _state_record(tracker: bytes, value: int = 4) -> bytes:
    return _full_form(tracker, STATE_PROP, 0x04, value.to_bytes(4, "little"))


def _kill_feed(shooter: str, victim: str, secs: float, headshot: bool = False):
    return MatchUpdate(type="Kill", username=shooter, target=victim,
                       headshot=headshot, time_in_seconds=secs)


def test_kill_without_zero_hp_record_yields_a_derived_fatal_hit():
    # bob is damaged to 71 and then killed, but no hpAfter==0 record is ever
    # emitted - the real-world shape this fix addresses.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=71, frac_after=0.71, frac_before=1.0)
        + _clock(BOB_TRACKER, 99000)
        + _state_record(BOB_TRACKER, 4)
    )
    hits = read_hits(stream, [_kill_feed("alice", "bob", 99.0)], strict=True, errors=[])
    decoded = [h for h in hits if not h.derived]
    derived = [h for h in hits if h.derived]
    assert len(decoded) == 1 and decoded[0].hp_after == 71.0
    (d,) = derived
    assert d.victim == "bob"
    assert d.shooter == "alice"
    assert d.hp_after == 0.0
    assert d.is_kill is True
    # The missing span may be several bullets, so per-bullet damage is unknown.
    assert d.damage is None
    # hpBefore is the last HP actually observed, which IS known.
    assert d.hp_before == 71.0
    # Timed off the state record, not the kill feed's whole-second rounding.
    assert d.time_in_seconds == 99.0


def test_kill_with_a_zero_hp_record_is_not_duplicated():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [_kill_feed("alice", "bob", 100.0)], strict=True, errors=[])
    assert [h.derived for h in hits] == [False]


def test_derived_hit_carries_the_feeds_headshot_flag():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=71, frac_after=0.71, frac_before=1.0)
        + _clock(BOB_TRACKER, 99000)
        + _state_record(BOB_TRACKER, 4)
    )
    hits = read_hits(stream, [_kill_feed("alice", "bob", 99.0, headshot=True)],
                     strict=True, errors=[])
    (d,) = [h for h in hits if h.derived]
    assert d.headshot is True


def test_derived_hit_falls_back_to_feed_time_without_a_state_record():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=71, frac_after=0.71, frac_before=1.0)
    )
    hits = read_hits(stream, [_kill_feed("alice", "bob", 97.5)], strict=True, errors=[])
    (d,) = [h for h in hits if h.derived]
    assert d.time_in_seconds == 97.5


def test_no_derived_hit_for_a_victim_who_was_never_killed():
    # A state transition alone must not manufacture a death: 12 corpus cases
    # show state=4 on a player with no kill against them (downed then revived).
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=71, frac_after=0.71, frac_before=1.0)
        + _clock(BOB_TRACKER, 99000)
        + _state_record(BOB_TRACKER, 4)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    assert [h.derived for h in hits] == [False]


# --- DBNO: hpAfter==0 means downed-or-dead (GitHub issue #31) ---
# 921 zero-HP records in the corpus, but only ~812 have a feed kill on that
# victim at the same moment. 23 are provably revived downs - the victim's HP
# goes positive again afterwards, at exactly 20.0 every time, which is Siege's
# revive value. (4 further "revivals" return 37/66/85/92 and DO have a feed
# kill at the zero; those are tracker-handle reuse after death, the same
# recycling _build_identity_chain already guards against, not revives.)
# The feed rounds its time to whole seconds, so a real death's record sits
# within ~1.2s of it; past that elbow the record is a down.


def test_zero_hp_without_a_feed_kill_is_flagged_dbno():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.hp_after == 0.0
    assert h.is_dbno is True      # downed: nothing in the feed confirms a death
    assert h.is_kill is False


def test_zero_hp_with_a_feed_kill_at_the_same_moment_is_a_death():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [_kill_feed("alice", "bob", 100.0)], strict=True, errors=[])
    (h,) = hits
    assert h.is_dbno is False


def test_zero_hp_long_before_the_feed_kill_is_a_down_not_the_death():
    # Downed at 100s, finished at 80s (clock counts down). The down is not the
    # kill: 68 corpus records sit past the rounding elbow like this.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [_kill_feed("alice", "bob", 80.0)], strict=True, errors=[])
    (h,) = [x for x in hits if not x.derived]
    assert h.is_dbno is True


def test_feed_rounding_slack_still_counts_as_a_death():
    # The feed truncates to whole seconds, so a real death's record lands up to
    # ~1.2s away. 0.9s must not be misread as a down.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100900)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [_kill_feed("alice", "bob", 100.0)], strict=True, errors=[])
    (h,) = hits
    assert h.is_dbno is False


def test_non_fatal_hit_is_never_dbno():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=71, frac_after=0.71, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.is_dbno is False


def test_derived_fatal_hit_is_never_dbno():
    # A derived hit exists precisely because the feed reports a death.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=71, frac_after=0.71, frac_before=1.0)
    )
    hits = read_hits(stream, [_kill_feed("alice", "bob", 99.0)], strict=True, errors=[])
    (d,) = [h for h in hits if h.derived]
    assert d.is_dbno is False


def test_a_down_is_never_also_reported_as_the_kill():
    # is_kill matched (shooter, victim) anywhere in the round, with no time
    # scoping, so a down whose victim was killed by the SAME shooter much
    # later was reported as the kill itself - 36 corpus records were flagged
    # both isDBNO and isKill, which cannot both be true of one record.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
        + _clock(BOB_TRACKER, 99000)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(BOB_TRACKER, 98900)
        + _ammo_event_record(ALICE_WEAPON, 29)
    )
    # alice downs bob at 100s and only finishes him at 60s.
    hits = read_hits(stream, [_kill_feed("alice", "bob", 60.0)], strict=True, errors=[])
    down = [h for h in hits if not h.derived and h.hp_after == 0]
    assert down, "the decoded down should still be reported"
    for h in down:
        assert not (h.is_dbno and h.is_kill)
    assert down[0].is_dbno is True
    assert down[0].is_kill is False


@pytest.mark.skipif(not BORDER_MATCH.exists(), reason="Border match not present")
def test_no_hit_is_both_a_down_and_the_kill():
    # A record cannot be both a DBNO down and the kill itself. 36 corpus
    # records were, because is_kill matches (shooter, victim) anywhere in the
    # round while is_dbno is time-scoped - see DBNO_KILL_TOLERANCE_S.
    for rec in sorted(BORDER_MATCH.glob("*.rec")):
        d = parse_round(rec, strict=False)
        for h in d["hits"]:
            assert not (h["isDBNO"] and h["isKill"]), (rec.name, h)


# --- Non-combat HP changes are not hits (controlled DBNO recording 2026-08-23) ---
# A Doc round exposed three problems at once. The stim revive took the victim
# from 11.8 to 130 HP and that INCREASE was reported as a hit; the overheal
# then decayed 130,129,128...122 and each 1-point tick was reported as a hit
# too, inflating one round from ~14 real hits to 23. Corpus-wide, 302 of 3370
# hits are HP increases (revives, stims, Rook plates) and 34 are decay ticks.
# Separately, a player who fell to their death produced a "Death" feed event
# rather than a "Kill", which the DBNO check did not consult, so a real death
# was flagged as a down.


def test_hp_increase_is_not_a_hit():
    # 11.8 -> 130 is a Doc stim revive, not damage.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=20, frac_after=0.2, frac_before=1.0)
        + _clock(BOB_TRACKER, 99000)
        + _hit_event_record(BOB_TRACKER, hp_after=96)
    )
    hits = [h for h in read_hits(stream, [], strict=True, errors=[]) if not h.derived]
    assert [h.hp_after for h in hits] == [20.0]


def test_overheal_decay_ticks_are_not_hits():
    # Above the player's own max HP, a 1-point drop per tick is Doc overheal
    # decaying, not someone shooting. A real hit there would be far larger.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=50, frac_after=0.5, frac_before=1.0)
        + _clock(BOB_TRACKER, 99000)
        + _hit_event_record(BOB_TRACKER, hp_after=130)   # stim: increase, dropped
        + _clock(BOB_TRACKER, 98000)
        + _hit_event_record(BOB_TRACKER, hp_after=129)   # decay
        + _clock(BOB_TRACKER, 97000)
        + _hit_event_record(BOB_TRACKER, hp_after=128)   # decay
        + _clock(BOB_TRACKER, 96000)
        + _hit_event_record(BOB_TRACKER, hp_after=108)   # a real hit, 20 damage
    )
    hits = [h for h in read_hits(stream, [], strict=True, errors=[]) if not h.derived]
    assert [h.hp_after for h in hits] == [50.0, 108.0]


def test_real_damage_while_overhealed_is_still_a_hit():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=50, frac_after=0.5, frac_before=1.0)
        + _clock(BOB_TRACKER, 99000)
        + _hit_event_record(BOB_TRACKER, hp_after=130)
        + _clock(BOB_TRACKER, 98000)
        + _hit_event_record(BOB_TRACKER, hp_after=115)   # 15 damage, still overhealed
    )
    hits = [h for h in read_hits(stream, [], strict=True, errors=[]) if not h.derived]
    assert [h.hp_after for h in hits] == [50.0, 115.0]


def test_environmental_death_is_not_flagged_dbno():
    # Falling to your death emits a "Death" feed event, not a "Kill" - there is
    # no killer. It is still a death, so the zero-HP record is not a down.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    feed = [MatchUpdate(type="Death", username="bob", time_in_seconds=100.0)]
    hits = [h for h in read_hits(stream, feed, strict=True, errors=[]) if not h.derived]
    (h,) = hits
    assert h.hp_after == 0.0
    assert h.is_dbno is False


def test_death_after_a_down_still_gets_its_own_fatal_hit():
    # Controlled recording R03: downed at 40s, bled out at 3s. The down is a
    # real record but it is NOT the death - 37s apart. Deriving was previously
    # skipped for any victim holding a zero-HP record anywhere in the round,
    # so the death went unrepresented (68 such kills corpus-wide).
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [_kill_feed("alice", "bob", 40.0)], strict=True, errors=[])
    down = [h for h in hits if not h.derived]
    death = [h for h in hits if h.derived]
    assert len(down) == 1 and down[0].is_dbno is True and down[0].is_kill is False
    assert len(death) == 1
    assert death[0].is_kill is True and death[0].is_dbno is False
    assert death[0].time_in_seconds == 40.0


def test_a_death_already_recorded_is_not_derived_twice():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [_kill_feed("alice", "bob", 100.0)], strict=True, errors=[])
    assert [h.derived for h in hits] == [False]


# --- Same-team candidate exclusion (issue #28) ---
#
# A hit's shooter is chosen from whichever mapped weapons were firing near
# its ms, and that pool is the weapons we happened to identify, not the
# plausible shooters. When the real shooter's weapon is unmapped, a
# bystander who was firing at a wall wins by default. Ground truth from a
# reviewed 10-player ranked match (0c3c0235-...): every one of the 13
# same-team attributions the parser produced there was a misattribution,
# none was real friendly fire.

def test_same_team_candidate_excluded_falls_back_to_unknown():
    # ALICE_WEAPON anchors to alice via her kill on someone_else, then its
    # burst brackets a later hit on bob. With alice and bob on the same
    # team, alice is not an admissible shooter for a hit on bob.
    stream = (
        _init_region_with_alice_and_bob()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 10)
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 9)
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=70, frac_after=0.7, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[],
                     team_by_username={"alice": 0, "bob": 0})
    (h,) = hits
    assert h.victim == "bob"
    assert h.shooter is None
    assert h.shooter_unknown_reason == SAME_TEAM_ONLY


def test_opposing_team_candidate_still_attributed():
    # Same stream, alice and bob on opposite teams: unchanged behavior.
    stream = (
        _init_region_with_alice_and_bob()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 10)
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 9)
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=70, frac_after=0.7, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[],
                     team_by_username={"alice": 0, "bob": 1})
    (h,) = hits
    assert h.victim == "bob"
    assert h.shooter == "alice"
    assert h.shooter_unknown_reason is None


def test_no_team_map_leaves_attribution_unchanged():
    # Callers that pass no team map (synthetic streams, older callers) must
    # not lose attribution - the exclusion is skipped, not applied blindly.
    stream = (
        _init_region_with_alice_and_bob()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 10)
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 9)
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=70, frac_after=0.7, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter == "alice"


def test_same_team_exclusion_falls_through_to_opposing_candidate():
    # Unit-level: the exclusion drops same-team candidates from the pool
    # rather than short-circuiting, so a hit that also had a real opponent
    # firing still resolves to that opponent even when a teammate's weapon
    # was closer in time. Built directly rather than from a synthetic stream
    # because wiring a second mapped weapon through the identity chain is
    # order-sensitive and incidental to what this asserts.
    alice_gun = bytes.fromhex("a11c0001")
    charlie_gun = bytes.fromhex("c4a20001")
    bursts = {
        alice_gun: [[AmmoEvent(ms=99900, mag=9)]],      # distance 0, same team as bob
        charlie_gun: [[AmmoEvent(ms=99850, mag=9)]],    # distance 50, opposing
    }
    weapon_to_shooter = {alice_gun: "alice", charlie_gun: "charlie"}
    teams = {"alice": 0, "bob": 0, "charlie": 1}

    # Without the team map, the closer (same-team) weapon wins.
    assert attribute_shooter(99900, "bob", bursts, weapon_to_shooter) == ("alice", None)
    # With it, alice is dropped and charlie is used instead of unknown.
    assert attribute_shooter(99900, "bob", bursts, weapon_to_shooter, teams) == ("charlie", None)


def test_same_team_only_pool_returns_unknown_not_a_teammate():
    alice_gun = bytes.fromhex("a11c0001")
    bursts = {alice_gun: [[AmmoEvent(ms=99900, mag=9)]]}
    weapon_to_shooter = {alice_gun: "alice"}
    assert attribute_shooter(
        99900, "bob", bursts, weapon_to_shooter, {"alice": 0, "bob": 0},
    ) == (None, SAME_TEAM_ONLY)


def test_unknown_team_candidate_is_not_excluded():
    # A shooter missing from the team map must not be silently treated as a
    # teammate and dropped; absence of team data is not evidence.
    alice_gun = bytes.fromhex("a11c0001")
    bursts = {alice_gun: [[AmmoEvent(ms=99900, mag=9)]]}
    weapon_to_shooter = {alice_gun: "alice"}
    assert attribute_shooter(
        99900, "bob", bursts, weapon_to_shooter, {"bob": 0},
    ) == ("alice", None)
