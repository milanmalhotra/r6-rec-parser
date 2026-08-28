"""Scratch: bone-forward heading (BMA+22..+34 quaternion, local z in world)
minus the player's held yaw, center vs lean ticks. Findings s14 candidate for
a yaw-invariant lean-left detector.
Run: venv/Scripts/python tools/research/scratch_lean_relyaw.py <rec> [pawnhex]
"""
import math, sys, bisect
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scratch_lean_tilt import load, quats, rotmat, BMA_TAG  # noqa: E402
from recparser.positions import extract_traces  # noqa: E402
from _lean_legacy import _filter_lean_holds, LEAN_LEFT_THRESHOLD  # noqa: E402

def wrap(d): return (d + 180.0) % 360.0 - 180.0

def analyze(path, pawn=None):
    stream, groups, bridge, census = load(path)
    if pawn is None:
        counts = {}
        for g in groups:
            for rec in g.records:
                if BMA_TAG in stream[rec.payload_start:rec.payload_start+rec.length]:
                    counts[rec.handle] = counts.get(rec.handle, 0) + 1
        pawn = max(counts, key=counts.get)
    qs = quats(stream, groups, bridge, pawn)
    old = _filter_lean_holds([(ms, abs(q[2]) > LEAN_LEFT_THRESHOLD) for ms, q in qs])
    runs = []; cur = None
    for ms, f in old:
        if f and cur is None: cur = [ms, ms]
        elif f: cur[1] = ms
        elif cur: runs.append(tuple(cur)); cur = None
    if cur: runs.append(tuple(cur))
    inrun = lambda ms: any(a >= ms >= b for a, b in runs)
    _, yaw = extract_traces(stream, groups, [pawn], bridge)
    ys = sorted(yaw[pawn]); keys = [t for t, _ in ys]
    def held(ms):
        i = bisect.bisect_right(keys, ms) - 1
        return ys[i][1] if i >= 0 else None
    rows = []
    for ms, q in qs:
        R = rotmat(*q)
        fx, fy, fz = R[0][2], R[1][2], R[2][2]
        heading = math.degrees(math.atan2(fy, fx)); pitch = math.degrees(math.asin(max(-1, min(1, fz))))
        y = held(ms)
        rows.append((ms, y, heading, pitch, None if y is None else wrap(heading - y), inrun(ms), q))
    return pawn, runs, rows

def main():
    pawn = bytes.fromhex(sys.argv[2]) if len(sys.argv) > 2 else None
    pawn, runs, rows = analyze(sys.argv[1], pawn)
    print("pawn", pawn.hex(), "ticks", len(rows), "old runs", len(runs))
    for L in (False, True):
        ds = [r[4] for r in rows if r[5] == L and r[4] is not None]
        ps = [r[3] for r in rows if r[5] == L]
        if not ds: continue
        # circular mean of delta
        cx = sum(math.cos(math.radians(d)) for d in ds) / len(ds); cy = sum(math.sin(math.radians(d)) for d in ds) / len(ds)
        print(f"{'LEAN' if L else 'CENTER'}: delta(heading-yaw) circ.mean={math.degrees(math.atan2(cy,cx)):+.1f} R={math.hypot(cx,cy):.2f} n={len(ds)} | pitch mean={sum(ps)/len(ps):+.1f} min={min(ps):+.1f} max={max(ps):+.1f}")
        h = {}
        for d in ds: h[int(d // 15) * 15] = h.get(int(d // 15) * 15, 0) + 1
        print("   delta hist (15 deg bins): " + " ".join(f"{k:+d}:{v}" for k, v in sorted(h.items())))
    print("per old-detector run: start end | delta mean, pitch mean, sd")
    for a, b in runs:
        rs = [r for r in rows if a >= r[0] >= b and r[4] is not None]
        if not rs: continue
        ds = [r[4] for r in rs]; ps = [r[3] for r in rs]
        print(f"  {a:9.0f} {b:9.0f} n={len(rs):4d} delta={sum(ds)/len(ds):+6.1f} sd={((sum((d-sum(ds)/len(ds))**2 for d in ds))/len(ds))**.5:5.1f}  pitch={sum(ps)/len(ps):+6.1f}")
    print("sample every 4 s: ms yaw heading pitch delta lean?")
    last = -1e9
    for ms, y, hd, pt, d, L, q in rows:
        if abs(ms - last) < 4000: continue
        last = ms
        print(f"  {ms:9.0f} yaw={'  None' if y is None else f'{y:+6.1f}'} hd={hd:+6.1f} pitch={pt:+5.1f} delta={'  None' if d is None else f'{d:+6.1f}'} {'L' if L else ''}")

if __name__ == "__main__":
    main()
