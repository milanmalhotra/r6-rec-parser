from recparser.ids import (
    MIN_SUPPORTED_CODE, RECRUIT, gamemode_name, gamemode_ref, map_name,
    map_ref, matchtype_name, matchtype_ref, operator_name, operator_ref,
    role_of,
)


def test_known_values_from_real_border_match():
    assert map_name(407987100456) == "BorderY10"
    assert gamemode_name(400168582901) == "QuickMatchBomb"
    assert matchtype_name(1) == "QuickMatch"
    assert operator_name(92270642604) == "Jager"


def test_maps_missing_from_dead_upstream_r6_dissect():
    """r6-dissect has had zero commits since the pinned e6c2ca8 (2025-09-16),
    so it never documented these post-2025 map reworks/additions (issue #157,
    filed in Siege-Coach). Hand-identified from real replay round data (site
    names, spawns) cross-referenced against public map-callout sources --
    see MANUAL_MAP_SUPPLEMENT in tools/gen_ids.py for the evidence."""
    assert map_name(398899676157) == "FortressY10"
    assert map_name(439976373310) == "PresidentialPlaneY10"
    assert map_name(436375283234) == "CoastlineY10"
    assert map_name(434715462383) == "OregonY10"
    assert map_name(419965653950) == "CalypsoCasino"
    assert map_name(430788891316) == "ThemeParkY10"
    assert map_name(441842102525) == "EmeraldPlainsY10"
    assert map_name(423767322185) == "VillaY10"


def test_operator_missing_from_dead_upstream_r6_dissect():
    """444310693746 is not in r6-dissect either, and not a normal missing-id
    gap: the .rec header writes this as a placeholder for certain
    Attack-side players' real operator (see
    recparser/operator_gadget_ids.py's SOLID_SNAKE_PLACEHOLDER_ID docstring
    and derive_loadout_attribution's correction pass for the misfiled
    cases). This asserts only the name/role fallback when nothing corrects
    it - see MANUAL_OPERATOR_SUPPLEMENT / MANUAL_ROLE_SUPPLEMENT in
    tools/gen_ids.py for the evidence."""
    assert operator_name(444310693746) == "SolidSnake"
    assert role_of(444310693746) == "Attack"


def test_roles():
    assert role_of(92270642604) == "Defense"   # Jager
    assert role_of(92270642656) == "Attack"    # Ash
    assert role_of(999) is None                # unknown: no panic, ever
    assert role_of(RECRUIT) is None


def test_unknown_ids_resolve_to_no_name():
    assert operator_name(12345) is None
    assert map_name(7) is None


def test_unresolved_ids_are_flagged_not_stringified():
    # A literal "Operator(<id>)" name is indistinguishable downstream from a
    # real operator, so a stale table went undetected and the placeholder was
    # shown to a player as an operator name.
    assert operator_ref(12345) == {"name": None, "id": 12345, "unresolved": True}
    assert map_ref(7) == {"name": None, "id": 7, "unresolved": True}


def test_resolved_ids_carry_no_unresolved_flag():
    assert operator_ref(92270642604) == {"name": "Jager", "id": 92270642604}
    assert map_ref(407987100456) == {"name": "BorderY10", "id": 407987100456}
    assert gamemode_ref(400168582901) == {"name": "QuickMatchBomb",
                                          "id": 400168582901}
    assert matchtype_ref(1) == {"name": "QuickMatch", "id": 1}


def test_version_floor():
    assert MIN_SUPPORTED_CODE == 8673114
