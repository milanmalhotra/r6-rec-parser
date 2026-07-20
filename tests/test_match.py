import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import recparser.round as round_module
from recparser.match import parse_match
from test_positions import _clock_record, _frame, _pos_payload, _rec, _tail
from test_round import (
    _CLOCK_STUB, _ROSTER_SIG, _STUB_PAWN, _compress, _HEADER_BASE,
    _magic_blob, _props, _positions_stub, _write_synthetic_rec,
)

FOLDER = Path(os.environ.get(
    "REC_SAMPLE_DIR",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match\Match-2026-07-11_19-40-20-14148",
))


def test_missing_folder_raises():
    with pytest.raises(FileNotFoundError):
        parse_match(r"C:\nope\definitely-not-here")


def test_empty_folder_raises(tmp_path):
    with pytest.raises(ValueError, match="no .rec files"):
        parse_match(tmp_path)


def test_parse_match_unions_roster_ids_across_rounds(tmp_path, monkeypatch):
    # Round 1: eve's roster id is the anonymized PLACEHOLDER (no binding
    # record for it anywhere), but her stream's binding record uses her
    # REAL id instead (the id round 2's header declares for her).
    # Round 2: header-only file declaring eve's REAL id (its own stream
    # content is irrelevant to this test - it's never asserted on).
    import struct as struct_mod
    from recparser.header import HeaderPlayer
    from recparser.combat import Loadout

    PLACEHOLDER = 0x5859B42200000000
    REAL_ID = 8765

    binding = struct_mod.pack("<Q", REAL_ID) + b"\x39\x04\x00" + _STUB_PAWN
    raw_stream = _ROSTER_SIG + binding + _CLOCK_STUB + _positions_stub()
    _write_synthetic_rec(tmp_path, raw_stream)
    (tmp_path / "synthetic.rec").rename(tmp_path / "R01.rec")

    player_keys = [
        ("playerid", str(REAL_ID)), ("playername", "eve"), ("team", "0"),
        ("heroname", "0"), ("alliance", "0"), ("roleimage", "0"),
        ("rolename", "X"), ("roleportrait", "0"),
        ("playerid", "1"), ("playername", "filler"), ("team", "1"),
    ]
    header2 = _props(*_HEADER_BASE, *player_keys,
                     ("startingteamscore0", "0"), ("startingteamscore1", "1"),
                     ("teamscore0", "1"), ("teamscore1", "1"))
    (tmp_path / "R02.rec").write_bytes(_magic_blob() + header2 + _compress(b""))

    def _eve_roster(r, st):
        st.header.players = [HeaderPlayer(id=PLACEHOLDER, username="eve")]
        st.combat.loadouts.append(Loadout())

    monkeypatch.setattr(round_module, "PATTERNS",
                        [("roster", _ROSTER_SIG, _eve_roster)])
    match = parse_match(tmp_path, strict=False)

    assert len(match["rounds"]) == 2
    r1 = match["rounds"][0]
    assert "error" not in r1, r1.get("error")
    pos_players = r1["positions"]["players"]
    assert len(pos_players) == 1
    assert pos_players[0]["attribution"] == "binding"


@pytest.mark.skipif(not FOLDER.exists(), reason="real sample match not present")
def test_parse_match_real_folder():
    # strict=False (not the default): R01 and R02 of this real match each
    # contain a HIT_PROP record on a non-player trackable entity (drone/
    # gadget, resolved via a recycled player state-entity slot) that
    # legitimately can't be attributed to any rostered player - see
    # test_round.py::test_parse_round_real_file and
    # task-4-investigation-report-3.md. strict=True would raise here by
    # design (this project's error contract), which is correct behavior but
    # not what this test is checking.
    d = parse_match(FOLDER, strict=False)
    assert d["parserVersion"] == "0.2.0"
    assert d["matchID"] == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
    assert len(d["rounds"]) == 3
    assert [r["roundNumber"] for r in d["rounds"]] == sorted(
        r["roundNumber"] for r in d["rounds"])


@pytest.mark.skipif(not FOLDER.exists(), reason="real sample match not present")
def test_cli_round_trip(tmp_path):
    out = tmp_path / "match.json"
    # --lenient: see test_parse_match_real_folder - this real match legitimately
    # contains non-player hit-tracker records that strict mode correctly raises on.
    res = subprocess.run(
        [sys.executable, "-m", "recparser", str(FOLDER), "-o", str(out), "--lenient"],
        capture_output=True, text=True,
    )
    assert res.returncode == 0, res.stderr
    d = json.loads(out.read_text(encoding="utf-8"))
    assert d["matchID"] == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
