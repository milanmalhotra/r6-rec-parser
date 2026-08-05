"""Scratch: verify the atk_op_swap player-handle hypothesis end to end.

Hypothesis (from scratch_atk_op_swap_identity.py + _handle_xref.py):
  * Each player record carries a per-player 4-byte entity handle right after
    marker 85 4c 3b 1e (observed layout: 22 85 4c 3b 1e 01 00 23 <handle>
    00 00 00 00), reachable after the existing ID_INDICATOR seek.
  * Each atk_op_swap event carries the SAME handle for the swapping player,
    reachable by seeking da 69 14 d5 from the event start, reading a
    tag+uint64 (0x08 + 8 bytes), then 1 tag byte (0x23 or 0x1b), then the
    4-byte handle (followed by 4 zero bytes).

This script extracts both sides for the two ground-truth custom matches and
a couple of real 10-player replays, resolves every swap event to a username,
and checks: (a) GT swaps resolve to the correct player, (b) player-record
handles are distinct within a match, (c) every real swap event's handle
resolves to some player record handle.

Not committed as product code.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.ids import OPERATORS
from recparser.scan import scan
from recparser.stream import ByteReader

PLAYER_SIG = bytes.fromhex("2207949bdc")
SWAP_SIG = bytes.fromhex("22a9260be4")
PLAYER_SWAP_INDICATOR = bytes.fromhex("40f21504")
ID_INDICATOR = bytes.fromhex("33d83d4f23")
HANDLE_MARKER = bytes.fromhex("854c3b1e")
SWAP_HANDLE_MARKER = bytes.fromhex("da6914d5")

REPLAY_ROOT = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common"
    r"\Tom Clancy's Rainbow Six Siege\MatchReplay"
)
FILES = [
    REPLAY_ROOT / "Match-2026-08-05_18-40-02-4280"
    / "Match-2026-08-05_18-40-02-4280-R07.rec",
    REPLAY_ROOT / "Match-2026-08-05_19-03-23-4280"
    / "Match-2026-08-05_19-03-23-4280-R01.rec",
    # real matches, structural validation only (no swap ground truth)
    next((REPLAY_ROOT / "Match-2026-07-22_18-58-27-33372").glob("*R01.rec")),
    next((REPLAY_ROOT / "Match-2026-07-20_19-51-05-11364").glob("*R01.rec")),
]

# expected_username by stream offset of the event payload (GT, human-verified)
GT = {
    "Match-2026-08-05_18-40-02-4280-R07.rec": {
        1441180: ("Buck", "GreasyJam"),
        1454232: ("Nokk", "GreasyJam"),
    },
    "Match-2026-08-05_19-03-23-4280-R01.rec": {
        4928985: ("Twitch", "GreasyJam"),
        4934853: ("Blackbeard", "YabaDabaDoo4663"),
        4947338: ("Nomad", "GreasyJam"),
        4956568: ("Kali", "YabaDabaDoo4663"),
    },
}


def load_stream(path: Path) -> bytes:
    data = path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def player_handles(stream: bytes) -> dict[bytes, list[str]]:
    """handle -> usernames (list, to expose collisions)."""
    out: dict[bytes, list[str]] = {}
    for h in scan(stream, [PLAYER_SIG]):
        r = ByteReader(stream, h.offset)
        try:
            username = r.string()
            r.seek(PLAYER_SWAP_INDICATOR)
            r.skip(8)
            if r.bytes(1)[0] == 0x9D:  # duplicate packet
                continue
            op = r.uint64()
            if op == 0:
                continue
            if r.bytes(1)[0] != 0x22:
                continue
            r.seek(ID_INDICATOR)
            dissect_id = r.bytes(4)
            start = r.offset
            r.seek(HANDLE_MARKER)
            if r.offset - start > 300:
                print(f"    WARN {username}: handle marker {r.offset - start} "
                      "bytes after dissect_id, may have left the record")
            raw = r.bytes(11)  # expect 01 00|01, tag, handle(4), 00*4
            flags, tag, handle, pad = raw[:2], raw[2], raw[3:7], raw[7:]
            print(f"    player {username!r:20} dissect={dissect_id.hex()} "
                  f"flags={flags.hex()} tag={tag:02x} handle={handle.hex()} "
                  f"pad={pad.hex()}")
            out.setdefault(handle, []).append(username)
        except Exception as e:
            print(f"    player record @{h.offset}: {type(e).__name__}: {e}")
    return out


def swap_events(stream: bytes):
    """yield (offset, op, tag, handle, pad, mystery) for op!=0 swap-sig hits."""
    for h in scan(stream, [SWAP_SIG]):
        r = ByteReader(stream, h.offset)
        try:
            op = r.uint64()
            if op == 0:
                continue
            start = r.offset
            r.seek(SWAP_HANDLE_MARKER)
            dist = r.offset - start
            mystery = r.uint64()
            tag = r.bytes(1)[0]
            handle = r.bytes(4)
            pad = r.bytes(4)
            yield h.offset, op, tag, handle, pad, mystery, dist
        except Exception as e:
            print(f"    swap @{h.offset}: {type(e).__name__}: {e}")


def main() -> None:
    for path in FILES:
        stream = load_stream(path)
        gt = GT.get(path.name, {})
        print(f"########## {path.name} ##########")
        print("  -- player records --")
        handles = player_handles(stream)
        collisions = {k: v for k, v in handles.items() if len(set(v)) > 1}
        print(f"  distinct handles: {len(handles)}; collisions: "
              f"{collisions or 'none'}")
        print("  -- swap-sig events (op != 0) --")
        ok = bad = unresolved = 0
        for off, op, tag, handle, pad, mystery, dist in swap_events(stream):
            names = set(handles.get(handle, []))
            opname = OPERATORS.get(op, f"op={op}")
            verdict = ""
            if off in gt:
                exp_op, exp_user = gt[off]
                hit = opname == exp_op and names == {exp_user}
                verdict = f"  GT[{exp_op} by {exp_user}] -> " + (
                    "MATCH" if hit else "MISMATCH")
                ok += hit
                bad += not hit
            if not names:
                unresolved += 1
            print(f"    @{off:8} {opname:12} tag={tag:02x} "
                  f"handle={handle.hex()} pad={pad.hex()} dist={dist:3} "
                  f"-> {sorted(names) or 'UNRESOLVED'}{verdict}")
        print(f"  GT verdicts: {ok} match, {bad} mismatch; "
              f"unresolved swap handles: {unresolved}")
        print()


if __name__ == "__main__":
    main()
