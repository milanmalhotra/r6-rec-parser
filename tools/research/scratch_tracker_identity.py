"""Scratch: link HP-tracker handles to player identity in the init region.

Extracts:
  - profile-UUID records: 23 <owner4> 00000000 8a509bd0 24 <36-char uuid>
  - tracker pointers:        <owner4> 00000000 4154dcc4 <target4> (any marker)
  - player records (2207949bdc) with usernames, as blob boundaries
Joins owner entities to report (uuid, tracker, nearest player record).
Not committed as product code - throwaway research instrument.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader

UUID_PROP = bytes.fromhex("8a509bd0")
PTR_PROP = bytes.fromhex("4154dcc4")
PLAYER_SIG = bytes.fromhex("2207949bdc")


def find_all(stream, needle, start=0, end=None):
    end = len(stream) if end is None else end
    i = stream.find(needle, start, end)
    while i != -1:
        yield i
        i = stream.find(needle, i + 1, end)


def main():
    rec_path = Path(sys.argv[1])
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)

    players = []
    for i in find_all(stream, PLAYER_SIG):
        ln = stream[i + 5]
        name = stream[i + 6:i + 6 + ln]
        try:
            nm = name.decode()
        except UnicodeDecodeError:
            nm = repr(name)
        players.append((i, nm))
    print("player records:")
    for off, nm in players:
        print(f"  off={off} {nm!r}")

    print()
    print("uuid records:")
    uuids = []
    for i in find_all(stream, UUID_PROP):
        if stream[i + 4] != 0x24:
            continue
        raw = stream[i + 5:i + 5 + 36]
        try:
            u = raw.decode()
        except UnicodeDecodeError:
            continue
        if u.count("-") != 4:
            continue
        owner = stream[i - 8:i - 4].hex() if stream[i - 4:i] == b"\x00\x00\x00\x00" else None
        uuids.append((i, owner, u))
        print(f"  off={i} owner={owner} uuid={u}")

    print()
    print("tracker pointers (owner -> target):")
    ptrs = []
    for i in find_all(stream, PTR_PROP):
        if stream[i - 4:i] != b"\x00\x00\x00\x00":
            continue
        owner = stream[i - 8:i - 4].hex()
        target = stream[i + 4:i + 8].hex()
        ptrs.append((i, owner, target))
        print(f"  off={i} owner={owner} target={target}")

    # join: for each owner with a uuid, find its pointer(s)
    print()
    print("=== joined (uuid owner -> tracker target, nearest player record) ===")
    for uoff, owner, u in uuids:
        targets = sorted({t for _, o, t in ptrs if o == owner})
        # nearest player record BEFORE and AFTER the uuid record
        before = max(((o, nm) for o, nm in players if o <= uoff), default=None, key=lambda x: x[0])
        after = min(((o, nm) for o, nm in players if o > uoff), default=None, key=lambda x: x[0])
        print(f"uuid={u} owner={owner} trackers={targets} "
              f"prev_player={before} next_player={after}")


if __name__ == "__main__":
    sys.exit(main())
