"""Scratch: is the BMA+30 component a function of yaw? Findings s13 next step.
Run: venv\\Scripts\python tools\research\scratch_lean_yaw_corr.py <rec> [pawnhex]
"""
import math, struct, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader
from recparser.proplog import ClockTable
from recparser.movement import walk_movement, classify_handles
from recparser.positions import build_bridge, extract_traces
from _lean_legacy import BMA_TAG, LEAN_LEFT_OFFSET

def load(path):
    data = Path(path).read_bytes(); r = ByteReader(data)
    read_header_magic(r); read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream); bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, False, [])
    census = classify_handles(stream, groups)
    return stream, groups, bridge, census

def bma_floats(stream, groups, bridge, pawn, lo=14, hi=94):
    out = []
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            if rec.handle != pawn: continue
            p = stream[rec.payload_start:rec.payload_start + rec.length]
            b = p.find(BMA_TAG)
            if b == -1: continue
            fl = {}
            for off in range(lo, hi, 4):
                if b + off + 4 <= len(p):
                    v = struct.unpack_from("<f", p, b + off)[0]
                    if math.isfinite(v): fl[off] = v
            out.append((ms, fl))
    return out

def main():
    path = sys.argv[1]
    stream, groups, bridge, census = load(path)
    pawn = bytes.fromhex(sys.argv[2]) if len(sys.argv) > 2 else None
    if pawn is None:
        counts = {}
        for g in groups:
            for rec in g.records:
                p = stream[rec.payload_start:rec.payload_start+rec.length]
                if BMA_TAG in p: counts[rec.handle] = counts.get(rec.handle, 0) + 1
        pawn = max(counts, key=counts.get)
    print("pawn", pawn.hex())
    rows = bma_floats(stream, groups, bridge, pawn)
    print("bma ticks", len(rows))
    # 1. which 4-float windows containing offset 30 are unit-norm?
    for start in (18, 22, 26, 30):
        offs = [start + 4*i for i in range(4)]
        norms = [sum(fl[o]**2 for o in offs) for _, fl in rows if all(o in fl for o in offs)]
        if norms:
            ok = sum(1 for n in norms if abs(n-1) < 0.05)
            print(f"window {offs}: unit-norm on {ok}/{len(norms)} ticks")
    # 2. yaw correlation with the v30 component
    _, yaw = extract_traces(stream, groups, [pawn], bridge)
    ys = sorted(yaw[pawn]); print("yaw samples", len(ys))
    import bisect
    keys = [t for t, _ in ys]
    def held(ms):
        i = bisect.bisect_right(keys, ms) - 1
        return ys[i][1] if i >= 0 else None
    bins = {}
    pairs = []
    for ms, fl in rows:
        if 30 not in fl: continue
        y = held(ms)
        if y is None: continue
        pairs.append((ms, y, fl))
        b = int((y + 180) // 30) * 30 - 180
        bins.setdefault(b, []).append(fl[30])
    print("\nyaw-bin -> mean/min/max of v30, n")
    for b in sorted(bins):
        vs = bins[b]; print(f"  [{b:4d},{b+30:4d}) mean={sum(vs)/len(vs):+.3f} min={min(vs):+.3f} max={max(vs):+.3f} n={len(vs)}")
    # 3. sample rows every ~5 s: yaw and the block around 30
    print("\nsampled ticks: ms yaw | floats 18..46")
    last = -1e9
    for ms, y, fl in pairs:
        if ms - last < 5000: continue
        last = ms
        print(f"  {ms:8d} yaw={y:+7.1f} | " + " ".join(f"{fl.get(o, float('nan')):+.3f}" for o in range(18, 50, 4)))
main()
