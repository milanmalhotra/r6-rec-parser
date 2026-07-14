from recparser.scan import Hit, census, scan

# The six real signatures we register. None may be self-overlapping
# (a proper prefix equal to a suffix), because our find()-based scanner and
# r6-dissect's state-machine scanner only provably agree on such patterns.
REAL_PATTERNS = [
    bytes.fromhex("2207949bdc"), bytes.fromhex("22a9260be4"),
    bytes.fromhex("af9899ca"), bytes.fromhex("1f07efc9"),
    bytes.fromhex("5934e58b04"), bytes.fromhex("22a9c858d9"),
]


def _self_overlapping(p: bytes) -> bool:
    return any(p[:k] == p[-k:] for k in range(1, len(p)))


def test_real_patterns_are_not_self_overlapping():
    for p in REAL_PATTERNS:
        assert not _self_overlapping(p), p.hex()


def test_scan_finds_hits_positioned_after_pattern():
    data = b"..ABC...ABC.XY."
    hits = scan(data, [b"ABC", b"XY"])
    assert [(h.offset, h.pattern_index) for h in hits] == [(5, 0), (11, 0), (14, 1)]


def test_scan_result_sorted_across_patterns():
    data = b"XY..ABC"
    hits = scan(data, [b"ABC", b"XY"])
    assert [h.pattern_index for h in hits] == [1, 0]


def test_census_counts():
    data = b"ABC..ABC..XY"
    hits = scan(data, [b"ABC", b"XY"])
    c = census(hits, ["alpha", "xray"], len(data), zstd_sections=3)
    assert c == {
        "streamBytes": 12,
        "zstdSections": 3,
        "signatureHits": {"alpha": 2, "xray": 1},
    }
