"""Scratch: cross-reference the atk_op_swap per-player handle against the
rest of the stream.

scratch_atk_op_swap_identity.py found that each swap event carries a stable
per-player 4-byte entity handle right after a `da 69 14 d5` marker
(+ 0x08 tag + 8 bytes + 1 tag byte). In Match B, GreasyJam's swaps carry
c2ff13f0 and YabaDabaDoo4663's carry c1ff13f0, while their header
dissect_ids are ddff13f0 / eeff13f0 - same upper-3-bytes handle family,
different low byte. This script hunts for the association site: everywhere
the swap handle appears in the full decompressed stream, dump context, and
check proximity to usernames / dissect_ids / the 33d83d4f23 ID indicator,
to learn how to map swap-handle -> header player.

Not committed as product code.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader

MATCH_A = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common"
    r"\Tom Clancy's Rainbow Six Siege\MatchReplay"
    r"\Match-2026-08-05_18-40-02-4280\Match-2026-08-05_18-40-02-4280-R07.rec"
)
MATCH_B = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common"
    r"\Tom Clancy's Rainbow Six Siege\MatchReplay"
    r"\Match-2026-08-05_19-03-23-4280\Match-2026-08-05_19-03-23-4280-R01.rec"
)

TARGETS = {
    MATCH_A: {
        "swap_handle_GreasyJam": bytes.fromhex("1f600bf0"),
        "header_dissect_GreasyJam": bytes.fromhex("1a600bf0"),
    },
    MATCH_B: {
        "swap_handle_GreasyJam": bytes.fromhex("c2ff13f0"),
        "swap_handle_Yaba": bytes.fromhex("c1ff13f0"),
        "header_dissect_GreasyJam": bytes.fromhex("ddff13f0"),
        "header_dissect_Yaba": bytes.fromhex("eeff13f0"),
    },
}

USERNAMES = [b"GreasyJam", b"YabaDabaDoo4663"]


def load_stream(path: Path) -> bytes:
    data = path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def find_all(hay: bytes, needle: bytes) -> list[int]:
    out, pos = [], 0
    while (i := hay.find(needle, pos)) != -1:
        out.append(i)
        pos = i + 1
    return out


def hexdump(buf: bytes, base: int, width: int = 16) -> str:
    lines = []
    for i in range(0, len(buf), width):
        chunk = buf[i : i + width]
        hexpart = " ".join(f"{b:02x}" for b in chunk)
        asciipart = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"    {base + i:8d}  {hexpart:<47}  {asciipart}")
    return "\n".join(lines)


def main() -> None:
    for path, targets in TARGETS.items():
        stream = load_stream(path)
        print(f"########## {path.name} (stream {len(stream)} bytes) ##########")
        uname_hits = {u: find_all(stream, u) for u in USERNAMES}
        for u, hits in uname_hits.items():
            print(f"  username {u.decode()}: {len(hits)} hits at {hits[:20]}")
        for name, needle in targets.items():
            # handles appear as XXXXXXf0 followed by 00000000 padding
            hits = find_all(stream, needle + b"\x00\x00\x00\x00")
            print(f"\n  {name} = {needle.hex()} (+4 zero pad): {len(hits)} hits")
            for h in hits[:12]:
                # nearest username occurrence
                near = []
                for u, uh in uname_hits.items():
                    for x in uh:
                        if abs(x - h) < 600:
                            near.append(f"{u.decode()}@{x} (delta {x-h})")
                tag = stream[h - 1]
                print(f"    hit@{h} prev_tag=0x{tag:02x} near_usernames={near}")
            if len(hits) > 12:
                print(f"    ... {len(hits) - 12} more")
            # full context dump for the first few hits outside the known swap
            for h in hits[:4]:
                print(hexdump(stream[max(0, h - 96) : h + 64], max(0, h - 96)))
                print()
        print()


if __name__ == "__main__":
    main()
