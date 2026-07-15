from recparser.combat import CombatState, Hit
from recparser.events import RoundState
from recparser.header import Header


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
