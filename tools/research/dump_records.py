"""Dump raw records for a signature from a .rec event stream, with each
sliding 4-byte window interpreted as u32/i32/f32 LE — the primary instrument
for phase-2 interactive research (spec: research tooling section).

Usage (repo root):
  venv\\Scripts\\python tools\\research\\dump_records.py <file.rec> --sig 22d9133cba [--len 64] [--limit 20]
"""
import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.scan import scan  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402


def interpret_windows(payload: bytes, step: int = 1, word: int = 4) -> list[dict]:
    out = []
    for o in range(0, len(payload) - word + 1, step):
        w = payload[o:o + word]
        out.append({
            "offset": o,
            "hex": w.hex(),
            "u32": int.from_bytes(w, "little"),
            "i32": int.from_bytes(w, "little", signed=True),
            "f32": struct.unpack("<f", w)[0],
        })
    return out


def format_record(sig_hex: str, stream_offset: int, payload: bytes) -> str:
    lines = [f"sig={sig_hex} offset={stream_offset} len={len(payload)}"]
    for w in interpret_windows(payload):
        f32 = f"{w['f32']:.6g}"
        lines.append(f"  +{w['offset']:03d} {w['hex']}  u32={w['u32']:<12} "
                     f"i32={w['i32']:<12} f32={f32}")
    return "\n".join(lines)


def load_stream(rec_path: Path) -> bytes:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rec", type=Path)
    ap.add_argument("--sig", required=True, help="signature hex, e.g. 22d9133cba")
    ap.add_argument("--len", dest="length", type=int, default=64,
                    help="payload bytes to dump after the signature")
    ap.add_argument("--limit", type=int, default=20, help="max records (0 = all)")
    args = ap.parse_args()

    stream = load_stream(args.rec)
    sig = bytes.fromhex(args.sig)
    hits = scan(stream, [sig])
    print(f"{len(hits)} hits for {args.sig} in {args.rec.name}")
    shown = hits if args.limit == 0 else hits[:args.limit]
    for h in shown:
        print(format_record(args.sig, h.offset, stream[h.offset:h.offset + args.length]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
