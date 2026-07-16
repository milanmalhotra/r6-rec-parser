"""Scratch: dump ammo-event TLV chains per weapon EID, in stream order, to find
which hash decrements per shot (candidate 'current magazine ammo' field).
Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from pathlib import Path
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.scan import scan
from recparser.stream import ByteReader

AMMO_SIG = bytes.fromhex("77ca96de")


def parse_tlv_chain(data: bytes, p: int, max_entries: int = 30):
    entries = []
    for _ in range(max_entries):
        if p >= len(data):
            break
        type_byte = data[p]
        if type_byte == 0x01:
            size = 1
        elif type_byte == 0x04:
            size = 4
        elif type_byte == 0x08:
            size = 8
        else:
            break
        vp = p + 1
        if vp + size > len(data):
            break
        value = int.from_bytes(data[vp:vp + size], "little")
        mp = vp + size
        if mp >= len(data) or data[mp] not in (0x22, 0x23):
            break
        hp = mp + 1
        if hp + 4 > len(data):
            break
        hash_val = int.from_bytes(data[hp:hp + 4], "little")
        entries.append((hash_val, type_byte, value))
        p = hp + 4
    return entries


def main():
    rec_path = Path(sys.argv[1])
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)

    hits = scan(stream, [AMMO_SIG])
    print(f"{len(hits)} ammo-marker hits in {rec_path.name}")

    by_weapon = defaultdict(list)
    for h in hits:
        marker_start = h.offset - 4
        eid_off = marker_start - 8
        if eid_off < 0:
            continue
        pad = stream[marker_start - 4:marker_start]
        if pad != b"\x00\x00\x00\x00":
            continue
        weapon_eid = int.from_bytes(stream[eid_off:eid_off + 4], "little")
        entries = parse_tlv_chain(stream, h.offset)
        by_weapon[weapon_eid].append((h.offset, entries))

    print(f"{len(by_weapon)} distinct weapon EIDs")
    # Show the weapon with the most ammo events (richest sequence to inspect)
    richest = sorted(by_weapon.items(), key=lambda kv: -len(kv[1]))[:3]
    for eid, seq in richest:
        print(f"\n=== weapon EID {eid:#010x} — {len(seq)} ammo events ===")
        # collect per-hash value sequences
        hash_seqs = defaultdict(list)
        for offset, entries in seq:
            for hash_val, type_byte, value in entries:
                hash_seqs[hash_val].append(value)
        for hash_val, vals in sorted(hash_seqs.items()):
            # only show hashes that vary (candidates), skip constants
            if len(set(vals)) > 1:
                print(f"  {hash_val:#010x}: {vals}")


if __name__ == "__main__":
    sys.exit(main())
