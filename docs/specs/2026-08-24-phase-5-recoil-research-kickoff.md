# Phase 5: Recoil and Bullet Spread Research Kickoff

**Date:** 2026-08-24
**Status:** Approved (research protocol); recordings already captured
**Tracking:** issue #38

## What this doc is

This is a **research protocol**, not a decoder spec. It follows the same pattern as
`docs/specs/2026-07-18-phase-3-positions-research-kickoff.md` and
`docs/specs/2026-07-22-phase-3-pitch-research-kickoff.md`: define the ground truth
and the correlation method before any bytes are read, then end when either a signal
is found and validated, or the research stalls and gets written up as a partial or
failed result.

**Goal:** recover, per trigger pull, where the bullet actually went, so that bullet
spread and a player's recoil compensation become measurable and can feed Siege Coach.

**What happens next, depending on outcome:**

- **Signal found and validated** triggers a fresh brainstorm, spec, plan and
  subagent-TDD cycle to productionize a decoder, exactly as the `b803` sprint-yaw
  finding did for issue #17.
- **Research stalls** gets documented in `docs/research/phase-5-findings.md`,
  recoil stays an open lead, nothing else is blocked.

## Why this is decodable

Per the decodability doctrine in `CLAUDE.md` (merged 807b9c6), Siege consumes the
`.rec` to re-render the entire match in its own engine, including every player
visibly aiming and firing. Bullet direction is client-side data and is therefore
provably present in the file. "Not recoverable from this format" is not an
available conclusion here. If this research stalls, the honest phrasing is
"not yet decoded", and the recorded ceiling bounds the approach tried, not the
format.

## Two different measurables, and which one this targets

The request "capture recoil control and bullet spread" contains two distinct
decode targets, and they are not the same problem:

1. **Aim compensation**, meaning what the player does with the mouse during a
   burst, needs a per-tick camera **pitch** signal. Pitch is currently undecoded.
   Session 11 of `docs/research/phase-3-findings.md` falsified every cheap
   hypothesis: `BMA` and `BMB` bone quaternions are frozen essentially identical
   across genuinely different hold-top, level and hold-bottom windows; `b802`'s
   quaternion is yaw-only with `qx` and `qy` exactly 0.0 under a recording built
   specifically to break that; a float, int16 and int32 blind scan of the full
   1081-byte tick record produced no survivor; and the post-clock property-log
   region carries no orientation data at all. The one unexhausted lead is the
   composite's sub-records 3-6, an undeciphered generic
   `[flags][hash][entity handle][payload][1.0 pad]` grammar.

2. **Where the bullets went**, meaning per-shot direction or impact, needs a
   per-shot fire record. No such record is currently decoded.
   `recparser/shots.py` derives shots **indirectly** from magazine-counter
   decrements (the `77ca96de` mechanism), which yields a timestamp and a count
   but no origin and no direction, and which structurally misses the chambered
   round once per magazine.

**This kickoff targets (2) first, with (1) as the fallback.** A per-shot direction
field would deliver bullet spread, the weapon's recoil pattern, and the player's
compensation together, by differencing consecutive shot directions within a burst.
It would also supersede the ammo-decrement proxy in `shots.py`. If the hunt for (2)
stalls, the pitch work in (1) becomes the next lead.

## Secondary objective: issue #28

If a fire record turns out to carry a firing **origin** as well as a direction,
that origin can be matched against `recparser/positions.py`'s per-player traces at
the same millisecond to recover the firing player geometrically. Issue #28
(weapon-entity to player ownership) has nine ruled-out avenues and no solution.
An origin-to-trace bridge is a tenth avenue that no prior session has tried, and
it is written into this protocol as a named secondary objective rather than left
to chance.

This dependency also runs the other way. Recoil metrics are per-player, so
anything decoded here inherits #28's attribution defects until they are fixed.

## Ground-truth recordings

Both recordings are controlled custom games with the facts written down before
parsing, per the ground-truth doctrine. Round-clock timestamps for every shot were
recorded by hand ahead of any parse, and are transcribed verbatim into
`tools/research/ground_truth/recoil/2026-08-24-oregon-recoil.json`.

**Captured:** match `63c7aaf3-8cb6-4071-b922-4c873183635f`, map OregonY10, solo,
recording player GreasyJam, 2026-08-24. Three rounds in one match, one round per
purpose. Note that the round clock counts **down**, so chronological order is
descending `timeSecs`, and a round-clock value of 1780 is earlier than 1770.

Both recordings were captured before this protocol was finalized, so the sections
below describe what is actually on disk, not an idealized design. The correlation
value is unaffected: every element the method depends on is present.

### Recording A (round R01): discovery

Ash, R4-C. Purpose: make a direction field trivially recognizable, and separate
direction from origin.

Single taps only, never a held trigger, 4 to 19 seconds apart. The spacing is
load-bearing rather than cosmetic: shot timestamps come from the magazine counter,
and `recparser/shots.py` documents that readings are not always consecutive (a
controlled recording stepped 29, 28, 27, 26, 24, where each skipped value was a
real round). Wide spacing makes every tap its own unambiguous reading, so each
known direction maps to exactly one trigger pull.

Fourteen taps fired, all inside one R4-C magazine, so no reload interrupts the
sequence and every time anchor stays clean.

| Block | Position | Aim state | Shots |
|---|---|---|---|
| 1 | fixed spot P1 | ADS | up-clamp, down-clamp, then four at eye level, each about 90 degrees right of the last |
| 2 | fixed spot P1, rotated about 90 degrees | ADS | identical repeat of block 1 |
| 3 | different spot P2 | ADS | up-clamp, then one at eye level |

Hip-fire is covered by two single taps at the start of round R02 (up-clamp and one
level) rather than by a fourth block here.

Design rationale, each row earning its place:

- **The player does not move within blocks 1 and 2.** Origin is therefore constant
  across twelve shots, so any f32 triple that varies between them is a direction
  and any triple that stays put is an origin. This single discriminator does most
  of the work. The player does rotate about 90 degrees between the two blocks
  without moving, which additionally separates a body-relative encoding from a
  world-space one.
- **Up and down are clamps, not small offsets.** A clamped vertical direction reads
  as roughly `(0, 0, +1)` or `(0, 0, -1)` and is unmistakable in a blind scan,
  where a shot slightly above eye level would read as about 0.1 and be
  indistinguishable from noise. As in the pitch kickoff, the ground truth asserted
  is plateau identity and ordering, never a target degree value.
- **The four level shots are self-verifying.** Yaw is already decoded and shipped
  (`b802`), so the file independently supplies the true facing for those four.
  Only the vertical axis depends on hand-written ground truth, which is precisely
  why up and down must be clamps.
- **Block 3 changes origin while repeating direction.** Between blocks 1 and 3 the
  origin and direction factors are fully separated, which is what turns a plausible
  candidate into a proven one.
- **R02's opening hip-fire pair changes aim state while repeating directions
  already covered in ADS.** Two taps answer whether the record fires in both ADS
  and hip-fire, a question that would otherwise surface much later.

### Recording B (rounds R02 and R03): validation

Purpose: prove a candidate field tracks real spread, not just aim direction.

Flat wall, ADS, one round per weapon, two weapons with clearly different recoil
patterns: **Ash R4-C** (round R02) and **Osa PDW9** (round R03). Per weapon, two
magazines:

- one magazine with **no mouse input at all**, so the bullet holes on the wall are
  the weapon's raw recoil pattern;
- one magazine **actively compensated** to hold the crosshair on a single point.

Ground truth is the visible bullet-hole pattern, screenshotted at the end of each
magazine and transcribed into the ground-truth file. The four observed patterns
are, in the recorder's own words:

| Round | Weapon | Compensated | Observed pattern |
|---|---|---|---|
| R02 | R4-C | no | up and to the right, then it stops going up and just goes right |
| R02 | R4-C | yes | up and to the right, levels off but going right/left, then down a little, then pretty accurate |
| R03 | PDW9 | no | mainly up and to the right for all but the last few, then stops going up and just goes right |
| R03 | PDW9 | yes | pretty tight and controlled at first, up and to the right, then little zig zags back and forth |

These are directional and ordinal claims, not measured angles, and that is what
the validation stage asserts against. The uncompensated and compensated patterns
differ from each other in every case, and the two weapons differ from each other,
which is exactly the three-way separation the done-gate requires a candidate field
to reproduce.

Round R02 also opens with the two hip-fire single taps described above, before the
player moves into position for the wall.

### Anchor validation, performed before any byte hunting

Lens A below depends entirely on the shot timestamps being trustworthy, so the
ground truth was aligned against the parser's existing shot output first. Result:

- **R01 aligns 13 of 13**, every matched shot within 1.4 s of its hand-written
  clock time, with a consistent small positive bias in the direction expected from
  a human reading a clock at or just after the event.
- **The single unmatched R01 tap is the first shot of the magazine** (29:52
  up-clamp), and **the single unmatched R02 tap is likewise the first shot**
  (29:48 hip-fire up-clamp). These are two independent confirmations, against real
  ground truth, of the chambered-round undercount documented in
  `recparser/shots.py`.
- **R03's bursts align to the second** and their counts are exact: 50 recorded for
  the full PDW9 magazine, and 43 recorded inside the compensated burst against
  ground truth of 7 rounds remaining out of 50.

One anomaly surfaced by the same pass, recorded rather than smoothed over, and
belonging to `shots.py` rather than to this research:

1. **R03 carries six shots sharing a single timestamp (1770.734), roughly 2.2 s
   after the compensated burst ended, which ground truth does not account for.**
   Consistent with a decrease-of-N expansion artifact around the reload. Candidate
   defect, needs its own investigation.

A second apparent anomaly turned out to rest on an error in this document rather
than on anything in the parser, and is recorded here because the correction is
informative. R02's dumps recorded 24 and 25 shots, which looked like a large
undercount against an assumed 30-round R4-C magazine. **That capacity was wrong.
The R4-C holds 25 plus 1 chambered, and the PDW9 holds 50 plus 1.**

Against the true capacities the recorded counts stop looking anomalous. Rounds
actually fired were subsequently **measured**, not assumed, by counting bursts of
the per-shot record found in this phase, which needs no assumption about whether a
dump emptied its magazine:

| Round | Magazine state | Fired (measured) | Recorded (measured) | Missing |
|---|---|---|---|---|
| R02 hip-fire | round start, 26 | 2 | 1 | 1, the round-start chambered round |
| R02 uncompensated | 24 left after the hip-fire pair | 24 | 24 | 0 |
| R02 compensated | dry reload to 25 | 25 | 25 | 0 |
| R03 uncompensated | round start, 51 | 51 | 50 | 1, the round-start chambered round |
| R03 compensated | dry reload to 50, stopped with 7 showing | 43 | 43 | 0 |

The "Fired (measured)" column counts bursts of the very per-shot record this
phase set out to validate, so on its own it would be circular. It is
corroborated by two independent channels: the magazine-property value
sequences step down exactly once per counted burst, and the ground truth's
hand-written "7 remaining" matches the 43-burst compensated R03 dump.

**`shots.py` misses exactly one shot per round, not one per magazine.** The missing
shot is the round-start chambered round. The reason a second magazine costs nothing
is that a **dry** reload does not chamber an extra round: an emptied 25-round R4-C
magazine reloads to 25, not 26. A tactical reload on a partially loaded weapon does
land on capacity plus one, and the magazine property shows that, so the rule is a
property of how the load happened rather than of the magazine.

This supersedes both earlier readings in this document's history: the original
"5 to 6 lost per dump", which came from the wrong 30-round capacity, and the later
"one per magazine load", which came from assuming reloads always chamber a round.

### Confirmation corpus

Anything found in a custom game is re-confirmed against a real matchmaking replay
from the 30-replay `MatchReplay` corpus before it ships. Customs have already
diverged structurally from real matchmaking once: issue #32 found variable loadout
slot order in custom games, which invalidated a diagnosis derived from customs
alone.

Recording A is solo, so it cannot test per-player attribution at all. That testing
lands entirely on the real-match confirmation step, which is where issue #28 lives.

## Research methodology

Three lenses. A and B run together as the primary pass; C is a targeted follow-up
once a candidate record exists. Running independent lenses in parallel is
deliberate: session 11's clean sweep of falsifications came from single-lens
passes, each of which could only ever return a negative.

**A. Shot-anchored differential census.** Shot times are already known to the
millisecond from the `77ca96de` ammo-decrement mechanism, a precise anchor the
positions hunt never had. For each known trigger pull in recording A, census which
record tags appear in a tight window around it, then subtract tags that appear
elsewhere in the round. What survives is the candidate fire record, identified
without guessing a single byte offset. `tools/research/mine_signatures.py` and
`tools/research/dump_records.py` already perform the mechanical part.

**B. Blind triple scan, two readings.** Sweep the stream for consecutive f32
triples and timestamp them, then correlate against the known shot times. Read each
candidate two ways:

- as a **direction**, filtered on norm approximately 1.0;
- as an **impact point**, filtered on being a world coordinate within weapon range
  of the shooter's known position at that millisecond, which
  `recparser/positions.py` supplies.

B complements A rather than duplicating it. A misses the record if its tag also
fires at non-shot moments; B is indifferent to tags entirely.

**C. Weapon-entity-anchored sweep.** `recparser/proplog.py` already builds a
weapon-entity to shooter map. Search for records carrying the shooter's weapon
handle near shot times. Narrower, and it presupposes that the fire record
references the weapon entity, but a hit would hand over the issue #28 bridge
directly.

## Done-gate and accepted outcomes

### Success

All three stages must pass.

1. **Discovery.** A record fires once per trigger pull, matching the 13 aligned
   taps in round R01, and its payload yields a triple that is distinct and
   correctly ordered between up-clamp and down-clamp, whose horizontal component
   agrees with the already-decoded `b802` yaw on the level shots, that reproduces
   between blocks 1 and 2, and where block 3 separates origin from direction.
2. **Validation.** On recording B, the uncompensated magazine shows vertical drift
   matching the visible wall pattern, the compensated magazine does not, and the
   two weapons differ from each other. A field that cannot separate those three
   cases is not a recoil signal.
3. **Confirmation.** The record is present and behaves the same in a real
   matchmaking replay from the corpus.

Full success triggers a fresh brainstorm, spec, plan and subagent-TDD cycle to
productionize a decoder.

### Partial success

A record is found that fires once per trigger pull, but its payload does not decode
into a direction or an impact point. This outcome is valuable on its own: a direct
shot event would replace the ammo-decrement proxy that `recparser/shots.py`
currently depends on, and would close its known chambered-round undercount, which
costs roughly one real shot per magazine and left measured totals about 4 percent
low against the 2026-08-23 controlled recording. Productionized through its own
brainstorm, spec and plan cycle, scoped down accordingly.

### Failure

No candidate survives correlation under any of the three lenses. Documented as a
session in `docs/research/phase-5-findings.md`, recording what was tried and what
was falsified. Per the decodability doctrine, the ceiling is recorded against the
approach that produced it and the question stays open. The next lead in line is
the pitch fallback through the composite's sub-records 3-6.

## Out of scope

- Productionizing any decoder. That needs its own spec once a signal exists.
- The Siege Coach output shape and any engagement-map or coaching metric built on
  top. Designing a consumer contract before knowing what data exists would be
  guessing.
- Fixing issue #28. The origin-to-trace bridge is tested here as a secondary
  objective; acting on the result is separate work.
