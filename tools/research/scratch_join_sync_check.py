"""Scratch: is the 0x4171D3C3 property block join-triggered state sync?

For each given .rec: count player-record signature hits (2207949bdc) with
offsets, count health-hash hits with offset range, and report stream length
and time-record layout. A round with no mid-round join should show 10 player
records; if it also shows zero (or structurally different) health-hash hits,
the join-sync hypothesis is supported.

Not committed as product code - throwaway research instrument.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.scan import scan
from recparser.stream import ByteReader

PLAYER_SIG = bytes.fromhex("2207949bdc")
HEALTH_HASH = bytes.fromhex("c3d37141")
TIME_SIG = bytes.fromhex("1f07efc9")


def main():
    for arg in sys.argv[1:]:
        rec_path = Path(arg)
        data = rec_path.read_bytes()
        r = ByteReader(data)
        read_header_magic(r)
        read_header(r)
        stream, _ = decompress_stream(data, r.offset)
        n = len(stream)

        ph = scan(stream, [PLAYER_SIG])
        hh = scan(stream, [HEALTH_HASH])
        tt = scan(stream, [TIME_SIG])
        t_offs = [h.offset for h in tt]

        print(f"=== {rec_path.name} ===")
        print(f"stream {n} bytes; {len(ph)} player records; {len(hh)} health-hash hits; {len(tt)} time records")
        print(f"player record offsets: {[f'{h.offset} ({h.offset/n:.1%})' for h in ph]}")
        if hh:
            first, last = hh[0].offset, hh[-1].offset
            print(f"health hash offset range: {first} ({first/n:.1%}) .. {last} ({last/n:.1%})")
        if t_offs:
            # find the big gap between init and event region
            big_gap_at = None
            for i in range(1, len(t_offs)):
                if t_offs[i] - t_offs[i-1] > 1_000_000:
                    big_gap_at = (t_offs[i-1], t_offs[i])
            print(f"time records: first={t_offs[0]} last={t_offs[-1]} biggest init->event gap: {big_gap_at}")
        # username strings after each player sig
        print("player record names:")
        for h in ph:
            ln = stream[h.offset]
            name = stream[h.offset+1:h.offset+1+ln]
            try:
                nm = name.decode()
            except UnicodeDecodeError:
                nm = repr(name)
            print(f"  off={h.offset} ({h.offset/n:.2%}) name={nm!r}")
        print()


if __name__ == "__main__":
    sys.exit(main())
