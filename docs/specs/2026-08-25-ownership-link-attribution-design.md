# Ownership-Link Shooter Attribution for shotRays

**Date:** 2026-08-25
**Status:** Approved (design); implementation plan to follow
**Tracking:** issue #28 (shooter ownership). Builds on the shotRays decoder
(issue #39, shipped 0.3.0) and findings session 5.
**Consumer:** Siege Coach reads `shotRays[].shooter`. This change improves that
field's coverage and correctness; it does not rename or remove any field, and it
adds one enum value to `attribution` and one to `shooterUnknownReason`. The Siege
Coach side (siege-coach-49) must be told before it lands, per the standing request,
because `PARSER_VERSION` bumps.

## Goal

Name each bullet's shooter from the file's own weapon-to-pawn ownership link,
falling back to the existing geometric attribution only when the link cannot name
the shooter. This replaces a probabilistic origin-proximity guess with an exact
decode for the bullets the link covers, and it names shooters on pawns the
geometric path leaves blank.

Out of scope, tracked separately: pawn-to-player naming coverage (issue #37), and
using the link for `hits[]` or `shots[]` attribution (issue #28's accuracy metric).
Those stay as they are.

## What the link is, as confirmed in session 5

Each ray channel (a weapon entity, tag `607385fe 38010100`) also owns a record in
the `607385fe f014` family (sub-tags `f0140101`, `f0140001`, `f0140102` observed).
That record is owned by the ray-item channel handle itself, so its movement handle
equals the handle the bullets are keyed by, and it carries the pawn handle repeated
twice in the payload (at +12 and +50 in the 146 and 175 byte forms, +16 and +54 in
the 196 byte form). The decode keys by the record's own handle and takes the pawn as
the handle that appears at least twice, which is offset-independent and covers every
sub-tag form. The earlier fixed `+20` reading matched only ranked, where the channel
and the entity at +20 happen to be the same handle; on the Oregon solo round the
f0140101 record names the secondary weapon entity, and the firing weapon's own
record is `f0140001`.

Extracting (ray handle, pawn handle) pairs from every such record and taking the
majority pawn per ray handle gives a unique map from ray handles to pawns. Confirmed
across 14 matches (Border custom sample, the GT corpus, two MatchReplay setups):
every ray handle received a pawn, all pawns covered in 13 of 14 (the exception is a
player who fired no ray-emitting weapon), the offset stable, and internally
consistent (two ray handles sharing a pawn agree on the geometric shooter in every
case tested). Against the shipped geometric attribution it agrees on every ray
handle where geometry is confident.

The pawn-to-player step already exists: `positions.attribute_pawns` maps a pawn
handle to a `header.players` index (a username). Its coverage is the known limit
(issue #37); where it does not name a pawn, the link cannot name the shooter and we
fall back to geometry.

## Design

### The link map

New function in `recparser/rays.py`:

```
def build_ownership_map(stream, groups) -> tuple[dict[bytes, bytes], LinkCensus]
```

Walk the same tick groups `read_rays` already has. For each record whose payload
begins `607385fe` and whose sub-tag (payload +4..+8) is `f0140101`, read the pawn
handle at the fixed offset and the ray entity handle at its fixed offset, guarding
the payload length. Accumulate a majority vote of pawn per ray handle (the vote
guards against the occasional off-form record). Return the resolved
`ray_handle -> pawn_handle` map and a census (records seen, ray handles mapped,
pawns covered, and how many records were the expected 175-byte form versus other
lengths). A ray handle with no record is absent from the map, not guessed.

Offsets are named constants with the session-5 values; the sub-tag `f0140101` and
the ray-entity and pawn offsets are the decode, recorded in the findings doc.
Unknown or short records are census entries, not errors, consistent with the
project's no-silent-guessing rule (an over-short payload that cannot hold the
handles is skipped and counted).

### Pawn to username

`read_rays` needs the pawn-to-username map that `read_positions` builds internally.
Rather than recompute attribution, `round.py` passes the already-attributed
`positions` result into `read_rays`, and a small helper resolves each `PlayerPositions`
back to its pawn handle. Two options, decided in the plan:

- Preferred: `read_positions` returns its `pawn_handle -> username` map (or attaches
  the pawn handle to each `PlayerPositions`), and `round.py` hands it to `read_rays`.
  This avoids a second attribution pass and keeps one source of truth.
- Fallback if that return-shape change is too invasive: `read_rays` recomputes the
  pawn-to-username attribution from `header` and the groups. Costs a second
  `attribute_pawns` call; no new decode.

The plan picks one after reading `read_positions`; the preferred option is the
intent.

### Attribution in read_rays

For each bullet, in order:

1. Link path: look up the bullet's ray handle in the ownership map to get a pawn,
   then the pawn-to-username map to get a shooter. If both resolve, the shooter is
   that username and `attribution` is `"handle"`.
2. Geometric fallback: if the ownership map or the pawn-to-username map does not
   resolve, run the existing `attribute_bullet` geometric method unchanged.
   `attribution` is `"geometric"`, `shooterUnknownReason` as today.

`attribution` gains the value `"handle"` alongside `"geometric"`. When the link
resolves a pawn but pawn-to-username does not (issue #37), that is not a silent
geometric fallback with no explanation: the fallback still runs, and if geometry
also fails, `shooterUnknownReason` takes a new value `"unnamed_owner"` so the output
distinguishes "the file linked a pawn we could not name" from "no trace matched".
The three reasons are then `"no_trace_match"`, `"ambiguous_origin"`, `"unnamed_owner"`.

The link is authoritative when it resolves: it is an exact decode, so it is not
cross-checked against or overridden by geometry per bullet. Disagreements between
the two on confident bullets were zero in session 5; if a future round shows one,
the invariants eval below will surface it as a divergence to investigate, not
silently prefer one.

### Census and output

`_census.shotRays` gains a `linkCensus` block (records, mapped handles, covered
pawns, form-length histogram) and a per-round count of bullets attributed by each
method (`attributedByHandle`, `attributedByGeometry`, `unattributed`). The `shotRays`
entry shape is unchanged except that `attribution` may now be `"handle"` and
`shooterUnknownReason` may be `"unnamed_owner"`.

## Gates

- `PARSER_VERSION` to 0.3.1 (output values change: some `shooter` fields populate
  that were null, and `attribution` gains a value). A new enum value in an existing
  field is a minor bump.
- Invariants eval:
  - Tier 1 (zero tolerance): every `attribution` is one of `"handle"`, `"geometric"`;
    every `shooterUnknownReason` is one of the three allowed values or null; a ray
    with `attribution == "handle"` has a non-null shooter; the link map is a function
    (each ray handle maps to at most one pawn after the majority vote).
  - Tier 2 floor: `rayAttribution` (share of rays with a non-null shooter) must not
    fall, and is expected to rise; the plan re-seeds it upward from the measured run.
    A new metric `rayHandleShare` (share of attributed rays resolved by the link, not
    geometry) is seeded from the measured run.
- Parity harness unchanged (this does not touch the ported subset).
- Ground truth: the Oregon solo rounds still attribute every bullet to the recorder
  (now via the link where naming succeeds, else geometry); bullet counts unchanged.

## Testing

- Synthetic-bytes builder for an `f0140101` ownership record (the 175-byte form and
  a short off-form that must be skipped and counted), following the existing test
  builders. No `.rec` bytes committed.
- Unit tests: the ownership map resolves a unique pawn per ray handle; the majority
  vote drops an off-form outlier; a ray handle with no record is absent, not guessed;
  `read_rays` prefers the link when both maps resolve (`attribution == "handle"`),
  falls back to geometry when the pawn is unnamed (`unnamed_owner` when geometry
  also fails), and is unchanged when there is no ownership record at all.
- Integration on the Oregon rounds (recorder attribution holds) and a ranked round
  (link covers more shooters than geometry alone), `skipif` absent.

## Recorded, not built

- Issue #37 (pawn-to-player naming) is the remaining coverage limit; the link makes
  it the sole bottleneck for named-shooter coverage. Noted in the findings and the
  changelog, not fixed here.
- The `f0140101` record's other fields (the f32 pairs near +28 and +36, the fields
  after +50, the sub-tag's full meaning) stay undecoded.
- Applying the link to `hits[]` and `shots[]` attribution (issue #28's accuracy
  metric) is a separate spec.
