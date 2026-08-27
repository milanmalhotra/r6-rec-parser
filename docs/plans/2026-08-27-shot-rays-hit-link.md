# Shot Rays Part 2: Hit Link and Target Block Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every `shotRays` entry `hitIndex`, `hitLink` and `target`, linking each bullet to the `hits[]` entry it caused by geometry alone, and ship it as `PARSER_VERSION` 0.4.0 with both gates green.

**Architecture:** Two new passes at the end of `read_rays` in `recparser/rays.py`: `link_hits` matches each hit to the unclaimed ray inside 0.5 s whose direction points closest to the victim's 1.8 m body segment (interpolated from the position trace), and `find_targets` runs the same geometry for every ray against every living traced player except the shooter's own pawn. No names are used. The serializer, the invariants eval (Tier 1 checks and two Tier 2 floors) and the docs follow.

**Tech Stack:** Python 3.14 stdlib only, pytest (dev). Run everything via `venv\Scripts\python`.

**Spec:** `docs/specs/2026-08-27-shot-rays-hit-link-design.md` (issue #40, sub-issue of #39).

## Global Constraints

- Zero runtime dependencies. Do not add packages.
- Never commit `.rec` files or decompressed streams. Integration tests `skipif` when the real match folders are absent.
- Constants named exactly as the spec: `HIT_LINK_WINDOW_S = 0.5`, `BODY_HEIGHT_M = 1.8`, `HIT_LINK_ANGLE_DEG = 10.0`, `TIME_ONLY_WINDOW_S = 0.150`, `TARGET_ANGLE_DEG = 20.0`. The self-exclusion radius reuses the existing `MATCH_RADIUS_M`.
- Output fields named exactly: `hitIndex` (int or null), `hitLink` (`"geometric"`, `"time-only"`, or null), `target` (`{"player", "missDeg", "distanceM"}` or null). `missDeg` 1 decimal, `distanceM` 2 decimals. Nothing existing is renamed.
- `PARSER_VERSION` becomes `"0.4.0"`.
- Never lower a Tier 2 floor and never raise a `knownViolations` count. Never run `eval/generate_dissect_triage.py --force`.
- Comments: short, about the code, no issue numbers, no history. American English, no dashes as sentence punctuation, no emoji.
- Commit on this feature branch (`feature/shot-rays-hit-link`) after each task; no Claude attribution trailers in commit messages.
- Test command: `venv\Scripts\python -m pytest tests -q` (bash: `venv/Scripts/python -m pytest tests -q`).

---

### Task 1: Trace interpolation and the body-segment angle

**Files:**
- Modify: `recparser/rays.py` (add constants after `MATCH_RADIUS_M`, and two functions after `_position_at`)
- Test: `tests/test_rays.py` (append after `test_dead_player_is_not_a_candidate_after_death`)

**Interfaces:**
- Consumes: `PlayerPositions.trace` is `[(t, x, y, z)]` in countdown seconds, descending `t` (chronological order).
- Produces:
  - `interp_position(trace: list, t_s: float) -> tuple[float, float, float] | None`: linear interpolation between the two keyframes bracketing `t_s`; clamped to the first keyframe before the trace starts and to the last after it ends; `None` for an empty trace. Ignores death.
  - `body_angle(origin, direction, root) -> tuple[float, float]`: `(angle_deg, distance_m)` from the ray direction to the nearest point of the vertical segment from `root` to `root + (0, 0, BODY_HEIGHT_M)`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_rays.py`:

```python
from recparser.rays import BODY_HEIGHT_M, body_angle, interp_position


def test_interp_position_interpolates_between_bracketing_keyframes():
    trace = [(100.0, 0.0, 0.0, 0.0), (90.0, 10.0, 0.0, 0.0)]
    assert interp_position(trace, 95.0) == pytest.approx((5.0, 0.0, 0.0))


def test_interp_position_clamps_to_the_trace_ends():
    trace = [(100.0, 0.0, 0.0, 0.0), (90.0, 10.0, 0.0, 0.0)]
    assert interp_position(trace, 120.0) == pytest.approx((0.0, 0.0, 0.0))
    assert interp_position(trace, 80.0) == pytest.approx((10.0, 0.0, 0.0))


def test_interp_position_empty_trace_is_none():
    assert interp_position([], 95.0) is None


def test_body_angle_is_zero_anywhere_along_the_segment():
    origin = (0.0, 0.0, 1.2)
    root = (0.0, 10.0, 0.0)
    # aim at the feet, the chest, and the top of the head
    for z in (0.0, 1.2, BODY_HEIGHT_M):
        d = (0.0, 10.0, z - 1.2)
        n = math.sqrt(sum(v * v for v in d))
        angle, dist = body_angle(origin, tuple(v / n for v in d), root)
        assert angle == pytest.approx(0.0, abs=0.5)
        assert dist == pytest.approx(n, abs=0.1)


def test_body_angle_above_the_head_is_measured_to_the_head():
    origin = (0.0, 0.0, 1.2)
    root = (0.0, 10.0, 0.0)
    d = (0.0, 10.0, 4.0 - 1.2)
    n = math.sqrt(sum(v * v for v in d))
    angle, _ = body_angle(origin, tuple(v / n for v in d), root)
    expected = math.degrees(math.atan2(4.0 - 1.2, 10.0) - math.atan2(BODY_HEIGHT_M - 1.2, 10.0))
    assert angle == pytest.approx(expected, abs=0.5)


def test_body_angle_downward_shot_at_the_legs_is_inside_the_link_window():
    # the 1v1 round-1 case: 3.3 m away, pitch -12.6 degrees, aim below the hips
    origin = (0.0, 0.0, 1.23)
    root = (0.0, 3.3, 0.0)
    pitch = math.radians(-12.6)
    d = (0.0, math.cos(pitch), math.sin(pitch))
    angle, _ = body_angle(origin, d, root)
    assert angle < 10.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_rays.py -q -k "interp_position or body_angle"`
Expected: FAIL with `ImportError: cannot import name 'body_angle'`.

- [ ] **Step 3: Implement**

In `recparser/rays.py`, after the `MATCH_RADIUS_M` line, add:

```python
HIT_LINK_WINDOW_S = 0.5
BODY_HEIGHT_M = 1.8
HIT_LINK_ANGLE_DEG = 10.0
TIME_ONLY_WINDOW_S = 0.150
TARGET_ANGLE_DEG = 20.0
_BODY_STEPS = 18        # 0.1 m sampling of the body segment
```

After `_position_at`, add:

```python
def interp_position(trace: list, t_s: float) -> tuple | None:
    """Linear interpolation on a countdown trace (descending t), clamped to
    its ends. A trace is silent while a player stands still, so the clamp
    is the player's real position, not a guess."""
    if not trace:
        return None
    neg = [-e[0] for e in trace]
    i = bisect_right(neg, -t_s)
    if i == 0:
        return trace[0][1:4]
    if i >= len(trace):
        return trace[-1][1:4]
    a, b = trace[i - 1], trace[i]
    span = a[0] - b[0]
    f = (a[0] - t_s) / span if span else 0.0
    return tuple(a[k] + f * (b[k] - a[k]) for k in (1, 2, 3))


def body_angle(origin, direction, root) -> tuple[float, float]:
    """Angle from the aim direction to the nearest point of the player's
    vertical body segment (feet at root), and the distance to that point."""
    best = (360.0, 0.0)
    for k in range(_BODY_STEPS + 1):
        p = (root[0], root[1], root[2] + BODY_HEIGHT_M * k / _BODY_STEPS)
        v = (p[0] - origin[0], p[1] - origin[1], p[2] - origin[2])
        n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
        if n == 0.0:
            return 0.0, 0.0
        cos = (v[0] * direction[0] + v[1] * direction[1] + v[2] * direction[2]) / n
        ang = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
        if ang < best[0]:
            best = (ang, n)
    return best
```

Confirm `math` and `bisect_right` are already imported at the top of `rays.py` (they are used by `yaw_pitch` and `_position_at`); add them if not.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python -m pytest tests/test_rays.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add recparser/rays.py tests/test_rays.py
git commit -m "rays: trace interpolation and the body-segment aim angle"
```

---

### Task 2: `link_hits`

**Files:**
- Modify: `recparser/rays.py` (`ShotRay` dataclass, `RayCensus`, new `link_hits` after `link_shots`)
- Test: `tests/test_rays.py`

**Interfaces:**
- Consumes: `interp_position`, `body_angle` from Task 1; `recparser.hits.Hit` (fields used: `victim: str`, `time_in_seconds: float`); `PlayerPositions` (`username`, `trace`).
- Produces:
  - `ShotRay` gains `hit_index: int | None = None`, `hit_link: str | None = None`, `target: dict | None = None` (defaults so every existing constructor call keeps working).
  - `RayCensus` gains `hits_total`, `hits_linked_geometric`, `hits_linked_time_only`, `hits_ambiguous`, `hits_no_ray`, `hits_unlinked_traced`, `links_on_unattributed_rays`, `rays_with_target` (all `int = 0`), serialized under `hitLink` and `raysWithTarget` in `to_dict`.
  - `link_hits(rays: list[ShotRay], hits, positions, census: RayCensus) -> None`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_rays.py`:

```python
from recparser.hits import Hit
from recparser.rays import link_hits


def _hit(t, victim):
    return Hit(victim=victim, time="", time_in_seconds=t, hp_before=None, hp_after=50.0,
               max_hp=100.0, damage=None, headshot=False, is_kill=False, shooter=None,
               shooter_unknown_reason=None, derived=False, is_dbno=False)


def _aimed(t, origin, at, shooter="A"):
    """A ray at t from origin whose direction points at the world point `at`."""
    d = (at[0] - origin[0], at[1] - origin[1], at[2] - origin[2])
    n = math.sqrt(sum(v * v for v in d))
    r = _ray(t, shooter)
    r.origin = origin
    r.direction = tuple(v / n for v in d)
    return r


def test_link_hits_picks_the_ray_pointing_at_the_victim_not_the_nearest_in_time():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    on = _aimed(99.8, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))        # points at V's chest
    off = _aimed(99.95, (0.0, 0.0, 1.2), (10.0, 0.0, 1.0))      # 90 degrees away
    rays = [off, on]
    census = RayCensus()
    link_hits(rays, [_hit(99.9, "V")], [victim], census)
    assert (on.hit_index, on.hit_link) == (0, "geometric")
    assert (off.hit_index, off.hit_link) == (None, None)
    assert census.hits_linked_geometric == 1 and census.hits_total == 1


def test_link_hits_claims_each_hit_and_each_ray_once_nearest_time_wins_ties():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    a = _aimed(99.7, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    b = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    rays = [b, a]
    link_hits(rays, [_hit(99.9, "V"), _hit(99.7, "V")], [victim], RayCensus())
    assert b.hit_index == 0 and a.hit_index == 1


def test_link_hits_outside_the_angle_window_is_unlinked_traced():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (3.0, 10.0, 1.0))         # about 17 degrees off
    census = RayCensus()
    link_hits([r], [_hit(99.9, "V")], [victim], census)
    assert r.hit_index is None
    assert census.hits_unlinked_traced == 1


def test_link_hits_outside_the_time_window_is_no_ray():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(98.0, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    census = RayCensus()
    link_hits([r], [_hit(99.9, "V")], [victim], census)
    assert r.hit_index is None and census.hits_no_ray == 1


def test_link_hits_time_only_for_untraced_victim_with_exactly_one_ray():
    r = _ray(99.9, "A")
    census = RayCensus()
    link_hits([r], [_hit(100.0, "V")], [], census)
    assert (r.hit_index, r.hit_link) == (0, "time-only")
    assert census.hits_linked_time_only == 1


def test_link_hits_untraced_victim_with_two_rays_is_ambiguous():
    rays = [_ray(100.05, "A"), _ray(99.95, "B")]
    census = RayCensus()
    link_hits(rays, [_hit(100.0, "V")], [], census)
    assert [r.hit_index for r in rays] == [None, None]
    assert census.hits_ambiguous == 1


def test_link_hits_links_a_ray_whose_shooter_is_null_and_counts_it():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0), shooter=None)
    census = RayCensus()
    link_hits([r], [_hit(99.9, "V")], [victim], census)
    assert r.hit_index == 0
    assert census.links_on_unattributed_rays == 1


def test_link_hits_fatal_hit_after_the_last_keyframe_uses_the_last_keyframe():
    victim = _pp("V", [(100.0, 0.0, 10.0, 0.0), (99.5, 0.0, 12.0, 0.0)],
                 death={"timeSecs": 99.4, "x": 0.0, "y": 12.0, "z": 0.0})
    r = _aimed(99.3, (0.0, 0.0, 1.2), (0.0, 12.0, 1.0))
    link_hits([r], [_hit(99.3, "V")], [victim], RayCensus())
    assert r.hit_index == 0


def test_ray_census_dict_carries_the_hit_link_counts():
    d = RayCensus().to_dict()
    assert d["hitLink"] == {"hitsTotal": 0, "geometric": 0, "timeOnly": 0, "ambiguous": 0,
                            "noRay": 0, "unlinkedTraced": 0, "onUnattributedRays": 0}
    assert d["raysWithTarget"] == 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_rays.py -q -k "link_hits or census_dict_carries"`
Expected: FAIL with `ImportError: cannot import name 'link_hits'`.

- [ ] **Step 3: Implement**

In `recparser/rays.py`:

Add to `ShotRay` after `shot_index: int | None`:

```python
    hit_index: int | None = None
    hit_link: str | None = None
    target: dict | None = None
```

Add to `RayCensus` after `unattributed: int = 0`:

```python
    hits_total: int = 0
    hits_linked_geometric: int = 0
    hits_linked_time_only: int = 0
    hits_ambiguous: int = 0
    hits_no_ray: int = 0
    hits_unlinked_traced: int = 0
    links_on_unattributed_rays: int = 0
    rays_with_target: int = 0
```

In `RayCensus.to_dict`, add after the `"unattributed"` entry (inside the same dict literal):

```python
                "hitLink": {"hitsTotal": self.hits_total,
                            "geometric": self.hits_linked_geometric,
                            "timeOnly": self.hits_linked_time_only,
                            "ambiguous": self.hits_ambiguous,
                            "noRay": self.hits_no_ray,
                            "unlinkedTraced": self.hits_unlinked_traced,
                            "onUnattributedRays": self.links_on_unattributed_rays},
                "raysWithTarget": self.rays_with_target,
```

After `link_shots`, add:

```python
def link_hits(rays: list[ShotRay], hits, positions, census: RayCensus) -> None:
    """Each hit claims the unclaimed ray inside HIT_LINK_WINDOW_S whose aim
    points closest to the victim's body; no names are consulted, because
    both hits[].shooter and the ray's pawn name are known to be wrong at
    times. An untraced victim gets a time-only link only when one ray is
    in the window; two rays would be a coin flip."""
    traces = {pp.username: pp.trace for pp in positions if pp.trace}
    claimed: set[int] = set()
    for hit_i, h in enumerate(hits):
        census.hits_total += 1
        t = h.time_in_seconds
        trace = traces.get(h.victim)
        if trace is None:
            near = [i for i, r in enumerate(rays)
                    if i not in claimed and abs(r.time_in_seconds - t) <= TIME_ONLY_WINDOW_S]
            if len(near) == 1:
                _claim(rays[near[0]], hit_i, "time-only", claimed, near[0], census)
                census.hits_linked_time_only += 1
            elif near:
                census.hits_ambiguous += 1
            else:
                census.hits_no_ray += 1
            continue
        best = None
        for i, r in enumerate(rays):
            if i in claimed:
                continue
            dt = abs(r.time_in_seconds - t)
            if dt > HIT_LINK_WINDOW_S:
                continue
            root = interp_position(trace, r.time_in_seconds)
            angle, _ = body_angle(r.origin, r.direction, root)
            key = (angle, dt)
            if best is None or key < best[0]:
                best = (key, i)
        if best is None:
            census.hits_no_ray += 1
        elif best[0][0] <= HIT_LINK_ANGLE_DEG:
            _claim(rays[best[1]], hit_i, "geometric", claimed, best[1], census)
            census.hits_linked_geometric += 1
        else:
            census.hits_unlinked_traced += 1


def _claim(ray: ShotRay, hit_i: int, kind: str, claimed: set[int], ray_i: int,
           census: RayCensus) -> None:
    ray.hit_index = hit_i
    ray.hit_link = kind
    claimed.add(ray_i)
    if ray.shooter is None:
        census.links_on_unattributed_rays += 1
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python -m pytest tests/test_rays.py -q`
Expected: all pass. The existing `test_ray_to_dict_has_exactly_the_contract_fields` still passes because the serializer has not changed yet (Task 4 updates both together).

- [ ] **Step 5: Commit**

```bash
git add recparser/rays.py tests/test_rays.py
git commit -m "rays: link each hit to the bullet whose aim points at the victim"
```

---

### Task 3: `find_targets`

**Files:**
- Modify: `recparser/rays.py` (new function after `link_hits`)
- Test: `tests/test_rays.py`

**Interfaces:**
- Consumes: `interp_position`, `body_angle`, `MATCH_RADIUS_M`, `TARGET_ANGLE_DEG`, `PlayerPositions` (`username`, `trace`, `death`).
- Produces: `find_targets(rays: list[ShotRay], positions, census: RayCensus) -> None`, setting `ray.target = {"player": str, "missDeg": float, "distanceM": float}` or `None` and `census.rays_with_target`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_rays.py`:

```python
from recparser.rays import find_targets


def test_find_targets_names_the_player_the_aim_points_closest_to():
    a = _pp("A", [(100.0, 0.0, 10.0, 0.0)])
    b = _pp("B", [(100.0, 4.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.5, 10.0, 1.0))
    census = RayCensus()
    find_targets([r], [a, b], census)
    assert r.target["player"] == "A"
    assert r.target["missDeg"] == pytest.approx(2.9, abs=0.2)
    assert r.target["distanceM"] == pytest.approx(10.0, abs=0.1)
    assert census.rays_with_target == 1


def test_find_targets_excludes_the_shooters_own_trace_by_origin_not_name():
    me = _pp("A", [(100.0, 0.0, 0.0, 0.0)])
    r = _aimed(99.9, (0.3, 0.2, 1.2), (0.0, 0.0, 1.0), shooter="somebody else")
    find_targets([r], [me], RayCensus())
    assert r.target is None


def test_find_targets_is_null_beyond_the_window():
    a = _pp("A", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (5.0, 10.0, 1.0))          # about 27 degrees
    find_targets([r], [a], RayCensus())
    assert r.target is None


def test_find_targets_ignores_a_player_after_their_death():
    a = _pp("A", [(100.0, 0.0, 10.0, 0.0)],
            death={"timeSecs": 99.95, "x": 0.0, "y": 10.0, "z": 0.0})
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.0, 10.0, 1.0))
    find_targets([r], [a], RayCensus())
    assert r.target is None


def test_find_targets_rounds_to_the_contract_precision():
    a = _pp("A", [(100.0, 0.0, 10.0, 0.0)])
    r = _aimed(99.9, (0.0, 0.0, 1.2), (0.123, 10.0, 1.0))
    find_targets([r], [a], RayCensus())
    assert r.target["missDeg"] == round(r.target["missDeg"], 1)
    assert r.target["distanceM"] == round(r.target["distanceM"], 2)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_rays.py -q -k find_targets`
Expected: FAIL with `ImportError: cannot import name 'find_targets'`.

- [ ] **Step 3: Implement**

After `_claim` in `recparser/rays.py`:

```python
def find_targets(rays: list[ShotRay], positions, census: RayCensus) -> None:
    """The living player each bullet's aim points closest to, within
    TARGET_ANGLE_DEG. The shooter's own trace is excluded by standing under
    the origin, never by name. Teammates are not filtered out."""
    traced = [pp for pp in positions if pp.trace]
    for r in rays:
        t = r.time_in_seconds
        best = None
        for pp in traced:
            if pp.death is not None and t < pp.death["timeSecs"]:
                continue
            root = interp_position(pp.trace, t)
            if math.hypot(root[0] - r.origin[0], root[1] - r.origin[1]) < MATCH_RADIUS_M:
                continue
            angle, dist = body_angle(r.origin, r.direction, root)
            if angle <= TARGET_ANGLE_DEG and (best is None or angle < best[0]):
                best = (angle, dist, pp.username)
        if best is not None:
            r.target = {"player": best[2], "missDeg": round(best[0], 1),
                        "distanceM": round(best[1], 2)}
            census.rays_with_target += 1
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python -m pytest tests/test_rays.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add recparser/rays.py tests/test_rays.py
git commit -m "rays: the target block, the player each bullet's aim points closest to"
```

---

### Task 4: Wire into `read_rays`, the round, the serializer, and bump the version

**Files:**
- Modify: `recparser/rays.py` (`read_rays` signature and tail)
- Modify: `recparser/round.py:253`
- Modify: `recparser/serialize.py` (`_ray_to_dict`)
- Modify: `recparser/__init__.py` (`PARSER_VERSION`)
- Test: `tests/test_rays.py` (update `test_ray_to_dict_has_exactly_the_contract_fields` and every `read_rays(` call site), and the three version pins: `tests/test_match.py:141`, `tests/test_rays.py:483`, `tests/test_scaffold.py:6` (each asserts `"0.3.1"`; change to `"0.4.0"`)

**Interfaces:**
- Consumes: `link_hits`, `find_targets`.
- Produces: `read_rays(stream, positions, shots, hits, strict, errors)`; `_ray_to_dict` emits `hitIndex`, `hitLink`, `target` after `shotIndex`.

- [ ] **Step 1: Update the failing tests**

In `tests/test_rays.py`, change `test_ray_to_dict_has_exactly_the_contract_fields` to:

```python
def test_ray_to_dict_has_exactly_the_contract_fields():
    r = _ray(100.0, "A")
    r.range_m = 12.34
    r.shot_index = 3
    r.hit_index = 7
    r.hit_link = "geometric"
    r.target = {"player": "V", "missDeg": 1.2, "distanceM": 9.87}
    d = _ray_to_dict(r)
    assert d == {"timeSecs": 100.0, "shooter": "A", "shooterUnknownReason": None,
                 "attribution": "geometric", "origin": [0.0, 0.0, 0.0],
                 "direction": [0.0, 1.0, 0.0], "yawDeg": 0.0, "pitchDeg": 0.0,
                 "rangeM": 12.34, "shotIndex": 3, "hitIndex": 7,
                 "hitLink": "geometric",
                 "target": {"player": "V", "missDeg": 1.2, "distanceM": 9.87}}
```

Find every `read_rays(` call in `tests/` (`grep -n "read_rays(" tests/*.py`) and add a `hits` argument in the new position (an empty list `[]` unless the test builds hits). Then add:

```python
def test_read_rays_end_to_end_links_a_hit_and_a_target():
    """Reuses the synthetic stream from test_read_rays_end_to_end_on_synthetic_stream
    (copy its stream and positions setup here verbatim) and adds a victim trace
    the synthetic ray points at plus a hit at the ray's time."""
```

For the body, copy the stream, bridge and positions construction from `test_read_rays_end_to_end_on_synthetic_stream` exactly. Read that test first: it builds one ray with `_ray_item(origin=..., direction=...)`. Compute the victim root so that the ray's direction points at it: `root = (origin[0] + 10 * direction[0], origin[1] + 10 * direction[1], origin[2] + 10 * direction[2] - 1.0)`. Add `_pp("V", [(t0, *root)])` to the positions list where `t0` is a countdown time at or above the ray's clock time, and pass `hits=[_hit(t_ray, "V")]` where `t_ray` is the ray's expected `timeSecs` in that test. Assert:

```python
    ray = rays[0]
    assert (ray.hit_index, ray.hit_link) == (0, "geometric")
    assert ray.target["player"] == "V"
    assert census.hits_linked_geometric == 1 and census.rays_with_target == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_rays.py -q`
Expected: the dict test fails on the missing keys; the end-to-end test fails with a `TypeError` on the extra argument.

- [ ] **Step 3: Implement**

`recparser/rays.py`, `read_rays`:

```python
def read_rays(stream: bytes, positions, shots, hits, strict: bool,
              errors: list[dict]) -> tuple[list[ShotRay], RayCensus]:
```

and replace the tail:

```python
    rays.sort(key=lambda r: -r.time_in_seconds)
    link_shots(rays, shots)
    link_hits(rays, hits, positions, census)
    find_targets(rays, positions, census)
    return rays, census
```

`recparser/round.py:253`:

```python
        st.rays, rc = read_rays(stream, st.positions, st.combat.shots,
                                st.combat.hits, strict, errors)
```

`recparser/serialize.py`, `_ray_to_dict`:

```python
def _ray_to_dict(r: ShotRay) -> dict:
    return {
        "timeSecs": r.time_in_seconds, "shooter": r.shooter,
        "shooterUnknownReason": r.shooter_unknown_reason,
        "attribution": r.attribution,
        "origin": list(r.origin), "direction": list(r.direction),
        "yawDeg": r.yaw_deg, "pitchDeg": r.pitch_deg,
        "rangeM": r.range_m, "shotIndex": r.shot_index,
        "hitIndex": r.hit_index, "hitLink": r.hit_link,
        "target": None if r.target is None else dict(r.target),
    }
```

`recparser/__init__.py`: `PARSER_VERSION = "0.4.0"`, and the three version-pin assertions listed above become `"0.4.0"`.

- [ ] **Step 4: Run the whole suite**

Run: `venv/Scripts/python -m pytest tests -q`
Expected: all pass (the integration tests against real files may be skipped or pass; none may fail).

- [ ] **Step 5: Commit**

```bash
git add recparser/rays.py recparser/round.py recparser/serialize.py recparser/__init__.py tests
git commit -m "shotRays: emit hitIndex, hitLink and target; PARSER_VERSION 0.4.0"
```

---

### Task 5: Tier 1 invariants for the new fields

**Files:**
- Modify: `eval/invariants.py` (`check_shot_rays`)
- Test: `tests/test_invariants_rays.py`

**Interfaces:**
- Consumes: the round dict shape from Task 4 (`shotRays[].hitIndex`, `hitLink`, `target`; `hits[].victim`; `players[].username`).
- Produces: violation names `ray.hit-index-out-of-range`, `ray.hit-index-repeated`, `ray.hit-link-mismatch`, `ray.bad-hit-link`, `ray.geometric-link-target-mismatch`, `ray.target-outside-window`, `ray.target-not-in-roster`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_invariants_rays.py`, extend `_ray` defaults with `"hitIndex": None, "hitLink": None, "target": None`, extend `_round` to accept `hits=()` and `players=()`:

```python
def _round(rays, shots=(), hits=(), players=()):
    return {"shotRays": rays, "shots": list(shots), "hits": list(hits),
            "players": [{"username": p} for p in players]}
```

Add:

```python
HIT = {"victim": "V", "timeSecs": 100.0}


def _names(rays, **kw):
    return [n for n, _ in check_shot_rays(_round(rays, **kw))]


def test_hit_index_must_point_inside_hits():
    assert _names([_ray(hitIndex=1, hitLink="geometric")], hits=[HIT]) == ["ray.hit-index-out-of-range"]


def test_hit_index_must_not_repeat():
    rays = [_ray(hitIndex=0, hitLink="time-only"), _ray(timeSecs=99.0, hitIndex=0, hitLink="time-only")]
    assert "ray.hit-index-repeated" in _names(rays, hits=[HIT])


def test_hit_link_present_exactly_when_hit_index_is():
    assert _names([_ray(hitIndex=0)], hits=[HIT]) == ["ray.hit-link-mismatch"]
    assert _names([_ray(hitLink="geometric")]) == ["ray.hit-link-mismatch"]


def test_hit_link_value_is_one_of_two():
    assert _names([_ray(hitIndex=0, hitLink="guess")], hits=[HIT]) == ["ray.bad-hit-link"]


def test_geometric_link_target_is_the_victim():
    ok = _ray(hitIndex=0, hitLink="geometric", target={"player": "V", "missDeg": 1.0, "distanceM": 5.0})
    assert _names([ok], hits=[HIT], players=["V"]) == []
    bad = _ray(hitIndex=0, hitLink="geometric", target={"player": "W", "missDeg": 1.0, "distanceM": 5.0})
    assert "ray.geometric-link-target-mismatch" in _names([bad], hits=[HIT], players=["V", "W"])


def test_target_inside_window_and_in_roster():
    far = _ray(target={"player": "V", "missDeg": 25.0, "distanceM": 5.0})
    assert _names([far], players=["V"]) == ["ray.target-outside-window"]
    ghost = _ray(target={"player": "Nobody", "missDeg": 1.0, "distanceM": 5.0})
    assert _names([ghost], players=["V"]) == ["ray.target-not-in-roster"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_invariants_rays.py -q`
Expected: the new tests fail (empty violation lists).

- [ ] **Step 3: Implement**

In `eval/invariants.py`, add near `RAY_ATTRIBUTIONS`:

```python
RAY_HIT_LINKS = {"geometric", "time-only"}
RAY_TARGET_WINDOW_DEG = 20.0
```

Inside `check_shot_rays`, before the loop add `hits = round_d.get("hits") or []`, `roster = _roster(round_d)`, `seen_hits: set[int] = set()`. Inside the loop, after the `handle-without-shooter` check, add:

```python
        hi, link = r.get("hitIndex"), r.get("hitLink")
        if (hi is None) != (link is None):
            out.append(("ray.hit-link-mismatch", f"ray {i} hitIndex {hi!r} hitLink {link!r}"))
        if link is not None and link not in RAY_HIT_LINKS:
            out.append(("ray.bad-hit-link", f"ray {i} hitLink {link!r}"))
        tgt = r.get("target")
        if hi is not None:
            if hi < 0 or hi >= len(hits):
                out.append(("ray.hit-index-out-of-range", f"ray {i} hitIndex {hi} of {len(hits)} hits"))
            else:
                if hi in seen_hits:
                    out.append(("ray.hit-index-repeated", f"ray {i} hitIndex {hi} claimed twice"))
                seen_hits.add(hi)
                if link == "geometric" and (tgt is None or tgt.get("player") != hits[hi].get("victim")):
                    out.append(("ray.geometric-link-target-mismatch",
                                f"ray {i} target {tgt!r} but hits[{hi}] victim {hits[hi].get('victim')!r}"))
        if tgt is not None:
            if tgt.get("missDeg") is None or tgt["missDeg"] > RAY_TARGET_WINDOW_DEG:
                out.append(("ray.target-outside-window", f"ray {i} target {tgt!r}"))
            if tgt.get("player") not in roster:
                out.append(("ray.target-not-in-roster", f"ray {i} target {tgt!r}"))
```

Check how `_roster` builds its set (line 18) and make sure the test's `players` list satisfies it; adjust `_round` in the test if `_roster` reads a different key.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python -m pytest tests/test_invariants_rays.py tests/test_run_eval_invariants.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add eval/invariants.py tests/test_invariants_rays.py
git commit -m "eval: Tier 1 checks for hitIndex, hitLink and target"
```

---

### Task 6: Tier 2 metrics, pin the Chalet match, seed the floors, run both gates

**Files:**
- Modify: `eval/metrics.py` (`METRIC_NAMES`, `round_metrics`)
- Modify: `eval/invariant-floors.json` (`pinnedMatches`, two new floors)
- Test: `tests/test_metrics.py`
- Filesystem: copy `C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege\MatchReplay\Match-2026-07-18_19-32-53-22740` to `C:\Users\mnm04\Desktop\Saved GT Matches\` (a copy, never a move; the game owns the original).

**Interfaces:**
- Produces: metrics `hitLink` = (rays with non-null `hitIndex`, number of `hits[]`) and `rayTarget` = (rays with non-null `target`, number of rays).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_metrics.py` (follow the file's `_round` helper):

```python
def test_hit_link_is_linked_rays_over_hits():
    r = _round(hits=[{"victim": "A", "timeSecs": 1.0}, {"victim": "B", "timeSecs": 2.0}],
               shotRays=[{"shooter": "X", "hitIndex": 0, "hitLink": "geometric", "target": None},
                         {"shooter": "X", "hitIndex": None, "hitLink": None, "target": None}])
    assert round_metrics(r)["hitLink"] == (1, 2)


def test_ray_target_is_rays_with_a_target_over_rays():
    r = _round(shotRays=[{"shooter": "X", "target": {"player": "A", "missDeg": 1.0, "distanceM": 2.0}},
                         {"shooter": "X", "target": None}])
    assert round_metrics(r)["rayTarget"] == (1, 2)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_metrics.py -q`
Expected: `KeyError: 'hitLink'`.

- [ ] **Step 3: Implement**

`eval/metrics.py`: add `"hitLink", "rayTarget"` to the end of `METRIC_NAMES`; in `round_metrics`, add `hits = round_d.get("hits") or []` near the other locals if not already present, and add to the returned dict:

```python
        "hitLink": (sum(1 for r in rays if r.get("hitIndex") is not None), len(hits)),
        "rayTarget": (sum(1 for r in rays if r.get("target") is not None), len(rays)),
```

- [ ] **Step 4: Run the metric tests**

Run: `venv/Scripts/python -m pytest tests/test_metrics.py tests/test_run_eval_invariants.py tests/test_invariant_gate.py -q`
Expected: all pass.

- [ ] **Step 5: Pin the Chalet match**

```bash
cp -r "/c/Program Files (x86)/Steam/steamapps/common/Tom Clancy's Rainbow Six Siege/MatchReplay/Match-2026-07-18_19-32-53-22740" "/c/Users/mnm04/Desktop/Saved GT Matches/"
ls "/c/Users/mnm04/Desktop/Saved GT Matches" | wc -l
```

Expected: 23 folders. In `eval/invariant-floors.json` set `"pinnedMatches": 23`.

- [ ] **Step 6: Seed the two floors from a measured run**

Run: `venv/Scripts/python eval/run_eval_invariants.py`
Expected: the gate FAILS with exactly two reasons, `metric hitLink has no floor recorded` and `metric rayTarget has no floor recorded`, and zero Tier 1 violations. If any Tier 1 violation appears, stop and fix the parser; do not add a `knownViolations` entry. Read the reported `hitLink` and `rayTarget` percentages from the run output (or the newest `eval/results/invariants-*.json`) and add them verbatim to `"metrics"` in `eval/invariant-floors.json`. All existing floors stay exactly as they are.

- [ ] **Step 7: Run both gates**

Run: `venv/Scripts/python eval/run_eval_invariants.py`
Expected: `GATE PASSED`, every existing metric at or above its floor.

Run: `venv/Scripts/python eval/run_eval.py`
Expected: net 100.0% with 130 classified entries and 0 unexplained. Record both outputs' summary lines for the changelog.

- [ ] **Step 8: Commit**

```bash
git add eval/metrics.py eval/invariant-floors.json tests/test_metrics.py
git commit -m "eval: hitLink and rayTarget floors, Chalet ranked match pinned"
```

---

### Task 7: Ground-truth integration tests

**Files:**
- Test: `tests/test_rays_integration.py`

**Interfaces:**
- Consumes: `parse_round` output with the Task 4 fields; `_find` and `_LOCATIONS` already in the file.

- [ ] **Step 1: Write the tests**

Append to `tests/test_rays_integration.py`:

```python
ONE_V_ONE = _find("Match-2026-08-23_18-32-46-18252")
CHALET = _find("Match-2026-07-18_19-32-53-22740")
skip_1v1 = pytest.mark.skipif(ONE_V_ONE is None, reason="controlled 1v1 recording absent")
skip_chalet = pytest.mark.skipif(CHALET is None, reason="Chalet ranked match absent")


def _parse(folder: Path, n: int) -> dict:
    return parse_round(folder / f"{folder.name}-R{n:02d}.rec", strict=False)


@skip_1v1
def test_1v1_every_hit_with_a_ray_links_geometrically_to_its_victim():
    # Written ground truth: 5 hits in R01, 3 in R02. Four of the eight have no
    # ray of any shooter in the file (the ray channel gap recorded in the
    # findings, session 6); the other four must all link.
    linked = unlinked = 0
    for n in (1, 2):
        rd = _parse(ONE_V_ONE, n)
        hits, rays = rd["hits"], rd["shotRays"]
        for r in rays:
            if r["hitIndex"] is not None:
                assert r["hitLink"] == "geometric"
                assert r["target"]["player"] == hits[r["hitIndex"]]["victim"]
                linked += 1
        for i, h in enumerate(hits):
            if any(r["hitIndex"] == i for r in rays):
                continue
            unlinked += 1
            near = [r for r in rays if abs(r["timeSecs"] - h["timeSecs"]) <= 0.3]
            assert near == [], f"R{n} hit at {h['timeSecs']} unlinked with a ray nearby"
    assert (linked, unlinked) == (4, 4)


@skip
def test_oregon_solo_rounds_have_no_links_and_no_targets():
    for n in (1, 2, 3):
        rd = _round(n)
        assert all(r["hitIndex"] is None and r["target"] is None for r in rd["shotRays"])


@skip_chalet
def test_chalet_r01_geometric_link_count_regression_pin():
    rd = _parse(CHALET, 1)
    census = rd["_census"]["shotRays"]["hitLink"]
    assert census["hitsTotal"] == 30
    assert census["geometric"] == GEOMETRIC_LINKS_R01
```

Before writing the last test, measure `GEOMETRIC_LINKS_R01` once with:

```bash
venv/Scripts/python -c "from recparser.round import parse_round; from pathlib import Path; p=Path(r'C:\Users\mnm04\Desktop\Saved GT Matches\Match-2026-07-18_19-32-53-22740'); print(parse_round(p/(p.name+'-R01.rec'), strict=False)['_census']['shotRays']['hitLink'])"
```

and put the printed `geometric` value in a module constant `GEOMETRIC_LINKS_R01 = <value>` with the comment `# measured 2026-08-27 when the floors were seeded`. Expect a value in the mid twenties; anything under 20 means Task 2 regressed against the spec's measurement and must be investigated, not pinned.

- [ ] **Step 2: Run the tests**

Run: `venv/Scripts/python -m pytest tests/test_rays_integration.py -q`
Expected: all pass (none skipped on this machine).

- [ ] **Step 3: Commit**

```bash
git add tests/test_rays_integration.py
git commit -m "tests: hit link ground truth on the 1v1, Oregon and Chalet recordings"
```

---

### Task 8: Findings, changelog, roadmap

**Files:**
- Modify: `docs/research/phase-5-findings.md` (append session 6)
- Modify: `CHANGELOG.md` (new entry under `## Unreleased`, above the 0.3.1 entry)
- Modify: `CLAUDE.md` (phase 5 roadmap row)

- [ ] **Step 1: Append session 6 to the findings doc**

Append to `docs/research/phase-5-findings.md`:

```markdown
## Session 6 (2026-08-27): bullets linked to hits by geometry, and the target block

Spec `docs/specs/2026-08-27-shot-rays-hit-link-design.md`, issue #40. Every
number here was measured on 2026-08-27 before the spec was written.

### Names are unreliable on both sides of the link

On the Chalet ranked match (5 rounds, 116 hits, 1491 rays) a ray of some shooter
sits within 150 ms of 107 of 116 hits, but 41 of those windows hold rays from
more than one named shooter, and the nearest-in-time ray points at the victim
within 10 degrees only 44 of 82 times. Among the 69 hits where geometry picks a
ray with names on both sides, `hits[].shooter` and the ray's shooter disagree 16
times, 8 on fatal hits. Fatal-hit shooters are kill-feed verified, so in those 8
the ray's pawn name is wrong (issue #37); the pairs are systematic
(`c0xbr0..TTV` against `JustCxrPs`). The non-fatal disagreements are issue #28.
The shipped rule therefore uses no names.

### The rule, and what chose the constants

Victim as a 1.8 m vertical body segment above the trace root; candidate rays
within 0.5 s; the smallest angle from the aim direction to the segment wins
within 10 degrees; each hit and each ray claimed once. A single feet-level point
put the 1v1's two downward leg shots (3.3 m, pitch -12.6) at 10.1 and 10.4
degrees; the segment puts them at 4.8 and 6.2. On Chalet the segment rule links
81 of 93 traced hits (median 0.6 degrees, p75 2.2), identical at 5 or 10
degrees and at 1.6, 1.8 or 2.0 m.

Occlusion (victim no farther than `rangeM` + 0.3 m) removes 3 of the links and
a third of all targets, because `rangeM` stops at penetrable cover. Not applied.

### Ground truth

Controlled 1v1 Border `Match-2026-08-23_18-32-46-18252`, 8 hits written down:
every hit that has a ray links, 4 of 4, largest angle 6.2 degrees. The other 4
hits have no ray of any shooter within 0.5 s and coincide exactly with the 4
`shots[]` entries with no ray within 0.3 s: round 1 at clock 1725.7 and 1726.8,
round 2 at 1721.5 (the Kapkan headshot kill) and 1727.5. Rounds hold 122 and 98
rays against 130 and 108 counted shots.

**The ray channel misses bullets that the ammo decrement records.** Part 1
validated bullet counts only on the Oregon solo rounds, one weapon dumping
magazines at a wall. Which records carry the missing engagement bullets is open
and is the ceiling on `hitLink`. It is a decode gap, not a format limit.

Oregon solo `Match-2026-08-24_17-44-55-48452`: no links, no targets.

### Open after session 6

- The missing-bullet records above (issue to be filed against Part 1).
- The 8 fatal-hit pawn-name conflicts as a lead on issue #37.
- Occlusion as an optional flag on `target`.
```

- [ ] **Step 2: Add the changelog entry**

Insert under `## Unreleased` in `CHANGELOG.md`, above the 0.3.1 entry, filling the two gate lines from the Task 6 run output:

```markdown
### shotRays hit link and target block (2026-08-27, issue #40)

`PARSER_VERSION` 0.4.0.

Each `shotRays` entry gains `hitIndex` (index into `hits[]` of the hit the bullet
caused, or null), `hitLink` (`"geometric"` or `"time-only"`, null with
`hitIndex`) and `target` (`{"player", "missDeg", "distanceM"}`: the living player
the aim pointed closest to within 20 degrees, or null). Nothing existing changed.
Spec: `docs/specs/2026-08-27-shot-rays-hit-link-design.md`.

**The rule uses no names.** A hit claims the unclaimed ray within 0.5 s whose
aim points closest to the victim's 1.8 m body segment on the position trace,
within 10 degrees. `hits[].shooter` is wrong for some non-fatal hits (issue #28)
and the ray's pawn name is wrong for some fatal ones (issue #37); geometry is
exact on both sides. An untraced victim links time-only when exactly one ray is
within 150 ms; several rays leave it unlinked and counted as ambiguous.

**Ground truth.** On the controlled 1v1 every hit that has a ray links (4 of 4);
the other 4 have no ray in the file at all, a Part 1 ray-channel gap recorded in
findings session 6. On the Chalet ranked match 81 of 93 traced hits link, median
0.6 degrees.

**Census.** `_census.shotRays.hitLink` counts hits total, geometric, time-only,
ambiguous, no-ray, unlinked-traced and links on unattributed rays;
`raysWithTarget` counts targets.

**Gates.** Invariants: Tier 1 clean with seven new checks (`ray.hit-index-*`,
`ray.hit-link-mismatch`, `ray.bad-hit-link`, `ray.geometric-link-target-mismatch`,
`ray.target-*`); new floors `hitLink` <value>% and `rayTarget` <value>% seeded
from this run; the Chalet match pinned, `pinnedMatches` 22 to 23; every existing
floor unchanged. Parity: net 100.0%, 130 classified reference-bug entries, 0
unexplained.
```

- [ ] **Step 3: Update the roadmap row**

In `CLAUDE.md`, at the end of the phase 5 status cell, append: ` Part 2 shipped 2026-08-27 as 0.4.0 (issue #40): hitIndex/hitLink/target by geometry, 4/4 ground-truth hits with a ray linked; the ray channel misses some engagement bullets (findings session 6), the open ceiling.`

- [ ] **Step 4: Run the full suite one last time**

Run: `venv/Scripts/python -m pytest tests -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add docs/research/phase-5-findings.md CHANGELOG.md CLAUDE.md
git commit -m "docs: record the hit link in findings session 6, changelog 0.4.0 and roadmap"
```

---

### After the plan (main session, not a subagent)

- File the Part 1 gap issue (ray channel misses bullets `shots[]` records; the four 1v1 timestamps above) and comment on issue #37 with the 8 fatal-hit name pairs. Both need the user's go-ahead.
- Merge `feature/shot-rays-hit-link` to master and push when the user says so; tell the Siege Coach session the released version is 0.4.0.
