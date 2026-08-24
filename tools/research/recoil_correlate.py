# tools/research/recoil_correlate.py
"""The falsification gate for a candidate per-shot field. A candidate survives
only if its vertical component separates up-clamp from down-clamp, in the right
order, by more than the spread seen within the level shots.

The rule lives here, tested, so it cannot be softened after results arrive."""
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.recoil_gt import LabeledShot  # noqa: E402


@dataclass
class AxisReport:
    up_mean: float
    down_mean: float
    level_mean: float
    level_spread: float
    separation: float
    ordered: bool
    passes: bool
    n_up: int
    n_down: int
    n_level: int


def _mean(vals: list[float]) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def vertical_report(samples: list[tuple[LabeledShot, float]],
                    min_separation: float = 0.5) -> AxisReport:
    up = [v for lab, v in samples if lab.aim == "up-clamp"]
    down = [v for lab, v in samples if lab.aim == "down-clamp"]
    level = [v for lab, v in samples if lab.aim == "level"]
    up_m, down_m, lvl_m = _mean(up), _mean(down), _mean(level)
    spread = (max(level) - min(level)) if len(level) > 1 else 0.0
    sep = abs(up_m - down_m)
    ordered = bool(up and down) and up_m > down_m
    passes = (ordered and sep >= min_separation and sep > spread
              and len(level) >= 2)
    return AxisReport(up_m, down_m, lvl_m, spread, sep, ordered, passes,
                      len(up), len(down), len(level))


def yaw_agreement(samples: list[tuple[LabeledShot, float]],
                  yaw_at: dict[int, float], tol_deg: float = 20.0) -> float:
    """Fraction of level shots whose candidate heading matches decoded yaw.
    Level shots only: the clamp shots have no meaningful heading to compare."""
    level = [(lab, v) for lab, v in samples if lab.aim == "level"]
    if not level:
        return 0.0
    ok = 0
    for lab, v in level:
        ref = yaw_at.get(lab.clock_secs)
        if ref is None:
            continue
        d = abs((v - ref + 180.0) % 360.0 - 180.0)
        if d <= tol_deg:
            ok += 1
    return ok / len(level)
