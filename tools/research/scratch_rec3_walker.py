"""Scratch: try to WALK the movement section as length-prefixed records.

Observed header candidate before each tick's FC-UPDATE:
    [4B handle e.g. 12 70 00 f0][00 00 00 00][u32 len][payload...]
Verify by self-consistency: starting from a known header, does skipping
len (+ some fixed slack) land on another plausible header? Try slack values.
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.scratch_position_hunt import load_stream  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402

REC = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_15-20-16-8216\Match-2026-07-19_15-20-16-8216-R01.rec"
)


def plausible_header(stream, o):
    """handle xx xx 00 f0, then 4 zero bytes, then u32 len in [8, 100000)."""
    if stream[o + 2] != 0x00 or stream[o + 3] != 0xF0:
        return None
    if stream[o + 4:o + 8] != b"\x00\x00\x00\x00":
        return None
    ln = int.from_bytes(stream[o + 8:o + 12], "little")
    if not (8 <= ln < 100000):
        return None
    return ln


def main() -> int:
    stream = load_stream(REC)
    clock = ClockTable(stream)
    end = clock.region_start

    # known header offset from the hex dump: 3201309 has 12 70 00 f0 at
    # 3201299+10=3201309? verify by searching the exact bytes near 3201311.
    probe = stream.find(bytes.fromhex("127000f000000000"), 3201290, 3201340)
    print(f"probe header at {probe}")

    for slack in range(0, 24, 4):
        o = probe
        walked = 0
        while True:
            ln = plausible_header(stream, o)
            if ln is None or o + 12 + ln + slack > end:
                break
            o = o + 12 + ln + slack
            walked += 1
            if walked > 200:
                break
        print(f"slack={slack}: walked {walked} records, stopped at {o}")

    # Also try: len measured from the handle start (o + ln + slack)
    for slack in range(0, 24, 4):
        o = probe
        walked = 0
        while True:
            ln = plausible_header(stream, o)
            if ln is None or o + ln + slack > end:
                break
            o = o + ln + slack
            walked += 1
            if walked > 200:
                break
        print(f"[from-start] slack={slack}: walked {walked} records, stopped at {o}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
