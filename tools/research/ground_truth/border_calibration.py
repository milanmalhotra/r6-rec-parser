"""Border map calibration: fits a blueprint-pixel <-> world-meters transform
by aligning reinforcement positions from a real match against wall pixels on
the map blueprint. Ported from a throwaway Siege Coach research script
(2026-07-12) that originally measured r6data's 4-12m position error
(Siege Coach issue #55) - reused here as phase-3 ground truth.
"""
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
DEFAULT_POINTS = HERE / "border" / "points.json"
DEFAULT_BLUEPRINT = HERE / "border" / "r6-maps-border-blueprint-1.jpg"
DEFAULT_CALIBRATION = HERE / "border" / "calibration.json"


@dataclass(frozen=True)
class CalibrationResult:
    rotation_deg: int
    mirror: bool
    scale: float
    offset_x: float
    offset_y: float
    wall_score: float
    inside_score: float


def _orient(points, rotation_deg, mirror):
    q = points.copy()
    if mirror:
        q[:, 0] = -q[:, 0]
    for _ in range((rotation_deg // 90) % 4):
        q = np.stack([-q[:, 1], q[:, 0]], axis=1)
    return q


def _wall_masks(blueprint_path):
    im = np.asarray(Image.open(blueprint_path).convert("L")).astype(np.uint8)
    h, w = im.shape
    wall = im > 195
    walld = wall.copy()
    for shift in (1, 2, 3):
        walld[shift:, :] |= wall[:-shift, :]
        walld[:-shift, :] |= wall[shift:, :]
        walld[:, shift:] |= wall[:, :-shift]
        walld[:, :-shift] |= wall[:, shift:]
    above = np.maximum.accumulate(wall, axis=0)
    below = np.maximum.accumulate(wall[::-1, :], axis=0)[::-1, :]
    left = np.maximum.accumulate(wall, axis=1)
    right = np.maximum.accumulate(wall[:, ::-1], axis=1)[:, ::-1]
    inside = above & below & left & right
    return walld, inside, (h, w)


def _sample(mask, xs, ys, h, w):
    xs = np.clip(xs.astype(int), 0, w - 1)
    ys = np.clip(ys.astype(int), 0, h - 1)
    return mask[ys, xs].mean()


def solve(points_path=DEFAULT_POINTS, blueprint_path=DEFAULT_BLUEPRINT):
    """Grid-search rotation x mirror x scale x offset, scoring reinforcement
    points (1F only, z < 1.5) against wall-pixel alignment on the blueprint.
    Deterministic: same inputs always produce the same CalibrationResult.
    """
    with open(points_path, encoding="utf-8") as f:
        data = json.load(f)
    reinf = np.array([(p["x"], p["y"]) for p in data["reinforcements"] if p["z"] < 1.5])

    walld, inside, (h, w) = _wall_masks(blueprint_path)

    best_score = -1.0
    best = None
    for rotation_deg in (0, 90, 180, 270):
        for mirror in (False, True):
            qr = _orient(reinf, rotation_deg, mirror)
            for s in np.arange(9.0, 18.01, 0.25):
                sr = qr * s
                cx0 = 810 - (sr[:, 0].min() + sr[:, 0].max()) / 2
                cy0 = 410 - (sr[:, 1].min() + sr[:, 1].max()) / 2
                for dx in range(-120, 121, 3):
                    for dy in range(-120, 121, 3):
                        xs = sr[:, 0] + cx0 + dx
                        ys = sr[:, 1] + cy0 + dy
                        ws = _sample(walld, xs, ys, h, w)
                        rs = _sample(inside, xs, ys, h, w)
                        score = 0.75 * ws + 0.25 * rs
                        if score > best_score:
                            best_score = score
                            best = CalibrationResult(
                                rotation_deg=rotation_deg,
                                mirror=mirror,
                                scale=float(s),
                                offset_x=float(cx0 + dx),
                                offset_y=float(cy0 + dy),
                                wall_score=float(ws),
                                inside_score=float(rs),
                            )
    return best


def load_calibration(path=DEFAULT_CALIBRATION):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return CalibrationResult(
        rotation_deg=d["rotation_deg"],
        mirror=d["mirror"],
        scale=d["scale"],
        offset_x=d["offset_x"],
        offset_y=d["offset_y"],
        wall_score=d["wall_score"],
        inside_score=d["inside_score"],
    )


def world_to_pixel(x, y, calib):
    qx, qy = (-x, y) if calib.mirror else (x, y)
    for _ in range((calib.rotation_deg // 90) % 4):
        qx, qy = -qy, qx
    return qx * calib.scale + calib.offset_x, qy * calib.scale + calib.offset_y


def pixel_to_world(px, py, calib):
    qx = (px - calib.offset_x) / calib.scale
    qy = (py - calib.offset_y) / calib.scale
    for _ in range((calib.rotation_deg // 90) % 4):
        qx, qy = qy, -qx
    if calib.mirror:
        qx = -qx
    return qx, qy
