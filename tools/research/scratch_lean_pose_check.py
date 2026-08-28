"""Scratch: corpus-wide comparison of the old one-component leanLeft detector
(abs(BMA+30) > 0.40) against a full-pose detector: angular distance of the
BMA+22..+34 unit quaternion from the canonical lean-left pose. Findings s14.
Run: venv/Scripts/python tools/research/scratch_lean_pose_check.py [angle_deg]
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
from recparser.positions import build_bridge
from _lean_legacy import BMA_TAG, _filter_lean_holds

ROOTS = [Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
         Path(r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match")]
Q_LEAN = (0.204, 0.676, 0.475, 0.525)     # mean over Oregon+Border controlled lean holds
POSE_DEG = float(sys.argv[1]) if len(sys.argv) > 1 else 10.0

def pose_angle(q):
    d = abs(sum(a * b for a, b in zip(q, Q_LEAN)))
    return math.degrees(2 * math.acos(min(1.0, d)))

def analyze_round(path):
    data = path.read_bytes(); r = ByteReader(data)
    read_header_magic(r); read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream); bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, False, [])
    census = classify_handles(stream, groups)
    out = []
    for pawn in census.pawns:
        old, new = [], []
        for g in groups:
            ms = bridge.ms_at_frame(g.frame)
            for rec in g.records:
                if rec.handle != pawn: continue
                p = stream[rec.payload_start:rec.payload_start + rec.length]
                b = p.find(BMA_TAG)
                if b == -1 or b + 38 > len(p): continue
                q = struct.unpack_from("<ffff", p, b + 22)
                if not all(math.isfinite(v) for v in q) or abs(sum(v*v for v in q) - 1) > 0.05: continue
                old.append((ms, abs(q[2]) > 0.40)); new.append((ms, pose_angle(q) < POSE_DEG))
        if old:
            n = len(old)
            o = sum(1 for _, f in _filter_lean_holds(old) if f); w = sum(1 for _, f in _filter_lean_holds(new) if f)
            out.append((pawn, n, o, w))
    return out

def main():
    rows = []
    for root in ROOTS:
        if not root.is_dir(): continue
        for folder in sorted(root.iterdir()):
            if not folder.is_dir() or not folder.name.startswith("Match-"): continue
            for path in sorted(folder.glob("*.rec")):
                try: res = analyze_round(path)
                except Exception as exc: print(f"{path.name}: ERROR {exc}", file=sys.stderr); continue
                for pawn, n, o, w in res: rows.append((o/n, w/n, folder.name, path.name, pawn.hex(), n, o, w))
    print(f"{len(rows)} pawn-rounds, pose threshold {POSE_DEG} deg, hold-filtered both")
    for key, label in ((0, "OLD"), (1, "POSE")):
        rows.sort(key=lambda r: -r[key])
        print(f"\ntop 15 by {label} fraction:")
        for old_f, new_f, match, f, pawn, n, o, w in rows[:15]:
            print(f"  old={old_f:6.1%} pose={new_f:6.1%}  {match} {f[-7:]} {pawn} n={n}")
    fr = sorted(r[1] for r in rows)
    print(f"\nPOSE fraction: max={fr[-1]:.1%} p95={fr[int(.95*len(fr))]:.1%} median={fr[len(fr)//2]:.1%} zero={sum(1 for x in fr if x==0)}/{len(fr)}")
    print(f"OLD  fraction: max={max(r[0] for r in rows):.1%} zero={sum(1 for r in rows if r[0]==0)}/{len(rows)}")
if __name__ == "__main__": main()
