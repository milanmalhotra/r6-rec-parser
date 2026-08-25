import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.recoil_triple_scan import (  # noqa: E402
    iter_triples, near_point_triples, unit_triples,
)


def test_unit_triples_finds_planted_direction_at_any_alignment():
    for pad in range(4):
        stream = b"\x00" * pad + struct.pack("<fff", 0.0, 0.0, 1.0) + b"\xff" * 8
        found = unit_triples(stream)
        assert any(abs(t.z - 1.0) < 1e-6 and abs(t.x) < 1e-6 for t in found), pad


def test_unit_triples_rejects_non_unit_vectors():
    stream = struct.pack("<fff", 3.0, 4.0, 5.0)
    assert unit_triples(stream) == []


def test_unit_triples_rejects_all_zero_triple():
    assert unit_triples(b"\x00" * 12) == []


def test_iter_triples_skips_non_finite_values():
    stream = (struct.pack("<fff", float("nan"), 0.0, 1.0)
              + struct.pack("<fff", 0.0, 0.0, 1.0))
    found = list(iter_triples(stream))
    assert found, "the trailing finite triple must still be yielded"
    assert all(t.norm == t.norm for t in found)
    assert all(math.isfinite(t.x) for t in found)


def test_near_point_triples_filters_by_distance():
    stream = (struct.pack("<fff", 10.0, 10.0, 0.0)
              + struct.pack("<fff", 500.0, 500.0, 0.0))
    found = near_point_triples(stream, 0, (12.0, 10.0, 0.0), max_dist=10.0)
    assert len(found) == 1
    assert abs(found[0].x - 10.0) < 1e-6


def test_near_point_triples_excludes_triples_inside_min_dist():
    stream = (struct.pack("<fff", 12.1, 10.0, 0.0)
              + struct.pack("<fff", 10.0, 10.0, 0.0))
    center = (12.0, 10.0, 0.0)
    found = near_point_triples(stream, 0, center, max_dist=10.0)
    assert [t.x for t in found] == [10.0], \
        "the triple 0.1 from center must fall inside the default min_dist"
    both = near_point_triples(stream, 0, center, max_dist=10.0, min_dist=0.0)
    assert any(abs(t.x - 12.1) < 1e-3 for t in both)
