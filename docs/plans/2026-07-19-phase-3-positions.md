# Phase 3 Positions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Productionize the phase-3 research into `recparser/movement.py` + `recparser/positions.py`: per-player world-position traces, sparse yaw, and death positions in the round JSON, closed with a scored eval.

**Architecture:** `movement.py` is the format layer (record walker, tick groups, handle classification — no player semantics). `positions.py` is the semantics layer (interpolated time bridge, binding attribution, trace extraction, deaths) behind `read_positions()`, wired into `parse_round` exactly like `read_hits`/`read_shots`. Spec: `docs/specs/2026-07-19-phase-3-positions-design.md`. Format authority: `docs/research/phase-3-findings.md` (sessions 1–5).

**Tech Stack:** Pure Python 3.14 stdlib (`struct`, `bisect`, `dataclasses`, `math`). pytest (dev-only).

> **EXECUTION NOTES (2026-07-20, plan completed as amended — do not re-run verbatim):**
> The shipped code deviates from this document's inline code in ways the execution
> reviews verified as correct; the committed code and tests are the source of truth.
> - Task 4: `build_bridge` reads each frame's clock at payload END
>   (`ms_at(payload_start + payload_len)`), and `TimeBridge` dedupe keeps the FIRST
>   pair in input order — this doc's inline versions fail this doc's own tests.
> - Task 9 was split: 9a added a phantom-pawn filter (zero-keyframe handles dropped
>   before attribution) and a death-time attribution fallback (label `"death-time"`)
>   after real-sample runs surfaced anonymized duplicate roster ids; 9b landed the
>   wiring plus reconciled pre-existing tests (versions → 0.2.0, `_POSITIONS_STUB`,
>   two keystone-error expectations). See findings session 6.
> - Task 10: three assertions below mis-transcribe the findings; the committed
>   `tests/test_positions_integration.py` pins the findings-consistent values
>   (S1 `== 289` keyframes; S4 per-round attribution multisets
>   `{binding, death-time}` / `{binding, elimination}`; death check scoped to
>   kills with `timeInSeconds > 0`).

## Global Constraints

- Run everything via `venv\Scripts\python` (bare `python` is a broken 3.8). pytest: `venv\Scripts\python -m pytest`.
- Zero runtime dependencies. pytest is dev-only.
- NEVER commit `.rec` files or decompressed streams. Unit-test fixtures are synthetic bytes built in test code; integration tests `skipif` when real samples are absent.
- Parsers must not guess silently: strict mode raises `StreamError` with a byte offset; lenient mode records per-record errors in `_errors`. Unknown record/tag types are ignored (census territory), never errors.
- The time bridge MUST interpolate through the (seq, ms) table — never a linear fit (linear drifted 33 s on variable-fps ranked; findings session 5).
- Work on branch `phase-3-positions`. Commit after each task (standing exception for subagent-driven plan execution).
- This is novel research productization — there is no r6-dissect equivalent to mirror; the findings doc is the format authority. Comment format facts with their findings-session reference.

---

### Task 1: `iter_packet_frames` in proplog.py

**Files:**
- Modify: `recparser/proplog.py` (append after `ClockTable`)
- Test: `tests/test_proplog_frames.py` (new file)

**Interfaces:**
- Consumes: nothing new.
- Produces: `PacketFrame` dataclass (fields `offset: int`, `seq: int`, `payload_start: int`, `payload_len: int`) and `iter_packet_frames(stream: bytes, start: int, end: int)` generator yielding `PacketFrame`. Task 4 consumes both from `recparser.proplog`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_proplog_frames.py`:

```python
"""Live-region packet framing: [seq u32][len u32][00 00 00 00 04]
[innerlen u32 == len - 0x11][payload]. Findings: phase-2 session 10 framing,
promoted to product code for the phase-3 time bridge."""
import pytest

from recparser.proplog import PacketFrame, iter_packet_frames


def _frame(seq: int, payload: bytes) -> bytes:
    inner = len(payload)
    return (seq.to_bytes(4, "little") + (inner + 0x11).to_bytes(4, "little")
            + b"\x00\x00\x00\x00\x04" + inner.to_bytes(4, "little") + payload)


def test_yields_frames_with_correct_fields():
    stream = _frame(152, b"AAAA") + _frame(153, b"BBBBBB")
    frames = list(iter_packet_frames(stream, 0, len(stream)))
    assert [f.seq for f in frames] == [152, 153]
    assert frames[0].offset == 0
    assert frames[0].payload_start == 17
    assert frames[0].payload_len == 4
    assert frames[1].offset == 17 + 4
    assert frames[1].payload_len == 6


def test_skips_junk_between_frames():
    stream = b"\x99" * 23 + _frame(500, b"XY")
    frames = list(iter_packet_frames(stream, 0, len(stream)))
    assert len(frames) == 1
    assert frames[0].seq == 500
    assert frames[0].offset == 23


def test_rejects_bad_innerlen_relationship():
    good = _frame(1, b"ZZ")
    # corrupt the innerlen so length - innerlen != 0x11
    bad = bytearray(good)
    bad[13] = 99
    frames = list(iter_packet_frames(bytes(bad), 0, len(bad)))
    assert frames == []


def test_rejects_frame_whose_payload_runs_past_end():
    stream = _frame(7, b"PPPP")
    # truncate the last payload byte; the frame must not be yielded
    frames = list(iter_packet_frames(stream[:-1], 0, len(stream) - 1))
    assert frames == []


def test_start_clamped_to_zero():
    stream = _frame(9, b"QQ")
    frames = list(iter_packet_frames(stream, -17, len(stream)))
    assert [f.seq for f in frames] == [9]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_proplog_frames.py -v`
Expected: FAIL — `ImportError: cannot import name 'PacketFrame'`

- [ ] **Step 3: Implement**

Append to `recparser/proplog.py` (after the `ClockTable` class, before `KILL_PROP`):

```python
@dataclass
class PacketFrame:
    """One live-region framed packet. Framing (phase-2 findings, session 10):
    [seq u32 LE][len u32 LE][00 00 00 00 04][innerlen u32 == len - 0x11][payload].
    The seq counter shares sequence space with the movement section's tick
    frame counters (phase-3 findings, session 3) - that shared space is what
    makes the positions time bridge possible."""
    offset: int
    seq: int
    payload_start: int
    payload_len: int


def iter_packet_frames(stream: bytes, start: int, end: int):
    """Yield each framed packet in [start, end). Validation: the 5 marker
    bytes, the innerlen relationship, and (unlike the research instrument,
    where bytes-slicing silently clipped) that the payload lies fully within
    the stream - a truncated final frame is skipped, not fabricated."""
    i = max(start, 0)
    while i < end - 17:
        if stream[i + 8:i + 13] == b"\x00\x00\x00\x00\x04":
            length = int.from_bytes(stream[i + 4:i + 8], "little")
            innerlen = int.from_bytes(stream[i + 13:i + 17], "little")
            if length - innerlen == 0x11 and 0 < innerlen < 100000 \
                    and i + 17 + innerlen <= end:
                yield PacketFrame(
                    offset=i,
                    seq=int.from_bytes(stream[i:i + 4], "little"),
                    payload_start=i + 17,
                    payload_len=innerlen,
                )
                i += 17 + innerlen
                continue
        i += 1
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_proplog_frames.py tests/test_proplog.py -v`
Expected: all PASS (including the pre-existing proplog suite — no regressions)

- [ ] **Step 5: Commit**

```bash
git add recparser/proplog.py tests/test_proplog_frames.py
git commit -m "feat: packet-frame iterator in proplog (time-bridge foundation)"
```

---

### Task 2: `movement.py` — record walker + tick groups

**Files:**
- Create: `recparser/movement.py`
- Test: `tests/test_movement.py` (new file)

**Interfaces:**
- Consumes: `recparser.errors.StreamError`.
- Produces (consumed by Tasks 3, 6, 7): `MovementRecord` (fields `handle: bytes`, `offset: int`, `length: int`, `payload_start: int`), `TickGroup` (fields `frame: int`, `records: list[MovementRecord]`), `walk_movement(stream, start, end, strict, errors) -> list[TickGroup]`, and module constant `FC_UPDATE = bytes.fromhex("607385fe")`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_movement.py`:

```python
"""Movement-section format layer. Synthetic fixtures follow the record chain
decoded in phase-3 findings sessions 3-5:
[handle:4, handle[3]==0xF0][00 00 00 00][len u32][payload], groups of records
closed by a 14-byte tick tail whose first u32 is a +5/tick frame counter."""
import pytest

from recparser.errors import StreamError
from recparser.movement import (
    FC_UPDATE, MovementRecord, TickGroup, walk_movement,
)

PAWN = b"\x12\x70\x00\xf0"
OTHER = b"\x99\x7f\x00\xf0"


def _rec(handle: bytes, payload: bytes) -> bytes:
    return handle + b"\x00\x00\x00\x00" + len(payload).to_bytes(4, "little") + payload


def _tail(counter: int) -> bytes:
    # 14-byte tick tail: [frame counter u32][10 unmapped bytes] (findings s3/s4)
    return counter.to_bytes(4, "little") + b"\x00" * 10


PAYLOAD = FC_UPDATE + b"\xb0\x01" + b"\x00" * 12


def test_walks_records_into_counter_delimited_groups():
    stream = (_rec(PAWN, PAYLOAD) + _rec(OTHER, PAYLOAD) + _tail(100)
              + _rec(PAWN, PAYLOAD) + _tail(105))
    errors: list[dict] = []
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=errors)
    assert [g.frame for g in groups] == [100, 105]
    assert [r.handle for r in groups[0].records] == [PAWN, OTHER]
    assert [r.handle for r in groups[1].records] == [PAWN]
    assert groups[0].records[0].offset == 0
    assert groups[0].records[0].length == len(PAYLOAD)
    assert groups[0].records[0].payload_start == 12
    assert errors == []


def test_counter_deltas_zero_and_hiccups_accepted():
    stream = (_rec(PAWN, PAYLOAD) + _tail(100)
              + _rec(PAWN, PAYLOAD) + _tail(100)      # delta 0 (same-tick dup)
              + _rec(PAWN, PAYLOAD) + _tail(116))     # hiccup delta 16
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    assert [g.frame for g in groups] == [100, 100, 116]


def test_slack_without_pending_records_is_not_a_tick_tail():
    # A 15-byte junk blob at stream start whose first u32 is small must NOT
    # be taken as a counter (it would poison the monotonic gate and reject
    # every real counter after it). Rule: a tail only closes a non-empty group.
    junk = (1111).to_bytes(4, "little") + b"\x00" * 11
    stream = junk + _rec(PAWN, PAYLOAD) + _tail(100) + _rec(PAWN, PAYLOAD) + _tail(105)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    assert [g.frame for g in groups] == [100, 105]


def test_non_monotonic_counter_candidate_rejected():
    # second "tail" counter goes backwards -> junk slack, group stays open
    # until the next valid tail
    stream = (_rec(PAWN, PAYLOAD) + _tail(100)
              + _rec(PAWN, PAYLOAD) + _tail(50)       # backwards: not a tail
              + _rec(PAWN, PAYLOAD) + _tail(110))
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    assert [g.frame for g in groups] == [100, 110]
    # the two records after frame 100 both land in the 110 group
    assert len(groups[1].records) == 2


def test_bad_length_header_treated_as_slack():
    corrupt = PAWN + b"\x00\x00\x00\x00" + (200_000).to_bytes(4, "little")
    stream = _rec(PAWN, PAYLOAD) + _tail(100) + corrupt + _rec(PAWN, PAYLOAD) + _tail(105)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    assert [g.frame for g in groups] == [100, 105]


def test_low_coverage_raises_strict_records_lenient():
    stream = b"\x00" * 4000 + _rec(PAWN, PAYLOAD) + _tail(100)
    with pytest.raises(StreamError):
        walk_movement(stream, 0, len(stream), strict=True, errors=[])
    errors: list[dict] = []
    groups = walk_movement(stream, 0, len(stream), strict=False, errors=errors)
    assert [g.frame for g in groups] == [100]
    assert len(errors) == 1
    assert "coverage" in errors[0]["error"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_movement.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'recparser.movement'`

- [ ] **Step 3: Implement**

Create `recparser/movement.py`:

```python
"""Movement-section format layer: the walkable record chain that makes up
~89% of the event stream. Format authority: docs/research/phase-3-findings.md
sessions 3-5 (novel research - no r6-dissect equivalent exists).

Record: [entity handle:4, handle[3] == 0xF0][00 00 00 00][len u32][payload].
Handles are DYNAMIC per round (session 4) - only the 0xF0 byte is structural.
Records tile into tick groups closed by a 14-byte tail whose first u32 is a
frame counter advancing +5 per ~35 ms tick (~144 Hz simulation, session 3);
one tail per GROUP, not per record (session 4). Between records the format
carries small unmapped tails/stubs - skipped as slack, never errors."""
from collections import Counter
from dataclasses import dataclass, field

from .errors import StreamError

FC_UPDATE = bytes.fromhex("607385fe")

MIN_RECORD_LEN = 4
MAX_RECORD_LEN = 100_000
TAIL_MIN = 12
TAIL_MAX = 50            # tick-tail slack size band (sessions 4-5 instruments)
MAX_FRAME_COUNTER = 200_000
MAX_COUNTER_JUMP = 20_000
MIN_COVERAGE = 0.5       # sanity gate: below this the "section" isn't the format we know


@dataclass
class MovementRecord:
    handle: bytes
    offset: int
    length: int
    payload_start: int


@dataclass
class TickGroup:
    frame: int
    records: list[MovementRecord] = field(default_factory=list)


def _header_len(stream: bytes, o: int, end: int) -> int | None:
    """Payload length if a plausible record header starts at `o`, else None."""
    if o + 12 > end:
        return None
    if stream[o + 3] != 0xF0:
        return None
    if stream[o + 4:o + 8] != b"\x00\x00\x00\x00":
        return None
    ln = int.from_bytes(stream[o + 8:o + 12], "little")
    if not (MIN_RECORD_LEN <= ln < MAX_RECORD_LEN) or o + 12 + ln > end:
        return None
    return ln


def _next_header(stream: bytes, start: int, end: int) -> int:
    """First offset >= start with a plausible header, or `end`. Scans via
    find() on the 0xF0 handle byte (at header offset + 3): a per-byte Python
    loop over the multi-KB slack stretches of a 47 MB ranked stream is
    prohibitively slow."""
    i = start
    while True:
        k = stream.find(b"\xf0", i + 3, end)
        if k == -1:
            return end
        if _header_len(stream, k - 3, end) is not None:
            return k - 3
        i = k - 2


def walk_movement(stream: bytes, start: int, end: int,
                  strict: bool, errors: list[dict]) -> list[TickGroup]:
    groups: list[TickGroup] = []
    pending: list[MovementRecord] = []
    record_bytes = 0
    last_ctr: int | None = None
    o = start
    while o < end:
        ln = _header_len(stream, o, end)
        if ln is not None:
            pending.append(MovementRecord(
                handle=stream[o:o + 4], offset=o, length=ln, payload_start=o + 12))
            record_bytes += 12 + ln
            o += 12 + ln
            continue
        n = _next_header(stream, o, end)
        size = n - o
        # A slack blob is a tick tail only if it is tail-sized, its counter is
        # plausible and monotonic, AND records are pending - a tail closes a
        # group, so junk slack before any record (e.g. the binding region at
        # stream start) can never poison the monotonic gate.
        if pending and TAIL_MIN <= size <= TAIL_MAX:
            c = int.from_bytes(stream[o:o + 4], "little")
            if c < MAX_FRAME_COUNTER and (
                    last_ctr is None or 0 <= c - last_ctr <= MAX_COUNTER_JUMP):
                groups.append(TickGroup(frame=c, records=pending))
                pending = []
                last_ctr = c
        o = n
    # Trailing pending records have no tail counter -> no timestamp; dropped.
    if end > start:
        coverage = record_bytes / (end - start)
        if coverage < MIN_COVERAGE:
            err = StreamError(
                f"movement section record coverage {coverage:.0%} below "
                f"{MIN_COVERAGE:.0%} - not the known record-chain format",
                offset=start)
            if strict:
                raise err
            errors.append({"listener": "positions", "offset": start,
                           "error": str(err)})
    return groups
```

(`Counter` is imported now because Task 3 adds `classify_handles` to this module; if the linter complains before Task 3 lands, drop it here and re-add it then.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_movement.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add recparser/movement.py tests/test_movement.py
git commit -m "feat: movement-section record walker with tick-group framing"
```

---

### Task 3: `movement.py` — handle classification

**Files:**
- Modify: `recparser/movement.py` (append)
- Test: `tests/test_movement.py` (append)

**Interfaces:**
- Consumes: `TickGroup`/`MovementRecord` from Task 2.
- Produces (consumed by Task 7): `HandleCensus` (fields `pawns: list[bytes]` sorted by record count desc, `containers: list[bytes]`, `counts: dict[bytes, int]`) and `classify_handles(stream, groups) -> HandleCensus`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_movement.py`:

```python
from recparser.movement import HandleCensus, classify_handles

CONTAINER = b"\xf9\x7f\x00\xf0"
POS_PAYLOAD = FC_UPDATE + b"\xb0\x01" + b"\x00" * 12
TICK_PAYLOAD = FC_UPDATE + b"\x30\x01" + b"\x00" * 4


def _bulk_groups(n: int) -> tuple[bytes, int]:
    """n ticks of [container record][pawn record][tail]. Returns (stream, n)."""
    parts = []
    for i in range(n):
        parts.append(_rec(CONTAINER, TICK_PAYLOAD))
        parts.append(_rec(PAWN, POS_PAYLOAD))
        parts.append(_tail(100 + 5 * i))
    return b"".join(parts), n


def test_classifies_pawn_and_container():
    stream, _ = _bulk_groups(600)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    census = classify_handles(stream, groups)
    assert census.pawns == [PAWN]
    assert census.containers == [CONTAINER]
    assert census.counts[PAWN] == 600


def test_low_count_handles_ignored():
    stream, _ = _bulk_groups(600)
    rare = _rec(b"\xaa\xbb\x00\xf0", POS_PAYLOAD) + _tail(100 + 5 * 600)
    stream += rare
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    census = classify_handles(stream, groups)
    assert b"\xaa\xbb\x00\xf0" not in census.pawns
    assert b"\xaa\xbb\x00\xf0" not in census.containers


def test_pawns_sorted_by_count_desc():
    parts = []
    p2 = b"\x34\x56\x06\xf0"
    ctr = 100
    for i in range(600):
        parts.append(_rec(PAWN, POS_PAYLOAD))
        if i < 550:
            parts.append(_rec(p2, POS_PAYLOAD))
        parts.append(_tail(ctr))
        ctr += 5
    stream = b"".join(parts)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    census = classify_handles(stream, groups)
    assert census.pawns == [PAWN, p2]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_movement.py -v`
Expected: new tests FAIL — `ImportError: cannot import name 'HandleCensus'`

- [ ] **Step 3: Implement**

Append to `recparser/movement.py`:

```python
MIN_CLASSIFY_RECORDS = 500   # below this a handle is a prop/gadget, not a pawn
MIN_FAMILY_HITS = 50         # FC-UPDATE tag-family evidence threshold (session 5)


@dataclass
class HandleCensus:
    """pawns: player movement handles (b0xx position-tag family), sorted by
    record count descending. containers: the per-pawn 30xx tick containers.
    Classification is generic by tag family - validated unchanged from solo
    through 10-player ranked scale (findings, session 5)."""
    pawns: list[bytes]
    containers: list[bytes]
    counts: dict[bytes, int]


def classify_handles(stream: bytes, groups: list[TickGroup]) -> HandleCensus:
    counts: Counter = Counter()
    fam_b: Counter = Counter()
    fam_3: Counter = Counter()
    for g in groups:
        for rec in g.records:
            counts[rec.handle] += 1
            if rec.length >= 6 and \
                    stream[rec.payload_start:rec.payload_start + 4] == FC_UPDATE:
                hi = stream[rec.payload_start + 4] >> 4
                if hi == 0xB:
                    fam_b[rec.handle] += 1
                elif hi == 0x3:
                    fam_3[rec.handle] += 1
    pawns = [h for h, c in counts.items()
             if c >= MIN_CLASSIFY_RECORDS and fam_b[h] > MIN_FAMILY_HITS]
    containers = [h for h, c in counts.items()
                  if c >= MIN_CLASSIFY_RECORDS and h not in pawns
                  and fam_3[h] > MIN_FAMILY_HITS]
    pawns.sort(key=lambda h: -counts[h])
    containers.sort(key=lambda h: -counts[h])
    return HandleCensus(pawns=pawns, containers=containers, counts=dict(counts))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_movement.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add recparser/movement.py tests/test_movement.py
git commit -m "feat: pawn/container handle classification by tag family"
```

---

### Task 4: `positions.py` — TimeBridge

**Files:**
- Create: `recparser/positions.py`
- Test: `tests/test_positions.py` (new file)

**Interfaces:**
- Consumes: `ClockTable`, `iter_packet_frames` from `recparser.proplog` (Task 1).
- Produces (consumed by Tasks 6–7): `TimeBridge` class with `__init__(pairs: list[tuple[int, int]])` and `ms_at_frame(counter: int) -> float`; `build_bridge(stream: bytes, clock: ClockTable) -> TimeBridge`; constant `CLOCK_RESET_FLOOR_MS = 1000`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_positions.py`:

```python
"""Semantics layer: time bridge, attribution, traces, deaths.
Synthetic fixtures only - real recordings live in the skipif integration
suite (tests/test_positions_integration.py)."""
import struct

import pytest

from recparser.errors import StreamError
from recparser.positions import CLOCK_RESET_FLOOR_MS, TimeBridge, build_bridge
from recparser.proplog import ClockTable

CLOCK_PROP = bytes.fromhex("1837466c")
HANDLE = b"\x11\x22\x33\x44"


def _frame(seq: int, payload: bytes) -> bytes:
    inner = len(payload)
    return (seq.to_bytes(4, "little") + (inner + 0x11).to_bytes(4, "little")
            + b"\x00\x00\x00\x00\x04" + inner.to_bytes(4, "little") + payload)


def _clock_record(ms: int) -> bytes:
    return (b"\x23" + HANDLE + b"\x00\x00\x00\x00" + CLOCK_PROP
            + b"\x04" + ms.to_bytes(4, "little"))


def test_bridge_interpolates_piecewise():
    b = TimeBridge([(100, 5000), (200, 4000), (400, 3900)])
    assert b.ms_at_frame(150) == pytest.approx(4500.0)
    assert b.ms_at_frame(300) == pytest.approx(3950.0)
    assert b.ms_at_frame(200) == pytest.approx(4000.0)


def test_bridge_clamps_at_ends():
    b = TimeBridge([(100, 5000), (200, 4000)])
    assert b.ms_at_frame(50) == pytest.approx(5000.0)
    assert b.ms_at_frame(999) == pytest.approx(4000.0)


def test_bridge_requires_two_pairs():
    with pytest.raises(StreamError):
        TimeBridge([(100, 5000)])


def test_bridge_dedupes_equal_seqs():
    b = TimeBridge([(100, 5000), (100, 4990), (200, 4000)])
    assert b.ms_at_frame(150) == pytest.approx(4500.0)


def test_build_bridge_filters_clock_reset_pairs():
    # frame 0 holds the max-ms clock (defines region_start); the ms<=1000
    # frame is the post-round-kill reset (findings, session 4) and must be
    # excluded or the mapping silently skews.
    stream = (_frame(99, _clock_record(180010))
              + _frame(110, _clock_record(179000))
              + _frame(120, _clock_record(178000))
              + _frame(130, _clock_record(500)))
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    assert bridge.ms_at_frame(115) == pytest.approx(178500.0)
    # the reset pair (130, 500) must not be in the table: clamp at 178000
    assert bridge.ms_at_frame(130) == pytest.approx(178000.0)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'recparser.positions'`

- [ ] **Step 3: Implement**

Create `recparser/positions.py`:

```python
"""Player world-position semantics: interpolated time bridge, pawn->player
attribution, position/yaw traces, death positions. Format authority:
docs/research/phase-3-findings.md sessions 1-5. Novel - no r6-dissect
equivalent; r6data's positions are the known-wrong (4-12 m) baseline this
module replaces."""
import math
import struct
from bisect import bisect_right
from dataclasses import dataclass

from .errors import StreamError
from .movement import FC_UPDATE, classify_handles, walk_movement
from .proplog import ClockTable, iter_packet_frames

CLOCK_RESET_FLOOR_MS = 1000   # clock resets to ~0 after the round-deciding kill (s4)


class TimeBridge:
    """Frame-counter -> countdown-ms via piecewise-linear interpolation
    through the property-region (seq, ms) table. NEVER a linear fit: ranked
    frame rate varies through a round and a fit drifted 33 s by round end
    (findings, session 5). Clamped (not extrapolated) beyond the table."""

    def __init__(self, pairs: list[tuple[int, int]]):
        by_seq: dict[int, int] = {}
        for s, m in sorted(pairs):
            by_seq.setdefault(s, m)
        if len(by_seq) < 2:
            raise StreamError("no usable (seq, ms) table for the time bridge")
        self._seqs = sorted(by_seq)
        self._ms = [by_seq[s] for s in self._seqs]

    def ms_at_frame(self, counter: int) -> float:
        i = bisect_right(self._seqs, counter)
        if i <= 0:
            return float(self._ms[0])
        if i >= len(self._seqs):
            return float(self._ms[-1])
        s0, s1 = self._seqs[i - 1], self._seqs[i]
        m0, m1 = self._ms[i - 1], self._ms[i]
        return m0 + (m1 - m0) * (counter - s0) / (s1 - s0)


def build_bridge(stream: bytes, clock: ClockTable) -> TimeBridge:
    """(seq, ms) pairs from every framed packet whose payload carries a live
    round clock. Scan starts 17 bytes before region_start (the first clock
    record sits inside its packet's payload); pairs at or below the reset
    floor are dropped - they are the post-round-kill clock reset and would
    silently skew the mapping (findings, session 4)."""
    pairs: list[tuple[int, int]] = []
    for fr in iter_packet_frames(stream, clock.region_start - 17, len(stream)):
        ms = clock.ms_at(fr.payload_start)
        if ms is not None and ms > CLOCK_RESET_FLOOR_MS:
            pairs.append((fr.seq, ms))
    return TimeBridge(pairs)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "feat: interpolated frame-counter time bridge"
```

---

### Task 5: `positions.py` — binding attribution

**Files:**
- Modify: `recparser/positions.py` (append)
- Test: `tests/test_positions.py` (append)

**Interfaces:**
- Consumes: `Header`/`HeaderPlayer` from `recparser.header` (existing; `HeaderPlayer.id` is a u64 int, 0 when absent).
- Produces (consumed by Task 7): `attribute_pawns(stream, header, pawns, strict, errors) -> dict[bytes, tuple[int, str]]` mapping pawn handle → `(player_index, "binding" | "elimination")`. Constants `BINDING_SCAN_END = 300_000`, `BINDING_WINDOW = 16`, `BINDING_MAX_GAP = 8`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_positions.py`:

```python
from recparser.header import Header, HeaderPlayer
from recparser.positions import attribute_pawns

PAWN_A = b"\xbc\x4a\x06\xf0"
PAWN_B = b"\xe8\xd8\x06\xf0"


def _binding(player_id: int, gap: bytes, handle: bytes) -> bytes:
    # [u64 player-id][2-5 flag bytes][pawn handle] (findings, session 4)
    return struct.pack("<Q", player_id) + gap + handle


def _header(*ids_names) -> Header:
    return Header(players=[HeaderPlayer(id=i, username=n) for i, n in ids_names])


def test_binding_records_attribute_both_players():
    stream = (b"\x00" * 40
              + _binding(1111, b"\x39\x04\x00", PAWN_A)
              + b"\x00" * 20
              + _binding(2222, b"\x01\x04", PAWN_B)
              + b"\x00" * 200)
    h = _header((1111, "alice"), (2222, "bob"))
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[])
    assert out == {PAWN_A: (0, "binding"), PAWN_B: (1, "binding")}


def test_gap_beyond_cap_rejected_then_elimination_resolves():
    # id sits 14 bytes before the handle: the session-5 false-positive shape.
    stream = (_binding(1111, b"\x39\x04\x00", PAWN_A)
              + struct.pack("<Q", 2222) + b"\x00" * 14 + PAWN_B
              + b"\x00" * 200)
    h = _header((1111, "alice"), (2222, "bob"))
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[])
    # PAWN_B's "binding" is rejected (gap 14 > 8) but elimination saves it:
    # one pawn left, one player left.
    assert out == {PAWN_A: (0, "binding"), PAWN_B: (1, "elimination")}


def test_unresolvable_leftovers_strict_raises_lenient_records():
    stream = _binding(1111, b"\x01\x04", PAWN_A) + b"\x00" * 200
    h = _header((1111, "alice"), (2222, "bob"), (3333, "carol"))
    extra = b"\x77\x88\x06\xf0"
    with pytest.raises(StreamError):
        attribute_pawns(stream, h, [PAWN_A, PAWN_B, extra], strict=True, errors=[])
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B, extra],
                          strict=False, errors=errors)
    assert out == {PAWN_A: (0, "binding")}
    assert len(errors) == 2  # two unattributed pawns


def test_duplicate_attribution_invalidated_not_guessed():
    # two pawns bind to the same id -> both invalidated; with only one
    # remaining player, elimination cannot resolve two pawns -> lenient
    # leaves both unattributed with errors.
    stream = (_binding(1111, b"\x01\x04", PAWN_A)
              + _binding(1111, b"\x01\x04", PAWN_B)
              + b"\x00" * 200)
    h = _header((1111, "alice"), (2222, "bob"))
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=False, errors=errors)
    assert out == {}
    assert len(errors) == 2
    with pytest.raises(StreamError):
        attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=True, errors=[])


def test_zero_player_ids_never_match():
    stream = _binding(0, b"\x01\x04", PAWN_A) + b"\x00" * 200
    h = _header((0, "ghost"), (2222, "bob"))
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A], strict=False, errors=errors)
    # id 0 is "absent", not a real id; PAWN_A can't bind, and elimination is
    # ambiguous (two players left for one pawn) -> unattributed.
    assert out == {}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: new tests FAIL — `ImportError: cannot import name 'attribute_pawns'`

- [ ] **Step 3: Implement**

Append to `recparser/positions.py`:

```python
BINDING_SCAN_END = 300_000   # binding records sit near stream start (s4/s5)
BINDING_WINDOW = 16          # bytes searched before the handle for a u64 id
BINDING_MAX_GAP = 8          # id-end..handle gap was 2-5 B; a 14 B "match"
                             # was a session-5 false positive, so cap at 8


def attribute_pawns(stream: bytes, header, pawns: list[bytes],
                    strict: bool, errors: list[dict]) -> dict[bytes, tuple[int, str]]:
    """pawn handle -> (player index, "binding" | "elimination").

    Binding records ([u64 id][flag bytes][pawn handle], findings s4) are
    matched against the u64 ids this round's roster lists. Players carry
    MULTIPLE u64 ids and rosters rotate which one they list (s4), so a
    binding id may legitimately match nobody this round - if exactly one
    pawn and one player remain, elimination resolves it (seen in the wild in
    the s5 ranked round). Anything still unresolved is an error, never a
    guess; duplicate attributions invalidate every pawn involved."""
    id_needles = {struct.pack("<Q", p.id): i
                  for i, p in enumerate(header.players) if p.id}
    result: dict[bytes, tuple[int, str]] = {}
    for h in pawns:
        found: int | None = None
        i = stream.find(h, 0, BINDING_SCAN_END)
        while i != -1 and found is None:
            window = stream[max(0, i - BINDING_WINDOW):i]
            for needle, idx in id_needles.items():
                j = window.find(needle)
                if j != -1 and (len(window) - j - 8) <= BINDING_MAX_GAP:
                    found = idx
                    break
            i = stream.find(h, i + 1, BINDING_SCAN_END)
        if found is not None:
            result[h] = (found, "binding")
    # Duplicates: two pawns can't share a player; drop every pawn involved.
    idx_counts: dict[int, int] = {}
    for idx, _ in result.values():
        idx_counts[idx] = idx_counts.get(idx, 0) + 1
    dup_idx = {idx for idx, c in idx_counts.items() if c > 1}
    for h in [h for h, (idx, _) in result.items() if idx in dup_idx]:
        del result[h]
    # Elimination: only when exactly one pawn and one player remain.
    taken = {idx for idx, _ in result.values()}
    left_pawns = [h for h in pawns if h not in result]
    left_players = [i for i in range(len(header.players)) if i not in taken]
    if len(left_pawns) == 1 and len(left_players) == 1:
        result[left_pawns[0]] = (left_players[0], "elimination")
        left_pawns = []
    for h in left_pawns:
        err = StreamError(f"pawn {h.hex()} could not be attributed to a player")
        if strict:
            raise err
        errors.append({"listener": "positions", "offset": None, "error": str(err)})
    return result
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "feat: binding-record pawn attribution with elimination fallback"
```

---

### Task 6: `positions.py` — trace extraction (positions + yaw)

**Files:**
- Modify: `recparser/positions.py` (append)
- Test: `tests/test_positions.py` (append)

**Interfaces:**
- Consumes: `TickGroup` (Task 2), `TimeBridge` (Task 4).
- Produces (consumed by Task 7): `extract_traces(stream, groups, pawns, bridge) -> tuple[dict[bytes, list], dict[bytes, list]]` — per-handle position lists of `(ms, x, y, z)` and yaw lists of `(ms, deg)`, both in stream (chronological) order with ms counting DOWN. Constants `POSITION_TAGS`, `YAW_TAG`, `MAX_COORD`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_positions.py`:

```python
import math

from recparser.movement import FC_UPDATE, walk_movement
from recparser.positions import extract_traces

PAWN = b"\x12\x70\x00\xf0"


def _rec(handle: bytes, payload: bytes) -> bytes:
    return handle + b"\x00\x00\x00\x00" + len(payload).to_bytes(4, "little") + payload


def _tail(counter: int) -> bytes:
    return counter.to_bytes(4, "little") + b"\x00" * 10


def _pos_payload(tag: bytes, x: float, y: float, z: float) -> bytes:
    return FC_UPDATE + tag + struct.pack("<fff", x, y, z)


def _yaw_payload(deg: float) -> bytes:
    half = math.radians(deg) / 2.0
    return FC_UPDATE + b"\xb8\x02" + struct.pack(
        "<ffff", 0.0, 0.0, math.sin(half), math.cos(half))


def test_extracts_position_keyframes_timestamped_by_group_frame():
    stream = (_rec(PAWN, _pos_payload(b"\xb0\x01", 95.88, -62.24, 4.2)) + _tail(100)
              + _rec(PAWN, _pos_payload(b"\xb8\x03", 96.0, -62.3, 4.2)) + _tail(105))
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 180000), (200, 179000)])
    pos, yaw = extract_traces(stream, groups, [PAWN], bridge)
    assert len(pos[PAWN]) == 2
    ms0, x0, y0, z0 = pos[PAWN][0]
    assert ms0 == pytest.approx(180000.0)
    assert (x0, y0, z0) == pytest.approx((95.88, -62.24, 4.2), abs=1e-4)
    assert pos[PAWN][1][0] == pytest.approx(179950.0)
    assert yaw[PAWN] == []


def test_extracts_yaw_degrees():
    stream = _rec(PAWN, _yaw_payload(88.0)) + _tail(100)
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 5000), (200, 4000)])
    pos, yaw = extract_traces(stream, groups, [PAWN], bridge)
    assert pos[PAWN] == []
    assert len(yaw[PAWN]) == 1
    assert yaw[PAWN][0][1] == pytest.approx(88.0, abs=0.01)


def test_non_finite_and_absurd_coords_skipped():
    stream = (_rec(PAWN, _pos_payload(b"\xb0\x01", float("nan"), 0.0, 0.0)) + _tail(100)
              + _rec(PAWN, _pos_payload(b"\xb0\x01", 5000.0, 0.0, 0.0)) + _tail(105)
              + _rec(PAWN, _pos_payload(b"\xb0\x01", 1.0, 2.0, 3.0)) + _tail(110))
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 5000), (200, 4000)])
    pos, _ = extract_traces(stream, groups, [PAWN], bridge)
    assert len(pos[PAWN]) == 1
    assert pos[PAWN][0][1] == pytest.approx(1.0)


def test_unknown_tags_and_foreign_handles_ignored():
    other = b"\x55\x66\x00\xf0"
    stream = (_rec(PAWN, FC_UPDATE + b"\x30\x06" + b"\x00" * 4)      # idle marker
              + _rec(other, _pos_payload(b"\xb0\x01", 9.0, 9.0, 9.0))  # not a pawn we asked for
              + _rec(PAWN, b"\x11\x22\x33\x44\x55\x66")               # non-FC-UPDATE payload
              + _tail(100))
    groups = walk_movement(stream, 0, len(stream), strict=True, errors=[])
    bridge = TimeBridge([(100, 5000), (200, 4000)])
    pos, yaw = extract_traces(stream, groups, [PAWN], bridge)
    assert pos[PAWN] == [] and yaw[PAWN] == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: new tests FAIL — `ImportError: cannot import name 'extract_traces'`

- [ ] **Step 3: Implement**

Append to `recparser/positions.py`:

```python
# Position keyframe subtype tags, all carrying <x:f32><y:f32><z:f32> right
# after the 2-byte tag (findings s1). What distinguishes them is unsolved;
# they are treated as equivalent xyz sources. b003 is the sprint-window
# variant (s2) - included since the session-5 instrument validated it at
# ranked scale.
POSITION_TAGS = {b"\xb0\x01", b"\xb8\x01", b"\xb8\x03", b"\xbc\x01", b"\xb0\x03"}
YAW_TAG = b"\xb8\x02"        # yaw-only quaternion (0, 0, sin t/2, cos t/2) (s1)
MAX_COORD = 2000.0           # world-meter sanity bound


def extract_traces(stream: bytes, groups, pawns: list[bytes], bridge: TimeBridge):
    """Per-pawn position and yaw streams, timestamped through the bridge.
    All records in a tick group share the group's frame counter (s4). Yaw
    zero-axis convention is provisional (open research item): relative
    sweeps are exact, the absolute offset is not pinned."""
    pos: dict[bytes, list] = {h: [] for h in pawns}
    yaw: dict[bytes, list] = {h: [] for h in pawns}
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            h = rec.handle
            if h not in pos or rec.length < 6:
                continue
            p = rec.payload_start
            if stream[p:p + 4] != FC_UPDATE:
                continue
            tag = stream[p + 4:p + 6]
            if tag in POSITION_TAGS and rec.length >= 18:
                x, y, z = struct.unpack("<fff", stream[p + 6:p + 18])
                if all(math.isfinite(v) and abs(v) < MAX_COORD for v in (x, y, z)):
                    pos[h].append((ms, x, y, z))
            elif tag == YAW_TAG and rec.length >= 22:
                qx, qy, qz, qw = struct.unpack("<ffff", stream[p + 6:p + 22])
                if math.isfinite(qz) and math.isfinite(qw) and (qz, qw) != (0.0, 0.0):
                    deg = math.degrees(2.0 * math.atan2(qz, qw))
                    deg = (deg + 180.0) % 360.0 - 180.0
                    yaw[h].append((ms, deg))
    return pos, yaw
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "feat: position/yaw trace extraction from pawn records"
```

---

### Task 7: `positions.py` — deaths + `read_positions` assembly

**Files:**
- Modify: `recparser/positions.py` (append)
- Test: `tests/test_positions.py` (append)

**Interfaces:**
- Consumes: everything from Tasks 2–6; `MatchUpdate` from `recparser.events` (fields used: `type` — `"Kill"`, `target` — victim username, `time_in_seconds: float` countdown seconds).
- Produces (consumed by Tasks 8–9): `PlayerPositions` dataclass (fields `username: str`, `attribution: str`, `trace: list[tuple[float, float, float, float]]` as (t, x, y, z) countdown seconds / rounded, `yaw: list[tuple[float, float]]`, `death: dict | None`) and `read_positions(stream, header, match_feedback, strict, errors, sample_hz=None) -> list[PlayerPositions]`. Constant `DEATH_TOLERANCE_S = 2.0`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_positions.py`:

```python
from recparser.events import MatchUpdate
from recparser.positions import PlayerPositions, read_positions

PAWN_V = b"\x12\x70\x00\xf0"   # victim pawn
PAWN_S = b"\x34\x70\x00\xf0"   # survivor pawn


def _build_round_stream() -> bytes:
    """Synthetic full stream: binding region, 600-tick movement section
    (victim's keyframes stop at tick 400 = the death), then a property
    region of framed clock packets sharing the counters' sequence space."""
    parts = [
        struct.pack("<Q", 1111) + b"\x39\x04\x00" + PAWN_V,
        struct.pack("<Q", 2222) + b"\x01\x04" + PAWN_S,
    ]
    for i in range(600):
        if i < 400:
            parts.append(_rec(PAWN_V, _pos_payload(b"\xb0\x01",
                                                   90.0 + 0.01 * i, -60.0, 4.2)))
        else:
            parts.append(_rec(PAWN_V, FC_UPDATE + b"\x30\x06" + b"\x00" * 4))
        parts.append(_rec(PAWN_S, _pos_payload(b"\xb0\x01",
                                               50.0, 30.0 + 0.01 * i, -0.2)))
        parts.append(_tail(100 + 5 * i))
    # property region: seq 99 carries max ms (defines region_start), then a
    # dense (seq, ms) table over the same 100..3100 sequence range:
    # ms = 180000 - (seq - 100) * 10
    parts.append(_frame(99, _clock_record(180010)))
    for seq in range(100, 3101, 10):
        parts.append(_frame(seq, _clock_record(180000 - (seq - 100) * 10)))
    return b"".join(parts)


def _round_header() -> Header:
    return _header((1111, "alice"), (2222, "bob"))


def _kill_feed() -> list[MatchUpdate]:
    # victim's last keyframe: tick 399, counter 2095, ms 160050 -> 160.05 s
    return [MatchUpdate(type="Kill", username="bob", target="alice",
                        time_in_seconds=160.0)]


def test_read_positions_end_to_end():
    stream = _build_round_stream()
    errors: list[dict] = []
    out = read_positions(stream, _round_header(), _kill_feed(),
                         strict=True, errors=errors)
    assert errors == []
    by_name = {pp.username: pp for pp in out}
    assert set(by_name) == {"alice", "bob"}
    alice, bob = by_name["alice"], by_name["bob"]
    assert alice.attribution == "binding" and bob.attribution == "binding"
    # alice: 400 keyframes, t counts down from 180.0
    assert len(alice.trace) == 400
    assert alice.trace[0][0] == pytest.approx(180.0, abs=0.01)
    assert alice.trace[0][1] == pytest.approx(90.0, abs=0.01)
    assert alice.trace[-1][0] == pytest.approx(160.05, abs=0.01)
    # death: last keyframe within tolerance of the kill time
    assert alice.death is not None
    assert alice.death["timeSecs"] == pytest.approx(160.0)
    assert alice.death["x"] == pytest.approx(93.99, abs=0.01)
    assert alice.death["z"] == pytest.approx(4.2, abs=0.01)
    # bob survives: 600 keyframes, no death
    assert len(bob.trace) == 600
    assert bob.death is None


def test_death_null_when_no_keyframe_within_tolerance():
    stream = _build_round_stream()
    # kill logged long after alice's trace stopped (160.05 - 150.0 > 2 s)
    feed = [MatchUpdate(type="Kill", username="bob", target="alice",
                        time_in_seconds=150.0)]
    errors: list[dict] = []
    out = read_positions(stream, _round_header(), feed,
                         strict=True, errors=errors)
    alice = next(pp for pp in out if pp.username == "alice")
    assert alice.death is None
    assert any("death" in e["error"] for e in errors)


def test_elimination_attribution_flagged():
    # strip bob's binding record (bytes 15..29 of the stream head)
    stream = _build_round_stream()
    stream = stream[:15] + b"\x00" * 14 + stream[29:]
    out = read_positions(stream, _round_header(), [], strict=True, errors=[])
    by_name = {pp.username: pp for pp in out}
    assert by_name["alice"].attribution == "binding"
    assert by_name["bob"].attribution == "elimination"


def test_no_pawns_raises_stream_error():
    # property region only - a walkable movement section never forms
    parts = [_frame(99, _clock_record(180010))]
    for seq in range(100, 200, 10):
        parts.append(_frame(seq, _clock_record(180000 - (seq - 100) * 10)))
    stream = b"".join(parts)
    with pytest.raises(StreamError):
        read_positions(stream, _round_header(), [], strict=False, errors=[])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: new tests FAIL — `ImportError: cannot import name 'read_positions'`

- [ ] **Step 3: Implement**

Append to `recparser/positions.py`:

```python
DEATH_TOLERANCE_S = 2.0   # research measured trace-stop-vs-kill within 0.6 s
                          # (s4/s5); 2 s is the safety margin. Beyond it the
                          # last keyframe is stale, and reporting it as the
                          # death spot would be exactly the silent-guess bug
                          # this project exists to avoid.


@dataclass
class PlayerPositions:
    username: str
    attribution: str      # "binding" | "elimination"
    trace: list           # [(t, x, y, z)] countdown seconds, cm-rounded
    yaw: list             # [(t, deg)] sparse - fires only while turning
    death: dict | None    # {"timeSecs", "x", "y", "z"} or None


def _death_for(trace_ms: list, kill_s: float, username: str,
               errors: list[dict]) -> dict | None:
    """Victim's final keyframe if it sits within tolerance of the kill time.
    An out-of-tolerance miss is recorded as an error in BOTH modes without
    raising: the absence is an honest, explicit null, not a decode failure."""
    if not trace_ms:
        return None
    last = trace_ms[-1]
    if abs(last[0] / 1000.0 - kill_s) <= DEATH_TOLERANCE_S:
        return {"timeSecs": kill_s, "x": round(last[1], 2),
                "y": round(last[2], 2), "z": round(last[3], 2)}
    errors.append({
        "listener": "positions", "offset": None,
        "error": f"death position for {username}: last keyframe "
                 f"{last[0] / 1000.0:.2f}s vs kill {kill_s:.2f}s exceeds "
                 f"{DEATH_TOLERANCE_S}s tolerance - death left null"})
    return None


def read_positions(stream: bytes, header, match_feedback,
                   strict: bool, errors: list[dict],
                   sample_hz: float | None = None) -> list[PlayerPositions]:
    """Decode per-player positions for one round. Hard failures (raise
    regardless of `strict`, mirroring read_hits' ClockTable precedent): no
    round clock, no (seq, ms) table, or no pawn handles - nothing here is
    resolvable without them."""
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, strict, errors)
    census = classify_handles(stream, groups)
    if not census.pawns:
        raise StreamError("no pawn handles found in movement section")
    attribution = attribute_pawns(stream, header, census.pawns, strict, errors)
    pos, yaw = extract_traces(stream, groups, census.pawns, bridge)
    # latest (chronologically) Kill per victim = smallest countdown time
    kill_s_by_victim: dict[str, float] = {}
    for u in match_feedback:
        if u.type == "Kill" and u.target:
            prev = kill_s_by_victim.get(u.target)
            kill_s_by_victim[u.target] = (u.time_in_seconds if prev is None
                                          else min(prev, u.time_in_seconds))
    out: list[PlayerPositions] = []
    for h in census.pawns:
        if h not in attribution:
            continue
        idx, how = attribution[h]
        player = header.players[idx]
        trace_ms = pos[h]
        death = None
        kill_s = kill_s_by_victim.get(player.username)
        if kill_s is not None:
            death = _death_for(trace_ms, kill_s, player.username, errors)
        trace = [(round(ms / 1000.0, 3), round(x, 2), round(y, 2), round(z, 2))
                 for ms, x, y, z in trace_ms]
        if sample_hz:
            trace = resample_trace(trace, sample_hz)
        yaw_s = [(round(ms / 1000.0, 3), round(d, 1)) for ms, d in yaw[h]]
        out.append(PlayerPositions(username=player.username, attribution=how,
                                   trace=trace, yaw=yaw_s, death=death))
    return out
```

Also add a temporary stub so this task passes before Task 8 implements resampling for real (Task 8 replaces it):

```python
def resample_trace(trace: list, sample_hz: float) -> list:
    raise NotImplementedError("implemented in the next task")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py tests/test_movement.py -v`
Expected: all PASS (no test passes `sample_hz` yet, so the stub is never hit)

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "feat: read_positions assembly - attribution, traces, deaths"
```

---

### Task 8: resampling

**Files:**
- Modify: `recparser/positions.py` (replace the `resample_trace` stub)
- Test: `tests/test_positions.py` (append)

**Interfaces:**
- Consumes: trace lists from Task 7 — chronological order, `t` counting DOWN.
- Produces: `resample_trace(trace: list, sample_hz: float) -> list` (consumed inside `read_positions`, already wired in Task 7). Constant `GAP_HOLD_S = 0.15`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_positions.py`:

```python
from recparser.positions import GAP_HOLD_S, resample_trace


def test_resample_interpolates_within_movement():
    trace = [(10.0, 0.0, 0.0, 4.2), (9.9, 1.0, 0.0, 4.2), (9.8, 2.0, 0.0, 4.2)]
    out = resample_trace(trace, 20.0)   # step 0.05 s
    t_x = {t: x for t, x, _, _ in out}
    assert t_x[10.0] == pytest.approx(0.0)
    assert t_x[9.95] == pytest.approx(0.5, abs=0.01)
    assert t_x[9.8] == pytest.approx(2.0)


def test_resample_holds_across_silent_gaps():
    # keyframes stop at 9.8 (player stationary) and resume at 5.0:
    # interpolating would invent a glide; the position must HOLD.
    trace = [(10.0, 0.0, 0.0, 4.2), (9.8, 2.0, 0.0, 4.2), (5.0, 2.0, 5.0, 4.2)]
    out = resample_trace(trace, 10.0)
    t_map = {t: (x, y) for t, x, y, _ in out}
    assert t_map[7.0] == (pytest.approx(2.0), pytest.approx(0.0))
    assert t_map[5.1] == (pytest.approx(2.0), pytest.approx(0.0))


def test_resample_short_or_disabled_returns_copy():
    trace = [(10.0, 1.0, 2.0, 3.0)]
    assert resample_trace(trace, 4.0) == trace
    assert resample_trace([], 4.0) == []


def test_read_positions_sample_hz_wired():
    stream = _build_round_stream()
    out = read_positions(stream, _round_header(), [], strict=True, errors=[],
                         sample_hz=1.0)
    bob = next(pp for pp in out if pp.username == "bob")
    # 600 raw keyframes over ~30 s resample down to ~30 points at 1 Hz
    assert len(bob.trace) < 40
    dts = [round(a[0] - b[0], 3) for a, b in zip(bob.trace, bob.trace[1:])]
    assert all(dt == pytest.approx(1.0) for dt in dts)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: new tests FAIL — `ImportError: cannot import name 'GAP_HOLD_S'`

- [ ] **Step 3: Implement**

Replace the `resample_trace` stub in `recparser/positions.py` with:

```python
GAP_HOLD_S = 0.15   # > ~4 ticks with no keyframe = the player stood still
                    # (keyframes are silent while stationary, findings s1)


def resample_trace(trace: list, sample_hz: float) -> list:
    """Fixed-rate resample of a chronological countdown trace. Linear
    interpolation WITHIN continuous movement; across a silent gap (or a
    zero/negative dt) the last position HOLDS - interpolating a gap would
    invent a glide that never happened."""
    if len(trace) < 2 or sample_hz <= 0:
        return list(trace)
    step = 1.0 / sample_hz
    t0, t_end = trace[0][0], trace[-1][0]
    out: list = []
    i = 0
    k = 0
    while True:
        t = round(t0 - k * step, 3)
        if t < t_end - 1e-9:
            break
        while i + 1 < len(trace) and trace[i + 1][0] >= t:
            i += 1
        a = trace[i]
        b = trace[i + 1] if i + 1 < len(trace) else None
        dt = (a[0] - b[0]) if b is not None else 0.0
        if b is None or dt <= 0.0 or dt > GAP_HOLD_S:
            out.append((t, a[1], a[2], a[3]))
        else:
            f = (a[0] - t) / dt
            out.append((t,
                        round(a[1] + (b[1] - a[1]) * f, 2),
                        round(a[2] + (b[2] - a[2]) * f, 2),
                        round(a[3] + (b[3] - a[3]) * f, 2)))
        k += 1
    return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "feat: fixed-rate trace resampling with hold-across-gaps"
```

---

### Task 9: wiring — round, serialize, CLI, version

**Files:**
- Modify: `recparser/events.py` (RoundState: one field)
- Modify: `recparser/round.py` (import, `parse_round` signature, decoder call)
- Modify: `recparser/serialize.py` (positions dict)
- Modify: `recparser/match.py` (`sample_hz` passthrough)
- Modify: `recparser/cli.py` (`--sample-hz` flag)
- Modify: `recparser/__init__.py` (`PARSER_VERSION = "0.2.0"`)
- Test: `tests/test_serialize_positions.py` (new file)

**Interfaces:**
- Consumes: `read_positions`, `PlayerPositions` (Task 7).
- Produces: `parse_round(path, strict=True, sample_hz=None)`, `parse_match(folder, strict=True, sample_hz=None)`, round JSON key `positions` = `{"players": [...]}`, CLI flag `--sample-hz`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_serialize_positions.py`:

```python
import inspect

from recparser.events import RoundState
from recparser.header import Header
from recparser.match import parse_match
from recparser.positions import PlayerPositions
from recparser.round import parse_round
from recparser.serialize import round_to_dict


def test_round_dict_contains_positions_key():
    st = RoundState(header=Header())
    st.positions = [PlayerPositions(
        username="alice", attribution="binding",
        trace=[(180.0, 95.88, -62.24, 4.2)],
        yaw=[(179.5, 88.0)],
        death={"timeSecs": 160.0, "x": 93.99, "y": -60.0, "z": 4.2})]
    d = round_to_dict(st, census_d={}, errors=[])
    assert d["positions"] == {"players": [{
        "username": "alice", "attribution": "binding",
        "trace": [[180.0, 95.88, -62.24, 4.2]],
        "yaw": [[179.5, 88.0]],
        "death": {"timeSecs": 160.0, "x": 93.99, "y": -60.0, "z": 4.2},
    }]}


def test_positions_default_empty():
    st = RoundState(header=Header())
    d = round_to_dict(st, census_d={}, errors=[])
    assert d["positions"] == {"players": []}


def test_parse_functions_accept_sample_hz():
    assert "sample_hz" in inspect.signature(parse_round).parameters
    assert "sample_hz" in inspect.signature(parse_match).parameters
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_serialize_positions.py -v`
Expected: FAIL — `RoundState` has no attribute handling / `positions` key missing

- [ ] **Step 3: Implement**

In `recparser/events.py`, add one field to `RoundState` (after `combat`):

```python
    positions: list = field(default_factory=list)
```

In `recparser/round.py`: add `from .positions import read_positions` to the imports; change the signature to `def parse_round(path: str | Path, strict: bool = True, sample_hz: float | None = None) -> dict:`; insert after the shots block (before `derive_round_outcome(st)`):

```python
    try:
        st.positions = read_positions(
            stream, st.header, st.match_feedback, strict, errors, sample_hz)
    except StreamError as e:
        # Same unconditional-hard-failure shape as read_hits/read_shots above:
        # no clock, no (seq, ms) table, or no pawns is a whole-decoder failure,
        # but parse_round's lenient contract still degrades it to an _errors
        # entry rather than crashing the round.
        if strict:
            raise
        errors.append({"listener": "positions", "offset": None, "error": str(e)})
        st.positions = []
```

In `recparser/serialize.py`: add `from .positions import PlayerPositions` to the imports, add the helper, and emit the key in `round_to_dict` right before `d["_census"] = census_d`:

```python
def _player_positions_to_dict(pp: PlayerPositions) -> dict:
    return {
        "username": pp.username,
        "attribution": pp.attribution,
        "trace": [list(e) for e in pp.trace],
        "yaw": [list(e) for e in pp.yaw],
        "death": pp.death,
    }
```

```python
    d["positions"] = {
        "players": [_player_positions_to_dict(pp) for pp in st.positions]}
```

In `recparser/match.py`: signature `def parse_match(folder: str | Path, strict: bool = True, sample_hz: float | None = None) -> dict:` and pass through: `rounds.append(parse_round(f, strict=strict, sample_hz=sample_hz))`.

In `recparser/cli.py`: add after the `--lenient` argument:

```python
    ap.add_argument("--sample-hz", type=float, default=None,
                    help="resample position traces to a fixed rate "
                         "(default: raw keyframes)")
```

and thread it through both calls:

```python
    result = (parse_match(p, strict=strict, sample_hz=args.sample_hz)
              if p.is_dir()
              else parse_round(p, strict=strict, sample_hz=args.sample_hz))
```

In `recparser/__init__.py`: `PARSER_VERSION = "0.2.0"`.

- [ ] **Step 4: Run the FULL suite to verify no regressions**

Run: `venv\Scripts\python -m pytest -q`
Expected: all PASS. Pre-existing tests that call `parse_round` on real samples will now also run the positions decoder — if any fail on a real-sample decode issue, that is a genuine finding: investigate before proceeding (do not weaken the decoder to pass).

- [ ] **Step 5: Commit**

```bash
git add recparser/events.py recparser/round.py recparser/serialize.py recparser/match.py recparser/cli.py recparser/__init__.py tests/test_serialize_positions.py
git commit -m "feat: wire positions into parse_round, JSON output, and CLI"
```

---

### Task 10: real-recording integration tests

**Files:**
- Test: `tests/test_positions_integration.py` (new file)

**Interfaces:**
- Consumes: `parse_round` (Task 9). Real samples (`skipif` when absent; NEVER commit them):
  - Session 1 solo: `Match-2026-07-19_11-01-16-5776`
  - Session 4 2-player: `Match-2026-07-19_17-09-26-5760` (2 rounds)
  - Session 5 ranked: `Match-2026-07-18_17-08-15-30520` (R01, 10 players)
  - Locations searched, in order: `C:\Users\mnm04\Desktop\Saved GT Matches\<name>`, then `C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege\MatchReplay\<name>`.
- Produces: the pre-registered ground-truth assertions that feed the eval's "GT fixtures" metric.

- [ ] **Step 1: Write the tests**

Create `tests/test_positions_integration.py`:

```python
"""Integration against the phase-3 controlled recordings, asserting facts
pre-registered in docs/research/phase-3-findings.md BEFORE this parser
existed. Skipped when the local samples are absent (they are never
committed)."""
from pathlib import Path

import pytest

from recparser.round import parse_round

_LOCATIONS = [
    Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
    Path(r"C:\Program Files (x86)\Steam\steamapps\common"
         r"\Tom Clancy's Rainbow Six Siege\MatchReplay"),
]


def _find(name: str) -> Path | None:
    for loc in _LOCATIONS:
        if (loc / name).is_dir():
            return loc / name
    return None


def _rec(folder: Path, n: int) -> Path:
    return folder / f"{folder.name}-R{n:02d}.rec"


S1 = _find("Match-2026-07-19_11-01-16-5776")
S4 = _find("Match-2026-07-19_17-09-26-5760")
S5 = _find("Match-2026-07-18_17-08-15-30520")


@pytest.mark.skipif(S1 is None, reason="session-1 controlled recording absent")
def test_session1_solo_trajectory():
    rd = parse_round(_rec(S1, 1), strict=False)
    pp = rd["positions"]["players"]
    assert len(pp) == 1
    tr = pp[0]["trace"]
    assert len(tr) > 500
    # spawn 2F Archives (findings s1: 95.88, -62.24, 4.200)
    assert abs(tr[0][1] - 95.88) < 1.0 and abs(tr[0][2] + 62.24) < 1.0
    # corner 1 visited (findings s1: 91.55, -71.65)
    assert any(abs(x - 91.55) < 0.5 and abs(y + 71.65) < 0.5
               for _, x, y, _ in tr)
    # z pinned to 2F floor height (4.200) through crouch/prone
    assert all(3.5 < z < 5.0 for _, _, _, z in tr)
    # scripted turns produced yaw records
    assert len(pp[0]["yaw"]) > 50


@pytest.mark.skipif(S4 is None, reason="session-4 2-player recording absent")
def test_session4_two_player_attribution():
    for n in (1, 2):
        rd = parse_round(_rec(S4, n), strict=False)
        pp = rd["positions"]["players"]
        assert len(pp) == 2, f"R{n:02d}: expected both players attributed"
        assert all(p["attribution"] == "binding" for p in pp), f"R{n:02d}"
        for ev in rd["matchFeedback"]:
            if ev["type"]["name"] != "Kill":
                continue
            victim = next(p for p in pp if p["username"] == ev["target"])
            assert victim["death"] is not None, \
                f"R{n:02d}: no death position for {ev['target']}"


@pytest.mark.skipif(S5 is None, reason="session-5 ranked recording absent")
def test_session5_ranked_scale():
    rd = parse_round(_rec(S5, 1), strict=False)
    pp = rd["positions"]["players"]
    assert len(pp) == 10, "expected all 10 ranked players attributed"
    assert sum(1 for p in pp if p["attribution"] == "binding") >= 8
    by_name = {p["username"]: p for p in pp}
    kills = [ev for ev in rd["matchFeedback"] if ev["type"]["name"] == "Kill"]
    assert len(kills) >= 7
    for ev in kills:
        victim = by_name[ev["target"]]
        assert victim["death"] is not None, f"no death for {ev['target']}"
        # findings s5: trace stop within +/-0.6 s of the quantized kill time
        last_t = victim["trace"][-1][0]
        assert abs(last_t - ev["timeInSeconds"]) <= 1.0, ev["target"]
```

- [ ] **Step 2: Run the integration tests**

Run: `venv\Scripts\python -m pytest tests/test_positions_integration.py -v`
Expected: PASS for every sample present locally (the session-5 round is a 47 MB stream — allow ~30–60 s). If a sample is missing, that test SKIPs; if an assertion fails, that is a real decoder bug — debug it (superpowers:systematic-debugging), do not loosen the assertion: these numbers were pre-registered ground truth.

- [ ] **Step 3: Run the full suite**

Run: `venv\Scripts\python -m pytest -q`
Expected: all PASS/SKIP

- [ ] **Step 4: Commit**

```bash
git add tests/test_positions_integration.py
git commit -m "test: pre-registered ground-truth integration for positions"
```

---

### Task 11: eval script, scored run, and bookkeeping

**Files:**
- Create: `eval/run_eval_positions.py`
- Modify: `CHANGELOG.md` (new entry under `## Unreleased`)
- Modify: `README.md` (positions feature claim)
- Modify: `CLAUDE.md` (roadmap row for phase 3)

**Interfaces:**
- Consumes: `parse_match` (Task 9), `eval/roots.local.json` (existing, gitignored).
- Produces: `eval/results/positions-<utc>.json` + printed fleet metrics; the phase-3 CHANGELOG score entry.

- [ ] **Step 1: Write the eval script**

Create `eval/run_eval_positions.py`:

```python
"""Phase-3 positions eval: fleet self-consistency metrics over every local
match (no external reference exists - r6-dissect has no positions and
r6data's are known-wrong, which is exactly why this parser exists).

Metrics per round, aggregated:
  attribution  - attributed players / roster players
  deaths       - kill-feed victims whose trace stops within +/-1 s of the
                 kill time / all kill-feed kills with an attributed victim
  spawn        - players whose first keyframe lies within 12 m (xy) of their
                 spawn-label group centroid (groups of >= 2 sharing a label)

Usage: venv\\Scripts\\python eval\\run_eval_positions.py
Reads eval/roots.local.json; writes eval/results/positions-<utc>.json.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from recparser.match import parse_match  # noqa: E402

DEATH_ALIGN_S = 1.0
SPAWN_RADIUS_M = 12.0


def eval_round(rd: dict, stats: dict) -> None:
    players = rd.get("players", [])
    pp = rd.get("positions", {}).get("players", [])
    if not players:
        return
    stats["roster"] += len(players)
    stats["attributed"] += len(pp)
    by_name = {p["username"]: p for p in pp}
    for ev in rd.get("matchFeedback", []):
        if ev["type"]["name"] != "Kill":
            continue
        victim = by_name.get(ev.get("target", ""))
        if victim is None or not victim["trace"]:
            continue
        stats["kills"] += 1
        if abs(victim["trace"][-1][0] - ev["timeInSeconds"]) <= DEATH_ALIGN_S:
            stats["deaths_aligned"] += 1
    # spawn coherence: group attributed players by roster spawn label
    spawn_of = {p["username"]: p.get("spawn", "") for p in players}
    groups: dict[str, list] = {}
    for p in pp:
        label = spawn_of.get(p["username"], "")
        if label and p["trace"]:
            groups.setdefault(label, []).append(p["trace"][0])
    for label, firsts in groups.items():
        if len(firsts) < 2:
            continue
        cx = sum(f[1] for f in firsts) / len(firsts)
        cy = sum(f[2] for f in firsts) / len(firsts)
        for f in firsts:
            stats["spawn_total"] += 1
            if ((f[1] - cx) ** 2 + (f[2] - cy) ** 2) ** 0.5 <= SPAWN_RADIUS_M:
                stats["spawn_ok"] += 1


def main() -> int:
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    folders = sorted(
        {f for root in roots for f in Path(root).glob("Match-*") if f.is_dir()},
        key=lambda f: f.name)
    if not folders:
        print("no match folders found in eval/roots.local.json roots")
        return 1
    stats = {"roster": 0, "attributed": 0, "kills": 0, "deaths_aligned": 0,
             "spawn_total": 0, "spawn_ok": 0}
    round_errors: list[str] = []
    for folder in folders:
        try:
            match = parse_match(folder, strict=False)
        except Exception as e:
            round_errors.append(f"{folder.name}: match parse failed: {e}")
            continue
        for i, rd in enumerate(match["rounds"]):
            if "error" in rd:
                round_errors.append(f"{folder.name} R{i + 1}: {rd['error']}")
                continue
            pos_errors = [e for e in rd.get("_errors", [])
                          if e.get("listener") == "positions"]
            if pos_errors and not rd.get("positions", {}).get("players"):
                round_errors.append(
                    f"{folder.name} R{i + 1}: positions failed: "
                    f"{pos_errors[0]['error']}")
                continue
            eval_round(rd, stats)
        print(f"{folder.name}: done "
              f"(cumulative attributed {stats['attributed']}/{stats['roster']})")

    def pct(a: int, b: int) -> float:
        return round(100.0 * a / b, 2) if b else 0.0

    result = {
        "attributionPct": pct(stats["attributed"], stats["roster"]),
        "deathAlignPct": pct(stats["deaths_aligned"], stats["kills"]),
        "spawnCoherencePct": pct(stats["spawn_ok"], stats["spawn_total"]),
        "counts": stats,
        "roundErrors": round_errors,
    }
    print(f"\nattribution: {stats['attributed']}/{stats['roster']} "
          f"= {result['attributionPct']}%")
    print(f"death alignment (+/-{DEATH_ALIGN_S}s): "
          f"{stats['deaths_aligned']}/{stats['kills']} "
          f"= {result['deathAlignPct']}%")
    print(f"spawn coherence ({SPAWN_RADIUS_M:.0f}m): "
          f"{stats['spawn_ok']}/{stats['spawn_total']} "
          f"= {result['spawnCoherencePct']}%")
    print(f"rounds with errors: {len(round_errors)}")
    for line in round_errors[:20]:
        print(f"  {line}")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    out = REPO / "eval" / "results" / f"positions-{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"timestamp": stamp, **result}, indent=2),
                   encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Run the scored eval**

Run: `venv\Scripts\python eval\run_eval_positions.py`
(Expect a long run — ~30 matches, some with 47 MB streams; tens of minutes. Run it in the background and monitor.)
Expected: metrics print and a `eval/results/positions-*.json` lands. There is no pre-committed pass threshold — this is the phase's measured score. Sanity expectations from research: attribution well above 90%, death alignment near session 5's 7/7. If a metric craters (e.g. attribution < 80%), STOP and investigate the failing rounds before writing any docs — the eval exists to catch exactly that.

- [ ] **Step 3: Record the score in CHANGELOG, README, CLAUDE.md**

`CHANGELOG.md` — add at the top of `## Unreleased` (fill the real numbers from step 2):

```markdown
### Phase 3 shipped: player position traces, yaw, and death positions (2026-07-XX)

- `recparser` now emits `positions` per round: per-player world-position
  traces (raw keyframes or `--sample-hz` resampled), sparse turn-only yaw,
  and derived death positions - attributed via binding records with an
  elimination fallback. Novel decode: r6-dissect has no positions and
  r6data's are 4-12 m wrong; ours validated to centimeter level on four
  pre-registered controlled recordings (docs/research/phase-3-findings.md).
- Eval (eval/run_eval_positions.py, all local matches): attribution XX.X%,
  death alignment (+/-1 s) XX.X%, spawn coherence XX.X%; ground-truth
  integration fixtures N/N passing.
- Time bridge interpolates through the property-frame (seq, ms) table
  (variable ranked fps; a linear fit drifts up to 33 s - findings s5).
- Deferred (research done, not shipped): movement states (crouch/lean-right
  markers still unsolved), continuous facing-while-moving, rappel/stair
  classification.
- PARSER_VERSION 0.2.0.
```

`README.md` — extend the feature list/claims section with (adapt to the file's existing list style):

```markdown
- **Player positions (novel)**: per-player world-position traces, yaw, and
  death positions per round - decoded from the movement section nobody had
  documented. Validated against pre-registered controlled recordings
  (centimeter-level) and real ranked rounds (10/10 attribution, kill-feed
  death alignment within +/-1 s). r6data's equivalent output is 4-12 m wrong.
```

`CLAUDE.md` — update the phase-3 roadmap row to:

```markdown
| 3 | Player positions (controlled recordings; novel research — nobody has this right) | done — traces/yaw/deaths shipped (eval: attribution XX.X%, death alignment XX.X%, 2026-07-XX); movement states deferred |
```

- [ ] **Step 4: Full suite one last time**

Run: `venv\Scripts\python -m pytest -q`
Expected: all PASS/SKIP

- [ ] **Step 5: Commit**

```bash
git add eval/run_eval_positions.py CHANGELOG.md README.md CLAUDE.md
git commit -m "feat: phase-3 positions eval + scored run + docs"
```

---

## Post-plan

After all tasks pass: superpowers:requesting-code-review, then superpowers:finishing-a-development-branch (merge `phase-3-positions` to master via the usual flow). Update the phase-3 memory file to reflect "shipped".
