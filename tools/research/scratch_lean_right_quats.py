"""Scratch: enumerate unit-quaternion blocks on the player's pawn handle and
compare each block's pose across logged center / lean-left / lean-right
windows (Border s2 hand log). Lean-right hunt, findings s15.
Run: venv/Scripts/python tools/research/scratch_lean_right_quats.py <rec> <pawnhex>
"""
import math, struct, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scratch_lean_tilt import load, BMA_TAG  # noqa: E402

def mmss(s):
    m, sec = s.split(":"); return (int(m) * 60 + int(sec)) * 1000.0

WINDOWS = {  # from tools/research/scratch_lean_hunt.py's log; trimmed 1 s each side
    "center": [("28:26", "28:25"), ("28:21", "28:20"), ("28:07", "28:04")],
    "left":   [("28:32", "28:28"), ("28:19", "28:17"), ("28:12", "28:09")],
    "right":  [("28:24", "28:22"), ("28:15", "28:13")],
}

def canon(q): return tuple(-v for v in q) if q[3] < 0 else q

def main():
    stream, groups, bridge, census = load(sys.argv[1])
    pawn = bytes.fromhex(sys.argv[2])
    recs = []   # (ms, payload)
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            if rec.handle == pawn:
                recs.append((ms, stream[rec.payload_start:rec.payload_start + rec.length]))
    print("records on pawn:", len(recs))
    by_shape = {}
    for ms, p in recs:
        key = (p[:6].hex(), len(p) // 8 * 8)
        by_shape.setdefault(key, []).append((ms, p))
    for key, rs in sorted(by_shape.items(), key=lambda kv: -len(kv[1])):
        if len(rs) < 50: continue
        print(f"\nshape prefix={key[0]} len~{key[1]} n={len(rs)}")
        minlen = min(len(p) for _, p in rs)
        for off in range(0, minlen - 16 + 1):
            vals = []
            for ms, p in rs:
                q = struct.unpack_from("<ffff", p, off)
                if all(math.isfinite(v) for v in q) and abs(sum(v * v for v in q) - 1) < 0.02:
                    vals.append((ms, canon(q)))
            if len(vals) < 0.9 * len(rs): continue
            # pose per window
            stats = {}
            for label, wins in WINDOWS.items():
                sel = [q for ms, q in vals if any(mmss(a) >= ms >= mmss(b) for a, b in wins)]
                if not sel: continue
                n = len(sel); m = [sum(q[i] for q in sel) / n for i in range(4)]
                sd = max((sum((q[i] - m[i]) ** 2 for q in sel) / n) ** .5 for i in range(4))
                stats[label] = (m, sd, n)
            def ang(a, b):
                d = abs(sum(x * y for x, y in zip(a, b))); return math.degrees(2 * math.acos(min(1, d)))
            if "center" in stats and "right" in stats:
                cr = ang(stats["center"][0], stats["right"][0]); cl = ang(stats["center"][0], stats["left"][0]) if "left" in stats else float("nan")
                flag = " <== right differs" if cr > 8 else ""
                print(f"  off {off:3d}: unit on {len(vals)}/{len(rs)}  center->right {cr:5.1f} deg  center->left {cl:5.1f} deg  "
                      f"sd(center)={stats['center'][1]:.3f} sd(right)={stats['right'][1]:.3f}{flag}")
if __name__ == "__main__":
    main()
