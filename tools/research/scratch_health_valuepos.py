"""Scratch: test whether the 0x4171D3C3 f32 value is a function of stream
position (clock-like) rather than per-entity state. For every health-hash
unit, print (offset, value) and compute correlation of value vs offset for
the nonzero values.
Not committed as product code - throwaway research instrument.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.scan import scan
from recparser.stream import ByteReader

HEALTH_HASH = bytes.fromhex("c3d37141")


def main():
    for arg in sys.argv[1:]:
        rec_path = Path(arg)
        data = rec_path.read_bytes()
        r = ByteReader(data)
        read_header_magic(r)
        read_header(r)
        stream, _ = decompress_stream(data, r.offset)

        pts = []
        for h in scan(stream, [HEALTH_HASH]):
            o = h.offset - 4
            val = struct.unpack_from("<f", stream, o + 4)[0]
            entity = stream[o + 8:o + 12].hex()
            pts.append((o, val, entity))

        nz = [(o, v) for o, v, _ in pts if v != 0.0]
        print(f"=== {rec_path.name}: {len(pts)} units, {len(nz)} nonzero values ===")
        if len(nz) >= 3:
            n = len(nz)
            xs = [o for o, _ in nz]
            ys = [v for _, v in nz]
            mx = sum(xs) / n
            my = sum(ys) / n
            cov = sum((x - mx) * (y - my) for x, y in nz)
            vx = sum((x - mx) ** 2 for x in xs)
            vy = sum((y - my) ** 2 for y in ys)
            rho = cov / (vx * vy) ** 0.5 if vx and vy else float("nan")
            print(f"pearson r (nonzero value vs stream offset): {rho:.4f}")
            slope = cov / vx
            print(f"slope: {slope*1e6:.4f} value-units per MB")
        for o, v, e in pts:
            if v != 0.0:
                print(f"  off={o} entity={e} value={v:.2f}")
        print()


if __name__ == "__main__":
    sys.exit(main())
