from recparser.ids import (
    MIN_SUPPORTED_CODE, RECRUIT, gamemode_name, map_name, matchtype_name,
    operator_name, role_of,
)


def test_known_values_from_real_border_match():
    assert map_name(407987100456) == "BorderY10"
    assert gamemode_name(400168582901) == "QuickMatchBomb"
    assert matchtype_name(1) == "QuickMatch"
    assert operator_name(92270642604) == "Jager"


def test_roles():
    assert role_of(92270642604) == "Defense"   # Jager
    assert role_of(92270642656) == "Attack"    # Ash
    assert role_of(999) is None                # unknown: no panic, ever
    assert role_of(RECRUIT) is None


def test_stringer_fallback_for_unknown_ids():
    assert operator_name(12345) == "Operator(12345)"
    assert map_name(7) == "Map(7)"


def test_version_floor():
    assert MIN_SUPPORTED_CODE == 8673114
