"""Scratch: raw hexdump of the rec3 movement stream at arbitrary offsets.
Usage: scratch_rec3_hexat.py <offset> [nbytes]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.scratch_position_hunt import load_stream  # noqa: E402

REC = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_15-20-16-8216\Match-2026-07-19_15-20-16-8216-R01.rec"
)

_stream = None


def get_stream():
    global _stream
    if _stream is None:
        _stream = load_stream(REC)
    return _stream


def dump(offset: int, n: int = 128):
    stream = get_stream()
    for i in range(offset, offset + n, 16):
        row = stream[i:i + 16]
        hexs = " ".join(f"{b:02x}" for b in row)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        print(f"  {i:8d}  {hexs:<48}  {asc}")


if __name__ == "__main__":
    off = int(sys.argv[1])
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 128
    dump(off, n)
