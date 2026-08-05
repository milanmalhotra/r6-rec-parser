"""Scratch: corpus-wide sweep of the atk_op_swap handle hypothesis.

Runs the player-record-handle / swap-event-handle extraction (see
scratch_atk_op_swap_handle_verify.py) over every round of every match in the
live MatchReplay folder and reports aggregate stats: how many swap-sig events
(op != 0) exist, how many resolve to a player-record handle, the seek
distance distribution, and any collisions or unresolved events.

Not committed as product code.
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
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


def load_stream(path: Path) -> bytes:
    data = path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def main() -> None:
    files = sorted(REPLAY_ROOT.glob("Match-*/*.rec"))
    print(f"{len(files)} round files")
    tot_events = resolved = 0
    dist_counter: Counter[int] = Counter()
    tag_counter: Counter[int] = Counter()
    rounds_with_collision = 0
    problems = []
    for path in files:
        try:
            stream = load_stream(path)
        except Exception as e:
            problems.append(f"{path.name}: load failed: {type(e).__name__}")
            continue
        handles: dict[bytes, set[str]] = {}
        for h in scan(stream, [PLAYER_SIG]):
            r = ByteReader(stream, h.offset)
            try:
                username = r.string()
                r.seek(PLAYER_SWAP_INDICATOR)
                r.skip(8)
                if r.bytes(1)[0] == 0x9D:
                    continue
                if r.uint64() == 0:
                    continue
                if r.bytes(1)[0] != 0x22:
                    continue
                r.seek(ID_INDICATOR)
                r.bytes(4)
                r.seek(HANDLE_MARKER)
                raw = r.bytes(11)
                if raw[7:] != b"\x00\x00\x00\x00":
                    problems.append(
                        f"{path.name}: {username}: pad != 0 ({raw.hex()})")
                    continue
                handles.setdefault(raw[3:7], set()).add(username)
            except Exception:
                continue
        if any(len(v) > 1 for v in handles.values()):
            rounds_with_collision += 1
            problems.append(f"{path.name}: handle collision "
                            f"{ {k.hex(): v for k, v in handles.items() if len(v) > 1} }")
        for h in scan(stream, [SWAP_SIG]):
            r = ByteReader(stream, h.offset)
            try:
                if r.uint64() == 0:
                    continue
                start = r.offset
                r.seek(SWAP_HANDLE_MARKER)
                dist = r.offset - start
                r.uint64()
                tag = r.bytes(1)[0]
                handle = r.bytes(4)
                pad = r.bytes(4)
            except Exception as e:
                problems.append(f"{path.name}: swap @{h.offset}: "
                                f"{type(e).__name__}")
                continue
            tot_events += 1
            dist_counter[dist] += 1
            tag_counter[tag] += 1
            if pad != b"\x00\x00\x00\x00":
                problems.append(f"{path.name}: swap @{h.offset}: pad "
                                f"{pad.hex()}")
            if handle in handles:
                resolved += 1
            else:
                problems.append(f"{path.name}: swap @{h.offset}: UNRESOLVED "
                                f"handle {handle.hex()} (dist {dist})")
    print(f"swap-sig events (op != 0): {tot_events}, resolved: {resolved} "
          f"({resolved / tot_events:.1%})")
    print(f"seek-distance distribution: {dict(dist_counter)}")
    print(f"tag distribution: { {f'{k:02x}': v for k, v in tag_counter.items()} }")
    print(f"rounds with handle collisions: {rounds_with_collision}")
    print(f"{len(problems)} problems:")
    for p in problems[:40]:
        print(f"  {p}")


if __name__ == "__main__":
    main()
