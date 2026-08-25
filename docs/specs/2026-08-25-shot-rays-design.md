# Shot Rays: Productionizing the Per-Shot Aim Ray

**Date:** 2026-08-25
**Status:** Approved (design); implementation plan to follow
**Tracking:** issue #39 (Part 1). The approved output contract is the acceptance
criterion posted on that issue on 2026-08-25.
**Consumer:** Siege Coach builds against a hand-authored fixture of the `shotRays`
shape below. Field names and units are the interface. Any change to them must be
raised with the Siege Coach side before it lands.

## Goal

Emit, per round, one `shotRays` entry per bullet fired by any player: when it was
fired, from where, in which direction, how far the aim ray travels before hitting
level geometry, and which player fired it. This turns the phase 5 research finding
(issue #38, `docs/research/phase-5-findings.md`) into parser output.

Out of scope: body-part decoding, recoil pattern analysis, weapon identification per
ray, and any change to `shots[]`, `hits[]` or `positions`.

## The framing, as found on 2026-08-25

The research shipped a byte-shape filter, not a decoder. The spike run before this
spec found the real framing and validated it on four rounds (the three controlled
Oregon rounds from issue #38 and the ranked Chalet round
`Match-2026-07-18_19-32-53-22740-R01`). Verbatim results are in the findings doc,
session 4.

**Container.** Every ray entry sits inside a movement-section record that
`recparser/movement.py` already frames (`[handle:4][00000000][len u32][payload]`)
and groups into ticks with frame counters. Zero entries fall outside such records
(0 of 109 solo, 0 of 3,650 tagged ranked).

**Tag.** The payload begins with the 8-byte tag `607385fe 38010100`. This is the
discriminator. The record is a periodic weapon-state channel: 2,680 records in the
solo round, nearly all of them the 130 to 155 byte idle form with no rays.

**One channel per weapon entity.** The solo round has one tag handle; the ranked
round has 13 for 10 players (primary and secondary weapons each get an entity).
Handles are dynamic per round, as everywhere else in the movement section.

**Payload layout.**

```
+0    8    tag 607385fe 38010100
+8    9    constant 01 01 03 2d a1 2b 09 01 00 (identical across all four rounds)
+17   4    a second entity handle (not a pawn handle; ownership link undecoded)
+21   23   constant (identical across all four rounds)
+44   4    small integer, non-zero only in records that carry rays (undecoded)
+48   ..   undecoded fields, including a u32 at +106 that is constant per handle
           (d39b6809 on both R4-C rounds, 16ded0f7 on the PDW9 round, 13 values
           for 13 handles in ranked; the research mistook it for a marker)
+122  1    item count
+123  ..   items, to the end of the payload
```

**Item grammar.** Each item is a kind byte, two more bytes, then a kind-specific
payload:

| kind | size after the 3-byte head | seen as |
|---|---|---|
| `02` | 2 x third byte | `02 04 10` + 32 bytes, `02 04 00`, `02 01 00`, `02 02 00` |
| `03` | 0 | `03 10 00` (empty slot), `03 00 00` |
| `04` | 4 | `04 00 01 0000803f` (the usual last item), `04 00 00` + 4 bytes |
| `06` | 44 | the ray entry |
| `0a` | 12 | `0a 01 00`, `0a 03 00`, `0a 05 00` + u32 + f32 + f32 |

This consumes every byte of 2,680 of 2,680 solo records and 11,490 of 11,530
ranked records. The 40 ranked leftovers, and 2 each in the two magazine-dump
rounds, are single-item records whose one `0a 05 00` item is followed by exactly 8
extra bytes (`0000803f 00000000` in 41 cases, `0000803f 6666263f` in one). Those
records carry no rays. A remainder after the counted items is a census entry, not
an error, consistent with the unknown-record rule in `CLAUDE.md`.

**Ray entry (kind `06`, 44 bytes).**

```
+0   f32 x3   world origin (at the player, weapon height, about 1.18 m above the
              position trace root)
+12  f32      1.0
+16  f32 x3   unit aim direction
+28  f32      0.0
+32  f32      distance to level geometry along the ray, or a no-hit sentinel
+36  f32      the same distance minus a per-weapon constant (0.58 m PDW9,
              0.65 m R4-C, 0.78 to 0.86 m in ranked)
+40  u32      undecoded; always 1 in the solo rounds, {1, 2, 3, 4, 255} in ranked
```

The research's "50-byte stride" was this 44-byte entry plus the `03 10 00` empty
slot and the next item's 3-byte head.

**Spurious emissions filter themselves out.** In the ranked round, 2,453 byte-shape
matches live under other tags (`607385fe b8080006`, `38040500`, and so on: gadget
and event rays, the paired pitch-45 event rays, the spawn-time entry). The tag test
excludes all of them with no thresholds. The solo round's spawn entry ("burst 0" in
the research) is under `607385fe fc1f4694`.

**Bullet grouping is exact.** Within one handle, consecutive ray items with
byte-identical direction are samples of one bullet (5 to 15 samples over 1 to 3
ticks). Collapsing them gives 14 bullets on Oregon R01 (14 written down before
parsing), 94 on R03 (51 + 43 written down), and 51 on R02 (the 24 + 25 magazine
dumps plus two single warm-up shots visible at clock 1789.1 and 1783.0, outside the
windows the research counted). The research's offset-window grouping without a
handle key over-splits in ranked (488 against 431) because handles interleave.
Issue #39's concern that a moving shooter fragments a trigger pull does not arise:
each bullet's direction is frozen when it is fired, and the next bullet differs by
recoil.

**Timing** comes from the record's tick group frame through
`recparser.positions.build_bridge`, the production path. Every ray in all four
rounds received a clock time.

## Output contract

Per round, alongside `shots[]`, `shotRays`: a list ordered by descending
`timeSecs` (the clock counts down), one entry per bullet.

| field | type | value |
|---|---|---|
| `timeSecs` | float | countdown clock seconds, 3 decimals, same convention as `shots[]` and `positions`; the bridged time of the bullet's first sample |
| `shooter` | string or null | username |
| `shooterUnknownReason` | null, `"no_trace_match"`, `"ambiguous_origin"` | why `shooter` is null |
| `attribution` | `"geometric"` | how `shooter` was decided |
| `origin` | [x, y, z] floats | meters, 2 decimals, position-trace frame; the first sample's origin |
| `direction` | [x, y, z] floats | unit vector, 4 decimals |
| `yawDeg` | float, 1 decimal | `atan2(dy, dx)` in degrees minus 90, normalized to (-180, 180]; matches `positions[].yaw` (findings session 1, yaw cross-check: a single fixed 90.01 degree offset, residual 0.51 degrees over nine level shots) |
| `pitchDeg` | float, 2 decimals | `asin(dz)` in degrees, positive up |
| `rangeM` | float (2 decimals) or null | the +32 field; null when it is a no-hit sentinel |
| `shotIndex` | int or null | index into this round's `shots[]` |

Rays with `shooter` null are emitted, never dropped.

### Attribution

For each bullet, the position of every attributed player trace at the bullet's time
is compared to the origin in the horizontal plane and in height. The position is
the last keyframe at or before the bullet (the research's method), and for a
bullet earlier than the trace's first keyframe it is that first keyframe:
keyframes are silent while a player stands still, so a player has not moved from
that spot before it was taken (two round-start warm-up shots on Oregon R02 fire
before the recorder's first keyframe). A dead player is not a candidate after
their death.

- nearest trace within 1.5 m: that player is the shooter, provided the runner-up is
  at least 2.0 m farther; otherwise `ambiguous_origin`.
- no trace within 1.5 m: `no_trace_match`.

The thresholds are the research's measured ones (median nearest distance 0.46 m,
p90 0.67 m; p10 runner-up margin 2.70 m). They are constants in `rays.py`, named,
and recorded in the findings doc with the numbers that chose them. Attribution
quality is reported by the invariants eval, not assumed.

### `rangeM` and the sentinel

The +32 field is a trace against level geometry that passes through players. It is
never a body hit and the documentation of the field says so. When the engine's
trace finds nothing, the field holds a per-map cap: about 500.2 on Oregon (two
float encodings occur, 500.2000732 and 500.1999207, so the cap is not bit-exact)
and exactly 150.0 on Chalet. `rangeM` is null when the field is at or above
150.0 m, a named constant in `rays.py`. The cap arrives as a float32 one or two
ulps below 150.0 (149.99997, 149.99998), so the rule nulls any value that
rounds to 150.00 rather than comparing the raw float. No Siege map has a 150 m sightline, so
no real level distance is lost, and the rule needs no per-map table. The round
census records the exact maximum +32 value and how many bullets carry it, so a
map whose cap is below 150 m would be visible in output rather than silently
emitted as a range.

### `shotIndex`

`shots[]` entries are synthesized from ammo decrements with interpolated times and
carry a shooter. A ray links to the nearest-in-time `shots[]` entry with the same
shooter within 150 ms (research: median distance 28 ms, 88% within 100 ms), each
`shots[]` entry claimable by one ray. A ray with `shooter` null gets
`shotIndex` null. Linking by time alone would cross-link players in a 10-player
firefight. Some rays never link by design: `shots[]` misses the round-start
chambered round, and it expands reloads.

## Architecture

**New module `recparser/rays.py`**, the same shape as `positions.py`:

1. `select_ray_records(groups)`: the tagged records from `walk_movement`'s tick
   groups, with their frame.
2. `parse_items(stream, record, errors, census)`: the item grammar above. Returns
   the ray entries. An unknown kind or a remainder after the counted items stops
   that record, files a census entry keyed by kind byte, and keeps the entries
   parsed so far. An item overrunning the payload is the one structural
   impossibility: a `StreamError` with the byte offset in strict mode, and a
   per-record `_errors` entry plus an `overrunRecords` census count in lenient
   mode.
3. `group_bullets(entries_by_handle, bridge)`: consecutive identical direction per
   handle collapses to one `Bullet` (handle, ms, origin, direction, range, sample
   count). Zero-direction samples are not bullets; they are skipped without
   touching the last direction and counted as `zeroDirectionItems` in the census.
4. `attribute_bullets(bullets, positions)`: the geometric rule.
5. `link_shots(bullets, shots)`: the `shotIndex` rule.
6. `read_rays(stream, groups, bridge, positions, shots, strict, errors, census)`:
   the entry point, returning `list[ShotRay]`.

`round.py` calls `read_rays` after `read_positions`, reusing the tick groups and
bridge positions already built (today `read_positions` builds them internally; the
plan decides whether to return them alongside the traces or rebuild them, the
former being preferred so the 47 MB ranked stream is walked once). The same
lenient-degrade shape as the positions call applies: a `StreamError` becomes an
`_errors` entry and `shotRays` is `[]`.

`serialize.py` adds `_ray_to_dict` and `d["shotRays"]`. `RoundState` gains
`rays: list[ShotRay]`.

The census gains the ray entries, attached in `round.py` under
`_census.shotRays`: tagged record count, ray item count, bullet count, unknown
item kinds, remainder count, overrun count (`overrunRecords`), zero-direction
item count (`zeroDirectionItems`), the exact max +32 value with its bullet
count, and the +106 value per handle.

**`PARSER_VERSION` becomes 0.3.0.** A new top-level round key is a minor bump.

## Gates

Both existing gates must stay green with no floor lowered and no violation count
raised.

The invariants eval gains:

- Tier 1 (zero tolerance): every `direction` is unit length within 1e-3; every
  `origin` is finite; `shotRays` is sorted by descending `timeSecs`; every
  `shotIndex` points at a `shots[]` entry with the same shooter; `rangeM` is
  never 150.0 m or more.
- Tier 2 floors, seeded from the measured baseline of the first green run:
  `rayAttribution` (share of rays with non-null shooter) and `rayShotLink` (share
  of rays with non-null `shotIndex`).

**Prerequisite:** the Oregon controlled match
`Match-2026-08-24_17-44-55-48452` currently lives only in the rotating MatchReplay
folder. It must be copied into `Saved GT Matches` and `pinnedMatches` raised to 22
before the floors are seeded, or the ground truth this feature rests on rotates out
within a few weeks.

Ground-truth checks that the plan must encode as tests against the real files
(skipped when absent): bullet counts 14, 51 and 94 on Oregon R01 to R03; every
Oregon bullet attributed to the recorder; the R01 clamped bullets decoding to pitch
plus and minus 75.00.

## Testing

- Synthetic-bytes builders for a tagged record (idle form, ray-carrying form, the
  `0a` remainder form, an unknown item kind), following the shared builder pattern
  in the existing test suite. No `.rec` bytes are committed.
- Unit tests per function: grammar sizes, remainder to census, grouping across a
  record boundary, attribution thresholds at the boundary, the sentinel table,
  `shotIndex` claiming once and refusing a shooter mismatch, yaw normalization.
- Integration tests on the Oregon rounds and the Border sample, `skipif` absent.

## Recorded, not built

Written into `docs/research/phase-5-findings.md` as session 4 alongside the framing
result:

- The header's u32 at +106 is `d39b6809` on both R4-C rounds and `16ded0f7` on
  the PDW9 round, and takes 13 values for 13 handles in ranked: a weapon-type id
  candidate that would give the weapon per ray. Not in the contract; the census
  exposes it per handle so it can be correlated against `loadouts` later. The
  entry's +40 u32 is undecoded.
- The second handle at +17 is not a pawn handle. A handle-based ownership link
  (weapon entity to pawn) would beat geometric attribution and is the next avenue
  for issue #28; searching tag handles inside pawn record payloads found nothing
  usable (a handful of incidental hits).
- The `02` item's 32-byte form and the `0a` item's fields are unread.
- The per-weapon constant between the two distance fields (0.66 m on the Oregon
  weapons, 0.78 to 0.86 m in ranked) is a muzzle or camera offset candidate.

## Changelog and roadmap

`CHANGELOG.md` gets a 0.3.0 entry; the `CLAUDE.md` roadmap row for phase 5 moves
from "no decoder shipped" to shipped, with the measured gate numbers.
