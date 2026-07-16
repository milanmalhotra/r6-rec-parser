# Gadgets Decoder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Decode real `OperatorGadget`/`SecondaryGadget`/`Reinforcement`
loadout slots into a new `gadgets` field per player/round, per
`docs/specs/2026-07-16-phase-2-gadgets-decoder-design.md`, closing the last
open slice of the weapons/loadouts milestone. Melee weapon is permanently
out of scope (cosmetic skin choice, not operator-determined — discovered
during this plan's own research pass, confirmed with the user).

**Architecture:** A new static data module `recparser/gadget_names.py`
(GameID → name, 197 entries, independently derived this session). The
existing `Loadout` dataclass and `read_loadout_spawn` listener in
`recparser/combat.py` (already shipped, weapon-name decoder) gain three new
fields/slot-reads — no new listener, no new signature registration, the
counter=494 SPAWN anchor and player-identity pairing are unchanged.
`serialize.py` composes the granular fields into r6data's flat `gadgets`
list shape at output time. `eval/compare_r6data.py::compare_loadouts()`
gets a one-line fix (strip r6data's raw-hex leak — currently only ever
`MeleeWeapon` — from the reference side before comparing, since this
project never mirrors or resolves that slot).

**Tech Stack:** Python 3.14 stdlib only (no new deps), pytest for tests, `venv\Scripts\python`.

## Global Constraints

- Run everything via `venv\Scripts\python` (bare `python` on this machine is a broken 3.8).
- Zero runtime dependencies — pytest is dev-only.
- Never commit `.rec` files or decompressed streams. Test fixtures are
  synthetic bytes built in test code (see `tests/test_combat.py` for the
  established `_slot()`/`_spawn_record()` pattern); the real-sample
  integration test `skipif`s when the default sample path is absent.
- Strict mode raises `StreamError` with a byte offset; lenient mode records
  a per-record/per-step error dict. Never guess silently — an unresolved
  GameID is an expected `None`, omitted from output.
- Melee weapon is never captured, resolved, or emitted in any form — this
  is a deliberate, permanent scope decision (see design spec), not an
  oversight. A regression test in Task 3 guards against silently
  reintroducing it.
- Branch: this session's research (finding the gadget-name table, and
  finding melee was out of scope) happened directly in the working tree on
  `master`, not yet committed. Task 1's first step creates
  `git checkout -b phase-2-gadgets` and commits that research as the
  branch's first commit — do this **before** any other step in this plan.

---

### Task 1: Commit research findings and generate the static gadget-name table

**Files:**
- Create branch: `phase-2-gadgets` (off `master`)
- Commit (already present, uncommitted, in the working tree):
  `docs/specs/2026-07-16-phase-2-gadgets-decoder-design.md` (corrected
  post-research revision), `tools/research/scratch_gadget_names_derive.py`,
  `tools/research/derived_gadget_names.json`
- Create: `recparser/gadget_names.py`
- Test: `tests/test_gadget_names.py`

**Interfaces:**
- Produces: `GAMEID_TO_GADGET_NAME: dict[int, str]` (197 entries) —
  consumed by Task 3.

- [ ] **Step 1: Create the feature branch**

```
git checkout -b phase-2-gadgets
```

- [ ] **Step 2: Commit this session's research**

The working tree already has the corrected design spec and the research
script/artifact from this session's derivation pass (197 distinct GameIDs,
0 conflicts, correlated against the full 69-round GT corpus). Commit them
as the branch's first commit:

```bash
git add docs/specs/2026-07-16-phase-2-gadgets-decoder-design.md tools/research/scratch_gadget_names_derive.py tools/research/derived_gadget_names.json
git commit -m "docs: derive and validate gadget-name table, correct design spec (melee descoped)"
```

- [ ] **Step 3: Generate the module from the research artifact**

Run this exact command from the repo root (reads
`tools/research/derived_gadget_names.json`, 197 entries):

```
venv\Scripts\python -c "import json; data = json.load(open('tools/research/derived_gadget_names.json')); entries = sorted(((int(k, 16), v) for k, v in data.items())); lines = ['\"\"\"Static GameID -> gadget-name lookup table.', '', 'Independently derived (2026-07-16, phase-2 research session) by', 'correlating recparser-decoded loadout-block GameIDs (OperatorGadget and', 'SecondaryGadget auxHash slots, via the same counter=494 SPAWN-record', 'anchor used for weapon names) against ' + chr(39) + 'r6data' + chr(39) + 's own gadget-name strings', 'across the full 69-round GT corpus. NOT copied from any external project.', 'Covers 197 distinct GameIDs, 0 conflicts across 657 player-round samples', '(after filtering out one entry where r6data itself leaked raw hex instead', 'of a name for that slot - see tools/research/scratch_gadget_names_derive.py).', 'A GameID absent from this table (e.g. a gadget added in a later season)', 'resolves to None, never a guess.', '\"\"\"', '', 'GAMEID_TO_GADGET_NAME: dict[int, str] = {']; lines += [f'    {hex(gid)}: {name!r},' for gid, name in entries]; lines.append('}'); open('recparser/gadget_names.py', 'w').write('\n'.join(lines) + '\n')"
```

- [ ] **Step 4: Verify the generated file**

```
venv\Scripts\python -c "from recparser.gadget_names import GAMEID_TO_GADGET_NAME; print(len(GAMEID_TO_GADGET_NAME)); print(GAMEID_TO_GADGET_NAME[0x37802D170A]); print(GAMEID_TO_GADGET_NAME[0x37802D170C])"
```

Expected output:
```
197
LV EXPLOSIVE LANCE
CLAYMORE
```

- [ ] **Step 5: Write the test**

```python
from recparser.gadget_names import GAMEID_TO_GADGET_NAME


def test_table_has_197_entries():
    assert len(GAMEID_TO_GADGET_NAME) == 197


def test_known_entry_resolves():
    assert GAMEID_TO_GADGET_NAME[0x37802D170A] == "LV EXPLOSIVE LANCE"
    assert GAMEID_TO_GADGET_NAME[0x37802D170C] == "CLAYMORE"


def test_unknown_gameid_absent_not_guessed():
    assert 0xDEADBEEF00 not in GAMEID_TO_GADGET_NAME


def test_no_entry_is_itself_an_unresolved_hex_leak():
    # r6data leaks raw hex when IT can't resolve a slot either (found and
    # filtered during derivation - see scratch_gadget_names_derive.py). A
    # regression here would mean a future re-derivation reintroduced one.
    assert not any(name.startswith("0x") for name in GAMEID_TO_GADGET_NAME.values())
```

- [ ] **Step 6: Run the test**

Run: `venv\Scripts\python -m pytest tests/test_gadget_names.py -v`
Expected: 4 passed

- [ ] **Step 7: Commit**

```bash
git add recparser/gadget_names.py tests/test_gadget_names.py
git commit -m "feat: add independently-derived GameID->gadget-name static table"
```

---

### Task 2: Extend `Loadout` with gadget/reinforcement fields

**Files:**
- Modify: `recparser/combat.py`
- Test: `tests/test_combat.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `Loadout.operator_gadget: str | None = None`,
  `Loadout.secondary_gadget: str | None = None`,
  `Loadout.has_reinforcement: bool = False` — consumed by Task 3 (sets
  them), Task 4 (serializes them).

- [ ] **Step 1: Write the failing test**

Add to `tests/test_combat.py`:

```python
def test_loadout_gadget_fields_default_unset():
    lo = Loadout()
    assert lo.operator_gadget is None
    assert lo.secondary_gadget is None
    assert lo.has_reinforcement is False


def test_loadout_gadget_fields_set():
    lo = Loadout(operator_gadget="BREACHING ROUND", secondary_gadget="FRAG GRENADE",
                 has_reinforcement=True)
    assert lo.operator_gadget == "BREACHING ROUND"
    assert lo.secondary_gadget == "FRAG GRENADE"
    assert lo.has_reinforcement is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v -k gadget_fields`
Expected: FAIL with `TypeError: Loadout.__init__() got an unexpected keyword argument 'operator_gadget'`

- [ ] **Step 3: Implement**

In `recparser/combat.py`, modify the existing `Loadout` dataclass (currently
lines 23-28):

```python
@dataclass
class Loadout:
    username: str = ""
    operator: int = 0
    primary_weapon: str | None = None
    secondary_weapon: str | None = None
    operator_gadget: str | None = None
    secondary_gadget: str | None = None
    has_reinforcement: bool = False
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add recparser/combat.py tests/test_combat.py
git commit -m "feat: add gadget and reinforcement fields to Loadout"
```

---

### Task 3: Decode the three new slots in `read_loadout_spawn`

**Files:**
- Modify: `recparser/combat.py`
- Test: `tests/test_combat.py`

**Interfaces:**
- Consumes: `recparser.gadget_names.GAMEID_TO_GADGET_NAME` (Task 1),
  `Loadout` (Task 2).
- Produces: `read_loadout_spawn` now also sets `operator_gadget`/
  `secondary_gadget`/`has_reinforcement` on the `Loadout` it appends —
  consumed by Task 4 (serialization) and Task 6 (integration test).

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_combat.py` (near the existing `PRIMARY_AUX`/
`SECONDARY_AUX`/`MELEE_AUX` constants):

```python
OPERATOR_GADGET_AUX = 0x1DA32C08
SECONDARY_GADGET_AUX = 0xAFB455D8
REINFORCEMENT_AUX = 0x9B559835


def test_read_loadout_spawn_extracts_gadgets_and_reinforcement():
    block = (_slot(0x37802D170A, OPERATOR_GADGET_AUX)
             + _slot(0x37802D170C, SECONDARY_GADGET_AUX)
             + _slot(0, REINFORCEMENT_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget == "LV EXPLOSIVE LANCE"
    assert lo.secondary_gadget == "CLAYMORE"
    assert lo.has_reinforcement is True


def test_read_loadout_spawn_reinforcement_absent_when_slot_missing():
    block = (_slot(0x37802D170A, OPERATOR_GADGET_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.has_reinforcement is False


def test_read_loadout_spawn_unresolved_gadget_gameid_is_none_not_guessed():
    block = (_slot(0xDEADBEEF00, OPERATOR_GADGET_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget is None


def test_read_loadout_spawn_never_captures_melee_off_zero():
    # Regression guard for the "melee descoped entirely" decision (see
    # design spec) - a MeleeWeapon slot at off==0 (this player's own slot,
    # not the next player's boundary sentinel) must never populate any
    # Loadout field.
    block = (_slot(0x62BFAA4825, MELEE_AUX)      # off == 0, this player's own melee slot
             + _slot(0x1111111111, MELEE_AUX))   # off > 0, terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget is None
    assert lo.secondary_gadget is None
    assert lo.has_reinforcement is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v -k "gadgets_and_reinforcement or reinforcement_absent or unresolved_gadget or never_captures_melee"`
Expected: FAIL — `operator_gadget`/`secondary_gadget` stay `None` and
`has_reinforcement` stays `False` for all cases (the new aux slots aren't
read yet), so the first three tests fail their assertions (the fourth,
`never_captures_melee`, already passes today since melee was never read —
keep it anyway as the regression guard this task establishes going
forward).

- [ ] **Step 3: Implement**

In `recparser/combat.py`, add the import (extend the existing weapon_names
import line):

```python
from .gadget_names import GAMEID_TO_GADGET_NAME
from .weapon_names import GAMEID_TO_WEAPON_NAME
```

Add the three new aux constants alongside the existing ones:

```python
OPERATOR_GADGET_AUX = 0x1DA32C08
SECONDARY_GADGET_AUX = 0xAFB455D8
REINFORCEMENT_AUX = 0x9B559835
```

In `read_loadout_spawn`'s slot-scan loop, add three more `elif` branches
after the existing `SECONDARY_WEAPON_AUX` branch:

```python
        elif aux == OPERATOR_GADGET_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.operator_gadget = GAMEID_TO_GADGET_NAME.get(gid)
        elif aux == SECONDARY_GADGET_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.secondary_gadget = GAMEID_TO_GADGET_NAME.get(gid)
        elif aux == REINFORCEMENT_AUX:
            lo.has_reinforcement = True
```

Do not add a branch for `MELEE_WEAPON_AUX` at `off == 0` — melee is
deliberately never captured (see Global Constraints).

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add recparser/combat.py tests/test_combat.py
git commit -m "feat: decode OperatorGadget/SecondaryGadget/Reinforcement loadout slots"
```

---

### Task 4: Serialize the `gadgets` field in `round_to_dict`

**Files:**
- Modify: `recparser/serialize.py`
- Test: `tests/test_round.py`

**Interfaces:**
- Consumes: `Loadout` (Task 2/3).
- Produces: `round_to_dict(...)["loadouts"][i]["gadgets"]` — consumed by
  Task 5 (eval scoring) and Task 6 (integration test).

- [ ] **Step 1: Write the failing tests**

The existing `test_round_to_dict_includes_loadouts` in `tests/test_round.py`
(lines 81-93) asserts an exact dict without a `gadgets` key — it must be
updated (adding `gadgets` is this task's whole point, so the old assertion
is now wrong, not a regression to preserve). Replace it:

```python
def test_round_to_dict_includes_loadouts():
    st = _state()
    st.combat = CombatState(loadouts=[
        Loadout(username="Xquiset", operator=92270642656, primary_weapon="FMG-9",
                secondary_weapon="Glaive-12"),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["loadouts"] == [{
        "username": "Xquiset",
        "operator": {"name": "Ash", "id": 92270642656},
        "primaryWeapon": "FMG-9",
        "secondaryWeapon": "Glaive-12",
        "gadgets": ["Glaive-12", "FMG-9"],
    }]


def test_round_to_dict_gadgets_include_operator_gadget_secondary_and_reinforcement():
    st = _state()
    st.combat = CombatState(loadouts=[
        Loadout(username="Xquiset", operator=92270642656, primary_weapon="FMG-9",
                secondary_weapon="Glaive-12", operator_gadget="BREACHING ROUND",
                secondary_gadget="FRAG GRENADE", has_reinforcement=True),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["loadouts"][0]["gadgets"] == [
        "BREACHING ROUND", "FRAG GRENADE", "REINFORCEMENT", "Glaive-12", "FMG-9",
    ]


def test_round_to_dict_gadgets_omits_reinforcement_when_absent():
    st = _state()
    st.combat = CombatState(loadouts=[
        Loadout(username="Xquiset", operator=92270642656, primary_weapon="FMG-9",
                secondary_weapon="Glaive-12", operator_gadget="BREACHING ROUND",
                secondary_gadget="FRAG GRENADE", has_reinforcement=False),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert "REINFORCEMENT" not in d["loadouts"][0]["gadgets"]
```

(`test_round_to_dict_loadouts_empty_when_none_decoded`, lines 96-100,
is unaffected — no changes needed there.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v -k round_to_dict_includes_loadouts`
Expected: FAIL with `KeyError: 'gadgets'`

- [ ] **Step 3: Implement**

In `recparser/serialize.py`, replace the existing `_loadout_to_dict`
(currently lines 61-67):

```python
def _loadout_to_dict(lo: Loadout) -> dict:
    gadgets: list[str] = []
    if lo.operator_gadget:
        gadgets.append(lo.operator_gadget)
    if lo.secondary_gadget:
        gadgets.append(lo.secondary_gadget)
    if lo.has_reinforcement:
        gadgets.append("REINFORCEMENT")
    if lo.secondary_weapon:
        gadgets.append(lo.secondary_weapon)
    if lo.primary_weapon:
        gadgets.append(lo.primary_weapon)
    return {
        "username": lo.username,
        "operator": {"name": operator_name(lo.operator), "id": lo.operator},
        "primaryWeapon": lo.primary_weapon,
        "secondaryWeapon": lo.secondary_weapon,
        "gadgets": gadgets,
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add recparser/serialize.py tests/test_round.py
git commit -m "feat: serialize gadgets field in round_to_dict loadouts output"
```

---

### Task 5: Fix `compare_loadouts()` to ignore r6data's raw-hex leaks

**Files:**
- Modify: `eval/compare_r6data.py`
- Test: `tests/test_compare_r6data.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `compare_loadouts()`'s gadgets check now strips any
  `"0x"`-prefixed entry from the **reference** side before comparing —
  consumed by Task 7 (the scored eval run).

- [ ] **Step 1: Write the failing test**

Add to `tests/test_compare_r6data.py`:

```python
def test_gadgets_ignores_ref_raw_hex_leak_for_unresolved_melee_slot():
    ref = [{"playerIndex": 0, "operatorName": "Ash", "primaryWeapon": "FMG-9",
            "secondaryWeapon": "Glaive-12",
            "gadgets": ["BREACHING ROUND", "FRAG GRENADE", "REINFORCEMENT",
                        "0x62BFAA4825", "Glaive-12", "FMG-9"]}]
    ours = [{"username": "alice", "operator": "Ash", "primaryWeapon": "FMG-9",
             "secondaryWeapon": "Glaive-12",
             "gadgets": ["BREACHING ROUND", "FRAG GRENADE", "REINFORCEMENT",
                         "Glaive-12", "FMG-9"]}]
    p, q, mm = compare_loadouts(ours, ref, IDX)
    assert p == q and mm == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_compare_r6data.py -v -k raw_hex_leak`
Expected: FAIL — the mismatch list is non-empty (our list has 5 items, r6data's has 6, so the current `sorted(ours) == sorted(ref)` check fails)

- [ ] **Step 3: Implement**

In `eval/compare_r6data.py`, modify `compare_loadouts()`'s gadgets check
(currently lines 115-120):

```python
        possible += 1
        ref_gadgets = [g for g in (r.get("gadgets") or []) if not g.startswith("0x")]
        if sorted(o.get("gadgets") or []) == sorted(ref_gadgets):
            points += 1
        else:
            mismatches.append(f"loadout {name} gadgets: ours={sorted(o.get('gadgets') or [])} "
                              f"ref={sorted(ref_gadgets)}")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_compare_r6data.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add eval/compare_r6data.py tests/test_compare_r6data.py
git commit -m "fix: ignore r6data's raw-hex melee leak in gadgets comparison"
```

---

### Task 6: Integration test against the real sample

**Files:**
- Modify: `tests/test_round.py`

**Interfaces:**
- Consumes: everything from Tasks 1-4.
- Produces: nothing new — a verification checkpoint before the eval run.

This uses real, already-verified data from the GT reference for this exact
match (`eval/reference-r6data/a3e58861-8764-4cd9-a9e3-5740ebe2ac1c/round-01.json`,
the same round the shipped weapon-name decoder's integration test checks) —
pulled directly from r6data's own `gadgets` field for these 10 players, not
invented.

- [ ] **Step 1: Write the test**

Add to `tests/test_round.py`:

```python
@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_loadouts_gadgets_match_known_values_real_file():
    d = parse_round(SAMPLE)
    by_username = {lo["username"]: lo for lo in d["loadouts"]}
    # (operator gadget, secondary gadget, has reinforcement) per r6data's
    # own gadgets field for this match/round - defenders (first 5) carry
    # Reinforcement, attackers (last 5) don't.
    expected = {
        "marshmei": ("GU MINE", "BULLETPROOF CAMERA", True),
        "Xquiset": ("VIPERSTRIKE MINE (DENARI)", "DEPLOYABLE SHIELD", True),
        "refrag..": ("F-NATT DREAD MINE", "BULLETPROOF CAMERA", True),
        "Effectss.": ("GLANCE SMART GLASSES", "NITRO CELL (WARDEN)", True),
        "GreasyJam": ("SURYA GATE", "BARBED WIRE", True),
        "Yuusha_440": ("BREACHING ROUND", "SHEET CHARGE", False),
        "wiseIdea": ("EE-ONE-D", "FRAG GRENADE", False),
        "xXnice_NinjaXx": ("RAM BU-GI AUTOBREACHER", "SMOKE GRENADE", False),
        "BallCradler": ("TALON-8 CLEAR SHIELD", "FRAG GRENADE", False),
        "WonderWaffles16": ("ARGUS LAUNCHER", "HARD BREACH CHARGE", False),
    }
    assert len(d["loadouts"]) == 10
    for username, (op_gadget, sec_gadget, reinforcement) in expected.items():
        assert username in by_username, f"missing loadout for {username}"
        gadgets = by_username[username]["gadgets"]
        assert op_gadget in gadgets, f"{username} missing operator gadget {op_gadget}"
        assert sec_gadget in gadgets, f"{username} missing secondary gadget {sec_gadget}"
        assert ("REINFORCEMENT" in gadgets) == reinforcement, f"{username} reinforcement"
```

- [ ] **Step 2: Run the test**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v -k gadgets_match_known_values`
Expected: PASS (or SKIPPED if the real sample isn't present in this
environment)

- [ ] **Step 3: Run the full test suite to check for regressions**

Run: `venv\Scripts\python -m pytest -v`
Expected: all pass (or skip where the real sample is absent)

- [ ] **Step 4: Commit**

```bash
git add tests/test_round.py
git commit -m "test: verify gadgets decoder against known Border-match values"
```

---

### Task 7: Run the r6data-scored eval and triage the known gaps

**Files:**
- Create: `eval/generate_gadget_triage.py` (one-time eval-infrastructure
  script, same category as `eval/generate_loadout_triage.py` — dev-only,
  not shipped)
- Modify: `eval/mismatch-triage.json`
- Modify: `docs/research/phase-2-findings.md`

**Interfaces:**
- Consumes: `recparser.match.parse_match`,
  `eval.compare_r6data.compare_loadouts`, `eval.compare_r6data.index_to_name`
  (all existing).
- Produces: an updated `eval/mismatch-triage.json` and a recorded eval
  score — no new runtime interfaces.

The ~657 pre-existing triage entries from the weapon-name-decoder plan
(`"gadgets not in this slice's scope (session 7)"`) will naturally stop
matching once this decoder emits real gadget data — `apply_triage()` keys
on the literal mismatch `detail` string, which changes now that `ours=` is
no longer always `[]`. They become harmlessly orphaned, not silently wrong;
no cleanup of them is required by this task.

Two gap categories are expected and safe to auto-triage: (a) a gadget
GameID absent from the 197-entry table (a name added in a season after this
table was built — same shape as the weapon-name decoder's 5 unresolved
weapon GameIDs), and (b) a gadgets-field mismatch caused by an *already-known*
unresolved weapon GameID (one of the 5 documented in
`docs/research/phase-2-findings.md`'s weapon-name session) — since our
gadgets list omits an unresolved primary/secondary weapon name that r6data's
list still includes, this is the same root cause surfacing in a second
field, not a new defect.

- [ ] **Step 1: Run the eval once to see the raw picture**

Run: `venv\Scripts\python eval\run_eval_r6data.py`

Expected: prints per-match percentages and a `TOTAL raw=... net=...` line;
note the `unexplainedCount`.

- [ ] **Step 2: Write the triage-generation script**

```python
"""One-time (re-runnable) triage generator for the gadgets decoder's known
gaps: a gadget GameID absent from the 197-entry table, and gadgets-field
mismatches caused by the weapon-name decoder's already-known unresolved
weapon GameIDs. Dev-only, never imported by shipped code - same category as
eval/generate_loadout_triage.py.

Usage: venv\\Scripts\\python eval\\generate_gadget_triage.py
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare_r6data import compare_loadouts, index_to_name  # noqa: E402
from recparser.gadget_names import GAMEID_TO_GADGET_NAME  # noqa: E402
from recparser.match import parse_match  # noqa: E402

REF_DIR = REPO / "eval" / "reference-r6data"
KNOWN_NAMES = set(GAMEID_TO_GADGET_NAME.values())
MISMATCH_RE = re.compile(r"^loadout (.+) gadgets: ours=(\[.*\]) ref=(\[.*\])$")


def unresolved_names(mismatch_ours: list, mismatch_ref: list) -> list[str]:
    """Names r6data has that we don't - each must be explained (gadget
    table gap or already-known weapon-name gap) to auto-triage this line."""
    return [n for n in mismatch_ref if n not in mismatch_ours]


def main() -> int:
    manifest = json.loads((REF_DIR / "manifest.json").read_text())
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    triage_path = REPO / "eval" / "mismatch-triage.json"
    triage = json.loads(triage_path.read_text())
    existing_keys = {(e.get("matchId"), e.get("round"), e.get("field"), e.get("detail"))
                     for e in triage["entries"]}

    added = 0
    left_unexplained = 0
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
                m = MISMATCH_RE.match(detail)
                if not m:
                    continue  # not a gadgets-field mismatch - leave alone
                ours_list = json.loads(m.group(2).replace("'", '"'))
                ref_list = json.loads(m.group(3).replace("'", '"'))
                missing = unresolved_names(ours_list, ref_list)
                if not missing or not all(
                        name not in KNOWN_NAMES for name in missing):
                    left_unexplained += 1
                    continue  # a real, unexplained mismatch - don't triage it
                key = (uuid, n, "loadouts", detail)
                if key in existing_keys:
                    continue
                triage["entries"].append({
                    "matchId": uuid, "round": n, "field": "loadouts",
                    "detail": detail, "verdict": "ours-bug",
                    "note": f"gadget/weapon name(s) not in static table: {missing}",
                })
                existing_keys.add(key)
                added += 1

    triage_path.write_text(json.dumps(triage, indent=2))
    print(f"added {added} triage entries, left {left_unexplained} unexplained "
          f"for manual investigation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 3: Run it**

Run: `venv\Scripts\python eval\generate_gadget_triage.py`
Expected: prints `added N triage entries, left M unexplained for manual
investigation`

- [ ] **Step 4: Re-run the eval and record the result**

Run: `venv\Scripts\python eval\run_eval_r6data.py`

Check the `TOTAL raw=... net=...` line and `unexplainedCount`:
- If `unexplainedCount == 0`: the gadgets field is clean, as expected.
- **If `unexplainedCount > 0`**: read the printed mismatches (or the
  `eval/results/r6data-*.json` file's `unexplained` list) — these are
  *real* mismatches the triage script correctly left alone (e.g. a gadget
  name r6data resolves differently than expected, or a genuine decode bug).
  Investigate before proceeding; do not add a blanket triage rule to
  silence them.

- [ ] **Step 5: Record the scored run in the findings doc**

Append to `docs/research/phase-2-findings.md` (new dated section) the
actual numbers from Step 4's run: raw%, net%, unexplained count, and the
triage entry count added. Reference this plan and the design spec. Also
record the melee-weapon finding (GameID varies per operator, cosmetic skin
choice, not resolvable via a simple operator lookup as originally assumed —
descoped per user decision) since it's a real, useful negative result in
the same vein as the weapon-name decoder's falsified hypotheses.

- [ ] **Step 6: Commit**

```bash
git add eval/generate_gadget_triage.py eval/mismatch-triage.json docs/research/phase-2-findings.md
git commit -m "feat: score gadgets decoder against r6data, triage known gaps"
```

---

### Task 8: Close out the weapons/loadouts milestone

**Files:**
- Modify: `CHANGELOG.md`
- Modify: `CLAUDE.md` (roadmap status column)

**Interfaces:**
- Consumes: the eval numbers recorded in Task 7.
- Produces: nothing new — documentation only.

This is the one field the weapons/loadouts milestone was waiting on (per
`docs/specs/2026-07-15-phase-2-weapon-name-decoder-design.md`'s explicit
deferral). With this task done, that sub-milestone is fully closed — Phase
2 overall is **not** done yet (shots productionization is still open), so
the roadmap's Phase 2 row stays as an in-progress status, just noting the
weapons/loadouts piece specifically.

- [ ] **Step 1: Update `CHANGELOG.md`**

Add a new dated entry under the `## Unreleased` section (above the existing
phase-2-infrastructure entry, matching the existing entry style), using the
actual numbers recorded in Task 7 Step 5 in place of the placeholders shown
here:

```markdown
### Weapons/loadouts milestone closed: gadgets decoder (2026-07-16)

- `recparser` now emits `gadgets` per loadout (operator gadget, secondary
  gadget, `"REINFORCEMENT"` when present) via an independently-derived
  197-entry `GameID -> name` table (`recparser/gadget_names.py`), zero
  runtime r6data dependency — same SPAWN-anchor decode used for
  primary/secondary weapons.
- Melee weapon intentionally not decoded: found to be a cosmetic,
  player-chosen skin slot (not operator-determined as originally assumed)
  during this session's research — descoped permanently, not deferred.
- r6data-scored eval: raw=X%/net=Y% (fill in from Task 7's run), `loadouts`
  field fully explained (0 unexplained) after fixing
  `compare_loadouts()`'s gadgets check to ignore r6data's own raw-hex leak
  for the (never-mirrored) melee slot.
- Closes the weapons/loadouts milestone opened by the 2026-07-14
  phase-2-hits-shots-weapons design spec.
```

- [ ] **Step 2: Update the roadmap in `CLAUDE.md`**

In the `## Roadmap & status` table's Phase 2 row, update the status cell to
note the weapons/loadouts sub-milestone is closed while shots remains open,
e.g. (adjust wording to fit the existing table's terse style):

```
| 2 | Crack shot/hit records (RE vs r6data's stored `hits`) | weapons/loadouts done (incl. gadgets, 2026-07-16); shots productionization open |
```

- [ ] **Step 3: Commit**

```bash
git add CHANGELOG.md CLAUDE.md
git commit -m "docs: close weapons/loadouts milestone in changelog and roadmap"
```

---

## Out of scope (this plan)

- **Melee weapon / knife skin resolution** — permanently descoped per user
  decision (2026-07-16), see design spec. Not mirrored, not resolved.
- `equipmentSwitches` (mid-round loadout changes) — not researched, not
  part of this schema slice.
- Root-causing the 9-vs-10 counter=494 count mismatch in
  `Match-2026-07-12_19-21-59-21844` — pre-existing, unrelated to this plan.
- Weapon-EID→player attribution for `shots` — a distinct, still-open
  problem from prior sessions.
- Resolving the operator-suffix gadget-name variants
  (`"NITRO CELL (BANDIT)"` etc.) beyond what the correlation already
  produced — the derivation treated them as genuinely distinct GameIDs,
  which the 0-conflict result validates; no further work identified.
