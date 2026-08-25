import os
import struct
from collections import Counter
from pathlib import Path

import pytest

import recparser.round as round_module
from _stream_builders import _clock_record, _frame, _pos_payload, _rec, _tail
from recparser.combat import CombatState, Loadout
from recparser.container import DISSECT_MAGIC
from recparser.errors import EndOfStream, StreamError
from recparser.events import MatchUpdate, RoundState
from recparser.header import Header, HeaderPlayer, Team
from recparser.hits import Hit
from recparser.round import derive_loadout_attribution, derive_round_outcome, parse_round
from recparser.serialize import round_to_dict
from recparser.shots import Shot, ShotHit

SAMPLE = Path(os.environ.get(
    "REC_SAMPLE",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"
    r"\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec",
))


def _state(score0=1, start0=0, score1=1, start1=1):
    h = Header(teams=[Team(score=score0, starting_score=start0),
                      Team(score=score1, starting_score=start1)])
    return RoundState(header=h)


def test_outcome_from_starting_scores():
    st = _state(score0=2, start0=1, score1=1, start1=1)
    derive_round_outcome(st)
    assert st.header.teams[0].won is True
    assert st.header.teams[1].won is False
    assert st.header.teams[0].win_condition == ""  # Y9S4+: no condition unless defuser


def _plant_state(attack_score, attack_start, defense_score, defense_start):
    """Team 0 attacks, team 1 defends, and a plant completed."""
    h = Header(teams=[Team(score=attack_score, starting_score=attack_start,
                           role="Attack"),
                      Team(score=defense_score, starting_score=defense_start,
                           role="Defense")])
    st = RoundState(header=h)
    st.header.players = [HeaderPlayer(username="a", team_index=0)]
    st.match_feedback.append(MatchUpdate(type="DefuserPlantComplete",
                                         username="a"))
    return st


def test_outcome_plant_that_stood_gives_attackers_defusedbomb():
    st = _plant_state(attack_score=1, attack_start=0,
                      defense_score=0, defense_start=0)
    derive_round_outcome(st)
    assert st.header.teams[0].win_condition == "DefusedBomb"
    assert st.header.teams[1].win_condition == ""


def test_outcome_plant_that_was_disabled_gives_defenders_disableddefuser():
    # DefusedBomb is an ATTACKER win and must never sit on the defending
    # team. The score, not the defuser event's player, decides.
    st = _plant_state(attack_score=0, attack_start=0,
                      defense_score=1, defense_start=0)
    derive_round_outcome(st)
    assert st.header.teams[1].win_condition == "DisabledDefuser"
    assert st.header.teams[0].win_condition == ""


def test_outcome_never_marks_both_teams_won():
    # 18 of the 113 reference rounds had won=true on both teams, because
    # the defuser event set won on top of the score-derived winner.
    for defense_score in (0, 1):
        st = _plant_state(attack_score=1 - defense_score, attack_start=0,
                          defense_score=defense_score, defense_start=0)
        derive_round_outcome(st)
        assert sum(t.won for t in st.header.teams) == 1


def test_outcome_disable_without_a_plant_sets_no_condition():
    st = _state()
    st.header.teams[0].role, st.header.teams[1].role = "Attack", "Defense"
    st.header.players = [HeaderPlayer(username="d", team_index=1)]
    st.match_feedback.append(MatchUpdate(type="DefuserDisableComplete",
                                         username="d"))
    derive_round_outcome(st)
    assert [t.win_condition for t in st.header.teams] == ["", ""]


def test_outcome_underived_roles_leave_condition_unset():
    # derive_team_roles needs all 10 players; without roles there is no
    # honest way to place the condition, so it stays empty.
    st = _plant_state(attack_score=1, attack_start=0,
                      defense_score=0, defense_start=0)
    st.header.teams[0].role = st.header.teams[1].role = ""
    derive_round_outcome(st)
    assert [t.win_condition for t in st.header.teams] == ["", ""]


def test_round_to_dict_shape():
    st = _state()
    st.header.game_version = "Y11S2_Alpha04"
    st.header.code_version = 9769907
    st.header.match_type = 1
    st.header.map_id = 407987100456
    st.header.game_mode = 400168582901
    st.header.match_id = "m-1"
    st.header.players = [HeaderPlayer(username="alice", team_index=0,
                                      operator=92270642656, alliance=3)]
    st.match_feedback = [MatchUpdate(type="Kill", username="alice", target="bob",
                                     headshot=True, time="2:23", time_in_seconds=143.0)]
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["map"] == {"name": "BorderY10", "id": 407987100456}
    assert d["gamemode"] == {"name": "QuickMatchBomb", "id": 400168582901}
    assert d["matchType"] == {"name": "QuickMatch", "id": 1}
    assert d["matchID"] == "m-1"
    p = d["players"][0]
    assert p["username"] == "alice"
    assert p["operator"] == {"name": "Ash", "id": 92270642656}
    assert "spawn" not in p            # omitempty mirror
    f = d["matchFeedback"][0]
    assert f["type"] == {"name": "Kill", "id": 0}
    assert f["headshot"] is True and f["timeInSeconds"] == 143.0
    assert "_census" in d and "_errors" in d


def test_round_dict_carries_shot_rays_and_census():
    st = _state()
    d = round_to_dict(st, {"streamBytes": 0, "zstdSections": 0, "signatureHits": {},
                           "shotRays": {"bullets": 0}}, [])
    assert d["shotRays"] == []
    assert d["_census"]["shotRays"] == {"bullets": 0}


def test_round_to_dict_includes_loadouts():
    st = _state()
    st.combat = CombatState(loadouts=[
        Loadout(username="Xquiset", operator=92270642656, primary_weapon="FMG-9",
                secondary_weapon="Glaive-12"),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["loadouts"] == [{
        "username": "Xquiset",
        "operator": {"name": "Ash", "id": 92270642656},
        "primaryWeapon": "FMG-9",
        "secondaryWeapon": "Glaive-12",
        "gadgets": ["Glaive-12", "FMG-9"],
    }]


def test_round_to_dict_gadgets_include_operator_gadget_secondary_and_reinforcement():
    st = _state()
    st.combat = CombatState(loadouts=[
        Loadout(username="Xquiset", operator=92270642656, primary_weapon="FMG-9",
                secondary_weapon="Glaive-12", operator_gadget="BREACHING ROUND",
                secondary_gadget="FRAG GRENADE", has_reinforcement=True),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["loadouts"][0]["gadgets"] == [
        "BREACHING ROUND", "FRAG GRENADE", "REINFORCEMENT", "Glaive-12", "FMG-9",
    ]


def test_round_to_dict_gadgets_omits_reinforcement_when_absent():
    st = _state()
    st.combat = CombatState(loadouts=[
        Loadout(username="Xquiset", operator=92270642656, primary_weapon="FMG-9",
                secondary_weapon="Glaive-12", operator_gadget="BREACHING ROUND",
                secondary_gadget="FRAG GRENADE", has_reinforcement=False),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert "REINFORCEMENT" not in d["loadouts"][0]["gadgets"]


def test_round_to_dict_loadouts_empty_when_none_decoded():
    st = _state()
    st.combat = CombatState()
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["loadouts"] == []


# --- synthetic .rec builders (mirrors tests/test_container.py & test_header.py) ---

_SEP = b"\x00" * 7

# Minimal valid round-clock entry (22-form continuation: `22 <prop:4> 04
# <ms:4>`) so ClockTable() doesn't hard-fail on these tiny synthetic streams -
# read_hits (and therefore ClockTable) now runs unconditionally on every
# parse_round call, not just when a "hits" PATTERNS signature matches, so
# every synthetic stream needs at least one clock entry regardless of what
# the test is actually exercising.
_CLOCK_STUB = b"\x22" + bytes.fromhex("1837466c") + b"\x04" + (1000).to_bytes(4, "little")

# Positions stub (phase 3): read_positions also runs unconditionally on every
# parse_round call, and it needs far more than one clock entry - a walkable
# movement section (>=50% byte coverage before the clock region) with one
# classifiable pawn (>=500 records carrying b0xx position keyframes), plus
# framed clock packets giving build_bridge a (seq, ms) table that shares the
# movement tails' counter sequence space. The byte builders come from the
# shared tests/_stream_builders.py module (issue #15).
_STUB_PAWN = b"\x12\x70\x00\xf0"

# Attribution mechanism (deterministic by construction): the stub carries NO
# binding records, and _roster_listener registers exactly ONE player whose id
# is 0 (id 0 is "absent", so binding can never match). With exactly one pawn
# and one player left over, attribute_pawns' single-remainder elimination
# resolves the pair - never a guess among alternatives.
_ROSTER_SIG = b"\xde\xad\xbe\xef"   # synthetic signature for the patched PATTERNS


def _roster_listener(r, st):
    st.header.players = [HeaderPlayer(username="stub")]
    # one loadout to pair with the one player, or derive_loadout_attribution
    # would report a count mismatch of its own. Must carry at least one
    # resolved field - a bare Loadout() is now filtered out before the
    # single-leftover elimination pass (2026-08-05: it's indistinguishable
    # from a real "nothing resolved" retransmission artifact, see round.py).
    st.combat.loadouts.append(Loadout(primary_weapon="STUB"))


def _positions_stub() -> bytes:
    parts = []
    # movement section: one pawn, 520 keyframe records (>= the 500-record
    # classification floor), one 14-byte tick tail per group, counter +5/tick
    for i in range(520):
        parts.append(_rec(_STUB_PAWN,
                          _pos_payload(b"\xb0\x01", 90.0 + 0.01 * i, -60.0, 4.2)))
        parts.append(_tail(100 + 5 * i))
    # property region: seq 99 carries the max ms (defines ClockTable's
    # region_start); build_bridge only needs >=2 (seq, ms) pairs to build a
    # usable TimeBridge (issue #15) - no test here asserts exact trace times
    # off this stub, just attribution/error shape, so a second endpoint frame
    # past the movement counters' range (2695) is enough, no dense table.
    parts.append(_frame(99, _clock_record(180010)))
    parts.append(_frame(2700, _clock_record(170000)))
    return b"".join(parts)


def _compress(payload: bytes) -> bytes:
    try:
        from compression.zstd import compress
    except ImportError:
        from pyzstd import compress
    return compress(payload)


def _magic_blob() -> bytes:
    return DISSECT_MAGIC + b"\x01\x02" + b"\x00" * 7 + b"\x05" + b"\x00" * 7


def _hstr(s: str) -> bytes:
    b = s.encode()
    return bytes([len(b)]) + _SEP + b


def _props(*pairs: tuple[str, str]) -> bytes:
    return b"".join(_hstr(k) + _hstr(v) for k, v in pairs)


_HEADER_BASE = [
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


def _write_synthetic_rec(tmp_path: Path, raw_stream: bytes) -> Path:
    header = _props(*_HEADER_BASE, ("startingteamscore0", "0"),
                     ("startingteamscore1", "1"),
                     ("teamscore0", "1"), ("teamscore1", "1"))
    data = _magic_blob() + header + _compress(raw_stream)
    path = tmp_path / "synthetic.rec"
    path.write_bytes(data)
    return path


def test_read_header_only_reads_just_the_header(tmp_path):
    player_keys = [
        ("playerid", "9999"), ("playername", "eve"), ("team", "0"),
        ("heroname", "0"), ("alliance", "0"), ("roleimage", "0"),
        ("rolename", "X"), ("roleportrait", "0"),
        ("playerid", "1"), ("playername", "filler"), ("team", "1"),
    ]
    header = _props(*_HEADER_BASE, *player_keys,
                    ("startingteamscore0", "0"), ("startingteamscore1", "1"),
                    ("teamscore0", "1"), ("teamscore1", "1"))
    path = tmp_path / "header_only.rec"
    path.write_bytes(_magic_blob() + header + _compress(b""))

    from recparser.round import read_header_only
    h = read_header_only(path)
    assert [p.username for p in h.players] == ["eve"]
    assert h.players[0].id == 9999


def test_parse_round_threads_extra_ids_by_username(tmp_path, monkeypatch):
    # eve's roster id this round is PLACEHOLDER (no binding record for it),
    # but her stream ALSO has a binding record for REAL_ID; parse_round must
    # forward extra_ids_by_username all the way to read_positions/
    # attribute_pawns to resolve her via binding.
    PLACEHOLDER = 0x5859B42200000000
    REAL_ID = 4321
    binding = struct.pack("<Q", REAL_ID) + b"\x39\x04\x00" + _STUB_PAWN
    raw_stream = _ROSTER_SIG + binding + _CLOCK_STUB + _positions_stub()
    path = _write_synthetic_rec(tmp_path, raw_stream)

    def _eve_roster(r, st):
        st.header.players = [HeaderPlayer(id=PLACEHOLDER, username="eve")]
        # must carry a resolved field - see _roster_listener's comment above
        st.combat.loadouts.append(Loadout(primary_weapon="STUB"))

    monkeypatch.setattr(round_module, "PATTERNS",
                        [("roster", _ROSTER_SIG, _eve_roster)])
    d = parse_round(path, strict=True,
                    extra_ids_by_username={"eve": {REAL_ID}})

    pos_players = d["positions"]["players"]
    assert len(pos_players) == 1
    assert pos_players[0]["attribution"] == "binding"


def test_parse_round_records_stream_error_lenient_and_raises_strict(tmp_path, monkeypatch):
    sig = bytes.fromhex("2207949bdc")  # "player" signature, content unused: listener is patched
    # sig stays at offset 0 (expected_offset below depends on it); the roster
    # signature + positions stub follow so read_positions decodes cleanly and
    # this test's exact _errors expectation stays about the patched listener.
    raw_stream = sig + b"\x00" * 8 + _ROSTER_SIG + _CLOCK_STUB + _positions_stub()
    path = _write_synthetic_rec(tmp_path, raw_stream)

    def bad_listener(r, st):
        raise StreamError("boom", offset=1)

    monkeypatch.setattr(round_module, "PATTERNS", [
        ("player", sig, bad_listener),
        ("roster", _ROSTER_SIG, _roster_listener),
    ])

    expected_offset = len(sig)  # scan hit offset = index right after the signature
    expected_message = str(StreamError("boom", offset=1))

    d = parse_round(path, strict=False)
    assert d["_errors"] == [
        {"listener": "player", "offset": expected_offset, "error": expected_message}
    ]

    with pytest.raises(StreamError):
        parse_round(path, strict=True)


def test_parse_round_missing_clock_signal_records_error_lenient_and_raises_strict(tmp_path):
    # read_hits's ClockTable raises unconditionally (regardless of `strict`)
    # when no round-clock entries exist at all - a deliberate hard failure
    # inside read_hits itself (nothing in that decoder is resolvable without
    # a clock), but parse_round's own lenient/strict contract still has to
    # apply at this boundary, same as every other decode failure here.
    raw_stream = bytes.fromhex("2207949bdc") + bytes([0]) + b"a"  # a player record, no clock at all
    path = _write_synthetic_rec(tmp_path, raw_stream)

    d = parse_round(path, strict=False)
    assert d["hits"] == []
    assert d["shots"] == []
    # read_shots's ClockTable hard-fails the same way on a clock-less stream,
    # so lenient mode records one boundary error per decoder.
    # read_positions joined hits/shots in this same boundary contract when
    # phase 3 shipped (it shares their ClockTable hard-failure shape).
    assert d["_errors"] == [
        {
            "listener": "hits", "offset": None,
            "error": "no round-clock entries found in stream (offset=0)",
        },
        {
            "listener": "shots", "offset": None,
            "error": "no round-clock entries found in stream (offset=0)",
        },
        {
            "listener": "positions", "offset": None,
            "error": "no round-clock entries found in stream (offset=0)",
        },
        {
            "listener": "rays", "offset": None,
            "error": "no round-clock entries found in stream (offset=0)",
        },
    ]
    # the lenient rays failure still leaves the full census key set in place
    assert d["_census"]["shotRays"]["bullets"] == 0

    with pytest.raises(StreamError):
        parse_round(path, strict=True)


def test_parse_round_end_of_stream_is_benign_in_both_modes(tmp_path, monkeypatch):
    sig1 = bytes.fromhex("2207949bdc")  # "player"
    sig2 = bytes.fromhex("1f07efc9")    # "time" - must appear AFTER sig1 in the stream
    # roster sig sits BEFORE sig1 so _roster_listener runs before the
    # EndOfStream break; the positions stub then lets read_positions decode
    # cleanly (strict mode included), keeping _errors == [] about the break.
    raw_stream = (_ROSTER_SIG + sig1 + b"\x00" * 4 + sig2 + b"\x00" * 4
                  + _CLOCK_STUB + _positions_stub())
    path = _write_synthetic_rec(tmp_path, raw_stream)

    calls: list[str] = []

    def eos_listener(r, st):
        raise EndOfStream("eos", 0)

    def spy_listener(r, st):
        calls.append("spy")

    monkeypatch.setattr(
        round_module, "PATTERNS",
        [("roster", _ROSTER_SIG, _roster_listener),
         ("player", sig1, eos_listener), ("time", sig2, spy_listener)],
    )

    for strict in (True, False):
        calls.clear()
        d = parse_round(path, strict=strict)
        assert d["_errors"] == []
        assert calls == []  # the second listener (after the break) was never invoked


def test_round_to_dict_includes_hits():
    st = _state()
    st.combat = CombatState(hits=[
        Hit(victim="bob", time="2:20", time_in_seconds=140.0,
            hp_before=100.0, hp_after=0.0, max_hp=100.0, damage=100.0,
            headshot=True, is_kill=True, shooter="alice", shooter_unknown_reason=None),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["hits"] == [{
        "shooter": "alice", "victim": "bob", "timeSecs": 140.0,
        "hpBefore": 100.0, "hpAfter": 0.0, "maxHp": 100.0, "damage": 100.0,
        "headshot": True, "isKill": True, "shooterUnknownReason": None,
        "derived": False, "isDBNO": False,
    }]


def test_round_to_dict_includes_shots():
    st = _state()
    st.combat = CombatState(shots=[
        Shot(shooter="alice", shooter_unknown_reason=None, time="0:40",
             time_in_seconds=40.0, hit=ShotHit(victim="bob", damage=24.0, is_kill=False)),
        Shot(shooter=None, shooter_unknown_reason="no_kill_anchor", time="0:41",
             time_in_seconds=41.0, hit=None),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["shots"] == [
        {"shooter": "alice", "shooterUnknownReason": None, "timeSecs": 40.0,
         "hit": {"victim": "bob", "damage": 24.0, "isKill": False}},
        {"shooter": None, "shooterUnknownReason": "no_kill_anchor", "timeSecs": 41.0,
         "hit": None},
    ]


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_parse_round_real_file():
    # strict=False (not the default): this file's event region legitimately
    # contains one HIT_PROP record (tracker f3f51df0, ms~24473) whose owner
    # entity slot (2aab1ff0) was Yuusha_440's own state entity but got
    # recycled for a different, non-player trackable entity (drone/gadget -
    # never resolves to any of this round's 10 rostered names) after his
    # real death - see task-4-investigation-report-3.md. Before the
    # identity-chain fix (only trusting the FIRST uuid/tracker-ptr record per
    # owner handle), this recycled entity was silently misattributed to
    # Yuusha_440 (a fabricated second "death"); now it correctly surfaces as
    # an unresolved-tracker error instead of a wrong answer, exactly per this
    # project's "never guess silently" contract.
    # Positions (phase 3) contributes a second designed error: xXnice_NinjaXx
    # stood still before dying (keyframes go silent while stationary, findings
    # s1), so his last keyframe (66.73s) precedes the kill (70.0s) beyond
    # DEATH_TOLERANCE_S - the decoder records the honest miss and leaves his
    # death null instead of guessing a stale position.
    d = parse_round(SAMPLE, strict=False)
    assert d["matchID"] == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
    assert d["map"]["name"] == "BorderY10"
    assert len(d["players"]) == 10
    kills = [f for f in d["matchFeedback"] if f["type"]["name"] == "Kill"]
    assert kills, "expected at least one kill in round 1"
    assert all(isinstance(k["headshot"], bool) for k in kills)
    assert d["_census"]["signatureHits"]["player"] >= 10
    assert len(d["_errors"]) == 2
    by_listener = {e["listener"]: e for e in d["_errors"]}
    assert set(by_listener) == {"hits", "positions"}
    assert "did not resolve to a known player" in by_listener["hits"]["error"]
    assert "death position for xXnice_NinjaXx" in by_listener["positions"]["error"]
    assert "tolerance" in by_listener["positions"]["error"]
    # positions keystone: all 10 rostered players attribute, by the exact
    # mechanism mix measured on this round (5 binding + 4 death-time via the
    # dup-placeholder-id roster + 1 elimination)
    pos_players = d["positions"]["players"]
    assert len(pos_players) == 10
    assert Counter(p["attribution"] for p in pos_players) == {
        "binding": 5, "death-time": 4, "elimination": 1}
    assert d["teams"][0]["won"] != d["teams"][1]["won"]


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_loadouts_match_known_weapons_real_file():
    d = parse_round(SAMPLE, strict=False)  # see test_parse_round_real_file
    by_username = {lo["username"]: lo for lo in d["loadouts"]}
    expected = {
        "marshmei": ("Mk 14 EBR", "PRB92"),
        "Xquiset": ("R4-C", "M45 MEUSOC"),
        "refrag..": ("417", "P9"),
        "Effectss.": ("R4-C", "MK1 9mm"),
        "GreasyJam": ("PDW9", "PMM"),
        "Yuusha_440": ("SC3000K", "5.7 USG"),
        "wiseIdea": ("T-5 SMG", "Q-929"),
        "xXnice_NinjaXx": ("M590A1", "SMG-12"),
        "BallCradler": ("MP7", "5.7 USG"),
        "WonderWaffles16": ("FMG-9", "Glaive-12"),
    }
    assert len(d["loadouts"]) == 10
    for username, (primary, secondary) in expected.items():
        assert username in by_username, f"missing loadout for {username}"
        lo = by_username[username]
        assert lo["primaryWeapon"] == primary, f"{username} primary"
        assert lo["secondaryWeapon"] == secondary, f"{username} secondary"


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_loadouts_gadgets_match_known_values_real_file():
    d = parse_round(SAMPLE, strict=False)  # see test_parse_round_real_file
    by_username = {lo["username"]: lo for lo in d["loadouts"]}
    # (operator gadget, secondary gadget, has reinforcement) per the
    # gadget-identity-verified mapping from
    # docs/research/phase-2-findings.md session 12 (Border R01). Note the
    # internal consistency: exactly the 5 DEFENSE-team usernames carry
    # Reinforcement, the 5 ATTACK-team usernames don't (only defenders can
    # place reinforcements). r6data's own reference for this round has the
    # scrambled (pre-issue-#18) attribution and disagrees on purpose.
    expected = {
        "marshmei": ("SURYA GATE", "BARBED WIRE", True),
        "Xquiset": ("BREACHING ROUND", "SHEET CHARGE", False),
        "refrag..": ("EE-ONE-D", "FRAG GRENADE", False),
        "Effectss.": ("RAM BU-GI AUTOBREACHER", "SMOKE GRENADE", False),
        "GreasyJam": ("TALON-8 CLEAR SHIELD", "FRAG GRENADE", False),
        "Yuusha_440": ("ARGUS LAUNCHER", "HARD BREACH CHARGE", False),
        "wiseIdea": ("GU MINE", "BULLETPROOF CAMERA", True),
        "xXnice_NinjaXx": ("GLANCE SMART GLASSES", "NITRO CELL (WARDEN)", True),
        "BallCradler": ("F-NATT DREAD MINE", "BULLETPROOF CAMERA", True),
        "WonderWaffles16": ("VIPERSTRIKE MINE (DENARI)", "DEPLOYABLE SHIELD", True),
    }
    assert len(d["loadouts"]) == 10
    for username, (op_gadget, sec_gadget, reinforcement) in expected.items():
        assert username in by_username, f"missing loadout for {username}"
        gadgets = by_username[username]["gadgets"]
        assert op_gadget in gadgets, f"{username} missing operator gadget {op_gadget}"
        assert sec_gadget in gadgets, f"{username} missing secondary gadget {sec_gadget}"
        assert ("REINFORCEMENT" in gadgets) == reinforcement, f"{username} reinforcement"


def test_derive_loadout_attribution_matches_by_gadget_gid_not_position():
    # Reproduces the actual bug shape (issue #18): st.combat.loadouts is in
    # a DIFFERENT order than st.header.players. The old positional zip()
    # would swap alice/bob; gid-based matching must not.
    from recparser.operator_gadget_ids import OPERATOR_GADGET_IDS
    from recparser.ids import OPERATORS
    aruni_id = next(oid for oid, name in OPERATORS.items() if name == "Aruni")
    ash_id = next(oid for oid, name in OPERATORS.items() if name == "Ash")
    aruni_gid = OPERATOR_GADGET_IDS[aruni_id]
    ash_gid = OPERATOR_GADGET_IDS[ash_id]

    st = _state()
    st.header.players = [
        HeaderPlayer(username="alice", operator=aruni_id),
        HeaderPlayer(username="bob", operator=ash_id),
    ]
    # Deliberately OUT OF ORDER vs. header.players - bob's (Ash's) block
    # appears first in stream order.
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="R4-C", operator_gadget_gid=ash_gid),
        Loadout(primary_weapon="Mk 14 EBR", operator_gadget_gid=aruni_gid),
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=True, errors=errors)
    by_username = {lo.username: lo for lo in st.combat.loadouts}
    assert by_username["alice"].primary_weapon == "Mk 14 EBR"
    assert by_username["bob"].primary_weapon == "R4-C"
    assert errors == []


def test_derive_loadout_attribution_single_leftover_elimination():
    # carol's operator isn't in OPERATOR_GADGET_IDS (use an id guaranteed
    # absent) - but she's the only unresolved player against the only
    # unresolved block, so elimination safely assigns her.
    from recparser.operator_gadget_ids import OPERATOR_GADGET_IDS
    UNKNOWN_OP_ID = max(OPERATOR_GADGET_IDS) + 999  # guaranteed not in the table
    st = _state()
    st.header.players = [HeaderPlayer(username="carol", operator=UNKNOWN_OP_ID)]
    st.combat = CombatState(loadouts=[Loadout(primary_weapon="MP7")])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=True, errors=errors)
    assert st.combat.loadouts[0].username == "carol"
    assert errors == []


def test_derive_loadout_attribution_single_leftover_ignores_uninformative_extra():
    # Real corpus finding (2026-08-05, solo custom-game Iana round): a second,
    # genuinely-decoded-but-uninformative loadout block (nothing resolved -
    # combat.py's read_loadout_spawn legitimately captures these, see
    # test_combat.py) can sit alongside the one real block for a solo
    # player. Without filtering, "exactly 1 unmatched loadout" never holds
    # (there are 2) and a resolvable single-player round fails to attribute.
    from recparser.operator_gadget_ids import OPERATOR_GADGET_IDS
    UNKNOWN_OP_ID = max(OPERATOR_GADGET_IDS) + 999  # guaranteed not in the table
    st = _state()
    st.header.players = [HeaderPlayer(username="carol", operator=UNKNOWN_OP_ID)]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="MP7"),
        Loadout(),  # uninformative - nothing resolved, must not block elimination
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=True, errors=errors)
    (lo,) = st.combat.loadouts
    assert lo.username == "carol"
    assert lo.primary_weapon == "MP7"
    assert errors == []


def test_derive_loadout_attribution_solid_snake_sentinel_corrected_by_gadget_name():
    # The 444310693746 sentinel is misfiled onto some players who are
    # actually a different, already-known operator (Zofia/Finka/Osa in the
    # real corpus - see operator_gadget_ids.py's SOLID_SNAKE_PLACEHOLDER_ID
    # docstring). Reproduce with Aruni: her exclusive gadget name (SURYA
    # GATE) must correct both the loadout AND the header player's operator.
    from recparser.gadget_names import GAMEID_TO_GADGET_NAME
    from recparser.ids import OPERATORS
    from recparser.operator_gadget_ids import (
        OPERATOR_GADGET_IDS, SOLID_SNAKE_PLACEHOLDER_ID,
    )
    aruni_id = next(oid for oid, name in OPERATORS.items() if name == "Aruni")
    aruni_gadget_name = GAMEID_TO_GADGET_NAME[OPERATOR_GADGET_IDS[aruni_id]]

    st = _state()
    st.header.players = [
        HeaderPlayer(username="faye", operator=SOLID_SNAKE_PLACEHOLDER_ID),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="Mk 14 EBR", operator_gadget=aruni_gadget_name),
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=True, errors=errors)
    assert st.combat.loadouts[0].username == "faye"
    assert st.combat.loadouts[0].operator == aruni_id
    assert st.header.players[0].operator == aruni_id
    assert errors == []


def test_derive_loadout_attribution_solid_snake_sentinel_trusted_when_unmatched():
    # No other known operator's gadget name explains this loadout - trust
    # the sentinel as a genuine (if game-mislabeled) Solid Snake pick rather
    # than guessing.
    from recparser.operator_gadget_ids import SOLID_SNAKE_PLACEHOLDER_ID
    st = _state()
    st.header.players = [
        HeaderPlayer(username="gwen", operator=SOLID_SNAKE_PLACEHOLDER_ID),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="F2", operator_gadget="SOLITON RADAR MK III"),
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=True, errors=errors)
    assert st.combat.loadouts[0].username == "gwen"
    assert st.combat.loadouts[0].operator == SOLID_SNAKE_PLACEHOLDER_ID
    assert st.header.players[0].operator == SOLID_SNAKE_PLACEHOLDER_ID
    assert errors == []


def test_derive_loadout_attribution_sentry_striker_by_generic_gadget():
    from recparser.operator_gadget_ids import SENTRY_ID, STRIKER_ID
    st = _state()
    st.header.teams[1].role = "Defense"
    st.header.teams[0].role = "Attack"
    st.header.players = [
        HeaderPlayer(username="dave", operator=SENTRY_ID, team_index=1),
        HeaderPlayer(username="erin", operator=STRIKER_ID, team_index=0),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="P90", secondary_gadget="FRAG GRENADE"),   # attacker pool -> erin/Striker
        Loadout(primary_weapon="AUG A3", secondary_gadget="BARBED WIRE"),  # defender pool -> dave/Sentry
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=True, errors=errors)
    by_username = {lo.username: lo for lo in st.combat.loadouts}
    assert by_username["dave"].primary_weapon == "AUG A3"
    assert by_username["erin"].primary_weapon == "P90"
    assert errors == []


def test_derive_loadout_attribution_sentry_striker_team_role_mismatch_fails_loud():
    # Gadget content clearly disambiguates, but the players' actual team
    # roles contradict Sentry-must-be-Defense/Striker-must-be-Attack - the
    # cross-check must reject this rather than trust the gadget signal alone.
    from recparser.operator_gadget_ids import SENTRY_ID, STRIKER_ID
    st = _state()
    st.header.teams[1].role = "Attack"   # wrong: Sentry's team must be Defense
    st.header.teams[0].role = "Defense"  # wrong: Striker's team must be Attack
    st.header.players = [
        HeaderPlayer(username="dave", operator=SENTRY_ID, team_index=1),
        HeaderPlayer(username="erin", operator=STRIKER_ID, team_index=0),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="P90", secondary_gadget="FRAG GRENADE"),
        Loadout(primary_weapon="AUG A3", secondary_gadget="BARBED WIRE"),
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=False, errors=errors)
    assert st.combat.loadouts == []
    assert len(errors) == 2


def test_derive_loadout_attribution_sentry_striker_signal_conflict_fails_loud():
    # Both leftover blocks show a defender-generic gadget (or neither does)
    # - team-role and gadget-content signals can't agree, so this must fail
    # loud rather than guess.
    from recparser.operator_gadget_ids import SENTRY_ID, STRIKER_ID
    st = _state()
    st.header.teams[1].role = "Defense"
    st.header.teams[0].role = "Attack"
    st.header.players = [
        HeaderPlayer(username="dave", operator=SENTRY_ID, team_index=1),
        HeaderPlayer(username="erin", operator=STRIKER_ID, team_index=0),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="P90", secondary_gadget="BARBED WIRE"),
        Loadout(primary_weapon="AUG A3", secondary_gadget="BARBED WIRE"),
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=False, errors=errors)
    assert st.combat.loadouts == []  # neither resolved
    assert len(errors) == 2


def test_derive_loadout_attribution_lenient_drops_unresolved_keeps_resolved():
    from recparser.operator_gadget_ids import OPERATOR_GADGET_IDS
    from recparser.ids import OPERATORS
    aruni_id = next(oid for oid, name in OPERATORS.items() if name == "Aruni")
    UNKNOWN_OP_ID = max(OPERATOR_GADGET_IDS) + 999
    st = _state()
    st.header.players = [
        HeaderPlayer(username="alice", operator=aruni_id),
        HeaderPlayer(username="bob", operator=UNKNOWN_OP_ID),
        HeaderPlayer(username="carol", operator=UNKNOWN_OP_ID + 1),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="Mk 14 EBR",
                operator_gadget_gid=OPERATOR_GADGET_IDS[aruni_id]),
        Loadout(primary_weapon="unresolvable-1"),
        Loadout(primary_weapon="unresolvable-2"),
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=False, errors=errors)
    assert [lo.username for lo in st.combat.loadouts] == ["alice"]
    assert len(errors) == 2
    assert all(e["listener"] == "loadout_attribution" for e in errors)


def test_derive_loadout_attribution_strict_raises_on_any_unresolved():
    from recparser.operator_gadget_ids import OPERATOR_GADGET_IDS
    UNKNOWN_OP_ID = max(OPERATOR_GADGET_IDS) + 999
    st = _state()
    st.header.players = [HeaderPlayer(username="carol", operator=UNKNOWN_OP_ID),
                         HeaderPlayer(username="dan", operator=UNKNOWN_OP_ID + 1)]
    st.combat = CombatState(loadouts=[Loadout(), Loadout()])
    try:
        derive_loadout_attribution(st, strict=True, errors=[])
        assert False, "expected StreamError"
    except StreamError:
        pass
