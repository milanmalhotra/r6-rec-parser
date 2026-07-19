"""Scratch: phase-3 position field hunt against the controlled Border 2F
recording (Match-2026-07-19_11-01-16-5776-R01, player GreasyJam/Vigil).

Step 1: build the clock timeline and sanity-check the user's mm:ss action log
against decoded round-clock (1837466c) ms values.

Not committed as product code - throwaway research instrument, matching this
project's established phase-2 scratch-tooling pattern.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.proplog import ClockTable, find_all  # noqa: E402

REC = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_11-01-16-5776\Match-2026-07-19_11-01-16-5776-R01.rec"
)

# User's action log, mm:ss game time (round clock, counting down).
ACTIONS = [
    ("29:58", "turn ~90 right, walk forward (leg1 start)"),
    ("29:56", "turn ~90 left, walk towards corner1 (leg1 direction change)"),
    ("29:52", "arrive corner1, turn ~180 to face back"),
    ("29:39", "start turning ~90 right to face corner2"),
    ("29:31", "start walking straight to corner2 (wall-clutter bumps expected)"),
    ("29:28", "arrive corner2"),
    ("29:22", "start turning ~90 left to look toward corner3"),
    ("29:19", "finish turn, facing near corner3 (not exactly at it)"),
    ("29:14", "crouch"),
    ("29:05", "prone"),
    ("28:55", "back to crouch"),
    ("28:54", "back to standing"),
    ("28:48", "start walking towards the wall just faced"),
]


def mmss_to_ms(mmss: str) -> int:
    m, s = mmss.split(":")
    return (int(m) * 60 + int(s)) * 1000


def load_stream(rec_path: Path) -> bytes:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def main() -> int:
    stream = load_stream(REC)
    print(f"stream length: {len(stream)} bytes")

    clock = ClockTable(stream)
    ms_vals = [m for _, m in clock._table]
    print(f"clock region_start={clock.region_start}  entries={len(clock._table)}")
    print(f"ms range: max={max(ms_vals)} ({max(ms_vals)//60000}:{(max(ms_vals)//1000)%60:02d})"
          f"  min={min(ms_vals)} ({min(ms_vals)//60000}:{(min(ms_vals)//1000)%60:02d})")

    # Binary-search offset for a target ms (clock counts DOWN, so table is
    # sorted by offset ascending / ms descending - reuse ms_at's structure by
    # scanning for the first entry whose ms <= target).
    table = clock._table

    def offset_at_ms(target_ms: int) -> int | None:
        for off, ms in table:
            if ms <= target_ms:
                return off
        return None

    print("\nAction log -> byte offset:")
    for mmss, desc in ACTIONS:
        target = mmss_to_ms(mmss)
        off = offset_at_ms(target)
        actual_ms = clock.ms_at(off) if off is not None else None
        print(f"  {mmss} ({target} ms) -> offset={off} actual_ms={actual_ms}  :: {desc}")

    # FC-UPDATE record census
    fc_sig = bytes.fromhex("607385fe")
    fc_hits = list(find_all(stream, fc_sig, start=clock.region_start))
    print(f"\nFC-UPDATE (60 73 85 FE) hits in event region: {len(fc_hits)}")
    if fc_hits:
        print(f"  first offset={fc_hits[0]}  last offset={fc_hits[-1]}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
