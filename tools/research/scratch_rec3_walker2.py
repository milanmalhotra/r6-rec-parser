"""Scratch: walk the ENTIRE movement section as length-prefixed records:
    [handle 4B, low16 varies, high16 == 00 f0][00 00 00 00][u32 len][payload]
Records verified byte-exact in a hand-decoded stretch (rappel region).
Between records there are occasional short unheadered blobs (e.g. a 14-byte
tail after the big 127000f0 player record) - the walker scans forward to the
next plausible header and logs skipped bytes.

Census questions:
  1. coverage - do records + small slack tile the whole section?
  2. record types by handle, and payload FC-UPDATE subtype tags
  3. is the 127000f0 (player) record the per-tick heartbeat? count vs packets
  4. what handles live inside the 50KB "BMA-free" hole (hard breach)?
  5. the u32 in the 14-byte tail - frame counter? dump a sample sequence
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


def plausible_header(stream, o, end):
    if o + 12 > end:
        return None
    # handle pattern xx xx nn f0 - third byte 00 in solo recordings, but
    # 01+ appears with more entities (2-player rec)
    if stream[o + 3] != 0xF0:
        return None
    if stream[o + 4:o + 8] != b"\x00\x00\x00\x00":
        return None
    ln = int.from_bytes(stream[o + 8:o + 12], "little")
    if not (4 <= ln < 100000) or o + 12 + ln > end:
        return None
    return ln


def walk(stream, start, end):
    """Yield ('rec', off, handle, len, payload_off) and ('slack', off, nbytes)."""
    o = start
    while o < end:
        ln = plausible_header(stream, o, end)
        if ln is not None:
            yield ("rec", o, stream[o:o + 4].hex(), ln, o + 12)
            o = o + 12 + ln
            continue
        s = o
        while o < end and plausible_header(stream, o, end) is None:
            o += 1
        yield ("slack", s, o - s)


def main() -> int:
    stream = load_stream(REC)
    clock = ClockTable(stream)
    end = clock.region_start

    # find the first plausible header from the start of the stream
    items = list(walk(stream, 0, end))
    recs = [it for it in items if it[0] == "rec"]
    slacks = [it for it in items if it[0] == "slack"]
    rec_bytes = sum(12 + it[3] for it in recs)
    slack_bytes = sum(it[2] for it in slacks)
    print(f"records={len(recs)}  slack blobs={len(slacks)}")
    print(f"bytes: records={rec_bytes} slack={slack_bytes} "
          f"total={rec_bytes + slack_bytes} section={end} "
          f"(record coverage {rec_bytes / end * 100:.1f}%)")

    print("\nslack size distribution (top 12):")
    for size, cnt in Counter(it[2] for it in slacks).most_common(12):
        print(f"  {size:6d}B x {cnt}")

    print("\nrecords by handle (top 20):")
    hc = Counter(it[2] for it in recs)
    for h, cnt in hc.most_common(20):
        lens = Counter(it[3] for it in recs if it[2] == h)
        top_lens = ", ".join(f"{l}x{c}" for l, c in lens.most_common(3))
        print(f"  {h}: n={cnt}  lens: {top_lens}")

    n_pkt = len(clock._table)
    print(f"\nproperty packets: {n_pkt}")
    for h, cnt in hc.most_common(6):
        print(f"  handle {h}: {cnt} ({'MATCHES packets' if abs(cnt - n_pkt) < 30 else ''})")

    # payload first-6-bytes tag census per top handle
    print("\npayload signature census (first 6 bytes) for top 8 handles:")
    for h, _ in hc.most_common(8):
        tags = Counter(stream[it[4]:it[4] + 6].hex() for it in recs if it[2] == h)
        tops = ", ".join(f"{t}x{c}" for t, c in tags.most_common(4))
        print(f"  {h}: {tops}")

    # what lives inside the old 50KB BMA hole (2371525..2422484)?
    print("\nrecords inside the 50KB BMA-free hole (2371525-2422484):")
    hole = Counter(it[2] for it in recs if 2371525 <= it[1] < 2422484)
    for h, cnt in hole.most_common(10):
        print(f"  {h}: {cnt}")

    # sample the 14-byte tails: first u32 after each 127000f0 record payload
    print("\nfirst u32 after ten consecutive 127000f0 payload ends (counter?):")
    shown = 0
    for it in recs:
        if it[2] == "127000f0" and it[1] > 3_000_000:
            tail_off = it[4] + it[3]
            val = int.from_bytes(stream[tail_off:tail_off + 4], "little")
            print(f"  rec @{it[1]} len={it[3]} tail u32={val}")
            shown += 1
            if shown >= 10:
                break
    return 0


if __name__ == "__main__":
    sys.exit(main())
