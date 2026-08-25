"""Lens B: sweep the stream for consecutive f32 triples, read either as a unit
direction or as a world point near a known position. Every byte offset is
tried, not every fourth: records are not guaranteed aligned to the stream
start, and a 4-aligned sweep would miss three quarters of them.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\recoil_triple_scan.py <file.rec> [--mode unit] [--tol 0.01]
"""
import argparse
import math
import struct
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.proplog import ClockTable  # noqa: E402
from tools.research.dump_records import load_stream  # noqa: E402

_F3 = struct.Struct("<fff")


@dataclass
class Triple:
    offset: int
    ms: int | None
    x: float
    y: float
    z: float
    norm: float


def iter_triples(stream: bytes, start: int = 0) -> Iterator[Triple]:
    end = len(stream) - 12
    for off in range(start, end + 1):
        x, y, z = _F3.unpack_from(stream, off)
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            continue
        yield Triple(off, None, x, y, z, math.sqrt(x * x + y * y + z * z))


def unit_triples(stream: bytes, start: int = 0, tol: float = 0.01) -> list[Triple]:
    return [t for t in iter_triples(stream, start)
            if abs(t.norm - 1.0) <= tol and t.norm > 0.0]


def near_point_triples(stream: bytes, start: int, center: tuple[float, float, float],
                       max_dist: float, min_dist: float = 0.5) -> list[Triple]:
    cx, cy, cz = center
    out = []
    for t in iter_triples(stream, start):
        d = math.sqrt((t.x - cx) ** 2 + (t.y - cy) ** 2 + (t.z - cz) ** 2)
        if min_dist <= d <= max_dist:
            out.append(t)
    return out


def stamp(triples: list[Triple], clock: ClockTable) -> list[Triple]:
    for t in triples:
        t.ms = clock.ms_at(t.offset)
    return triples


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rec", type=Path)
    ap.add_argument("--mode", choices=("unit",), default="unit")
    ap.add_argument("--tol", type=float, default=0.01)
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()

    stream = load_stream(args.rec)
    clock = ClockTable(stream)
    found = stamp(unit_triples(stream, clock.region_start, args.tol), clock)
    print("unit triples in live region: %d" % len(found))
    for t in found[:args.limit]:
        print("  off=%8d ms=%-9s (%8.4f,%8.4f,%8.4f) |v|=%.5f"
              % (t.offset, t.ms, t.x, t.y, t.z, t.norm))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
