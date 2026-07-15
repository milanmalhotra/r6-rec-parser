# Hit-Sequence Decoder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. **Task 1 is a research spike, run interactively in the main session (already complete as of this revision — see `docs/research/phase-2-findings.md` Session 6).** Its result is folded into Tasks 2+ below: TLV values are raw N-byte reads with no leading skip byte (do NOT use `ByteReader.uint32()`/`uint64()` for TLV values — see Task 3).

**Goal:** Decode the per-bullet hit-sequence records already found in research
(hit count, hit number, per-hit headshot, per-hit timing) into a new `hits`
output field, per `docs/specs/2026-07-15-phase-2-hit-sequence-decoder-design.md`.

**Architecture:** New `recparser/combat.py` module (research-derived, separate
from the faithful-port `events.py`) with a `read_hits` listener registered
under the existing `match_feedback` signature bytes, alongside (not replacing)
`events.py`'s existing `read_match_feedback`. A `CombatState` dataclass holds
the decoded hits; `RoundState` gets a `combat` field via a `TYPE_CHECKING`
forward reference to avoid a circular import. `round.py` wires the new
listener into `PATTERNS` and adds a post-parse `derive_kill_flags` step (same
shape as the existing `derive_round_outcome`). `serialize.py` adds one new
`hits` key to `round_to_dict`'s output.

**Tech Stack:** Python 3.14 stdlib only (no new deps), pytest for tests, `venv\Scripts\python`.

## Global Constraints

- Run everything via `venv\Scripts\python` (bare `python` on this machine is a broken 3.8).
- Zero runtime dependencies — pytest is dev-only.
- Never commit `.rec` files or decompressed streams. Test fixtures are
  synthetic bytes built in test code (see `tests/test_events_killfeed.py` for
  the established pattern); the real-sample integration test `skipif`s when
  `REC_SAMPLE`/the default path is absent.
- Strict mode raises `StreamError` with a byte offset; lenient mode records a
  per-record error dict. Never guess silently — an unrecognized TLV marker or
  type byte is an error, not a skipped byte.
- Branch: create and work on a new branch off `master` (e.g. `git checkout -b
  phase-2-hit-sequence`) before Task 2. Task 1's findings-doc append already
  landed on `master` (commit `77673de`, docs-only, matching the existing
  research-session commit pattern) — the new branch will include it.

---

### Task 1: Research spike — confirm kill-TLV byte grammar against real data — COMPLETE

**Already done (2026-07-15, commit `77673de`) — this section is kept for
record-keeping only.** Result: see `docs/research/phase-2-findings.md`
Session 6. Skip straight to Task 2.

<details>
<summary>Original task text (for reference)</summary>

**Run this interactively (main session or a fork with the real sample path
available), not as a blind subagent — it requires reading hex output and
judgment, matching this project's established research rhythm.**

**Files:**
- Create (temporary, scratchpad — do not commit): a spike script, e.g.
  `<scratchpad>/spike_tlv.py`
- Modify: `docs/research/phase-2-findings.md` (append a "Session 6" entry with
  the confirmed byte layout)

**Goal:** confirm two things that determine every subsequent task's byte math:
1. Whether TLV entries are literally `[marker: 1][hash: 4 LE][type: 1][value: N]`
   with `value` read as raw N bytes, or whether u32/u64-typed values carry an
   extra leading "size" byte the way `ByteReader.uint32()`/`uint64()` already
   assume elsewhere in this format (`stream.py`'s docstring: "uint32/uint64
   skip one leading size byte — the format always writes it").
2. That walking forward from the headshot byte using that grammar, for a kill
   with 2+ raw occurrences, produces `0x41B24805` values of `0, 1, ...` in
   file order across the duplicate records — i.e. the grammar is not just
   plausible but reproduces the already-confirmed finding.

**Step 1: Write the spike script**

```python
"""Spike: confirm kill-TLV grammar against the real Border match sample.
Not committed — throwaway research script, see docs/research/phase-2-findings.md
Session 6 for the confirmed output."""
import sys
from pathlib import Path

sys.path.insert(0, r"C:\Users\mnm04\Desktop\r6-rec-parser")

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.scan import scan
from recparser.stream import ByteReader
from recparser.errors import EndOfStream

SAMPLE = Path(
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"
    r"\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec"
)
MATCH_FEEDBACK_SIG = bytes.fromhex("5934e58b04")
KILL_INDICATOR = bytes.fromhex("22d9133cba")


def try_parse_kill(stream: bytes, offset: int):
    """Mirror events.read_match_feedback's leading fields only, return
    (shooter, victim, headshot, tlv_start_offset) or None if not a kill."""
    r = ByteReader(stream, offset)
    try:
        r.skip(38)
        if r.uint8() != 0:
            return None
        if r.bytes(5) != KILL_INDICATOR:
            return None
        shooter = r.string()
        r.skip(15)
        victim = r.string()
        if not shooter:
            return None
        r.skip(56)
        headshot = r.uint8() == 1
        return shooter, victim, headshot, r.offset
    except EndOfStream:
        return None


def main():
    data = SAMPLE.read_bytes()
    hr = ByteReader(data)
    read_header_magic(hr)
    read_header(hr)
    stream, _ = decompress_stream(data, hr.offset)

    hits = scan(stream, [MATCH_FEEDBACK_SIG])
    records = []
    for h in hits:
        parsed = try_parse_kill(stream, h.offset)
        if parsed:
            records.append(parsed)

    groups: dict[tuple, list] = {}
    for shooter, victim, headshot, tlv_off in records:
        groups.setdefault((shooter, victim), []).append((headshot, tlv_off))

    dupes = {k: v for k, v in groups.items() if len(v) > 1}
    print(f"{len(records)} kill records, {len(dupes)} shooter/victim pairs with 2+ occurrences")
    for (shooter, victim), occurrences in dupes.items():
        print(f"\n=== {shooter} -> {victim} : {len(occurrences)} occurrences ===")
        for headshot, tlv_off in occurrences:
            window = stream[tlv_off:tlv_off + 120]
            print(f"headshot={headshot} tlv_offset={tlv_off}")
            print(window.hex(" ", 1))


if __name__ == "__main__":
    main()
```

**Step 2: Run it**

Run: `venv\Scripts\python <scratchpad>\spike_tlv.py`

Expected: prints one or more `shooter -> victim` groups with 2+ occurrences
(session 2 found `refrag.. -> marshmei` and `refrag.. -> Bart12431` as
2-occurrence pairs and `Effectss. -> DMAN.S2` as a 3-occurrence group, all in
this same file). For each occurrence, a hex dump of the 120 bytes following
the headshot byte.

**Step 3: Manually decode the hex dump**

For each occurrence's hex dump: scan for byte `22` or `23` followed by 4 bytes
that, read little-endian, equal `0x41B24805` (byte sequence `05 48 b2 41` in
file order). Note:
- The byte immediately before it (should be the type byte: `01`, `04`, or `08`).
- Compare the SAME position across the group's occurrences — the value should
  increment by exactly 1 per occurrence (`0` then `1`, or `0`,`1`,`2` for a
  triple). Check whether the 4 bytes read immediately after the type byte
  give that sequence directly (no extra leading byte), or whether there's one
  extra byte between the type byte and the 4 real data bytes (matching
  `ByteReader.uint32()`'s "skip one leading size byte" convention) — try both
  interpretations on the raw hex and see which one actually produces `0, 1,
  ...` across the group.

**Step 4: Append confirmed findings to the findings doc**

Add a new `### 2026-07-15 — session 6: hit-sequence decoder productionization spike`
section to `docs/research/phase-2-findings.md` documenting:
- The exact confirmed TLV entry grammar (marker byte, hash byte order/size,
  type byte, value byte layout — state explicitly whether value reads carry
  the extra leading skip byte or not).
- A short hex excerpt (just the TLV chain bytes, not the full record/stream)
  for one confirmed occurrence, as evidence.
- Confirmation that the `0x41B24805` sequence reproduces `0, 1, ...` across
  the real duplicate-record group found.

Commit this addition (docs-only): `git add docs/research/phase-2-findings.md
&& git commit -m "docs: phase-2 session 6 — hit-TLV grammar confirmed for combat.py spike"`.

Delete the scratch spike script (not committed) once done.

</details>

---

### Task 2: `Hit`/`CombatState` dataclasses + `RoundState.combat` field

**Files:**
- Create: `recparser/combat.py`
- Modify: `recparser/events.py` (add `combat` field to `RoundState`)
- Test: `tests/test_combat.py` (new file)

**Interfaces:**
- Produces: `combat.Hit` dataclass (`shooter: str, victim: str, hit_number:
  int, time: str = "", time_in_seconds: float = 0.0, headshot: bool = False,
  is_kill: bool = False`); `combat.CombatState` dataclass (`hits: list[Hit] =
  field(default_factory=list)`); `events.RoundState.combat: "CombatState |
  None" = None`.

- [ ] **Step 1: Write the failing test for the dataclasses**

```python
# tests/test_combat.py
from recparser.combat import CombatState, Hit
from recparser.events import RoundState
from recparser.header import Header


def test_combat_state_defaults_empty():
    assert CombatState().hits == []


def test_round_state_has_combat_field_defaulting_to_none():
    st = RoundState(header=Header())
    assert st.combat is None


def test_hit_dataclass_fields():
    h = Hit(shooter="alice", victim="bob", hit_number=0, time="2:23",
             time_in_seconds=143.0, headshot=True, is_kill=True)
    assert (h.shooter, h.victim, h.hit_number) == ("alice", "bob", 0)
    assert (h.time, h.time_in_seconds, h.headshot, h.is_kill) == ("2:23", 143.0, True, True)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'recparser.combat'`

- [ ] **Step 3: Create `recparser/combat.py` with the dataclasses**

```python
"""Research-derived combat decoders — NOT a faithful r6-dissect port (compare
events.py, which is). Format authority: docs/research/phase-2-findings.md.
Byte-level TLV grammar confirmed against real data in that doc's Session 6."""
from dataclasses import dataclass, field


@dataclass
class Hit:
    shooter: str
    victim: str
    hit_number: int
    time: str = ""
    time_in_seconds: float = 0.0
    headshot: bool = False
    is_kill: bool = False


@dataclass
class CombatState:
    hits: list[Hit] = field(default_factory=list)
```

- [ ] **Step 4: Add the `combat` field to `RoundState` in `events.py`**

Modify `recparser/events.py`. Add near the top imports:

```python
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .combat import CombatState
```

Then add one field to the `RoundState` dataclass (after `match_feedback`):

```python
    match_feedback: list[MatchUpdate] = field(default_factory=list)
    combat: "CombatState | None" = None
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v`
Expected: PASS (3 tests)

- [ ] **Step 6: Run the full suite to confirm no regression**

Run: `venv\Scripts\python -m pytest -q`
Expected: all existing tests still pass (no import cycle — `events.py` only
references `CombatState` inside `TYPE_CHECKING`, so it never imports
`combat.py` at runtime).

- [ ] **Step 7: Commit**

```bash
git add recparser/combat.py recparser/events.py tests/test_combat.py
git commit -m "feat: add Hit/CombatState dataclasses for hit-sequence decoding"
```

---

### Task 3: `read_hits` TLV walker

**Files:**
- Modify: `recparser/combat.py`
- Test: `tests/test_combat.py`

**Interfaces:**
- Consumes: `events.RoundState` (for `st.time`, `st.time_raw`, and
  `st.combat`), `stream.ByteReader`, `errors.StreamError`.
- Produces: `combat.read_hits(r: ByteReader, st: RoundState) -> None` —
  matches the uniform `(ByteReader, RoundState) -> None` listener signature
  every other `PATTERNS` entry uses. Appends a `Hit` to `st.combat.hits` for
  every raw kill-TLV occurrence (no dedup). Requires `st.combat` to already be
  a `CombatState()` instance (set by the caller, see Task 4) — raises
  `AttributeError` naturally if `None` (a caller bug, not a data error, so no
  special handling needed).

Task 1's spike (see `docs/research/phase-2-findings.md`, "Session 6") confirmed
the exact grammar against real bytes: TLV values are **raw** N-byte reads with
**no** extra leading skip byte — unlike `ByteReader.uint32()`/`uint64()`,
which do have that skip baked in for other parts of this format (e.g.
`read_time`'s countdown clock). Do NOT call `r.uint32()`/`r.uint64()` for TLV
values — they would misalign by 1 byte and silently corrupt every field after
the first one read that way. Read raw bytes directly instead (code below
already reflects this). `r.uint8()` has no leading skip in the existing
implementation, so it's safe to reuse as-is for `type=0x01`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_combat.py (append)
from recparser.combat import read_hits
from recparser.errors import StreamError

KILL_INDICATOR = bytes.fromhex("22d9133cba")
HIT_NUMBER_HASH = 0x41B24805


def s(txt):
    b = txt.encode()
    return bytes([len(b)]) + b


def _tlv_u32(hash_val: int, value: int) -> bytes:
    return (b"\x22" + hash_val.to_bytes(4, "little") + b"\x04"
            + value.to_bytes(4, "little"))


def _tlv_u8(hash_val: int, value: int) -> bytes:
    return b"\x22" + hash_val.to_bytes(4, "little") + b"\x01" + bytes([value])


def kill_bytes_with_tlv(killer, victim, headshot, hit_number, extra_tlv=b""):
    return (b"\x00" * 38
            + b"\x00"
            + KILL_INDICATOR
            + s(killer)
            + b"\x00" * 15
            + s(victim)
            + b"\x00" * 56
            + (b"\x01" if headshot else b"\x00")
            + extra_tlv
            + _tlv_u32(HIT_NUMBER_HASH, hit_number)
            + b"pad")


def _round_state(time_=143.0, time_raw="2:23"):
    from recparser.events import RoundState
    from recparser.header import Header
    st = RoundState(header=Header(), time=time_, time_raw=time_raw)
    st.combat = CombatState()
    return st


def test_single_hit_kill_decoded():
    st = _round_state()
    read_hits(ByteReader(kill_bytes_with_tlv("alice", "bob", True, 0)), st)
    (h,) = st.combat.hits
    assert (h.shooter, h.victim, h.hit_number, h.headshot) == ("alice", "bob", 0, True)
    assert (h.time, h.time_in_seconds) == ("2:23", 143.0)


def test_two_occurrences_both_kept_no_dedup():
    st = _round_state()
    read_hits(ByteReader(kill_bytes_with_tlv("alice", "bob", False, 0)), st)
    read_hits(ByteReader(kill_bytes_with_tlv("alice", "bob", True, 1)), st)
    assert len(st.combat.hits) == 2
    assert [h.hit_number for h in st.combat.hits] == [0, 1]
    assert [h.headshot for h in st.combat.hits] == [False, True]


def test_unrelated_tlv_fields_are_skipped():
    st = _round_state()
    extra = _tlv_u8(0x8F0292B5, 1)  # not-first-hit flag, must not confuse the walker
    read_hits(ByteReader(kill_bytes_with_tlv("alice", "bob", True, 1, extra_tlv=extra)), st)
    (h,) = st.combat.hits
    assert h.hit_number == 1


def test_unrecognized_type_byte_raises_strict():
    bad = b"\x22" + (0x99999999).to_bytes(4, "little") + b"\xFF"
    data = (b"\x00" * 38 + b"\x00" + KILL_INDICATOR + s("alice") + b"\x00" * 15
            + s("bob") + b"\x00" * 56 + b"\x01" + bad)
    st = _round_state()
    try:
        read_hits(ByteReader(data), st)
        assert False, "expected StreamError"
    except StreamError:
        pass


def test_non_kill_match_feedback_ignored():
    st = _round_state()
    data = b"\x00" * 38 + b"\x0a" + b"whatever--" + b"pad"
    read_hits(ByteReader(data), st)
    assert st.combat.hits == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v`
Expected: FAIL — `ImportError: cannot import name 'read_hits'`

- [ ] **Step 3: Implement `read_hits` in `recparser/combat.py`**

```python
from .errors import StreamError
from .events import RoundState
from .stream import ByteReader

KILL_INDICATOR = bytes.fromhex("22d9133cba")
HIT_NUMBER_HASH = 0x41B24805
TLV_MARKERS = (0x22, 0x23)
MAX_TLV_ENTRIES = 40  # generous margin over the ~20 hash-tagged fields the
                       # findings doc documents in this chain


def _read_tlv_value(r: ByteReader, type_byte: int) -> int:
    # Raw N-byte reads, no leading skip byte — confirmed against real data in
    # docs/research/phase-2-findings.md Session 6. Do NOT use
    # ByteReader.uint32()/uint64() here; they assume an extra leading byte
    # that this TLV grammar does not have.
    if type_byte == 0x01:
        return r.uint8()
    if type_byte == 0x04:
        return int.from_bytes(r.bytes(4), "little")
    if type_byte == 0x08:
        return int.from_bytes(r.bytes(8), "little")
    raise StreamError(f"unrecognized TLV type byte {type_byte:#x}", offset=r.offset)


def read_hits(r: ByteReader, st: RoundState) -> None:
    r.skip(38)
    if r.uint8() != 0:
        return
    if r.bytes(5) != KILL_INDICATOR:
        return
    shooter = r.string()
    r.skip(15)
    victim = r.string()
    if not shooter:
        return
    r.skip(56)
    headshot = r.uint8() == 1

    hit_number = None
    for _ in range(MAX_TLV_ENTRIES):
        marker = r.uint8()
        if marker not in TLV_MARKERS:
            raise StreamError(f"unexpected TLV marker byte {marker:#x}", offset=r.offset)
        tlv_hash = int.from_bytes(r.bytes(4), "little")
        type_byte = r.uint8()
        value = _read_tlv_value(r, type_byte)
        if tlv_hash == HIT_NUMBER_HASH:
            hit_number = value
            break
    if hit_number is None:
        raise StreamError("hit-sequence hash not found in TLV chain", offset=r.offset)

    st.combat.hits.append(Hit(
        shooter=shooter, victim=victim, hit_number=hit_number,
        time=st.time_raw, time_in_seconds=st.time, headshot=headshot,
    ))
```

Add `Hit`/`CombatState` imports already present from Task 2 at the top of the
file (they're defined in the same module, no import needed).

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_combat.py -v`
Expected: PASS (all tests from Task 2 + Task 3)

- [ ] **Step 5: Run the full suite**

Run: `venv\Scripts\python -m pytest -q`
Expected: all pass, no regressions.

- [ ] **Step 6: Commit**

```bash
git add recparser/combat.py tests/test_combat.py
git commit -m "feat: decode per-bullet hit-sequence TLV chain in combat.py"
```

---

### Task 4: Wire into `round.py` — `PATTERNS` entry + `derive_kill_flags`

**Files:**
- Modify: `recparser/round.py`
- Test: `tests/test_round.py`

**Interfaces:**
- Consumes: `combat.read_hits`, `combat.CombatState`, `combat.Hit`.
- Produces: `round.derive_kill_flags(st: RoundState) -> None` — groups
  `st.combat.hits` by `(shooter, victim)`, sets `is_kill = True` on the
  max-`hit_number` entry in each group. `round.PATTERNS` gains a `"hits"`
  entry. `round.parse_round` initializes `st.combat = CombatState()` before
  scanning and calls `derive_kill_flags(st)` after the listener loop,
  alongside the existing `derive_round_outcome(st)` call.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_round.py (append)
from recparser.combat import CombatState, Hit
from recparser.round import derive_kill_flags


def test_derive_kill_flags_marks_max_hit_number_per_pair():
    st = _state()
    st.combat = CombatState(hits=[
        Hit(shooter="a", victim="b", hit_number=0),
        Hit(shooter="a", victim="b", hit_number=1),
        Hit(shooter="c", victim="d", hit_number=0),
    ])
    derive_kill_flags(st)
    flags = [(h.shooter, h.victim, h.hit_number, h.is_kill) for h in st.combat.hits]
    assert flags == [("a", "b", 0, False), ("a", "b", 1, True), ("c", "d", 0, True)]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v -k derive_kill_flags`
Expected: FAIL — `ImportError: cannot import name 'derive_kill_flags'`

- [ ] **Step 3: Implement in `recparser/round.py`**

Add to the imports at the top:

```python
from .combat import CombatState, read_hits
```

Add the "hits" entry to `PATTERNS` (after the existing `match_feedback` entry):

```python
PATTERNS = [
    ("player", bytes.fromhex("2207949bdc"), read_player),
    ("atk_op_swap", bytes.fromhex("22a9260be4"), read_atk_op_swap),
    ("spawn", bytes.fromhex("af9899ca"), read_spawn),
    ("time", bytes.fromhex("1f07efc9"), read_time),
    ("match_feedback", bytes.fromhex("5934e58b04"), read_match_feedback),
    ("hits", bytes.fromhex("5934e58b04"), read_hits),
    ("defuser_timer", bytes.fromhex("22a9c858d9"), read_defuser_timer),
]
```

Add a new function near `derive_round_outcome`:

```python
def derive_kill_flags(st: RoundState) -> None:
    groups: dict[tuple, list] = {}
    for h in st.combat.hits:
        groups.setdefault((h.shooter, h.victim), []).append(h)
    for group in groups.values():
        max(group, key=lambda h: h.hit_number).is_kill = True
```

In `parse_round`, initialize combat state before scanning and call the new
derive step after the loop:

```python
    st = RoundState(header=header)
    st.combat = CombatState()
    errors: list[dict] = []
    for h in hits:
        name, _, listener = PATTERNS[h.pattern_index]
        try:
            listener(ByteReader(stream, h.offset), st)
        except EndOfStream:
            break
        except StreamError as e:
            if strict:
                raise
            errors.append({"listener": name, "offset": h.offset, "error": str(e)})
    derive_round_outcome(st)
    derive_kill_flags(st)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v`
Expected: PASS

- [ ] **Step 5: Run the full suite**

Run: `venv\Scripts\python -m pytest -q`
Expected: all pass. (Note: registering `"hits"` under the same signature bytes
as `"match_feedback"` means `scan()` finds that 5-byte pattern twice per
occurrence — once per `PATTERNS` entry — which is intentional per
`scan.py`'s per-pattern independent search; census counts for `"hits"` and
`"match_feedback"` will be identical and both correct.)

- [ ] **Step 6: Commit**

```bash
git add recparser/round.py tests/test_round.py
git commit -m "feat: wire hit-sequence decoder into round parsing + derive isKill"
```

---

### Task 5: Serialize `hits` into `round_to_dict`

**Files:**
- Modify: `recparser/serialize.py`
- Test: `tests/test_round.py`

**Interfaces:**
- Produces: `round_to_dict` output gains `d["hits"]`, a list of dicts with
  keys `shooter, victim, hitNumber, timeSecs, headshot, isKill` (camelCase,
  matching every other key in this function).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_round.py (append)
def test_round_to_dict_includes_hits():
    st = _state()
    st.combat = CombatState(hits=[
        Hit(shooter="alice", victim="bob", hit_number=1, time="2:20",
            time_in_seconds=140.0, headshot=True, is_kill=True),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["hits"] == [{
        "shooter": "alice", "victim": "bob", "hitNumber": 1,
        "timeSecs": 140.0, "headshot": True, "isKill": True,
    }]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v -k includes_hits`
Expected: FAIL — `KeyError: 'hits'`

- [ ] **Step 3: Implement in `recparser/serialize.py`**

Add near `_update_to_dict`:

```python
from .combat import Hit


def _hit_to_dict(h: Hit) -> dict:
    return {
        "shooter": h.shooter, "victim": h.victim, "hitNumber": h.hit_number,
        "timeSecs": h.time_in_seconds, "headshot": h.headshot, "isKill": h.is_kill,
    }
```

In `round_to_dict`, after the `matchFeedback` line:

```python
    d["matchFeedback"] = [_update_to_dict(u) for u in st.match_feedback]
    d["hits"] = [_hit_to_dict(h) for h in st.combat.hits] if st.combat else []
```

(The `if st.combat else []` guard covers callers like existing `test_round.py`
tests that construct a bare `RoundState` without setting `.combat` —
`_state()`'s helper doesn't set it, and several pre-existing tests call
`round_to_dict` directly without touching combat state at all.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v`
Expected: PASS

- [ ] **Step 5: Run the full suite**

Run: `venv\Scripts\python -m pytest -q`
Expected: all pass — including the pre-existing `test_round_to_dict_shape`
test, which doesn't set `st.combat` and should now get `d["hits"] == []`
rather than raising.

- [ ] **Step 6: Commit**

```bash
git add recparser/serialize.py tests/test_round.py
git commit -m "feat: serialize hits array in round_to_dict output"
```

---

### Task 6: Integration test against the real footage-verified round — REVISED

**Revised 2026-07-15 after a BLOCKED report from the first implementer
attempt.** The original version of this task (see the report at
`.superpowers/sdd/task-6-report.md` if present) assumed all 4 footage-verified
pairs from research session 2 live in the single R01 round file (`SAMPLE`).
That's wrong: only `refrag.. -> marshmei` (count 2) is in R01. The other
three (`refrag.. -> Bart12431` count 2, `Effectss. -> DMAN.S2` count 3,
`JUICEBOX3910 -> WonderWaffles16` count 1) are in **R03** of the same match —
`docs/research/phase-2-findings.md` itself already tags two of them `(R03,
...)`, the implementer just hadn't cross-checked which physical file that
corresponded to. All four counts and isKill placements were independently
confirmed correct by hand against the raw files; this is a test-scoping
defect in the plan, not a decoder bug. Fixed by parsing the whole match
folder (`recparser.match.parse_match`, already used by `tests/test_match.py`)
instead of a single round file.

**Files:**
- Test: `tests/test_round.py`

**Interfaces:**
- Consumes: `recparser.match.parse_match` (already exists, see
  `recparser/match.py` — takes a folder path, returns `{"parserVersion":...,
  "matchID":..., "rounds": [round_dict, ...]}` sorted by filename), `SAMPLE`
  (already defined at the top of `tests/test_round.py` — its `.parent` is the
  match folder containing all 3 round files).

- [ ] **Step 1: Write the test**

```python
# tests/test_round.py (append) — add this import near the top with the others:
# from recparser.match import parse_match

@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_hits_match_footage_verified_counts():
    d = parse_match(SAMPLE.parent)
    all_hits = [h for r in d["rounds"] for h in r.get("hits", [])]
    by_pair: dict[tuple, list] = {}
    for h in all_hits:
        by_pair.setdefault((h["shooter"], h["victim"]), []).append(h)

    expected_counts = {
        ("refrag..", "marshmei"): 2,
        ("refrag..", "Bart12431"): 2,
        ("Effectss.", "DMAN.S2"): 3,
        ("JUICEBOX3910", "WonderWaffles16"): 1,
    }
    for pair, expected in expected_counts.items():
        assert pair in by_pair, f"missing pair {pair}"
        hits = by_pair[pair]
        assert len(hits) == expected, f"{pair}: expected {expected} hits, got {len(hits)}"
        hits_sorted = sorted(hits, key=lambda h: h["hitNumber"])
        assert [h["hitNumber"] for h in hits_sorted] == list(range(expected))
        assert hits_sorted[-1]["isKill"] is True
        assert all(not h["isKill"] for h in hits_sorted[:-1])
```

**If any username doesn't match** (the docs may have lightly reformatted real
usernames), first run
`venv\Scripts\python -c "from recparser.match import parse_match; d = parse_match(r'<SAMPLE.parent path>'); hits=[h for r in d['rounds'] for h in r.get('hits',[])]; from collections import Counter; c=Counter((h['shooter'],h['victim']) for h in hits); print(sorted(p for p,n in c.items() if n>1))"`
to print the real multi-hit pairs (across all 3 rounds) and correct the
`expected_counts` dict to match exactly — don't adjust the counts
themselves, only the username strings, since the counts are the
footage-verified fact from research session 2. If a hit COUNT (not a
username spelling) doesn't match, STOP — that's a decoder bug or a wrong
footage-verified fact, not something to paper over by editing the test.

- [ ] **Step 2: Run it**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v -k footage_verified`
Expected: PASS (or corrected per the note above, still PASS after fixing
usernames only)

- [ ] **Step 3: Run the full suite one more time**

Run: `venv\Scripts\python -m pytest -q`
Expected: all pass.

- [ ] **Step 4: Commit**

```bash
git add tests/test_round.py
git commit -m "test: verify hit-sequence decoder against footage-verified kill counts"
```

---

### Task 7: Close out — findings doc gap flag

**Files:**
- Modify: `docs/research/phase-2-findings.md`

- [ ] **Step 1: Append a short note**

Add to the end of the findings doc:

```markdown
### 2026-07-15 — hit-sequence decoder productionized

`recparser/combat.py`'s `read_hits` now decodes per-bullet hit records
(hit count, hit number, per-hit headshot, per-hit timing, derived isKill) into
the `hits` output field. Verified against the 4 footage-verified kills from
session 2 (exact hit counts + correct final-hit isKill flag), not against
r6data — see `docs/specs/2026-07-15-phase-2-hit-sequence-decoder-design.md`
for why. **Gap flag:** `eval/compare_r6data.py`'s `compare_hits()` still keys
on `damage`/`isDBNO`, which are r6data-fabricated and not emitted by this
decoder — that comparator cannot score this output as-is and needs rework
(narrower key on shooter/victim/headshot, or drop in favor of footage-based
verification) before any future hits work tries to wire into it.
```

- [ ] **Step 2: Commit**

```bash
git add docs/research/phase-2-findings.md
git commit -m "docs: close out hit-sequence decoder slice, flag compare_hits() gap"
```

---

## Self-Review Notes

- **Spec coverage:** Module/data model (Task 2), decoding approach (Task 3),
  output schema (Task 5), verification via unit + footage integration test
  (Tasks 3 + 6), findings-doc gap flag (Task 7) — all covered. The spec's "Out
  of scope" list (damage/hpAfter/isDBNO, `0x5BC4BC84`, shots/loadouts, DBNO-
  without-kill, `events.py` dedup changes) has no corresponding task, as
  intended.
- **Placeholder scan:** no TBD/TODO; Task 1's byte-grammar uncertainty is
  handled by making it an explicit spike task with real commands to run and a
  concrete decision procedure, not a placeholder in a later task.
- **Type consistency:** `Hit`/`CombatState` field names match across Tasks
  2-6 (`hit_number`, `time_in_seconds`, `is_kill`, etc.); `read_hits` signature
  `(ByteReader, RoundState)` matches the uniform `PATTERNS` listener shape
  used everywhere in `round.py`.
