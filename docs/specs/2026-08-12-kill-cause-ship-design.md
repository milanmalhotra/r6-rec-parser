# Kill-cause field: ship design

Status: approved 2026-08-12. Branch `research-kill-cause`.
Prerequisite research: `docs/research/kill-cause-findings.md` (phases A + B,
commit ac0af7d). This spec covers only the shipment of the already-decoded
`f86cdd65` cause id. It does not extend the research.

## Goal

Emit, for every kill in the parsed JSON, which weapon, gadget, or ability
caused it - as a raw id always, plus a resolved human-readable name whenever
that name can be established without guessing.

## Non-goals

- Resolving the `70077334926` dual-context anomaly. The distinguishing test
  (down a player with gunfire, no finish, let them bleed out) requires a third
  player, because DBNO only occurs with 2+ players per team and the user will
  not run a 2-stack and deal with friendly fire. Not collectable in the
  current controlled-recording setup; the id ships unnamed.
- Decoding the other tail props (`82d816b6`, `419d9dd7`, `b592028f`,
  `10ec1922`, `0548b241`, `c198de70`, `782e7b50`). Documented research only.
- Cause for `Death`-type records (19 in corpus, environmental). Go's decoder
  returns before the tail for those, and this shipment does not change that.
- Phase C organic re-verification. Tracked as a follow-up issue.

## Decisions

| Question | Decision |
|---|---|
| Output shape | `cause: {name, id}` whenever a cause id decoded; `name` is `null` when unresolved; key omitted when no id |
| Decode scope | `f86cdd65` only |
| Name admission | GT-confirmed ids (three withheld: `70077334926`, `133651070306`, `291437347555` - see cause_names.py's docstring), plus intersection-to-singleton |
| Measured score | New `eval/run_eval_cause.py` |

## Architecture

### 1. Tail walk in `read_match_feedback`

`recparser/events.py:100-129` currently stops reading after the headshot byte
at line 125. It gains a bounded TLV walk immediately after that read, before
the Go dedup check:

```
u.headshot = r.uint8() == 1     # unchanged
u.cause_id = _read_cause_id(r)  # new
```

`_read_cause_id(r) -> int` walks the `[22][hash4][type][value]` chain:

- At most 20 iterations (ceiling, not an expected count - observed chains are
  12-14 props).
- Each iteration requires the literal `0x22` tag byte. Any other byte means
  the chain has ended; stop and return what was found.
- On hash `f86cdd65` with type `08`, return the value.
- Type dispatch is a width lookup, not per-type primitives: a `TLV_WIDTHS`
  dict maps the type byte to its value width (`01` -> 1, `04` -> 4,
  `08` -> 8); the walk reads the type byte, looks up the width, then reads
  `r.bytes(width)` and decodes it little-endian with `int.from_bytes`. An
  unrecognised type byte stops the walk (returning 0) rather than guessing a
  width and desynchronising. (An earlier draft of this section routed type
  `08` through `r.uint64()` and `04` through `r.uint32()` - byte-for-byte
  equivalent, but the shipped dict form is what exists.)
- Returns 0 when the chain contains no `f86cdd65`.

No fixed byte offsets anywhere in the walk. This is deliberate: v0.2.5 fixed a
bug where a hardcoded 105-byte offset (`LOADOUT_BLOCK_OFFSET`) silently
dropped loadout data for every custom-game recording, and a hardcoded counter
constant did the same for real matches. Content anchoring, not offset
arithmetic.

Reading further into the record is safe under the existing dispatch model:
`recparser/round.py:196-204` constructs a fresh `ByteReader(stream, h.offset)`
per scan hit, so no later listener inherits this cursor.

Dedup ordering is not a concern. `docs/research/kill-cause-findings.md:58-59`
establishes that across retransmissions of the same kill only
`b592028f`/`10ec1922`/`0548b241`/`84bcc45b` differ - `f86cdd65` is identical in
every copy - so Go's first-record-wins rule cannot pick a different cause.

### 2. Name table

New `recparser/cause_names.py`:

```
CAUSE_ID_TO_NAME: dict[int, str] = { ... }
```

Consumed as `CAUSE_ID_TO_NAME.get(cause_id)`, the same plain-dict pattern as
`recparser/combat.py:84-97` uses for the weapon and gadget tables. No resolver
function. An id absent from the table resolves to `None`, never a guess - the
contract already stated in `weapon_names.py` and `gadget_names.py`.

The cause id space is its own: `docs/research/kill-cause-findings.md:74-77`
records zero overlap with the loadout GameID space and no consistent
arithmetic relation, so neither existing table can be reused.

### 3. Table derivation

The table is generated, not hand-written, by a committed tool
`tools/research/derive_cause_names.py`. For each cause id observed in the
corpus:

1. Collect every kill attributed to that id. "Appearance" throughout means a
   deduped kill, using the same file + killer + victim dedup key the research
   used, so retransmissions do not inflate sample counts.
2. For each such kill, take the set of resolved loadout item names belonging
   to the killer (weapons and gadgets, `None` slots excluded).
3. Intersect those sets across all appearances.
4. Admit the id iff the intersection is exactly one name, AND the id clears the
   sample floor: 3 or more appearances, or 2 or more distinct killers. (The
   floor exists to reject a single-appearance id whose killer happened to have
   only one resolvable loadout item, which would otherwise pass step 3
   trivially.)
5. Admit the ground-truth-confirmed ids from
   `docs/research/kill-cause-findings.md:99-112` unconditionally, with one
   documented exception: `70077334926` is withheld. It is GT-confirmed as the
   Fuze cluster charge, but 8 organic kills by operators who cannot use
   cluster charges carry the same id, so a single name would be wrong for most
   of its appearances. GT confirms what it means in one context, not that the
   name generalises. The 12 GT rounds cover 10 distinct ids; 7 were admitted
   here at seed time, 1 withheld as the known two-context anomaly
   (`70077334926`), and 2 left unnamed pending verification of their exact
   name strings (133651070306, 291437347555).

Intersection, not plurality voting. This mirrors the single-leftover
elimination already trusted for `OPERATOR_GADGET_IDS` - safe by construction
rather than statistical - and every known contamination case fails to `None`
instead of to a wrong name:

| Case | Behaviour |
|---|---|
| SMG-12 id, 64 kills, many operators | intersection `{SMG-12}` -> admitted |
| IQ's AR33 id (her primary decodes `None` corpus-wide) | intersection retains CLAYMORE and her secondary -> rejected, no CLAYMORE mislabel |
| `70077334926`, 9 kills, unrelated loadouts | intersection empty -> rejected |
| Picked-up weapon (gun absent from killer's own loadout) | pollutes the intersection -> rejected |

The tool prints the rejected ids with their reason, so the unnamed set is
auditable rather than invisible.

### 4. Output

`MatchUpdate` (`recparser/events.py:16-24`) gains `cause_id: int = 0`.

`_update_to_dict` (`recparser/serialize.py:42-54`) emits a `cause` object in
the same `{"name", "id"}` shape it already uses for `operator`:

- `cause_id == 0`: key omitted entirely.
- id present, name resolved: `"cause": {"name": "PDW9", "id": 44316587837}`
- id present, name unresolved: `"cause": {"name": null, "id": 70077334926}`

## Error handling

Cause is strictly additive. It may be absent; it must never be destructive.

The failure mode to prevent is worse than "lose one kill". The kill event is
appended at `events.py:129`, after the headshot read, so an exception from the
tail walk means that kill is never recorded. But `round.py:196-205` catches
`EndOfStream` from a listener with a bare `break`, which abandons every
remaining scan hit for the round - so one truncated kill-record tail would
silently stop decoding all later events in that round (kills, defuser plants,
operator swaps), not just the kill it happened on. A non-EOF `StreamError`
would instead be logged as a listener error at `round.py:204`, or raise in
strict mode.

(Corrected 2026-08-12 during implementation: this section originally described
only the listener-error path and understated the blast radius.)

Therefore the walk is wrapped to catch `StreamError` (of which `EndOfStream`
is a subclass), yielding `cause_id = 0` with the kill still appended carrying
exactly the fields it carries today. Catching `StreamError` is complete
rather than partial: every read in the walk goes through `ByteReader`, whose
only failure mode is `StreamError`. And it is deliberately narrower than a
bare `except Exception`, so a real bug in the walk surfaces instead of being
masked as a missing cause.

A missing cause is not an error in strict or lenient mode. It is an unknown,
not a silent guess, so it does not violate the "parsers must not guess
silently" rule: nothing is fabricated, and the absence is visible as an
omitted key.

## Testing

All unit fixtures are synthetic bytes built in test code. No `.rec` files, no
decompressed streams.

`tests/test_events_killfeed.py`'s `kill_bytes` helper (lines 13-23) already
ends with `+ b"pad"`. `p` is `0x70`, not `0x22`, so the walk stops on its first
iteration and returns 0 - all seven existing killfeed tests remain
byte-identical and passing. The helper gains an optional `tail=` parameter
defaulting to today's value so existing callers are untouched.

New cases:

1. `f86cdd65` found when first in the chain.
2. `f86cdd65` found when preceded by other props of types 01 and 04.
3. Walk stops at a non-`0x22` tag without consuming the rest of the stream.
4. Chain present but no `f86cdd65` -> `cause_id == 0`, kill still appended.
5. Stream truncated mid-walk -> `cause_id == 0`, kill still appended.
6. Prop-count ceiling honoured against a pathological all-`0x22` stream.
7. Go dedup rule still keeps the first record.
8. Serializer omits `cause` at id 0.
9. Serializer emits `{"name": null, "id": N}` for a known-but-unnamed id.
10. `cause_names.py`: each of the 7 admitted GT ids resolves to its GT name;
    `70077334926` resolves to `None`.

Integration: assert all 12 controlled-match causes from match
`73e7454c-633a-4c08-8711-a21a101d9b62`, `skipif` the sample is absent -
the pattern used by `tests/test_positions_integration.py`. The expected
round-to-cause mapping is committed as a small JSON; the `.rec` is not.

## Eval

New `eval/run_eval_cause.py`, alongside the three existing runners, reporting:

- cause-id extraction rate: share of `Kill` events with a non-zero cause id.
- name-resolution rate: share of kills whose cause id resolves to a name.
- GT match: the 12 controlled causes, when the sample is present.

Figures are measured at implementation, not predicted here.

`eval/run_eval.py` is re-run to confirm the differential score has not moved
from its measured baseline of 96.71% (2849/2946 across the 14 reference
matches that still exist locally; the older 100.0% figure predates two
intentional divergences from the frozen reference, tracked in issue #21).
The score should not move by construction - `eval/compare.py:19-27`'s
`_feed_multiset` projects each feedback entry onto exactly
`(name, username, target, headshot)` and ignores every other key, so a new
`cause` key cannot move the score - but this is verified by measurement, not
assumed.

## Versioning and docs

- `PARSER_VERSION` 0.2.6 -> 0.2.7 in `recparser/__init__.py:1`. Mandatory:
  Siege Coach gates replay re-ingestion on this string changing.
- `CHANGELOG.md`: new version entry carrying the measured eval numbers.
- `docs/research/kill-cause-findings.md`: a "shipped" section recording what
  went out and, explicitly, what did not.
- `CLAUDE.md`: note the cause field on the phase-2 roadmap row.
- New GitHub issue on `r6-rec-parser` for the residue: the `70077334926`
  anomaly with its third-player blocker recorded, the retransmission-mutating
  props, the two 50/50 enums (`c198de70`, `782e7b50`), `Death`-record
  environmental causes, and phase C organic re-verification.

## Risks

| Risk | Mitigation |
|---|---|
| Tail walk breaks an existing kill event | Exception-wrapped, `cause_id = 0` fallback, dedicated test (case 5), differential eval re-measured |
| A wrong name ships | Intersection rule; every known contamination case fails to `None`; GT ids hand-verified |
| Walk runs into the next record | `0x22` tag required per iteration plus a 20-prop ceiling |
| Custom-game divergence makes GT unrepresentative | GT covers cause ids only, which are corpus-stable; phase C tracked as follow-up, not silently assumed done |
