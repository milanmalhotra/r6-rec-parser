import inspect

from recparser.events import RoundState
from recparser.header import Header
from recparser.match import parse_match
from recparser.positions import PlayerPositions
from recparser.round import parse_round
from recparser.serialize import round_to_dict


def test_round_dict_contains_positions_key():
    st = RoundState(header=Header())
    st.positions = [PlayerPositions(
        username="alice", attribution="binding",
        trace=[(180.0, 95.88, -62.24, 4.2)],
        yaw=[(179.5, 88.0)],
        death={"timeSecs": 160.0, "x": 93.99, "y": -60.0, "z": 4.2},
        lean=[(180.0, -1)], pitch=[(180.0, -12.5)])]
    d = round_to_dict(st, census_d={}, errors=[])
    assert d["positions"] == {"players": [{
        "username": "alice", "attribution": "binding",
        "trace": [[180.0, 95.88, -62.24, 4.2]],
        "yaw": [[179.5, 88.0]],
        "death": {"timeSecs": 160.0, "x": 93.99, "y": -60.0, "z": 4.2},
        "lean": [[180.0, -1]],
        "pitch": [[180.0, -12.5]],
    }]}


def test_positions_default_empty():
    st = RoundState(header=Header())
    d = round_to_dict(st, census_d={}, errors=[])
    assert d["positions"] == {"players": []}


def test_parse_functions_accept_sample_hz():
    assert "sample_hz" in inspect.signature(parse_round).parameters
    assert "sample_hz" in inspect.signature(parse_match).parameters
