import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.mine_signatures import mine_ngrams  # noqa: E402


def test_mine_counts_repeated_ngrams():
    stream = b"\x01\x02\x03\x04" * 3 + b"\xaa\xbb"
    counts = mine_ngrams(stream)
    assert counts[b"\x01\x02\x03\x04"] == 3


def test_mine_excludes_substrings_of_known_signatures():
    known = (bytes.fromhex("2207949bdc"),)
    stream = bytes.fromhex("2207949bdc") * 5
    counts = mine_ngrams(stream, known=known)
    assert bytes.fromhex("2207949b") not in counts
    assert bytes.fromhex("07949bdc") not in counts


def test_mine_skips_constant_ngrams():
    counts = mine_ngrams(bytes(100))
    assert b"\x00\x00\x00\x00" not in counts


def test_known_signatures_track_recparser_patterns():
    from recparser.round import PATTERNS
    from tools.research.mine_signatures import KNOWN_SIGNATURES
    assert KNOWN_SIGNATURES == tuple(sig for _, sig, _ in PATTERNS)
