# Phase 2 Shots/Hits Decoder v2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the buggy `hit_number`-based hits decoder with a real per-hit
decoder built on a newly-discovered packet-framed property-update stream —
victim, damage, millisecond timing, and kill-anchored shooter attribution —
per `docs/specs/2026-07-17-phase-2-shots-hits-decoder-design.md`.

**Architecture:** Two new modules. `recparser/proplog.py` is the reusable,
combat-agnostic primitive for the packet-level property-update grammar
(pattern search + `23`/`22`-form record recognition + a millisecond
round-clock lookup). `recparser/hits.py` builds the identity chain, hit/kill/
ammo extraction, and shooter attribution on top of it, exposing one public
`read_hits()` entry point. `recparser/combat.py` keeps only the unrelated
loadout TLV decoder. Wiring happens in `recparser/round.py::parse_round` as a
direct call (not a signature-scan `PATTERNS` entry), since this decoder needs
a full-stream view, not a single record offset.

**Tech Stack:** Pure Python 3.14 (stdlib only), pytest for tests.

## Global Constraints

- Run all Python via `venv\Scripts\python` (bare `python` on this machine is
  a broken 3.8).
- Zero runtime dependencies — pytest is dev-only; do not add packages.
- Never commit `.rec` files or decompressed stream bytes. All test fixtures
  are synthetic bytes built in test code; real-file integration tests
  `skipif` when the sample is absent.
- `recparser/hits.py` (like `recparser/combat.py`) is research-derived, NOT
  a faithful r6-dissect port — say so in its module docstring, same as
  `combat.py`'s existing docstring does.
- Parsers must not guess silently: strict mode raises `StreamError` with a
  byte offset; lenient mode records a per-record error and continues.
- Already on branch `phase-2-shots` (created off `master`) — do not commit
  directly to `master`.
- Standing exception: commits without asking are fine on this feature branch
  during this plan's execution (per `CLAUDE.md`).
- Subagent model floor: sonnet — never haiku.

---

### Task 1: `recparser/proplog.py` — packet-property primitives + clock table

**Files:**
- Create: `recparser/proplog.py`
- Test: `tests/test_proplog.py`

**Interfaces:**
- Produces: `find_all(stream: bytes, needle: bytes, start: int = 0, end: int | None = None) -> Iterator[int]`;
  `full_form_handle(stream: bytes, prop_offset: int) -> bytes | None`;
  `is_continuation_form(stream: bytes, prop_offset: int) -> bool`;
  `read_typed_value(stream: bytes, pos: int, type_byte: int) -> tuple[bytes, int]`
  (raises `recparser.errors.StreamError` on an unrecognized type byte);
  `class ClockTable: __init__(self, stream: bytes)` (raises `StreamError` if
  no clock entries found), `.region_start: int`, `.ms_at(offset: int) -> int | None`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_proplog.py`:

```python
import pytest

from recparser.errors import StreamError
from recparser.proplog import (
    ClockTable, find_all, full_form_handle, is_continuation_form, read_typed_value,
)

CLOCK_PROP = bytes.fromhex("1837466c")


def _full_form(handle: bytes, prop: bytes, type_byte: int, value: bytes) -> bytes:
    return b"\x23" + handle + b"\x00\x00\x00\x00" + prop + bytes([type_byte]) + value


def test_find_all_yields_every_occurrence():
    stream = b"ab" + b"XY" + b"cd" + b"XY" + b"ef"
    assert list(find_all(stream, b"XY")) == [2, 6]


def test_find_all_empty_when_absent():
    assert list(find_all(b"abcdef", b"XY")) == []


def test_full_form_handle_returns_handle_bytes():
    handle = bytes.fromhex("11223344")
    rec = _full_form(handle, CLOCK_PROP, 0x04, (5000).to_bytes(4, "little"))
    prop_offset = 9  # marker(1) + handle(4) + zero(4)
    assert full_form_handle(rec, prop_offset) == handle


def test_full_form_handle_none_when_marker_wrong():
    rec = b"\x99\x11\x22\x33\x44\x00\x00\x00\x00" + CLOCK_PROP
    assert full_form_handle(rec, 9) is None


def test_full_form_handle_none_when_padding_not_zero():
    rec = b"\x23\x11\x22\x33\x44\x01\x00\x00\x00" + CLOCK_PROP
    assert full_form_handle(rec, 9) is None


def test_full_form_handle_none_when_too_close_to_start():
    assert full_form_handle(b"\x23\x00\x00\x00\x00", 3) is None


def test_is_continuation_form_true_when_preceded_by_0x22():
    rec = b"\x22" + CLOCK_PROP
    assert is_continuation_form(rec, 1) is True


def test_is_continuation_form_false_otherwise():
    rec = b"\x23" + CLOCK_PROP
    assert is_continuation_form(rec, 1) is False


def test_read_typed_value_u8():
    raw, next_pos = read_typed_value(b"\x2a" + b"rest", 0, 0x01)
    assert raw == b"\x2a" and next_pos == 1


def test_read_typed_value_u32():
    stream = (1000).to_bytes(4, "little") + b"rest"
    raw, next_pos = read_typed_value(stream, 0, 0x04)
    assert raw == (1000).to_bytes(4, "little") and next_pos == 4


def test_read_typed_value_u64():
    stream = (123456789).to_bytes(8, "little") + b"rest"
    raw, next_pos = read_typed_value(stream, 0, 0x08)
    assert raw == (123456789).to_bytes(8, "little") and next_pos == 8


def test_read_typed_value_raises_on_unknown_type():
    with pytest.raises(StreamError):
        read_typed_value(b"\x00\x00\x00\x00", 0, 0xFF)


def _clock(handle: bytes, ms: int) -> bytes:
    return _full_form(handle, CLOCK_PROP, 0x04, ms.to_bytes(4, "little"))


def test_clock_table_ms_at_resolves_nearest_preceding_entry():
    h = bytes.fromhex("aabbccdd")
    entries = [_clock(h, 5000), _clock(h, 4965), _clock(h, 4930)]
    stream = b"".join(entries)
    clock = ClockTable(stream)
    off0 = 9
    off1 = len(entries[0]) + 9
    off2 = len(entries[0]) + len(entries[1]) + 9
    assert clock.ms_at(off0) == 5000
    assert clock.ms_at(off1) == 4965
    assert clock.ms_at(off1 + 3) == 4965  # between two entries -> most recent one
    assert clock.ms_at(off2) == 4930


def test_clock_table_region_start_skips_earlier_coincidental_lower_value():
    h = bytes.fromhex("aabbccdd")
    junk = _clock(h, 1000)  # lower than the real region's starting value
    real = [_clock(h, 5000), _clock(h, 4965)]
    stream = junk + b"\x00" * 20 + b"".join(real)
    clock = ClockTable(stream)
    assert clock.region_start == len(junk) + 20 + 9
    assert clock.ms_at(clock.region_start) == 5000


def test_clock_table_raises_when_no_entries():
    with pytest.raises(StreamError):
        ClockTable(b"\x00" * 50)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_proplog.py -v`
Expected: FAIL/ERROR — `ModuleNotFoundError: No module named 'recparser.proplog'`

- [ ] **Step 3: Implement `recparser/proplog.py`**

```python
"""Packet-level property-update stream primitives - the packed record
grammar underlying the phase-0/1 known-format signatures and the phase-2
hits/kills/ammo signals alike. Format authority:
docs/research/phase-2-findings.md, session 10. Not r6-dissect: this grammar
was never previously documented by that project."""
from .errors import StreamError

CLOCK_PROP = bytes.fromhex("1837466c")


def find_all(stream: bytes, needle: bytes, start: int = 0, end: int | None = None):
    end = len(stream) if end is None else end
    i = stream.find(needle, start, end)
    while i != -1:
        yield i
        i = stream.find(needle, i + 1, end)


def full_form_handle(stream: bytes, prop_offset: int) -> bytes | None:
    """If the 4-byte property hash at `prop_offset` is preceded by a valid
    23-form header (`23 <handle:4> 00000000`), return the 4-byte owning
    entity handle. Otherwise None."""
    if prop_offset < 9:
        return None
    if stream[prop_offset - 9] != 0x23:
        return None
    if stream[prop_offset - 4:prop_offset] != b"\x00\x00\x00\x00":
        return None
    return stream[prop_offset - 8:prop_offset - 4]


def is_continuation_form(stream: bytes, prop_offset: int) -> bool:
    """22-form: a bare `22 <prop:4>` continuation on the current entity."""
    return prop_offset >= 1 and stream[prop_offset - 1] == 0x22


def read_typed_value(stream: bytes, pos: int, type_byte: int) -> tuple[bytes, int]:
    """Returns (raw value bytes, offset just past the value). The type byte
    is ambiguous between int/float purposes - callers decode the raw bytes
    themselves (int.from_bytes or struct.unpack('<f', ...)) once they know
    which specific property they're reading."""
    if type_byte == 0x01:
        return stream[pos:pos + 1], pos + 1
    if type_byte == 0x04:
        return stream[pos:pos + 4], pos + 4
    if type_byte == 0x08:
        return stream[pos:pos + 8], pos + 8
    raise StreamError(f"unrecognized property type byte {type_byte:#x}", offset=pos)


class ClockTable:
    """Millisecond round-clock lookup (`1837466c`), binary-searchable by
    stream offset. The clock counts DOWN, so the real per-tick region starts
    at the first occurrence of the maximum ms value seen anywhere in the
    stream - earlier coincidental byte matches (e.g. in the init/loadout
    region) are excluded from the lookup table."""

    def __init__(self, stream: bytes):
        entries = []
        for i in find_all(stream, CLOCK_PROP):
            if stream[i + 4] != 0x04:
                continue
            if full_form_handle(stream, i) is None and not is_continuation_form(stream, i):
                continue
            ms = int.from_bytes(stream[i + 5:i + 9], "little")
            entries.append((i, ms))
        if not entries:
            raise StreamError("no round-clock entries found in stream", offset=0)
        max_ms = max(ms for _, ms in entries)
        self.region_start = next(o for o, ms in entries if ms == max_ms)
        self._table = [(o, ms) for o, ms in entries if o >= self.region_start]

    def ms_at(self, offset: int) -> int | None:
        lo, hi = 0, len(self._table)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._table[mid][0] <= offset:
                lo = mid + 1
            else:
                hi = mid
        return self._table[lo - 1][1] if lo else None
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_proplog.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add recparser/proplog.py tests/test_proplog.py
git commit -m "feat: add packet-property stream primitives (proplog.py)"
```

---

### Task 2: `recparser/hits.py` — hits/kills decoder with shooter attribution

**Files:**
- Create: `recparser/hits.py`
- Test: `tests/test_hits.py`

**Interfaces:**
- Consumes: `recparser.proplog.{find_all, full_form_handle, ClockTable}`;
  `recparser.events.MatchUpdate` (fields: `type: str`, `username: str`,
  `target: str`, `headshot: bool | None`); `recparser.errors.StreamError`.
- Produces:
  ```python
  @dataclass
  class Hit:
      victim: str
      time: str
      time_in_seconds: float
      hp_before: float | None
      hp_after: float
      max_hp: float | None
      damage: float | None
      headshot: bool
      is_kill: bool
      shooter: str | None
      shooter_unknown_reason: str | None
  ```
  `NO_GUNFIRE_CORRELATED = "no_gunfire_correlated"`,
  `NO_KILL_ANCHOR = "no_kill_anchor"` (string constants — the two literal
  values `shooter_unknown_reason` may take).
  `read_hits(stream: bytes, match_feedback: list[MatchUpdate], strict: bool, errors: list[dict]) -> list[Hit]`
  — raises `StreamError` in strict mode when a hit's victim tracker doesn't
  resolve to a known player; in lenient mode appends
  `{"listener": "hits", "offset": <int>, "error": <str>}` to `errors` and
  skips that one hit.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_hits.py`:

```python
import struct

import pytest

from recparser.errors import StreamError
from recparser.events import MatchUpdate
from recparser.hits import NO_GUNFIRE_CORRELATED, NO_KILL_ANCHOR, read_hits

CLOCK_PROP = bytes.fromhex("1837466c")
HIT_PROP = bytes.fromhex("252676c9")
KILL_PROP = bytes.fromhex("1cd2b19d")
FRAC_AFTER_PROP = bytes.fromhex("08bf9dfb")
FRAC_BEFORE_PROP = bytes.fromhex("dd7b52c9")
AMMO_PROP = bytes.fromhex("77ca96de")
SHOOTER_NAME_PROP = bytes.fromhex("d9133cba")
VICTIM_NAME_PROP = bytes.fromhex("ac190f70")
UUID_PROP = bytes.fromhex("8a509bd0")
TRACKER_PTR_PROP = bytes.fromhex("4154dcc4")
PLAYER_SIG = bytes.fromhex("2207949bdc")


def _full_form(handle: bytes, prop: bytes, type_byte: int, value: bytes) -> bytes:
    return b"\x23" + handle + b"\x00\x00\x00\x00" + prop + bytes([type_byte]) + value


def _continuation(prop: bytes, type_byte: int, value: bytes) -> bytes:
    return b"\x22" + prop + bytes([type_byte]) + value


def _clock(handle: bytes, ms: int) -> bytes:
    return _full_form(handle, CLOCK_PROP, 0x04, ms.to_bytes(4, "little"))


def _player_record(name: str) -> bytes:
    nb = name.encode()
    return PLAYER_SIG + bytes([len(nb)]) + nb


def _uuid_record(owner: bytes, uuid_str: str) -> bytes:
    ub = uuid_str.encode()
    assert len(ub) == 0x24
    return b"\x23" + owner + b"\x00\x00\x00\x00" + UUID_PROP + bytes([0x24]) + ub


def _tracker_ptr_record(owner: bytes, target: bytes) -> bytes:
    return b"\x23" + owner + b"\x00\x00\x00\x00" + TRACKER_PTR_PROP + target


def _shooter_name_record(name: str) -> bytes:
    nb = name.encode()
    return b"\x22" + SHOOTER_NAME_PROP + bytes([len(nb)]) + nb


def _victim_name_record(name: str) -> bytes:
    nb = name.encode()
    return b"\x22" + VICTIM_NAME_PROP + bytes([len(nb)]) + nb


def _kill_event_record(handle: bytes) -> bytes:
    return _full_form(handle, KILL_PROP, 0x04, (0).to_bytes(4, "little"))


def _hit_event_record(tracker: bytes, hp_after: int, frac_after=None, frac_before=None) -> bytes:
    rec = _full_form(tracker, HIT_PROP, 0x04, hp_after.to_bytes(4, "little"))
    if frac_after is not None:
        rec += _continuation(FRAC_AFTER_PROP, 0x04, struct.pack("<f", frac_after))
    if frac_before is not None:
        rec += _continuation(FRAC_BEFORE_PROP, 0x04, struct.pack("<f", frac_before))
    return rec


def _ammo_event_record(weapon: bytes, mag: int) -> bytes:
    return _full_form(weapon, AMMO_PROP, 0x04, mag.to_bytes(4, "little"))


BOB_UUID = "11111111-1111-1111-1111-111111111111"
BOB_OWNER = bytes.fromhex("b0b00001")
BOB_TRACKER = bytes.fromhex("b0b0beef")
ALICE_WEAPON = bytes.fromhex("a11ceeee")


def _init_region(names=("alice", "bob")) -> bytes:
    # "bob" is the only player whose identity chain we need in these tests -
    # shooter names come from the kill event's own co-located strings, not
    # from the tracker chain.
    return (
        b"".join(_player_record(n) for n in names)
        + _uuid_record(BOB_OWNER, BOB_UUID)
        + _tracker_ptr_record(BOB_OWNER, BOB_TRACKER)
    )


def test_identity_chain_uses_nearest_preceding_player_record():
    charlie_owner = bytes.fromhex("c0c0c0c0")
    charlie_tracker = bytes.fromhex("c0c0beef")
    stream = (
        _player_record("alice")
        + _player_record("bob")
        + _player_record("charlie")
        + _uuid_record(charlie_owner, "22222222-2222-2222-2222-222222222222")
        + _tracker_ptr_record(charlie_owner, charlie_tracker)
        + _clock(charlie_tracker, 100000)
        + _hit_event_record(charlie_tracker, hp_after=60, frac_after=0.6, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "charlie"


def test_basic_hit_resolves_victim_damage_and_shooter():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        # a kill elsewhere in the round anchors ALICE_WEAPON -> alice
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 29)  # fires right at the kill above
        + _clock(BOB_TRACKER, 50000)
        + _ammo_event_record(ALICE_WEAPON, 28)  # separate burst, near the hit below
        + _clock(BOB_TRACKER, 49950)
        + _hit_event_record(BOB_TRACKER, hp_after=76, frac_after=0.76, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.victim == "bob"
    assert h.shooter == "alice"
    assert h.hp_after == 76.0
    assert round(h.max_hp, 2) == 100.0
    assert round(h.hp_before, 2) == 100.0
    assert round(h.damage, 2) == 24.0
    assert h.is_kill is False
    assert h.headshot is False
    assert h.shooter_unknown_reason is None


def test_hit_with_no_gunfire_correlated_stays_unattributed():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(BOB_TRACKER, hp_after=77, frac_after=0.77, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter is None
    assert h.shooter_unknown_reason == NO_GUNFIRE_CORRELATED


def test_hit_with_gunfire_but_no_kill_anchor():
    weapon = bytes.fromhex("deadbeef")
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _ammo_event_record(weapon, 29)
        + _clock(BOB_TRACKER, 99950)
        + _hit_event_record(BOB_TRACKER, hp_after=80, frac_after=0.8, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter is None
    assert h.shooter_unknown_reason == NO_KILL_ANCHOR


def test_kill_hit_marks_is_kill_and_headshot_from_match_feedback():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("bob")
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 1)
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=0)
    )
    match_feedback = [MatchUpdate(type="Kill", username="alice", target="bob", headshot=True)]
    hits = read_hits(stream, match_feedback, strict=True, errors=[])
    (h,) = hits
    assert h.is_kill is True
    assert h.headshot is True
    assert h.shooter == "alice"
    assert h.hp_after == 0.0
    assert h.max_hp is None  # no frac data on this terminal event - not recoverable
    assert h.hp_before is None
    assert h.damage is None


def test_dbno_then_revive_hp_zero_without_kill_stays_not_a_kill():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99950)
        + _ammo_event_record(ALICE_WEAPON, 1)
        + _clock(BOB_TRACKER, 99900)
        + _hit_event_record(BOB_TRACKER, hp_after=0)  # DBNO, not a real kill
    )
    hits = read_hits(stream, [], strict=True, errors=[])  # bob never actually dies
    (h,) = hits
    assert h.hp_after == 0.0
    assert h.is_kill is False


def test_bracket_tolerance_exactly_at_boundary_still_attributes():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 1)
        + _clock(BOB_TRACKER, 99800)  # exactly 100ms after the ammo event's ms
        + _hit_event_record(BOB_TRACKER, hp_after=70, frac_after=0.7, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter == "alice"


def test_bracket_tolerance_just_outside_boundary_stays_unattributed():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 1)
        + _clock(BOB_TRACKER, 99799)  # 101ms after the ammo event's ms
        + _hit_event_record(BOB_TRACKER, hp_after=70, frac_after=0.7, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter is None
    assert h.shooter_unknown_reason == NO_GUNFIRE_CORRELATED


def test_ammo_events_within_gap_threshold_form_one_burst():
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _kill_event_record(ALICE_WEAPON)
        + _shooter_name_record("alice")
        + _victim_name_record("someone_else")
        + _clock(BOB_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 2)
        + _clock(BOB_TRACKER, 98000)  # 1900ms later - within the 2500ms continuation gap
        + _ammo_event_record(ALICE_WEAPON, 1)
        + _clock(BOB_TRACKER, 99000)  # outside either single event's own +-100ms window,
                                      # only bracketed because both events merged into one burst
        + _hit_event_record(BOB_TRACKER, hp_after=65, frac_after=0.65, frac_before=1.0)
    )
    hits = read_hits(stream, [], strict=True, errors=[])
    (h,) = hits
    assert h.shooter == "alice"


def test_unresolvable_victim_tracker_lenient_records_error_and_skips():
    unknown_tracker = bytes.fromhex("ffffffff")
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(unknown_tracker, hp_after=50, frac_after=0.5, frac_before=1.0)
        + _clock(BOB_TRACKER, 99950)
        + _hit_event_record(BOB_TRACKER, hp_after=90, frac_after=0.9, frac_before=1.0)
    )
    errors = []
    hits = read_hits(stream, [], strict=False, errors=errors)
    assert len(hits) == 1
    assert hits[0].victim == "bob"
    assert len(errors) == 1
    assert errors[0]["listener"] == "hits"


def test_unresolvable_victim_tracker_raises_strict():
    unknown_tracker = bytes.fromhex("ffffffff")
    stream = (
        _init_region()
        + _clock(BOB_TRACKER, 100000)
        + _hit_event_record(unknown_tracker, hp_after=50, frac_after=0.5, frac_before=1.0)
    )
    with pytest.raises(StreamError):
        read_hits(stream, [], strict=True, errors=[])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -v`
Expected: FAIL/ERROR — `ModuleNotFoundError: No module named 'recparser.hits'`

- [ ] **Step 3: Implement `recparser/hits.py`**

```python
"""Hits/kills decoder: real per-hit HP tracking, millisecond timing, and
kill-anchored shooter attribution. Supersedes the TLV-based hit_number field
this project shipped 2026-07-15 (see GitHub issue #3 for why it was wrong).
Format authority: docs/research/phase-2-findings.md, session 10. Research-
derived, NOT a faithful r6-dissect port (compare events.py, which is). A
different grammar from recparser/combat.py's loadout TLV chain - built on
recparser/proplog.py's packet-level property-update primitives instead."""
import struct
from dataclasses import dataclass

from .errors import StreamError
from .events import MatchUpdate
from .proplog import ClockTable, find_all, full_form_handle

HIT_PROP = bytes.fromhex("252676c9")
KILL_PROP = bytes.fromhex("1cd2b19d")
FRAC_AFTER_PROP = bytes.fromhex("08bf9dfb")
FRAC_BEFORE_PROP = bytes.fromhex("dd7b52c9")
AMMO_PROP = bytes.fromhex("77ca96de")
SHOOTER_NAME_PROP = bytes.fromhex("d9133cba")
VICTIM_NAME_PROP = bytes.fromhex("ac190f70")
UUID_PROP = bytes.fromhex("8a509bd0")
TRACKER_PTR_PROP = bytes.fromhex("4154dcc4")
PLAYER_SIG = bytes.fromhex("2207949bdc")

KILL_MS_TOLERANCE = 100
BURST_GAP_MS = 2500
KILL_NAME_WINDOW = 1200

NO_GUNFIRE_CORRELATED = "no_gunfire_correlated"
NO_KILL_ANCHOR = "no_kill_anchor"


@dataclass
class Hit:
    victim: str
    time: str
    time_in_seconds: float
    hp_before: float | None
    hp_after: float
    max_hp: float | None
    damage: float | None
    headshot: bool
    is_kill: bool
    shooter: str | None
    shooter_unknown_reason: str | None


@dataclass
class _RawHit:
    offset: int
    ms: int | None
    tracker_handle: bytes
    hp_after: int
    frac_after: float | None
    frac_before: float | None


@dataclass
class _AmmoEvent:
    ms: int | None
    mag: int


def _parse_string(stream: bytes, at: int) -> str:
    ln = stream[at]
    return stream[at + 1:at + 1 + ln].decode("utf-8", errors="replace")


def _build_identity_chain(stream: bytes) -> dict[bytes, str]:
    players: list[tuple[int, str]] = []
    for i in find_all(stream, PLAYER_SIG):
        ln = stream[i + 5]
        players.append((i, stream[i + 6:i + 6 + ln].decode("utf-8", errors="replace")))

    uuid_owners: list[tuple[int, bytes]] = []
    for i in find_all(stream, UUID_PROP):
        if stream[i + 4] != 0x24:
            continue
        raw = stream[i + 5:i + 5 + 36]
        try:
            uuid_str = raw.decode("ascii")
        except UnicodeDecodeError:
            continue
        if uuid_str.count("-") != 4:
            continue
        if stream[i - 4:i] != b"\x00\x00\x00\x00":
            continue
        uuid_owners.append((i, stream[i - 8:i - 4]))

    ptrs: list[tuple[bytes, bytes]] = []
    for i in find_all(stream, TRACKER_PTR_PROP):
        if stream[i - 4:i] != b"\x00\x00\x00\x00":
            continue
        ptrs.append((stream[i - 8:i - 4], stream[i + 4:i + 8]))

    tracker_to_username: dict[bytes, str] = {}
    for uoff, owner in uuid_owners:
        preceding = None
        for poff, name in players:
            if poff <= uoff:
                preceding = name
            else:
                break
        if preceding is None:
            continue
        for o, target in ptrs:
            if o == owner:
                tracker_to_username[target] = preceding
    return tracker_to_username


def _extract_kill_anchors(stream: bytes, clock: ClockTable) -> list[dict]:
    anchors = []
    for i in find_all(stream, KILL_PROP, start=clock.region_start):
        if full_form_handle(stream, i) is None:
            continue
        window_end = i + KILL_NAME_WINDOW
        shooter = victim = None
        for j in find_all(stream, b"\x22" + SHOOTER_NAME_PROP, i, window_end):
            shooter = _parse_string(stream, j + 5)
            break
        for j in find_all(stream, b"\x22" + VICTIM_NAME_PROP, i, window_end):
            victim = _parse_string(stream, j + 5)
            break
        ms = clock.ms_at(i)
        if shooter and victim and ms is not None:
            anchors.append({"ms": ms, "shooter": shooter, "victim": victim})
    return anchors


def _extract_hit_events(stream: bytes, clock: ClockTable) -> list[_RawHit]:
    events = []
    for i in find_all(stream, HIT_PROP, start=clock.region_start):
        handle = full_form_handle(stream, i)
        if handle is None or stream[i + 4] != 0x04:
            continue
        hp_after = int.from_bytes(stream[i + 5:i + 9], "little")
        p = i + 9
        frac_after = frac_before = None
        for _ in range(8):
            if p >= len(stream) or stream[p] != 0x22:
                break
            prop = stream[p + 1:p + 5]
            type_byte = stream[p + 5]
            if type_byte != 0x04:
                break
            raw = stream[p + 6:p + 10]
            if prop == FRAC_AFTER_PROP:
                frac_after = struct.unpack("<f", raw)[0]
            elif prop == FRAC_BEFORE_PROP:
                frac_before = struct.unpack("<f", raw)[0]
            p += 10
        events.append(_RawHit(
            offset=i, ms=clock.ms_at(i), tracker_handle=handle, hp_after=hp_after,
            frac_after=frac_after, frac_before=frac_before,
        ))
    return events


def _extract_ammo_bursts(stream: bytes, clock: ClockTable) -> dict[bytes, list[list[_AmmoEvent]]]:
    by_entity: dict[bytes, list[_AmmoEvent]] = {}
    for i in find_all(stream, AMMO_PROP, start=clock.region_start):
        handle = full_form_handle(stream, i)
        if handle is None or stream[i + 4] != 0x04:
            continue
        mag = int.from_bytes(stream[i + 5:i + 9], "little")
        by_entity.setdefault(handle, []).append(_AmmoEvent(ms=clock.ms_at(i), mag=mag))
    return {handle: _group_bursts(events) for handle, events in by_entity.items()}


def _group_bursts(events: list[_AmmoEvent]) -> list[list[_AmmoEvent]]:
    bursts: list[list[_AmmoEvent]] = []
    current: list[_AmmoEvent] = []
    for ev in events:
        if (current and current[-1].ms is not None and ev.ms is not None
                and current[-1].ms - ev.ms > BURST_GAP_MS):
            bursts.append(current)
            current = []
        current.append(ev)
    if current:
        bursts.append(current)
    return bursts


def _burst_brackets(burst: list[_AmmoEvent], ms: int) -> bool:
    ms_values = [e.ms for e in burst if e.ms is not None]
    if not ms_values:
        return False
    return min(ms_values) - KILL_MS_TOLERANCE <= ms <= max(ms_values) + KILL_MS_TOLERANCE


def _build_weapon_shooter_map(
    kill_anchors: list[dict], bursts_by_entity: dict[bytes, list[list[_AmmoEvent]]],
) -> dict[bytes, str]:
    weapon_to_shooter: dict[bytes, str] = {}
    for anchor in kill_anchors:
        for entity, bursts in bursts_by_entity.items():
            if entity in weapon_to_shooter:
                continue
            if any(_burst_brackets(b, anchor["ms"]) for b in bursts):
                weapon_to_shooter[entity] = anchor["shooter"]
    return weapon_to_shooter


def _attribute_shooter(
    ms: int | None, bursts_by_entity: dict[bytes, list[list[_AmmoEvent]]],
    weapon_to_shooter: dict[bytes, str],
) -> tuple[str | None, str | None]:
    if ms is None:
        return None, NO_GUNFIRE_CORRELATED
    bracketing = [
        entity for entity, bursts in bursts_by_entity.items()
        if any(_burst_brackets(b, ms) for b in bursts)
    ]
    if not bracketing:
        return None, NO_GUNFIRE_CORRELATED
    for entity in bracketing:
        if entity in weapon_to_shooter:
            return weapon_to_shooter[entity], None
    return None, NO_KILL_ANCHOR


def _time_str(ms: int | None) -> str:
    if ms is None:
        return ""
    secs = ms // 1000
    return f"{secs // 60}:{secs % 60:02d}"


def read_hits(
    stream: bytes, match_feedback: list[MatchUpdate], strict: bool, errors: list[dict],
) -> list[Hit]:
    clock = ClockTable(stream)
    tracker_to_username = _build_identity_chain(stream)
    kill_anchors = _extract_kill_anchors(stream, clock)
    raw_hits = _extract_hit_events(stream, clock)
    bursts_by_entity = _extract_ammo_bursts(stream, clock)
    weapon_to_shooter = _build_weapon_shooter_map(kill_anchors, bursts_by_entity)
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
        shooter, reason = _attribute_shooter(raw.ms, bursts_by_entity, weapon_to_shooter)
        pair = (shooter, victim)
        is_kill = raw.hp_after == 0 and shooter is not None and pair in kill_pairs
        headshot = headshot_by_pair.get(pair, False) if is_kill else False
        hits.append(Hit(
            victim=victim, time=_time_str(raw.ms),
            time_in_seconds=(raw.ms / 1000) if raw.ms is not None else 0.0,
            hp_before=hp_before, hp_after=float(raw.hp_after), max_hp=max_hp, damage=damage,
            headshot=headshot, is_kill=is_kill, shooter=shooter, shooter_unknown_reason=reason,
        ))
    return hits
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add recparser/hits.py tests/test_hits.py
git commit -m "feat: add hits.py - HP-tracking hit decoder with shooter attribution"
```

---

### Task 3: Wire into `round.py`/`serialize.py`, remove the superseded decoder

**Files:**
- Modify: `recparser/combat.py` (remove `Hit`, `HIT_NUMBER_HASH`,
  `KILL_INDICATOR`, `TLV_MARKERS`, `MAX_TLV_ENTRIES`, `_read_tlv_value`,
  `read_hits`; keep `Loadout`, `CombatState`, `read_loadout_spawn`)
- Modify: `recparser/round.py` (remove the `"hits"` `PATTERNS` entry and
  `derive_kill_flags`; add the direct `read_hits` call)
- Modify: `recparser/serialize.py` (`_hit_to_dict` for the new schema)
- Modify: `tests/test_round.py` (remove obsolete tests, update one)
- Modify: `tests/test_combat.py` (remove the old hits-related tests)

**Interfaces:**
- Consumes: `recparser.hits.{Hit, read_hits}` (Task 2).

- [ ] **Step 1: Rewrite `recparser/combat.py`**

Replace the full file contents with:

```python
"""Research-derived loadout decoder - NOT a faithful r6-dissect port (compare
events.py, which is). Format authority: docs/research/phase-2-findings.md.
Byte-level TLV grammar confirmed against real data in that doc's Session 6.
Hits/kills live in recparser/hits.py - a different grammar entirely (see
that module's docstring)."""
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .errors import StreamError
from .events import RoundState
from .gadget_names import GAMEID_TO_GADGET_NAME
from .stream import ByteReader
from .weapon_names import GAMEID_TO_WEAPON_NAME

if TYPE_CHECKING:
    from .hits import Hit


@dataclass
class Loadout:
    username: str = ""
    operator: int = 0
    primary_weapon: str | None = None
    secondary_weapon: str | None = None
    operator_gadget: str | None = None
    secondary_gadget: str | None = None
    has_reinforcement: bool = False


@dataclass
class CombatState:
    hits: list["Hit"] = field(default_factory=list)
    loadouts: list[Loadout] = field(default_factory=list)


SPAWN_COUNTER_LOADOUT = 494
LOADOUT_BLOCK_OFFSET = 105  # from r.offset to the loadout block's first byte
LOADOUT_SLOT_SIZE = 16
LOADOUT_MAX_SCAN = 600  # generous margin over the ~506-byte typical block
PRIMARY_WEAPON_AUX = 0xC2CFDC64
SECONDARY_WEAPON_AUX = 0x70D8A5B4
MELEE_WEAPON_AUX = 0x651A966E
OPERATOR_GADGET_AUX = 0x1DA32C08
SECONDARY_GADGET_AUX = 0xAFB455D8
REINFORCEMENT_AUX = 0x9B559835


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
        elif aux == OPERATOR_GADGET_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.operator_gadget = GAMEID_TO_GADGET_NAME.get(gid)
        elif aux == SECONDARY_GADGET_AUX:
            gid = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            lo.secondary_gadget = GAMEID_TO_GADGET_NAME.get(gid)
        elif aux == REINFORCEMENT_AUX:
            val = int.from_bytes(r.data[block_start + off:block_start + off + 8], "little")
            if val != 0:
                lo.has_reinforcement = True
        off += 1
    st.combat.loadouts.append(lo)
```

- [ ] **Step 2: Update `recparser/round.py`**

Change the imports at the top from:

```python
from .combat import CombatState, Loadout, read_hits, read_loadout_spawn
```

to:

```python
from .combat import CombatState, Loadout, read_loadout_spawn
from .hits import read_hits
```

Remove the `"hits"` entry from `PATTERNS` — it goes from:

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

to:

```python
PATTERNS = [
    ("player", bytes.fromhex("2207949bdc"), read_player),
    ("atk_op_swap", bytes.fromhex("22a9260be4"), read_atk_op_swap),
    ("spawn", bytes.fromhex("af9899ca"), read_spawn),
    ("time", bytes.fromhex("1f07efc9"), read_time),
    ("match_feedback", bytes.fromhex("5934e58b04"), read_match_feedback),
    ("defuser_timer", bytes.fromhex("22a9c858d9"), read_defuser_timer),
    ("loadout_spawn", bytes.fromhex("617385fe"), read_loadout_spawn),
]
```

Delete the whole `derive_kill_flags` function (currently at `round.py:55-60`):

```python
def derive_kill_flags(st: RoundState) -> None:
    groups: dict[tuple, list] = {}
    for h in st.combat.hits:
        groups.setdefault((h.shooter, h.victim), []).append(h)
    for group in groups.values():
        max(group, key=lambda h: h.hit_number).is_kill = True
```

In `parse_round`, replace:

```python
    derive_round_outcome(st)
    derive_kill_flags(st)
    try:
```

with:

```python
    st.combat.hits = read_hits(stream, st.match_feedback, strict, errors)
    derive_round_outcome(st)
    try:
```

- [ ] **Step 3: Update `recparser/serialize.py`**

Change the import from:

```python
from .combat import Hit, Loadout
```

to:

```python
from .combat import Loadout
from .hits import Hit
```

Replace `_hit_to_dict`:

```python
def _hit_to_dict(h: Hit) -> dict:
    return {
        "shooter": h.shooter, "victim": h.victim, "timeSecs": h.time_in_seconds,
        "hpBefore": h.hp_before, "hpAfter": h.hp_after, "maxHp": h.max_hp,
        "damage": h.damage, "headshot": h.headshot, "isKill": h.is_kill,
        "shooterUnknownReason": h.shooter_unknown_reason,
    }
```

- [ ] **Step 4: Update `tests/test_round.py`**

Remove these three items entirely (the old-`Hit`-based tests and their
inline imports, currently around lines 225-275):

```python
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

Replace `test_round_to_dict_includes_hits` (currently right after the block
above) with:

```python
from recparser.combat import CombatState
from recparser.hits import Hit


def test_round_to_dict_includes_hits():
    st = _state()
    st.combat = CombatState(hits=[
        Hit(victim="bob", time="2:20", time_in_seconds=140.0,
            hp_before=100.0, hp_after=0.0, max_hp=100.0, damage=100.0,
            headshot=True, is_kill=True, shooter="alice", shooter_unknown_reason=None),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["hits"] == [{
        "shooter": "alice", "victim": "bob", "timeSecs": 140.0,
        "hpBefore": 100.0, "hpAfter": 0.0, "maxHp": 100.0, "damage": 100.0,
        "headshot": True, "isKill": True, "shooterUnknownReason": None,
    }]
```

(This replaces the old inline `from recparser.combat import CombatState, Hit`
import at the top of that block — `Hit` now comes from `recparser.hits`.)

- [ ] **Step 5: Update `tests/test_combat.py`**

Remove `Hit`, `read_hits` from the top-level import (it goes from
`from recparser.combat import CombatState, Hit, Loadout, read_hits, read_loadout_spawn`
to `from recparser.combat import CombatState, Loadout, read_loadout_spawn`).

Remove these items entirely (all now covered by `tests/test_hits.py`):
`test_hit_dataclass_fields`, the `KILL_INDICATOR`/`HIT_NUMBER_HASH` module
constants, the `s`/`_tlv_u32`/`_tlv_u8`/`kill_bytes_with_tlv` helper
functions, the `_round_state` helper function, `test_single_hit_kill_decoded`,
`test_two_occurrences_both_kept_no_dedup`, `test_unrelated_tlv_fields_are_skipped`,
`test_unrecognized_type_byte_raises_strict`, `test_non_kill_match_feedback_ignored`.
(`_round_state` has no remaining callers once those five tests are gone —
verify with a search before committing.)

Keep everything else (`test_combat_state_defaults_empty`,
`test_round_state_has_combat_field_defaulting_to_none`, and everything from
`test_combat_state_loadouts_defaults_empty` onward).

- [ ] **Step 6: Run the full test suite**

Run: `venv\Scripts\python -m pytest tests/ -v`
Expected: All PASS (the real-file-dependent tests will `SKIP` if the sample
isn't present on this machine — that's fine, it is present per `CLAUDE.md`).

- [ ] **Step 7: Commit**

```bash
git add recparser/combat.py recparser/round.py recparser/serialize.py \
        tests/test_round.py tests/test_combat.py
git commit -m "feat: wire hits.py into parse_round, remove superseded hit_number decoder

Closes GitHub issue #3 (hit_number counted kill-feed rebroadcasts, not
real bullets) by superseding it entirely rather than patching it."
```

---

### Task 4: Integration tests against the 3 real footage-verified matches

**Files:**
- Create: append to `tests/test_hits.py`

**Interfaces:**
- Consumes: `recparser.round.parse_round` (existing).

- [ ] **Step 1: Run the decoder against each real match and capture output**

These three matches exist locally per this session's research
(`docs/research/phase-2-findings.md`, session 10):

```bash
venv\Scripts\python -c "
from recparser.round import parse_round
for label, path in [
    ('Calypso R01', r'C:\Users\mnm04\Desktop\Saved GT Matches\Match-2026-07-12_18-55-16-21844\Match-2026-07-12_18-55-16-21844-R01.rec'),
    ('Tower R01', r'C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy''s Rainbow Six Siege\MatchReplay\Match-2026-07-14_20-30-47-33860\Match-2026-07-14_20-30-47-33860-R01.rec'),
    ('Border R01', r'C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec'),
]:
    d = parse_round(path, strict=False)
    print(f'=== {label} ===')
    for h in d['hits']:
        print(h)
    print('errors:', d['_errors'])
    print()
"
```

This is real output from the actual decoder, not a guess — it's the input
to the next step.

- [ ] **Step 2: Reconcile the output against footage with the user**

Per the design spec's testing section, this is the actual ground-truth step
for this plan. Share the printed output from Step 1 with the user
(milanmalhotra) and ask them to re-watch the relevant clips for each match
(session 10's write-up in `docs/research/phase-2-findings.md` names the
specific players/moments already footage-checked once — Calypso R01's
alvaggs./ItzzSpencee/GodIyWrx/Patistrixs sequence, Tower R01's Xquiset and
xELiTE NINJAx19 sequences, Border R01's 9 already-verified kills) and confirm
or correct each field the test will assert on: victim, shooter (or the
expected `shooter_unknown_reason`), `hpAfter`, `damage` where recoverable,
`isKill`, `headshot`. Do not proceed to Step 3 until the user has confirmed
the specific numbers — do not silently trust the research doc's prose
transcription over the user's own re-check, per this project's standing
practice (sessions 2 and 5 of the findings doc).

- [ ] **Step 3: Write the integration tests using the confirmed values**

Append to `tests/test_hits.py` (fill in the assertion bodies with the values
confirmed in Step 2 — the shape below is fixed, the literal numbers are not):

```python
import os
from pathlib import Path

from recparser.round import parse_round

BORDER = Path(os.environ.get(
    "REC_SAMPLE_BORDER",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"
    r"\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec",
))
CALYPSO = Path(os.environ.get(
    "REC_SAMPLE_CALYPSO",
    r"C:\Users\mnm04\Desktop\Saved GT Matches"
    r"\Match-2026-07-12_18-55-16-21844\Match-2026-07-12_18-55-16-21844-R01.rec",
))
TOWER = Path(os.environ.get(
    "REC_SAMPLE_TOWER",
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-14_20-30-47-33860\Match-2026-07-14_20-30-47-33860-R01.rec",
))


def _hits_by_victim_and_ms(d):
    return {(h["victim"], round(h["timeSecs"], 1)): h for h in d["hits"]}


@pytest.mark.skipif(not CALYPSO.exists(), reason="Calypso real sample not present")
def test_calypso_r01_hits_match_footage():
    d = parse_round(CALYPSO, strict=False)
    assert d["_errors"] == []
    by_key = _hits_by_victim_and_ms(d)
    # <fill in from Step 2's user-confirmed values, e.g.:>
    # h = by_key[("alvaggs.", 77.967)]
    # assert h["shooter"] == "ItzzSpencee"
    # assert h["damage"] == 24.0
    # assert h["isKill"] is False


@pytest.mark.skipif(not TOWER.exists(), reason="Tower real sample not present")
def test_tower_r01_hits_match_footage():
    d = parse_round(TOWER, strict=False)
    by_key = _hits_by_victim_and_ms(d)
    # <fill in from Step 2's user-confirmed values, including the two known
    # gaps: Xquiset's ungunfired ~97.08s hit (shooterUnknownReason ==
    # "no_gunfire_correlated") and the ELiTENINJA00989 kill with no
    # correlated ammo decrement (shooterUnknownReason == "no_kill_anchor")>


@pytest.mark.skipif(not BORDER.exists(), reason="Border real sample not present")
def test_border_r01_all_nine_kills_reproduce():
    d = parse_round(BORDER, strict=False)
    assert d["_errors"] == []
    kills = [h for h in d["hits"] if h["isKill"]]
    assert len(kills) == 9
```

- [ ] **Step 4: Run the integration tests**

Run: `venv\Scripts\python -m pytest tests/test_hits.py -v`
Expected: All PASS, including the three new real-file tests (or SKIP if a
given match folder isn't present on the machine running the tests).

- [ ] **Step 5: Commit**

```bash
git add tests/test_hits.py
git commit -m "test: add footage-verified integration tests for hits decoder"
```

---

### Task 5: Docs — changelog, roadmap, findings doc, GitHub issues

**Files:**
- Modify: `CHANGELOG.md`
- Modify: `CLAUDE.md` (roadmap status column)
- Modify: `docs/research/phase-2-findings.md`

- [ ] **Step 1: Update `CHANGELOG.md`**

Add a new entry under `## Unreleased`, above the existing "Weapons/loadouts
milestone closed" entry:

```markdown
### Shots/hits milestone closed: HP-tracking decoder with shooter attribution (2026-07-17)

- `recparser` now emits real per-hit data via a newly-discovered
  packet-framed property-update stream: victim, damage, millisecond timing,
  headshot (kill-only — non-kill hits can't be headshots in Siege), and
  kill-anchored shooter attribution, replacing the buggy `hit_number` field
  (GitHub issue #3 — it counted kill-feed re-broadcasts, not real bullets).
- Shooter attribution is kill-anchored: a shooter with zero kills that match
  can't be attributed yet (`shooterUnknownReason: "no_kill_anchor"`); a hit
  with no correlated gunfire nearby also surfaces honestly
  (`"no_gunfire_correlated"`) rather than guessed. Raising this ceiling is
  GitHub issue #4, a documented fast-follow, not part of this milestone.
- New `recparser/proplog.py` (reusable packet-property-stream primitive) and
  `recparser/hits.py` (the decoder itself) — a different grammar from
  `combat.py`'s existing loadout TLV chain.
- Verified via footage (not r6data-scored — r6data structurally can't
  validate this field, see project memory `r6data-hits-incomplete`):
  synthetic unit tests plus integration tests against 3 real matches /
  footage-verified rounds from the 2026-07-16 research session.
- Closes the shots-productionization milestone opened by the 2026-07-14
  phase-2-hits-shots-weapons design spec (GitHub issue #5).
```

- [ ] **Step 2: Update `CLAUDE.md`'s roadmap table**

Change:

```markdown
| 2 | Crack shot/hit records (RE vs r6data's stored `hits`) | weapons/loadouts done (incl. gadgets, 2026-07-16); shots productionization open |
```

to:

```markdown
| 2 | Crack shot/hit records (RE vs r6data's stored `hits`) | weapons/loadouts done (incl. gadgets, 2026-07-16); hits decoder done (footage-validated, 2026-07-17); shots (bullet-fired events) still open |
```

- [ ] **Step 3: Add a productionization pointer to `docs/research/phase-2-findings.md`**

Append a short note right after the session-10 section (after the "Next
session should:" paragraph at the end of that section):

```markdown
**Update 2026-07-17: productionized.** Session 10's findings above shipped
to `recparser` via the normal brainstorm → spec → plan → subagent-driven TDD
cycle on branch `phase-2-shots` — see
`docs/specs/2026-07-17-phase-2-shots-hits-decoder-design.md` and
`docs/superpowers/plans/2026-07-17-phase-2-shots-hits-decoder.md`. Closes
GitHub issues #3 and #5. Issue #4 (the weapon→player direct bridge) remains
open as a documented fast-follow.
```

- [ ] **Step 4: Commit**

```bash
git add CHANGELOG.md CLAUDE.md docs/research/phase-2-findings.md
git commit -m "docs: close shots/hits milestone in changelog, roadmap, and findings doc"
```

- [ ] **Step 5: Close GitHub issues #3 and #5**

Ask the user for confirmation, then (if approved):

```bash
gh issue close 3 --repo milanmalhotra/r6-rec-parser --comment "Superseded by the new HP-tracking decoder (docs/specs/2026-07-17-phase-2-shots-hits-decoder-design.md) - hit_number is no longer emitted."
gh issue close 5 --repo milanmalhotra/r6-rec-parser --comment "Shipped: victim, damage, ms timing, headshot, and kill-anchored shooter attribution now productionized in recparser/hits.py. Issue #4 remains open as a documented fast-follow."
```

---

## Out of Scope

- GitHub issue #4 (weapon→player direct bridge) — separate research thread,
  explicitly deferred by the user's earlier decision this session.
- Shots (bullet-fired events distinct from hits) — separate, still-open
  research thread from session 7.
- `e788f6a5` DBNO/life-state field — descoped per the design spec.
