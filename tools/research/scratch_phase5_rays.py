"""Scratch: phase-5 aim-ray burst extraction, the consolidated reproduction
path for the burst tables in `docs/research/phase-5-findings.md` (sessions 1
and 2). The discovery ran through ephemeral scripts in a temp directory; this
commits the extraction they shared.

Entry filter (stream offsets 0 .. ClockTable.region_start, every byte
alignment): bounded f32 triple at +0 (|x|,|y| < 500, |z| < 100, not all
zero), exact 1.0 at +12, unit-norm f32 triple at +16 (norm within 0.01 of
1.0), exact 0.0 at +28. The payload also carries two distance floats at
+32/+36. Entries are grouped into per-trigger-pull bursts by runs of
byte-identical direction, and each burst's pitch and heading are derived
from its direction. Anchoring bursts to round-clock times is out of scope
here; session 2 used ammo-anchor interpolation solo and the tick-group
bridge at ranked scale.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\scratch_phase5_rays.py <file.rec> [--json out.json] [--min-n 2]
"""
import argparse
import json
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.proplog import ClockTable  # noqa: E402
from tools.research.dump_records import load_stream  # noqa: E402

ONE = struct.pack("<f", 1.0)


def extract_entries(stream: bytes, move_end: int) -> list[dict]:
    """Every 50-byte aim entry in [0, move_end), via the compound filter."""
    entries = []
    i = stream.find(ONE, 0, move_end)
    while i != -1:
        o = i - 12
        if o >= 0 and o + 44 <= move_end:
            x, y, z = struct.unpack_from("<fff", stream, o)
            a, b, c = struct.unpack_from("<fff", stream, o + 16)
            pad = struct.unpack_from("<f", stream, o + 28)[0]
            if (pad == 0.0 and all(map(math.isfinite, (x, y, z, a, b, c)))
                    and abs(math.sqrt(a * a + b * b + c * c) - 1.0) <= 0.01
                    and abs(x) < 500 and abs(y) < 500 and abs(z) < 100
                    and (x, y, z) != (0.0, 0.0, 0.0)):
                f1, f2 = struct.unpack_from("<ff", stream, o + 32)
                entries.append({"off": o, "origin": [x, y, z],
                                "dir": [a, b, c],
                                "dirBytes": stream[o + 16:o + 28].hex(),
                                "f1": f1, "f2": f2})
        i = stream.find(ONE, i + 1, move_end)
    return entries


def group_bursts(entries: list[dict], gap: int = 20000) -> list[list[dict]]:
    """Group entries into bursts by runs of byte-identical direction.

    Keying on the direction bytes is more robust than offset gaps during
    rapid fire, where consecutive bursts pack tightly; the gap bound only
    splits identical directions that recur far apart.
    """
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for e in entries:
        if cur and (e["dirBytes"] != cur[-1]["dirBytes"]
                    or e["off"] - cur[-1]["off"] > gap):
            groups.append(cur)
            cur = []
        cur.append(e)
    if cur:
        groups.append(cur)
    return groups


def classify(grp: list[dict], min_n: int) -> str:
    """Real shot burst, or one of the observed non-shot families."""
    a, b, c = grp[0]["dir"]
    # A firing cluster can end with a single-entry burst whose direction is
    # exactly (+1.0, ~0, ~0): a reset vector, not a shot. Counting these
    # inflates burst counts by one per cluster; the filter's denormal
    # false positives (x exactly 1.0, denormal y/z) are the same shape.
    if a == 1.0 and abs(b) < 1e-6 and abs(c) < 1e-6:
        return "reset"
    if not (math.isfinite(grp[0]["f1"]) and math.isfinite(grp[0]["f2"])):
        return "degenerate"
    if len(grp) < min_n:
        return "small"
    return "real"


def burst_row(grp: list[dict], min_n: int) -> dict:
    e0 = grp[0]
    a, b, c = e0["dir"]
    return {"start": e0["off"], "end": grp[-1]["off"], "n": len(grp),
            "kind": classify(grp, min_n),
            "pitch": round(math.degrees(math.asin(max(-1.0, min(1.0, c)))), 2),
            "head": round(math.degrees(math.atan2(b, a)), 2),
            "dir": [a, b, c], "origin": e0["origin"],
            "f1": round(e0["f1"], 2), "f2": round(e0["f2"], 2)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rec", type=Path)
    ap.add_argument("--json", type=Path, help="write full burst list here")
    ap.add_argument("--min-n", type=int, default=2,
                    help="minimum entries for a real burst (default 2)")
    ap.add_argument("--gap", type=int, default=20000,
                    help="burst locality window in bytes (default 20000)")
    args = ap.parse_args()

    stream = load_stream(args.rec)
    clock = ClockTable(stream)
    move_end = clock.region_start
    entries = extract_entries(stream, move_end)
    bursts = [burst_row(g, args.min_n)
              for g in group_bursts(entries, args.gap)]
    kinds: dict[str, int] = {}
    for b in bursts:
        kinds[b["kind"]] = kinds.get(b["kind"], 0) + 1

    print("stream=%d bytes, movement section ends at %d"
          % (len(stream), move_end))
    print("entries=%d bursts=%d by kind %s"
          % (len(entries), len(bursts), dict(sorted(kinds.items()))))
    for b in bursts:
        print("  off=[%8d,%8d] n=%3d %-10s pitch=%+7.2f head=%8.2f "
              "origin=(%7.2f,%8.2f,%6.2f) f1=%.2f f2=%.2f"
              % (b["start"], b["end"], b["n"], b["kind"], b["pitch"],
                 b["head"], b["origin"][0], b["origin"][1], b["origin"][2],
                 b["f1"], b["f2"]))
    if args.json:
        args.json.write_text(json.dumps(
            {"streamLen": len(stream), "regionStart": move_end,
             "nEntries": len(entries), "bursts": bursts}, indent=1),
            encoding="utf-8")
        print("wrote %s" % args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
