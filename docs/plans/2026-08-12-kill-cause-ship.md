# Kill-Cause Field Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Emit, for every kill in the parsed JSON, which weapon, gadget, or ability caused it - as a raw id always, plus a resolved name whenever that name can be established without guessing.

**Architecture:** `read_match_feedback` currently stops reading at the headshot byte. It gains a bounded, tag-validated TLV walk over the record's tail that extracts the `f86cdd65` cause id, exception-wrapped so a failure can never lose the kill event. A new generated `cause_names.py` maps cause ids to names, admitting an id only when ground truth confirms it or when the intersection of killers' resolved loadout items across every appearance is a singleton. The serializer emits `cause: {name, id}` mirroring the existing `operator` field.

**Tech Stack:** Python 3.14 stdlib only. pytest (dev-only). No new runtime dependencies.

**Spec:** `docs/specs/2026-08-12-kill-cause-ship-design.md`
**Research:** `docs/research/kill-cause-findings.md`
**Branch:** `research-kill-cause` (already checked out; do not branch again, do not touch `master`)

## Global Constraints

- Run Python only via `venv\Scripts\python` (a bare `python` on this machine is a broken 3.8). Tests: `venv/Scripts/python -m pytest`.
- Zero runtime dependencies. pytest is dev-only. Do not add packages.
- NEVER commit `.rec` files or decompressed streams. Unit fixtures are synthetic bytes built in test code; integration tests `skipif` when the real sample is absent.
- Mirror r6-dissect faithfully at pinned commit `e6c2ca80f7f895e320ca0f8ded0f30136888ffac`; where this code deviates, comment the deviation at the site. The cause field has no upstream counterpart - say so at the site.
- Parsers must not guess silently. A missing cause is `0`/`None`, never a fabricated value.
- No emoji in code, docs, diagrams, or commit messages. Plain text only.
- Commit after each task on this feature branch (standing exception for plan execution). Never commit to `master`.
- `PARSER_VERSION` must bump before this ships (Task 7). Siege Coach gates re-ingestion on that string changing.

---

## File Structure

| File | Responsibility |
|---|---|
| `recparser/events.py` (modify) | `_read_cause_id` TLV walk; `MatchUpdate.cause_id` field; wire into `read_match_feedback` |
| `recparser/cause_names.py` (create) | `CAUSE_ID_TO_NAME` data table only. No logic. |
| `recparser/serialize.py` (modify) | Emit the `cause` object in `_update_to_dict` |
| `tools/research/derive_cause_names.py` (create) | Regenerates the table from the corpus. Research tool, not imported by the parser. |
| `eval/run_eval_cause.py` (create) | Scored eval: extraction rate, name-resolution rate, GT match |
| `tests/test_events_killfeed.py` (modify) | Decode tests; `kill_bytes` gains a `tail=` parameter |
| `tests/test_cause_names.py` (create) | Table contract tests |
| `tests/test_serialize_cause.py` (create) | Output shape tests |
| `tests/test_kill_cause_integration.py` (create) | 12-round GT assertions, `skipif` sample absent |

---

## Task 1: Decode the cause id

**Files:**
- Modify: `recparser/events.py:16-24` (dataclass), `recparser/events.py:100-129` (`read_match_feedback`)
- Test: `tests/test_events_killfeed.py`

**Interfaces:**
- Consumes: `ByteReader` from `recparser/stream.py`; `StreamError` from `recparser/errors.py` (note `EndOfStream` subclasses `StreamError`, so catching `StreamError` covers both).
- Produces: `MatchUpdate.cause_id: int` (0 when unknown). `_read_cause_id(r: ByteReader) -> int`. Module constants `CAUSE_PROP_HASH: bytes`, `TLV_TAG: int`, `TLV_WIDTHS: dict[int, int]`, `MAX_TAIL_PROPS: int`.

**Context you need:** the record tail is a chain of `22 <hash4> <type> <value>` props. Type `0x01`/`0x04`/`0x08` mean 1/4/8-byte little-endian values, so each prop occupies `6 + width` bytes. This format is already proven in `tools/research/scratch_kill_cause2.py:87-109`; the production walk mirrors it using `ByteReader`.

- [ ] **Step 1: Add the `tail=` parameter to the existing test builder**

In `tests/test_events_killfeed.py`, change `kill_bytes` (currently lines 13-23) so the trailing bytes are caller-controlled, defaulting to today's value. Add a `prop` helper below it.

```python
def kill_bytes(killer, victim, headshot, tail=b"pad"):
    return (b"\x00" * 38            # Y9S1Update3+ leading skip
            + b"\x00"               # size == 0 -> kill branch
            + KILL_INDICATOR
            + s(killer)
            + b"\x00" * 15          # unknown block
            + s(victim)
            + b"\x00" * 56          # unknown block
            + (b"\x01" if headshot else b"\x00")
            + tail)


CAUSE = "f86cdd65"
_WIDTHS = {0x01: 1, 0x04: 4, 0x08: 8}


def prop(hash_hex, type_byte, value):
    """One `22 <hash4> <type> <value>` tail prop."""
    return (b"\x22" + bytes.fromhex(hash_hex) + bytes([type_byte])
            + value.to_bytes(_WIDTHS[type_byte], "little"))
```

- [ ] **Step 2: Run the existing tests to confirm the builder change broke nothing**

Run: `venv/Scripts/python -m pytest tests/test_events_killfeed.py -q`
Expected: PASS, 7 passed. The default `tail=b"pad"` keeps every existing case byte-identical.

- [ ] **Step 3: Write the failing tests**

Append to `tests/test_events_killfeed.py`:

```python
def test_cause_id_first_in_chain():
    tail = prop(CAUSE, 0x08, 44316587837) + b"\xff"
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    assert st.match_feedback[0].cause_id == 44316587837


def test_cause_id_after_other_props():
    tail = (prop("c35ba44e", 0x01, 1)
            + prop("8da83dd1", 0x04, 2)
            + prop(CAUSE, 0x08, 3099101909)
            + b"\xff")
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", True, tail)), st)
    assert st.match_feedback[0].cause_id == 3099101909


def test_walk_stops_at_non_tlv_tag():
    # A cause prop sitting behind a byte that is not 0x22 must NOT be reached:
    # the chain has ended, and anything past it belongs to another record.
    tail = b"\x99" + prop(CAUSE, 0x08, 44316587837)
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    assert st.match_feedback[0].cause_id == 0


def test_chain_without_cause_prop():
    tail = prop("be1f97ea", 0x01, 1) + prop("903ebf37", 0x04, 1) + b"\xff"
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    assert st.match_feedback[0].cause_id == 0


def test_truncated_tail_keeps_the_kill():
    # Value bytes run off the end of the stream mid-prop. The kill event must
    # survive intact - cause is additive and must never be destructive.
    tail = b"\x22" + bytes.fromhex(CAUSE) + b"\x08" + b"\x01\x02"
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    (u,) = st.match_feedback
    assert u.cause_id == 0
    assert (u.type, u.username, u.target, u.headshot) == ("Kill", "alice", "bob", False)


def test_prop_ceiling_bounds_the_walk():
    tail = prop("00000000", 0x01, 1) * 40 + prop(CAUSE, 0x08, 999) + b"\xff"
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False, tail)), st)
    assert st.match_feedback[0].cause_id == 0


def test_dedup_keeps_first_records_cause():
    st = _state()
    for value in (111, 222):
        read_match_feedback(
            ByteReader(kill_bytes("alice", "bob", False,
                                  prop(CAUSE, 0x08, value) + b"\xff")), st)
    (u,) = st.match_feedback
    assert u.cause_id == 111
```

- [ ] **Step 4: Run the new tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_events_killfeed.py -q`
Expected: FAIL - `AttributeError: 'MatchUpdate' object has no attribute 'cause_id'` on the new cases; the original 7 still pass.

- [ ] **Step 5: Add the `cause_id` field**

In `recparser/events.py`, add to `MatchUpdate` (after `operator: int = 0`, line 24):

```python
    cause_id: int = 0
```

- [ ] **Step 6: Implement the walk**

In `recparser/events.py`, add above `read_match_feedback` (after the `KILL_INDICATOR` constant at line 97):

```python
CAUSE_PROP_HASH = bytes.fromhex("f86cdd65")
TLV_TAG = 0x22
TLV_WIDTHS = {0x01: 1, 0x04: 4, 0x08: 8}
MAX_TAIL_PROPS = 20  # ceiling, not an expected count: observed chains are 12-14


def _read_cause_id(r: ByteReader) -> int:
    """Return the kill-cause item id from the record's tail, or 0 if absent.

    No upstream counterpart: r6-dissect's feedback.go stops at the headshot
    byte and never reads this chain. The tail is a `22 <hash4> <type> <value>`
    prop chain; `f86cdd65` carries the id of the weapon, gadget, or ability
    that caused the kill. Format and semantics were derived corpus-first and
    confirmed against a 12-round controlled match - see
    docs/research/kill-cause-findings.md.

    Content-anchored deliberately: every prop is validated by its 0x22 tag
    rather than reached by a fixed offset. v0.2.5 had to fix exactly that
    failure mode in read_loadout_spawn, where a hardcoded byte offset silently
    dropped data for a whole class of recordings.
    """
    for _ in range(MAX_TAIL_PROPS):
        if r.uint8() != TLV_TAG:
            return 0  # chain ended; anything past here is another record
        prop_hash = r.bytes(4)
        width = TLV_WIDTHS.get(r.uint8())
        if width is None:
            return 0  # unknown type: stop rather than desynchronise the walk
        value = int.from_bytes(r.bytes(width), "little")
        if prop_hash == CAUSE_PROP_HASH:
            return value
    return 0
```

- [ ] **Step 7: Wire it in**

In `read_match_feedback`, replace line 125 (`u.headshot = r.uint8() == 1`) with:

```python
    u.headshot = r.uint8() == 1
    try:
        u.cause_id = _read_cause_id(r)
    except StreamError:
        # Cause is additive and must never be destructive: a truncated or
        # malformed tail leaves cause_id at 0 and the kill event is still
        # recorded below. Without this the exception would propagate to
        # round.py:204, which would log a listener error and lose the kill
        # entirely - regressing the differential eval.
        u.cause_id = 0
```

Add `StreamError` to the imports at the top of the file:

```python
from .errors import StreamError
```

Note on ordering: this runs before the dedup check at lines 126-128, and that is safe. `docs/research/kill-cause-findings.md:58-59` establishes that across retransmissions of the same kill only `b592028f`/`10ec1922`/`0548b241`/`84bcc45b` differ - `f86cdd65` is identical in every copy - so first-record-wins cannot pick a different cause.

- [ ] **Step 8: Run the tests**

Run: `venv/Scripts/python -m pytest tests/test_events_killfeed.py -q`
Expected: PASS, 14 passed.

- [ ] **Step 9: Run the full suite for regressions**

Run: `venv/Scripts/python -m pytest -q`
Expected: PASS, same count as before this task plus the 7 new cases. Any failure here is a real regression - fix it before committing.

- [ ] **Step 10: Commit**

```bash
git add recparser/events.py tests/test_events_killfeed.py
git commit -F - <<'MSGEOF'
feat: decode the kill-cause item id from the kill-record tail

read_match_feedback now continues past the headshot byte through the record's
`22 <hash4> <type> <value>` tail chain and extracts f86cdd65, the id of the
weapon, gadget, or ability that caused the kill. No upstream counterpart:
r6-dissect stops at the headshot byte.

The walk is content-anchored (0x22 tag validated per prop, 20-prop ceiling),
never offset-arithmetic, and is exception-wrapped so a truncated tail yields
cause_id 0 with the kill event still recorded - cause is additive and must
never cost us a kill.
MSGEOF
```

---

## Task 2: The cause-name table

**Files:**
- Create: `recparser/cause_names.py`
- Create: `tests/test_cause_names.py`

**Interfaces:**
- Consumes: nothing (pure data module).
- Produces: `CAUSE_ID_TO_NAME: dict[int, str]`, consumed as `CAUSE_ID_TO_NAME.get(cause_id)` - the same plain-dict pattern `recparser/combat.py:84-97` uses for the weapon and gadget tables. No resolver function.

**Context you need:** this task seeds the table with the ground-truth-confirmed ids only. Task 5 regenerates it with corpus-derived entries on top. Nine of the 10 distinct GT ids are admitted; `70077334926` is deliberately withheld (spec "Table derivation" step 5).

Name strings must match the existing tables so downstream joins line up. These are verified present in the repo already: `PDW9` (`weapon_names.py:71`), `M45 MEUSOC` (`weapon_names.py:26`), `FRAG GRENADE` (`gadget_names.py:63`), `NITRO CELL` (`gadget_names.py:66`), `ENTRY DENIAL DEVICE` (`gadget_names.py:142`), `GU MINE` (`gadget_names.py:128`).

Three GT causes have no verifiable string in the existing tables, so do not invent one:
- Melee has no loadout item at all. Use the literal `MELEE`, with a comment saying it is a deliberate new string, not a table lookup.
- Breach charge (GT round 8) and the Shumikha launcher (GT round 12) must be resolved in Step 1 below from the GT match's own decoded loadouts. If the sample is unavailable, leave both ids out of the table entirely rather than guessing - they will be picked up by Task 5's derivation.

- [ ] **Step 1: Resolve the two unverified names from the GT match**

The GT match is at `C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege\MatchReplay\Match-2026-08-10_22-26-50-37808` (verified present 2026-08-12, all 12 rounds).

**Preserve it first.** That is the live MatchReplay directory, which the game rotates through roughly 30 folders, so this sample can be overwritten at any time and it is the only ground truth this whole shipment rests on. Copy it to the stable root before doing anything else:

```bash
cp -r "C:/Program Files (x86)/Steam/steamapps/common/Tom Clancy's Rainbow Six Siege/MatchReplay/Match-2026-08-10_22-26-50-37808" "C:/Users/mnm04/Desktop/Saved GT Matches/"
```

Round 8's killer used a breach charge; round 12's killer was Tachanka.

```bash
venv/Scripts/python -c "
from pathlib import Path
import json, sys
from recparser.round import parse_round
folder = Path(sys.argv[1])
for n in (8, 12):
    rd = parse_round(folder / f'{folder.name}-R{n:02d}.rec', strict=False)
    kills = [f for f in rd['matchFeedback'] if f['type']['name'] == 'Kill']
    for k in kills:
        lo = next((l for l in rd['loadouts'] if l['username'] == k['username']), None)
        print(n, k['username'], '->', lo['gadgets'] if lo else None)
" "C:/Users/mnm04/Desktop/Saved GT Matches/Match-2026-08-10_22-26-50-37808"
```

Record the exact strings. You will add them in two places: the table in Step 4, and the `GT` dict in the Step 2 test. If the folder is absent, skip to Step 2 and omit both ids from both places.

- [ ] **Step 2: Write the failing test**

Create `tests/test_cause_names.py`:

```python
from recparser.cause_names import CAUSE_ID_TO_NAME

# Ground truth from the 12-round controlled match 73e7454c-..., recorded in
# docs/research/kill-cause-findings.md:99-112 BEFORE the parser read it.
GT = {
    44316587837: "PDW9",           # R01 body, R02 headshot - same id
    1366019448: "M45 MEUSOC",      # R03 body, R04 headshot - same id
    3099101909: "MELEE",           # R05
    133651070436: "FRAG GRENADE",  # R06
    133651070294: "NITRO CELL",    # R07
    133651069300: "ENTRY DENIAL DEVICE",  # R10, Kapkan
    133651069306: "GU MINE",       # R11, Lesion
}


def test_ground_truth_ids_resolve():
    for cause_id, name in GT.items():
        assert CAUSE_ID_TO_NAME.get(cause_id) == name


def test_anomalous_id_is_withheld():
    # 70077334926 is GT-confirmed for a Fuze cluster-charge kill, but 8 organic
    # kills by operators who cannot use cluster charges carry the same id. GT
    # confirms what it meant in one context, not that the name generalises, so
    # it stays unnamed rather than wrong. See findings doc "Anomaly" section.
    assert CAUSE_ID_TO_NAME.get(70077334926) is None


def test_no_empty_names():
    assert all(isinstance(v, str) and v for v in CAUSE_ID_TO_NAME.values())


def test_keys_are_ints():
    assert all(isinstance(k, int) for k in CAUSE_ID_TO_NAME)
```

- [ ] **Step 3: Run it to verify it fails**

Run: `venv/Scripts/python -m pytest tests/test_cause_names.py -q`
Expected: FAIL - `ModuleNotFoundError: No module named 'recparser.cause_names'`.

- [ ] **Step 4: Create the table**

Create `recparser/cause_names.py`. Add the two Step-1 ids (`133651070306` breach charge, `291437347555` Shumikha launcher) with their resolved strings if Step 1 produced them; omit them otherwise.

```python
"""Static cause-id -> item-name lookup table.

The cause id is the f86cdd65 tail prop of a kill record (see
recparser/events.py:_read_cause_id) and identifies the weapon, gadget, or
ability that caused a kill. This id space is its OWN: it has zero overlap with
the loadout GameID space used by weapon_names.py and gadget_names.py, and no
consistent arithmetic relation to it, so neither of those tables can be reused
(docs/research/kill-cause-findings.md:74-77).

Entries are admitted two ways, both documented in
docs/specs/2026-08-12-kill-cause-ship-design.md:

1. Ground truth - a 12-round controlled match where the cause of every kill
   was written down before parsing (findings doc, phase B).
2. Corpus derivation - intersecting the resolved loadout item names of every
   killer across every appearance of an id, admitted only when that
   intersection is a singleton and the id clears a sample floor. Regenerate
   with tools/research/derive_cause_names.py.

Deliberately NOT admitted: 70077334926. It is GT-confirmed as the Fuze cluster
charge, yet 8 organic kills by operators who cannot use cluster charges share
it. One name would be wrong for most of its appearances, so it stays unnamed.

A cause id absent from this table resolves to None, never a guess - the same
contract weapon_names.py and gadget_names.py hold.
"""

CAUSE_ID_TO_NAME: dict[int, str] = {
    # --- ground truth (controlled match 73e7454c-..., 2026-08-10) ---
    3099101909: 'MELEE',  # deliberate new string: melee has no loadout item
    1366019448: 'M45 MEUSOC',
    44316587837: 'PDW9',
    133651069300: 'ENTRY DENIAL DEVICE',
    133651069306: 'GU MINE',
    133651070294: 'NITRO CELL',
    133651070436: 'FRAG GRENADE',
    # --- corpus-derived (added by Task 5) ---
}
```

- [ ] **Step 5: Run the tests**

Run: `venv/Scripts/python -m pytest tests/test_cause_names.py -q`
Expected: PASS, 4 passed.

(The "body and headshot share one cause id" property is asserted end to end in Task 4's integration test against the real match, which is where it can actually be observed. Asserting it here against a hand-written dict would only restate the dict.)

- [ ] **Step 6: Commit**

```bash
git add recparser/cause_names.py tests/test_cause_names.py
git commit -F - <<'MSGEOF'
feat: add the cause-id name table, seeded from ground truth

New recparser/cause_names.py, holding the cause-id -> item-name mapping. This
id space has zero overlap with the loadout GameID space, so neither
weapon_names.py nor gadget_names.py can be reused for it.

Seeded with the ground-truth-confirmed ids from the 12-round controlled match.
Corpus-derived entries follow in a later commit. 70077334926 is deliberately
withheld: GT confirms it for a Fuze cluster-charge kill, but 8 organic kills by
operators who cannot use cluster charges share the id, so any single name would
be wrong for most of its appearances.
MSGEOF
```

---

## Task 3: Emit the cause in the JSON

**Files:**
- Modify: `recparser/serialize.py:42-54` (`_update_to_dict`)
- Create: `tests/test_serialize_cause.py`

**Interfaces:**
- Consumes: `MatchUpdate.cause_id` (Task 1), `CAUSE_ID_TO_NAME` (Task 2).
- Produces: a `cause` key on `Kill` entries of `matchFeedback`, shaped `{"name": str | None, "id": int}`, omitted entirely when `cause_id == 0`.

- [ ] **Step 1: Write the failing test**

Create `tests/test_serialize_cause.py`:

```python
from recparser.events import MatchUpdate
from recparser.serialize import _update_to_dict


def test_resolved_cause_emits_name_and_id():
    d = _update_to_dict(MatchUpdate(
        type="Kill", username="alice", target="bob", headshot=False,
        cause_id=44316587837))
    assert d["cause"] == {"name": "PDW9", "id": 44316587837}


def test_unresolved_cause_emits_null_name_with_the_id():
    # An id we decoded but cannot name must still ship - the id is real data,
    # and null is honest about the name being unknown rather than guessed.
    d = _update_to_dict(MatchUpdate(
        type="Kill", username="alice", target="bob", headshot=False,
        cause_id=70077334926))
    assert d["cause"] == {"name": None, "id": 70077334926}


def test_absent_cause_omits_the_key():
    d = _update_to_dict(MatchUpdate(
        type="Kill", username="alice", target="bob", headshot=True))
    assert "cause" not in d


def test_cause_does_not_disturb_existing_fields():
    d = _update_to_dict(MatchUpdate(
        type="Kill", username="alice", target="bob", headshot=True,
        time="2:23", time_in_seconds=143.0, cause_id=3099101909))
    assert d["type"]["name"] == "Kill"
    assert (d["username"], d["target"], d["headshot"]) == ("alice", "bob", True)
    assert (d["time"], d["timeInSeconds"]) == ("2:23", 143.0)
```

- [ ] **Step 2: Run it to verify it fails**

Run: `venv/Scripts/python -m pytest tests/test_serialize_cause.py -q`
Expected: FAIL - `KeyError: 'cause'`.

- [ ] **Step 3: Implement**

In `recparser/serialize.py`, add the import alongside the other table imports:

```python
from .cause_names import CAUSE_ID_TO_NAME
```

In `_update_to_dict`, insert after the `headshot` block (line 49) and before `d["time"] = u.time`:

```python
    if u.cause_id:
        # Same {name, id} shape as the operator field below. name is None for a
        # decoded-but-unnamed id: honest unknown, never a guess.
        d["cause"] = {"name": CAUSE_ID_TO_NAME.get(u.cause_id), "id": u.cause_id}
```

- [ ] **Step 4: Run the tests**

Run: `venv/Scripts/python -m pytest tests/test_serialize_cause.py -q`
Expected: PASS, 4 passed.

- [ ] **Step 5: Confirm the differential eval is untouched**

`eval/compare.py:19-27`'s `_feed_multiset` projects each feedback entry onto exactly `(name, username, target, headshot)`, so a new key cannot move the score. Verify by measurement rather than assumption:

Run: `venv/Scripts/python eval/run_eval.py`
Expected: TOTAL 96.71% (2849/2946) across 14 matches. This is the measured pre-existing baseline on this branch as of 2026-08-12 - NOT 100.0%, and not a regression. Verified twice with the cause change stashed: the figure is bit-identical with and without it. The 97 mismatch points are 67 player-operator plus 30 map.name, both cases where this parser deliberately and correctly diverges from the frozen r6-dissect reference (our map-ID fix vs the reference's raw `Map(...)` placeholder; our documented atk_op_swap handle matching vs Go's incomplete uiID quick fix). Only 14 of the 29 reference matches still exist locally - the game rotates MatchReplay. What matters for this task: the number must not MOVE. If it differs from 96.71%, stop and investigate before committing.

- [ ] **Step 6: Run the full suite**

Run: `venv/Scripts/python -m pytest -q`
Expected: PASS, no regressions.

- [ ] **Step 7: Commit**

```bash
git add recparser/serialize.py tests/test_serialize_cause.py
git commit -F - <<'MSGEOF'
feat: emit cause {name, id} on kill events

matchFeedback Kill entries now carry a cause object in the same {name, id}
shape as the existing operator field. The key is omitted when no cause id was
decoded; name is null for a decoded-but-unnamed id, which is an honest unknown
rather than a guess.

Differential eval unchanged at 96.71% (the pre-existing branch baseline, not
100.0%) - compare.py projects feedback entries onto
(type, username, target, headshot) and ignores other keys, so the new field is
invisible to it by construction.
MSGEOF
```

---

## Task 4: Ground-truth integration test

**Files:**
- Create: `tests/test_kill_cause_integration.py`

**Interfaces:**
- Consumes: `parse_round` from `recparser/round.py`; the shipped output of Tasks 1-3.
- Produces: nothing consumed by later tasks.

**Context you need:** this validates the whole decode path against reality before Task 5 builds a derivation on top of it. Follow the pattern in `tests/test_positions_integration.py:10-30`: module-level `_find` over candidate directories, `pytest.mark.skipif` when absent, `.rec` files never committed.

The GT match is `Match-2026-08-10_22-26-50-37808` (uuid `73e7454c-633a-4c08-8711-a21a101d9b62`, Border, GreasyJam vs YabaDabaDoo4663). Causes were written down before parsing - `docs/research/kill-cause-findings.md:99-112`.

- [ ] **Step 1: Write the test**

Create `tests/test_kill_cause_integration.py`:

```python
"""Integration against the 12-round controlled kill-cause match, asserting
causes pre-registered in docs/research/kill-cause-findings.md BEFORE the parser
could read them. Skipped when the local sample is absent (never committed)."""
from pathlib import Path

import pytest

from recparser.round import parse_round

_LOCATIONS = [
    Path(r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"),
    Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
    Path(r"C:\Program Files (x86)\Steam\steamapps\common"
         r"\Tom Clancy's Rainbow Six Siege\MatchReplay"),
]

GT_MATCH = "Match-2026-08-10_22-26-50-37808"

# round number -> (cause id, ground-truth description)
GT_CAUSES = {
    1: (44316587837, "PDW9, body"),
    2: (44316587837, "PDW9, headshot"),
    3: (1366019448, "M45 MEUSOC, body"),
    4: (1366019448, "M45 MEUSOC, headshot"),
    5: (3099101909, "melee"),
    6: (133651070436, "frag grenade"),
    7: (133651070294, "nitro cell (C4)"),
    8: (133651070306, "breach charge"),
    9: (70077334926, "Fuze cluster charge"),
    10: (133651069300, "Kapkan EDD trap"),
    11: (133651069306, "Lesion Gu mine"),
    12: (291437347555, "Tachanka Shumikha launcher"),
}


def _find(name: str) -> Path | None:
    for loc in _LOCATIONS:
        if (loc / name).is_dir():
            return loc / name
    return None


GT = _find(GT_MATCH)


@pytest.mark.skipif(GT is None, reason="kill-cause controlled match absent")
@pytest.mark.parametrize("round_no", sorted(GT_CAUSES))
def test_controlled_cause_matches_ground_truth(round_no):
    expected_id, description = GT_CAUSES[round_no]
    rd = parse_round(GT / f"{GT_MATCH}-R{round_no:02d}.rec", strict=False)
    kills = [f for f in rd["matchFeedback"] if f["type"]["name"] == "Kill"]
    assert kills, f"round {round_no} ({description}) decoded no kill events"
    ids = {k.get("cause", {}).get("id") for k in kills}
    assert expected_id in ids, (
        f"round {round_no} ({description}): expected cause id {expected_id}, "
        f"got {ids}")


@pytest.mark.skipif(GT is None, reason="kill-cause controlled match absent")
def test_headshot_is_independent_of_cause():
    # R01 and R02 are the same weapon, body then headshot. Same cause id, and
    # the headshot flag - not the cause - is what differs.
    r1 = parse_round(GT / f"{GT_MATCH}-R01.rec", strict=False)
    r2 = parse_round(GT / f"{GT_MATCH}-R02.rec", strict=False)

    def causes_and_headshots(rd):
        kills = [f for f in rd["matchFeedback"] if f["type"]["name"] == "Kill"]
        return ({k.get("cause", {}).get("id") for k in kills},
                {k.get("headshot") for k in kills})

    ids1, hs1 = causes_and_headshots(r1)
    ids2, hs2 = causes_and_headshots(r2)
    assert 44316587837 in ids1 and 44316587837 in ids2
    assert False in hs1, "R01 was a body shot per ground truth"
    assert True in hs2, "R02 was a headshot per ground truth"
```

- [ ] **Step 2: Run it**

Run: `venv/Scripts/python -m pytest tests/test_kill_cause_integration.py -q`
Expected: 13 passed if the sample is present; 13 skipped if not. **If any case FAILS, stop.** A GT mismatch means Task 1's decode is wrong, not that the test needs adjusting - do not weaken the assertion. Report the actual vs expected ids.

- [ ] **Step 3: Commit**

```bash
git add tests/test_kill_cause_integration.py
git commit -F - <<'MSGEOF'
test: assert the 12 controlled-match kill causes end to end

Validates the decode path against causes written down before parsing: guns
(body and headshot on one id), melee, frag, C4, breach charge, cluster charge,
Kapkan EDD, Lesion Gu mine, and the Shumikha launcher. Skipped when the local
sample is absent; the .rec files are never committed.
MSGEOF
```

---

## Task 5: Derive the corpus entries

**Files:**
- Create: `tools/research/derive_cause_names.py`
- Modify: `recparser/cause_names.py` (regenerated table body)
- Modify: `tests/test_cause_names.py` (add coverage assertions)

**Interfaces:**
- Consumes: `parse_round` from `recparser/round.py`; `eval/roots.local.json` for corpus roots; `CAUSE_ID_TO_NAME` for the GT-seeded entries it must preserve.
- Produces: a printed table body to paste into `cause_names.py`, plus a rejection report.

**Context you need — the admission rule (spec "Table derivation"):** for each cause id, intersect the set of resolved loadout item names of the killer across every appearance. Admit only when that intersection is a singleton AND the id has 3+ appearances or 2+ distinct killers. "Appearance" means a deduped kill; `parse_round` already applies the Go dedup rule, so per-round kill events are already deduped.

**Two traps that will produce wrong names if you miss them:**

1. `REINFORCEMENT` is a pseudo-item that `_loadout_to_dict` (`serialize.py:81-82`) appends for every defender. If it is left in the item sets, any defender-only cause id intersects to `{REINFORCEMENT}` and gets admitted under that name. Exclude it explicitly.
2. Do not fall back to plurality voting when the intersection is empty or larger than one. Empty is the correct answer for `70077334926` and for picked-up weapons; larger-than-one is the correct answer for IQ's AR33, whose primary decodes as `None` corpus-wide. Both must yield no name.

- [ ] **Step 1: Write the derivation tool**

Create `tools/research/derive_cause_names.py`:

```python
"""Regenerate recparser/cause_names.py's corpus-derived entries.

Admission rule (docs/specs/2026-08-12-kill-cause-ship-design.md): intersect the
resolved loadout item names of the killer across every appearance of a cause
id; admit only when that intersection is exactly one name and the id clears a
sample floor of 3+ appearances or 2+ distinct killers.

Intersection, not plurality voting. This mirrors the single-leftover
elimination already trusted for OPERATOR_GADGET_IDS - safe by construction
rather than statistical - and makes every known contamination case fail to
"no name" instead of to a wrong name:

  - a picked-up weapon empties the intersection            -> no name
  - IQ's AR33 (her primary decodes None corpus-wide) keeps
    her gadget and secondary in the intersection            -> no name
  - 70077334926, shared across unrelated loadouts           -> no name

Usage: venv\\Scripts\\python tools/research/derive_cause_names.py [root ...]
Prints an admitted table body and a rejection report. Does not write any file -
paste the body into recparser/cause_names.py deliberately.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.cause_names import CAUSE_ID_TO_NAME  # noqa: E402
from recparser.errors import RecParserError  # noqa: E402
from recparser.round import parse_round  # noqa: E402

# Pseudo-item that _loadout_to_dict appends for every defender. Left in, any
# defender-only cause id would intersect to {REINFORCEMENT} and be admitted
# under that name.
PSEUDO_ITEMS = {"REINFORCEMENT"}

MIN_APPEARANCES = 3
MIN_KILLERS = 2


def item_sets_by_cause(roots: list[Path]):
    """cause_id -> (list of killer item-name sets, set of killer names)."""
    sets = defaultdict(list)
    killers = defaultdict(set)
    rec_files = sorted(f for root in roots for f in root.rglob("*.rec"))
    print(f"scanning {len(rec_files)} .rec files under {len(roots)} root(s)")
    for i, f in enumerate(rec_files, 1):
        if i % 25 == 0:
            print(f"  {i}/{len(rec_files)}")
        try:
            rd = parse_round(f, strict=False)
        except RecParserError as e:
            print(f"  SKIP {f.name}: {e}")
            continue
        loadout_of = {lo["username"]: lo for lo in (rd.get("loadouts") or [])}
        for ev in (rd.get("matchFeedback") or []):
            if ev.get("type", {}).get("name") != "Kill":
                continue
            cause_id = (ev.get("cause") or {}).get("id")
            if not cause_id:
                continue
            lo = loadout_of.get(ev.get("username", ""))
            if lo is None:
                continue
            items = {g for g in (lo.get("gadgets") or []) if g} - PSEUDO_ITEMS
            if not items:
                continue
            sets[cause_id].append(items)
            killers[cause_id].add(ev["username"])
    return sets, killers


def main() -> int:
    if len(sys.argv) > 1:
        roots = [Path(a) for a in sys.argv[1:]]
    else:
        cfg = json.loads((Path(__file__).resolve().parents[2]
                          / "eval" / "roots.local.json").read_text())
        roots = [Path(r) for r in cfg["roots"]]

    sets, killers = item_sets_by_cause(roots)
    admitted, rejected = {}, []
    for cause_id, item_sets in sorted(sets.items()):
        common = set.intersection(*item_sets)
        n, k = len(item_sets), len(killers[cause_id])
        if len(common) != 1:
            rejected.append((cause_id, n, k,
                             f"intersection size {len(common)}: "
                             f"{sorted(common) if common else 'empty'}"))
            continue
        if n < MIN_APPEARANCES and k < MIN_KILLERS:
            rejected.append((cause_id, n, k, "below sample floor"))
            continue
        admitted[cause_id] = next(iter(common))

    print("\n=== admitted (paste into cause_names.py) ===")
    for cause_id, name in sorted(admitted.items()):
        gt = CAUSE_ID_TO_NAME.get(cause_id)
        flag = ""
        if gt and gt != name:
            flag = f"  # CONFLICTS WITH GT {gt!r} - investigate, do not paste"
        elif gt:
            flag = "  # agrees with GT"
        print(f"    {cause_id}: {name!r},{flag}")

    print(f"\n=== rejected ({len(rejected)}) ===")
    for cause_id, n, k, reason in rejected:
        print(f"    {cause_id}: {n} appearances, {k} killer(s) - {reason}")

    print(f"\nadmitted={len(admitted)} rejected={len(rejected)} "
          f"ids_seen={len(sets)}")
    conflicts = [c for c in admitted
                 if CAUSE_ID_TO_NAME.get(c) not in (None, admitted[c])]
    if conflicts:
        print(f"WARNING: {len(conflicts)} id(s) conflict with ground truth: "
              f"{conflicts}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Run it**

Run: `venv/Scripts/python tools/research/derive_cause_names.py`
Expected: an admitted list, a rejection report, and a summary. Sanity checks against the research findings before trusting the output:
- `70077334926` appears in the **rejected** list with an empty intersection.
- No id is flagged `CONFLICTS WITH GT`. If any is, stop and investigate - that is either a decode bug or a wrong GT assumption, not something to paste over.
- The exit code is 0.

- [ ] **Step 3: Paste the admitted entries into the table**

In `recparser/cause_names.py`, add the admitted ids under the `# --- corpus-derived (added by Task 5) ---` marker, sorted by id, keeping the GT block above intact. Do not paste any line flagged as conflicting. Update the module docstring's final paragraph to state the measured counts, in the style `weapon_names.py`'s docstring uses ("Covers N distinct ids, derived from M rounds; ids absent resolve to None").

- [ ] **Step 4: Extend the table tests**

Append to `tests/test_cause_names.py`:

```python
def test_ground_truth_entries_survive_regeneration():
    # Regenerating the corpus block must never overwrite or drop a GT entry.
    for cause_id, name in GT.items():
        assert CAUSE_ID_TO_NAME.get(cause_id) == name


def test_table_has_corpus_entries_beyond_ground_truth():
    assert len(CAUSE_ID_TO_NAME) > len(GT)
```

- [ ] **Step 5: Run the tests**

Run: `venv/Scripts/python -m pytest tests/test_cause_names.py tests/test_kill_cause_integration.py -q`
Expected: PASS. The GT integration test must still pass - the table changed, not the decode.

- [ ] **Step 6: Commit**

```bash
git add tools/research/derive_cause_names.py recparser/cause_names.py tests/test_cause_names.py
git commit -F - <<'MSGEOF'
feat: derive the corpus cause-name entries by intersection

New tools/research/derive_cause_names.py regenerates the table's
corpus-derived block: for each cause id it intersects the killer's resolved
loadout item names across every appearance, admitting only singleton
intersections that clear a sample floor.

Intersection, not plurality voting - so every known contamination case fails to
"no name" rather than to a wrong one: picked-up weapons empty the intersection,
IQ's AR33 keeps her gadget in it because her primary decodes None corpus-wide,
and 70077334926 shares nothing across its unrelated loadouts. The REINFORCEMENT
pseudo-item is excluded, or defender-only ids would all intersect to it.

The tool reports rejections with reasons and fails loudly on any id whose
derived name would contradict ground truth.
MSGEOF
```

---

## Task 6: Scored eval

**Files:**
- Create: `eval/run_eval_cause.py`

**Interfaces:**
- Consumes: `parse_match` from `recparser/match.py`; `CAUSE_ID_TO_NAME`; `eval/roots.local.json`.
- Produces: console report plus a timestamped JSON under `eval/results/`.

**Context you need:** follow `eval/run_eval_r6data.py`'s structure - `REPO`/`sys.path` bootstrap at the top, a `main() -> int`, per-match console lines, a `TOTAL` line, and a `eval/results/<name>-<UTC stamp>.json` dump. There is no differential ground truth for cause (r6-dissect has no such field, and r6data's stored responses carry no per-kill weapon either), so this runner measures coverage, not agreement.

- [ ] **Step 1: Write the runner**

Create `eval/run_eval_cause.py`:

```python
"""Kill-cause eval: extraction and name-resolution coverage over the corpus.

Usage: venv\\Scripts\\python eval\\run_eval_cause.py

NOT a differential eval. r6-dissect has no cause field and r6data's stored
responses carry no per-kill weapon, so there is no external reference to
compare against. Correctness of the decode is established by
tests/test_kill_cause_integration.py against a controlled match; this runner
measures how much of the corpus the shipped table can name, and guards against
coverage regressions.

Reports:
  extraction    - share of Kill events carrying a non-zero cause id
  resolution    - share of Kill events whose cause id resolves to a name
  unnamed ids   - the most frequent undecoded ids, as a research work-list
"""
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from recparser.cause_names import CAUSE_ID_TO_NAME  # noqa: E402
from recparser.errors import RecParserError  # noqa: E402
from recparser.match import parse_match  # noqa: E402


def main() -> int:
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    folders = sorted(p for r in roots for p in Path(r).iterdir()
                     if p.is_dir() and any(p.glob("*.rec")))
    if not folders:
        print("no match folders found under eval roots")
        return 1

    kills = with_id = named = 0
    unnamed: Counter = Counter()
    per_match = []
    for folder in folders:
        try:
            ours = parse_match(folder, strict=False)
        except RecParserError as e:
            print(f"SKIP {folder.name}: {e}")
            continue
        m_kills = m_id = m_named = 0
        for rd in ours["rounds"]:
            for ev in (rd.get("matchFeedback") or []):
                if ev.get("type", {}).get("name") != "Kill":
                    continue
                m_kills += 1
                cause = ev.get("cause") or {}
                cause_id = cause.get("id")
                if not cause_id:
                    continue
                m_id += 1
                if cause.get("name"):
                    m_named += 1
                else:
                    unnamed[cause_id] += 1
        kills += m_kills
        with_id += m_id
        named += m_named
        pct = round(100 * m_named / m_kills, 2) if m_kills else 0.0
        per_match.append({"folder": folder.name, "kills": m_kills,
                          "withId": m_id, "named": m_named, "namedPct": pct})
        print(f"{folder.name}: {m_kills} kills, {m_id} with id, "
              f"{m_named} named ({pct}%)")

    extraction = round(100 * with_id / kills, 2) if kills else 0.0
    resolution = round(100 * named / kills, 2) if kills else 0.0
    print(f"\nTOTAL kills={kills}")
    print(f"  cause-id extraction  {with_id}/{kills}  {extraction}%")
    print(f"  name resolution      {named}/{kills}  {resolution}%")
    print(f"  table size           {len(CAUSE_ID_TO_NAME)} ids")
    print(f"\ntop unnamed ids ({len(unnamed)} distinct):")
    for cause_id, n in unnamed.most_common(20):
        print(f"    {cause_id}: {n} kills")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    out = REPO / "eval" / "results" / f"cause-{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(
        {"timestamp": stamp, "kills": kills, "withId": with_id, "named": named,
         "extractionPct": extraction, "resolutionPct": resolution,
         "tableSize": len(CAUSE_ID_TO_NAME),
         "unnamedDistinct": len(unnamed),
         "topUnnamed": [{"id": c, "kills": n} for c, n in unnamed.most_common(50)],
         "matches": per_match}, indent=2), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Run it and record the numbers**

Run: `venv/Scripts/python eval/run_eval_cause.py`
Expected: completes with exit 0 and writes `eval/results/cause-<stamp>.json`. Write the extraction and resolution percentages down - Task 7 puts them in the CHANGELOG. Do not predict or round them generously; report what it prints.

Extraction should be at or near 100%. If it is materially below, that is a decode finding worth reporting, not a number to bury.

- [ ] **Step 3: Re-run the differential eval**

Run: `venv/Scripts/python eval/run_eval.py`
Expected: TOTAL 96.71% (2849/2946) across 14 matches - the pre-existing baseline, unchanged. Record the actual figure for the CHANGELOG. Do not write 100.0%: that number is stale (measured 2026-07-14, before two intentional divergences from the reference and before MatchReplay rotation cut the local sample to 14 matches).

- [ ] **Step 4: Commit**

```bash
git add eval/run_eval_cause.py
git commit -F - <<'MSGEOF'
feat: add the kill-cause eval runner

Measures cause-id extraction and name-resolution coverage across the corpus,
and prints the most frequent unnamed ids as a research work-list. Explicitly
not a differential eval: neither r6-dissect nor r6data carries a per-kill
cause field, so correctness rests on the controlled-match integration test
while this runner guards coverage against regressions.
MSGEOF
```

---

## Task 7: Version bump, docs, and the follow-up issue

**Files:**
- Modify: `recparser/__init__.py:1`
- Modify: `CHANGELOG.md`
- Modify: `docs/research/kill-cause-findings.md`
- Modify: `CLAUDE.md` (phase-2 roadmap row)

**Interfaces:**
- Consumes: the measured numbers from Task 6.
- Produces: nothing consumed by later tasks.

- [ ] **Step 1: Bump the version**

In `recparser/__init__.py`, change `PARSER_VERSION = "0.2.6"` to `"0.2.7"`. This is mandatory, not cosmetic: Siege Coach gates replay re-ingestion on the string changing, and an output-affecting change shipped without a bump goes unnoticed downstream.

- [ ] **Step 2: Add the CHANGELOG entry**

Insert below `## Unreleased`, using the real measured figures from Task 6 - no estimates:

```markdown
## v0.2.7 - kill cause: which weapon, gadget, or ability caused each kill (2026-08-12)

- `matchFeedback` Kill entries now carry `cause: {name, id}`. The id is the
  `f86cdd65` prop in the kill record's tail, past where the decoder previously
  stopped reading (the headshot byte); r6-dissect has no counterpart field.
  Decoded by a content-anchored TLV walk - every prop validated by its `0x22`
  tag, with a 20-prop ceiling - never by offset arithmetic, which is the
  failure mode v0.2.5 had to fix in `read_loadout_spawn`.
- Cause is strictly additive: the walk is exception-wrapped so a truncated or
  malformed tail yields no cause while the kill event is still recorded.
  Differential eval re-measured at 96.71% (2849/2946, 14 matches), unchanged by
  this work. See the eval-baseline note below.
- New `recparser/cause_names.py` resolves cause ids to names. Entries are
  admitted only by ground truth (a 12-round controlled match with causes
  written down before parsing) or by intersecting killers' resolved loadout
  items across every appearance of an id down to a singleton. Plurality voting
  was rejected: it produces known-wrong names. An id absent from the table
  resolves to `null`, never a guess.
- `70077334926` deliberately ships unnamed. It is ground-truth-confirmed for a
  Fuze cluster-charge kill, but 8 organic kills by operators who cannot use
  cluster charges carry the same id. Distinguishing the two contexts needs a
  DBNO-bleedout recording, which requires a third player and is not
  collectable in a two-player custom game. Tracked in issue #<N>.
- Eval (`eval/run_eval_cause.py`, <N> rounds): cause-id extraction <X>%,
  name resolution <Y>%, controlled-match ground truth 12/12.
- `PARSER_VERSION` bumped 0.2.6 -> 0.2.7 to force re-ingestion.
```

- [ ] **Step 3: Add the shipped section to the findings doc**

Append to `docs/research/kill-cause-findings.md`, replacing nothing:

```markdown
## Shipped (2026-08-12, v0.2.7)

Shipped: `f86cdd65` as `cause: {name, id}` on Kill events
(`events.py:_read_cause_id`), plus `recparser/cause_names.py` with <N> named
ids - 9 from the phase-B ground truth, the rest derived by
intersection-to-singleton (`tools/research/derive_cause_names.py`).
Spec: `docs/specs/2026-08-12-kill-cause-ship-design.md`.

NOT shipped, and why:
- `70077334926` ships unnamed. The distinguishing DBNO-bleedout test needs a
  third player (DBNO requires 2+ per team, and a 2-stack means friendly-fire
  interference), so it is not collectable in the current controlled-recording
  setup.
- `82d816b6` / `419d9dd7` (killer/victim identity ids), the
  retransmission-mutating props, `c198de70` / `782e7b50`, and Death-record
  environmental causes remain decoded-but-unshipped research.
- Phase C organic re-verification was not performed.
```

- [ ] **Step 4: Update the roadmap row**

In `CLAUDE.md:26`, append to the phase-2 status cell, immediately before the closing ` |`, keeping the existing dated-milestone style:

```
; kill cause (which weapon/gadget/ability caused each kill) shipped 2026-08-12
```

Do not restructure the row or touch the other phase rows.

- [ ] **Step 5: File the follow-up issue**

```bash
gh issue create --repo milanmalhotra/r6-rec-parser \
  --title "Kill-cause residue: 70077334926 anomaly, tail props, phase C" \
  --body "Open items after v0.2.7 shipped the cause field (docs/research/kill-cause-findings.md).

1. 70077334926 dual-context anomaly. GT-confirmed as the Fuze cluster charge, but 8 organic kills by operators who cannot use cluster charges carry the same id. Ships unnamed. BLOCKED: the distinguishing test (down a player with gunfire, no finish, let them bleed out) needs a third player, because DBNO requires 2+ players per team and a 2-stack introduces friendly fire. Not collectable in the current custom-game setup.
2. Retransmission-mutating props b592028f / 10ec1922 / 0548b241 / 84bcc45b. DBNO-confirm and assist-count candidates; 393/1065 corpus kills have 2-6 duplicate records.
3. c198de70 and 782e7b50: two ~50/50 enums that are not team index.
4. Death-type records (19 in corpus): environmental causes, no cause decoded.
5. Phase C organic re-verification, not performed before shipping.
6. 82d816b6 / 419d9dd7 killer/victim identity ids: decoded, unshipped. Possible input to issue #12.3 survivor-ambiguity."
```

Put the returned issue number into the CHANGELOG entry's `issue #<N>` placeholder.

- [ ] **Step 6: Verify no placeholders remain**

```bash
grep -n "<N>\|<X>\|<Y>\|<owner>" CHANGELOG.md docs/research/kill-cause-findings.md
```
Expected: no output. Every placeholder must be replaced with a real measured value or issue number.

- [ ] **Step 7: Full verification before the final commit**

```bash
venv/Scripts/python -m pytest -q
venv/Scripts/python eval/run_eval.py
venv/Scripts/python eval/run_eval_cause.py
```
Expected: all tests pass; differential eval 96.71% (unchanged baseline); cause eval matches the figures written into the CHANGELOG. If a figure drifted, correct the CHANGELOG - do not leave a stale number.

- [ ] **Step 8: Commit**

```bash
git add recparser/__init__.py CHANGELOG.md docs/research/kill-cause-findings.md CLAUDE.md
git commit -F - <<'MSGEOF'
chore: ship kill cause as v0.2.7 - version bump, changelog, docs

PARSER_VERSION 0.2.6 -> 0.2.7 so Siege Coach re-ingests. CHANGELOG carries the
measured eval figures; the findings doc gains a shipped section recording
explicitly what did not ship and why, including the third-player blocker that
keeps 70077334926 unnamed.
MSGEOF
```

---

## Done When

- `venv/Scripts/python -m pytest -q` passes with no skips other than the absent-sample integration cases.
- `eval/run_eval.py` reports 96.71% (2849/2946, 14 matches) - unchanged from before this work. Not 100.0%; see the eval-baseline note.
- `eval/run_eval_cause.py` reports its figures and they appear verbatim in the CHANGELOG.
- `tests/test_kill_cause_integration.py` passes 13/13 when the GT sample is present.
- No id in `cause_names.py` contradicts ground truth, and `70077334926` resolves to `None`.
- `PARSER_VERSION` is `0.2.7`.
- The follow-up issue exists and the CHANGELOG references its real number.

## Notes on deviations from the spec

Two refinements decided while planning, both recorded here rather than silently applied:

1. **Spec section 1 said the walk routes type-08 through `r.uint64()` and type-04 through `r.uint32()`,** relying on the TLV type byte doubling as the leading size byte those helpers skip. The plan instead reads the type byte with `uint8()` and the value with `bytes(width)` plus `int.from_bytes`. The same bytes are consumed either way; the explicit form avoids depending on that coincidence and mirrors the already-proven research parser at `tools/research/scratch_kill_cause2.py:87-109`. Still no new primitives.
2. **The spec's derivation rule did not mention `REINFORCEMENT`.** It is a pseudo-item that `serialize.py:81-82` appends for every defender, so leaving it in the item sets would let any defender-only cause id intersect to `{REINFORCEMENT}` and be admitted under that name. Task 5 excludes it explicitly.
