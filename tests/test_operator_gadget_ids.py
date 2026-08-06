from recparser.operator_gadget_ids import (
    DEFENDER_GENERIC_GADGETS, OPERATOR_GADGET_IDS, SENTRY_ID, STRIKER_ID,
)


def test_table_has_no_duplicate_gadget_ids():
    gids = list(OPERATOR_GADGET_IDS.values())
    assert len(gids) == len(set(gids))


def test_table_is_reasonably_populated():
    # Corpus-derived (docs/specs/2026-07-23-issue-18-loadout-attribution-fix-design.md):
    # 56 operators at derivation time. Floor, not an exact count - the table
    # is expected to grow as more replay data is added.
    assert len(OPERATOR_GADGET_IDS) >= 68


def test_newly_filled_operators_resolve_to_known_gadgets():
    # 2026-08-05: filled from a ground-truth operator->gadget name mapping
    # (project owner's Postgres export) cross-referenced against the
    # corpus-derived GAMEID_TO_GADGET_NAME table - each of these GIDs was
    # already independently decoded from real match data, just not yet
    # linked to its operator.
    from recparser.ids import OPERATORS
    from recparser.gadget_names import GAMEID_TO_GADGET_NAME

    expected_gadget_by_operator = {
        "Amaru": "GARRA HOOK",
        "Capitao": "TACTICAL CROSSBOW",
        "Clash": "CCE SHIELD MK2",
        "Frost": "WELCOME MAT",
        "Hibana": "X-KAIROS",
        "IQ": "ELECTRONICS DETECTOR",
        "Jackal": "EYENOX MODEL III",
        "Maestro": "EVIL EYE",
        "Maverick": "BREACHING TORCH",
        "Mira": "BLACK MIRROR",
        "Nokk": "HEL PRESENCE REDUCTION",
        "Rook": "ARMOR PACK",
        "Sledge": "BREACHING HAMMER",
    }
    name_to_id = {name: oid for oid, name in OPERATORS.items()}
    for op_name, gadget_name in expected_gadget_by_operator.items():
        opid = name_to_id[op_name]
        assert GAMEID_TO_GADGET_NAME[OPERATOR_GADGET_IDS[opid]] == gadget_name


def test_custom_game_elimination_operators_resolve_to_known_gid():
    # 2026-08-05: filled from controlled, single-round custom games (one
    # operator picked immediately, no mid-round swap) where
    # derive_loadout_attribution's own single-leftover elimination paired
    # the one real player against the one real loadout block - safe by
    # construction, not a statistical vote. Only Skopos's GID has a resolved
    # name in gadget_names.py yet; the other five are verified by raw GID
    # only (matches this session's earlier, independent real-corpus
    # candidates for each - see CHANGELOG.md v0.2.5 / docs research notes).
    from recparser.ids import OPERATORS
    from recparser.gadget_names import GAMEID_TO_GADGET_NAME

    expected_gid_by_operator = {
        "Iana": 261951860696,
        "Oryx": 263102425208,
        "Pulse": 362853856579,
        "Sens": 376357912467,
        "Skopos": 408633399920,
        "Tachanka": 310236858956,
    }
    name_to_id = {name: oid for oid, name in OPERATORS.items()}
    for op_name, gid in expected_gid_by_operator.items():
        opid = name_to_id[op_name]
        assert OPERATOR_GADGET_IDS[opid] == gid
    assert GAMEID_TO_GADGET_NAME[expected_gid_by_operator["Skopos"]] == "PANTHEON SHELLS"


def test_sentry_striker_excluded_from_table():
    # Confirmed no unique gadget exists for either - must never be guessed.
    assert SENTRY_ID not in OPERATOR_GADGET_IDS
    assert STRIKER_ID not in OPERATOR_GADGET_IDS


def test_known_operator_maps_to_known_gadget():
    from recparser.ids import OPERATORS
    aruni_id = next(oid for oid, name in OPERATORS.items() if name == "Aruni")
    from recparser.gadget_names import GAMEID_TO_GADGET_NAME
    assert GAMEID_TO_GADGET_NAME[OPERATOR_GADGET_IDS[aruni_id]] == "SURYA GATE"


def test_defender_generic_gadgets_set():
    assert "BARBED WIRE" in DEFENDER_GENERIC_GADGETS
    assert "BULLETPROOF CAMERA" in DEFENDER_GENERIC_GADGETS
    assert "BREACHING ROUND" not in DEFENDER_GENERIC_GADGETS  # attacker-only, sanity check
