"""Scratch: root-cause diagnostic for the session-8 yaw-signal gap finding
(docs/research/phase-3-findings.md). Confirmed: GreasyJam's pawn produces
zero b802 records for ~4.1s (169071-173156 ms) during a confirmed real turn,
Match-2026-07-18_17-08-15-30520-R01.rec.

Goal: gather evidence on WHAT ELSE is happening on that pawn's tick groups
during the gap - other FC-UPDATE tags (ADS 3801, prone 3005/3805, sprint
count-7), record length/shape changes (session-3's "second BMA = animation
overlay" signature), and whether the bone composite bytes change at all
during the gap (would mean orientation info exists but isn't the b802
family - a very different fix than "engine drops the event").

Usage: scratch_yaw_gap_diag.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.movement import walk_movement, classify_handles, FC_UPDATE  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402
from recparser.positions import build_bridge  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.header import read_header  # noqa: E402

REC = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-18_17-08-15-30520\Match-2026-07-18_17-08-15-30520-R01.rec"
)

PAWN_HANDLE = bytes.fromhex("0abd18f0")
GAP_LO_MS, GAP_HI_MS = 169071, 173156
WINDOW_LO_MS, WINDOW_HI_MS = 166000, 176000


def main() -> int:
    data = REC.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, strict=False, errors=[])
    census = classify_handles(stream, groups)
    print(f"pawns found: {len(census.pawns)}; target handle present: "
          f"{PAWN_HANDLE in census.pawns}")

    rows = []
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        if not (WINDOW_LO_MS <= ms <= WINDOW_HI_MS):
            continue
        for rec in g.records:
            if rec.handle != PAWN_HANDLE:
                continue
            p = rec.payload_start
            if stream[p:p + 4] != FC_UPDATE:
                continue
            tag = stream[p + 4:p + 6].hex()
            n_bma = stream.count(bytes.fromhex("020070889858"), p, p + rec.length)
            rows.append((ms, g.frame, tag, rec.length, n_bma))

    rows.sort(key=lambda x: -x[0])  # countdown clock: descending ms = forward in time... wait
    # countdown ms: larger ms = EARLIER in the round. Print in chronological
    # (decreasing ms) order to read top-to-bottom as it happened.
    print(f"\n{'ms':>8} {'frame':>8} {'tag':>6} {'len':>6} {'n_bma':>6}  in_gap")
    for ms, frame, tag, length, n_bma in rows:
        in_gap = GAP_LO_MS <= ms <= GAP_HI_MS
        marker = "  <-- GAP" if in_gap else ""
        print(f"{ms:8.0f} {frame:8d} {tag:>6} {length:6d} {n_bma:6d}{marker}")

    tags_in_gap = sorted({tag for ms, _, tag, _, _ in rows if GAP_LO_MS <= ms <= GAP_HI_MS})
    tags_outside = sorted({tag for ms, _, tag, _, _ in rows if not (GAP_LO_MS <= ms <= GAP_HI_MS)})
    print(f"\ntags seen INSIDE gap:  {tags_in_gap}")
    print(f"tags seen OUTSIDE gap: {tags_outside}")
    print(f"tags unique to gap:    {sorted(set(tags_in_gap) - set(tags_outside))}")
    print(f"tags missing in gap:   {sorted(set(tags_outside) - set(tags_in_gap))}")

    n_ticks_gap = len({(ms, frame) for ms, frame, *_ in rows if GAP_LO_MS <= ms <= GAP_HI_MS})
    print(f"\ndistinct tick groups with a record for this pawn inside the gap: {n_ticks_gap}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
