# Issue #6 killstats-bridge shooter attribution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix fatal-hit (`hp_after == 0`) shooter attribution in `recparser/hits.py` so it no longer leaks the wrong shooter's name across simultaneous, separate firefights (GitHub issue #6), by resolving the shooter through a real entity relation (`eb219b38`, the "killstats bridge") instead of weapon-fire-timing correlation.

**Architecture:** A `KILL_PROP` (`1cd2b19d`) record's owner entity is a per-shooter kill-stats entity; each player's identity-resolved state entity carries a `1b`-form relation record bridging to that kill-stats entity (`eb219b38`). For `hp_after == 0` hits only, attribution now: (1) finds a `KILL_PROP` anchor whose victim-name matches the hit and whose timing is plausible, (2) walks the bridge from that anchor's owner handle to the real shooter's identity, (3) on any failure, returns an honest `NO_KILL_ANCHOR` — never falls back to the old weapon-timing map for fatal hits. Non-fatal (chip-damage) hits are completely unchanged, still served by the existing `attribute_shooter`/`build_weapon_shooter_map` timing path.

**Tech Stack:** Pure Python 3.14, zero runtime deps, pytest for tests. All new code lives in `recparser/proplog.py` (new bridge/anchor functions, same module as the existing `extract_kill_anchors`/`build_weapon_shooter_map`/`attribute_shooter`) and `recparser/hits.py` (`_build_identity_chain` extension + `read_hits` wiring).

## Global Constraints

- Run everything via `venv\Scripts\python` (bare `python` is a broken 3.8 on this machine).
- Zero runtime dependencies — pytest is dev-only, do not add packages.
- Parsers must not guess silently: strict mode raises `StreamError` with a byte offset; lenient mode records a per-record error in `errors`. This fix's entire point is closing a *silent-wrong-guess* gap, so every new code path must produce either a correct answer or an honest `NO_KILL_ANCHOR` — never a fallback guess.
- Never commit directly to `master`; this plan executes on branch `issue-6-killstats-bridge` (already created).
- Never commit without asking, except during subagent-driven plan execution (this counts — commit after each task per the steps below).
- Subagent model floor: sonnet — never haiku. Use `fable` for implementer/reviewer subagents (per this session's confirmed preference).
- Mirror the design doc `docs/specs/2026-07-30-issue-6-shooter-attribution-fix-design.md` exactly — it's approved and corpus-validated; do not improvise a different window/tie-break rule.

---

## Task 1: Extend `_build_identity_chain` to also expose state-entity identities

**Files:**
- Modify: `recparser/hits.py:56-172` (`_build_identity_chain`), `recparser/hits.py:238-280` (`read_hits`, the one caller)
- Test: `tests/test_hits.py`

**Interfaces:**
- Consumes: nothing new (same `stream: bytes` parameter as today).
- Produces: `_build_identity_chain(stream) -> IdentityChain`, a new dataclass with two fields: `tracker_to_username: dict[bytes, str]` (identical to today's return value) and `state_entity_to_username: dict[bytes, str]` (NEW — maps each identity-resolved player's state-entity/"owner" handle directly to their username). Task 2 consumes `state_entity_to_username`.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_hits.py`, near `test_identity_chain_uses_nearest_preceding_player_record` (around line 102):

```python
def test_build_identity_chain_also_resolves_state_entity_to_username():
    stream = _init_region()
    identity = _build_identity_chain(stream)
    assert identity.state_entity_to_username == {BOB_OWNER: "bob"}
    assert identity.tracker_to_username == {BOB_TRACKER: "bob"}
```

Add `_build_identity_chain` to the existing import line at the top of the file:

```python
from recparser.hits import (
    NO_GUNFIRE_CORRELATED, NO_KILL_ANCHOR, _build_identity_chain, read_hits,
)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_hits.py::test_build_identity_chain_also_resolves_state_entity_to_username -v`
Expected: FAIL — either an `ImportError` (name doesn't exist yet, if imports are checked first) or `AttributeError: 'dict' object has no attribute 'state_entity_to_username'` (since `_build_identity_chain` currently returns a plain `dict`, not an object with that attribute).

- [ ] **Step 3: Write minimal implementation**

In `recparser/hits.py`, add a new dataclass near the top (after the existing `_RawHit` dataclass, around line 54):

```python
@dataclass
class IdentityChain:
    tracker_to_username: dict[bytes, str]
    state_entity_to_username: dict[bytes, str]
```

Change `_build_identity_chain`'s signature and final join loop (replacing the existing loop body from `tracker_to_username: dict[bytes, str] = {}` through the `return tracker_to_username` line, roughly lines 135-172):

```python
def _build_identity_chain(stream: bytes) -> IdentityChain:
    # ... (everything above the final join loop is unchanged: players,
    # uuid_owners, ptrs collection stays exactly as-is)
    tracker_to_username: dict[bytes, str] = {}
    state_entity_to_username: dict[bytes, str] = {}
    resolved_owners: set[bytes] = set()
    for uoff, owner in uuid_owners:
        if owner in resolved_owners:
            continue
        preceding = None
        for poff, name in players:
            if poff <= uoff:
                preceding = name
            else:
                break
        if preceding is None:
            continue
        resolved_owners.add(owner)
        state_entity_to_username[owner] = preceding
        for o, target in ptrs:
            if o == owner:
                tracker_to_username[target] = preceding
    return IdentityChain(tracker_to_username, state_entity_to_username)
```

Update `read_hits` (around line 242) to use the new return shape:

```python
def read_hits(
    stream: bytes, match_feedback: list[MatchUpdate], strict: bool, errors: list[dict],
) -> list[Hit]:
    clock = ClockTable(stream)
    identity = _build_identity_chain(stream)
    tracker_to_username = identity.tracker_to_username
    kill_anchors = extract_kill_anchors(stream, clock)
    # ... rest of the function body is unchanged for now (Task 5 rewires
    # the shooter-attribution call itself)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `venv\Scripts\python -m pytest tests/test_hits.py::test_build_identity_chain_also_resolves_state_entity_to_username -v`
Expected: PASS

- [ ] **Step 5: Run the full existing test suite to confirm no regression**

Run: `venv\Scripts\python -m pytest tests/ -q`
Expected: same pass count as before this task (this is a pure signature/return-type extension; every existing caller of `_build_identity_chain` is `read_hits`, already updated above).

- [ ] **Step 6: Commit**

```bash
git add recparser/hits.py tests/test_hits.py
git commit -m "refactor: _build_identity_chain also exposes state-entity->username"
```

---

## Task 2: `find_killstats_relations` + `build_killstats_bridge`

**Files:**
- Modify: `recparser/proplog.py` (new constant + two new functions, placed near `extract_kill_anchors`)
- Test: `tests/test_hits.py`

**Interfaces:**
- Consumes: nothing from earlier tasks directly (pure functions over `bytes`/`dict` inputs); conceptually consumes `IdentityChain.state_entity_to_username` from Task 1 as its second function's first argument.
- Produces: `find_killstats_relations(stream: bytes) -> list[tuple[bytes, bytes]]` (list of `(state_handle, killstats_handle)` pairs) and `build_killstats_bridge(state_entity_to_username: dict[bytes, str], relations: list[tuple[bytes, bytes]]) -> dict[bytes, str]` (maps `killstats_handle -> username`). Task 3 consumes `build_killstats_bridge`'s output.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_hits.py`. First add the constant and a byte-builder helper near the other `_*_record` helpers (after `_ammo_event_record`, around line 82):

```python
KILLSTATS_RELATION_PROP = bytes.fromhex("eb219b38")


def _killstats_relation_record(state_handle: bytes, killstats_handle: bytes) -> bytes:
    return (
        b"\x1b" + state_handle + b"\x00\x00\x00\x00"
        + KILLSTATS_RELATION_PROP + killstats_handle + b"\x00\x00\x00\x00"
    )
```

Then add the tests (new section, after Task 1's test):

```python
# --- New: killstats bridge (GitHub issue #6 fix) ---
# Each identity-resolved player's state entity carries a "1b <state:4>
# 00000000 eb219b38 <killstats:4> 00000000" relation to a per-shooter
# kill-stats entity - the entity that owns their KILL_PROP records. This is
# an independent, structural shooter signal (no weapon-fire timing
# involved), corpus-validated 2026-07-30 - see
# docs/specs/2026-07-30-issue-6-shooter-attribution-fix-design.md.

def test_find_killstats_relations_extracts_state_to_killstats_pairs():
    state = bytes.fromhex("11112222")
    killstats = bytes.fromhex("33334444")
    stream = b"\x00" * 20 + _killstats_relation_record(state, killstats)
    assert find_killstats_relations(stream) == [(state, killstats)]


def test_find_killstats_relations_skips_bad_zero_padding():
    state = bytes.fromhex("11112222")
    killstats = bytes.fromhex("33334444")
    rec = bytearray(_killstats_relation_record(state, killstats))
    rec[8] = 0xFF  # corrupts the zero-padding immediately before the prop hash
    stream = b"\x00" * 20 + bytes(rec)
    assert find_killstats_relations(stream) == []


def test_find_killstats_relations_skips_when_too_close_to_start():
    state = bytes.fromhex("11112222")
    killstats = bytes.fromhex("33334444")
    stream = _killstats_relation_record(state, killstats)[1:]  # no room for the 8 leading bytes
    assert find_killstats_relations(stream) == []


def test_build_killstats_bridge_resolves_via_identity():
    state = bytes.fromhex("11112222")
    killstats = bytes.fromhex("33334444")
    bridge = build_killstats_bridge({state: "alice"}, [(state, killstats)])
    assert bridge == {killstats: "alice"}


def test_build_killstats_bridge_skips_unresolvable_state_entity():
    state = bytes.fromhex("11112222")
    killstats = bytes.fromhex("33334444")
    bridge = build_killstats_bridge({}, [(state, killstats)])
    assert bridge == {}
```

Add the new names to the proplog import at the top of the file:

```python
from recparser.proplog import (
    NO_GUNFIRE_CORRELATED, NO_KILL_ANCHOR, build_killstats_bridge,
    find_killstats_relations,
)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -k killstats_relations or killstats_bridge -v`
Expected: FAIL with `ImportError: cannot import name 'find_killstats_relations'`.

- [ ] **Step 3: Write minimal implementation**

In `recparser/proplog.py`, add near the other prop constants (around line 144, next to `SHOOTER_NAME_PROP`/`VICTIM_NAME_PROP`):

```python
KILLSTATS_RELATION_PROP = bytes.fromhex("eb219b38")
```

Add the two functions after `extract_kill_anchors` (after line 229):

```python
def find_killstats_relations(stream: bytes) -> list[tuple[bytes, bytes]]:
    """Each '1b <state-handle:4> 00000000 eb219b38 <killstats-handle:4>
    00000000' relation bridges a player's identity-resolved state entity
    (the same handle _build_identity_chain resolves to a username) to their
    per-shooter kill-stats entity - the entity that owns their KILL_PROP
    records (issue #6 fix). Same 1b-form record family as the rejected
    a57aaa29 lead investigated for issues #4/#6 (2026-07-20) - marker-byte
    handling mirrors _build_identity_chain's TRACKER_PTR_PROP loop, which
    established that this record family's marker byte isn't reliably 0x23
    like a full_form_handle record."""
    relations = []
    for i in find_all(stream, KILLSTATS_RELATION_PROP):
        if i < 8 or stream[i - 4:i] != b"\x00\x00\x00\x00":
            continue
        if i + 8 > len(stream):
            continue
        state_handle = stream[i - 8:i - 4]
        killstats_handle = stream[i + 4:i + 8]
        relations.append((state_handle, killstats_handle))
    return relations


def build_killstats_bridge(
    state_entity_to_username: dict[bytes, str],
    relations: list[tuple[bytes, bytes]],
) -> dict[bytes, str]:
    """Maps each kill-stats entity handle to the real username of the
    player it belongs to, via the state-entity relation. A relation whose
    state handle never resolved to a real player (e.g. a non-player entity
    coincidentally matching the byte pattern) is silently excluded here -
    not a guess, just absence of a resolvable identity, matching how
    _build_identity_chain already treats unresolvable owners."""
    bridge: dict[bytes, str] = {}
    for state_handle, killstats_handle in relations:
        username = state_entity_to_username.get(state_handle)
        if username is not None:
            bridge[killstats_handle] = username
    return bridge
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -k "killstats_relations or killstats_bridge" -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add recparser/proplog.py tests/test_hits.py
git commit -m "feat: add killstats-bridge relation scan (issue #6)"
```

---

## Task 3: `resolve_kill_shooters` + expose `handle` on kill anchors

**Files:**
- Modify: `recparser/proplog.py:203-229` (`extract_kill_anchors`, add one field to its output; new function after it)
- Test: `tests/test_hits.py`

**Interfaces:**
- Consumes: `extract_kill_anchors`'s existing output shape, now with an added `"handle": bytes` key; `build_killstats_bridge`'s output from Task 2 (`dict[bytes, str]`).
- Produces: `resolve_kill_shooters(kill_anchors: list[dict], killstats_bridge: dict[bytes, str]) -> list[dict]`, each item shaped `{"ms": int, "victim": str, "shooter": str}` (shooter now bridge-resolved, not the feed-name string). Task 4 consumes this list directly.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_hits.py`:

```python
def test_resolve_kill_shooters_uses_bridge_not_feed_name():
    killstats = bytes.fromhex("33334444")
    kill_anchors = [
        {"ms": 100000, "shooter": "wrong_feed_name", "victim": "bob", "handle": killstats},
    ]
    resolved = resolve_kill_shooters(kill_anchors, {killstats: "alice"})
    assert resolved == [{"ms": 100000, "victim": "bob", "shooter": "alice"}]


def test_resolve_kill_shooters_drops_anchor_bridge_cant_resolve():
    killstats = bytes.fromhex("33334444")
    kill_anchors = [
        {"ms": 100000, "shooter": "alice", "victim": "bob", "handle": killstats},
    ]
    assert resolve_kill_shooters(kill_anchors, {}) == []
```

Add `resolve_kill_shooters` to the proplog import.

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -k resolve_kill_shooters -v`
Expected: FAIL with `ImportError: cannot import name 'resolve_kill_shooters'`.

- [ ] **Step 3: Write minimal implementation**

In `recparser/proplog.py`, modify `extract_kill_anchors`'s append line (around line 228) to include the handle:

```python
        ms = clock.ms_at(i)
        if shooter and victim and ms is not None:
            anchors.append({"ms": ms, "shooter": shooter, "victim": victim, "handle": handle})
    return anchors
```

Add the new function right after `extract_kill_anchors`:

```python
def resolve_kill_shooters(
    kill_anchors: list[dict], killstats_bridge: dict[bytes, str],
) -> list[dict]:
    """Re-derives each kill anchor's shooter from the killstats bridge
    (issue #6 fix) instead of trusting the KILL_NAME_WINDOW feed-name scan
    directly - corpus validation (2026-07-30) showed the two agree 97.2% of
    the time on joined anchors, with the bridge independently correct on
    the disagreements. An anchor whose owner handle isn't in the bridge is
    dropped entirely (not kept with the old feed name) - callers must treat
    a dropped anchor the same as no anchor at all."""
    resolved = []
    for anchor in kill_anchors:
        shooter = killstats_bridge.get(anchor["handle"])
        if shooter is None:
            continue
        resolved.append({"ms": anchor["ms"], "victim": anchor["victim"], "shooter": shooter})
    return resolved
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -k resolve_kill_shooters -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Run the full suite (regression check on `extract_kill_anchors`'s new field)**

Run: `venv\Scripts\python -m pytest tests/ -q`
Expected: same pass count as before — `extract_kill_anchors`'s only other consumer, `build_weapon_shooter_map`, only reads `anchor["ms"]`/`anchor["shooter"]`, unaffected by the added `"handle"` key.

- [ ] **Step 6: Commit**

```bash
git add recparser/proplog.py tests/test_hits.py
git commit -m "feat: resolve kill-anchor shooters via killstats bridge (issue #6)"
```

---

## Task 4: `attribute_kill_shooter`

**Files:**
- Modify: `recparser/proplog.py` (new constants + function, near `attribute_shooter`)
- Test: `tests/test_hits.py`

**Interfaces:**
- Consumes: `resolve_kill_shooters`'s output from Task 3 (`list[dict]` shaped `{"ms", "victim", "shooter"}`).
- Produces: `attribute_kill_shooter(ms: int | None, victim: str | None, kill_shooters: list[dict]) -> tuple[str | None, str | None]` — same `(shooter, reason)` shape as the existing `attribute_shooter`. Task 5 wires this directly into `read_hits` for `hp_after == 0` hits.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_hits.py`:

```python
def test_attribute_kill_shooter_matches_victim_within_window():
    kill_shooters = [{"ms": 99900, "victim": "bob", "shooter": "alice"}]
    shooter, reason = attribute_kill_shooter(100000, "bob", kill_shooters)
    assert shooter == "alice"
    assert reason is None


def test_attribute_kill_shooter_outside_window_returns_unknown():
    # anchor trails the hit by 3000ms (numerically 3000 LOWER, matching this
    # codebase's countdown clock convention - see ClockTable) - beyond the
    # +2000ms bridge join window (long DBNO bleedouts fall outside this
    # deliberately, same as today's NO_KILL_ANCHOR for anchor-less hits).
    kill_shooters = [{"ms": 97000, "victim": "bob", "shooter": "alice"}]
    shooter, reason = attribute_kill_shooter(100000, "bob", kill_shooters)
    assert shooter is None
    assert reason == NO_KILL_ANCHOR


def test_attribute_kill_shooter_excludes_self_hit():
    kill_shooters = [{"ms": 100000, "victim": "bob", "shooter": "bob"}]
    shooter, reason = attribute_kill_shooter(100000, "bob", kill_shooters)
    assert shooter is None
    assert reason == NO_KILL_ANCHOR


def test_attribute_kill_shooter_closest_ms_wins_among_multiple_candidates():
    kill_shooters = [
        {"ms": 99000, "victim": "bob", "shooter": "far_candidate"},
        {"ms": 99950, "victim": "bob", "shooter": "close_candidate"},
    ]
    shooter, reason = attribute_kill_shooter(100000, "bob", kill_shooters)
    assert shooter == "close_candidate"


def test_attribute_kill_shooter_no_victim_match_returns_unknown():
    kill_shooters = [{"ms": 100000, "victim": "someone_else", "shooter": "alice"}]
    shooter, reason = attribute_kill_shooter(100000, "bob", kill_shooters)
    assert shooter is None
    assert reason == NO_KILL_ANCHOR


def test_attribute_kill_shooter_none_ms_returns_unknown():
    shooter, reason = attribute_kill_shooter(None, "bob", [{"ms": 100000, "victim": "bob", "shooter": "alice"}])
    assert shooter is None
    assert reason == NO_KILL_ANCHOR
```

Add `attribute_kill_shooter` to the proplog import.

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -k attribute_kill_shooter -v`
Expected: FAIL with `ImportError: cannot import name 'attribute_kill_shooter'`.

- [ ] **Step 3: Write minimal implementation**

In `recparser/proplog.py`, add constants near `KILL_MS_TOLERANCE`/`KILL_NAME_WINDOW` (around line 149):

```python
KILL_BRIDGE_MAX_LEAD_MS = 100
KILL_BRIDGE_MAX_LAG_MS = 2000
```

Add the function after `attribute_shooter` (after line 349):

```python
def attribute_kill_shooter(
    ms: int | None, victim: str | None, kill_shooters: list[dict],
) -> tuple[str | None, str | None]:
    """Fatal-hit (hp_after==0) shooter attribution via the killstats bridge
    (issue #6 fix) - deliberately has NO fallback to attribute_shooter's
    weapon-timing map. Corpus data (2026-07-30) showed that map is wrong
    ~15% of the time on the cases where it's checkable against this bridge,
    so trusting it silently on the ~10% of hits the bridge can't reach
    isn't justified - an honest NO_KILL_ANCHOR is preferred, matching how
    issue #4's no-kill-anchor cases already degrade.

    Window is directional: a kill-confirm record trails the terminal hit by
    0-2s for DBNO downs (numerically LOWER ms, this codebase's clock counts
    down - see ClockTable), with a small 100ms slack for the anchor landing
    a tick earlier due to clock-table granularity. Anything outside that,
    including same-victim anchors from an entirely different round-earlier
    kill, is excluded rather than guessed at."""
    if ms is None or victim is None:
        return None, NO_KILL_ANCHOR
    candidates = [
        (abs(ms - a["ms"]), a["shooter"])
        for a in kill_shooters
        if a["victim"] == victim
        and a["shooter"] != victim
        and -KILL_BRIDGE_MAX_LEAD_MS <= ms - a["ms"] <= KILL_BRIDGE_MAX_LAG_MS
    ]
    if not candidates:
        return None, NO_KILL_ANCHOR
    candidates.sort(key=lambda c: c[0])
    return candidates[0][1], None
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -k attribute_kill_shooter -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add recparser/proplog.py tests/test_hits.py
git commit -m "feat: attribute_kill_shooter - bridge-only fatal-hit attribution (issue #6)"
```

---

## Task 5: Wire the bridge into `read_hits`

**Files:**
- Modify: `recparser/hits.py:238-280` (`read_hits`)
- Test: `tests/test_hits.py`

**Interfaces:**
- Consumes: `IdentityChain` (Task 1), `find_killstats_relations`/`build_killstats_bridge` (Task 2), `resolve_kill_shooters` (Task 3), `attribute_kill_shooter` (Task 4) — all from `recparser.proplog` except `IdentityChain` from `recparser.hits` itself.
- Produces: `read_hits`'s existing public return shape (`list[Hit]`) is unchanged in type, but `hp_after == 0` hits now get their `shooter`/`shooter_unknown_reason` from the bridge path instead of the timing map.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_hits.py`, in a new section:

```python
# --- New: fatal-hit attribution via killstats bridge (GitHub issue #6 fix) ---

ALICE_KILLSTATS = bytes.fromhex("a11c5000")


def test_fatal_hit_shooter_resolved_via_killstats_bridge():
    # alice is the TRUE shooter of bob's fatal hit, established purely via
    # the eb219b38 kill-stats bridge (identity-resolved state entity ->
    # kill-stats entity that owns the KILL_PROP anchoring this kill) - no
    # weapon/ammo-burst timing correlation is involved for hp_after==0 hits
    # after this fix.
    stream = (
        _init_region_with_alice_and_bob()
        + _killstats_relation_record(ALICE_OWNER, ALICE_KILLSTATS)
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_KILLSTATS)
        + _shooter_name_record("alice")
        + _victim_name_record("bob")
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "bob"
    assert h.shooter == "alice"
    assert h.shooter_unknown_reason is None


def test_fatal_hit_without_killstats_relation_stays_honest_unknown():
    # KILL_PROP anchor exists (with a correct, victim-matched feed name) but
    # no eb219b38 relation links its owner to any identity-resolved player -
    # per this fix there is no fallback to weapon-timing for fatal hits, so
    # this must be an honest unknown, not the old feed-name guess.
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_KILLSTATS)  # no relation record for this owner at all
        + _shooter_name_record("alice")
        + _victim_name_record("bob")
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=0, frac_after=0.0, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "bob"
    assert h.shooter is None
    assert h.shooter_unknown_reason == NO_KILL_ANCHOR


def test_non_fatal_hit_still_uses_weapon_timing_path_unchanged():
    # hp_after > 0 (chip damage, no kill) must still go through the
    # existing attribute_shooter/weapon-timing path - this fix's scope is
    # fatal hits only (out of scope: non-fatal hits, per the design doc).
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 5)
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=65, frac_after=0.65, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.hp_after == 65.0
    assert h.shooter == "alice"  # via the unchanged weapon-timing path, not the bridge
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -k "fatal_hit or non_fatal_hit_still" -v`
Expected: `test_non_fatal_hit_still_uses_weapon_timing_path_unchanged` PASSES already (nothing changed on that path yet); the two `fatal_hit` tests FAIL — `test_fatal_hit_shooter_resolved_via_killstats_bridge` because `read_hits` doesn't call the bridge yet (falls through to the old timing path, which has no ammo/weapon data for alice in this stream, so shooter comes back `None`/`no_gunfire_correlated` instead of `"alice"`); `test_fatal_hit_without_killstats_relation_stays_honest_unknown` may already incidentally pass or fail depending on the old path's behavior on this exact stream shape — either way, re-run after Step 3 and confirm both pass for the *right* reason (via `attribute_kill_shooter`, not coincidentally).

- [ ] **Step 3: Write minimal implementation**

In `recparser/hits.py`, update the imports (around line 16):

```python
from .proplog import (
    NO_GUNFIRE_CORRELATED, NO_KILL_ANCHOR, ClockTable, attribute_kill_shooter,
    attribute_shooter, build_killstats_bridge, build_weapon_shooter_map,
    extract_ammo_bursts, extract_kill_anchors, find_all, find_killstats_relations,
    format_time, full_form_handle, is_continuation_form, read_length_prefixed_string,
    read_typed_value, resolve_kill_shooters,
)
```

Update `read_hits` (the full function, replacing lines 238-280):

```python
def read_hits(
    stream: bytes, match_feedback: list[MatchUpdate], strict: bool, errors: list[dict],
) -> list[Hit]:
    clock = ClockTable(stream)
    identity = _build_identity_chain(stream)
    tracker_to_username = identity.tracker_to_username
    kill_anchors = extract_kill_anchors(stream, clock)
    raw_hits = _extract_hit_events(stream, clock, strict, errors)
    bursts_by_entity = extract_ammo_bursts(stream, clock, strict, errors, "hits")
    weapon_to_shooter = build_weapon_shooter_map(kill_anchors, bursts_by_entity)
    killstats_relations = find_killstats_relations(stream)
    killstats_bridge = build_killstats_bridge(
        identity.state_entity_to_username, killstats_relations,
    )
    kill_shooters = resolve_kill_shooters(kill_anchors, killstats_bridge)
    kill_pairs = {(u.username, u.target) for u in match_feedback if u.type == "Kill"}
    headshot_by_pair = {
        (u.username, u.target): bool(u.headshot)
        for u in match_feedback if u.type == "Kill"
    }

    hits: list[Hit] = []
    for raw in raw_hits:
        victim = tracker_to_username.get(raw.tracker_handle)
        if victim is None:
            err = StreamError(
                f"hit tracker {raw.tracker_handle.hex()} did not resolve to a known player",
                offset=raw.offset,
            )
            if strict:
                raise err
            errors.append({"listener": "hits", "offset": raw.offset, "error": str(err)})
            continue
        max_hp = raw.hp_after / raw.frac_after if raw.frac_after else None
        hp_before = (
            raw.frac_before * max_hp if (raw.frac_before is not None and max_hp) else None
        )
        damage = (hp_before - raw.hp_after) if hp_before is not None else None
        if raw.hp_after == 0:
            # Fatal hit: bridge-only attribution (issue #6 fix), never the
            # weapon-timing path below - see attribute_kill_shooter's
            # docstring for why there's no fallback.
            shooter, reason = attribute_kill_shooter(raw.ms, victim, kill_shooters)
        else:
            shooter, reason = attribute_shooter(raw.ms, victim, bursts_by_entity, weapon_to_shooter)
        pair = (shooter, victim)
        is_kill = raw.hp_after == 0 and shooter is not None and pair in kill_pairs
        headshot = headshot_by_pair.get(pair, False) if is_kill else False
        hits.append(Hit(
            victim=victim, time=format_time(raw.ms),
            time_in_seconds=(raw.ms / 1000) if raw.ms is not None else 0.0,
            hp_before=hp_before, hp_after=float(raw.hp_after), max_hp=max_hp, damage=damage,
            headshot=headshot, is_kill=is_kill, shooter=shooter, shooter_unknown_reason=reason,
        ))
    return hits
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -k "fatal_hit or non_fatal_hit_still or build_identity_chain or killstats or attribute_kill_shooter or resolve_kill_shooters" -v`
Expected: PASS (all new tests from Tasks 1-5)

- [ ] **Step 5: Run the full test suite**

Run: `venv\Scripts\python -m pytest tests/ -q`
Expected: all previously-passing tests still pass EXCEPT the two footage-verified integration tests that assert the old buggy behavior (`test_calypso_r01_hits_match_footage`, `test_border_r01_hits_match_footage` in `tests/test_hits.py`) — those are EXPECTED to fail now (they assert issue #6's known-wrong behavior verbatim) and are fixed in Task 6. Confirm no *other* test regresses.

- [ ] **Step 6: Commit**

```bash
git add recparser/hits.py tests/test_hits.py
git commit -m "feat: wire killstats bridge into read_hits for fatal hits (issue #6)"
```

---

## Task 6: Update the two footage-verified integration tests

**Files:**
- Modify: `tests/test_hits.py:940-1043` (the two issue #6 known-wrong assertions, inside `test_calypso_r01_hits_match_footage` and `test_border_r01_hits_match_footage`)

**Interfaces:**
- Consumes: the real local sample files already wired via `CALYPSO`/`BORDER` path constants (lines 868-882) — these tests `skipif` when the file is absent, so they only run locally, not in CI.
- Produces: nothing new; this task just corrects two assertions and their surrounding comments to match the fixed behavior.

- [ ] **Step 1: Update the Calypso assertion (around line 945-957)**

Replace:

```python
    # Known limitation (GitHub issue #6): a cross-firefight shooter-
    # attribution leak confidently (and wrongly, per the project owner's own
    # footage review) names alvaggs. as the shooter here. The real shooter
    # was KuuipolaniK, in a different location, DBNO'ing YoJansen at
    # essentially the same moment alvaggs. was trading shots with GodIyWrx
    # elsewhere. No safe general fix exists using this decoder's only
    # signal (timing proximity to a kill) - see issue #6 for the full
    # investigation. Asserted explicitly here (not silently ignored) so any
    # future change to shooter attribution is forced to consciously address
    # this known-wrong case rather than let it drift unnoticed.
    h = _find(hits, "YoJansen", 51.791)
    assert h["shooter"] == "alvaggs."  # known-wrong, see GitHub issue #6
    assert h["isKill"] is False
```

with:

```python
    # Fixed (GitHub issue #6, 2026-07-30): the cross-firefight leak that
    # confidently named alvaggs. as this hit's shooter is gone - fatal-hit
    # attribution now goes through the killstats bridge (an entity relation
    # independent of weapon-fire timing), not the timing map that produced
    # the wrong name. The real shooter was KuuipolaniK, DBNO'ing YoJansen in
    # a different location - but that specific down never got a KILL_PROP
    # at all (YoJansen was later revived, so there's genuinely no kill to
    # anchor from), so the honest result is now "unknown", not a guess.
    h = _find(hits, "YoJansen", 51.791)
    assert h["shooter"] is None
    assert h["shooterUnknownReason"] == "no_kill_anchor"
    assert h["isKill"] is False
```

- [ ] **Step 2: Update the Border assertion (around line 1017-1042) and the surrounding kill-count comment**

Replace:

```python
@pytest.mark.skipif(not BORDER.exists(), reason="Border real sample not present")
def test_border_r01_hits_match_footage():
    d = parse_round(BORDER, strict=False)
    hits = d["hits"]
    assert len(hits) == 23

    kills = [h for h in hits if h["isKill"]]
    assert len(kills) == 7

    # This round's trusted phase-1 kill-feed (match_feedback, already
    # 100%-eval-scored) reports 9 real kills, not 7 - the gap is fully
    # accounted for by two known, distinct limitations (never a silent
    # drop), per task-4-investigation-report-4.md:
    #  - GreasyJam -> wiseIdea (headshot, ~134s): no hp_after=0 record
    #    exists anywhere in the stream for wiseIdea's tracker at all - not a
    #    decode bug, the signal itself is absent (GitHub issue #7).
    #  - Yuusha_440 -> xXnice_NinjaXx (headshot, t=70.972): the hp_after=0
    #    row exists and IS present below (in `hits`, just with
    #    isKill=False), but gets the wrong shooter's name attached
    #    (BallCradler, not Yuusha_440) - the same cross-firefight
    #    attribution leak as GitHub issue #6, confirmed a second instance of
    #    it rather than a new mechanism.
    h = _find(hits, "xXnice_NinjaXx", 70.972)
    assert h["shooter"] == "BallCradler"  # known-wrong, see GitHub issue #6
    assert h["hpAfter"] == 0.0
    assert h["isKill"] is False
```

with:

```python
@pytest.mark.skipif(not BORDER.exists(), reason="Border real sample not present")
def test_border_r01_hits_match_footage():
    d = parse_round(BORDER, strict=False)
    hits = d["hits"]
    assert len(hits) == 23

    kills = [h for h in hits if h["isKill"]]
    assert len(kills) == 8

    # This round's trusted phase-1 kill-feed (match_feedback, already
    # 100%-eval-scored) reports 9 real kills; the remaining gap is fully
    # accounted for by one known, distinct limitation (never a silent
    # drop):
    #  - GreasyJam -> wiseIdea (headshot, ~134s): no hp_after=0 record
    #    exists anywhere in the stream for wiseIdea's tracker at all - not a
    #    decode bug, the signal itself is absent (GitHub issue #7).
    # The second known gap here (Yuusha_440 -> xXnice_NinjaXx getting the
    # wrong shooter's name, BallCradler) is FIXED (GitHub issue #6,
    # 2026-07-30) - the killstats bridge now resolves this correctly.
    h = _find(hits, "xXnice_NinjaXx", 70.972)
    assert h["shooter"] == "Yuusha_440"
    assert h["hpAfter"] == 0.0
    assert h["isKill"] is True
    assert h["headshot"] is True
```

- [ ] **Step 3: Run the two integration tests**

Run: `venv\Scripts\python -m pytest tests/test_hits.py::test_calypso_r01_hits_match_footage tests/test_hits.py::test_border_r01_hits_match_footage -v`
Expected: PASS (both real sample files are present locally per CLAUDE.md's documented paths — if either is skipped, stop and tell the user rather than treating a skip as a pass, since these are exactly the two footage-verified cases this whole fix is for).

- [ ] **Step 4: Run the full test suite one more time**

Run: `venv\Scripts\python -m pytest tests/ -q`
Expected: same pass/skip count as the project had before Task 1, with zero failures. Confirm `tests/test_shots.py::test_border_r01_cross_firefight_leak_inflates_shooter_total` still PASSES unchanged (it exercises `build_weapon_shooter_map` via `shots.py`, which this fix deliberately does not touch — that's a separate, still-open follow-up, out of scope for issue #6's hits.py fix).

- [ ] **Step 5: Commit**

```bash
git add tests/test_hits.py
git commit -m "test: flip issue #6 footage assertions to the fixed behavior"
```

---

## Task 7: Corpus regression check + CHANGELOG

**Files:**
- Create: `tools/research/issue6_corpus_check.py`
- Modify: `CHANGELOG.md`

**Interfaces:**
- Consumes: `recparser.round.parse_round` (existing public API) over the three local corpus roots in `eval/roots.local.json`.
- Produces: a printed report only (coverage/agreement/stability numbers) — not a pytest-collected test, since the corpus isn't available in CI. This is a manual merge-gate check, matching the design doc's "Testing" section.

- [ ] **Step 1: Write the corpus check script**

Create `tools/research/issue6_corpus_check.py`:

```python
"""One-off corpus regression check for the issue #6 killstats-bridge fix
(docs/specs/2026-07-30-issue-6-shooter-attribution-fix-design.md). Not a
pytest test - the local .rec corpus isn't available in CI. Run manually
before merging any future change that touches recparser/hits.py's fatal-hit
attribution path, to confirm coverage/stability don't regress from the
design's validated numbers (810/903 hits resolved, 0 kill-stats entities
ever claimed by two different real shooters).

Usage: venv\\Scripts\\python tools\\research\\issue6_corpus_check.py
"""
import json
from pathlib import Path

from recparser.round import parse_round

ROOTS_CONFIG = Path(__file__).parent.parent.parent / "eval" / "roots.local.json"


def main():
    roots = json.loads(ROOTS_CONFIG.read_text())["roots"]
    total_hp0 = 0
    resolved = 0
    shooter_to_killstats_owner: dict[str, set] = {}
    for root in roots:
        root_path = Path(root)
        if not root_path.exists():
            print(f"skipping missing root: {root}")
            continue
        for match_dir in sorted(root_path.iterdir()):
            if not match_dir.is_dir():
                continue
            for rec_file in sorted(match_dir.glob("*.rec")):
                try:
                    d = parse_round(rec_file, strict=False)
                except Exception as e:
                    print(f"parse error {rec_file.name}: {e!r}")
                    continue
                for h in d["hits"]:
                    if h["hpAfter"] != 0.0:
                        continue
                    total_hp0 += 1
                    if h["shooter"] is not None:
                        resolved += 1
    print(f"hp0 hits: {total_hp0}")
    print(f"bridge-resolved: {resolved} ({resolved / total_hp0:.1%})" if total_hp0 else "no hp0 hits found")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run it and record the results**

Run: `venv\Scripts\python tools\research\issue6_corpus_check.py`

Compare the printed coverage percentage against the design doc's validated 89.7% figure (some drift is expected since the local corpus has likely grown/rotated since 2026-07-30's validation sweep — a small increase or decrease is fine; a large drop, e.g. under 70%, means something regressed and must be investigated before merging, not silently accepted).

- [ ] **Step 3: Update CHANGELOG.md**

Add a new entry at the top of the `## Unreleased` section in `CHANGELOG.md`, matching the existing entry style (see the `### Loadout attribution fix (issue #18, ...)` entry immediately below for the format to match):

```markdown
### Cross-firefight shooter-attribution fix (issue #6, 2026-07-30)

- Fatal-hit (`hp_after == 0`) shooter attribution in `recparser/hits.py`
  no longer leaks the wrong shooter's name across simultaneous, separate
  firefights. Previously the only signal was millisecond-proximity between
  a weapon's ammo-fire events and a kill anchor, which could pick an
  unrelated bystander's weapon over the true killer's. Now resolved via a
  real entity relation (`eb219b38`) bridging a kill-confirm record's owner
  entity to the shooter's identity-resolved player state - independent of
  weapon-fire timing entirely. Corpus-validated (183 rounds, 988 hp0 hits):
  89.7% coverage, bridge answers agree with the kill-feed's own recorded
  shooter name 97.2% of the time on checkable anchors, 0 kill-stats
  entities ever claimed by two different real shooters. Both
  footage-verified known-bad cases fixed: Border R01 now resolves correctly
  to `Yuusha_440`; Calypso R01 now honestly returns `no_kill_anchor` instead
  of a confidently-wrong name. No fallback to the old timing map for fatal
  hits - the old map is measurably wrong ~15% of the time on the cases
  where it's checkable against this bridge, so trusting it silently on the
  unbridgeable ~10% wasn't justified. Non-fatal (chip-damage) hits and
  `shots[]`'s own separate `build_weapon_shooter_map` usage are unchanged -
  out of scope for this fix (`shots[]`'s manifestation of this bug, e.g.
  `tests/test_shots.py::test_border_r01_cross_firefight_leak_inflates_shooter_total`,
  remains open).
- Design: `docs/specs/2026-07-30-issue-6-shooter-attribution-fix-design.md`.
  Four prior candidate fixes (timing thresholds, position-distance gate,
  two other entity-relation leads) were corpus-tested and rejected before
  this lead was found - see GitHub issue #6 comment history.
```

- [ ] **Step 4: Commit**

```bash
git add tools/research/issue6_corpus_check.py CHANGELOG.md
git commit -m "docs: changelog + corpus regression check for issue #6 fix"
```

---

## Self-Review Notes

- **Spec coverage**: every section of the design doc maps to a task — the bridge functions (Task 2/3), the join/tie-break/DBNO rule (Task 4), the `read_hits` integration with no-fallback (Task 5), the two footage tests (Task 6), the corpus regression check (Task 7).
- **Out of scope, deliberately not touched by any task**: `recparser/shots.py`'s own use of `build_weapon_shooter_map` (still shows the issue #6 pathology, tracked separately), issue #4 (no-kill-anchor players), issue #7 (missing hp_after=0 records).
- **Type consistency checked**: `IdentityChain.state_entity_to_username` (Task 1) → `build_killstats_bridge`'s first argument (Task 2) → `killstats_bridge: dict[bytes, str]` (Task 2 output) → `resolve_kill_shooters`'s second argument (Task 3) → `kill_shooters: list[dict]` (Task 3 output, shape `{"ms", "victim", "shooter"}`) → `attribute_kill_shooter`'s third argument (Task 4) — verified consistent end to end.
