# Phase 2 design — hit-sequence decoder (2026-07-15)

Scoped slice of the approved `docs/specs/2026-07-14-phase-2-hits-shots-weapons-design.md`:
productionize the hit-sequence finding from research sessions 2-5
(`docs/research/phase-2-findings.md`) into an actual `recparser` decoder. This
is narrower than that spec's full `hits` schema — only what's actually cracked
at scale ships now; `damage`/`hpAfter`/`isDBNO` remain future work.

## Why this slice, not the full spec schema

The 2026-07-14 spec sketches a `hits` array with `damage`, `hpAfter`, `isKill`,
`isDBNO`. Of those, only `isKill` is derivable today. What's actually confirmed
at scale (session 4, 481 kills / 183 multi-hit kills across the full 69-round
GT set):

- **Hit count per kill** — the raw stream emits one `match_feedback`
  (`5934e58b04`) + kill-indicator (`22d9133cba`) record *per bullet hit*
  landed by a shooter on a victim, not one record per kill. `events.py`'s
  existing `read_match_feedback` already knows this (`events.py:120-122`'s
  "Go dedup rule" comment) but silently discards every occurrence after the
  first — faithful to r6-dissect, since r6-dissect never resolved these as
  distinct hits either.
- **`0x41B24805`** (u32, in the kill TLV chain following the already-decoded
  headshot byte) — hit-sequence number, `0, 1, ..., N-1` for an N-hit kill.
  183/183 exact matches.
- **`0x8F0292B5`** (u8) — "is this hit not the first one," `0,1,1,...`.
  183/183 exact matches. Fully redundant with `hit_number > 0`.
- **Per-hit headshot** — `events.py:119` already reads a headshot byte on
  *every* raw occurrence, today discarded along with the rest of the
  duplicate record.
- **Per-hit timing** — each raw occurrence fires at a distinct point in the
  event stream, so the round clock (`RoundState.time`) at that offset is a
  real per-bullet timestamp, not a fabricated one (contrast r6data, whose
  `hits[]` timestamps and damage/hpAfter/isDBNO fields are a fixed constant
  template — see project memory `r6data-hits-incomplete`).

`damage`/`hpAfter`/`isDBNO` are explicitly NOT emitted this round — no cracked
field maps to them yet, and per the same memory, r6data cannot be used to
validate them even once a candidate is found (it fabricates those fields).
Emitting placeholders would misrepresent confidence we don't have.

`0x5BC4BC84` (unresolved per session 5, three hypotheses falsified) is not
part of this decoder at all.

## Module & data model

New module `recparser/combat.py`, following the provenance split already
established in the 2026-07-14 spec: `events.py` stays a faithful r6-dissect
port; research-derived decoders live separately and cite
`docs/research/phase-2-findings.md` as their format authority.

```python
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

`CombatState` holds only `hits` for now — not the full hits/shots/loadouts
shape the 2026-07-14 spec sketched, since shots and loadouts aren't part of
this slice and unused placeholder lists are scaffolding this project's
conventions (CLAUDE.md) rule out. It gets extended when those milestones land.

`RoundState` (in `events.py`) gains one field: `combat: CombatState =
field(default_factory=CombatState)`.

## Decoding approach

A new listener, `read_hits`, registered as a **second** `PATTERNS` entry in
`round.py` on the *same* signature bytes as `match_feedback`
(`5934e58b04`) — `scan()` already supports multiple listeners per signature
(each gets its own `Hit` scan entry and independent `ByteReader`; no changes
needed to `scan.py`). `read_hits` is fully independent of
`read_match_feedback`: it does not dedup, so every raw occurrence becomes an
entry.

Parsing: re-walk the same leading fields `read_match_feedback` already
validates (size==0 kill branch, kill indicator, shooter/victim strings, skip
to headshot byte) — duplicating that much of the leading-field parse is
correct here, not a reuse violation, since the two listeners must independently
decide whether to keep the record (one dedups, one doesn't) and diverging
after headshot needs its own reader position. Immediately after the headshot
byte, forward-parse the TLV chain: `[0x22 or 0x23][hash u32][type
byte][value]` repeating (type `0x01`=u8/`0x04`=u32/`0x08`=u64, per the
findings doc), stopping when the next byte isn't a valid marker. Pull out
`0x41B24805` (hit_number). Decode `0x8F0292B5` too, but only to assert
`(mystery_flag == 1) == (hit_number > 0)` in tests as an internal
cross-check — never emit it, since it's redundant with `hit_number`.

`is_kill` is a post-parse derivation (new step in `round.py`, same shape as
the existing `derive_round_outcome`): group `st.combat.hits` by
`(shooter, victim)`, mark the max-`hit_number` entry in each group `True`.
This is a logical inference grounded in the existing (already
footage-verified) kill feed knowing a Kill event happened for that pair — not
a guess about an undecoded field.

## Output schema

`round_to_dict` (in `serialize.py`) gains one new top-level key, additive only
— existing phase-1 keys are untouched and the phase-1 comparator
(`eval/compare.py`) reads specific keys, not full-dict equality, so this can't
regress the 100%-parity eval:

```json
"hits": [
  {"shooter": "refrag..", "victim": "marshmei", "hitNumber": 0,
   "timeSecs": 39.12, "headshot": false, "isKill": false},
  {"shooter": "refrag..", "victim": "marshmei", "hitNumber": 1,
   "timeSecs": 39.40, "headshot": false, "isKill": true}
]
```

## Verification

**Not scored against r6data this round.** `eval/compare_r6data.py`'s existing
`compare_hits()` stub keys on `damage`/`isDBNO`, which the project memory
`r6data-hits-incomplete` already established are fabricated (flat 95/100
constant template, zero real variance across 143 kills) — and r6data's
`hits[]` is separately missing most real kills (3/9 in the one
footage-verified round checked so far). Wiring this decoder into that
comparator now would either silently pass on fabricated fields or produce a
flood of false "extra" mismatches for every real hit r6data doesn't have.
Instead:

- **Unit tests**: synthetic byte fixtures in the style of
  `tests/test_events_killfeed.py`'s `kill_bytes()`, extended with real TLV
  chain bytes after the headshot byte. Cover: single hit, multi-hit
  accumulation (2 and 3 occurrences), truncated TLV chain (lenient error vs
  strict raise per the existing error contract), unknown type byte.
- **Integration test**: against the real Border match sample (`skipif`
  absent, matching existing convention), assert the exact hit counts for the
  4 kills footage-verified in research session 2 — `refrag..→marshmei`=2,
  `refrag..→Bart12431`=2, `Effectss.→DMAN.S2`=3,
  `JUICEBOX3910→WonderWaffles16`=1 — and that the last hit in each sequence
  has `isKill: true`.
- **Findings doc update**: add a note to
  `docs/research/phase-2-findings.md` flagging that `compare_hits()` needs
  rework (narrower key, or drop entirely in favor of footage-based
  verification) before it can meaningfully score any future hits work, so the
  gap identified here stays visible rather than silently forgotten.
- **New footage verification, if needed.** The integration test above only
  re-checks the 4 kills already footage-verified in research session 2 — it
  doesn't re-watch anything. If implementation surfaces a discrepancy or an
  edge case those 4 kills don't cover (e.g. a different round's hit count
  looks wrong, or a pattern the existing 4-kill sample can't disambiguate),
  the same standing practice from sessions 2 and 5 applies: ask the user to
  check the real in-game replay rather than guess or trust r6data. Don't
  treat the 4 pre-verified kills as sufficient license to wave through new
  ambiguities that come up while building this.

## Testing & workflow

Same as the parent 2026-07-14 spec: TDD, subagent-driven, `phase-2` branch
(standing commit exception during plan execution), no `.rec` bytes or
decompressed streams committed. This slice does not end phase 2 or trigger a
version bump on its own — it's one productionized layer within the existing
hits milestone; the milestone's own scored-run/version-bump gate stays with
the parent spec until enough of the hits schema lands to make an r6data (or
footage-based) score meaningful.

## Out of scope (this slice)

- `damage`, `hpAfter`, `isDBNO` fields — not cracked.
- `0x5BC4BC84` — unresolved, deprioritized per session 5.
- Shots, loadouts/weapons — separate milestones per the parent spec.
- DBNO-without-a-kill signature check — session 5's other open item, not
  addressed here (would need a footage-verified downed-but-revived round,
  which isn't flagged in the GT set yet).
- Any change to `events.py`'s existing `read_match_feedback` dedup behavior —
  it stays exactly as-is (faithful r6-dissect parity); the new decoder is
  fully separate and additive.
