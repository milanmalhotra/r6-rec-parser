"""Scratch: census of the live-tick region (post clock.region_start) in the
controlled Border 2F recording - which entity handles are active, and which
property hashes update most frequently on each. FC-UPDATE/BMA/BMB magics
turned out to have ZERO hits in this region (all 4836/2419 occurrences sit
in the huge pre-region_start state-sync dump instead) - same "real hash,
wrong record family" trap as the phase-2 health-property dead end. This
script looks at what's actually ticking in the real live region instead of
assuming the literature-derived record family.

Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.scratch_position_hunt import load_stream, REC  # noqa: E402
from recparser.proplog import ClockTable, find_all, full_form_handle, is_continuation_form  # noqa: E402


def main() -> int:
    stream = load_stream(REC)
    clock = ClockTable(stream)
    start, end = clock.region_start, len(stream)
    print(f"live region: [{start}, {end})  ({end - start} bytes)")

    handle_counts: Counter = Counter()
    prop_counts: Counter = Counter()
    handle_props: dict = defaultdict(Counter)

    i = start
    n_full = n_cont = 0
    while i < end - 9:
        b = stream[i]
        if b == 0x23:
            handle = stream[i + 1:i + 5]
            if stream[i + 5:i + 9] == b"\x00\x00\x00\x00":
                prop = stream[i + 9:i + 13]
                handle_counts[handle.hex()] += 1
                prop_counts[prop.hex()] += 1
                handle_props[handle.hex()][prop.hex()] += 1
                n_full += 1
        i += 1

    print(f"\n23-form full records scanned: {n_full}")
    print("\nTop 15 handles by record count:")
    for h, c in handle_counts.most_common(15):
        print(f"  handle={h} n={c}")

    print("\nTop 20 properties by record count (across all handles):")
    for p, c in prop_counts.most_common(20):
        print(f"  prop={p} n={c}")

    top_handle = handle_counts.most_common(1)[0][0] if handle_counts else None
    if top_handle:
        print(f"\nTop handle {top_handle}'s property breakdown:")
        for p, c in handle_props[top_handle].most_common(20):
            print(f"  prop={p} n={c}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
