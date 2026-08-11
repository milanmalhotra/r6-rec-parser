"""Scratch: kill-cause research phase B - ground-truth join.

Dumps every kill/death record (including retransmission duplicates) for each
round of the 2026-08-10 controlled match, with all decoded tail props, to pin
cause ids against the user's written-down facts:
  R01/R02 PDW9 body/headshot, R03/R04 M45 MEUSOC body/headshot, R05 melee,
  R06 frag grenade, R07 nitro cell, R08 breach charge, R09 Fuze cluster,
  R10 Kapkan EDD, R11 Lesion Gu mine, R12 Tachanka Shumikha launcher fire.
Usage: scratch_kill_cause6.py <match_dir>
Not committed as product code - throwaway research instrument.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader

from scratch_kill_cause2 import (
    FEEDBACK_SIG, parse_kill_record, parse_tail_props,
)

INTERESTING = ("f86cdd65", "419d9dd7", "82d816b6", "b592028f", "84bcc45b",
               "0548b241", "10ec1922", "fecc7e4c")


def main():
    match_dir = Path(sys.argv[1])
    for f in sorted(match_dir.glob("*.rec")):
        data = f.read_bytes()
        r = ByteReader(data)
        read_header_magic(r)
        header = read_header(r)
        stream, _ = decompress_stream(data, r.offset)
        print(f"\n=== {f.name}  (match {header.match_id})")
        start = 0
        while (i := stream.find(FEEDBACK_SIG, start)) != -1:
            start = i + 1
            rec = parse_kill_record(stream, i)
            if rec is None or rec["kind"] == "invalid":
                continue
            if rec["kind"] == "death":
                print(f"  DEATH @{rec['offset']}: {rec['target']}  "
                      f"r1={rec['r1'].hex(' ')}")
                continue
            props, _ = parse_tail_props(rec["tail"])
            pd = {h: v for h, t, v in props}
            fields = "  ".join(f"{k}={pd.get(k)}" for k in INTERESTING)
            print(f"  KILL @{rec['offset']}: {rec['username']} -> "
                  f"{rec['target']} hs={rec['headshot']} "
                  f"c198de70={rec['f_user']} 782e7b50={rec['f_a']}")
            print(f"      {fields}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
