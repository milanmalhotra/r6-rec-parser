"""Scratch: corpus-wide comparison of the open-ended leanLeft threshold
(abs(v) > LEAN_LEFT_THRESHOLD) against a narrower band (BAND_LO < abs(v) <
BAND_HI), for every pawn in every pinned-corpus round. Findings s13.

Written to test the hypothesis that a-0.83-style frozen-value false
positive (a long stationary hold, seen on Match-2026-07-12_17-21-40-21844
round 3, frfrmyg) is an out-of-band outlier a band check would exclude.
Result: the band fix helps that one case and a couple of others, but does
NOT generalize - most of the corpus's high-fraction player-rounds already
sit inside the band and are unaffected. See findings s13 for the full
writeup and the recommended next step (correlate the frozen value against
the player's own yaw).

Not committed as product code - throwaway research instrument, run with:
  venv\\Scripts\\python tools\\research\\scratch_lean_band_check.py
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402
from recparser.movement import walk_movement, classify_handles  # noqa: E402
from recparser.positions import build_bridge  # noqa: E402
from _lean_legacy import BMA_TAG, LEAN_LEFT_OFFSET  # noqa: E402

ROOTS = [
    Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
    Path(r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"),
]

OLD_THRESHOLD = 0.40
BAND_LO, BAND_HI = 0.40, 0.60


def analyze_round(path: Path):
    data = path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, False, [])
    census = classify_handles(stream, groups)

    results = []
    for pawn in census.pawns:
        vals = []
        for g in groups:
            ms = bridge.ms_at_frame(g.frame)
            for rec in g.records:
                if rec.handle != pawn or rec.length < LEAN_LEFT_OFFSET + 4:
                    continue
                p = stream[rec.payload_start:rec.payload_start + rec.length]
                bma_off = p.find(BMA_TAG)
                if bma_off == -1:
                    continue
                off = bma_off + LEAN_LEFT_OFFSET
                if off + 4 > len(p):
                    continue
                v = struct.unpack_from("<f", p, off)[0]
                vals.append((ms, v))
        if not vals:
            continue
        vals.sort(key=lambda t: -t[0])
        old_true = sum(1 for _, v in vals if abs(v) > OLD_THRESHOLD)
        new_true = sum(1 for _, v in vals if BAND_LO < abs(v) < BAND_HI)
        results.append((pawn, len(vals), old_true, new_true))
    return results


def main() -> int:
    rows = []
    for root in ROOTS:
        if not root.is_dir():
            continue
        for folder in sorted(root.iterdir()):
            if not folder.is_dir() or not folder.name.startswith("Match-"):
                continue
            for path in sorted(folder.glob("*.rec")):
                try:
                    results = analyze_round(path)
                except Exception as exc:
                    print(f"{path.name}: ERROR {exc}", file=sys.stderr)
                    continue
                for pawn, n, old_true, new_true in results:
                    if n == 0:
                        continue
                    rows.append((old_true / n, new_true / n, folder.name,
                                path.name, pawn.hex(), n, old_true, new_true))

    rows.sort(key=lambda row: -row[0])
    print(f"{len(rows)} pawn-rounds analyzed")
    print("\ntop 15 by OLD (open threshold) fraction, NEW (band) fraction alongside:")
    for old_f, new_f, match, rec_file, pawn, n, old_true, new_true in rows[:15]:
        print(f"  old={old_f:6.1%}  new={new_f:6.1%}  {match} {rec_file} {pawn}  "
              f"n={n} old_true={old_true} new_true={new_true}")

    rows.sort(key=lambda row: -row[1])
    print("\ntop 10 by NEW (band) fraction, to check nothing new blows up:")
    for old_f, new_f, match, rec_file, pawn, n, old_true, new_true in rows[:10]:
        print(f"  old={old_f:6.1%}  new={new_f:6.1%}  {match} {rec_file} {pawn}  "
              f"n={n} old_true={old_true} new_true={new_true}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
