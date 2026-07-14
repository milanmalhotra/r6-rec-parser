"""Rank candidate signatures by how their per-round firing counts correlate
with per-round ground-truth quantities across all 69 GT rounds (spec:
anchor-and-correlate lever 1). Candidates come from mine_signatures.py.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\correlate_counts.py --sigs candidates.txt [--min-r 0.8]
"""
import argparse
import json
import sys
from pathlib import Path
from statistics import correlation

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from tools.research.dump_records import load_stream  # noqa: E402

REF_DIR = REPO / "eval" / "reference-r6data"


def gt_quantities(ref_round: dict) -> dict[str, int]:
    return {
        "hits": len(ref_round.get("hits") or []),
        "shots": len(ref_round.get("shots") or []),
        "kills": sum(1 for s in (ref_round.get("shotDamages") or []) if s.get("isKill")),
        "equipmentSwitches": len(ref_round.get("equipmentSwitches") or []),
        "loadouts": len(ref_round.get("loadouts") or []),
    }


def rank_correlations(sig_counts: dict[str, list[float]],
                      gt_counts: dict[str, list[float]],
                      min_r: float = 0.8) -> list[tuple[str, str, float]]:
    out = []
    for sig, xs in sig_counts.items():
        if len(set(xs)) < 2:
            continue
        for name, ys in gt_counts.items():
            if len(xs) != len(ys) or len(set(ys)) < 2:
                continue
            r = correlation(xs, ys)
            if r >= min_r:
                out.append((sig, name, r))
    return sorted(out, key=lambda t: -t[2])


def _round_files_for(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.rec"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sigs", required=True, type=Path,
                    help="file with one candidate signature hex per line")
    ap.add_argument("--min-r", type=float, default=0.8)
    args = ap.parse_args()

    sigs = [line.strip() for line in args.sigs.read_text().splitlines() if line.strip()]
    manifest = json.loads((REF_DIR / "manifest.json").read_text())
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]

    sig_counts: dict[str, list[float]] = {s: [] for s in sigs}
    gt_counts: dict[str, list[float]] = {}
    for uuid, folder_name in sorted(manifest["matches"].items()):
        folder = next(Path(r) / folder_name for r in roots
                      if (Path(r) / folder_name).is_dir())
        ref_files = sorted((REF_DIR / uuid).glob("round-*.json"))
        rec_files = _round_files_for(folder)
        for ref_file, rec_file in zip(ref_files, rec_files):
            stream = load_stream(rec_file)
            for s in sigs:
                sig_counts[s].append(float(stream.count(bytes.fromhex(s))))
            for name, v in gt_quantities(json.loads(ref_file.read_text())).items():
                gt_counts.setdefault(name, []).append(float(v))

    for sig, name, r in rank_correlations(sig_counts, gt_counts, args.min_r):
        print(f"{sig}  ~  {name}   r={r:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
