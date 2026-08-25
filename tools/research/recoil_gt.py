"""Controlled recoil-recording ground truth: loads the hand-written notes and
aligns them to parsed shot times. The round clock counts DOWN, so a larger
clock value is earlier in real time.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\recoil_gt.py <parsed-round.json> --round R01
"""
import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HERE = Path(__file__).resolve().parent
DEFAULT_GT = HERE / "ground_truth" / "recoil" / "2026-08-24-oregon-recoil.json"


@dataclass
class LabeledShot:
    clock_secs: int
    aim: str
    target: int | None
    ads: bool
    spot: str | None
    block: object
    matched_secs: float | None = field(default=None)


def load_ground_truth(path: Path = DEFAULT_GT) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def labeled_shots(gt: dict, round_key: str) -> list[LabeledShot]:
    out = []
    for e in gt["rounds"][round_key]["events"]:
        if e.get("kind") != "shot":
            continue
        out.append(LabeledShot(clock_secs=e["clockSecs"], aim=e["aim"],
                               target=e.get("target"), ads=bool(e.get("ads")),
                               spot=e.get("spot"), block=e.get("block")))
    return out


def align_shots(labeled: list[LabeledShot], shot_secs: list[float],
                tol: float = 3.0) -> tuple[list[LabeledShot], list[float]]:
    """Greedy nearest match, closest pair first, each file shot used once.
    Greedy-by-distance rather than in order: a missing shot in the middle
    would otherwise cascade every later pairing off by one."""
    pairs = sorted(
        ((abs(s - lab.clock_secs), li, si)
         for li, lab in enumerate(labeled)
         for si, s in enumerate(shot_secs)
         if abs(s - lab.clock_secs) <= tol))
    used_lab: set[int] = set()
    used_shot: set[int] = set()
    for _, li, si in pairs:
        if li in used_lab or si in used_shot:
            continue
        used_lab.add(li)
        used_shot.add(si)
        labeled[li].matched_secs = shot_secs[si]
    unmatched = [s for si, s in enumerate(shot_secs) if si not in used_shot]
    return labeled, unmatched


def main() -> int:
    ap = argparse.ArgumentParser(description="align ground truth to parsed shots")
    ap.add_argument("parsed", type=Path, help="parsed round JSON from recparser")
    ap.add_argument("--round", dest="round_key", required=True)
    ap.add_argument("--gt", type=Path, default=DEFAULT_GT)
    ap.add_argument("--tol", type=float, default=3.0)
    args = ap.parse_args()

    d = json.loads(args.parsed.read_text(encoding="utf-8"))
    shot_secs = sorted((s["timeSecs"] for s in d["shots"]), reverse=True)
    labeled = labeled_shots(load_ground_truth(args.gt), args.round_key)
    matched, unmatched = align_shots(labeled, shot_secs, args.tol)
    for lab in matched:
        got = ("%9.3f (dt %+.2fs)" % (lab.matched_secs, lab.matched_secs - lab.clock_secs)
               if lab.matched_secs is not None else "MISSING")
        label = lab.aim + ("" if lab.target is None else " target%d" % lab.target)
        print("  GT %6d  %-22s -> %s" % (lab.clock_secs, label, got))
    print("file shots matching no ground-truth shot: %d" % len(unmatched))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
