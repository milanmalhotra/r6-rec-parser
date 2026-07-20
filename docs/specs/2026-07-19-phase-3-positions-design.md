# Phase 3 — `recparser` Positions: Design

**Date:** 2026-07-19
**Status:** approved design, pre-implementation
**Basis:** `docs/research/phase-3-findings.md` (sessions 1–5, all validated);
research kickoff `docs/specs/2026-07-18-phase-3-positions-research-kickoff.md`.

## Goal

Productionize the phase-3 research into the parser: per-player world-position
traces, sparse yaw, and derived death positions, attributed to roster players,
in the round JSON. This is the "nobody has this right" milestone — r6data's
positions are 4–12 m wrong; ours validated to centimeter level on controlled
recordings and ±0.6 s death alignment on real ranked data.

## v1 scope

**In:** position traces, death positions, yaw (documented as turn-only/sparse).

**Out (deferred, not forgotten):** movement-state decoding (ADS/prone/sprint/
lean-left are proven but crouch and lean-right markers were never found —
shipping a partial state vocabulary invites wrong conclusions), continuous
facing-while-moving, rappel/stair classification, gadget-entity tracking.
The `movement.py` format layer is deliberately reusable so these can land as
increments without re-cracking the stream.

## Output schema

New top-level key in the round dict (r6-dissect has no equivalent; the
differential eval scores only reference keys and is unaffected):

```json
"positions": {
  "players": [
    {
      "username": "GreasyJam",
      "attribution": "binding",
      "trace": [[t, x, y, z], ...],
      "yaw": [[t, deg], ...],
      "death": {"timeSecs": 27.4, "x": 101.3, "y": -71.6, "z": 4.2}
    }
  ]
}
```

- **Time convention:** countdown round-clock seconds, matching
  `matchFeedback[].timeInSeconds` and `hits[].timeSecs`. One clock everywhere.
- **Compact arrays** (`[t, x, y, z]`), coordinates rounded to cm, `t` to ms.
  World meters, same frame as r6data's kill/death coordinates
  (`tools/research/ground_truth/border/points.json`).
- **`yaw`:** degrees from the `b802` quaternion (`2·atan2(qz, qw)`), world
  frame. Sparse — fires only while turning. Relative sweeps are exact
  (validated 88° for a scripted ~90°); the absolute zero-axis convention is
  provisional (open research item) and documented as such.
- **`death`:** victim's last keyframe at-or-before the kill-feed event time;
  `null` for survivors, and `null` (with a lenient error) when no keyframe
  falls within the 2 s tolerance — never a stale guess.
- **`attribution`:** `"binding"` or `"elimination"` — surfaces which
  mechanism attributed the pawn so consumers can weigh confidence.
- **Resampling:** `parse_round(..., sample_hz=None)` and CLI `--sample-hz N`.
  Default is raw keyframes (full fidelity, no interpolation opinions).
  Resampling is linear **within** continuous movement and **holds the last
  position across silent gaps** (keyframes stop while the player is
  stationary; interpolating across a gap would invent a glide that never
  happened). Gap threshold: > 3 ticks of frame-counter advance with no
  keyframe = stationary hold.

## Architecture

Two new modules plus one helper, following the existing decoder pattern
(`read_hits`/`read_shots`: take `(stream, ..., strict, errors)`, degrade to
`_errors` entries in lenient mode, called from `parse_round`).

### `movement.py` — format layer

Pure structure; knows nothing about players. Input: decompressed stream +
the movement-section bounds (post-header offset up to
`ClockTable.region_start`).

1. **Record walker** — `[handle:4][00 00 00 00][len:u32][payload]` records;
   header check is `handle[3] == 0xF0` **only** (handles are dynamic per
   round — session 4). Inter-record tail bytes (~18% of section bytes) are
   skipped via bounded resync: scan forward for the next valid header within
   a cap; strict raises with offset on an unresyncable stretch, lenient
   records and skips.
2. **Tick-group framing** — splits records into groups delimited by the
   14-byte tails; reads each group's **frame counter** (u32, +5/tick, shares
   sequence space with property packet frames). One counter per tick group,
   not per record (session-4 fix). Tolerates delta-0 duplicates and rare
   1–16 hiccups.
3. **Handle classification** — census over FC-UPDATE subtype tags: pawn
   handles = high record count with `b0xx`-family tags; container handles =
   `30xx`-family. Generic; held unchanged at 10-player ranked scale.

```python
@dataclass
class MovementRecord: handle: int; offset: int; payload: memoryview
@dataclass
class TickGroup: frame: int; records: list[MovementRecord]

def walk_movement(stream, start, end, strict, errors) -> list[TickGroup]
def classify_handles(groups) -> HandleCensus  # .pawns, .containers, .counts
```

Out of scope for this module: timestamps, player identity, payload decoding
beyond the subtype tag. Production code is written TDD against synthetic
fixtures — the research scripts (`scratch_rec3_walker2.py`,
`scratch_10p_scale.py`) are the reference, not the source.

### `positions.py` — semantics layer

Public entry point:

```python
def read_positions(stream, header, match_feedback, strict, errors,
                   sample_hz=None) -> list[PlayerPositions]
```

Four stages:

1. **Time bridge.** `proplog.iter_packet_frames()` (new small helper —
   proplog owns the property region) yields packet frames; pairing frame seq
   with the ms-clock property gives a dense `(seq, ms)` table. The bridge is
   **piecewise-linear interpolation through that table — never a linear
   fit** (linear drifted 33 s on variable-fps ranked; session 5). Hazards
   baked in: drop pairs where the clock resets to ~0 after the
   round-deciding kill (they silently skew the mapping; session 4), and
   clamp extrapolation at both ends of the table. Movement frame counters →
   ms → countdown seconds.
2. **Attribution.** Scan the stream head for binding records:
   `[u64 player-id][gap ≤ 8 bytes][pawn handle]` (the ≤8 cap rejects the
   14-byte false-positive shape seen in session 5). Match ids against the
   u64 ids the round's roster lists per player — players have multiple u64
   ids and rosters rotate which one they list (session 4), so a binding id
   may legitimately match no roster id this round. Unmatched pawns: exactly one pawn + one roster player
   left → attribute by **elimination**; otherwise unattributed (lenient:
   `_errors` entry + player omitted from output; strict: raise).
3. **Trace extraction.** Per pawn handle: xyz f32 at tag+0 from
   `b001`/`b801`/`b803`/`bc01` (the four tags are treated as equivalent xyz
   sources; their distinction is unsolved and documented), yaw from `b802`,
   timestamps via the group frame counter through the bridge.
4. **Deaths.** For each kill/death in `match_feedback`, the victim's last
   keyframe at-or-before the event time, subject to the 2 s tolerance
   (research measured ±0.6 s; 2 s is the safety margin).

**Hard-failure boundary** (mirrors `read_hits`'s ClockTable precedent): no
walkable movement section, or no usable `(seq, ms)` table → `StreamError`
regardless of leniency; `parse_round` catches it at the boundary in lenient
mode like the other decoders.

### Integration

- `round.py`: call `read_positions` after shots, same try/except shape;
  thread `sample_hz` through `parse_round`.
- `serialize.py`: `_positions_to_dict` following existing style.
- `cli.py` / `match.py`: `--sample-hz` flag, passed per round.

## Error handling

- Strict: `StreamError` with byte offset at first undecodable structure.
- Lenient: per-pawn granularity — one undecodable pawn produces an
  `_errors` entry, the other nine still ship. Partial traces beat no traces.
- Unknown FC-UPDATE subtype tags inside pawn records are ignored (census
  territory), not errors — consistent with the existing unknown-record
  contract.
- No silent guessing: every derived value (death positions, resampled
  points) has an explicit rule and an explicit null/absence path.

## Testing

**Unit (synthetic bytes, no real .rec content committed):**
- Walker: valid chains, corrupt header, tail skip/resync, resync-cap
  behavior in strict vs lenient.
- Tick groups: +5 deltas, delta-0 duplicates, hiccups, one-tail-per-group.
- Bridge: variable-fps table interpolation, clock-reset filtering, end
  clamping.
- Binding scan: gaps 2–5, ≤8 cap rejection, id-union matching,
  elimination fallback, ambiguous-leftover behavior.
- Keyframe/yaw decode; resampling hold-vs-interpolate semantics; death
  tolerance cutoff.

**Integration (`skipif` when local samples absent, per existing pattern):**
- Session 1 recording: leg geometry (corner 1 ≈ (91.55, −71.65), jog
  ≈ 3.0 m/s), stand-still keyframe silence.
- Session 2 recording: speed-ladder bands.
- Session 4 recording: both rounds attribute cleanly via bindings; victim
  trace stops ≈ 0.2 s before the round-ending kill.
- Session 5 ranked round: 10/10 attributed (9 binding + 1 elimination),
  7/7 kill-feed deaths aligned within ±1 s.

## Eval (closes the phase — measured score, per house rules)

New eval script over **all local matches** (~30 folders + saved GT matches):

| Metric | Definition |
|---|---|
| Attribution rate | % of detected pawns attributed to a roster player |
| Death alignment | % of kill-feed deaths whose victim trace stops within ±1 s |
| Spawn match | % of players whose first trace cluster matches the roster `spawn` field |
| GT fixtures | pass rate of the pre-registered integration assertions |

Composite score goes to `CHANGELOG.md` and the roadmap table in `CLAUDE.md`.

## Bookkeeping

Version bump, CHANGELOG entry, README claims update (positions are the
novel, nobody-else-has-this feature — with the validation story), roadmap
status flip for phase 3.

## Risks / knowns

- Yaw absolute zero-axis is provisional; documented in output docs.
- The four position-tag variants are treated as one xyz source; if a future
  season splits their semantics, the census will surface tag drift.
- Ranked-scale performance: pure-Python walk of a 47 MB stream is proven
  acceptable in research instruments; no optimization work is in scope
  unless the eval run says otherwise.
