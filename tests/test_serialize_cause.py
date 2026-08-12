from recparser.events import MatchUpdate
from recparser.serialize import _update_to_dict


def test_resolved_cause_emits_name_and_id():
    d = _update_to_dict(MatchUpdate(
        type="Kill", username="alice", target="bob", headshot=False,
        cause_id=44316587837))
    assert d["cause"] == {"name": "PDW9", "id": 44316587837}


def test_unresolved_cause_emits_null_name_with_the_id():
    # An id we decoded but cannot name must still ship - the id is real data,
    # and null is honest about the name being unknown rather than guessed.
    d = _update_to_dict(MatchUpdate(
        type="Kill", username="alice", target="bob", headshot=False,
        cause_id=70077334926))
    assert d["cause"] == {"name": None, "id": 70077334926}


def test_absent_cause_omits_the_key():
    d = _update_to_dict(MatchUpdate(
        type="Kill", username="alice", target="bob", headshot=True))
    assert "cause" not in d


def test_cause_does_not_disturb_existing_fields():
    d = _update_to_dict(MatchUpdate(
        type="Kill", username="alice", target="bob", headshot=True,
        time="2:23", time_in_seconds=143.0, cause_id=3099101909))
    assert d["type"]["name"] == "Kill"
    assert (d["username"], d["target"], d["headshot"]) == ("alice", "bob", True)
    assert (d["time"], d["timeInSeconds"]) == ("2:23", 143.0)
