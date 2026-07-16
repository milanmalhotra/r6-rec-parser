from recparser.gadget_names import GAMEID_TO_GADGET_NAME


def test_table_has_197_entries():
    assert len(GAMEID_TO_GADGET_NAME) == 197


def test_known_entry_resolves():
    assert GAMEID_TO_GADGET_NAME[0x37802D170A] == "LV EXPLOSIVE LANCE"
    assert GAMEID_TO_GADGET_NAME[0x37802D170C] == "CLAYMORE"


def test_unknown_gameid_absent_not_guessed():
    assert 0xDEADBEEF00 not in GAMEID_TO_GADGET_NAME


def test_no_entry_is_itself_an_unresolved_hex_leak():
    # r6data leaks raw hex when IT can't resolve a slot either (found and
    # filtered during derivation - see scratch_gadget_names_derive.py). A
    # regression here would mean a future re-derivation reintroduced one.
    assert not any(name.startswith("0x") for name in GAMEID_TO_GADGET_NAME.values())
