"""Scratch: count all occurrence forms of the hit prop 252676c9 and related
props across the whole stream; print recording player info.
Not committed as product code - throwaway research instrument.
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader


def find_all(stream, needle, start=0):
    i = stream.find(needle, start)
    while i != -1:
        yield i
        i = stream.find(needle, i + 1)


def main():
    rec_path = Path(sys.argv[1])
    props = sys.argv[2].split(",") if len(sys.argv) > 2 else ["252676c9"]
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    print(f"recording_player_id={header.recording_player_id!r} "
          f"recording_profile_id={header.recording_profile_id!r}")
    for p in header.players:
        mark = " <-- RECORDER" if (header.recording_profile_id and p.profile_id == header.recording_profile_id) else ""
        print(f"  {p.username!r} profile_id={p.profile_id!r}{mark}")
    stream, _ = decompress_stream(data, r.offset)

    for prop_hex in props:
        prop = bytes.fromhex(prop_hex)
        forms = Counter()
        offs_22 = []
        for i in find_all(stream, prop):
            if i >= 9 and stream[i - 9] == 0x23 and stream[i - 4:i] == b"\x00\x00\x00\x00":
                forms["23-form"] += 1
            elif i >= 1 and stream[i - 1] == 0x22:
                forms["22-form"] += 1
                offs_22.append(i)
            elif i >= 1 and stream[i - 1] == 0x26:
                forms["26-form"] += 1
            elif i >= 9 and stream[i - 9] in (0x18, 0x1a, 0x1b, 0x1e) and stream[i - 4:i] == b"\x00\x00\x00\x00":
                forms[f"{stream[i-9]:02x}-form"] += 1
            else:
                forms["other"] += 1
        print(f"prop {prop_hex}: {dict(forms)}")
        for i in offs_22[:20]:
            print(f"  22-form at {i}: ctx {stream[i-40:i+20].hex()}")


if __name__ == "__main__":
    sys.exit(main())
