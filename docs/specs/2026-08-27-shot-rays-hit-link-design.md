# Shot Rays Part 2: Linking Bullets to Hits, and the Target Block

**Date:** 2026-08-27
**Status:** Approved (design); implementation plan to follow
**Tracking:** issue #40 (sub-issue of #39, Part 2).
**Consumer:** Siege Coach's spray-overlay card and engagement replay. The card
reads `shotRays` as shipped in 0.3.1 and treats every field added here as
optional. The Siege Coach side reviewed the shape below on 2026-08-27 and
requested no changes. Field names and units are the interface; any change must be
raised with that side before it lands.

## Goal

Tell the consumer, per bullet, whether it hit a player and which `hits[]` entry
it caused, and how close its aim came to any player at the moment it was fired.
Together with the existing ray direction and the position traces, that is enough
to replay an engagement: where the shooter was aiming, where the other player was,
and which bullets landed.

Out of scope: correcting `hits[].shooter` (issue #28), correcting the ray's
shooter name (issue #37, pawn to player naming), the round where trace coverage
collapses (issue #37), and the ray-channel gap recorded below.

## Why the link cannot use names

Siege Coach's first proposal matched a ray to a hit by the same shooter within a
time tolerance, mirroring `shotIndex`. Measured on the ranked Chalet match
`Match-2026-07-18_19-32-53-22740` (5 rounds, 116 hits, 1491 rays, lenient parse),
that is unsafe from both sides:

- Time alone is ambiguous. A ray of some shooter sits within 150 ms of 107 of the
  116 hits, but in 41 of those windows rays from more than one named shooter
  overlap. The nearest-in-time ray points at the victim within 10 degrees only 44
  times out of the 82 hits whose victim has a trace.
- `hits[].shooter` is the known-defective side for non-fatal hits (issue #28; the
  Chalet play-by-play found fatal hits correct 30 of 30 and non-fatal shooter
  attribution to be the defect).
- The ray's `shooter` is not reliable either. Among the 69 hits where geometry
  picks a ray with a name on both sides, the two names disagree 16 times, 8 of
  them on fatal hits. Fatal-hit shooters are verified against the kill feed, so in
  those 8 the ray's name is the wrong one. The disagreements come in systematic
  pairs (`c0xbr0..TTV` against `JustCxrPs`), which is a swapped pawn name, issue
  #37. The f014 ownership link to the pawn is exact; the pawn's name is not.

So the link uses no names at all. It uses the one thing that is file-exact on both
sides: the ray's origin and direction, and the victim's position trace.

## The matching rule

Definitions, all constants named in `rays.py`:

- `HIT_LINK_WINDOW_S = 0.5`: a ray is a candidate for a hit when its `timeSecs` is
  within this of the hit's.
- `BODY_HEIGHT_M = 1.8`: a player at trace position `root` occupies the vertical
  segment from `root` to `root + (0, 0, BODY_HEIGHT_M)`. The trace root is at the
  feet; aim goes to legs, chest or head depending on stance and target, so the
  test is against the whole segment, never a single point.
- `HIT_LINK_ANGLE_DEG = 10`: the largest angle between the ray's direction and the
  direction from the ray's origin to the nearest point of the victim's body
  segment that still counts as pointing at the victim.
- `TIME_ONLY_WINDOW_S = 0.150`: the fallback window, the same value `shotIndex`
  uses.

Position at a time is linear interpolation between the two trace keyframes that
bracket it. Before the first keyframe it is the first keyframe; after the last it
is the last (a trace is silent while a player stands still, the same convention
Part 1 uses for attribution). Traces are stored in descending time order because
the clock counts down; the implementation sorts once per player.

**Geometric link.** Hits are processed in descending `timeSecs`, the order they
are stored in. For each hit whose victim has a trace, every unclaimed ray inside
`HIT_LINK_WINDOW_S` is scored by the angle to the victim's body segment at the
ray's time. The smallest angle wins if it is within `HIT_LINK_ANGLE_DEG`; that ray
claims the hit and the hit claims the ray. Ties, which are rare because rays are
distinct bullets, go to the ray nearest in time. The ray's `shooter` may be null;
the link is emitted regardless, which is what the consumer asked for, and the
census counts the linked-but-unattributed case separately so coverage stays
honest.

**Time-only fallback.** For a hit whose victim has no trace at that moment, if
exactly one unclaimed ray sits inside `TIME_ONLY_WINDOW_S`, it is linked with
`hitLink: "time-only"`. If several do, no link is made and the census counts the
hit as `ambiguous`. A guess between two players' bullets would be a wrong link
about half the time, and a wrong link is worse than none for a replay.

**Occlusion is not applied.** The findings doc's occlusion clause (victim no
farther than `rangeM` plus 0.3 m) was measured: it removes 3 of 69 correct-looking
Chalet links and a third of all targets, because `rangeM` is a level trace from
the muzzle that penetrable cover and doorframes cut short. It is recorded as a
follow-up, not built.

### Measured

The rule was run over three matches on 2026-08-27 before this spec was written.

Chalet, ranked, 116 hits: 93 have a victim trace at the hit time. Of those, 81
link geometrically (median angle 0.6 degrees, p75 2.2), 3 have no ray inside the
window at all, and 9 have candidate rays that all point elsewhere (angles up to
112 degrees), which is the signature of the real bullet having no ray. Of the 23
hits with no victim trace, 1 links time-only and 22 are ambiguous or have no ray.
The result is identical at 5 and at 10 degrees and at body heights 1.6, 1.8 and
2.0 m, so the thresholds are not doing the work; 10 degrees and 1.8 m are chosen
for headroom.

Controlled 1v1 Border match `Match-2026-08-23_18-32-46-18252` (both players
traced, 8 hits written down before parsing): every hit that has a ray links, 4 of
4, largest angle 6.2 degrees. The other 4 hits have no ray of any shooter within
0.5 s. They coincide exactly with the 4 `shots[]` entries in that match that have
no ray within 0.3 s: round 1 at clock 1725.7 and 1726.8, round 2 at 1721.5 (the
Kapkan headshot kill) and 1727.5. The ammo decrement recorded the bullet; the
ray channel did not. The rounds hold 122 and 98 rays against 130 and
108 written-down shots.

Controlled Oregon solo match `Match-2026-08-24_17-44-55-48452`: 2 hits (the
recorder taking non-bullet damage), no links, no targets, as expected with one
trace in the round.

So the link rule has no known false positive against ground truth, and its ceiling
is bounded by the ray channel missing some bullets, which is a Part 1 gap and gets
its own issue. It is recorded in the findings doc and bounds the metric; it is not
a limitation of the format.

## The target block

For every ray, hit or not, the same geometry is run against the round's traced
players. Only named traces are candidates, here and in `link_hits`: an
unattributed pawn's trace has an empty username, and a target nobody can name is
not a target. A player is not a candidate for a ray later than their recorded
death. The player whose body segment the direction points closest to, within
`TARGET_ANGLE_DEG = 20`, becomes the target; otherwise null. Friendly fire is not
filtered: a teammate in the sights is a teammate in the sights, and issue #2
wants that stat.

The shooter is never their own target, and two exclusions do that work: the
single nearest trace within `MATCH_RADIUS_M` of the firing origin (the 1.5 m
radius Part 1's attribution already uses to find the shooter), plus the ray's own
`shooter` by name when it has one. Proximity alone is not enough, because a
moving shooter's interpolated trace root can sit well outside 1.5 m of the
muzzle; on Chalet that left 20 of 1491 rays targeting the player who fired them.
Only the single nearest trace is dropped by proximity, so a victim standing
point-blank stays a candidate.

A ray that carries a geometric hit link takes that hit's victim as its target,
skipping the death check and both exclusions: the hit record outranks trace
interpolation, and deaths are recorded at whole seconds, which can make a victim
look dead before the bullet that killed them. That target is therefore true by
construction, so the census counts separately how often another candidate sat at
a smaller angle than the victim (3 of the 81 geometrically linked rays on
Chalet).

Measured on Chalet with the shipped rule, 1007 of 1491 rays carry a target; on
the 1v1, 77 of 220 (most of that recording is magazine dumps into walls).

## Output contract

Additions to each `shotRays` entry. Nothing existing changes.

| field | type | value |
|---|---|---|
| `hitIndex` | int or null | index into this round's `hits[]` of the hit this bullet caused |
| `hitLink` | `"geometric"`, `"time-only"`, or null | how `hitIndex` was chosen; null exactly when `hitIndex` is null |
| `target` | object or null | `{"player": username, "missDeg": float (1 decimal), "distanceM": float (2 decimals)}`: for a ray with `hitLink` `"geometric"` the linked hit's victim, by construction; for every other ray the living named player the aim points closest to within 20 degrees, never the ray's own shooter. `missDeg` is the angle to that player's body segment, `distanceM` the range to its nearest point |

Each `hits[]` index appears at most once across the round's rays. The census under
`_census.shotRays` gains, per round: `hitsTotal`, `hitsLinkedGeometric`,
`hitsLinkedTimeOnly`, `hitsAmbiguous` (victim untraced, several rays in window),
`hitsNoRay` (no candidate ray), `hitsUnlinkedTraced` (candidates, none pointing at
the victim), `linksOnUnattributedRays` (linked ray with `shooter` null),
`linkedVictimNotClosest` (linked ray whose victim was not the smallest angle),
and `raysWithTarget`. The consumer reads linked-against-total from these.

**`PARSER_VERSION` becomes 0.4.0.** New per-entry fields are additive; the minor
bump follows Part 1's precedent for a new consumer-facing contract.

## Architecture

All in `recparser/rays.py`, after `attribute_bullets` and `link_shots`:

1. `_body_angle(origin, direction, root) -> (angle_deg, distance_m)`: angle from
   the direction to the nearest point of the vertical body segment at `root`, and
   the distance to that point. Closed form: the nearest point on a segment to a
   ray direction is found by minimizing over the segment parameter; sampling the
   segment at 0.1 m steps is acceptable if the closed form is not obviously right,
   because the measurement above was made by sampling.
2. `_PositionLookup`: per player, the trace sorted ascending once, with
   `at(time) -> (x, y, z) | None`.
3. `link_hits(rays, hits, positions, census) -> None`: sets `hit_index` and
   `hit_link` per the rule; fills the census counts.
4. `find_targets(rays, hits, positions, census) -> None`: sets `target` per ray.
5. `read_rays` calls both after `link_shots`. `ShotRay` gains `hit_index`,
   `hit_link`, `target`.

`serialize.py` adds the three keys. `eval/metrics.py` adds two metrics.

## Gates

Both existing gates must stay green with no floor lowered and no violation count
raised.

The invariants eval gains:

- Tier 1 (zero tolerance): every `hitIndex` is a valid index into the round's
  `hits[]`; no `hitIndex` value repeats within a round; `hitLink` is non-null
  exactly when `hitIndex` is; `hitLink` is one of the two strings; a ray with
  `hitLink: "geometric"` has `target.player` equal to the linked hit's victim;
  `target.missDeg` is within `TARGET_ANGLE_DEG`; `target.player` is a player in the
  round.
- Tier 2 floors, seeded from the measured baseline of the first green run:
  `hitLink` (hits with a linking ray over all hits) and `rayTarget` (rays with a
  target over all rays). Existing floors untouched.

**Prerequisite:** the Chalet match `Match-2026-07-18_19-32-53-22740` is the
measurement corpus for this feature and currently lives only in the rotating
MatchReplay folder. It must be copied into `Saved GT Matches` and `pinnedMatches`
raised from 22 to 23 before the floors are seeded, exactly as Part 1 did for the
Oregon match.

Ground-truth tests against the real files, skipped when absent:

- 1v1 Border: exactly 4 hits link, all `geometric`, and the 4 unlinked hits are
  the ones whose `shots[]` entry has no ray within 0.3 s. Every link's
  `target.player` is the hit's victim.
- Oregon solo: no ray has a target and no hit links.
- Chalet round 1 as a regression pin: the geometric link count as measured when
  the floors are seeded.

## Testing

- Synthetic builders: a round with two traced players and one ray pointing at one
  of them, extended from the shared builders the existing ray tests use.
- Unit tests: `_body_angle` at the feet, the head, and above the head; a downward
  shot at the legs links (the 1v1 round-1 case, 3.3 m at pitch -12.6); the angle
  boundary; a hit claimed once when two rays qualify (nearest in time wins the
  tie); time-only links only for an untraced victim with exactly one ray, and is
  `ambiguous` with two; a link on a ray with `shooter` null; the shooter's own
  trace never becomes a target; target null beyond 20 degrees; census counts sum
  to `hitsTotal`.
- Integration tests on the three matches above, `skipif` absent.

## Recorded, not built

Written into `docs/research/phase-5-findings.md` as session 6:

- The ray channel misses bullets that `shots[]` records: 4 of 4 engagement
  bullets in the controlled 1v1 (including the kill shot), and rounds of 122 and
  98 rays against 130 and 108 counted shots. Part 1 validated bullet counts only
  on the Oregon solo rounds, where a single weapon dumps magazines at a wall. Issue
  to be filed against Part 1: which records carry those bullets.
- The 8 fatal-hit name conflicts are a measured lead on issue #37: the geometric
  link gives, per fatal hit, the pawn whose weapon fired the killing bullet and the
  kill-feed name that pawn must carry. Issue #37 gets a comment with the pairs.
- Occlusion (`rangeM` against victim distance) as an optional flag on the target
  block, once `rangeM`'s behavior through penetrable cover is understood.

## Changelog and roadmap

`CHANGELOG.md` gets a 0.4.0 entry; the `CLAUDE.md` roadmap row for phase 5 records
Part 2 with the measured gate numbers.
