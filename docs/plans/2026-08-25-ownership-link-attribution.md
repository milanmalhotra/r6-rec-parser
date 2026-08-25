# Ownership-Link Shooter Attribution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Name each bullet's shooter from the file's weapon-to-pawn ownership link, falling back to the existing geometric attribution only when the link cannot name the shooter.

**Architecture:** A new decoder reads the ray channel's `607385fe f0140101` ownership records into a ray-handle to pawn-handle map. `read_positions` exposes each player's pawn handle so `round.py` can build a pawn-to-username map. `read_rays` attributes link-first (attribution `"handle"`), geometry-fallback (`"geometric"`), and records the new `"unnamed_owner"` reason. The `shotRays` entry shape is unchanged except that `attribution` may be `"handle"` and `shooterUnknownReason` may be `"unnamed_owner"`.

**Tech Stack:** Python 3.14 stdlib only (`struct`, `dataclasses`, `bisect`), pytest. Run via `venv\Scripts\python`.

**Spec:** `docs/specs/2026-08-25-ownership-link-attribution-design.md`. Research: `docs/research/phase-5-findings.md` session 5.

## Global Constraints

- Python via `venv\Scripts\python` only; requires 3.14+. Zero runtime dependencies.
- Never commit `.rec` files. Fixtures are synthetic bytes; integration tests `skipif` when samples are absent.
- Parsers must not guess silently: an ownership record too short to hold its handles is skipped and counted in the census, never an error; a ray handle with no ownership record is absent from the map, never guessed.
- The link is authoritative when it resolves: when the ownership map and the pawn-to-username map both resolve a shooter, that shooter is used and is not overridden by geometry.
- `shotRays` field names and units are the Siege Coach interface. This change adds one value to `attribution` (`"handle"`) and one to `shooterUnknownReason` (`"unnamed_owner"`); it renames and removes nothing.
- `PARSER_VERSION` becomes `0.3.1`.
- Never lower a Tier 2 floor or raise a `knownViolations` count. Re-seeding `rayAttribution` upward (a floor is a minimum, an improved metric passes) is expected and allowed; seeding a new metric is allowed. Never run `eval/generate_dissect_triage.py --force`.
- Both gates (`eval/run_eval.py`, `eval/run_eval_invariants.py`) must pass before the branch is done. Never commit anything under `eval/results/`.
- Style: no emoji, American English, no dash used as sentence punctuation in prose or comments; comments short and about the code; no issue numbers in code comments.
- Work on branch `research/phase-5-ownership-link` (already checked out, holds the spec and findings). Commit after each task (standing exception for subagent-driven execution on a feature branch).

## File Structure

- Modify `recparser/rays.py`: add the ownership decoder (`OWNER_SUBTAG`, `OWNER_PAWN_AT`, `OWNER_RAY_AT`, `build_ownership_map`), extend `RayCensus` with link fields, and make `read_rays` link-first.
- Modify `recparser/positions.py`: add a `pawn` handle field to `PlayerPositions`, populated in `read_positions`.
- Modify `recparser/round.py`: build the pawn-to-username map from `st.positions` and pass it to `read_rays`.
- Modify `recparser/__init__.py`: version.
- Modify `eval/invariants.py`, `eval/metrics.py`, `eval/invariant-floors.json`: gate.
- Modify `tests/test_rays.py`, `tests/test_positions.py`, `tests/test_rays_integration.py`, `tests/test_invariants_rays.py`, `tests/test_metrics.py`.
- Modify `README.md`, `CHANGELOG.md`, `CLAUDE.md` (roadmap row). Findings session 5 is already written.

Shared interfaces (all in `recparser/rays.py` unless noted):

```python
CHANNEL_TAG = bytes.fromhex("607385fe")   # RAY_TAG is CHANNEL_TAG + 38010100
OWNER_SUBTAG = bytes.fromhex("f0140101")  # payload[4:8] of an ownership record
OWNER_PAWN_AT = 12                        # pawn handle offset in the payload
OWNER_RAY_AT = 20                         # ray entity handle offset in the payload
OWNER_MIN_LEN = OWNER_RAY_AT + 4          # 24; shorter payloads cannot hold both handles
UNNAMED_OWNER = "unnamed_owner"

# RayCensus gains: link_records, link_mapped, link_short_records,
#   link_form_lengths (dict len->count), attributed_by_handle,
#   attributed_by_geometry, unattributed. to_dict() nests these under
#   "linkCensus" plus top-level attributedByHandle/Geometry/Unattributed.

def build_ownership_map(stream, groups, census) -> dict[bytes, bytes]
    # ray entity handle -> pawn handle, majority vote per ray handle

# PlayerPositions (recparser/positions.py) gains: pawn: bytes = b""

def read_rays(stream, positions, shots, strict, errors) -> tuple[list[ShotRay], RayCensus]
    # unchanged signature; builds pawn->username from positions internally
```

---

### Task 1: The ownership map decoder

**Files:**
- Modify: `recparser/rays.py`
- Modify: `tests/test_rays.py`

**Interfaces:**
- Consumes: `recparser.movement.MovementRecord`, `TickGroup`, `walk_movement`; existing `RayCensus`.
- Produces: `CHANNEL_TAG`, `OWNER_SUBTAG`, `OWNER_PAWN_AT`, `OWNER_RAY_AT`, `OWNER_MIN_LEN`, `build_ownership_map(stream, groups, census) -> dict[bytes, bytes]`, and the `RayCensus` link fields (`link_records`, `link_mapped`, `link_short_records`, `link_form_lengths`).

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_rays.py` (helpers `_rec`, `_tail` already imported from `_stream_builders`; `walk_movement` already imported):

```python
from recparser.rays import (
    CHANNEL_TAG, OWNER_SUBTAG, OWNER_PAWN_AT, OWNER_RAY_AT,
    build_ownership_map,
)

RAYH = b"\x58\x08\x00\xf0"
PAWNH = b"\x4c\x0a\x00\xf0"
RAYH2 = b"\xb3\x09\x00\xf0"
PAWNH2 = b"\x0d\x0a\x00\xf0"


def _owner_payload(pawn=PAWNH, ray=RAYH, length=175):
    # payload: CHANNEL_TAG, OWNER_SUBTAG, pawn at +12, ray at +20, padded to length
    p = bytearray(b"\x00" * max(length, OWNER_RAY_AT + 4))
    p[0:4] = CHANNEL_TAG
    p[4:8] = OWNER_SUBTAG
    p[OWNER_PAWN_AT:OWNER_PAWN_AT + 4] = pawn
    p[OWNER_RAY_AT:OWNER_RAY_AT + 4] = ray
    return bytes(p)


def _owner_groups(payloads, handles=None):
    handles = handles or [RAYH] * len(payloads)
    stream = b"".join(_rec(h, p) for h, p in zip(handles, payloads)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), True, [])
    return stream, groups


def test_ownership_map_reads_pawn_and_ray_at_fixed_offsets():
    stream, groups = _owner_groups([_owner_payload(PAWNH, RAYH)])
    census = RayCensus()
    assert build_ownership_map(stream, groups, census) == {RAYH: PAWNH}
    assert census.link_records == 1
    assert census.link_mapped == 1
    assert census.link_form_lengths == {175: 1}


def test_ownership_map_majority_vote_drops_an_off_form_outlier():
    # two records say RAYH -> PAWNH, one says RAYH -> PAWNH2; majority wins
    payloads = [_owner_payload(PAWNH, RAYH), _owner_payload(PAWNH, RAYH),
                _owner_payload(PAWNH2, RAYH)]
    stream, groups = _owner_groups(payloads)
    assert build_ownership_map(stream, groups, RayCensus()) == {RAYH: PAWNH}


def test_ownership_map_separates_two_ray_channels():
    payloads = [_owner_payload(PAWNH, RAYH), _owner_payload(PAWNH2, RAYH2)]
    stream, groups = _owner_groups(payloads, handles=[RAYH, RAYH2])
    m = build_ownership_map(stream, groups, RayCensus())
    assert m == {RAYH: PAWNH, RAYH2: PAWNH2}


def test_ownership_map_skips_and_counts_a_short_record():
    short = (CHANNEL_TAG + OWNER_SUBTAG + b"\x00" * 8)  # 16 bytes, cannot hold ray at +20
    stream, groups = _owner_groups([short])
    census = RayCensus()
    assert build_ownership_map(stream, groups, census) == {}
    assert census.link_short_records == 1
    assert census.link_mapped == 0


def test_ownership_map_ignores_non_owner_records():
    # an order-of-records: a real ray-tag record and an ownership record
    ray_payload = _ray_payload([_ray_item(), TAIL_ITEM])
    stream = _rec(RAYH, ray_payload) + _rec(RAYH, _owner_payload(PAWNH, RAYH)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), True, [])
    assert build_ownership_map(stream, groups, RayCensus()) == {RAYH: PAWNH}
```

- [ ] **Step 2: Run to verify failure**

Run: `venv\Scripts\python -m pytest tests/test_rays.py -v -k ownership`
Expected: FAIL with `ImportError: cannot import name 'build_ownership_map'`

- [ ] **Step 3: Implement** (in `recparser/rays.py`)

Add the constants near the other tag constants:

```python
CHANNEL_TAG = bytes.fromhex("607385fe")
OWNER_SUBTAG = bytes.fromhex("f0140101")
OWNER_PAWN_AT = 12
OWNER_RAY_AT = 20
OWNER_MIN_LEN = OWNER_RAY_AT + 4
```

Add the link fields to `RayCensus` (after `weapon_ids`):

```python
    link_records: int = 0
    link_mapped: int = 0
    link_short_records: int = 0
    link_form_lengths: dict = field(default_factory=dict)
    attributed_by_handle: int = 0
    attributed_by_geometry: int = 0
    unattributed: int = 0
```

and in `to_dict` add:

```python
                "linkCensus": {"records": self.link_records,
                               "mapped": self.link_mapped,
                               "shortRecords": self.link_short_records,
                               "formLengths": dict(self.link_form_lengths)},
                "attributedByHandle": self.attributed_by_handle,
                "attributedByGeometry": self.attributed_by_geometry,
                "unattributed": self.unattributed,
```

Add the decoder:

```python
def build_ownership_map(stream: bytes, groups, census: RayCensus) -> dict[bytes, bytes]:
    """ray entity handle -> pawn handle, from the 607385fe f0140101 records
    each ray channel owns (findings s5). Majority vote per ray handle guards
    against an off-form record; a record too short to hold both handles is
    skipped and counted, never guessed."""
    votes: dict[bytes, Counter] = {}
    for g in groups:
        for r in g.records:
            p = stream[r.payload_start:r.payload_start + r.length]
            if p[:4] != CHANNEL_TAG or p[4:8] != OWNER_SUBTAG:
                continue
            census.link_records += 1
            census.link_form_lengths[r.length] = census.link_form_lengths.get(r.length, 0) + 1
            if len(p) < OWNER_MIN_LEN:
                census.link_short_records += 1
                continue
            pawn = p[OWNER_PAWN_AT:OWNER_PAWN_AT + 4]
            ray = p[OWNER_RAY_AT:OWNER_RAY_AT + 4]
            votes.setdefault(ray, Counter())[pawn] += 1
    out = {ray: c.most_common(1)[0][0] for ray, c in votes.items()}
    census.link_mapped = len(out)
    return out
```

Add `from collections import Counter` to the imports.

- [ ] **Step 4: Run to verify pass**

Run: `venv\Scripts\python -m pytest tests/test_rays.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add recparser/rays.py tests/test_rays.py
git commit -m "rays: decode the ray-to-pawn ownership map from f0140101 records"
```

---

### Task 2: Expose each player's pawn handle

**Files:**
- Modify: `recparser/positions.py` (`PlayerPositions` dataclass ~line 300; `read_positions` output loop ~line 396)
- Modify: `tests/test_positions.py`

**Interfaces:**
- Produces: `PlayerPositions.pawn: bytes` (the pawn handle; `b""` default), populated by `read_positions`. Not serialized (no change to `serialize.py`).

- [ ] **Step 1: Write the failing test**

Add to `tests/test_positions.py` (it already builds synthetic streams and calls `read_positions`; find the existing test that asserts on a returned `PlayerPositions` and mirror its setup). The new assertion: the returned player's `pawn` equals the pawn handle used to build its trace.

```python
def test_read_positions_sets_the_pawn_handle():
    # reuse the binding-records fixture that test_binding_records_attribute_both_players builds
    stream, header, feedback = _two_player_binding_stream()   # inline the existing fixture if no helper
    players = read_positions(stream, header, feedback, strict=False, errors=[])
    assert players
    assert all(len(p.pawn) == 4 for p in players)
    # the two players resolve to the two distinct pawn handles
    assert {p.pawn for p in players} == {PAWN_A, PAWN_B}
```

If the existing binding test builds its stream inline rather than via a helper, copy that construction into this test verbatim rather than inventing a new fixture.

- [ ] **Step 2: Run to verify failure**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v -k pawn_handle`
Expected: FAIL (`PlayerPositions.__init__() got an unexpected keyword argument 'pawn'` or an attribute error)

- [ ] **Step 3: Implement**

In `PlayerPositions` add the field after `death`:

```python
    pawn: bytes = b""     # this player's pawn movement handle (for the ownership link)
```

In `read_positions`, the output loop builds `PlayerPositions(...)` from `h` (the pawn handle). Add `pawn=h` to that constructor call:

```python
        out.append(PlayerPositions(username=player.username, attribution=how,
                                   trace=trace, yaw=yaw_s, death=death, pawn=h))
```

Confirm `serialize.py`'s `_player_positions_to_dict` lists fields explicitly and does not iterate the dataclass, so `pawn` is not emitted. If it does emit all fields, do not add `pawn` to the output; the positions JSON contract must not change.

- [ ] **Step 4: Run to verify pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py tests/test_match.py -v`
Expected: all PASS. If a serialization snapshot test now shows a `pawn` key, that means `_player_positions_to_dict` emits all fields; make it list fields explicitly instead, excluding `pawn`.

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "positions: expose each player's pawn handle for the ownership link"
```

---

### Task 3: Link-first attribution in read_rays

**Files:**
- Modify: `recparser/rays.py` (`read_rays`)
- Modify: `recparser/round.py` (pass the positions through; already does)
- Modify: `recparser/__init__.py` (version)
- Modify: `tests/test_rays.py`

**Interfaces:**
- Consumes: `build_ownership_map`, `PlayerPositions.pawn`, existing `attribute_bullet`, `ShotRay`.
- Produces: `read_rays` with link-first attribution; `attribution` values `"handle"` and `"geometric"`; `shooterUnknownReason` values `"no_trace_match"`, `"ambiguous_origin"`, `"unnamed_owner"`, or null; census counts `attributed_by_handle`, `attributed_by_geometry`, `unattributed`; `UNNAMED_OWNER = "unnamed_owner"`. `PARSER_VERSION = "0.3.1"`.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_rays.py`. The end-to-end synthetic stream from the existing `test_read_rays_end_to_end_on_synthetic_stream` builds a ray record plus clock frames; extend that pattern with an ownership record so the link resolves.

```python
def test_read_rays_prefers_the_link_when_pawn_is_named():
    direction = (0.0, 1.0, 0.0)
    ray_p = _ray_payload([_ray_item(origin=(1.0, 2.0, 1.2), direction=direction), EMPTY, TAIL_ITEM])
    owner_p = _owner_payload(PAWNH, H1)          # H1 is the ray record handle used by _ray_payload tests
    movement = (_rec(H1, ray_p) + _rec(H1, owner_p) + _tail(100)
                + _rec(H1, ray_p) + _tail(105))
    stream = movement + _frame(99, _clock_record(180010)) + _frame(110, _clock_record(179000))
    # positions: a player whose pawn is PAWNH, positioned far from the origin so
    # geometry would NOT attribute them; the link must still name them.
    named = PlayerPositions("Zoya", "binding", [(181.0, 99.0, 99.0, 0.0)], [], None, pawn=PAWNH)
    rays, census = read_rays(stream, [named], [], strict=True, errors=[])
    assert [r.shooter for r in rays] == ["Zoya"]
    assert [r.attribution for r in rays] == ["handle"]
    assert census.attributed_by_handle == 1
    assert census.attributed_by_geometry == 0


def test_read_rays_falls_back_to_geometry_when_no_ownership_record():
    direction = (0.0, 1.0, 0.0)
    ray_p = _ray_payload([_ray_item(origin=(1.0, 2.0, 1.2), direction=direction), EMPTY, TAIL_ITEM])
    movement = _rec(H1, ray_p) + _tail(100) + _rec(H1, ray_p) + _tail(105)
    stream = movement + _frame(99, _clock_record(180010)) + _frame(110, _clock_record(179000))
    near = PlayerPositions("Ash", "binding", [(181.0, 1.0, 2.0, 0.0)], [], None, pawn=PAWNH)
    rays, census = read_rays(stream, [near], [], strict=True, errors=[])
    assert rays[0].shooter == "Ash"
    assert rays[0].attribution == "geometric"
    assert census.attributed_by_geometry == 1


def test_read_rays_unnamed_owner_when_link_resolves_but_pawn_not_named():
    direction = (0.0, 1.0, 0.0)
    ray_p = _ray_payload([_ray_item(origin=(1.0, 2.0, 1.2), direction=direction), EMPTY, TAIL_ITEM])
    owner_p = _owner_payload(PAWNH, H1)
    movement = _rec(H1, ray_p) + _rec(H1, owner_p) + _tail(100) + _rec(H1, ray_p) + _tail(105)
    stream = movement + _frame(99, _clock_record(180010)) + _frame(110, _clock_record(179000))
    # a player exists but with a DIFFERENT pawn, and positioned far away, so neither
    # the link naming nor geometry resolves the linked pawn PAWNH
    other = PlayerPositions("Ela", "binding", [(181.0, 99.0, 99.0, 0.0)], [], None, pawn=b"\xaa\xbb\xcc\xf0")
    rays, census = read_rays(stream, [other], [], strict=True, errors=[])
    assert rays[0].shooter is None
    assert rays[0].shooter_unknown_reason == "unnamed_owner"
    assert census.unattributed == 1


def test_version_is_0_3_1():
    from recparser import PARSER_VERSION
    assert PARSER_VERSION == "0.3.1"
```

`PAWNH` and `_owner_payload` come from Task 1's additions; `PlayerPositions` is imported in the test module (add the import if absent).

- [ ] **Step 2: Run to verify failure**

Run: `venv\Scripts\python -m pytest tests/test_rays.py -v -k "prefers or falls_back or unnamed_owner or version"`
Expected: FAIL (attribution still always `"geometric"`; version `"0.3.0"`)

- [ ] **Step 3: Implement**

Add near the constants: `UNNAMED_OWNER = "unnamed_owner"`.

Rewrite the attribution loop in `read_rays`. After `bullets = group_bullets(...)` and before the loop:

```python
    ownership = build_ownership_map(stream, groups, census)
    pawn_to_user = {pp.pawn: pp.username for pp in positions if pp.pawn}
    rays: list[ShotRay] = []
    for b in bullets:
        shooter = reason = None
        attribution = "geometric"
        pawn = ownership.get(b.handle)
        if pawn is not None and pawn in pawn_to_user:
            shooter = pawn_to_user[pawn]
            attribution = "handle"
            census.attributed_by_handle += 1
        else:
            shooter, reason = attribute_bullet(b, positions)
            if shooter is not None:
                census.attributed_by_geometry += 1
            else:
                census.unattributed += 1
                if pawn is not None:
                    reason = UNNAMED_OWNER
        yaw, pitch = yaw_pitch(b.direction)
        rng = range_or_none(b.range)
        rays.append(ShotRay(
            time_in_seconds=round(b.ms / 1000.0, 3), shooter=shooter,
            shooter_unknown_reason=reason, attribution=attribution,
            origin=tuple(round(v, 2) for v in b.origin),
            direction=tuple(round(v, 4) for v in b.direction),
            yaw_deg=round(yaw, 1), pitch_deg=round(pitch, 2),
            range_m=None if rng is None else round(rng, 2), shot_index=None))
    rays.sort(key=lambda r: -r.time_in_seconds)
    link_shots(rays, shots)
    return rays, census
```

Note the `unnamed_owner` rule: it overrides the geometric `reason` only when the link resolved a pawn that geometry also could not name. When the link resolved a pawn and geometry then names a shooter, that shooter stands as `"geometric"` (the link pointed at a pawn `positions` could not name, but geometry found a trace match anyway). When there is no ownership record for the handle at all (`pawn is None`), the geometric reason (`no_trace_match` / `ambiguous_origin`) stands unchanged.

`recparser/__init__.py`: `PARSER_VERSION = "0.3.1"`.

`recparser/round.py`: no change is required to the `read_rays` call (it already passes `st.positions`); confirm `st.positions` carries `PlayerPositions` with the new `pawn` field on the success path, and is `[]` on the lenient positions-failure path (then `pawn_to_user` is empty and every bullet falls to geometry, which is correct).

- [ ] **Step 4: Run the whole suite**

Run: `venv\Scripts\python -m pytest -q`
Expected: all PASS. Update any existing test that asserted a `shotRays` attribution was exactly `"geometric"` on a stream that now also carries an ownership record; do not weaken assertions on streams with no ownership record.

- [ ] **Step 5: Smoke on the real sample**

Run a lenient parse of the Border sample and confirm `_census.shotRays.linkCensus.mapped` is positive and `attributedByHandle` is greater than zero, with `attribution == "handle"` present in `shotRays`. Record the counts in the task report.

- [ ] **Step 6: Commit**

```bash
git add recparser/rays.py recparser/__init__.py tests/test_rays.py
git commit -m "rays: attribute shooters link-first with geometric fallback; PARSER_VERSION 0.3.1"
```

---

### Task 4: Ground-truth and corpus integration tests

**Files:**
- Modify: `tests/test_rays_integration.py`

**Interfaces:**
- Consumes: `parse_round(path, strict=False)`.

- [ ] **Step 1: Write the tests**

Add to `tests/test_rays_integration.py` (the Oregon `OREGON` fixture and `_round` helper already exist there):

```python
@skip
def test_oregon_bullets_still_attributed_to_the_recorder():
    for n in (1, 2, 3):
        rays = _round(n)["shotRays"]
        assert all(r["shooter"] == RECORDER for r in rays), n
        # every attribution is one of the two allowed methods
        assert all(r["attribution"] in ("handle", "geometric") for r in rays), n


@skip
def test_oregon_link_covers_the_recorder():
    # the solo round has one weapon channel; the link should map it and
    # attribute at least some bullets by handle
    c = _round(1)["_census"]["shotRays"]
    assert c["linkCensus"]["mapped"] >= 1
    assert c["attributedByHandle"] >= 1
```

Ranked coverage is asserted through the invariants eval (Task 5), not here, because the pinned ranked round has no hand-written ground truth for individual shooters.

- [ ] **Step 2: Run**

Run: `venv\Scripts\python -m pytest tests/test_rays_integration.py -v`
Expected: PASS (or SKIP if the recording is absent; it is present in `Saved GT Matches`). A drop below the recorder attribution is a real regression: stop and report, do not weaken the assertion.

- [ ] **Step 3: Commit**

```bash
git add tests/test_rays_integration.py
git commit -m "tests: shotRays link attribution against the Oregon ground truth"
```

---

### Task 5: Invariants eval, metrics, floors

**Files:**
- Modify: `eval/invariants.py` (`check_shot_rays`)
- Modify: `eval/metrics.py` (`METRIC_NAMES`, `round_metrics`)
- Modify: `eval/invariant-floors.json`
- Modify: `tests/test_invariants_rays.py`, `tests/test_metrics.py`

**Interfaces:**
- Produces: Tier 1 names `ray.bad-attribution`, `ray.bad-unknown-reason`, `ray.handle-without-shooter`; Tier 2 metrics `rayAttribution` (re-seeded up) and new `rayHandleShare`.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_invariants_rays.py` (its `_ray` and `_round` helpers exist):

```python
def test_attribution_must_be_a_known_method():
    names = [n for n, _ in check_shot_rays(_round([_ray(attribution="magic")]))]
    assert names == ["ray.bad-attribution"]


def test_unknown_reason_must_be_allowed():
    names = [n for n, _ in check_shot_rays(_round([_ray(shooter=None, shooterUnknownReason="because")]))]
    assert names == ["ray.bad-unknown-reason"]


def test_handle_attribution_requires_a_shooter():
    names = [n for n, _ in check_shot_rays(_round([_ray(shooter=None, attribution="handle",
                                                        shooterUnknownReason=None)]))]
    assert "ray.handle-without-shooter" in names


def test_handle_and_unnamed_owner_are_allowed():
    assert check_shot_rays(_round([_ray(attribution="handle", shooter="A")])) == []
    assert check_shot_rays(_round([_ray(shooter=None, attribution="geometric",
                                        shooterUnknownReason="unnamed_owner")])) == []
```

Add to `tests/test_metrics.py`:

```python
def test_ray_handle_share_counts_link_attributions():
    rd = {"shotRays": [
        {"shooter": "A", "attribution": "handle", "shotIndex": None},
        {"shooter": "B", "attribution": "geometric", "shotIndex": None},
        {"shooter": None, "attribution": "geometric", "shotIndex": None}]}
    m = round_metrics(rd)
    assert m["rayAttribution"] == (2, 3)
    assert m["rayHandleShare"] == (1, 2)   # 1 handle of 2 attributed rays
```

- [ ] **Step 2: Run to verify failure**

Run: `venv\Scripts\python -m pytest tests/test_invariants_rays.py tests/test_metrics.py -v -k "attribution or reason or handle or share"`
Expected: FAIL

- [ ] **Step 3: Implement**

In `eval/invariants.py`, extend `check_shot_rays` (add the allowed sets at module scope):

```python
RAY_ATTRIBUTIONS = ("handle", "geometric")
RAY_REASONS = (None, "no_trace_match", "ambiguous_origin", "unnamed_owner")
```

Inside the per-ray loop of `check_shot_rays` add:

```python
        if r.get("attribution") not in RAY_ATTRIBUTIONS:
            out.append(("ray.bad-attribution", f"ray {i} attribution {r.get('attribution')!r}"))
        if r.get("shooterUnknownReason") not in RAY_REASONS:
            out.append(("ray.bad-unknown-reason", f"ray {i} reason {r.get('shooterUnknownReason')!r}"))
        if r.get("attribution") == "handle" and not r.get("shooter"):
            out.append(("ray.handle-without-shooter", f"ray {i} handle attribution with no shooter"))
```

In `eval/metrics.py`, add `"rayHandleShare"` to `METRIC_NAMES`, and in `round_metrics`:

```python
    attributed = [r for r in rays if r.get("shooter")]
    ...
        "rayHandleShare": (sum(1 for r in attributed if r.get("attribution") == "handle"),
                           len(attributed)),
```

- [ ] **Step 4: Run the unit tests**

Run: `venv\Scripts\python -m pytest tests/test_invariants_rays.py tests/test_metrics.py tests/test_invariant_gate.py -v`
Expected: all PASS

- [ ] **Step 5: Seed the floors with a measured run**

Run: `venv\Scripts\python eval/run_eval_invariants.py`
Expected: it fails only with "metric rayHandleShare has no floor" while every existing metric is at or above its floor (Tier 1 clean, including the three new `ray.*` checks). If any `ray.*` violation appears, it is a parser defect: fix `rays.py`, never add to `knownViolations`.

Then edit `eval/invariant-floors.json`: set `recordedOn` to `2026-08-25`, raise `rayAttribution` to the new measured value (it should rise; a floor is a minimum so this is allowed and expected), and add `rayHandleShare` at its measured value. Re-run; expected PASS, exit 0. If `rayAttribution` did NOT rise, stop and report: the link was expected to add coverage.

- [ ] **Step 6: Commit**

```bash
git add eval/invariants.py eval/metrics.py eval/invariant-floors.json tests/test_invariants_rays.py tests/test_metrics.py
git commit -m "eval: Tier 1 attribution-method checks and the rayHandleShare metric"
```

---

### Task 6: Docs and both gates

**Files:**
- Modify: `README.md`, `CHANGELOG.md`, `CLAUDE.md` (roadmap row)

- [ ] **Step 1: CHANGELOG**

Insert at the top of `## Unreleased`:

```markdown
### shotRays shooter from the file's ownership link (2026-08-25, issue #28)

`PARSER_VERSION` 0.3.1.

`shotRays[].shooter` now comes from the weapon-to-pawn ownership link the file
carries (the ray channel's `607385fe f0140101` record, findings session 5),
falling back to the geometric method only when the link cannot name the shooter.
`attribution` gains the value `"handle"`; `shooterUnknownReason` gains
`"unnamed_owner"` for a bullet whose owning pawn the parser could not name
(issue #37). No field was renamed or removed. Spec:
`docs/specs/2026-08-25-ownership-link-attribution-design.md`.

The link is exact where it resolves and covers shooters the geometric method
left blank. The remaining limit is pawn to player naming (issue #37), now the
sole bottleneck for named-shooter coverage.

**Gates.** Invariants: Tier 1 clean including three new attribution-method
checks; `rayAttribution` re-seeded upward to X.XX%, new `rayHandleShare` Y.YY%.
Parity harness unchanged at net 100.0%.
```

Fill `X.XX` and `Y.YY` from Task 5's run.

- [ ] **Step 2: README**

Update the "Shot rays (novel)" bullet to note that the shooter comes from the file's ownership link where available, geometric fallback otherwise.

- [ ] **Step 3: CLAUDE.md roadmap row**

In the phase 5 row, append after the existing shotRays sentence: "Issue #28 shooter ownership decoded 2026-08-25 (0.3.1): the ray channel's `f0140101` record links each weapon entity to its owner pawn, so `shotRays[].shooter` is a file-exact decode with geometric fallback; pawn to player naming (issue #37) is the remaining limit."

- [ ] **Step 4: Run both gates and the suite**

Run:
```
venv\Scripts\python -m pytest -q
venv\Scripts\python eval/run_eval_invariants.py
venv\Scripts\python eval/run_eval.py
```
Expected: all tests pass; invariants exit 0 with every metric at or above floor; parity net 100.0% exit 0. Paste both gate summaries into the task report.

- [ ] **Step 5: Commit**

```bash
git add README.md CHANGELOG.md CLAUDE.md
git commit -m "docs: record the ownership-link attribution in changelog, README and roadmap"
```

---

## Self-review

Spec coverage: ownership map decoder (Task 1), pawn exposure (Task 2), link-first attribution plus enums, `unnamed_owner`, version (Task 3), ground-truth tests (Task 4), Tier 1 method checks and Tier 2 metrics with re-seed (Task 5), docs and both gates (Task 6). The spec's "recorded, not built" items (issue #37, the record's other fields, hits/shots) are documentation only, covered by the findings and changelog. Names consistent across tasks: `build_ownership_map`, `OWNER_SUBTAG`, `OWNER_PAWN_AT`, `OWNER_RAY_AT`, `UNNAMED_OWNER`, `PlayerPositions.pawn`, `attributed_by_handle/geometry`, `link_records/mapped/short_records/form_lengths`, `rayHandleShare`, `ray.bad-attribution`, `ray.bad-unknown-reason`, `ray.handle-without-shooter`. The pawn-to-username plumbing uses the preferred spec option (a `pawn` field on `PlayerPositions`, not the fallback recompute).
