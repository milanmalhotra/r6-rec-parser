"""Scratch: all-handle differential scan for lean-right. For every handle that
has per-tick records inside the Border s2 hand-log windows, and every byte
offset, compare the value set inside center windows against lean-right
windows; report offsets whose values are stable within each state and
disjoint between them. Findings s15.
Run: venv/Scripts/python tools/research/scratch_lean_right_sweep.py <rec>
"""
import math, struct, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scratch_lean_tilt import load  # noqa: E402
from scratch_lean_right_quats import mmss, WINDOWS  # noqa: E402

def inwin(ms, wins): return any(mmss(a) >= ms >= mmss(b) for a, b in wins)

def main():
    stream, groups, bridge, census = load(sys.argv[1])
    per = {}
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for r in g.records:
            p = stream[r.payload_start:r.payload_start + r.length]
            per.setdefault((r.handle, p[:6]), []).append((ms, p))
    print("handle/prefix shapes:", len(per))
    hits = []
    for (h, pre), rs in per.items():
        c = [p for ms, p in rs if inwin(ms, WINDOWS["center"])]
        rt = [p for ms, p in rs if inwin(ms, WINDOWS["right"])]
        lf = [p for ms, p in rs if inwin(ms, WINDOWS["left"])]
        if len(c) < 15 or len(rt) < 15: continue
        minlen = min(len(p) for p in c + rt + lf)
        # byte level
        for off in range(minlen):
            cs = {p[off] for p in c}; rs_ = {p[off] for p in rt}
            if len(cs) <= 2 and len(rs_) <= 2 and not (cs & rs_):
                ls = {p[off] for p in lf} if lf else set()
                hits.append(("byte", h.hex(), pre.hex(), off, len(c), len(rt), sorted(cs), sorted(rs_), sorted(ls)))
        # float level
        for off in range(minlen - 3):
            def vals(ps):
                out = []
                for p in ps:
                    v = struct.unpack_from("<f", p, off)[0]
                    if math.isfinite(v) and abs(v) < 1e4: out.append(v)
                return out
            cv, rv = vals(c), vals(rt)
            if len(cv) < len(c) * .9 or len(rv) < len(rt) * .9: continue
            c_lo, c_hi = min(cv), max(cv); r_lo, r_hi = min(rv), max(rv)
            span = max(c_hi - c_lo, r_hi - r_lo)
            gap = max(r_lo - c_hi, c_lo - r_hi)
            if gap > 0 and gap > 3 * max(span, 1e-3):
                lv = vals(lf) if lf else []
                hits.append(("float", h.hex(), pre.hex(), off, len(c), len(rt),
                             (round(c_lo, 3), round(c_hi, 3)), (round(r_lo, 3), round(r_hi, 3)),
                             (round(min(lv), 3), round(max(lv), 3)) if lv else None))
    print(f"{len(hits)} candidate offsets (center vs right disjoint)")
    for hh in hits[:80]:
        print("  ", hh)

if __name__ == "__main__":
    main()
