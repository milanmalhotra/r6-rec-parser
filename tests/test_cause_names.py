from recparser.cause_names import CAUSE_ID_TO_NAME

# Ground truth from the 12-round controlled match 73e7454c-..., recorded in
# docs/research/kill-cause-findings.md:99-112 BEFORE the parser read it.
GT = {
    44316587837: "PDW9",           # R01 body, R02 headshot - same id
    1366019448: "M45 MEUSOC",      # R03 body, R04 headshot - same id
    3099101909: "MELEE",           # R05
    133651070436: "FRAG GRENADE",  # R06
    133651070294: "NITRO CELL",    # R07
    133651069300: "ENTRY DENIAL DEVICE",  # R10, Kapkan
    133651069306: "GU MINE",       # R11, Lesion
}


def test_ground_truth_ids_resolve():
    for cause_id, name in GT.items():
        assert CAUSE_ID_TO_NAME.get(cause_id) == name


def test_anomalous_id_is_withheld():
    # 70077334926 is GT-confirmed for a Fuze cluster-charge kill, but 8 organic
    # kills by operators who cannot use cluster charges carry the same id. GT
    # confirms what it meant in one context, not that the name generalises, so
    # it stays unnamed rather than wrong. See findings doc "Anomaly" section.
    assert CAUSE_ID_TO_NAME.get(70077334926) is None


def test_no_empty_names():
    assert all(isinstance(v, str) and v for v in CAUSE_ID_TO_NAME.values())


def test_keys_are_ints():
    assert all(isinstance(k, int) for k in CAUSE_ID_TO_NAME)


def test_ground_truth_entries_survive_regeneration():
    # Regenerating the corpus block must never overwrite or drop a GT entry.
    for cause_id, name in GT.items():
        assert CAUSE_ID_TO_NAME.get(cause_id) == name


def test_table_has_corpus_entries_beyond_ground_truth():
    assert len(CAUSE_ID_TO_NAME) > len(GT)
