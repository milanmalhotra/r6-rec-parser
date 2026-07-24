# Issue #18 Loadout Attribution Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix `derive_loadout_attribution()` in `recparser/round.py`, which
currently mis-pairs loadout blocks with usernames via a positional `zip()`
that assumes `st.combat.loadouts` (stream order) and `st.header.players`
(header-block + live-append order) share one ordering — they don't (issue
#18, `docs/research/phase-2-findings.md` session 12). Replace with real
per-block identification via each block's already-decoded, operator-unique
`operator_gadget` GameID, matched against a corpus-derived static table.
Full design: `docs/specs/2026-07-23-issue-18-loadout-attribution-fix-design.md`.

**Architecture:** Three-pass algorithm inside `derive_loadout_attribution`:
(1) exact GID match against `OPERATOR_GADGET_IDS` for players with known
operators, (2) safe single-leftover elimination, (3) Sentry/Striker
generic-gadget + team-role heuristic for exactly-two leftovers. Anything
still unresolved becomes a per-player `_errors` entry (strict mode: raises;
lenient mode: recorded, entry dropped from `loadouts[]`) — never a silent
guess, matching the `read_hits`/`read_shots`/`read_positions` pattern
already in `round.py`.

**Tech Stack:** Pure Python 3.14 (stdlib only), pytest for tests.

## Global Constraints

- Run all Python via `venv\Scripts\python` (bare `python` on this machine is
  a broken 3.8).
- Zero runtime dependencies — pytest is dev-only, do not add packages.
- Never commit `.rec` files or decompressed streams. All tests use synthetic
  byte fixtures built in test code, following `tests/test_combat.py`'s
  `_slot`/`_spawn_record` pattern and `tests/test_round.py`'s `_state`/
  `HeaderPlayer` pattern.
- Parsers must not guess silently: strict mode raises with context, lenient
  mode records a per-record error. This plan's new algorithm must uphold
  that contract at the *per-player* level, not just per-round.
- Commit after each task (this branch, `issue-18-loadout-attribution`, is a
  standing exception to the "ask before commit" rule per CLAUDE.md/
  subagent-driven execution).

---

### Task 1: `Loadout.operator_gadget_gid` — expose the raw GameID

**Files:**
- Modify: `recparser/combat.py` (`Loadout` dataclass, `read_loadout_spawn`)
- Test: `tests/test_combat.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `Loadout.operator_gadget_gid: int | None` — the raw GameID
  behind the already-resolved `operator_gadget` name field. Task 3 matches
  on this.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_combat.py`, near `test_loadout_gadget_fields_default_unset`:

```python
def test_loadout_gadget_gid_field_default_unset():
    lo = Loadout()
    assert lo.operator_gadget_gid is None


def test_read_loadout_spawn_extracts_operator_gadget_gid():
    block = (_slot(0x37802D170A, OPERATOR_GADGET_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))  # terminates the scan
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget_gid == 0x37802D170A


def test_read_loadout_spawn_gid_set_even_when_name_unresolved():
    # The raw GID must survive even for a GameID not yet in
    # gadget_names.py's static table - the attribution match in Task 3
    # needs it regardless of whether the name resolved.
    block = (_slot(0xDEADBEEF00, OPERATOR_GADGET_AUX)
             + _slot(0x62BFAA4825, MELEE_AUX))
    data = _spawn_record(494, block)
    st = RoundState(header=Header())
    st.combat = CombatState()
    read_loadout_spawn(ByteReader(data, 16), st)
    (lo,) = st.combat.loadouts
    assert lo.operator_gadget is None          # name still unresolved
    assert lo.operator_gadget_gid == 0xDEADBEEF00  # but raw gid is kept
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -k operator_gadget_gid -v`
Expected: FAIL — `AttributeError: 'Loadout' object has no attribute
'operator_gadget_gid'`.

- [ ] **Step 3: Implement**

In `recparser/combat.py`, add the field to `Loadout` (after
`operator_gadget: str | None = None`):

```python
    operator_gadget_gid: int | None = None
```

In `read_loadout_spawn`, in the `elif aux == OPERATOR_GADGET_AUX:` branch,
change:

```python
        elif aux == OPERATOR_GADGET_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.operator_gadget = GAMEID_TO_GADGET_NAME.get(gid)
```

to:

```python
        elif aux == OPERATOR_GADGET_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.operator_gadget_gid = gid
            lo.operator_gadget = GAMEID_TO_GADGET_NAME.get(gid)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v`
Expected: PASS — all tests, including every pre-existing one.

- [ ] **Step 5: Commit**

```bash
git add recparser/combat.py tests/test_combat.py
git commit -m "feat: expose raw operator_gadget GameID on Loadout (#18)"
```

---

### Task 2: `recparser/operator_gadget_ids.py` — corpus-derived static table

**Files:**
- Create: `recparser/operator_gadget_ids.py`
- Test: `tests/test_operator_gadget_ids.py` (new file)

**Interfaces:**
- Consumes: nothing.
- Produces: `OPERATOR_GADGET_IDS: dict[int, int]` (operator id -> unique
  gadget GameID), `SENTRY_ID: int`, `STRIKER_ID: int`,
  `DEFENDER_GENERIC_GADGETS: frozenset[str]` — all importable from
  `recparser.operator_gadget_ids`. Task 3 consumes all four.

- [ ] **Step 1: Write the failing test**

Create `tests/test_operator_gadget_ids.py`:

```python
from recparser.operator_gadget_ids import (
    DEFENDER_GENERIC_GADGETS, OPERATOR_GADGET_IDS, SENTRY_ID, STRIKER_ID,
)


def test_table_has_no_duplicate_gadget_ids():
    gids = list(OPERATOR_GADGET_IDS.values())
    assert len(gids) == len(set(gids))


def test_table_is_reasonably_populated():
    # Corpus-derived (docs/specs/2026-07-23-issue-18-loadout-attribution-fix-design.md):
    # 55 operators at derivation time. Floor, not an exact count - the table
    # is expected to grow as more replay data is added.
    assert len(OPERATOR_GADGET_IDS) >= 50


def test_sentry_striker_excluded_from_table():
    # Confirmed no unique gadget exists for either - must never be guessed.
    assert SENTRY_ID not in OPERATOR_GADGET_IDS
    assert STRIKER_ID not in OPERATOR_GADGET_IDS


def test_known_operator_maps_to_known_gadget():
    from recparser.ids import OPERATORS
    aruni_id = next(oid for oid, name in OPERATORS.items() if name == "Aruni")
    from recparser.gadget_names import GAMEID_TO_GADGET_NAME
    assert GAMEID_TO_GADGET_NAME[OPERATOR_GADGET_IDS[aruni_id]] == "SURYA GATE"


def test_defender_generic_gadgets_set():
    assert "BARBED WIRE" in DEFENDER_GENERIC_GADGETS
    assert "BULLETPROOF CAMERA" in DEFENDER_GENERIC_GADGETS
    assert "BREACHING ROUND" not in DEFENDER_GENERIC_GADGETS  # attacker-only, sanity check
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_operator_gadget_ids.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named
'recparser.operator_gadget_ids'`.

- [ ] **Step 3: Create the data file**

Create `recparser/operator_gadget_ids.py`:

```python
"""Operator -> unique-gadget-GameID table, derived purely from cross-round
data (not hand-typed domain knowledge - see
docs/specs/2026-07-23-issue-18-loadout-attribution-fix-design.md for the
derivation method and docs/research/phase-2-findings.md session 12/13 for
the investigation that found the loadout-attribution bug this closes).

Each operator's `operator_gadget` slot (AUX 0x1DA32C08 in combat.py) is
exclusive to them by Siege's own game design - no two operators share a
gadget there. This table was built by tallying, across every local match
(135 usable rounds), which GameID appears in that slot whenever an operator
is present, keeping only entries where one candidate dominates (>=70% of
that operator's rounds, beating the runner-up by >=2 occurrences). 56
operator ids cleared that bar with zero GID collisions - a strong
internal-consistency check - but one of the 56, id 444310693746, is
r6data's known anonymized "Solid Snake" placeholder (a pre-existing,
documented gap in recparser/ids.py's OPERATORS table, unrelated to this
fix) rather than a stable single real operator across matches, so it is
excluded here. 55 entries below.

Deliberately NOT exhaustive: operators with too little local data to clear
the confidence bar are left out rather than guessed - recparser/round.py's
derive_loadout_attribution() falls back to safe elimination / an honest
per-player error for anyone missing here. Extend this table the same way
(more replay data -> re-run the derivation) rather than adding entries by
hand.
"""

# operator_id -> unique operator_gadget GameID
OPERATOR_GADGET_IDS: dict[int, int] = {
    104189664390: 263102439738,  # Ace
    104189662071: 348621050630,  # Alibi
    104189664704: 282357292860,  # Aruni
    92270642656: 310236830759,  # Ash
    378305069945: 373332376744,  # Azami
    92270642526: 382651791603,  # Bandit
    92270642136: 412054322144,  # Blackbeard
    92270642539: 303618727677,  # Blitz
    288200866821: 392233470736,  # Brava
    92270642474: 248730155884,  # Buck
    92270642682: 363107682601,  # Castle
    92270644241: 238373640504,  # Caveira
    374667787816: 402828613593,  # Deimos
    374667787937: 424122402879,  # Denari
    92270644007: 310236847762,  # Doc
    92270644267: 319577383929,  # Dokkaebi
    92270642214: 238373640722,  # Echo
    92270644163: 238373640774,  # Ela
    288200867339: 393596493700,  # Fenrir
    104189661965: 319577384001,  # Finka
    328397386974: 319577330914,  # Flores
    92270642032: 238373640936,  # Fuze
    92270642084: 327947389287,  # Glaz
    104189663698: 375624856243,  # Goyo
    174977508808: 238373641084,  # Gridlock
    374667788042: 385049526227,  # Grim
    92270642604: 238373641295,  # Jager
    161289666230: 238373641367,  # Kaid
    104189663920: 238373639946,  # Kali
    92270641980: 367232063010,  # Kapkan
    92270642266: 348621045299,  # Lesion
    104189661861: 319577384075,  # Lion
    104189664273: 357494096310,  # Melusi
    92270644033: 238373641701,  # Montagne
    174977508820: 310236856488,  # Mozzie
    92270642318: 238373641786,  # Mute
    161289666248: 248730227053,  # Nomad
    288200867444: 365494634552,  # Osa
    395943091136: 397807658736,  # Ram
    386098331923: 413521668058,  # Rauora
    92270642396: 339570004345,  # Smoke
    391752120891: 387456837682,  # Solis
    92270642422: 434312742685,  # Thatcher
    92270642760: 238373642425,  # Thermite
    373711624351: 365494678721,  # Thorn
    288200867351: 357187766713,  # Thunderbird
    288200867549: 399508320710,  # Tubarao
    92270644111: 238373642489,  # Twitch
    92270642188: 238373642557,  # Valkyrie
    92270644293: 288832246294,  # Vigil
    104189663803: 238373639961,  # Wamai
    104189662920: 238373642676,  # Warden
    92270642292: 354800321934,  # Ying
    291191151607: 310236857403,  # Zero
    92270644189: 310236859030,  # Zofia
}

# Recruit's Y10+ split - flexible-loadout operators with no unique gadget by
# design. Confirmed by the derivation itself (both show flat, near-random
# vote distributions across every candidate) and by the project owner.
# NEVER add these to OPERATOR_GADGET_IDS - see derive_loadout_attribution's
# dedicated fallback pass instead.
SENTRY_ID = 409899350403
STRIKER_ID = 409899350463

# The shared/common secondary-gadget pool available to (most) DEFENSE-side
# operators - used only to disambiguate a Sentry-vs-Striker leftover pair
# when both remain unattributed after the main table pass (project-owner
# guidance, issue #18).
DEFENDER_GENERIC_GADGETS = frozenset({
    "BARBED WIRE", "BULLETPROOF CAMERA", "DEPLOYABLE SHIELD",
    "OBSERVATION BLOCKER", "IMPACT GRENADE", "NITRO CELL",
    "PROXIMITY ALARM",
})
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_operator_gadget_ids.py -v`
Expected: PASS — all 5 tests.

- [ ] **Step 5: Commit**

```bash
git add recparser/operator_gadget_ids.py tests/test_operator_gadget_ids.py
git commit -m "feat: corpus-derived operator->unique-gadget GameID table (#18)"
```

---

### Task 3: Rewrite `derive_loadout_attribution`

**Files:**
- Modify: `recparser/round.py` (`derive_loadout_attribution`, its call site
  in `parse_round`)
- Test: `tests/test_round.py`

**Interfaces:**
- Consumes: `Loadout.operator_gadget_gid` (Task 1), `OPERATOR_GADGET_IDS`/
  `SENTRY_ID`/`STRIKER_ID`/`DEFENDER_GENERIC_GADGETS` (Task 2).
- Produces: `derive_loadout_attribution(st, strict, errors) -> None` — new
  signature (was `(st) -> None`, raised `StreamError` unconditionally on
  count mismatch). Callers: only `parse_round` (no other call sites in the
  codebase — verified via `grep -rn derive_loadout_attribution recparser/`).

- [ ] **Step 1: Write the failing tests**

Replace `test_derive_loadout_attribution_pairs_by_order` and
`test_derive_loadout_attribution_raises_on_count_mismatch` in
`tests/test_round.py` with:

```python
def test_derive_loadout_attribution_matches_by_gadget_gid_not_position():
    # Reproduces the actual bug shape (issue #18): st.combat.loadouts is in
    # a DIFFERENT order than st.header.players. The old positional zip()
    # would swap alice/bob; gid-based matching must not.
    from recparser.operator_gadget_ids import OPERATOR_GADGET_IDS
    from recparser.ids import OPERATORS
    aruni_id = next(oid for oid, name in OPERATORS.items() if name == "Aruni")
    ash_id = next(oid for oid, name in OPERATORS.items() if name == "Ash")
    aruni_gid = OPERATOR_GADGET_IDS[aruni_id]
    ash_gid = OPERATOR_GADGET_IDS[ash_id]

    st = _state()
    st.header.players = [
        HeaderPlayer(username="alice", operator=aruni_id),
        HeaderPlayer(username="bob", operator=ash_id),
    ]
    # Deliberately OUT OF ORDER vs. header.players - bob's (Ash's) block
    # appears first in stream order.
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="R4-C", operator_gadget_gid=ash_gid),
        Loadout(primary_weapon="Mk 14 EBR", operator_gadget_gid=aruni_gid),
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=True, errors=errors)
    by_username = {lo.username: lo for lo in st.combat.loadouts}
    assert by_username["alice"].primary_weapon == "Mk 14 EBR"
    assert by_username["bob"].primary_weapon == "R4-C"
    assert errors == []


def test_derive_loadout_attribution_single_leftover_elimination():
    # carol's operator isn't in OPERATOR_GADGET_IDS (use an id guaranteed
    # absent) - but she's the only unresolved player against the only
    # unresolved block, so elimination safely assigns her.
    from recparser.operator_gadget_ids import OPERATOR_GADGET_IDS
    UNKNOWN_OP_ID = max(OPERATOR_GADGET_IDS) + 999  # guaranteed not in the table
    st = _state()
    st.header.players = [HeaderPlayer(username="carol", operator=UNKNOWN_OP_ID)]
    st.combat = CombatState(loadouts=[Loadout(primary_weapon="MP7")])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=True, errors=errors)
    assert st.combat.loadouts[0].username == "carol"
    assert errors == []


def test_derive_loadout_attribution_sentry_striker_by_generic_gadget():
    from recparser.operator_gadget_ids import SENTRY_ID, STRIKER_ID
    st = _state()
    st.header.teams[1].role = "Defense"
    st.header.teams[0].role = "Attack"
    st.header.players = [
        HeaderPlayer(username="dave", operator=SENTRY_ID, team_index=1),
        HeaderPlayer(username="erin", operator=STRIKER_ID, team_index=0),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="P90", secondary_gadget="FRAG GRENADE"),   # attacker pool -> erin/Striker
        Loadout(primary_weapon="AUG A3", secondary_gadget="BARBED WIRE"),  # defender pool -> dave/Sentry
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=True, errors=errors)
    by_username = {lo.username: lo for lo in st.combat.loadouts}
    assert by_username["dave"].primary_weapon == "AUG A3"
    assert by_username["erin"].primary_weapon == "P90"
    assert errors == []


def test_derive_loadout_attribution_sentry_striker_team_role_mismatch_fails_loud():
    # Gadget content clearly disambiguates, but the players' actual team
    # roles contradict Sentry-must-be-Defense/Striker-must-be-Attack - the
    # cross-check must reject this rather than trust the gadget signal alone.
    from recparser.operator_gadget_ids import SENTRY_ID, STRIKER_ID
    st = _state()
    st.header.teams[1].role = "Attack"   # wrong: Sentry's team must be Defense
    st.header.teams[0].role = "Defense"  # wrong: Striker's team must be Attack
    st.header.players = [
        HeaderPlayer(username="dave", operator=SENTRY_ID, team_index=1),
        HeaderPlayer(username="erin", operator=STRIKER_ID, team_index=0),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="P90", secondary_gadget="FRAG GRENADE"),
        Loadout(primary_weapon="AUG A3", secondary_gadget="BARBED WIRE"),
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=False, errors=errors)
    assert st.combat.loadouts == []
    assert len(errors) == 2


def test_derive_loadout_attribution_sentry_striker_signal_conflict_fails_loud():
    # Both leftover blocks show a defender-generic gadget (or neither does)
    # - team-role and gadget-content signals can't agree, so this must fail
    # loud rather than guess.
    from recparser.operator_gadget_ids import SENTRY_ID, STRIKER_ID
    st = _state()
    st.header.teams[1].role = "Defense"
    st.header.teams[0].role = "Attack"
    st.header.players = [
        HeaderPlayer(username="dave", operator=SENTRY_ID, team_index=1),
        HeaderPlayer(username="erin", operator=STRIKER_ID, team_index=0),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="P90", secondary_gadget="BARBED WIRE"),
        Loadout(primary_weapon="AUG A3", secondary_gadget="BARBED WIRE"),
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=False, errors=errors)
    assert st.combat.loadouts == []  # neither resolved
    assert len(errors) == 2


def test_derive_loadout_attribution_lenient_drops_unresolved_keeps_resolved():
    from recparser.operator_gadget_ids import OPERATOR_GADGET_IDS
    from recparser.ids import OPERATORS
    aruni_id = next(oid for oid, name in OPERATORS.items() if name == "Aruni")
    UNKNOWN_OP_ID = max(OPERATOR_GADGET_IDS) + 999
    st = _state()
    st.header.players = [
        HeaderPlayer(username="alice", operator=aruni_id),
        HeaderPlayer(username="bob", operator=UNKNOWN_OP_ID),
        HeaderPlayer(username="carol", operator=UNKNOWN_OP_ID + 1),
    ]
    st.combat = CombatState(loadouts=[
        Loadout(primary_weapon="Mk 14 EBR",
                operator_gadget_gid=OPERATOR_GADGET_IDS[aruni_id]),
        Loadout(primary_weapon="unresolvable-1"),
        Loadout(primary_weapon="unresolvable-2"),
    ])
    errors: list[dict] = []
    derive_loadout_attribution(st, strict=False, errors=errors)
    assert [lo.username for lo in st.combat.loadouts] == ["alice"]
    assert len(errors) == 2
    assert all(e["listener"] == "loadout_attribution" for e in errors)


def test_derive_loadout_attribution_strict_raises_on_any_unresolved():
    from recparser.operator_gadget_ids import OPERATOR_GADGET_IDS
    UNKNOWN_OP_ID = max(OPERATOR_GADGET_IDS) + 999
    st = _state()
    st.header.players = [HeaderPlayer(username="carol", operator=UNKNOWN_OP_ID),
                         HeaderPlayer(username="dan", operator=UNKNOWN_OP_ID + 1)]
    st.combat = CombatState(loadouts=[Loadout(), Loadout()])
    try:
        derive_loadout_attribution(st, strict=True, errors=[])
        assert False, "expected StreamError"
    except StreamError:
        pass
```

Remove `test_parse_round_lenient_records_error_and_empties_loadouts_on_mismatch`
and `test_parse_round_strict_raises_on_loadout_count_mismatch` (and their
shared `_patch_mismatched_loadout_patterns` helper if nothing else uses it —
check with `grep -n _patch_mismatched_loadout_patterns tests/test_round.py`
first) — a 1-vs-2 count mismatch is no longer a hard-fail shape under the
new algorithm (it degrades to per-player errors, already covered by
`test_derive_loadout_attribution_lenient_drops_unresolved_keeps_resolved`
and `_strict_raises_on_any_unresolved` above at the unit level).

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_round.py -k derive_loadout_attribution -v`
Expected: FAIL — `TypeError: derive_loadout_attribution() missing 2 required
positional arguments: 'strict' and 'errors'` for every new test.

- [ ] **Step 3: Implement**

In `recparser/round.py`, add the import:

```python
from .operator_gadget_ids import (
    DEFENDER_GENERIC_GADGETS, OPERATOR_GADGET_IDS, SENTRY_ID, STRIKER_ID,
)
```

Replace `derive_loadout_attribution` entirely:

```python
def _try_resolve_sentry_striker(players, teams, unmatched_player_idxs,
                                unmatched_loadouts) -> bool:
    """Exactly-two-leftover case (issue #18): Sentry/Striker have no unique
    gadget, so disambiguate by generic secondary-gadget content cross-checked
    against team role. Returns True if resolved (mutates the loadouts
    in-place), False if the signals don't agree - caller must not guess."""
    ops = {players[i].operator for i in unmatched_player_idxs}
    if ops != {SENTRY_ID, STRIKER_ID}:
        return False
    sentry_idx = next(i for i in unmatched_player_idxs
                      if players[i].operator == SENTRY_ID)
    striker_idx = next(i for i in unmatched_player_idxs
                       if players[i].operator == STRIKER_ID)
    if teams[players[sentry_idx].team_index].role != "Defense":
        return False
    if teams[players[striker_idx].team_index].role != "Attack":
        return False
    defender_blocks = [lo for lo in unmatched_loadouts
                       if lo.secondary_gadget in DEFENDER_GENERIC_GADGETS]
    attacker_blocks = [lo for lo in unmatched_loadouts if lo not in defender_blocks]
    if len(defender_blocks) != 1 or len(attacker_blocks) != 1:
        return False  # both/neither show the signal - can't disambiguate
    defender_blocks[0].username = players[sentry_idx].username
    defender_blocks[0].operator = SENTRY_ID
    attacker_blocks[0].username = players[striker_idx].username
    attacker_blocks[0].operator = STRIKER_ID
    return True


def derive_loadout_attribution(st: RoundState, strict: bool,
                               errors: list[dict]) -> None:
    """Pairs each raw loadout block (recorded in spawn-event stream order,
    unrelated to st.header.players' order - see issue #18 /
    docs/research/phase-2-findings.md session 12) with the correct
    username, using each block's operator-exclusive operator_gadget_gid
    against the corpus-derived OPERATOR_GADGET_IDS table rather than
    positional order. A single remaining leftover pair is safely resolved
    by elimination (mathematically forced, not a guess); an exactly-two
    leftover Sentry/Striker pair is resolved via generic-gadget content
    (issue #18). Anything else unresolved is an honest per-player error -
    strict mode raises on the first one found, lenient mode records one
    entry per unresolved player and drops that player from the output."""
    players = st.header.players
    unmatched_loadouts = list(st.combat.loadouts)
    unmatched_idxs = list(range(len(players)))
    resolved: list = []

    for i in list(unmatched_idxs):
        expected_gid = OPERATOR_GADGET_IDS.get(players[i].operator)
        if expected_gid is None:
            continue
        matches = [lo for lo in unmatched_loadouts
                  if lo.operator_gadget_gid == expected_gid]
        if len(matches) != 1:
            continue  # 0 or >1 candidates - do not guess
        lo = matches[0]
        lo.username, lo.operator = players[i].username, players[i].operator
        resolved.append(lo)
        unmatched_loadouts.remove(lo)
        unmatched_idxs.remove(i)

    if len(unmatched_idxs) == 1 and len(unmatched_loadouts) == 1:
        i, lo = unmatched_idxs[0], unmatched_loadouts[0]
        lo.username, lo.operator = players[i].username, players[i].operator
        resolved.append(lo)
        unmatched_loadouts.clear()
        unmatched_idxs.clear()
    elif len(unmatched_idxs) == 2 and len(unmatched_loadouts) == 2:
        if _try_resolve_sentry_striker(players, st.header.teams, unmatched_idxs, unmatched_loadouts):
            resolved.extend(unmatched_loadouts)
            unmatched_loadouts.clear()
            unmatched_idxs.clear()

    for i in unmatched_idxs:
        msg = f"could not attribute loadout for {players[i].username!r}"
        if strict:
            raise StreamError(msg)
        errors.append({"listener": "loadout_attribution", "offset": None,
                       "error": msg})

    st.combat.loadouts = resolved
```

In `parse_round`, replace the current call site:

```python
    try:
        derive_loadout_attribution(st)
    except StreamError as e:
        if strict:
            raise
        errors.append({"listener": "loadout_attribution", "offset": None, "error": str(e)})
        st.combat.loadouts = []
```

with:

```python
    derive_loadout_attribution(st, strict, errors)
```

(No `try`/`except` needed at the call site anymore — `derive_loadout_attribution`
now owns its own strict/lenient contract internally, same pattern as
`read_hits`/`read_shots`/`read_positions` immediately above it in this
function... except those three DO still wrap their calls in `try/except`
because they can raise for a *different, unconditional* reason - a totally
absent clock table - regardless of the `strict` flag. `derive_loadout_attribution`
has no such unconditional-failure case, so no wrapping `try/except` is
needed at its call site.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v`
Expected: FAIL for `test_loadouts_match_known_weapons_real_file` and
`test_loadouts_gadgets_match_known_values_real_file` (they assert the OLD,
scrambled values — fixed in Task 4). Every other test in the file, including
all six new ones, should PASS.

- [ ] **Step 5: Commit**

```bash
git add recparser/round.py tests/test_round.py
git commit -m "fix: derive_loadout_attribution matches by operator_gadget_gid, not stream position (#18)"
```

---

### Task 4: Fix the real-file integration tests + eval + docs

**Files:**
- Modify: `tests/test_round.py` (`test_loadouts_match_known_weapons_real_file`,
  `test_loadouts_gadgets_match_known_values_real_file`)
- Modify: `CHANGELOG.md`, `docs/research/phase-2-findings.md`

**Interfaces:**
- Consumes: the fixed `derive_loadout_attribution` (Task 3).
- Produces: corrected integration-test expectations, an eval run, doc
  updates. No new code interfaces.

- [ ] **Step 1: Update the two real-file tests with the CORRECT mapping**

These two tests currently assert the pre-fix, scrambled values. Replace
both `expected` dicts in `tests/test_round.py`
(`test_loadouts_match_known_weapons_real_file`,
`test_loadouts_gadgets_match_known_values_real_file`) with the
gadget-identity-verified correct mapping from
`docs/research/phase-2-findings.md` session 12 (Border R01):

```python
    expected = {
        "marshmei": ("Mk 14 EBR", "PRB92"),
        "Xquiset": ("R4-C", "M45 MEUSOC"),
        "refrag..": ("417", "P9"),
        "Effectss.": ("R4-C", "MK1 9mm"),
        "GreasyJam": ("PDW9", "PMM"),
        "Yuusha_440": ("SC3000K", "5.7 USG"),
        "wiseIdea": ("T-5 SMG", "Q-929"),
        "xXnice_NinjaXx": ("M590A1", "SMG-12"),
        "BallCradler": ("MP7", "5.7 USG"),
        "WonderWaffles16": ("FMG-9", "Glaive-12"),
    }
```

and:

```python
    expected = {
        "marshmei": ("SURYA GATE", "BARBED WIRE", True),
        "Xquiset": ("BREACHING ROUND", "SHEET CHARGE", False),
        "refrag..": ("EE-ONE-D", "FRAG GRENADE", False),
        "Effectss.": ("RAM BU-GI AUTOBREACHER", "SMOKE GRENADE", False),
        "GreasyJam": ("TALON-8 CLEAR SHIELD", "FRAG GRENADE", False),
        "Yuusha_440": ("ARGUS LAUNCHER", "HARD BREACH CHARGE", False),
        "wiseIdea": ("GU MINE", "BULLETPROOF CAMERA", True),
        "xXnice_NinjaXx": ("GLANCE SMART GLASSES", "NITRO CELL (WARDEN)", True),
        "BallCradler": ("F-NATT DREAD MINE", "BULLETPROOF CAMERA", True),
        "WonderWaffles16": ("VIPERSTRIKE MINE (DENARI)", "DEPLOYABLE SHIELD", True),
    }
```

Note the reinforcement pattern flips too (now correctly `True` for all 5
DEFENSE-team usernames — marshmei/wiseIdea/xXnice_NinjaXx/BallCradler/
WonderWaffles16 — and `False` for all 5 ATTACK-team usernames, since only
defenders can place reinforcements — an internal-consistency check the old,
scrambled expected values didn't happen to satisfy).

- [ ] **Step 2: Run the full test suite**

Run: `venv\Scripts\python -m pytest -q`
Expected: PASS — no failures anywhere (the two real-file tests are
`skipif`'d if the sample replay folder is absent on the machine running
this — should be present per CLAUDE.md's documented local path).

- [ ] **Step 3: Re-run the loadouts eval and interpret it correctly**

Run: `venv\Scripts\python eval\run_eval_r6data.py`

The `loadouts` section's raw/net % may go DOWN, not up, on rounds where our
output is now genuinely correct but r6data's own reference still has the
scrambled attribution (session 12 finding: r6data shares this bug). That is
expected and is NOT a regression — inspect any new "unexplained" loadouts
mismatches (`eval/results/r6data-<timestamp>.json`'s `unexplained` list) and
triage the ones matching this shape (our value now correct, r6data's
reference still scrambled) as `"verdict": "r6data-bug"` new entries in
`eval/mismatch-triage.json` with a note citing this fix, using
`eval/generate_loadout_triage.py` as a starting point if the volume
warrants it, or by hand for a small number.

- [ ] **Step 4: Update CHANGELOG.md**

Add under `## Unreleased`:

```markdown
### Loadout attribution fix (issue #18, 2026-07-23)

- `derive_loadout_attribution` no longer pairs loadout blocks to usernames
  by stream position (`zip(combat.loadouts, header.players)`) - that
  assumed both lists shared one ordering, which they don't (confirmed
  scrambled on the majority of the local corpus, and shared with r6data's
  own reference data - see `docs/research/phase-2-findings.md` session 12).
  Now matches each block's operator-exclusive `operator_gadget` GameID
  against a corpus-derived table (`recparser/operator_gadget_ids.py`, 55
  operators). Sentry/Striker (no unique gadget) resolved via generic-gadget
  + team-role signal. Anything that doesn't cleanly resolve is an honest
  per-player error, never a silent guess.
- Design: `docs/specs/2026-07-23-issue-18-loadout-attribution-fix-design.md`.
```

- [ ] **Step 5: Append a closing note to the findings doc**

Add to `docs/research/phase-2-findings.md`, immediately after the session
12 entry:

```markdown

### 2026-07-23 — session 13: issue #18 SHIPPED — operator_gadget-GID matching replaces positional zip

Implemented from session 12's findings. Derivation method and final design:
`docs/specs/2026-07-23-issue-18-loadout-attribution-fix-design.md`. 55-entry
corpus-derived `operator -> unique gadget GameID` table
(`recparser/operator_gadget_ids.py`), zero GID collisions. Real per-round
noise exists (~34% of even high-confidence table entries mismatch in some
round) - the algorithm tolerates partial per-round resolution rather than
forcing a full match, consistent with the project's no-silent-guessing
contract. Sentry/Striker (Recruit's Y10+ split, no unique gadget) resolved
via project-owner-specified generic-gadget + team-role signal when exactly
those two remain unattributed.
```

- [ ] **Step 6: Commit**

```bash
git add tests/test_round.py CHANGELOG.md docs/research/phase-2-findings.md eval/mismatch-triage.json
git commit -m "test: correct real-file loadout expectations + eval/docs for issue #18 fix"
```

---

## Self-Review Notes (for the plan author, not a task to execute)

- **Spec coverage:** design doc's algorithm (3 passes + honest errors) →
  Task 3. Static table derivation → Task 2. `operator_gadget_gid` plumbing
  → Task 1. Real-file test correction + eval/docs → Task 4. All design-doc
  sections covered.
- **Type consistency:** `derive_loadout_attribution(st, strict, errors)` —
  new signature used consistently at its one call site (Task 3) and every
  test (Task 3, Task 4 unaffected since those tests call `parse_round`, not
  the function directly).
- **No placeholders** — the eval-number/triage step in Task 4 Step 3 is
  explicitly a "run and interpret" step, not a numeric fill-in, since the
  right outcome depends on what the eval actually shows (values may go up
  or down depending on how many rounds hit the shared r6data-bug shape).
