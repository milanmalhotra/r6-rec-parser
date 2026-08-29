# Lean-Left Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `positions.players[].leanLeft`, a dense per-tick boolean marking a held left lean, decoded from the per-tick `BMA` bone-record quaternion, and ship it as `PARSER_VERSION` 0.4.2 with both gates green.

**Architecture:** One new pass, `extract_lean`, in `recparser/positions.py`: for each pawn's per-tick `BMA`-tagged movement record, read one float32 component 30 bytes after the tag, and flag `abs(value) > 0.40`. A private hold-duration filter rewrites that raw per-tick stream so only runs sustained at least 900 ms stay `True` (shorter runs are camera-motion noise, findings s12). `read_positions` wires the result into a new `PlayerPositions.lean_left` field; `serialize.py` emits it as `leanLeft`. A new Tier 1 invariant checks the field's shape; a real-recording integration test checks it against the ground-truth action log; a corpus-wide sanity script checks the false-positive rate is low outside this one recording before shipping.

**Tech Stack:** Python 3.14 stdlib only, pytest (dev). Run everything via `venv\Scripts\python`.

**Spec:** `docs/specs/2026-08-28-lean-left-offset-design.md` (issue #43). Full signal derivation, including the false start and its root cause, is in `docs/research/phase-3-findings.md` session 12.

## Global Constraints

- Zero runtime dependencies. Do not add packages.
- Never commit `.rec` files or decompressed streams. Integration tests `skipif` when the real match folder is absent.
- Constants named exactly as the spec and findings s12: `BMA_TAG = bytes.fromhex("020070889858")`, `LEAN_LEFT_OFFSET = 30`, `LEAN_LEFT_THRESHOLD = 0.40`, `LEAN_LEFT_MIN_HOLD_MS = 900`.
- Output field named exactly `leanLeft`: a list of `[t, bool]` pairs, `t` countdown seconds (matching `trace`/`yaw`'s existing convention), dense (one entry per tick this player's `BMA` record is present, not sparse-on-change like `yaw`).
- `leanLeft: false` means "not confirmed leaning left" - it does NOT mean centered. It covers both center and lean-right, which look identical in this data today. Every place this field is documented (docstring, changelog) must say so.
- No numeric lateral-offset-in-meters field. The signal is a rotation quaternion component, not a stored distance; do not fabricate a meters conversion.
- No new Tier 2 floor in this plan. The spec explicitly defers it pending broader-corpus validation (Task 4); shipping is gated on Tier 1 structural checks only.
- `PARSER_VERSION` becomes `"0.4.2"`.
- Never lower a Tier 2 floor and never raise a `knownViolations` count. Never run `eval/generate_dissect_triage.py --force`.
- Comments: short, about the code, no issue numbers, no history. American English, no dashes as sentence punctuation, no emoji.
- Commit on this feature branch (`research/lean-left-offset`) after each task; no Claude attribution trailers in commit messages.
- Test command: `venv\Scripts\python -m pytest tests -q` (bash: `venv/Scripts/python -m pytest tests -q`).

---

### Task 1: `extract_lean` - detection and hold-duration filter

**Files:**
- Modify: `recparser/positions.py` (add constants and `extract_lean` after `extract_traces`, before `DEATH_TOLERANCE_S`)
- Modify: `tests/_stream_builders.py` (add `_bma_payload`)
- Test: `tests/test_positions.py`

**Interfaces:**
- Produces: `extract_lean(stream: bytes, groups, pawns: list[bytes], bridge: TimeBridge) -> dict[bytes, list[tuple[float, bool]]]`. Keys are every pawn in `pawns` (empty list if none found, matching `extract_traces`'s `pos`/`yaw` dicts). Values are `(ms, bool)` in descending-ms (chronological) order, already hold-filtered - this is the final signal, not a raw stream a caller needs to post-process.

- [ ] **Step 1: Write the failing tests**

Add to `tests/_stream_builders.py`, after `_pos_payload`:

```python
BMA_TAG = bytes.fromhex("020070889858")


def _bma_payload(value: float, offset: int = 30) -> bytes:
    """A per-tick BMA bone-record payload (findings s5, s12) with a
    controllable float `offset` bytes after the tag."""
    body = bytearray(max(offset + 4, 40))
    struct.pack_into("<f", body, offset, value)
    return BMA_TAG + bytes(body)
```

Add to `tests/test_positions.py`, after the existing `extract_traces` tests (find `test_unknown_tags_and_foreign_handles_ignored` and insert after it):

```python
from _stream_builders import _bma_payload
from recparser.positions import (
    LEAN_LEFT_MIN_HOLD_MS, LEAN_LEFT_THRESHOLD, extract_lean,
)

ABOVE_THRESHOLD = LEAN_LEFT_THRESHOLD + 0.20   # a held-lean-shaped sample
BELOW_THRESHOLD = LEAN_LEFT_THRESHOLD - 0.30   # a centered/lean-right-shaped sample


def _lean_stream(flags: list[bool], gap_ms: float = 500.0):
    """One BMA-tagged record per flag, `gap_ms` apart. At the default gap
    and LEAN_LEFT_MIN_HOLD_MS, 3 consecutive True flags span 2*gap_ms - over
    the minimum when gap_ms=500 - while 2 span only gap_ms, under it."""
    parts = []
    for i, flag in enumerate(flags):
        v = ABOVE_THRESHOLD if flag else BELOW_THRESHOLD
        parts.append(_rec(PAWN, _bma_payload(v)))
        parts.append(_tail(100 + i))
    stream = b"".join(parts)
    n = max(len(flags) - 1, 1)
    bridge = TimeBridge([(100, 10000.0), (100 + n, 10000.0 - n * gap_ms)])
    return stream, bridge


def test_extract_lean_keeps_a_hold_that_reaches_the_minimum_duration():
    assert 2 * 500.0 >= LEAN_LEFT_MIN_HOLD_MS  # sanity: this stream's span qualifies
    stream, bridge = _lean_stream([True, True, True])  # spans 2*500=1000ms
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert [flag for _, flag in lean[PAWN]] == [True, True, True]


def test_extract_lean_drops_a_blip_under_the_minimum_duration():
    assert 500.0 < LEAN_LEFT_MIN_HOLD_MS  # sanity: this stream's span does not qualify
    stream, bridge = _lean_stream([True, True])  # spans 1*500=500ms
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert [flag for _, flag in lean[PAWN]] == [False, False]


def test_extract_lean_held_run_surrounded_by_centered_ticks():
    stream, bridge = _lean_stream([False, True, True, True, False])
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert [flag for _, flag in lean[PAWN]] == [False, True, True, True, False]


def test_extract_lean_sign_flip_mid_hold_does_not_break_it():
    # q and -q are the same rotation (findings s12); a hold that flips sign
    # partway through must still read True throughout once it is sustained
    gap_ms = 500.0
    stream = (_rec(PAWN, _bma_payload(ABOVE_THRESHOLD)) + _tail(100)
              + _rec(PAWN, _bma_payload(-ABOVE_THRESHOLD)) + _tail(101)
              + _rec(PAWN, _bma_payload(ABOVE_THRESHOLD)) + _tail(102))
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 10000.0), (102, 10000.0 - 2 * gap_ms)])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert [flag for _, flag in lean[PAWN]] == [True, True, True]


def test_extract_lean_records_without_the_bma_tag_are_ignored():
    stream = _rec(PAWN, FC_UPDATE + b"\x30\x06" + b"\x00" * 40) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 10000.0), (200, 9000.0)])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert lean[PAWN] == []


def test_extract_lean_foreign_handle_ignored():
    other = b"\x55\x66\x00\xf0"
    stream = _rec(other, _bma_payload(ABOVE_THRESHOLD)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 10000.0), (200, 9000.0)])
    lean = extract_lean(stream, groups, [PAWN], bridge)
    assert lean[PAWN] == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_positions.py -k extract_lean -v`
Expected: FAIL with `ImportError: cannot import name 'extract_lean'` (or `BMA_TAG`, `LEAN_LEFT_OFFSET`, etc.).

- [ ] **Step 3: Implement**

Add to `recparser/positions.py`, right after `extract_traces` returns (before `DEATH_TOLERANCE_S`):

```python
# One component of a quaternion-shaped 4-float region (roughly +15 to +87)
# following each per-tick BMA bone-record hit (findings s5, s12). Holds a
# stable baseline while centered or leaning right, and a different stable
# value throughout a held left lean; apparent mid-hold sign flips are the
# quaternion double-cover property (q and -q are the same rotation), not a
# third state, so the detector uses abs(value).
BMA_TAG = bytes.fromhex("020070889858")
LEAN_LEFT_OFFSET = 30
LEAN_LEFT_THRESHOLD = 0.40    # baseline ~0.32, held lean-left ~0.48-0.60
LEAN_LEFT_MIN_HOLD_MS = 900   # noise blips run <500ms; every real hold >=2878ms (findings s12)


def _filter_lean_holds(ticks: list) -> list:
    """Rewrites a raw (ms, bool) stream (descending ms, chronological) so
    only True runs lasting at least LEAN_LEFT_MIN_HOLD_MS stay True; shorter
    runs are ordinary camera-motion noise (findings s12). Uses full
    hindsight - a qualifying run is marked True for its entire span, not
    just the tail after the minimum is reached, since this is a batch
    decode, not a live filter."""
    out = []
    i, n = 0, len(ticks)
    while i < n:
        ms, flag = ticks[i]
        if not flag:
            out.append((ms, False))
            i += 1
            continue
        j = i
        while j < n and ticks[j][1]:
            j += 1
        held = ticks[i][0] - ticks[j - 1][0] >= LEAN_LEFT_MIN_HOLD_MS
        out.extend((ticks[k][0], held) for k in range(i, j))
        i = j
    return out


def extract_lean(stream: bytes, groups, pawns: list[bytes],
                 bridge: TimeBridge) -> dict[bytes, list]:
    """Per-pawn left-lean stream, (ms, bool), already hold-filtered. The BMA
    tag's own offset within a record varies by record length (findings
    s12), so it is found fresh per record, never assumed fixed."""
    raw: dict[bytes, list] = {h: [] for h in pawns}
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            h = rec.handle
            if h not in raw or rec.length < LEAN_LEFT_OFFSET + 4:
                continue
            p = stream[rec.payload_start:rec.payload_start + rec.length]
            bma_off = p.find(BMA_TAG)
            if bma_off == -1:
                continue
            off = bma_off + LEAN_LEFT_OFFSET
            if off + 4 > len(p):
                continue
            v = struct.unpack_from("<f", p, off)[0]
            if not math.isfinite(v):
                continue
            raw[h].append((ms, abs(v) > LEAN_LEFT_THRESHOLD))
    return {h: _filter_lean_holds(ticks) for h, ticks in raw.items()}
```

- [ ] **Step 4: Run the tests**

Run: `venv/Scripts/python -m pytest tests/test_positions.py -k extract_lean -v`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/_stream_builders.py tests/test_positions.py
git commit -m "positions: decode the left-lean signal from the BMA bone record"
```

---

### Task 2: Wire into `read_positions`, the serializer, and bump the version

**Files:**
- Modify: `recparser/positions.py` (`PlayerPositions`, `read_positions`)
- Modify: `recparser/serialize.py` (`_player_positions_to_dict`)
- Modify: `recparser/__init__.py` (`PARSER_VERSION`)
- Modify: `tests/test_serialize_positions.py` (existing exact-dict test needs the new key)
- Modify: `tests/test_rays.py`, `tests/test_scaffold.py`, `tests/test_match.py` (version-string bumps)
- Test: `tests/test_positions.py`

**Interfaces:**
- Consumes: `extract_lean` from Task 1.
- Produces: `PlayerPositions.lean_left: list` (default `[]`); serialized key `"leanLeft"`.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_positions.py`, near the other `read_positions` tests (search for `def test_read_positions` to find a good neighbor):

```python
def test_read_positions_includes_lean_left():
    # Reuses the existing single-pawn round-stream builder with an extra
    # BMA-tagged record injected via extra_per_tick, sustained the whole
    # 600-tick stream (3000 ms at the builder's 5-tick/25ms-ish cadence -
    # well over LEAN_LEFT_MIN_HOLD_MS).
    extra = _rec(PAWN_V, _bma_payload(0.60))
    stream = _build_round_stream(extra_per_tick=extra)
    header = _round_header()
    pp = read_positions(stream, header, [], strict=False, errors=[])
    victim = next(p for p in pp if p.username == "alice")
    assert victim.lean_left
    assert all(flag for _, flag in victim.lean_left)
```

Add to `tests/test_serialize_positions.py`, updating the existing exact-dict assertions:

```python
def test_round_dict_contains_positions_key():
    st = RoundState(header=Header())
    st.positions = [PlayerPositions(
        username="alice", attribution="binding",
        trace=[(180.0, 95.88, -62.24, 4.2)],
        yaw=[(179.5, 88.0)],
        death={"timeSecs": 160.0, "x": 93.99, "y": -60.0, "z": 4.2},
        lean_left=[(180.0, True)])]
    d = round_to_dict(st, census_d={}, errors=[])
    assert d["positions"] == {"players": [{
        "username": "alice", "attribution": "binding",
        "trace": [[180.0, 95.88, -62.24, 4.2]],
        "yaw": [[179.5, 88.0]],
        "death": {"timeSecs": 160.0, "x": 93.99, "y": -60.0, "z": 4.2},
        "leanLeft": [[180.0, True]],
    }]}
```

`test_positions_default_empty` and `test_parse_functions_accept_sample_hz` are unaffected and need no change.

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_positions.py::test_read_positions_includes_lean_left tests/test_serialize_positions.py -v`
Expected: `test_read_positions_includes_lean_left` fails with `AttributeError: 'PlayerPositions' object has no attribute 'lean_left'`; `test_round_dict_contains_positions_key` fails on the `lean_left=` keyword and then on the missing `"leanLeft"` key once that is fixed.

- [ ] **Step 3: Implement**

In `recparser/positions.py`, add `field` to the existing `dataclasses` import:

```python
from dataclasses import dataclass, field
```

Add `lean_left` to `PlayerPositions`:

```python
@dataclass
class PlayerPositions:
    username: str
    attribution: str      # "binding" | "death-time" | "elimination"
    trace: list           # [(t, x, y, z)] countdown seconds, cm-rounded
    yaw: list             # [(t, deg)] sparse - fires only while turning
                           # (b802, non-sprint) or while the camera moves
                           # during a sprint (b803's tail quaternion,
                           # findings s10) - still silent whenever facing is
                           # genuinely held, sprint or not; hold last value
                           # across a gap, never interpolate one
    death: dict | None    # {"timeSecs", "x", "y", "z"} or None
    pawn: bytes = b""     # this player's pawn movement handle (for the ownership link)
    lean_left: list = field(default_factory=list)
                           # [(t, bool)] dense, one entry per tick a BMA
                           # record is present - NOT sparse like yaw. False
                           # means "not confirmed leaning left"; it does not
                           # mean centered, since lean-right is undecoded
                           # and looks identical to center (findings s12).
```

In `read_positions`, call `extract_lean` alongside `extract_traces` and thread the result through the per-player loop:

```python
    pos, yaw = extract_traces(stream, groups, census.pawns, bridge)
```

becomes:

```python
    pos, yaw = extract_traces(stream, groups, census.pawns, bridge)
    lean = extract_lean(stream, groups, census.pawns, bridge)
```

and in the `for h in real_pawns:` loop, after the `yaw_s = ...` line, add:

```python
        lean_s = [(round(ms / 1000.0, 3), flag) for ms, flag in lean[h]]
```

then add `lean_left=lean_s` to the `PlayerPositions(...)` constructor call.

In `recparser/serialize.py`, `_player_positions_to_dict`:

```python
def _player_positions_to_dict(pp: PlayerPositions) -> dict:
    return {
        "username": pp.username,
        "attribution": pp.attribution,
        "trace": [list(e) for e in pp.trace],
        "yaw": [list(e) for e in pp.yaw],
        "death": pp.death,
        "leanLeft": [list(e) for e in pp.lean_left],
    }
```

In `recparser/__init__.py`:

```python
PARSER_VERSION = "0.4.2"
```

Update the three version-string assertions:
- `tests/test_rays.py`: `test_version_is_0_4_1` -> rename to `test_version_is_0_4_2`, assert `"0.4.2"`.
- `tests/test_scaffold.py`: `test_version_string` body asserts `"0.4.2"`.
- `tests/test_match.py`: `test_parse_match_real_folder` asserts `d["parserVersion"] == "0.4.2"`.

- [ ] **Step 4: Run the tests**

Run: `venv/Scripts/python -m pytest tests/test_positions.py tests/test_serialize_positions.py tests/test_rays.py tests/test_scaffold.py tests/test_match.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py recparser/serialize.py recparser/__init__.py tests/test_positions.py tests/test_serialize_positions.py tests/test_rays.py tests/test_scaffold.py tests/test_match.py
git commit -m "positions: ship leanLeft on positions.players[], PARSER_VERSION 0.4.2"
```

---

### Task 3: Tier 1 invariant for `leanLeft`

**Files:**
- Modify: `eval/invariants.py` (new `check_positions_lean`, add to `ALL_CHECKS`)
- Test: `tests/test_invariants_lean.py`

**Interfaces:**
- Consumes: a round dict's `positions.players[].leanLeft`.
- Produces: `check_positions_lean(round_d: dict) -> list[tuple[str, str]]`, registered in `eval.invariants.ALL_CHECKS`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_invariants_lean.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from invariants import ALL_CHECKS, check_positions_lean  # noqa: E402


def _round(players):
    return {"positions": {"players": players}}


def _player(lean_left, username="alice"):
    return {"username": username, "leanLeft": lean_left}


def test_check_is_registered():
    assert check_positions_lean in ALL_CHECKS


def test_clean_lean_passes():
    assert check_positions_lean(_round([_player([[180.0, True], [179.5, False]])])) == []


def test_missing_key_passes():
    assert check_positions_lean({}) == []


def test_missing_lean_left_key_passes():
    assert check_positions_lean(_round([{"username": "alice"}])) == []


def test_bad_entry_shape_is_flagged():
    names = [n for n, _ in check_positions_lean(_round([_player([[180.0]])]))]
    assert names == ["lean.bad-shape"]


def test_non_bool_flag_is_flagged():
    names = [n for n, _ in check_positions_lean(_round([_player([[180.0, "yes"]])]))]
    assert names == ["lean.bad-type"]


def test_unsorted_entries_are_flagged():
    names = [n for n, _ in check_positions_lean(
        _round([_player([[179.0, False], [180.0, True]])]))]
    assert names == ["lean.unsorted"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_invariants_lean.py -v`
Expected: FAIL with `ImportError: cannot import name 'check_positions_lean'`.

- [ ] **Step 3: Implement**

Add to `eval/invariants.py`, after `check_shot_rays`:

```python
def check_positions_lean(round_d: dict) -> list[tuple[str, str]]:
    """Structural sanity of positions.players[].leanLeft."""
    out: list[tuple[str, str]] = []
    for p in (round_d.get("positions") or {}).get("players", []):
        lean = p.get("leanLeft") or []
        prev_t = None
        for i, e in enumerate(lean):
            if not (isinstance(e, list) and len(e) == 2):
                out.append(("lean.bad-shape", f"{p.get('username')} entry {i}: {e!r}"))
                continue
            t, flag = e
            if not isinstance(flag, bool):
                out.append(("lean.bad-type", f"{p.get('username')} entry {i} flag {flag!r}"))
            if prev_t is not None and t > prev_t:
                out.append(("lean.unsorted", f"{p.get('username')} entry {i} at t={t} follows t={prev_t}"))
            prev_t = t
    return out
```

Add `check_positions_lean` to `ALL_CHECKS`:

```python
ALL_CHECKS = (
    check_referential_integrity,
    check_loadout_uniqueness,
    check_death_uniqueness,
    check_team_consistency,
    check_shot_kill_agreement,
    check_shot_rays,
    check_positions_lean,
)
```

- [ ] **Step 4: Run the tests**

Run: `venv/Scripts/python -m pytest tests/test_invariants_lean.py -v`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add eval/invariants.py tests/test_invariants_lean.py
git commit -m "eval: Tier 1 structural check for leanLeft"
```

---

### Task 4: Ground-truth integration test and corpus-wide sanity check

**Outcome (2026-08-28, findings s13 and s14):** the corpus check stopped this
task at 62.8%. The cause was the detector, not the corpus: a single
quaternion component is shared by other poses. Session 14 replaced it with
angular distance from the full lean-left pose quaternion at `BMA` + 22
(`LEAN_QUAT_OFFSET`, `LEAN_LEFT_POSE`, `LEAN_POSE_MAX_DEG`), which clears
every frozen-pose false positive. The 15% rule below is withdrawn: the
remaining high-fraction pawn-rounds are repeated multi-second stationary
holds at the exact lean pose (anchoring play), and the controlled recordings
are the false-positive evidence, not a fraction. The integration test in
Step 1 passes against the pose detector unchanged.

**Superseded (2026-08-28, findings s15):** the lean-right hunt found a
signed float (12 bytes before anchor `b7f1e0ca 00000000 24eac4db`) that
carries both sides with no ramp. The shipped field is `lean` with side
`-1`/`0`/`1`, not `leanLeft`; the pose detector, hold filter and the
one-sided contract in Tasks 1 to 3 were replaced before release. See the
spec's superseding section and CHANGELOG 0.4.2.


**Files:**
- Modify: `tests/test_positions_integration.py`
- Create: `tools/research/scratch_lean_corpus_check.py`
- Filesystem: none (the recording is already in `Saved GT Matches`, backed up per the roadmap)

**Interfaces:**
- Consumes: `parse_round` output's `positions.players[].leanLeft`; the `_find` helper already in `tests/test_positions_integration.py`.

- [ ] **Step 1: Write the integration test**

Add to `tests/test_positions_integration.py`, after the existing `S1`/`S4`/`S5` block:

```python
S2 = _find("Match-2026-07-19_14-24-49-8216")


@pytest.mark.skipif(S2 is None, reason="session-2 controlled recording absent")
def test_session2_lean_left_matches_the_logged_windows():
    # Ground truth: docs/research/phase-3-findings.md session 2's action
    # log, three lean-LEFT windows (game-clock mm:ss, counting down).
    # Findings s12 measured these as sustained True runs of 5865ms,
    # 2878ms and 6418ms against the shipped detector.
    rd = parse_round(_rec(S2, 1), strict=False)
    pp = next(p for p in rd["positions"]["players"] if p["username"] == "GreasyJam")
    lean = pp["leanLeft"]

    def mmss_to_s(s: str) -> float:
        m, sec = s.split(":")
        return int(m) * 60 + int(sec)

    windows = [("28:33", "28:27"), ("28:19", "28:16"), ("28:12", "28:08")]
    for hi, lo in windows:
        in_window = [flag for t, flag in lean if mmss_to_s(lo) <= t <= mmss_to_s(hi)]
        assert in_window, f"no leanLeft ticks logged in window {hi}-{lo}"
        # allow the ~1s ramp at each edge; require the middle to be held True
        mid = in_window[len(in_window) // 4: -max(len(in_window) // 4, 1)]
        assert all(mid), f"window {hi}-{lo} not held True through its middle: {mid}"

    # a window with no lean-left action logged (center, 28:27-28:25) must
    # never read True
    center = [flag for t, flag in lean if mmss_to_s("28:25") <= t <= mmss_to_s("28:27")]
    assert center and not any(center), f"false positive in a known-center window: {center}"
```

- [ ] **Step 2: Run the integration test**

Run: `venv/Scripts/python -m pytest tests/test_positions_integration.py::test_session2_lean_left_matches_the_logged_windows -v`
Expected: pass (not skipped on this machine, since `Match-2026-07-19_14-24-49-8216` is already in `Saved GT Matches`).

- [ ] **Step 3: Write and run the corpus-wide sanity check**

Create `tools/research/scratch_lean_corpus_check.py`:

```python
"""Scratch: corpus-wide sanity check for leanLeft before shipping broadly
(spec docs/specs/2026-08-28-lean-left-offset-design.md, "before shipping
broadly"). For every pinned match, per player per round, the fraction of
that player's leanLeft ticks that are True. A held lean is a deliberate,
occasional pose - a high fraction anywhere would mean the detector is
firing outside real lean contexts and needs more work before this ships
past the one validated recording.

Not committed as product code - throwaway research instrument, run with:
  venv\\Scripts\\python tools\\research\\scratch_lean_corpus_check.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.match import parse_match  # noqa: E402

ROOTS = [
    Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
    Path(r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"),
]


def main() -> int:
    rows = []
    for root in ROOTS:
        if not root.is_dir():
            continue
        for folder in sorted(root.iterdir()):
            if not folder.is_dir() or not folder.name.startswith("Match-"):
                continue
            try:
                result = parse_match(folder, strict=False)
            except Exception as exc:
                print(f"{folder.name}: PARSE ERROR {exc}", file=sys.stderr)
                continue
            for ri, r in enumerate(result.get("rounds", [])):
                for p in r.get("positions", {}).get("players", []):
                    lean = p.get("leanLeft") or []
                    if not lean:
                        continue
                    true_n = sum(1 for _, flag in lean if flag)
                    frac = true_n / len(lean)
                    rows.append((frac, folder.name, ri, p["username"], true_n, len(lean)))
    rows.sort(reverse=True)
    print(f"{len(rows)} player-rounds with leanLeft data; top 15 by True fraction:")
    for frac, match, ri, user, true_n, total in rows[:15]:
        print(f"  {frac:6.1%}  {match} r{ri} {user}  {true_n}/{total} ticks")


if __name__ == "__main__":
    sys.exit(main())
```

Run: `venv/Scripts/python tools/research/scratch_lean_corpus_check.py`

Read the top-15 output. Record the highest fraction seen in the Task 5 changelog entry. If the highest fraction exceeds 15%, stop: that is a plausible false-positive signal (a real held lean is an occasional tactical pose, not a large share of a round), and the detector needs more investigation before shipping - do not proceed to Task 5 without discussing this with the user. If every fraction is well under that, proceed.

- [ ] **Step 4: Run both gates**

Run: `venv/Scripts/python eval/run_eval_invariants.py`
Expected: `GATE PASSED`, zero Tier 1 violations, every existing Tier 2 floor still met (no new floor is added by this plan).

Run: `venv/Scripts/python eval/run_eval.py`
Expected: net 100.0% with 130 classified entries and 0 unexplained (this feature does not touch the ported subset).

- [ ] **Step 5: Commit**

```bash
git add tests/test_positions_integration.py tools/research/scratch_lean_corpus_check.py
git commit -m "tests: leanLeft ground truth on session 2, corpus-wide sanity check"
```

---

### Task 5: Findings, changelog, roadmap

**Files:**
- Modify: `docs/research/phase-3-findings.md` (append to session 12's "Outcome")
- Modify: `CHANGELOG.md` (new entry under `## Unreleased`, above the current top entry)
- Modify: `CLAUDE.md` (phase 3 roadmap row)

**Interfaces:** none (docs only).

- [ ] **Step 1: Update session 12's outcome in the findings doc**

In `docs/research/phase-3-findings.md`, session 12's "### Outcome" paragraph currently ends with "see `docs/specs/2026-08-28-lean-left-offset-design.md`." Append a sentence noting it shipped, filling in the corpus-check's measured maximum fraction from Task 4 Step 3:

```markdown
Shipped 2026-08-28 as `positions.players[].leanLeft`, `PARSER_VERSION`
0.4.2. Corpus-wide sanity check (`tools/research/scratch_lean_corpus_check.py`)
over the pinned corpus found a maximum True-tick fraction of <fraction>%
per player-round, well under the 15% concern threshold.
```

- [ ] **Step 2: Add the changelog entry**

Insert under `## Unreleased` in `CHANGELOG.md`, above the current top entry:

```markdown
### positions.players[].leanLeft: the first movement-state field (2026-08-28, issue #43)

`PARSER_VERSION` 0.4.2.

Each `positions.players[]` entry gains `leanLeft`, a dense per-tick
`[t, bool]` list (one entry per tick, unlike the sparse `yaw`/`trace`
convention) marking a held left lean. Decoded from one component of a
quaternion-shaped region in the per-tick `BMA` bone record, filtered to
holds of at least 900 ms to reject camera-motion noise (findings s12).
Nothing existing changed. Spec: `docs/specs/2026-08-28-lean-left-offset-design.md`.

**`leanLeft: false` does not mean centered.** Lean-right remains undecoded
and looks byte-identical to center in this data; `false` means "not
confirmed leaning left," covering both. A consumer that reads `false` as
"confirmed centered" will misrender every lean-right the same way the
originating Siege Coach investigation (issue #43, first-person camera
alignment) found.

**Ground truth.** Session 2's controlled recording: 3 logged lean-left
windows, 3 sustained detector holds (5865ms, 2878ms, 6418ms), zero false
positives elsewhere in the ~4.5-minute recording (walking, sprinting, ADS,
strafing, crouching, prone). Corpus-wide sanity check over the pinned
corpus: maximum True-tick fraction <fraction>% per player-round.

**Gates.** Invariants: Tier 1 clean with one new check (`lean.bad-shape`,
`lean.bad-type`, `lean.unsorted`); no new Tier 2 floor (deferred pending
wider-corpus validation beyond the one recording checked here, per the
spec). Parity: net 100.0%, 130 classified reference-bug entries, 0
unexplained.
```

- [ ] **Step 3: Update the roadmap row**

In `CLAUDE.md`, find the phase 3 roadmap row (status column ends "...movement states deferred)"). Replace `movement states deferred` with:

```
lean-left shipped 2026-08-28 as 0.4.2 (issue #43): positions.players[].leanLeft, a dense per-tick boolean re-derived independently from a quaternion in the per-tick BMA bone record (docs/research/phase-3-findings.md session 12); lean-right re-checked with a more thorough method and remains undecoded
```

- [ ] **Step 4: Run the full suite one last time**

Run: `venv/Scripts/python -m pytest tests -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add docs/research/phase-3-findings.md CHANGELOG.md CLAUDE.md
git commit -m "docs: record leanLeft in findings session 12, changelog 0.4.2 and roadmap"
```

---

### After the plan (main session, not a subagent)

- Report the shipped shape and the corpus-check numbers back to `siege-coach-ff` (issue #43's consumer side), so they can wire `leanLeft` into their camera math and decide how to handle the lean-right gap on their end.
- Decide with the user whether to merge this branch to master now or keep iterating, following `superpowers:finishing-a-development-branch`.
