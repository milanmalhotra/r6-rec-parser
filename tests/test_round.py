import os
from pathlib import Path

import pytest

from recparser.events import MatchUpdate, RoundState
from recparser.header import Header, HeaderPlayer, Team
from recparser.round import derive_round_outcome, parse_round
from recparser.serialize import round_to_dict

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


def test_outcome_defuser_disabled_overrides():
    st = _state()
    st.header.players = [HeaderPlayer(username="d", team_index=1)]
    st.match_feedback.append(MatchUpdate(type="DefuserDisableComplete", username="d"))
    derive_round_outcome(st)
    assert st.header.teams[1].won is True
    assert st.header.teams[1].win_condition == "DisabledDefuser"


def test_outcome_planted_and_exploded():
    st = _state()
    st.header.players = [HeaderPlayer(username="a", team_index=0)]
    st.match_feedback.append(MatchUpdate(type="DefuserPlantComplete", username="a"))
    derive_round_outcome(st)
    assert st.header.teams[0].won is True
    assert st.header.teams[0].win_condition == "DefusedBomb"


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


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_parse_round_real_file():
    d = parse_round(SAMPLE)
    assert d["matchID"] == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
    assert d["map"]["name"] == "BorderY10"
    assert len(d["players"]) == 10
    kills = [f for f in d["matchFeedback"] if f["type"]["name"] == "Kill"]
    assert kills, "expected at least one kill in round 1"
    assert all(isinstance(k["headshot"], bool) for k in kills)
    assert d["_census"]["signatureHits"]["player"] >= 10
    assert d["_errors"] == []
    assert d["teams"][0]["won"] != d["teams"][1]["won"]
