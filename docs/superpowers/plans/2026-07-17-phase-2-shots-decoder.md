# Phase 2 Shots Decoder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Emit a `shots[]` array — one entry per real trigger pull (hit or
miss), with millisecond timing and kill-anchored shooter attribution,
cross-linked to the existing `hits[]` array when a shot connects — per
`docs/specs/2026-07-17-phase-2-shots-decoder-design.md`. Closes GitHub issue
#8 and the last open item of the phase-2 roadmap row.

**Architecture:** Promote the ammo-burst grouping, kill-anchor extraction,
and weapon→shooter attribution logic that `recparser/hits.py` currently owns
privately into `recparser/proplog.py` as public functions (pure move, no
behavior change) — they're general gunfire-correlation primitives, not
hit-specific. New `recparser/shots.py` calls those same promoted functions
plus `hits.py`'s already-computed `hits: list[Hit]` output to build shot
records: individual trigger-pull events are extracted from each weapon
entity's ammo readings via a reload-jump filter (session 7's validated
rule — keep single-unit-to-ten-unit decreases, drop everything else), each
shot's shooter is looked up directly from the weapon-entity→shooter map (no
bracketing/ranking needed — unlike a hit, a shot's own firing weapon is
never ambiguous), and each shot is cross-linked to a `hits[]` entry by
matching shooter + millisecond proximity. `round.py::parse_round` calls
`read_shots` right after `read_hits`, mirroring the existing direct-call
integration pattern (not a `PATTERNS` scan entry).

**Tech Stack:** Pure Python 3.14 (stdlib only), pytest for tests.

## Global Constraints

- Run all Python via `venv\Scripts\python` (bare `python` on this machine is
  a broken 3.8).
- Zero runtime dependencies — pytest is dev-only; do not add packages.
- Never commit `.rec` files or decompressed stream bytes. All test fixtures
  are synthetic bytes built in test code; real-file integration tests
  `skipif` when the sample is absent.
- `recparser/shots.py` (like `recparser/hits.py`) is research-derived, NOT a
  faithful r6-dissect port — say so in its module docstring.
- Parsers must not guess silently: strict mode raises `StreamError` with a
  byte offset; lenient mode records a per-record error and continues.
- Already on branch `phase-2-shots-decoder` (created off `master`) — do not
  commit directly to `master`.
- Standing exception: commits without asking are fine on this feature branch
  during this plan's execution (per `CLAUDE.md`).
- Subagent model floor: sonnet — never haiku — **except this plan's
  implementation subagents specifically use `model: fable`**, per the user's
  explicit preference for this project's execution phase (confirmed during
  this session's brainstorm). Every task dispatch below should launch its
  subagent with `model: fable`.

---

### Task 1: Promote shared attribution primitives from `hits.py` into `proplog.py`

Pure refactor — no behavior change. Validated by the existing test suite
staying green, not new tests (there's no new behavior to TDD here).

**Files:**
- Modify: `recparser/proplog.py` (append promoted functions/constants)
- Modify: `recparser/hits.py` (remove promoted code, import from `proplog`)

**Interfaces:**
- Produces (new `proplog.py` public surface):
  ```python
  KILL_MS_TOLERANCE = 100
  NO_GUNFIRE_CORRELATED = "no_gunfire_correlated"
  NO_KILL_ANCHOR = "no_kill_anchor"

  @dataclass
  class AmmoEvent:
      ms: int | None
      mag: int

  def read_length_prefixed_string(stream: bytes, at: int) -> tuple[str, int]
  def format_time(ms: int | None) -> str
  def extract_kill_anchors(stream: bytes, clock: ClockTable) -> list[dict]
  def extract_ammo_bursts(
      stream: bytes, clock: ClockTable, strict: bool, errors: list[dict], listener: str,
  ) -> dict[bytes, list[list[AmmoEvent]]]
  def build_weapon_shooter_map(
      kill_anchors: list[dict], bursts_by_entity: dict[bytes, list[list[AmmoEvent]]],
  ) -> dict[bytes, str]
  def attribute_shooter(
      ms: int | None, victim: str | None,
      bursts_by_entity: dict[bytes, list[list[AmmoEvent]]],
      weapon_to_shooter: dict[bytes, str],
  ) -> tuple[str | None, str | None]
  ```
  Note the new `listener: str` parameter on `extract_ammo_bursts` (not
  present on the old private `_extract_ammo_bursts`) — it's now shared by
  two callers (`hits.py`, and Task 2's `shots.py`) that need their own
  errors attributed to their own listener name (`"hits"` vs `"shots"`).
- Consumes (unchanged, already in `proplog.py`): `find_all`,
  `full_form_handle`, `is_continuation_form`, `read_typed_value`,
  `ClockTable`.

- [ ] **Step 1: Confirm the current baseline is green**

Run: `venv\Scripts\python -m pytest tests/ -q`
Expected: `194 passed`. (If this doesn't match, stop and investigate before
touching anything — this task's only correctness signal is "the same tests
pass before and after.")

- [ ] **Step 2: Append the promoted definitions to `recparser/proplog.py`**

Add `from dataclasses import dataclass` to the top of the file (alongside
the existing `from .errors import StreamError`), then append this block at
the end of the file (after the existing `ClockTable` class):

```python


KILL_PROP = bytes.fromhex("1cd2b19d")
AMMO_PROP = bytes.fromhex("77ca96de")
SHOOTER_NAME_PROP = bytes.fromhex("d9133cba")
VICTIM_NAME_PROP = bytes.fromhex("ac190f70")

KILL_MS_TOLERANCE = 100
BURST_GAP_MS = 2500
KILL_NAME_WINDOW = 1200

NO_GUNFIRE_CORRELATED = "no_gunfire_correlated"
NO_KILL_ANCHOR = "no_kill_anchor"


@dataclass
class AmmoEvent:
    ms: int | None
    mag: int


def read_length_prefixed_string(stream: bytes, at: int) -> tuple[str, int]:
    """Reads a 1-byte length prefix followed by that many UTF-8 bytes,
    starting at `at` (the length-byte position). Returns (decoded string,
    offset just past the string body). Shared by every length-prefixed
    string read in this project (kill-event shooter/victim names, player-
    record names, the uuid record's content) instead of separate hand-rolled
    versions.

    Bytes slicing silently clips instead of raising when a claimed length
    runs past the end of the stream, which would otherwise let a truncated
    record return a corrupted-but-"successful" string with no error signal
    at all - exactly the failure this project's error contract exists to
    prevent. Raises StreamError in both truncation cases (missing length
    byte, or body running past EOF) so every call site can react
    consistently - whether that means raise/record-an-error, or, for scans
    that treat a bad candidate as simply "not a match", just skip it.

    Note: this only catches truncation relative to the *whole* stream. If a
    length byte is simply wrong (not truncated) but enough trailing stream
    data happens to exist from other records to satisfy it, this can't
    detect that - the format has no independent record-boundary marker to
    check against. That's a structural limit of a length-prefixed encoding,
    not something a bounds check alone can close."""
    if at >= len(stream):
        raise StreamError("truncated length-prefixed string (missing length byte)", offset=at)
    ln = stream[at]
    end = at + 1 + ln
    if end > len(stream):
        raise StreamError(
            f"truncated length-prefixed string (need {ln} bytes, "
            f"{len(stream) - at - 1} available)", offset=at,
        )
    return stream[at + 1:end].decode("utf-8", errors="replace"), end


def format_time(ms: int | None) -> str:
    if ms is None:
        return ""
    secs = ms // 1000
    return f"{secs // 60}:{secs % 60:02d}"


def extract_kill_anchors(stream: bytes, clock: ClockTable) -> list[dict]:
    """Structural scan with no strict/errors plumbing of its own - a
    truncated shooter/victim name candidate is skipped in favor of trying
    the next occurrence in the window; if none pan out, the anchor simply
    isn't recorded at all - never a corrupted name."""
    anchors = []
    for i in find_all(stream, KILL_PROP, start=clock.region_start):
        if full_form_handle(stream, i) is None:
            continue
        window_end = i + KILL_NAME_WINDOW
        shooter = victim = None
        for j in find_all(stream, b"\x22" + SHOOTER_NAME_PROP, i, window_end):
            try:
                shooter, _ = read_length_prefixed_string(stream, j + 5)
            except StreamError:
                continue
            break
        for j in find_all(stream, b"\x22" + VICTIM_NAME_PROP, i, window_end):
            try:
                victim, _ = read_length_prefixed_string(stream, j + 5)
            except StreamError:
                continue
            break
        ms = clock.ms_at(i)
        if shooter and victim and ms is not None:
            anchors.append({"ms": ms, "shooter": shooter, "victim": victim})
    return anchors


def extract_ammo_bursts(
    stream: bytes, clock: ClockTable, strict: bool, errors: list[dict], listener: str,
) -> dict[bytes, list[list[AmmoEvent]]]:
    by_entity: dict[bytes, list[AmmoEvent]] = {}
    for i in find_all(stream, AMMO_PROP, start=clock.region_start):
        handle = full_form_handle(stream, i)
        if handle is None:
            continue
        if i + 4 >= len(stream):
            err = StreamError("truncated ammo record (missing type byte)", offset=i)
            if strict:
                raise err
            errors.append({"listener": listener, "offset": i, "error": str(err)})
            continue
        if stream[i + 4] != 0x04:
            continue
        try:
            mag_raw, _ = read_typed_value(stream, i + 5, 0x04)
        except StreamError as e:
            if strict:
                raise
            errors.append({"listener": listener, "offset": i, "error": str(e)})
            continue
        mag = int.from_bytes(mag_raw, "little")
        by_entity.setdefault(handle, []).append(AmmoEvent(ms=clock.ms_at(i), mag=mag))
    return {handle: _group_bursts(events) for handle, events in by_entity.items()}


def _group_bursts(events: list[AmmoEvent]) -> list[list[AmmoEvent]]:
    bursts: list[list[AmmoEvent]] = []
    current: list[AmmoEvent] = []
    for ev in events:
        if (current and current[-1].ms is not None and ev.ms is not None
                and current[-1].ms - ev.ms > BURST_GAP_MS):
            bursts.append(current)
            current = []
        current.append(ev)
    if current:
        bursts.append(current)
    return bursts


def _burst_brackets(burst: list[AmmoEvent], ms: int) -> bool:
    ms_values = [e.ms for e in burst if e.ms is not None]
    if not ms_values:
        return False
    return min(ms_values) - KILL_MS_TOLERANCE <= ms <= max(ms_values) + KILL_MS_TOLERANCE


def build_weapon_shooter_map(
    kill_anchors: list[dict], bursts_by_entity: dict[bytes, list[list[AmmoEvent]]],
) -> dict[bytes, str]:
    weapon_to_shooter: dict[bytes, str] = {}
    for anchor in kill_anchors:
        for entity, bursts in bursts_by_entity.items():
            if entity in weapon_to_shooter:
                continue
            if any(_burst_brackets(b, anchor["ms"]) for b in bursts):
                weapon_to_shooter[entity] = anchor["shooter"]
    return weapon_to_shooter


def _closest_event_ms_distance(bursts: list[list[AmmoEvent]], ms: int) -> int:
    """Smallest |event.ms - ms| across every individual ammo event in these
    bursts (not the burst's overall span) - used to rank competing weapons
    when more than one brackets the same hit, not to decide bracketing
    itself (that stays _burst_brackets's looser, already-validated span
    check)."""
    return min(abs(e.ms - ms) for b in bursts for e in b if e.ms is not None)


def attribute_shooter(
    ms: int | None, victim: str | None,
    bursts_by_entity: dict[bytes, list[list[AmmoEvent]]],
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
    # Rank every candidate weapon by how close its nearest individual shot
    # actually landed to this hit's own ms, instead of just returning
    # whichever mapped entity happens to be encountered first in dict-
    # iteration order. Real data showed this matters even outside the
    # self-attribution case below: in one match, a bystander's weapon
    # (dist ~350ms) was returned as the shooter of a kill ahead of the
    # actual killer's weapon, which had an ammo event at the *exact* kill
    # ms (dist 0) - purely because it was inserted into the dict first.
    # Preferring the closest candidate fixes that class of mis-attribution
    # too, not just the self-hit case.
    candidates: list[tuple[int, str]] = []
    for entity in bracketing:
        shooter = weapon_to_shooter.get(entity)
        if shooter is None:
            continue
        # A weapon's ammo-fire burst is never legitimate evidence a player
        # shot themselves - this HIT_PROP channel tracks bullet damage, and
        # Siege has no self-inflicted-gunfire mechanic. See
        # docs/research/phase-2-findings.md session 10 and
        # recparser/hits.py's module docs for the alvaggs./GodIyWrx case
        # this exclusion was found from. A no-op when victim is None (shots
        # have no victim of their own to exclude against).
        if shooter == victim:
            continue
        candidates.append((_closest_event_ms_distance(bursts_by_entity[entity], ms), shooter))
    if not candidates:
        return None, NO_KILL_ANCHOR
    # Stable sort on distance alone: an exact tie between two DIFFERENT
    # shooters resolves by whichever entity came first in
    # bursts_by_entity's scan order, not a deliberate tie-break rule. Known,
    # accepted imprecision - not silently guessed, just not disambiguated
    # further; a real fix would need a tighter signal than ms-distance alone.
    candidates.sort(key=lambda c: c[0])
    return candidates[0][1], None
```

- [ ] **Step 3: Replace `recparser/hits.py`'s full contents**

```python
"""Hits/kills decoder: real per-hit HP tracking, millisecond timing, and
kill-anchored shooter attribution. Supersedes the TLV-based hit_number field
this project shipped 2026-07-15 (see GitHub issue #3 for why it was wrong).
Format authority: docs/research/phase-2-findings.md, session 10. Research-
derived, NOT a faithful r6-dissect port (compare events.py, which is). A
different grammar from recparser/combat.py's loadout TLV chain - built on
recparser/proplog.py's packet-level property-update primitives instead.
Ammo-burst extraction, kill anchoring, and shooter attribution now live in
proplog.py (promoted 2026-07-17 for reuse by recparser/shots.py) - this
module owns only what's specific to the hit/HP-tracking signal itself."""
import struct
from dataclasses import dataclass

from .errors import StreamError
from .events import MatchUpdate
from .proplog import (
    NO_GUNFIRE_CORRELATED, NO_KILL_ANCHOR, ClockTable, attribute_shooter,
    build_weapon_shooter_map, extract_ammo_bursts, extract_kill_anchors,
    find_all, format_time, full_form_handle, is_continuation_form,
    read_length_prefixed_string, read_typed_value,
)

HIT_PROP = bytes.fromhex("252676c9")
FRAC_AFTER_PROP = bytes.fromhex("08bf9dfb")
FRAC_BEFORE_PROP = bytes.fromhex("dd7b52c9")
UUID_PROP = bytes.fromhex("8a509bd0")
TRACKER_PTR_PROP = bytes.fromhex("4154dcc4")
PLAYER_SIG = bytes.fromhex("2207949bdc")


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


def _build_identity_chain(stream: bytes) -> dict[bytes, str]:
    """Structural scan with no per-item strict/errors plumbing of its own
    (unlike the hit/ammo event loops below). A malformed candidate here
    (player record, uuid record, or tracker-pointer record) is treated as
    "not actually a valid record" and skipped - the same way full_form_handle
    returning None is already treated elsewhere in this file. This is NOT
    the same as "found a match but failed to parse it" (the actual bug class
    this sweep fixes: skipping a non-match is fine, silently fabricating a
    name/handle from truncated bytes is not). If a real hit later references
    a tracker whose identity failed to resolve because of a skip here, that
    surfaces through read_hits's own existing "did not resolve to a known
    player" strict/errors handling - so no data is ever silently corrupted,
    even though this function itself never raises or appends to an errors
    list."""
    players: list[tuple[int, str]] = []
    for i in find_all(stream, PLAYER_SIG):
        try:
            name, _ = read_length_prefixed_string(stream, i + 5)
        except StreamError:
            continue
        players.append((i, name))

    # Every uuid record is collected here (not deduped by owner yet) - the
    # join step below picks, per owner, the first occurrence that actually
    # resolves to a preceding player record, rather than assuming the
    # earliest occurrence always resolves. See the join loop's own comment
    # for why a recycled owner slot (task-4-investigation-report-3.md) still
    # can't leak through despite not deduping here.
    uuid_owners: list[tuple[int, bytes]] = []
    for i in find_all(stream, UUID_PROP):
        if i + 4 >= len(stream) or stream[i + 4] != 0x24:
            continue
        try:
            uuid_str, _ = read_length_prefixed_string(stream, i + 4)
        except StreamError:
            continue
        if uuid_str.count("-") != 4:
            continue
        owner = full_form_handle(stream, i)
        if owner is None:
            continue
        uuid_owners.append((i, owner))

    ptrs: list[tuple[bytes, bytes]] = []
    seen_ptr_owners: set[bytes] = set()
    for i in find_all(stream, TRACKER_PTR_PROP):
        # Deliberately NOT full_form_handle here: unlike every other owner
        # lookup in this file, tracker-pointer records don't reliably carry
        # the 0x23 new-entity marker nine bytes back - confirmed against real
        # data by tools/research/scratch_tracker_identity.py (the script that
        # originally validated this identity chain against footage), whose
        # own docstring calls this out explicitly as "(any marker)". Only the
        # zero-padding immediately before the prop hash, and the handle bytes
        # before that, are load-bearing for this record type.
        #
        # `i < 8` is defense-in-depth against a negative-start wraparound on
        # `stream[i-8:i-4]` below, not currently load-bearing: for i in [0,3]
        # the zero-padding check alone already rejects (that slice is
        # structurally empty), and for i in [4,7] a TRACKER_PTR_PROP match
        # forces len(stream) >= i+4, which forces stream[i-8:i-4] to also be
        # empty - never equal to a real (always 4-byte) owner handle. Kept
        # anyway since a future change to either surrounding check could make
        # it reachable again, and removing it buys nothing.
        if i < 8 or stream[i - 4:i] != b"\x00\x00\x00\x00":
            continue
        owner = stream[i - 8:i - 4]
        if i + 8 > len(stream):
            continue
        # Same "first occurrence per owner wins" rule as uuid_owners above,
        # and for the same reason: a recycled owner slot gets a fresh
        # tracker-pointer record too (Border: 2aab1ff0 -> 00000000, then ->
        # a different real tracker f3f51df0, both well after Yuusha_440's
        # own death). Trusting only the first keeps this loop's output
        # scoped to each owner's original, real assignment.
        if owner in seen_ptr_owners:
            continue
        seen_ptr_owners.add(owner)
        ptrs.append((owner, stream[i + 4:i + 8]))

    tracker_to_username: dict[bytes, str] = {}
    resolved_owners: set[bytes] = set()
    for uoff, owner in uuid_owners:
        # Only the FIRST uuid record per owner (state-entity) handle that
        # actually resolves to a preceding player is trusted - not simply
        # the first occurrence, full stop. Confirmed against three real
        # matches (Border, Tower; see task-4-investigation-report-3.md) that
        # a state-entity's owner handle gets RECYCLED after its original
        # player dies: the same 4-byte owner slot is later reused for an
        # entirely different trackable entity (not necessarily even a
        # player - Tower's case never resolves to any of that match's 10
        # rostered names), first zeroed then reassigned a genuinely
        # different real uuid. Locking on `resolved_owners` as soon as one
        # occurrence resolves, rather than on raw first-occurrence, means a
        # uuid record that happens to precede its own player's record in
        # stream order (structurally unresolvable, `preceding is None`)
        # doesn't sink the whole owner - the join keeps looking for the
        # next occurrence instead. This can't accidentally reach into
        # recycled territory: recycled records only ever appear deep in the
        # event region, long after the player's real death, while any
        # legitimate second occurrence would still be near the init region -
        # confirmed no case in the checked corpus needs this fallback at
        # all (every owner's literal first occurrence already resolves).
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
        for o, target in ptrs:
            if o == owner:
                tracker_to_username[target] = preceding
    return tracker_to_username


def _extract_hit_events(
    stream: bytes, clock: ClockTable, strict: bool, errors: list[dict],
) -> list[_RawHit]:
    events = []
    for i in find_all(stream, HIT_PROP, start=clock.region_start):
        handle = full_form_handle(stream, i)
        if handle is None:
            continue
        if i + 4 >= len(stream):
            err = StreamError("truncated hit record (missing type byte)", offset=i)
            if strict:
                raise err
            errors.append({"listener": "hits", "offset": i, "error": str(err)})
            continue
        if stream[i + 4] != 0x04:
            continue
        try:
            hp_after_raw, p = read_typed_value(stream, i + 5, 0x04)
        except StreamError as e:
            if strict:
                raise
            errors.append({"listener": "hits", "offset": i, "error": str(e)})
            continue
        hp_after = int.from_bytes(hp_after_raw, "little")
        frac_after = frac_before = None
        for _ in range(8):
            # is_continuation_form only checks the byte just before
            # prop_offset - the caller must confirm p itself is in bounds
            # first (mirrors every other call site of this primitive).
            if p >= len(stream) or not is_continuation_form(stream, p + 1):
                break
            prop_offset = p + 1
            if prop_offset + 5 > len(stream):
                err = StreamError(
                    "truncated hit continuation (missing type byte)", offset=p,
                )
                if strict:
                    raise err
                errors.append({"listener": "hits", "offset": i, "error": str(err)})
                break
            prop = stream[prop_offset:prop_offset + 4]
            type_byte = stream[prop_offset + 4]
            if type_byte != 0x04:
                break
            try:
                raw, next_p = read_typed_value(stream, prop_offset + 5, type_byte)
            except StreamError as e:
                if strict:
                    raise
                errors.append({"listener": "hits", "offset": i, "error": str(e)})
                break
            if prop == FRAC_AFTER_PROP:
                frac_after = struct.unpack("<f", raw)[0]
            elif prop == FRAC_BEFORE_PROP:
                frac_before = struct.unpack("<f", raw)[0]
            p = next_p
        events.append(_RawHit(
            offset=i, ms=clock.ms_at(i), tracker_handle=handle, hp_after=hp_after,
            frac_after=frac_after, frac_before=frac_before,
        ))
    return events


def read_hits(
    stream: bytes, match_feedback: list[MatchUpdate], strict: bool, errors: list[dict],
) -> list[Hit]:
    clock = ClockTable(stream)
    tracker_to_username = _build_identity_chain(stream)
    kill_anchors = extract_kill_anchors(stream, clock)
    raw_hits = _extract_hit_events(stream, clock, strict, errors)
    bursts_by_entity = extract_ammo_bursts(stream, clock, strict, errors, "hits")
    weapon_to_shooter = build_weapon_shooter_map(kill_anchors, bursts_by_entity)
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

- [ ] **Step 4: Run the full suite to confirm nothing broke**

Run: `venv\Scripts\python -m pytest tests/ -q`
Expected: `194 passed` — identical to Step 1's baseline. `tests/test_hits.py`
needs zero changes: it imports `NO_GUNFIRE_CORRELATED`, `NO_KILL_ANCHOR`, and
`read_hits` from `recparser.hits`, and all three names are still bound there
(the first two via the new re-exporting import).

- [ ] **Step 5: Commit**

```bash
git add recparser/proplog.py recparser/hits.py
git commit -m "$(cat <<'EOF'
refactor: promote ammo-burst/kill-anchor/attribution primitives to proplog.py

Pure move, no behavior change (verified by the existing 194-test suite
staying green) - these are general gunfire-correlation primitives, not
hit-specific, and the upcoming shots decoder (issue #8) needs them too.
EOF
)"
```

---

### Task 2: `recparser/shots.py` — shot-count decoder with hit cross-linking

**Files:**
- Create: `recparser/shots.py`
- Test: `tests/test_shots.py`

**Interfaces:**
- Consumes: `recparser.proplog.{AmmoEvent, ClockTable, KILL_MS_TOLERANCE,
  NO_KILL_ANCHOR, build_weapon_shooter_map, extract_ammo_bursts,
  extract_kill_anchors, format_time}` (Task 1); `recparser.hits.Hit` (fields:
  `shooter: str | None`, `victim: str`, `time_in_seconds: float`,
  `damage: float | None`, `is_kill: bool`).
- Produces:
  ```python
  @dataclass
  class ShotHit:
      victim: str
      damage: float | None
      is_kill: bool

  @dataclass
  class Shot:
      shooter: str | None
      shooter_unknown_reason: str | None  # only ever NO_KILL_ANCHOR or None
      time: str
      time_in_seconds: float
      hit: ShotHit | None

  def read_shots(
      stream: bytes, hits: list[Hit], strict: bool, errors: list[dict],
  ) -> list[Shot]
  ```
  Raises `StreamError` unconditionally (regardless of `strict`) if
  `ClockTable` finds no round-clock entries at all — same hard-failure shape
  as `read_hits`. Otherwise respects `strict`/`errors` for per-record ammo
  truncation, appending `{"listener": "shots", ...}` entries in lenient mode.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_shots.py`:

```python
import pytest

from recparser.errors import StreamError
from recparser.hits import Hit
from recparser.shots import read_shots

CLOCK_PROP = bytes.fromhex("1837466c")
KILL_PROP = bytes.fromhex("1cd2b19d")
AMMO_PROP = bytes.fromhex("77ca96de")
SHOOTER_NAME_PROP = bytes.fromhex("d9133cba")
VICTIM_NAME_PROP = bytes.fromhex("ac190f70")


def _full_form(handle: bytes, prop: bytes, type_byte: int, value: bytes) -> bytes:
    return b"\x23" + handle + b"\x00\x00\x00\x00" + prop + bytes([type_byte]) + value


def _clock(handle: bytes, ms: int) -> bytes:
    return _full_form(handle, CLOCK_PROP, 0x04, ms.to_bytes(4, "little"))


def _shooter_name_record(name: str) -> bytes:
    nb = name.encode()
    return b"\x22" + SHOOTER_NAME_PROP + bytes([len(nb)]) + nb


def _victim_name_record(name: str) -> bytes:
    nb = name.encode()
    return b"\x22" + VICTIM_NAME_PROP + bytes([len(nb)]) + nb


def _kill_event_record(handle: bytes) -> bytes:
    return _full_form(handle, KILL_PROP, 0x04, (0).to_bytes(4, "little"))


def _ammo_event_record(weapon: bytes, mag: int) -> bytes:
    return _full_form(weapon, AMMO_PROP, 0x04, mag.to_bytes(4, "little"))


ALICE_WEAPON = bytes.fromhex("a11ceeee")
ANY_TRACKER = bytes.fromhex("11112222")  # clock-carrier handle only, no player identity needed


def _kill_anchor(shooter: str, victim: str, ms: int, weapon: bytes = ALICE_WEAPON) -> bytes:
    return (
        _clock(ANY_TRACKER, ms)
        + _kill_event_record(weapon)
        + _shooter_name_record(shooter)
        + _victim_name_record(victim)
    )


def test_single_shot_with_no_correlated_hit_is_a_miss():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)  # single-unit decrement -> one real shot
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    (s,) = shots
    assert s.shooter == "alice"
    assert s.shooter_unknown_reason is None
    assert s.time_in_seconds == 99.8
    assert s.hit is None


def test_reload_jump_is_not_a_shot():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 3)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 30)  # reload: big increase, not a shot
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    assert shots == []


def test_decrement_of_exactly_ten_counts_as_one_shot():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 20)  # decrement of exactly 10 - boundary, still kept
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    assert len(shots) == 1


def test_decrement_of_eleven_is_dropped_as_reload_noise():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 19)  # decrement of 11 - just past the boundary
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    assert shots == []


def test_multiple_shots_from_one_burst():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)
        + _clock(ANY_TRACKER, 99700)
        + _ammo_event_record(ALICE_WEAPON, 28)
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    assert len(shots) == 2
    assert [round(s.time_in_seconds, 1) for s in shots] == [99.8, 99.7]
    assert all(s.shooter == "alice" for s in shots)


def test_weapon_with_no_kill_anchor_stays_unknown():
    weapon = bytes.fromhex("deadbeef")
    stream = (
        _clock(ANY_TRACKER, 100000)
        + _ammo_event_record(weapon, 30)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(weapon, 29)
    )
    shots = read_shots(stream, [], strict=True, errors=[])
    (s,) = shots
    assert s.shooter is None
    assert s.shooter_unknown_reason == "no_kill_anchor"
    assert s.hit is None  # never attempted - no shooter to cross-link against


def test_shot_cross_links_to_correlated_hit():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)  # shot lands at ms=99800
    )
    hits = [Hit(
        victim="bob", time="1:39", time_in_seconds=99.8,
        hp_before=100.0, hp_after=76.0, max_hp=100.0, damage=24.0,
        headshot=False, is_kill=False, shooter="alice", shooter_unknown_reason=None,
    )]
    shots = read_shots(stream, hits, strict=True, errors=[])
    (s,) = shots
    assert s.hit is not None
    assert s.hit.victim == "bob"
    assert s.hit.damage == 24.0
    assert s.hit.is_kill is False


def test_shot_outside_tolerance_does_not_cross_link():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)  # shot lands at ms=99800
    )
    hits = [Hit(
        victim="bob", time="1:39", time_in_seconds=99.65,  # 150ms away - outside 100ms tolerance
        hp_before=100.0, hp_after=76.0, max_hp=100.0, damage=24.0,
        headshot=False, is_kill=False, shooter="alice", shooter_unknown_reason=None,
    )]
    shots = read_shots(stream, hits, strict=True, errors=[])
    (s,) = shots
    assert s.hit is None


def test_hit_with_different_shooter_does_not_cross_link():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 99800)
        + _ammo_event_record(ALICE_WEAPON, 29)
    )
    hits = [Hit(
        victim="bob", time="1:39", time_in_seconds=99.8,
        hp_before=100.0, hp_after=76.0, max_hp=100.0, damage=24.0,
        headshot=False, is_kill=False, shooter="someone_totally_different",
        shooter_unknown_reason=None,
    )]
    shots = read_shots(stream, hits, strict=True, errors=[])
    (s,) = shots
    assert s.hit is None


def test_truncated_ammo_record_lenient_records_error_and_continues():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + _clock(ANY_TRACKER, 99900)
        + _ammo_event_record(ALICE_WEAPON, 30)
        + _clock(ANY_TRACKER, 50000)
        + b"\x23" + ALICE_WEAPON + b"\x00\x00\x00\x00" + AMMO_PROP  # type byte missing, at EOF
    )
    errors = []
    shots = read_shots(stream, [], strict=False, errors=errors)
    assert shots == []  # only one real reading recorded - nothing to diff yet
    assert len(errors) == 1
    assert errors[0]["listener"] == "shots"


def test_truncated_ammo_record_raises_strict():
    stream = (
        _kill_anchor("alice", "someone_else", 100000)
        + b"\x23" + ALICE_WEAPON + b"\x00\x00\x00\x00" + AMMO_PROP
    )
    with pytest.raises(StreamError):
        read_shots(stream, [], strict=True, errors=[])


def test_no_clock_entries_raises_unconditionally():
    with pytest.raises(StreamError):
        read_shots(b"\x00" * 50, [], strict=False, errors=[])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_shots.py -v`
Expected: FAIL/ERROR — `ModuleNotFoundError: No module named 'recparser.shots'`

- [ ] **Step 3: Implement `recparser/shots.py`**

```python
"""Shots decoder: one entry per real trigger pull (not just hits), with
millisecond timing and kill-anchored shooter attribution, cross-linked to
hits.py's Hit output when a shot connects. Format authority: session 7 of
docs/research/phase-2-findings.md (the 77ca96de ammo-decrement mechanism)
and docs/specs/2026-07-17-phase-2-shots-decoder-design.md. Research-derived,
NOT a faithful r6-dissect port. Reuses recparser/proplog.py's ammo-burst/
kill-anchor/weapon-shooter-map primitives (originally built for
recparser/hits.py, promoted 2026-07-17 for this reuse) rather than
re-deriving them - a shot's shooter is looked up directly from the weapon
entity that produced it, not via proplog.attribute_shooter's bracketing/
ranking: a shot event's own firing weapon is never ambiguous (unlike a hit,
where which weapon caused it is the unknown), only whether that weapon has
a known owner."""
from dataclasses import dataclass

from .hits import Hit
from .proplog import (
    KILL_MS_TOLERANCE, NO_KILL_ANCHOR, AmmoEvent, ClockTable,
    build_weapon_shooter_map, extract_ammo_bursts, extract_kill_anchors,
    format_time,
)


@dataclass
class ShotHit:
    victim: str
    damage: float | None
    is_kill: bool


@dataclass
class Shot:
    shooter: str | None
    shooter_unknown_reason: str | None
    time: str
    time_in_seconds: float
    hit: ShotHit | None


def _extract_shot_events(bursts: list[list[AmmoEvent]]) -> list[AmmoEvent]:
    """One entry per real trigger pull: a decrease of 1-10 from the previous
    reading in this weapon's chronological event sequence (session 7's
    validated filter, applied as-is - not retuned this slice). Increases and
    larger decreases are reload transitions, dropped. The kept event is the
    LATER reading in each pair - its ms is the shot's timestamp.

    `bursts` (already split on 2500ms gaps by proplog.extract_ammo_bursts,
    for hit/kill bracketing purposes) is flattened back into one
    chronological sequence first: burst-splitting has nothing to do with
    reload detection, so it must not affect which consecutive readings get
    compared here - only the ammo VALUE tells you whether a reload
    happened, not the time gap between readings."""
    events = [ev for burst in bursts for ev in burst]
    return [cur for prev, cur in zip(events, events[1:]) if 1 <= prev.mag - cur.mag <= 10]


def _find_cross_linked_hit(
    shooter: str, ms: int | None, hits_by_shooter: dict[str, list[Hit]],
) -> ShotHit | None:
    if ms is None:
        return None
    for h in hits_by_shooter.get(shooter, []):
        if abs(h.time_in_seconds * 1000 - ms) <= KILL_MS_TOLERANCE:
            return ShotHit(victim=h.victim, damage=h.damage, is_kill=h.is_kill)
    return None


def read_shots(
    stream: bytes, hits: list[Hit], strict: bool, errors: list[dict],
) -> list[Shot]:
    clock = ClockTable(stream)
    kill_anchors = extract_kill_anchors(stream, clock)
    bursts_by_entity = extract_ammo_bursts(stream, clock, strict, errors, "shots")
    weapon_to_shooter = build_weapon_shooter_map(kill_anchors, bursts_by_entity)

    hits_by_shooter: dict[str, list[Hit]] = {}
    for h in hits:
        if h.shooter is not None:
            hits_by_shooter.setdefault(h.shooter, []).append(h)

    shots: list[Shot] = []
    for entity, bursts in bursts_by_entity.items():
        shooter = weapon_to_shooter.get(entity)
        reason = None if shooter is not None else NO_KILL_ANCHOR
        for ev in _extract_shot_events(bursts):
            hit = _find_cross_linked_hit(shooter, ev.ms, hits_by_shooter) if shooter else None
            shots.append(Shot(
                shooter=shooter, shooter_unknown_reason=reason,
                time=format_time(ev.ms),
                time_in_seconds=(ev.ms / 1000) if ev.ms is not None else 0.0,
                hit=hit,
            ))
    return shots
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_shots.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add recparser/shots.py tests/test_shots.py
git commit -m "feat: add shots.py - shot-count decoder with hit cross-linking"
```

---

### Task 3: Wire `shots.py` into `round.py`/`serialize.py`/`combat.py`

**Files:**
- Modify: `recparser/combat.py` (`CombatState` gains a `shots` field)
- Modify: `recparser/round.py` (call `read_shots` after `read_hits`)
- Modify: `recparser/serialize.py` (`_shot_to_dict`, `"shots"` output key)
- Modify: `tests/test_round.py` (one new test)

**Interfaces:**
- Consumes: `recparser.shots.{Shot, read_shots}` (Task 2).

- [ ] **Step 1: Update `recparser/combat.py`**

Change the `TYPE_CHECKING` import block from:

```python
if TYPE_CHECKING:
    from .hits import Hit
```

to:

```python
if TYPE_CHECKING:
    from .hits import Hit
    from .shots import Shot
```

Change the `CombatState` dataclass from:

```python
@dataclass
class CombatState:
    hits: list["Hit"] = field(default_factory=list)
    loadouts: list[Loadout] = field(default_factory=list)
```

to:

```python
@dataclass
class CombatState:
    hits: list["Hit"] = field(default_factory=list)
    shots: list["Shot"] = field(default_factory=list)
    loadouts: list[Loadout] = field(default_factory=list)
```

- [ ] **Step 2: Update `recparser/round.py`**

Change the import line:

```python
from .hits import read_hits
```

to:

```python
from .hits import read_hits
from .shots import read_shots
```

In `parse_round`, change:

```python
    try:
        st.combat.hits = read_hits(stream, st.match_feedback, strict, errors)
    except StreamError as e:
        # read_hits raises unconditionally (regardless of `strict`) when
        # ClockTable finds no round-clock entries at all - nothing in this
        # decoder is resolvable without it, not a per-hit case. That's a
        # deliberate hard-failure inside read_hits (see the design spec), but
        # parse_round's own lenient contract still applies at this boundary:
        # every other decode failure here degrades to an _errors entry in
        # lenient mode rather than crashing the whole round.
        if strict:
            raise
        errors.append({"listener": "hits", "offset": None, "error": str(e)})
        st.combat.hits = []
    derive_round_outcome(st)
```

to:

```python
    try:
        st.combat.hits = read_hits(stream, st.match_feedback, strict, errors)
    except StreamError as e:
        # read_hits raises unconditionally (regardless of `strict`) when
        # ClockTable finds no round-clock entries at all - nothing in this
        # decoder is resolvable without it, not a per-hit case. That's a
        # deliberate hard-failure inside read_hits (see the design spec), but
        # parse_round's own lenient contract still applies at this boundary:
        # every other decode failure here degrades to an _errors entry in
        # lenient mode rather than crashing the whole round.
        if strict:
            raise
        errors.append({"listener": "hits", "offset": None, "error": str(e)})
        st.combat.hits = []
    try:
        st.combat.shots = read_shots(stream, st.combat.hits, strict, errors)
    except StreamError as e:
        # Same unconditional-ClockTable-failure shape as read_hits above.
        if strict:
            raise
        errors.append({"listener": "shots", "offset": None, "error": str(e)})
        st.combat.shots = []
    derive_round_outcome(st)
```

- [ ] **Step 3: Update `recparser/serialize.py`**

Change the import from:

```python
from .combat import Loadout
from .hits import Hit
```

to:

```python
from .combat import Loadout
from .hits import Hit
from .shots import Shot
```

Add `_shot_to_dict` right after `_hit_to_dict`:

```python
def _shot_to_dict(s: Shot) -> dict:
    return {
        "shooter": s.shooter, "shooterUnknownReason": s.shooter_unknown_reason,
        "timeSecs": s.time_in_seconds,
        "hit": ({"victim": s.hit.victim, "damage": s.hit.damage, "isKill": s.hit.is_kill}
                if s.hit is not None else None),
    }
```

In `round_to_dict`, change:

```python
    d["hits"] = [_hit_to_dict(h) for h in st.combat.hits] if st.combat else []
    d["loadouts"] = [_loadout_to_dict(lo) for lo in st.combat.loadouts] if st.combat else []
```

to:

```python
    d["hits"] = [_hit_to_dict(h) for h in st.combat.hits] if st.combat else []
    d["shots"] = [_shot_to_dict(s) for s in st.combat.shots] if st.combat else []
    d["loadouts"] = [_loadout_to_dict(lo) for lo in st.combat.loadouts] if st.combat else []
```

- [ ] **Step 4: Add a test to `tests/test_round.py`**

Right after the existing `test_round_to_dict_includes_hits` function, add:

```python
from recparser.shots import Shot, ShotHit


def test_round_to_dict_includes_shots():
    st = _state()
    st.combat = CombatState(shots=[
        Shot(shooter="alice", shooter_unknown_reason=None, time="0:40",
             time_in_seconds=40.0, hit=ShotHit(victim="bob", damage=24.0, is_kill=False)),
        Shot(shooter=None, shooter_unknown_reason="no_kill_anchor", time="0:41",
             time_in_seconds=41.0, hit=None),
    ])
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["shots"] == [
        {"shooter": "alice", "shooterUnknownReason": None, "timeSecs": 40.0,
         "hit": {"victim": "bob", "damage": 24.0, "isKill": False}},
        {"shooter": None, "shooterUnknownReason": "no_kill_anchor", "timeSecs": 41.0,
         "hit": None},
    ]
```

- [ ] **Step 5: Run the full test suite**

Run: `venv\Scripts\python -m pytest tests/ -v`
Expected: All PASS (previous 194 + Task 2's new tests + this new test). Any
real-file-dependent tests `SKIP` if the sample isn't present on this
machine — that's fine, it is present per `CLAUDE.md`.

- [ ] **Step 6: Commit**

```bash
git add recparser/combat.py recparser/round.py recparser/serialize.py tests/test_round.py
git commit -m "feat: wire shots.py into parse_round, add shots output field"
```

---

### Task 4: Rewrite `eval/compare_r6data.py`'s `compare_shots()`

The existing `compare_shots()` was written speculatively during the
2026-07-14 phase-2 infrastructure work, before any shots research existed —
it scores per-shot `seq`/`yaw`/`pitch` matches, none of which this decoder
emits. Trim it to the per-player shot-*count* comparison only (already
wired into `eval/run_eval_r6data.py`'s `score_round`, contributing to net
agreement as context, not a done-gate — this task doesn't touch that
wiring, only the comparator's internals).

**Files:**
- Modify: `eval/compare_r6data.py`
- Modify: `tests/test_compare_r6data.py`

**Interfaces:**
- Produces: `compare_shots(ours: list[dict], ref: list[dict], idx2name: dict[int, str]) -> tuple[float, float, list[str]]`
  (same signature as before, minus the now-removed `time_tol` parameter —
  it was only used by the deleted seq/aim-matching half).

- [ ] **Step 1: Update the three stale tests in `tests/test_compare_r6data.py`**

Replace `test_shots_per_player_counts_and_seq_alignment`,
`test_shot_count_mismatch_costs`, and
`test_shot_seq_unmatched_costs_one_point_even_when_counts_match` (currently
lines 53-73) with:

```python
def test_shots_per_player_counts_match_full_score():
    ref = [{"playerIndex": 0}, {"playerIndex": 0}]
    ours = [{"shooter": "alice"}, {"shooter": "alice"}]
    p, q, mm = compare_shots(ours, ref, IDX)
    assert p == q and mm == []


def test_shots_per_player_count_mismatch_costs_one_point_per_missing_shot():
    ref = [{"playerIndex": 0}, {"playerIndex": 0}, {"playerIndex": 0}]
    ours = [{"shooter": "alice"}]
    p, q, mm = compare_shots(ours, ref, IDX)
    assert q - p == len(mm) == 2
    assert all("shots count alice" in m for m in mm)


def test_shots_empty_both_sides_scores_one_free_point():
    p, q, mm = compare_shots([], [], IDX)
    assert (p, q, mm) == (1.0, 1.0, [])
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_compare_r6data.py -v`
Expected: The three new tests FAIL against the current `compare_shots`
implementation (`ours[].shooter`/`ref[].playerIndex` keys aren't what the
old seq/yaw/pitch-based half reads).

- [ ] **Step 3: Replace `compare_shots()` in `eval/compare_r6data.py`**

Change:

```python
def compare_shots(ours: list[dict], ref: list[dict], idx2name: dict[int, str],
                  time_tol: float = 0.5) -> tuple[float, float, list[str]]:
    points = possible = 0.0
    mismatches: list[str] = []
    our_counts = Counter(s.get("shooter", "") for s in ours)
    ref_counts = Counter(idx2name.get(s.get("playerIndex"), "?") for s in ref)
    if not ours and not ref:
        return 1.0, 1.0, []
    for name in set(our_counts) | set(ref_counts):
        a, b = our_counts[name], ref_counts[name]
        possible += max(a, b)
        points += min(a, b)
        if a != b:
            mismatches.extend([f"shots count {name}: ours={a} ref={b}"] * abs(a - b))
    our_by_seq = {s.get("seq"): s for s in ours if s.get("seq") is not None}
    for r in ref:
        s = our_by_seq.get(r.get("seq"))
        possible += 1
        if s is None:
            mismatches.append(f"shot seq={r.get('seq')}: unmatched (ref only)")
            continue
        dt = abs(s.get("timeSecs", 0.0) - r.get("timeInSeconds", 0.0))
        aim_ok = (abs(s.get("yaw", 0.0) - r.get("yaw", 0.0)) <= 0.01
                  and abs(s.get("pitch", 0.0) - r.get("pitch", 0.0)) <= 0.01)
        if dt <= time_tol and aim_ok:
            points += 1
        else:
            mismatches.append(f"shot seq={r.get('seq')}: dt={dt:.2f}s aim_ok={aim_ok}")
    return points, possible, mismatches
```

to:

```python
def compare_shots(
    ours: list[dict], ref: list[dict], idx2name: dict[int, str],
) -> tuple[float, float, list[str]]:
    """Per-player shot-COUNT comparison only. The original seq/yaw/pitch
    matching half (removed here) was written speculatively before any shots
    research existed - this decoder emits neither (no seq concept; aim is
    explicitly out of scope, see
    docs/specs/2026-07-17-phase-2-shots-decoder-design.md). Context/sanity-
    check only, not a done-gate: r6data's own shots[] has the same
    completeness gaps already found for hits[] (see r6data-hits-incomplete
    project memory)."""
    points = possible = 0.0
    mismatches: list[str] = []
    our_counts = Counter(s.get("shooter") for s in ours if s.get("shooter"))
    ref_counts = Counter(idx2name.get(s.get("playerIndex"), "?") for s in ref)
    if not ours and not ref:
        return 1.0, 1.0, []
    for name in set(our_counts) | set(ref_counts):
        a, b = our_counts[name], ref_counts[name]
        possible += max(a, b)
        points += min(a, b)
        if a != b:
            mismatches.extend([f"shots count {name}: ours={a} ref={b}"] * abs(a - b))
    return points, possible, mismatches
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_compare_r6data.py tests/test_run_eval_r6data.py -v`
Expected: All PASS. (`tests/test_run_eval_r6data.py` needs no changes — its
fixtures use empty `shots: []` on both sides, which the untouched
`if not ours and not ref: return 1.0, 1.0, []` branch still handles
identically.)

- [ ] **Step 5: Commit**

```bash
git add eval/compare_r6data.py tests/test_compare_r6data.py
git commit -m "refactor: trim compare_shots() to count-only, drop stale seq/yaw/pitch scoring"
```

---

### Task 5: Integration tests against the 3 real footage-verified matches

**Files:**
- Create: append to `tests/test_shots.py`

**Interfaces:**
- Consumes: `recparser.round.parse_round` (existing).

- [ ] **Step 1: Run the decoder against each real match and capture output**

These three matches exist locally per prior sessions' research and the
`hits.py` integration tests already committed in `tests/test_hits.py`:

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
    from collections import Counter
    by_shooter = Counter(s['shooter'] for s in d['shots'] if s['shooter'])
    print('shot counts by shooter:', dict(by_shooter))
    print('total shots:', len(d['shots']), 'unattributed:', sum(1 for s in d['shots'] if s['shooter'] is None))
    print('shots with a cross-linked hit:', sum(1 for s in d['shots'] if s['hit'] is not None))
    print('shots errors:', [e for e in d['_errors'] if e['listener'] == 'shots'])
    print()
"
```

This is real output from the actual decoder, not a guess — it's the input
to the next step.

- [ ] **Step 2: Reconcile the output against the earlier research and the user**

Per the design spec's testing section, this is the actual ground-truth step
for this plan — do not skip it or transcribe old numbers blindly. Two
things to check, in order:

1. **Cross-check against session 7's already-validated numbers** (which
   used a *different* mechanism — the old raw TLV scan, not this
   proplog-based extraction) as a sanity check, not a hard assertion:
   Xquiset's primary weapon showed 80 shots (vs. r6data's 81, expected
   off-by-one boundary effect) and xXnice_NinjaXx's primary showed an exact
   24-vs-24 match, both in Border R01. If Step 1's fresh output is wildly
   different for these two players, investigate before proceeding — a large
   discrepancy would mean the new mechanism disagrees with the old one, not
   just refines it.
2. **Share Step 1's printed output with the user (milanmalhotra)** and ask
   them to confirm: does the per-shooter shot-count breakdown look
   plausible against their memory of these rounds? Do the known per-player
   overcount/undercount patterns from session 7 (e.g. `GodIyWrx`'s
   consistent overcount, `Effectss.`'s inconsistent mismatch) still show up
   in a similar shape? This doesn't need frame-by-frame footage
   re-verification like the hits milestone did (shots have no per-event
   footage-checkable identity the way a specific kill does) — it needs the
   user's sign-off that the aggregate numbers are sane before locking them
   into assertions.

Do not proceed to Step 3 until the user has responded.

- [ ] **Step 3: Write the integration tests using the confirmed values**

Append to `tests/test_shots.py` (fill in the assertion bodies with the
values confirmed in Step 2 — the shape below is fixed, the literal numbers
are not):

```python
import os
from collections import Counter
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


@pytest.mark.skipif(not BORDER.exists(), reason="Border real sample not present")
def test_border_r01_shot_counts_match_confirmed_values():
    d = parse_round(BORDER, strict=False)
    by_shooter = Counter(s["shooter"] for s in d["shots"] if s["shooter"])
    # <fill in from Step 2's user-confirmed values, e.g.:>
    # assert by_shooter["Xquiset"] == <confirmed count>
    # assert by_shooter["xXnice_NinjaXx"] == <confirmed count>


@pytest.mark.skipif(not CALYPSO.exists(), reason="Calypso real sample not present")
def test_calypso_r01_shots_cross_link_to_known_hit():
    d = parse_round(CALYPSO, strict=False)
    # ItzzSpencee's confirmed hit on alvaggs. at 77.967s (from test_hits.py's
    # own footage-verified assertion) should have a corresponding shot with
    # a cross-linked hit at the same timestamp.
    matching = [
        s for s in d["shots"]
        if s["shooter"] == "ItzzSpencee" and s["hit"] is not None
        and s["hit"]["victim"] == "alvaggs." and abs(s["timeSecs"] - 77.967) < 0.15
    ]
    assert len(matching) == 1


@pytest.mark.skipif(not TOWER.exists(), reason="Tower real sample not present")
def test_tower_r01_shots_decode_without_crashing():
    d = parse_round(TOWER, strict=False)
    assert isinstance(d["shots"], list) and len(d["shots"]) > 0
    shot_errors = [e for e in d["_errors"] if e["listener"] == "shots"]
    # <fill in from Step 2's confirmed values if any shots-specific errors
    # are expected for this match, else assert shot_errors == []>
```

- [ ] **Step 4: Run the integration tests**

Run: `venv\Scripts\python -m pytest tests/test_shots.py -v`
Expected: All PASS, including the three new real-file tests (or SKIP if a
given match folder isn't present on the machine running the tests).

- [ ] **Step 5: Commit**

```bash
git add tests/test_shots.py
git commit -m "test: add shot-count integration tests against 3 real matches"
```

---

### Task 6: Docs — changelog, roadmap, findings doc, close issue #8

**Files:**
- Modify: `CHANGELOG.md`
- Modify: `CLAUDE.md` (roadmap status column)
- Modify: `docs/research/phase-2-findings.md`

- [ ] **Step 1: Update `CHANGELOG.md`**

Add a new entry under `## Unreleased`, above the existing "Shots/hits
milestone closed" entry:

```markdown
### Shots decoder shipped: bullet-fired count/timing, shooter attribution (2026-07-17)

- `recparser` now emits a `shots[]` array — one entry per real trigger pull
  (hit or miss), with millisecond timing, kill-anchored shooter attribution,
  and a cross-link to the corresponding `hits[]` entry when a shot connects.
  Closes GitHub issue #8, the last open item of the phase-2 roadmap row.
- Built almost entirely on machinery the hits milestone (2026-07-17) already
  shipped: the ammo-decrement mechanism was validated in session 7
  (2026-07-15, 77.3% exact / 80.2% within ±2 against r6data across 172
  player-rounds), but stalled on weapon-entity→player attribution until the
  hits milestone's kill-anchored map solved it as a side effect. The shared
  ammo-burst/kill-anchor/attribution logic was promoted from
  `recparser/hits.py` into `recparser/proplog.py` as reusable primitives
  rather than duplicated.
- Aim (yaw/pitch) and per-shot weapon identity are explicitly out of scope
  (deferred to phase 3 and GitHub issue #4 respectively).
- Known, accepted limitations carried in from the hits milestone (not new):
  shooter coverage ceiling for players with zero kills (issue #4),
  cross-firefight attribution leak (issue #6), and one weapon/fire-mode
  category's overcount found in session 7 (never root-caused). r6data's own
  `shots[]` has the same completeness gaps already found for `hits[]` — its
  `compare_shots()` eval comparator is trimmed to a per-player count sanity
  check, reported for context, not a done-gate.
```

- [ ] **Step 2: Update `CLAUDE.md`'s roadmap table**

Change:

```markdown
| 2 | Crack shot/hit records (RE vs r6data's stored `hits`) | weapons/loadouts done (incl. gadgets, 2026-07-16); hits decoder done (footage-validated, 2026-07-17, 2 known limitations tracked as issues #6/#7); shots (bullet-fired events) still open |
```

to:

```markdown
| 2 | Crack shot/hit records (RE vs r6data's stored `hits`) | done — weapons/loadouts (incl. gadgets, 2026-07-16), hits (footage-validated, 2026-07-17), and shots (bullet-fired count/timing, 2026-07-17) all shipped; known limitations tracked as issues #4/#6/#7 |
```

- [ ] **Step 3: Add a productionization pointer to `docs/research/phase-2-findings.md`**

Append a short note right after session 10's "Update 2026-07-17:
productionized..." paragraph (the one added when the hits decoder shipped):

```markdown
**Update 2026-07-17 (later): shots decoder shipped.** Session 7's shots
research above was productionized via the normal brainstorm → spec → plan →
subagent-driven TDD cycle on branch `phase-2-shots-decoder` — see
`docs/specs/2026-07-17-phase-2-shots-decoder-design.md` and
`docs/superpowers/plans/2026-07-17-phase-2-shots-decoder.md`. Closes GitHub
issue #8. Reused the hits milestone's kill-anchored weapon→shooter map
directly rather than re-deriving attribution, which is why this shipped as
almost pure reuse instead of new research. This closes the last open item
of the phase-2 roadmap row.
```

- [ ] **Step 4: Commit**

```bash
git add CHANGELOG.md CLAUDE.md docs/research/phase-2-findings.md
git commit -m "docs: close shots milestone in changelog, roadmap, and findings doc"
```

- [ ] **Step 5: Close GitHub issue #8**

Ask the user for confirmation, then (if approved):

```bash
gh issue close 8 --repo milanmalhotra/r6-rec-parser --comment "Shipped: shots[] now emits real trigger-pull count/timing with kill-anchored shooter attribution and hit cross-linking. Issues #4 and #6 remain open as documented, inherited limitations."
```

---

## Out of Scope

- GitHub issue #4 (weapon→player direct bridge) — inherited limitation,
  not re-investigated.
- GitHub issue #6 (cross-firefight attribution leak) — inherited, not
  re-investigated.
- The per-weapon-category overcount from session 7 — documented limitation,
  root cause not chased this slice.
- Aim (yaw/pitch) — phase 3.
- Friendly-fire stat (GitHub issue #2) — this decoder's shooter data is a
  prerequisite, not itself an implementation of that feature.
