# Weapon-Name Decoder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Decode real primary/secondary weapon names per player into a new
`loadouts` output field, per
`docs/specs/2026-07-15-phase-2-weapon-name-decoder-design.md`, using a
fully r6data-free attribution chain confirmed in research session 7.

**Architecture:** A new static data module `recparser/weapon_names.py`
(GameID → name, 204 entries, generated from research). `recparser/combat.py`
gains a `Loadout` dataclass and a `read_loadout_spawn` listener, registered
in `round.py`'s `PATTERNS` on the counter=494 SPAWN signature. Player
identity attaches in a new post-parse step, `derive_loadout_attribution`
(same shape as the existing `derive_round_outcome`/`derive_kill_flags`),
which pairs the Nth loadout record with the Nth entry in
`st.header.players` — already-resolved, zero r6data. `serialize.py` adds
one new `loadouts` key to `round_to_dict`'s output. The existing
`eval/compare_r6data.py::compare_loadouts()` and `run_eval_r6data.py`
wiring already exist from phase-2 infrastructure — no eval code changes
needed, only a run + triage pass.

**Tech Stack:** Python 3.14 stdlib only (no new deps), pytest for tests, `venv\Scripts\python`.

## Global Constraints

- Run everything via `venv\Scripts\python` (bare `python` on this machine is a broken 3.8).
- Zero runtime dependencies — pytest is dev-only.
- Never commit `.rec` files or decompressed streams. Test fixtures are
  synthetic bytes built in test code (see `tests/test_combat.py` for the
  established pattern); the real-sample integration test `skipif`s when
  the default sample path is absent.
- Strict mode raises `StreamError` with a byte offset (or `None` when no
  single offset applies, e.g. a post-parse count check); lenient mode
  records a per-record/per-step error dict. Never guess silently — an
  unresolved GameID is an expected `None`, but a count mismatch or
  malformed slot record is an error, not something to paper over.
- Branch: create and work on a new branch off `master` (e.g. `git checkout
  -b phase-2-weapon-names`) before Task 2. All of today's research findings
  (`docs/research/phase-2-findings.md`) already landed on `master` via
  commits `bef2126` and `a182c65` — the new branch includes them.

---

### Task 1: Generate the static weapon-name table

**Files:**
- Create: `recparser/weapon_names.py`
- Test: `tests/test_weapon_names.py`

**Interfaces:**
- Produces: `GAMEID_TO_WEAPON_NAME: dict[int, str]` — consumed by Task 3.

- [ ] **Step 1: Generate the module from the research artifact**

Run this exact command from the repo root (reads the already-committed
`tools/research/derived_weapon_names.json`, 204 entries):

```
venv\Scripts\python -c "import json; data = json.load(open('tools/research/derived_weapon_names.json')); entries = sorted(((int(k, 16), v) for k, v in data.items())); lines = ['\"\"\"Static GameID -> weapon-name lookup table.', '', 'Independently derived (2026-07-15, phase-2 research session 7) by', 'correlating recparser-decoded loadout-block GameIDs (via the counter=494', 'SPAWN-record anchor, see docs/research/phase-2-findings.md) against', chr(39) + 'r6data' + chr(39) + 's own weapon-name strings across the full 69-round GT corpus.', 'NOT copied from any external project - cross-checked against', chr(39) + 'wnc-replay/replay-tool' + chr(39) + 's gameItemNames table for confirmation only,', 'with zero mismatches. Covers 97/97 distinct weapon names seen in the', 'corpus; a GameID absent from this table (e.g. a weapon added in a later', 'season) resolves to None, never a guess.', '\"\"\"', '', 'GAMEID_TO_WEAPON_NAME: dict[int, str] = {']; lines += [f'    {hex(gid)}: {name!r},' for gid, name in entries]; lines.append('}'); open('recparser/weapon_names.py', 'w').write('\n'.join(lines) + '\n')"
```

- [ ] **Step 2: Verify the generated file**

```
venv\Scripts\python -c "from recparser.weapon_names import GAMEID_TO_WEAPON_NAME; print(len(GAMEID_TO_WEAPON_NAME)); print(GAMEID_TO_WEAPON_NAME[0x62bfaa4817])"
```

Expected output:
```
204
FMG-9
```

- [ ] **Step 3: Write the test**

```python
from recparser.weapon_names import GAMEID_TO_WEAPON_NAME


def test_table_has_204_entries():
    assert len(GAMEID_TO_WEAPON_NAME) == 204


def test_known_entry_resolves():
    assert GAMEID_TO_WEAPON_NAME[0x62BFAA4817] == "FMG-9"


def test_unknown_gameid_absent_not_guessed():
    assert 0xDEADBEEF not in GAMEID_TO_WEAPON_NAME
```

- [ ] **Step 4: Run the test**

Run: `venv\Scripts\python -m pytest tests/test_weapon_names.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add recparser/weapon_names.py tests/test_weapon_names.py
git commit -m "feat: add independently-derived GameID->weapon-name static table"
```

---

### Task 2: `Loadout` dataclass and `CombatState` extension

**Files:**
- Modify: `recparser/combat.py`
- Test: `tests/test_combat.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `Loadout` dataclass (`username: str = ""`, `operator: int = 0`,
  `primary_weapon: str | None = None`, `secondary_weapon: str | None =
  None`) and `CombatState.loadouts: list[Loadout]` — consumed by Task 3
  (appends), Task 4 (pairing), Task 5 (serialization).

- [ ] **Step 1: Write the failing test**

Add to `tests/test_combat.py`:

```python
from recparser.combat import Loadout


def test_combat_state_loadouts_defaults_empty():
    assert CombatState().loadouts == []


def test_loadout_dataclass_fields():
    lo = Loadout(username="Xquiset", operator=41, primary_weapon="FMG-9",
                 secondary_weapon="Glaive-12")
    assert lo.username == "Xquiset"
    assert lo.operator == 41
    assert (lo.primary_weapon, lo.secondary_weapon) == ("FMG-9", "Glaive-12")


def test_loadout_defaults_unresolved_to_none():
    lo = Loadout()
    assert (lo.username, lo.operator) == ("", 0)
    assert (lo.primary_weapon, lo.secondary_weapon) == (None, None)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v -k loadout`
Expected: FAIL with `ImportError: cannot import name 'Loadout'`

- [ ] **Step 3: Implement**

In `recparser/combat.py`, add after the existing `Hit` dataclass (around
line 20, before `CombatState`):

```python
@dataclass
class Loadout:
    username: str = ""
    operator: int = 0
    primary_weapon: str | None = None
    secondary_weapon: str | None = None
```

Modify the existing `CombatState` dataclass to add the new field:

```python
@dataclass
class CombatState:
    hits: list[Hit] = field(default_factory=list)
    loadouts: list[Loadout] = field(default_factory=list)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v`
Expected: all pass (existing hits tests + 3 new loadout tests)

- [ ] **Step 5: Commit**

```bash
git add recparser/combat.py tests/test_combat.py
git commit -m "feat: add Loadout dataclass and CombatState.loadouts field"
```

---

### Task 3: `read_loadout_spawn` listener

**Files:**
- Modify: `recparser/combat.py`
- Test: `tests/test_combat.py`

**Interfaces:**
- Consumes: `recparser.weapon_names.GAMEID_TO_WEAPON_NAME` (Task 1),
  `Loadout`/`CombatState` (Task 2), `recparser.events.RoundState`,
  `recparser.stream.ByteReader`, `recparser.errors.StreamError`.
- Produces: `read_loadout_spawn(r: ByteReader, st: RoundState) -> None` —
  appends one `Loadout` to `st.combat.loadouts` per real counter=494 hit,
  with `primary_weapon`/`secondary_weapon` resolved (or `None`) and
  `username`/`operator` left at their defaults (filled in by Task 4's
  post-parse step, not here — this listener doesn't know player identity).
  Consumed by Task 4 (wiring) and Task 6 (integration test).

The `scan()`/`Hit.offset` convention (see `recparser/scan.py`'s docstring):
for a 4-byte signature match starting at raw stream index `i`, the
`ByteReader` passed to a listener is constructed at offset `i + 4`. This
listener needs bytes *before* the signature (the counter field) and well
*after* it (the loadout block, positioned via the SPAWN archetype's own
`-4..-1` counter-field convention plus the 109-byte offset found in
research) — both computed relative to `r.offset`, not `i` directly, since
listeners only ever see `r`.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_combat.py`:

```python
from recparser.combat import read_loadout_spawn

SPAWN_ARCHETYPE = bytes.fromhex("617385fe")
PRIMARY_AUX = 0xC2CFDC64
SECONDARY_AUX = 0x70D8A5B4
MELEE_AUX = 0x651A966E


def _slot(gameid: int, aux: int, category: int = 0x0A) -> bytes:
    return (gameid.to_bytes(8, "little") + aux.to_bytes(4, "little")
            + category.to_bytes(4, "little"))


def _spawn_record(counter: int, block: bytes) -> bytes:
    # entity ref (8 bytes, unused by this decoder) + counter (4) + archetype
    # (4) + 105 bytes of don't-care payload up to the loadout block, then
    # the block itself (see docs/research/phase-2-findings.md session 7 for
    # the +109-from-pattern-start / +105-from-r.offset derivation).
    return (b"\x00" * 8 + counter.to_bytes(4, "little") + SPAWN_ARCHETYPE
            + b"\x00" * 105 + block)


def test_read_loadout_spawn_extracts_primary_and_secondary():
    block = (_slot(0x62BFAA4817, PRIMARY_AUX)
             + _slot(0x62BFAA58FF, SECONDARY_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert (lo.primary_weapon, lo.secondary_weapon) == ("FMG-9", "Glaive-12")


def test_read_loadout_spawn_ignores_non_494_counter():
    block = _slot(0x62BFAA4817, PRIMARY_AUX)
    data = _spawn_record(146, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    assert st.combat.loadouts == []


def test_read_loadout_spawn_stops_at_next_player_block():
    # a second MeleeWeapon record ends the scan - a SecondaryWeapon slot
    # placed after it must NOT be picked up.
    block = (_slot(0x62BFAA4817, PRIMARY_AUX)
             + _slot(0x1111111111, MELEE_AUX)  # next player's block starts here
             + _slot(0x2222222222, SECONDARY_AUX))  # must be ignored
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.primary_weapon == "FMG-9"
    assert lo.secondary_weapon is None


def test_read_loadout_spawn_unresolved_gameid_is_none_not_guessed():
    block = _slot(0xDEADBEEF00, PRIMARY_AUX)
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.primary_weapon is None
```

Note: `ByteReader(data, 16)` mirrors what `scan()` would construct — offset
16 is 4 bytes past the pattern start (byte 12), matching `Hit.offset = i +
len(pattern)` for a pattern starting at raw index 12 (right after the
8-byte entity ref + 4-byte counter in `_spawn_record`'s layout).

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v -k loadout_spawn`
Expected: FAIL with `ImportError: cannot import name 'read_loadout_spawn'`

- [ ] **Step 3: Implement**

Add to `recparser/combat.py` (near the top, alongside the existing
`HIT_NUMBER_HASH`/`TLV_MARKERS` constants):

```python
from .weapon_names import GAMEID_TO_WEAPON_NAME

SPAWN_COUNTER_LOADOUT = 494
LOADOUT_BLOCK_OFFSET = 105  # from r.offset to the loadout block's first byte
LOADOUT_SLOT_SIZE = 16
LOADOUT_MAX_SCAN = 600  # generous margin over the ~506-byte typical block
PRIMARY_WEAPON_AUX = 0xC2CFDC64
SECONDARY_WEAPON_AUX = 0x70D8A5B4
MELEE_WEAPON_AUX = 0x651A966E
```

Add the listener function:

```python
def read_loadout_spawn(r: ByteReader, st: RoundState) -> None:
    counter = int.from_bytes(r.data[r.offset - 8:r.offset - 4], "little")
    if counter != SPAWN_COUNTER_LOADOUT:
        return

    block_start = r.offset + LOADOUT_BLOCK_OFFSET
    lo = Loadout()
    off = 0
    while off < LOADOUT_MAX_SCAN - LOADOUT_SLOT_SIZE:
        if block_start + off + LOADOUT_SLOT_SIZE > len(r.data):
            raise StreamError("loadout block truncated", offset=block_start + off)
        aux = int.from_bytes(r.data[block_start + off + 8:block_start + off + 12], "little")
        if off > 0 and aux == MELEE_WEAPON_AUX:
            break  # entered the next player's block
        if aux == PRIMARY_WEAPON_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.primary_weapon = GAMEID_TO_WEAPON_NAME.get(gid)
        elif aux == SECONDARY_WEAPON_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.secondary_weapon = GAMEID_TO_WEAPON_NAME.get(gid)
        off += 1
    st.combat.loadouts.append(lo)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add recparser/combat.py tests/test_combat.py
git commit -m "feat: decode loadout weapon slots via counter=494 SPAWN anchor"
```

---

### Task 4: Wire into `round.py` and pair player identity

**Files:**
- Modify: `recparser/round.py`
- Test: `tests/test_round.py`

**Interfaces:**
- Consumes: `read_loadout_spawn` (Task 3), `st.header.players` (existing,
  `HeaderPlayer.username: str`, `HeaderPlayer.operator: int`).
- Produces: `derive_loadout_attribution(st: RoundState) -> None` — consumed
  by Task 5 (serialization reads the now-populated `username`/`operator`
  fields) and Task 6 (integration test).

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_round.py`:

```python
from recparser.combat import Loadout
from recparser.round import derive_loadout_attribution


def test_derive_loadout_attribution_pairs_by_order():
    st = _state()
    st.header.players = [
        HeaderPlayer(username="alice", operator=10),
        HeaderPlayer(username="bob", operator=20),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="FMG-9"),
        Loadout(primary_weapon="R4-C"),
    ])
    derive_loadout_attribution(st)
    assert [(lo.username, lo.operator) for lo in st.combat.loadouts] == [
        ("alice", 10), ("bob", 20),
    ]


def test_derive_loadout_attribution_raises_on_count_mismatch():
    st = _state()
    st.header.players = [HeaderPlayer(username="alice"), HeaderPlayer(username="bob")]
    st.combat = CombatState(loadouts=[Loadout()])  # only 1, but 2 players
    try:
        derive_loadout_attribution(st)
        assert False, "expected StreamError"
    except StreamError:
        pass


def _patch_mismatched_loadout_patterns(monkeypatch):
    # A single fake listener always appends exactly one loadout regardless
    # of player count, and a fake player-count listener sets 2 players -
    # guarantees a 1-vs-2 mismatch deterministically, without needing a
    # real multi-listener byte stream. parse_round still needs a real
    # container/header, hence the skipif on SAMPLE below.
    def one_loadout(r, st):
        st.combat.loadouts.append(Loadout())

    def two_players(r, st):
        st.header.players = [HeaderPlayer(username="alice"), HeaderPlayer(username="bob")]

    monkeypatch.setattr(round_module, "PATTERNS", [
        ("setup", bytes.fromhex("2207949bdc"), two_players),
        ("loadout_spawn", bytes.fromhex("617385fe"), one_loadout),
    ])


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_parse_round_lenient_records_error_and_empties_loadouts_on_mismatch(monkeypatch):
    _patch_mismatched_loadout_patterns(monkeypatch)
    d = parse_round(SAMPLE, strict=False)
    assert d["loadouts"] == []
    assert any(e["listener"] == "loadout_attribution" for e in d["_errors"])


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_parse_round_strict_raises_on_loadout_count_mismatch(monkeypatch):
    _patch_mismatched_loadout_patterns(monkeypatch)
    try:
        parse_round(SAMPLE, strict=True)
        assert False, "expected StreamError"
    except StreamError:
        pass
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v -k loadout`
Expected: FAIL — the first two tests with `ImportError: cannot import name
'derive_loadout_attribution'`; the two `parse_round`-level tests either
skip (no real sample present) or fail on their assertions (`parse_round`
doesn't call `derive_loadout_attribution` yet, so no `StreamError` is
raised and no `loadout_attribution` error entry appears).

- [ ] **Step 3: Implement**

In `recparser/round.py`, add the import:

```python
from .combat import CombatState, Loadout, read_hits, read_loadout_spawn
```

(replacing the existing `from .combat import CombatState, read_hits` line).

Add to `PATTERNS` (after the existing `hits` entry):

```python
PATTERNS = [
    ("player", bytes.fromhex("2207949bdc"), read_player),
    ("atk_op_swap", bytes.fromhex("22a9260be4"), read_atk_op_swap),
    ("spawn", bytes.fromhex("af9899ca"), read_spawn),
    ("time", bytes.fromhex("1f07efc9"), read_time),
    ("match_feedback", bytes.fromhex("5934e58b04"), read_match_feedback),
    ("hits", bytes.fromhex("5934e58b04"), read_hits),
    ("defuser_timer", bytes.fromhex("22a9c858d9"), read_defuser_timer),
    ("loadout_spawn", bytes.fromhex("617385fe"), read_loadout_spawn),
]
```

Add the post-parse pairing function (after `derive_kill_flags`):

```python
def derive_loadout_attribution(st: RoundState) -> None:
    loadouts = st.combat.loadouts
    players = st.header.players
    if len(loadouts) != len(players):
        raise StreamError(
            f"loadout count mismatch: {len(loadouts)} loadout spawn "
            f"records for {len(players)} players"
        )
    for lo, p in zip(loadouts, players):
        lo.username = p.username
        lo.operator = p.operator
```

Modify `parse_round` to call it after `derive_kill_flags(st)`:

```python
    derive_round_outcome(st)
    derive_kill_flags(st)
    try:
        derive_loadout_attribution(st)
    except StreamError as e:
        if strict:
            raise
        errors.append({"listener": "loadout_attribution", "offset": None, "error": str(e)})
        st.combat.loadouts = []
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_round.py tests/test_combat.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add recparser/round.py tests/test_round.py
git commit -m "feat: wire loadout-spawn listener and pair player identity post-parse"
```

---

### Task 5: Serialize `loadouts` into `round_to_dict`

**Files:**
- Modify: `recparser/serialize.py`
- Test: `tests/test_round.py`

**Interfaces:**
- Consumes: `Loadout` (Task 2/4), `recparser.ids.operator_name` (existing).
- Produces: `round_to_dict(...)["loadouts"]` — consumed by Task 6
  (integration test) and Task 7 (eval scoring, already wired to read this
  key).

- [ ] **Step 1: Write the failing test**

Add to `tests/test_round.py`:

```python
from recparser.combat import Loadout


def test_round_to_dict_includes_loadouts():
    st = _state()
    st.combat = CombatState(loadouts=[
        Loadout(username="Xquiset", operator=41, primary_weapon="FMG-9",
                secondary_weapon="Glaive-12"),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["loadouts"] == [{
        "username": "Xquiset",
        "operator": {"name": "Ash", "id": 41},
        "primaryWeapon": "FMG-9",
        "secondaryWeapon": "Glaive-12",
    }]


def test_round_to_dict_loadouts_empty_when_none_decoded():
    st = _state()
    st.combat = CombatState()
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["loadouts"] == []
```

Note: this test assumes operator id `41` resolves to `"Ash"` via the
existing `operator_name()` table (`recparser/ids.py`) — confirm this id is
correct by checking `recparser/ids.py`'s `OPERATORS` table before writing
the assertion; use whatever id/name pair is actually in that table if `41`
isn't `"Ash"` there.

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v -k round_to_dict_includes_loadouts`
Expected: FAIL with `KeyError: 'loadouts'`

- [ ] **Step 3: Implement**

In `recparser/serialize.py`, add the import (extend the existing combat
import line):

```python
from .combat import Hit, Loadout
```

Add the helper function (after `_hit_to_dict`):

```python
def _loadout_to_dict(lo: Loadout) -> dict:
    return {
        "username": lo.username,
        "operator": {"name": operator_name(lo.operator), "id": lo.operator},
        "primaryWeapon": lo.primary_weapon,
        "secondaryWeapon": lo.secondary_weapon,
    }
```

Add to `round_to_dict`, after the existing `d["hits"] = ...` line:

```python
    d["loadouts"] = [_loadout_to_dict(lo) for lo in st.combat.loadouts] if st.combat else []
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add recparser/serialize.py tests/test_round.py
git commit -m "feat: serialize loadouts array in round_to_dict output"
```

---

### Task 6: Integration test against the real sample

**Files:**
- Modify: `tests/test_round.py`

**Interfaces:**
- Consumes: everything from Tasks 1-5, `recparser.match.parse_match`
  (existing).
- Produces: nothing new — a verification checkpoint before the eval run.

- [ ] **Step 1: Write the test**

Add to `tests/test_round.py`:

```python
@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_loadouts_match_known_weapons_real_file():
    d = parse_round(SAMPLE)
    by_username = {lo["username"]: lo for lo in d["loadouts"]}
    expected = {
        "marshmei": ("T-5 SMG", "Q-929"),
        "Xquiset": ("FMG-9", "Glaive-12"),
        "refrag..": ("MP7", "5.7 USG"),
        "Effectss.": ("M590A1", "SMG-12"),
        "GreasyJam": ("Mk 14 EBR", "PRB92"),
        "Yuusha_440": ("R4-C", "M45 MEUSOC"),
        "wiseIdea": ("417", "P9"),
        "xXnice_NinjaXx": ("R4-C", "MK1 9mm"),
        "BallCradler": ("PDW9", "PMM"),
        "WonderWaffles16": ("SC3000K", "5.7 USG"),
    }
    assert len(d["loadouts"]) == 10
    for username, (primary, secondary) in expected.items():
        assert username in by_username, f"missing loadout for {username}"
        lo = by_username[username]
        assert lo["primaryWeapon"] == primary, f"{username} primary"
        assert lo["secondaryWeapon"] == secondary, f"{username} secondary"
```

- [ ] **Step 2: Run the test**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v -k loadouts_match_known_weapons`
Expected: PASS (or SKIPPED if the real sample isn't present in this
environment)

- [ ] **Step 3: Run the full test suite to check for regressions**

Run: `venv\Scripts\python -m pytest -v`
Expected: all pass (or skip where the real sample is absent)

- [ ] **Step 4: Commit**

```bash
git add tests/test_round.py
git commit -m "test: verify loadout decoder against known Border-match weapons"
```

---

### Task 7: Run the r6data-scored eval and triage the known gaps

**Files:**
- Create: `eval/generate_loadout_triage.py` (one-time eval-infrastructure
  script, same category as `eval/extract_r6data_reference.py` — dev-only,
  not shipped)
- Modify: `eval/mismatch-triage.json`
- Modify: `docs/research/phase-2-findings.md` (record the scored run)

**Interfaces:**
- Consumes: `recparser.match.parse_match`, `eval.compare_r6data.compare_loadouts`,
  `eval.compare_r6data.index_to_name` (all existing).
- Produces: an updated `eval/mismatch-triage.json` and a recorded eval
  score — no new runtime interfaces.

This decoder only emits `primaryWeapon`/`secondaryWeapon`/`operator`, not
`gadgets` — but `compare_loadouts()` (already wired into
`run_eval_r6data.py`) scores all four fields per player. Every player/round
will show a `gadgets` mismatch (our side always `[]`) until the gadget-name
milestone lands — this is a known, expected gap (same category as the
hits decoder's `compare_hits()` gap), not a bug to chase. The one
characterized 9-vs-10 count-mismatch match (session 7,
`Match-2026-07-12_19-21-59-21844`) will also show up as a whole-round
"ref only" mismatch for every one of its players — also a known, accepted
gap for this slice per the design spec's error-handling section.

- [ ] **Step 1: Run the eval once to see the raw picture**

Run: `venv\Scripts\python eval\run_eval_r6data.py`

Expected: prints per-match percentages and a `TOTAL raw=... net=...` line;
note the `unexplainedCount` — it will be large (every gadgets mismatch
counts, since `mismatch-triage.json` doesn't have entries for them yet).

- [ ] **Step 2: Write the triage-generation script**

```python
"""One-time (re-runnable) triage generator for the weapon-name decoder's
known gaps: every 'gadgets' field mismatch (not in this slice's scope) and
the one characterized loadout-spawn count-mismatch match. Dev-only, never
imported by shipped code - same category as eval/extract_r6data_reference.py.

Usage: venv\\Scripts\\python eval\\generate_loadout_triage.py
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare_r6data import compare_loadouts, index_to_name  # noqa: E402
from recparser.match import parse_match  # noqa: E402

REF_DIR = REPO / "eval" / "reference-r6data"


def main() -> int:
    manifest = json.loads((REF_DIR / "manifest.json").read_text())
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    triage_path = REPO / "eval" / "mismatch-triage.json"
    triage = json.loads(triage_path.read_text())
    existing_keys = {(e.get("matchId"), e.get("round"), e.get("field"), e.get("detail"))
                     for e in triage["entries"]}

    added = 0
    for uuid, folder_name in sorted(manifest["matches"].items()):
        folder = next((Path(r) / folder_name for r in roots
                       if (Path(r) / folder_name).is_dir()), None)
        if folder is None:
            continue
        ours = parse_match(folder, strict=False)
        by_number = {r.get("roundNumber"): r for r in ours["rounds"]}
        for ref_file in sorted((REF_DIR / uuid).glob("round-*.json")):
            n = int(ref_file.stem.split("-")[1])
            ref_round = json.loads(ref_file.read_text(encoding="utf-8"))
            our_round = by_number.get(n, {})
            idx2name = index_to_name(ref_round)
            _, _, mismatches = compare_loadouts(
                our_round.get("loadouts") or [], ref_round.get("loadouts") or [], idx2name)
            for detail in mismatches:
                is_gadgets_gap = " gadgets:" in detail
                is_count_mismatch_gap = detail.endswith(": ref only")
                if not (is_gadgets_gap or is_count_mismatch_gap):
                    continue  # a real, unexplained mismatch - leave untriaged
                key = (uuid, n, "loadouts", detail)
                if key in existing_keys:
                    continue
                note = ("gadgets not in this slice's scope (session 7)" if is_gadgets_gap
                        else "known loadout-spawn count mismatch, session 7 - not root-caused")
                triage["entries"].append({
                    "matchId": uuid, "round": n, "field": "loadouts",
                    "detail": detail, "verdict": "ours-bug", "note": note,
                })
                existing_keys.add(key)
                added += 1

    triage_path.write_text(json.dumps(triage, indent=2))
    print(f"added {added} triage entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 3: Run it**

Run: `venv\Scripts\python eval\generate_loadout_triage.py`
Expected: prints `added N triage entries` for some N > 0

- [ ] **Step 4: Re-run the eval and record the result**

Run: `venv\Scripts\python eval\run_eval_r6data.py`

Check the `TOTAL raw=... net=...` line and `unexplainedCount`:
- If `unexplainedCount == 0` and net% on the `loadouts` field is high: the
  weapon-name/operator fields are clean, as expected from session 7's
  252/252 validation.
- **If `unexplainedCount > 0`**: read the printed mismatches (or the
  `eval/results/r6data-*.json` file's `unexplained` list) — these are
  *real* mismatches the triage script correctly left alone. Investigate
  before proceeding; do not add a blanket triage rule to silence them.

- [ ] **Step 5: Record the scored run in the findings doc**

Append to `docs/research/phase-2-findings.md` (new dated section) the
actual numbers from Step 4's run: raw%, net%, unexplained count, and the
triage entry count added. Reference this plan and the design spec.

- [ ] **Step 6: Commit**

```bash
git add eval/generate_loadout_triage.py eval/mismatch-triage.json docs/research/phase-2-findings.md
git commit -m "feat: score weapon-name decoder against r6data, triage known gaps"
```

---

## Out of scope (this plan)

- `gadgets` field (operator-specific gadgets, grenades, breach charges,
  claymores) — GameID→name correlation not yet derived for those slots.
- Root-causing the 9-vs-10 counter=494 count mismatch in
  `Match-2026-07-12_19-21-59-21844`.
- Weapon-EID→player attribution for the `shots` milestone — a distinct,
  still-open problem (SPAWN counter=494 is the *loadout* entity, not the
  *ammo-event* weapon entity).
- `equipmentSwitches` (mid-round loadout changes), ammo/magazine counts —
  the parent spec's "if cheaply reachable" stretch goals.
- Updating `CHANGELOG.md`/the roadmap status column — the weapons/loadouts
  milestone isn't fully done until gadgets land too; defer that update
  until the milestone actually closes.
