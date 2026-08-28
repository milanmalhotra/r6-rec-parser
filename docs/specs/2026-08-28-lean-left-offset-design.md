# Lean-Left: Productionizing the Camera-Lean Signal

**Date:** 2026-08-28
**Status:** Approved (design); implementation plan to follow
**Tracking:** issue #43
**Consumer:** Siege Coach's first-person replay camera. Their investigation
(Siege-Coach#353, epic #130) found a consistent 0.5-2.1 m horizontal offset
between a killer's trace root and the true shot origin on several real hits,
too large to be noise, and traced it to an undecoded lean/camera-lateral
signal.

## Goal

Tell the consumer, per tick, whether a player is holding a left lean, so
their first-person camera math can apply the correct lateral shift instead
of rendering the aim origin at the trace root.

Out of scope: lean-right (still parked, see below), a numeric lateral
offset in meters (the underlying signal is a two-state rotation marker, not
a stored distance - see "What this is not" below), crouch and prone
posture (separate, undecoded).

## The signal

`docs/research/phase-3-findings.md` session 2 first found this in 2026-07;
session 12 (2026-08-28) re-derived it independently, since session 2's
result was never saved as a script and had not been re-verified since. Full
derivation, including a false start and its root cause, is in session 12.
Summary of what is confirmed:

A 4-float, quaternion-shaped block sits roughly 15 to 87 bytes after each
per-tick `BMA` bone-record hit (tag `020070889858`, the same per-tick
heartbeat used elsewhere for the movement-section time bridge). It holds a
stable baseline value while the player is centered or leaning right, ramps
smoothly (about 1 second) to a different stable value throughout a left
lean, and ramps back on release. One component, `BMA` offset + 30, cleanly
separates the two states: `|value| > 0.40` is leaning left, `<= 0.40` is
not. (Apparent mid-hold sign flips are the quaternion double-cover property
- `q` and `-q` are the same rotation - not a third state; the absolute
value already collapses this.)

**Confirmed:** the detector, filtered to holds of at least 900 ms (holds
under that are ordinary camera-motion noise, not a real lean - see below),
matches all 3 logged lean-left windows in the one controlled recording
checked (`Match-2026-07-19_14-24-49-8216`), with zero false positives
anywhere else in that same recording's ~4.5 minutes of walking, sprinting,
ADS, strafing, crouching and prone movement.

**Not yet confirmed:** whether the same offset and thresholds hold for
other operators, weapons, and record shapes. This recording is Vigil, one
weapon, one player. Validating that (or finding the offset needs to be
generalized, the way `f014`-family records generalize by their low byte
rather than an absolute value) is implementation work, covered under
Testing below.

### Why a duration filter, not a raw per-tick flag

The raw threshold crossing, scanned unfiltered across the entire recording,
fires 85 times but only 3 are sustained (over 900 ms); the other 82 are
under 500 ms, scattered through ordinary walking, sprinting, strafing and
crouching elsewhere in the file - momentary quaternion excursions from
normal camera motion, not lean holds. A raw per-tick flag would therefore
flicker `true` outside of any real lean. The filter is a minimum-hold
duration: a run of consecutive `true` ticks only counts once it has lasted
`MIN_HOLD_MS`. This matches how a player actually leans (a held pose, never
a single-tick flick) and cleanly separated every real hold from every blip
in the one recording checked.

### What this is not

Session 2's research prose described this as "~0.5 m lateral," but that was
a geometric approximation, not a value read directly from the file. The
decoded field is a rotation quaternion, not a linear translation; converting
it to a real lateral distance in meters would require a camera pivot point
and arm-length assumption that has not been derived or validated. Shipping
a fabricated meters value would be exactly the kind of guess this project's
decodability rule exists to prevent. This spec ships the honestly-decodable
thing: a boolean.

## Output contract

New field on each `positions.players[]` entry:

| field | type | value |
|---|---|---|
| `leanLeft` | list of `[t, bool]` | dense per-tick keyframes while a value can be read, `true` for a confirmed sustained left-lean hold (>= `MIN_HOLD_MS`), `false` otherwise. Empty list if this player's body handle was never resolved. |

Sampling is dense (fires on every `BMA` heartbeat tick this player's record
is present for), unlike the existing sparse `trace`/`yaw` fields, because
the underlying signal itself only updates on that per-tick heartbeat and a
consumer smoothing a camera transition needs the intermediate ticks, not
just state-change events. Following `trace`'s existing convention: `t` is
countdown seconds, list is chronological.

**`leanLeft` says nothing about lean-right or center.** A `false` tick means
"not confirmed leaning left" - it covers both a genuinely centered player
and a player leaning right, which look identical in this data today. The
field name and its docstring in `serialize.py` must make this explicit; a
consumer that reads `false` as "confirmed centered" will misrender every
lean-right the same way this bug started.

**`PARSER_VERSION` bump required.** New field, additive, no existing field
changes: a minor bump follows Part 1/Part 2 shotRays precedent for a new
consumer-facing contract.

## Architecture

`recparser/positions.py`:

1. A new constant module, or additions to the existing bone/movement
   constants: `BMA` tag, `LEAN_LEFT_OFFSET`, `LEAN_LEFT_THRESHOLD`,
   `LEAN_LEFT_MIN_HOLD_MS`, named and documented the way `rays.py` names
   its constants.
2. `extract_lean(stream, groups, pawns) -> dict[bytes, list]`: walks
   `groups` once (can share the walk `extract_traces` already does, or run
   alongside it in `read_positions`), for each pawn's records locates the
   `BMA` tag within the record (offset varies by record length, so this is
   found fresh per record, not assumed fixed - `scratch_lean_hunt.py`
   already does this), reads the float at `bma_offset + LEAN_LEFT_OFFSET`,
   and buffers `(ms, abs(value) > THRESHOLD)` per tick.
3. A per-pawn hold-duration pass converts the raw per-tick booleans into
   the filtered `leanLeft` list: a run of consecutive `true` ticks is
   rewritten `true` only once it reaches `LEAN_LEFT_MIN_HOLD_MS`; shorter
   runs are rewritten `false`. (Streams are in descending-time order like
   the rest of positions.py; the pass can run once, single direction.)
4. `PlayerPositions` gains a `lean_left: list` field, defaulting to `[]`.
5. `serialize.py`'s player-position dict gains `leanLeft`, with a docstring
   spelling out the center/lean-right ambiguity above.

## Gates

Both existing gates must stay green with no floor lowered and no violation
count raised.

The invariants eval gains:

- Tier 1 (zero tolerance): `leanLeft` keyframes are chronological (matching
  `trace`); every value is a real bool; a `true` keyframe never appears
  without at least `LEAN_LEFT_MIN_HOLD_MS` of prior `true` ticks behind it
  (the filter actually held).
- Tier 2: no new floor is proposed yet. This needs a measured baseline
  across the pinned corpus, set from implementation's first green run once
  the generalization question below is answered, the same as every other
  Tier 2 metric here.

**Prerequisite:** `Match-2026-07-19_14-24-49-8216` (session 2's recording,
already backed up to `Saved GT Matches` per the roadmap) is the ground-truth
corpus for this feature. Its written action log lives in
`tools/research/scratch_lean_hunt.py`'s `ACTIONS` list; the implementation's
tests should reuse it rather than re-transcribe it.

## Testing

- Synthetic builders: a per-tick record with the `BMA` tag and controllable
  float at the lean offset, extended from the existing movement-record test
  builders. Unit tests: a value above threshold sustained past
  `MIN_HOLD_MS` reads `true`; a blip under the hold minimum reads `false`;
  the ramp-in period before the hold threshold is reached reads `false`;
  double-cover sign flip mid-hold does not break the hold (both signs
  count as the same state).
- Integration test on `Match-2026-07-19_14-24-49-8216`, `skipif` absent:
  the 3 filtered holds match the logged windows within the same tolerance
  the existing frame-counter-bridge validation already uses (~1-2 s).
- **Before shipping broadly:** run the detector (unfiltered raw crossing
  rate, not just the filtered holds) over the wider pinned corpus and
  confirm the false-positive rate stays low outside any known lean context.
  This recording is one player, one weapon, one operator; if the offset or
  threshold needs to shift for other record shapes, that is real
  implementation work, not a formality - do not assume it generalizes
  silently.

## Recorded, not built

Written into `docs/research/phase-3-findings.md` as session 12:

- Lean-right: re-checked with a materially more thorough method than
  session 2 (full-record byte/float32 differential scan, both the body
  handle and the one weapon-adjacent handle). Still nothing found. Next
  real avenue is a controlled recording targeting lean-right specifically,
  or a full-stream handle sweep beyond the two checked here.
- A numeric lateral-offset-in-meters field, pending a validated camera
  pivot/geometry model to convert the quaternion into a real distance.

## Changelog and roadmap

`CHANGELOG.md` gets an entry once shipped; the `CLAUDE.md` roadmap row for
phase 3 ("movement states deferred") gets updated to record lean-left as
shipped and lean-right as the remaining open item.
