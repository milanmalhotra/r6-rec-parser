# Phase 3 — Border Blueprint Calibration Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Import the existing (throwaway, uncommitted) Border blueprint calibration — currently sitting only in a different project's temp scratchpad directory — into this repo as a small, tested, reusable module that converts blueprint-pixel coordinates to/from in-game world coordinates, so future phase-3 position research has durable, committed ground truth to validate against.

**Architecture:** A new `tools/research/ground_truth/` package holding the committed calibration inputs (coordinate data extracted from a real match, the map blueprint image) and a `border_calibration.py` module that ports the existing grid-search solver into a tested `solve()` function, persists its result as a committed `calibration.json`, and exposes `load_calibration()` / `world_to_pixel()` / `pixel_to_world()` for later research code to import.

**Tech Stack:** Python 3.14 (project standard), `numpy` + `Pillow` — new, added as an optional `research` dependency group, never imported by the shipped `recparser` package.

## Global Constraints

- Run all Python via `venv\Scripts\python` (and `venv\Scripts\pip`) — bare `python` on this machine is a broken 3.8.
- `recparser` itself stays zero-runtime-dependency. `numpy`/`Pillow` are added only under a `[project.optional-dependencies]` group named `research`, and only ever imported from files under `tools/research/` — never from `recparser/`.
- No `.rec` files or decompressed streams are touched by this work — only a derived coordinate JSON (already extracted from an API response, not a raw replay) and a publicly-available map blueprint image are committed. Player usernames in the coordinate data are fine to keep as-is (explicitly confirmed with the user — this data is already public).
- Every task ends with passing tests (`venv\Scripts\python -m pytest`) before its commit.
- This work happens on the already-created branch `phase-3-positions-research` (never commit to `master` directly).
- **Execution note for whoever runs this plan:** this project's standing preference is `model: fable` for every subagent-driven-development implementer and task-reviewer (confirmed 2026-07-17, an explicit exception to the normal sonnet-floor rule) — use it throughout this plan's execution, per project memory `fable-model-for-subagent-execution`.
- Source data for this import lives outside this repo, on the local machine only, at:
  `C:\Users\mnm04\AppData\Local\Temp\claude\C--Users-mnm04-Desktop-Siege-Coach\9dfb3c48-101a-49af-8959-75a5601934a2\scratchpad\` — referred to below as `$SCRATCH`. This is a different Claude Code session's temp directory; it is not guaranteed to exist for long, which is the whole reason for this import.

---

### Task 1: Add the `research` optional-dependency group

**Files:**
- Modify: `pyproject.toml`

**Interfaces:**
- Produces: an installed, importable `numpy` and `PIL` (Pillow) in `venv`, available to any file under `tools/research/`.

- [ ] **Step 1: Modify `pyproject.toml` to add the dependency group**

Add this section (after `[tool.setuptools]`, before `[tool.pytest.ini_options]`):

```toml
[project.optional-dependencies]
research = ["numpy>=2.0", "Pillow>=11.0"]
```

The full file should read:

```toml
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "r6-rec-parser"
version = "0.1.0"
description = "Reverse-engineered parser for Rainbow Six Siege .rec match replays"
requires-python = ">=3.14"

[tool.setuptools]
packages = ["recparser"]

[project.optional-dependencies]
research = ["numpy>=2.0", "Pillow>=11.0"]

[tool.pytest.ini_options]
testpaths = ["tests"]
```

- [ ] **Step 2: Install the group into the project venv**

Run: `venv\Scripts\pip install -e ".[research]"`
Expected: installs successfully, reports `numpy` and `pillow` among the installed/verified packages.

- [ ] **Step 3: Verify both packages import**

Run: `venv\Scripts\python -c "import numpy, PIL; print('numpy', numpy.__version__, 'Pillow', PIL.__version__)"`
Expected: prints version strings, no `ModuleNotFoundError`.

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml
git commit -m "build: add optional research dependency group (numpy, Pillow)"
```

---

### Task 2: Import the Border ground-truth coordinate data and blueprint image

**Files:**
- Create: `tools/research/ground_truth/__init__.py`
- Create: `tools/research/ground_truth/border/points.json`
- Create: `tools/research/ground_truth/border/r6-maps-border-blueprint-1.jpg`
- Test: `tests/test_border_calibration.py`

**Interfaces:**
- Consumes: nothing from other tasks.
- Produces: `points.json` — a JSON object with keys `map` (str), `kills` (list of dicts with `round`, `shooter`, `victim`, `sx`, `sy`, `sz`, `vx`, `vy`, `vz`, `headshot`, `dist`), `deaths` (list of dicts with `round`, `user`, `x`, `y`, `z`), `reinforcements` (list of dicts with `round`, `user`, `order`, `t`, `x`, `y`, `z`). And `r6-maps-border-blueprint-1.jpg`, a JPEG image openable by `PIL.Image.open`. Later tasks read both by fixed relative path.

- [ ] **Step 1: Write the failing test**

Create `tests/test_border_calibration.py`:

```python
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # noqa: E402

BORDER_DIR = (
    Path(__file__).resolve().parents[1]
    / "tools" / "research" / "ground_truth" / "border"
)


def test_border_points_data_has_expected_shape():
    with open(BORDER_DIR / "points.json", encoding="utf-8") as f:
        data = json.load(f)
    assert data["map"] == "Border (Y10)"
    assert len(data["kills"]) == 5
    assert len(data["deaths"]) == 19
    assert len(data["reinforcements"]) == 71
    # spot check one full record shape on each list
    assert set(data["deaths"][0]) == {"round", "user", "x", "y", "z"}
    assert set(data["reinforcements"][0]) == {"round", "user", "order", "t", "x", "y", "z"}


def test_border_blueprint_image_present():
    from PIL import Image

    im = Image.open(BORDER_DIR / "r6-maps-border-blueprint-1.jpg")
    assert im.size[0] > 0 and im.size[1] > 0
```

- [ ] **Step 2: Run it to verify it fails**

Run: `venv\Scripts\python -m pytest tests\test_border_calibration.py -v`
Expected: FAIL — `FileNotFoundError` (neither `points.json` nor the blueprint image exist yet).

- [ ] **Step 3: Create the package directory and marker file**

```bash
mkdir -p tools/research/ground_truth/border
touch tools/research/ground_truth/__init__.py
```

- [ ] **Step 4: Convert the source `points.js` into `points.json`**

Run (adjust nothing — this path is the source data location noted in Global Constraints above):

```bash
venv/Scripts/python -c "
import json
src = r'C:\Users\mnm04\AppData\Local\Temp\claude\C--Users-mnm04-Desktop-Siege-Coach\9dfb3c48-101a-49af-8959-75a5601934a2\scratchpad\points.js'
with open(src, encoding='utf-8') as f:
    text = f.read().replace('const DATA = ', '').rstrip(';\n')
data = json.loads(text)
with open('tools/research/ground_truth/border/points.json', 'w', encoding='utf-8') as out:
    json.dump(data, out, indent=2)
print('wrote', len(data['reinforcements']), 'reinforcements,', len(data['deaths']), 'deaths,', len(data['kills']), 'kills')
"
```

Expected output: `wrote 71 reinforcements, 19 deaths, 5 kills`

- [ ] **Step 5: Copy the blueprint image**

```bash
cp "C:\Users\mnm04\AppData\Local\Temp\claude\C--Users-mnm04-Desktop-Siege-Coach\9dfb3c48-101a-49af-8959-75a5601934a2\scratchpad\border\r6-maps-border-blueprint-1.jpg" tools/research/ground_truth/border/r6-maps-border-blueprint-1.jpg
```

- [ ] **Step 6: Run the test again to verify it passes**

Run: `venv\Scripts\python -m pytest tests\test_border_calibration.py -v`
Expected: PASS (2 passed)

- [ ] **Step 7: Commit**

```bash
git add tools/research/ground_truth/__init__.py tools/research/ground_truth/border/points.json tools/research/ground_truth/border/r6-maps-border-blueprint-1.jpg tests/test_border_calibration.py
git commit -m "test: import Border ground-truth coordinate data and blueprint image"
```

---

### Task 3: Port the calibration grid-search solver

**Files:**
- Create: `tools/research/ground_truth/border_calibration.py`
- Modify: `tests/test_border_calibration.py`

**Interfaces:**
- Consumes: `tools/research/ground_truth/border/points.json`, `tools/research/ground_truth/border/r6-maps-border-blueprint-1.jpg` (Task 2).
- Produces:
  - `CalibrationResult` — a frozen dataclass with fields `rotation_deg: int`, `mirror: bool`, `scale: float`, `offset_x: float`, `offset_y: float`, `wall_score: float`, `inside_score: float`.
  - `solve(points_path=DEFAULT_POINTS, blueprint_path=DEFAULT_BLUEPRINT) -> CalibrationResult` — deterministic (no randomness), same inputs always produce the same result.
  - `DEFAULT_POINTS`, `DEFAULT_BLUEPRINT`, `DEFAULT_CALIBRATION` — `pathlib.Path` constants pointing at the files under `border/`.
  - Later tasks import `CalibrationResult`, `solve`, and the `DEFAULT_*` paths from this module.

**Important note carried over from inspecting the original throwaway script:** the source script (`solve_border.py`) also computes an oriented version of the `deaths` array (`qd`/`sd`) but never actually uses it anywhere in the scoring loop — only `reinforcements` drive the fit. That's dead code in the original. This port intentionally drops the unused death-orientation computation; it does not change the result (verified: reproduces the exact same score below), it just doesn't carry over unused code.

**Known limitation to document, not hide:** this fit is not highly confident. The winning orientation's wall-alignment score is only ~0.60 (combined score ~0.68), beating the runner-up orientation by a thin margin. Task 4 records this in the committed `calibration.json` as an explicit `confidence: "low"` field with a note — do not present this as a validated ~1m-accurate transform without further refinement.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_border_calibration.py`:

```python
from tools.research.ground_truth.border_calibration import CalibrationResult, solve  # noqa: E402


def test_solve_reproduces_known_border_calibration():
    result = solve()
    assert isinstance(result, CalibrationResult)
    assert result.rotation_deg == 90
    assert result.mirror is False
    assert abs(result.scale - 10.0) < 1e-9
    assert abs(result.offset_x - (-50.695026397705078)) < 0.01
    assert abs(result.offset_y - (-447.98414993286133)) < 0.01
    assert abs(result.wall_score - 0.6041666666666666) < 0.001
    assert abs(result.inside_score - 0.9166666666666666) < 0.001
```

- [ ] **Step 2: Run it to verify it fails**

Run: `venv\Scripts\python -m pytest tests\test_border_calibration.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'tools.research.ground_truth.border_calibration'`

- [ ] **Step 3: Implement `border_calibration.py`**

Create `tools/research/ground_truth/border_calibration.py`:

```python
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
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `venv\Scripts\python -m pytest tests\test_border_calibration.py -v`
Expected: PASS (3 passed). Note: `test_solve_reproduces_known_border_calibration` runs the real grid search (~2M scored candidates) and may take several seconds — this is expected, not a hang.

- [ ] **Step 5: Commit**

```bash
git add tools/research/ground_truth/border_calibration.py tests/test_border_calibration.py
git commit -m "feat: port Border blueprint calibration grid-search solver"
```

---

### Task 4: Persist the solved calibration and expose the pixel/world conversion API

**Files:**
- Modify: `tools/research/ground_truth/border_calibration.py`
- Create: `tools/research/ground_truth/border/calibration.json`
- Modify: `tests/test_border_calibration.py`

**Interfaces:**
- Consumes: `CalibrationResult`, `solve()`, `DEFAULT_CALIBRATION` (Task 3).
- Produces:
  - `load_calibration(path=DEFAULT_CALIBRATION) -> CalibrationResult`
  - `world_to_pixel(x: float, y: float, calib: CalibrationResult) -> tuple[float, float]`
  - `pixel_to_world(px: float, py: float, calib: CalibrationResult) -> tuple[float, float]`
  - Committed `border/calibration.json`, the artifact future phase-3 research code loads via `load_calibration()` — includes an explicit `confidence`/`confidence_note` field pair documenting the ~0.68 fit score and thin margin over the runner-up orientation.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_border_calibration.py`:

```python
from tools.research.ground_truth.border_calibration import (  # noqa: E402
    load_calibration,
    pixel_to_world,
    world_to_pixel,
)


def test_load_calibration_matches_solve_output():
    from tools.research.ground_truth.border_calibration import solve

    solved = solve()
    loaded = load_calibration()
    assert loaded.rotation_deg == solved.rotation_deg
    assert loaded.mirror == solved.mirror
    assert abs(loaded.scale - solved.scale) < 1e-9
    assert abs(loaded.offset_x - solved.offset_x) < 0.01
    assert abs(loaded.offset_y - solved.offset_y) < 0.01


def test_calibration_json_documents_fit_confidence():
    import json

    from tools.research.ground_truth.border_calibration import DEFAULT_CALIBRATION

    with open(DEFAULT_CALIBRATION, encoding="utf-8") as f:
        raw = json.load(f)
    assert raw["confidence"] == "low"
    assert len(raw["confidence_note"]) > 0


def test_pixel_world_round_trip():
    calib = load_calibration()
    for x, y in [(98.24, -81.53), (103.24, -73.51), (86.95, -83.81)]:
        px, py = world_to_pixel(x, y, calib)
        rx, ry = pixel_to_world(px, py, calib)
        assert abs(rx - x) < 1e-6
        assert abs(ry - y) < 1e-6
```

- [ ] **Step 2: Run it to verify it fails**

Run: `venv\Scripts\python -m pytest tests\test_border_calibration.py -v`
Expected: FAIL — `ImportError` (`load_calibration`/`pixel_to_world`/`world_to_pixel` don't exist yet) and `FileNotFoundError` (`calibration.json` doesn't exist yet).

- [ ] **Step 3: Add the conversion functions to `border_calibration.py`**

Append to `tools/research/ground_truth/border_calibration.py`:

```python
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
```

- [ ] **Step 4: Generate and commit `calibration.json`**

Run this once to produce the artifact (a throwaway invocation, not new product code):

```bash
venv/Scripts/python -c "
import json
from tools.research.ground_truth.border_calibration import DEFAULT_CALIBRATION, solve

r = solve()
payload = {
    'map': 'Border (Y10)',
    'floor': '1F',
    'rotation_deg': r.rotation_deg,
    'mirror': r.mirror,
    'scale': r.scale,
    'offset_x': r.offset_x,
    'offset_y': r.offset_y,
    'wall_score': r.wall_score,
    'inside_score': r.inside_score,
    'confidence': 'low',
    'confidence_note': (
        'Coarse grid search (3px position step, 0.25 px/m scale step) over '
        '48 reinforcement points from a single match. The winning '
        'wall-alignment score (~0.60, combined score ~0.68) beat the '
        'runner-up orientation by a thin margin (~0.68 vs ~0.66) - treat '
        'this as a starting point, not a validated ~1m-accurate transform. '
        'Refine (finer search step, more matches/points, or a continuous '
        'optimizer) before relying on it for phase-3 accuracy claims.'
    ),
    'source_points': 'border/points.json',
    'source_blueprint': 'border/r6-maps-border-blueprint-1.jpg',
    'solved_by': 'tools/research/ground_truth/border_calibration.py:solve()',
}
with open(DEFAULT_CALIBRATION, 'w', encoding='utf-8') as f:
    json.dump(payload, f, indent=2)
print('wrote', DEFAULT_CALIBRATION)
"
```

Expected output: `wrote ...\tools\research\ground_truth\border\calibration.json`

- [ ] **Step 5: Run the tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests\test_border_calibration.py -v`
Expected: PASS (6 passed)

- [ ] **Step 6: Run the full test suite to confirm no regressions**

Run: `venv\Scripts\python -m pytest`
Expected: all existing tests still pass, plus the 6 new ones in `test_border_calibration.py`.

- [ ] **Step 7: Commit**

```bash
git add tools/research/ground_truth/border_calibration.py tools/research/ground_truth/border/calibration.json tests/test_border_calibration.py
git commit -m "feat: expose Border pixel/world calibration API, commit solved fit"
```
