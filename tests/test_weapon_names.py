from recparser.weapon_names import GAMEID_TO_WEAPON_NAME


def test_table_has_204_entries():
    assert len(GAMEID_TO_WEAPON_NAME) == 204


def test_known_entry_resolves():
    assert GAMEID_TO_WEAPON_NAME[0x62BFAA4817] == "FMG-9"


def test_unknown_gameid_absent_not_guessed():
    assert 0xDEADBEEF not in GAMEID_TO_WEAPON_NAME
