"""Scratch: decompose the BMA+22..+34 unit quaternion into world-frame bone
axes and test whether tilt-from-vertical is the yaw-invariant lean signal.
Run: venv/Scripts/python tools/research/scratch_lean_tilt.py <rec> [pawnhex]
"""
import math, struct, sys, bisect
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader
from recparser.proplog import ClockTable
from recparser.movement import walk_movement, classify_handles
from recparser.positions import build_bridge, extract_traces
from _lean_legacy import BMA_TAG, _filter_lean_holds, LEAN_LEFT_THRESHOLD

def load(path):
    data = Path(path).read_bytes(); r = ByteReader(data)
    read_header_magic(r); read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream); bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, False, [])
    return stream, groups, bridge, classify_handles(stream, groups)

def rotmat(x, y, z, w):
    return [[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
            [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
            [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]]

def quats(stream, groups, bridge, pawn):
    out = []
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            if rec.handle != pawn: continue
            p = stream[rec.payload_start:rec.payload_start+rec.length]
            b = p.find(BMA_TAG)
            if b == -1 or b + 38 > len(p): continue
            q = struct.unpack_from("<ffff", p, b + 22)
            if all(math.isfinite(v) for v in q) and abs(sum(v*v for v in q)-1) < 0.05:
                out.append((ms, q))
    return out

def main():
    stream, groups, bridge, census = load(sys.argv[1])
    if len(sys.argv) > 2: pawn = bytes.fromhex(sys.argv[2])
    else:
        counts = {}
        for g in groups:
            for rec in g.records:
                if BMA_TAG in stream[rec.payload_start:rec.payload_start+rec.length]:
                    counts[rec.handle] = counts.get(rec.handle, 0) + 1
        pawn = max(counts, key=counts.get)
    qs = quats(stream, groups, bridge, pawn)
    print("pawn", pawn.hex(), "ticks", len(qs))
    # old detector runs (hold-filtered) as the reference lean windows
    old = _filter_lean_holds([(ms, abs(q[2]) > LEAN_LEFT_THRESHOLD) for ms, q in qs])
    runs = []; cur = None
    for ms, f in old:
        if f and cur is None: cur = [ms, ms]
        elif f: cur[1] = ms
        elif cur: runs.append(tuple(cur)); cur = None
    if cur: runs.append(tuple(cur))
    print("old-detector runs (ms is countdown, so start > end):", [(a, b) for a, b in runs])
    _, yaw = extract_traces(stream, groups, [pawn], bridge)
    ys = sorted(yaw[pawn]); keys = [t for t, _ in ys]
    def held(ms):
        i = bisect.bisect_right(keys, ms) - 1
        return ys[i][1] if i >= 0 else None
    # per tick: world-z component of each local axis (column i of R), and
    # the local axes' horizontal direction
    def inrun(ms): return any(lo >= ms >= hi or hi >= ms >= lo for lo, hi in runs)
    stats = {True: [[], [], []], False: [[], [], []]}
    rows = []
    for ms, q in qs:
        R = rotmat(*q)
        zc = [R[2][i] for i in range(3)]
        for i in range(3): stats[inrun(ms)][i].append(zc[i])
        rows.append((ms, q, R, held(ms)))
    for lean in (False, True):
        print(f"\n{'LEAN' if lean else 'CENTER'} ticks: world-z component of local axes x,y,z")
        for i in range(3):
            v = stats[lean][i]
            if v: print(f"  axis{i}: mean={sum(v)/len(v):+.3f} min={min(v):+.3f} max={max(v):+.3f} n={len(v)}")
    print("\nsample every 3 s: ms yaw lean? | Rz row (world-z of local x,y,z) | q")
    last = -1e9
    for ms, q, R, y in rows:
        if abs(ms - last) < 3000: continue
        last = ms
        print(f"  {ms:9.0f} yaw={y if y is None else round(y,1)!s:>7} {'L' if inrun(ms) else ' '} | "
              + " ".join(f"{R[2][i]:+.3f}" for i in range(3)) + " | "
              + " ".join(f"{v:+.3f}" for v in q))
if __name__ == "__main__":
    main()
