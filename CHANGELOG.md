# Changelog

## Unreleased

### positions: `pitch`, per-tick look pitch in degrees (2026-08-31, findings s16)

`PARSER_VERSION` 0.4.3.

`positions.players[].pitch` is a dense `[[t, deg], ...]` list, one entry per
body movement record, positive looking up, hard-clamped by the engine to
`+-75.00`. Hold the last value across a gap, never interpolate. It is as
dense as `lean` and roughly 2.8x denser than `yaw`, which fires only while
turning.

**Decode.** A float32 in degrees sits 16 bytes after the anchor
`b7f1e0ca 00000000 24eac4db`, the same anchor `lean` already uses. Layout:
lean at -12, the anchor, a per-match-varying word at +12, pitch at +16. It is
located by the anchor, never by record offset: the offset moves with record
shape (576 in the 1081-byte shape, 593 in the 1132-byte, 653, 669). A value
outside the clamp is skipped, not clamped, since clamping would invent an
angle the file never recorded.

**How it was found.** Session 11 (2026-07-22) hunted pitch and recorded a
failure, but it parked sub-records 3-6 without falsifying them and labeled
"pitch may not be recorded at all" explicitly unproven. Phase 5 then shipped
`shotRays[].pitchDeg`, proving the format stores full 3D look direction, and
session 15 showed that offset-based scanning is what hides fields in this
record family. Re-running the hunt with anchor-relative scanning found the
field in session 11's own recording. Session 11 missed it twice over: its
blind scan covered only the 1081-byte `3006` idle shape, and at a single
offset that scan mixes record shapes and washes the signal out.

**Ground truth.** Session 11's controlled recording, unchanged
(`Match-2026-07-22_20-16-17-33372`, Border, Zofia solo, scripted clamp
windows across stationary, walking, sprinting and ADS). Present in 1923 of
1925 pawn ticks, range exactly -75.0000 to +75.0001, 532 exact clamp reads,
zero samples beyond the clamp, level windows at ~0.

**Cross-validation.** Compared against `shotRays[].pitchDeg` at fire time, a
channel decoded from a different record family by a different method, so the
test shares no assumption with the hand-labeled windows: median disagreement
0.64 / 0.73 / 0.72 degrees across Chalet, Border and a third ranked round,
97 to 99% within 5 degrees, at 100% ray coverage (1,197 shots). The same
harness on the already-shipped channels reads a 0.20 degree median for yaw
but covers only 332 of 431 rays on Chalet.

**A second carrier, not shipped.** The unit quaternion at `payload_end - 17`
also carries pitch as `asin(2*(qy*qz + qw*qx))`, roll identically zero;
`positions.py` has been reading that quaternion for sprint yaw for two months
and discarding pitch. It agrees with the shipped scalar to a median of
0.00 degrees, which is the strongest evidence here: two carriers found by two
independent scans agreeing to zero. It is not shipped because it is sparser
(13,063 samples against 35,022 on Chalet). It also reframes session 10's
"sprint yaw tag b803" as "position record with orientation tail", since the
tail rides b801, b802 and 3806 too.

**Not decoded.** Look direction is not stored as a unit 3-vector anywhere in
the per-tick channel: every offset, aligned and unaligned, across all 34
record shapes, at full tick coverage, zero candidates surviving. Session 11's
sub-records 3-6 lead is narrowed rather than closed: it exists, it was
scanned, it carries no pitch, and its entity references remain undecoded.

**Gates.** Parity: raw 95.78%, net 100.0%, 130 reference-bug, 0 ours-bug,
0 unexplained, coverage 14/14, unchanged. Invariants: GATE PASSED over 25
pinned and 18 rotating folders, Tier 1 no violations, every Tier 2 metric at
or above its floor with no floor re-seeded. New Tier 1 check `pitch.*`
(bad-shape, bad-value, out-of-clamp, unsorted), clean on its first run, with
the same defuser-plant clock restart allowance `trace`, `yaw` and `lean`
already carry.

`pinnedMatches` rises 24 to 25: session 11's pitch ground-truth recording
`Match-2026-07-22_20-16-17-33372` was archived into `Saved GT Matches` and
pinned this session, 22 folders from rotating out of `MatchReplay`. It is a
solo recording, and no metric floor needed re-seeding for it.

### positions: `lean`, per-tick lean direction, both sides (2026-08-28, findings s12 to s15)

`PARSER_VERSION` 0.4.2.

`positions.players[].lean` is a dense `[[t, side], ...]` list, one entry per
body movement record, with `side` `-1` leaning left, `0` centered, `1`
leaning right. It switches on the tick with no ramp and reads while walking
as well as standing.

**Decode.** A signed float sits 12 bytes before the anchor
`b7f1e0ca 00000000 24eac4db` in every per-tick body record on the pawn
handle, reading exactly `0.0`, `-90.0` or `+90.0`. It is located by the
anchor, never by record offset: the offset shifts between record shapes and
some same-prefix records use a different layout. A value outside the three
is skipped, not rounded.

**How it was found.** Session 12 decoded lean-left from a bone quaternion
component. Session 13's corpus check found that component shared by other
poses (one stationary Kapkan read 62.8% of a round as leaning) and paused
the feature. Session 14 fixed that with the full pose quaternion and
falsified the yaw-entanglement hypothesis (the quaternion is in the pawn's
own frame). Session 15's hunt for lean-right, which no recorded bone moves
for, found the signed field with a byte-level differential against the hand
log, and it superseded the pose detector before either shipped.

**Ground truth.** Border session 2: three lean-left and two lean-right
windows, exact to the logged second, including a hold through an un-ADS.
Oregon (`Match-2026-08-28_16-46-10-18612`, pinned): 21 runs alternating
sides, including a 486 ms tap. Zero false positives across walking,
sprinting, ADS, strafing, crouching and prone in both recordings.

**Corpus.** 1.7 million pawn ticks sampled: only the three values, 98 to
100% coverage on every body record shape, no record carrying the anchor
twice. 42% of ranked ticks are non-zero, which is peek spam plus angle
holding (median run 0.9 s, about 9 runs per minute per player); leaning
ticks move at a median 1.36 m/s with 3.7% above 4 m/s, against 41.7% for
centered ticks, matching the game's sprint-cancels-lean rule. Against the
session 14 pose detector on standing ticks, pose lean-left implies `-90` on
95.4% of ticks, and the pose saw only 66% of `-90` ticks (ramps, crouched
and moving leans).

**Gates.** Parity: net 100.0%, 130 reference-bug, 0 unexplained,
coverage 14/14, unchanged. Invariants: Tier 1 clean over 24 pinned and 20
rotating folders, every Tier 2 metric at or above its floor, all numerators
unchanged from 0.4.1.
The Tier 1 `lean.unsorted` check, first exercised this version, flagged 58
defuser-plant clock restarts that `trace` and `yaw` carry identically, and
now allows an upward step only in a round with `DefuserPlantComplete` and
only inside the 45 s bomb timer. `positionAttribution` floor re-seeded 90.8
to 90.69 and `pinnedMatches` 23 to 24 for the pinned Oregon recording:
numerator unchanged at 701 (701/772 to 701/773), its solo custom-game pawn
does not attribute, corpus dilution not a regression, recorded in
`eval/invariant-floors.json`.

**Not decoded.** Lean amount is not in this field (it is a direction), and a
second `+-90` pair field 272 bytes apart that lights up on strafing is a
lead for movement states, not part of this change.

### shotRays ownership: wider owner-record family recovers previously-unlinked weapons (2026-08-28, issue #42 investigation)

`PARSER_VERSION` 0.4.1.

`build_ownership_map` (`recparser/rays.py`) matched only the literal `f014`
sub-tag on `607385fe` weapon-channel records. Investigating issue #42 (a
player's `shotRays` going fully silent for a whole round despite real
`shots[]` pulls) found a wider owner-record family sharing the same
repeated-pawn payload shape: the sub-tag's low byte is one of
`{0x10, 0x14, 0x18, 0x1c, 0x1f}`, with a variable high byte per weapon or
gadget slot; `f014` is one member. Verified against 6 real matches (ranked,
custom, controlled 1v1, Border) with zero disagreements between the wider
family and the existing `f014`-only mapping on handles both cover, and many
handles resolved only by the wider family and never by `f014` at all.
`OWNER_SUBTAG_LOW_BYTES` replaces the exact `f014` match.

**Gates.** Invariants over the 23-match pinned corpus, this change's actual
effect (every other Tier 2 metric, including `shotAttribution`, is unchanged
numerator and denominator): `rayAttribution` 88.05% -> 90.6% (17381 -> 17883
of 19739), `rayHandleShare` 88.8% -> 99.8% (15434/17381 -> 17847/17883, nearly
every attributed ray is now handle-linked rather than geometric fallback),
`rayShotLink` 30.84% -> 30.96%. `rayTarget` fell 75.12% -> 75.02% (14828 ->
14808 of 19739) as a direct, verified consequence: `_closest_candidate` only
excludes a ray's own shooter from target candidacy once the shooter is known,
so the 502 newly-attributed rays got that exclusion for the first time and 20
lost a target self-exclusion should have blocked all along, the same
mechanism as the 2026-08-27 `rayTarget` re-seed reaching rays it could not
previously see. `rayTarget` floor re-seeded 75.12 -> 75.02
(`eval/invariant-floors.json` records the numerators). Port parity
unaffected: net 100.0%, 130 reference-bug entries, 0 unexplained.

Issue #42 itself (a Glaz OTs-03 weapon whose `RAY_TAG` records have a
variable-length preamble the fixed item-list offset misreads, and a Tachanka
DP27 weapon whose entities are correctly owned via this wider family but never
emit a `RAY_TAG` record at all) remains open; this change only recovers the
ownership-link half of the investigation.

### shotRays hit link and target block (2026-08-27, issue #40)

`PARSER_VERSION` 0.4.0.

Each `shotRays` entry gains `hitIndex` (index into `hits[]` of the hit the bullet
caused, or null), `hitLink` (`"geometric"` or `"time-only"`, null with
`hitIndex`) and `target` (`{"player", "missDeg", "distanceM"}`, or null). For a
ray with `hitLink` `"geometric"` the target is the linked hit's victim, by
construction; for every other ray it is the living named player the aim points
closest to within 20 degrees, never the ray's own shooter. Nothing existing
changed.
Spec: `docs/specs/2026-08-27-shot-rays-hit-link-design.md`.

**The rule uses no names.** A hit claims the unclaimed ray within 0.5 s whose
aim points closest to the victim's 1.8 m body segment on the position trace,
within 10 degrees. `hits[].shooter` is wrong for some non-fatal hits (issue #28)
and the ray's pawn name is wrong for some fatal ones (issue #37); geometry is
exact on both sides. An untraced victim links time-only when exactly one ray is
within 150 ms; several rays leave it unlinked and counted as ambiguous.

**Ground truth.** On the controlled 1v1 every hit that has a ray links (4 of 4);
the other 4 have no ray in the file at all, a Part 1 ray-channel gap recorded in
findings session 6. On the Chalet ranked match 81 of 93 traced hits link, median
0.6 degrees. Chalet round 1, 23 of 30 hits linked geometrically, is pinned in
`tests/test_rays_integration.py`.

**Census.** `_census.shotRays.hitLink` counts hits total, geometric, time-only,
ambiguous, no-ray, unlinked-traced, links on unattributed rays and
`linkedVictimNotClosest`; `raysWithTarget` counts targets. A linked ray's target
is its victim by construction, so `linkedVictimNotClosest` is what measures the
divergence: how often another candidate sat at a smaller angle. Over the whole
Chalet match: 81 geometric, 1 time-only, 21 ambiguous, 4 no-ray and 9
unlinked-traced of 116 hits, 3 linked victims that were not the closest, and
1007 of 1491 rays carrying a target.

**Gates.** Invariants: Tier 1 clean with seven new checks (`ray.hit-index-*`,
`ray.hit-link-mismatch`, `ray.bad-hit-link`, `ray.geometric-link-target-mismatch`,
`ray.target-*`); new floors `hitLink` 65.21% (1108 of 1699 hits linked) and
`rayTarget` 75.12% (14828 of 19739 rays) seeded from this run; the Chalet match
pinned, `pinnedMatches` 22 to 23. Pinning Chalet enlarged the corpus and diluted
four existing floors, re-seeded by explicit decision with every numerator higher
than before: `causeResolution` 67.27 to 67.04 (335/498 to 358/534),
`deathAlignment` 76.86 to 76.69 (362/471 to 385/502), `positionAttribution` 91.66
to 90.8 (662/722 to 701/772) and `rayAttribution` 89.13 to 88.05 (16264/18248 to
17381/19739). Parity: net 100.0%, 130 classified reference-bug entries, 0
unexplained (raw 95.78%, 2954/3084).

### shotRays shooter from the file's ownership link (2026-08-25, issue #28)

`PARSER_VERSION` 0.3.1.

`shotRays[].shooter` now comes from the weapon-to-pawn ownership link the file
carries, falling back to the geometric method only when the link cannot name the
shooter. `attribution` gains the value `"handle"`; `shooterUnknownReason` gains
`"unnamed_owner"` for a bullet whose owning pawn the parser could not name
(issue #37). No field was renamed or removed. Spec:
`docs/specs/2026-08-25-ownership-link-attribution-design.md`.

**The decode.** The link is the `607385fe f014` sub-tag family, owned by the
ray-item channel and keyed by the channel handle (not a single sub-tag), with
the owning pawn handle repeated twice in the payload (findings session 5). Each
record maps the weapon entity to the pawn firing it, so `shotRays[].shooter` is
a file-exact decode where the pawn resolves to a name.

The link is exact where it resolves and covers shooters the geometric method
left blank. A pawn that resolves to an empty username falls through to geometry
with `shooterUnknownReason` `"unnamed_owner"` rather than being labeled a named
handle with no shooter. The remaining limit is pawn to player naming (issue
#37), now the sole bottleneck for named-shooter coverage.

**Gates.** Invariants: Tier 1 clean including three new attribution-method
checks (`ray.bad-attribution`, `ray.bad-unknown-reason`,
`ray.handle-without-shooter`); `rayAttribution` re-seeded upward from 77.63% to
89.13%, new `rayHandleShare` 88.71% (share of attributed rays resolved by the
link, not geometry). pinnedMatches 22. Parity harness unchanged at net 100.0%.

### shotRays: one aim ray per bullet (2026-08-25, issue #39)

`PARSER_VERSION` 0.3.0.

New round key `shotRays`: per bullet, `timeSecs`, `shooter`,
`shooterUnknownReason`, `attribution`, `origin`, `direction`, `yawDeg`,
`pitchDeg`, `rangeM`, `shotIndex`. Spec:
`docs/specs/2026-08-25-shot-rays-design.md`.

**Framing decoded.** The ray lives in a movement-section record tagged
`607385fe 38010100`, one handle per weapon entity, as kind `06` items of a
small typed list after a 122-byte header (findings session 4). The item
grammar consumes every byte of 2,680 of 2,680 solo records and 11,490 of
11,530 ranked; the 40 leftovers carry no rays and are census entries. Every
spurious non-shot ray sits under other tags and is excluded by construction.

**Bullets are exact.** Consecutive identical direction per handle is one
bullet: 14, 51 and 94 on the Oregon rounds against 14, 49 + 2 warm-up shots
and 94 written down before parsing.

**Attribution is geometric** (nearest position trace within 1.5 m, runner-up
at least 2 m farther) and labeled as such; `rangeM` is null at or above
150 m, the no-hit cap.

**Two fixes the gate found.** The no-hit cap arrives as a float32 one or two
ulps below 150.0 (149.99997 and 149.99998), so `rangeM` now nulls any value
that rounds to 150.00 instead of emitting the cap as a range. Lone
zero-direction ray samples (5 in the corpus) are not bullets; `group_bullets`
skips them and counts them in a new census key `zeroDirectionItems`.

**Gates.** Invariants: Tier 1 clean including five new `ray.*` checks; new
Tier 2 floors rayAttribution 77.63% (14166 of 18248 rays), rayShotLink
29.18% (5324 of 18248), pinnedMatches 22. Parity harness unchanged at net
100.0%. `shotAttribution` was re-seeded from 50.6 to 50.23: pinning the Oregon
solo match added 162 shots with nothing to attribute to the denominator while
the numerator stayed at 10918, a corpus change rather than a regression. The
exception is recorded in the floors file note.

### Phase 5 research: the per-shot aim ray is decoded (2026-08-24, issue #38)

No `PARSER_VERSION` change. This is research plus tooling; no parser output moved,
and both gates are unchanged (invariants Tier 1 clean with every Tier 2 metric at
its floor, parity net 100.0% with zero ours-bugs).

**What it is.** A 50-byte record in the movement section, emitted as a burst of
byte-identical entries per trigger pull:

```
+0   f32 x3   world origin point at the player, weapon height
+12  f32      1.0
+16  f32 x3   unit aim direction
+28  f32      0.0
+32  f32      distance (interpreted as a raycast hit distance)
+36  f32      the same distance minus 0.66
+40  u32      1
```

**How it was validated.** A controlled Oregon recording with the facts written
down before parsing. All 14 trigger pulls map one-to-one onto bursts. Clamped look
angles decode to exactly plus and minus 75.00 degrees, Siege's real vertical limit,
from ground truth that asserted only clamp identity and ordering. Headings
reproduce across two blocks within 0.25 degrees. Hit distances corroborate
independently: down-clamps return floor distance at eye height, open-sky up-clamps
return a sentinel, and an up-clamp taken under a ceiling returns the ceiling.

**What it measures.** Uncompensated magazines climb about 30 degrees of pitch where
compensated ones stay inside 2.5. The two weapons separate on climb rate
(1.579 against 1.201 degrees per shot) and on cadence (861 against 798 RPM,
matching their real 860 and 800 fire rates). Confirmed structurally in a ranked
ten-player round.

**Three consequences beyond the original question.**

- **Pitch is decoded.** Phase 3 session 11 hunted a pitch signal and falsified
  every cheap hypothesis: both named bones, a blind byte scan in three numeric
  formats, and the property-log region. It was attached to shots in the movement
  section rather than to ticks.
- **Issue #28 has its first working signal.** The firing origin resolves a unique
  candidate shooter for 86.9% of bursts in a ranked round. That is geometric
  uniqueness, not verified correctness, since that round has no hand-written
  ground truth. The named next measurement is a kill-event cross-check.
- **The `shots.py` undercount is now characterized exactly.** Burst counts equal
  rounds actually fired in all five firing events. The parser misses exactly one
  shot per round, the round-start chambered round, and not one per magazine: a dry
  reload does not chamber an extra round, so an emptied 25-round R4-C magazine
  reloads to 25 rather than 26.

**Ships.** Four tested research instruments (`recoil_gt`, `recoil_census`,
`recoil_triple_scan`, `recoil_correlate`), a reproduction script
(`scratch_phase5_rays.py`), the ground-truth file, and a two-session findings
document. **No decoder.** Productionizing this into parser output needs its own
spec, and `shotAttribution` sitting at a 50.6% floor is the obvious first
consumer.

**Recorded limits.** The census lens is live-region-only by construction, so its
negative result says nothing about the movement section where the record actually
lives. The yaw cross-check needed a fixed 90.01 degree frame rotation fitted on
R01, since checked against R02 independently at 49 of 51 bursts. The record's
outer framing and signature are not yet decoded.

### Hit shooter attribution: exclude the victim's own team (2026-08-24, issue #28)

`PARSER_VERSION` 0.2.15.

Non-fatal hit records could name a shooter who did not fire the shot. Found by
the project's first accuracy test against a real 10-player matchmaking game:
a play-by-play was written from parser JSON alone, sealed, and then checked
event by event against the in-game Match Replay viewer by the recording player
(match `0c3c0235-...`, Chalet ranked, four of five rounds reviewed).

**The kill path was already sound.** All 30 kills in the reviewed rounds are
correct on killer, victim, time and headshot flag, and all 19 named kill causes
are correct. Fatal hits resolve through `attribute_kill_shooter`, which is
bridge-only and untouched here.

**The non-fatal path was not.** `attribute_shooter` collects every weapon whose
ammo burst brackets the hit's timestamp and returns whichever fired closest in
time. The candidate pool is the weapons we managed to identify, not the
plausible shooters, and `weapon_to_shooter` covers roughly a quarter of
entities. When the real shooter's weapon is unmapped, a bystander's mapped
weapon wins by default. In the reviewed match one player was credited with two
other players' hits while he was shooting rotation holes in a wall, and another
was credited with hits in *both* directions of a firefight he was not in, while
shooting a jukebox elsewhere.

Candidates on the victim's own team are now dropped from the pool, in the same
shape as the existing self-exclusion. A pool that is entirely teammates returns
`same_team_only` rather than naming one; a pool with a real opponent still
resolves to that opponent. A shooter absent from the team map keeps its
candidacy, since unknown is not the same as same-team.

Measured on the reviewed match, against the 37 adjudicated records that carried
a shooter:

| | Before | After |
|---|---|---|
| Confirmed-correct attributions kept | 23 | **23** |
| Confirmed-wrong attributions | 14 | **6** |
| Precision on the adjudicated set | 62.2% | **79.3%** |
| Same-team attributions | 13 | **0** |

Corpus-wide (178 unique rounds, 2082 non-fatal hits) this removes 167 of 1241
attributions, 13.5%. Both gates are unchanged: invariants passes with no Tier 1
violations and every Tier 2 metric at its floor, and the parity harness holds at
raw 95.78% / net 100.0% with 0 `ours-bug`. `shotAttribution` is unmoved at
50.6%, because `shots.py` resolves an entity it already knows and never goes
through this path.

**What this does not fix**, recorded so it is not mistaken for solved:

- Three of the nine confirmed misattributions were cross-team and survive.
- Gadget damage-over-time is still attributed to live shooters (#34). One Gu
  mine tick moved from a same-team wrong answer to a cross-team wrong answer,
  which is *less* visible to the same-team check proposed in #35.
- A blanket "refuse when any unidentified weapon was also firing" guard was
  measured and **rejected**: it reaches 100% precision but destroys 13 of the 23
  confirmed-correct records to catch the last three errors, and the
  bracketing-to-mapped profiles of correct and incorrect records overlap too
  heavily to separate on a threshold.

### Ground-truth doctrine: correctness comes from controlled recordings (2026-08-24)

This branch changes what the project treats as ground truth. Correctness now
comes from controlled recordings with the facts written down before parsing,
gated by a new invariants eval. The two external references are reclassified:
r6-dissect is a port-parity baseline for the ported subset, and the stored
r6data responses are a name-string corpus only.

**The r6data differential eval is retired.** Its last scored run measured raw
28.17% / net 28.26% with 16768 unexplained mismatches. A 200-entry sample of
the unexplained set found 181 `shots` entries and 19 `hits` entries, every one
of them "ours only", meaning this parser emits data the reference simply lacks.
That is a statement about the reference, not about the parser. The eval also
never gated anything: its runner returned exit code 0 unconditionally. Its
triage file held 889 entries, of which 763 were orphaned, and 637 of those
carried the note "gadgets not in this slice's scope (session 7)". A reference
that is mostly missing, a triage file that is mostly orphaned, and a gate that
cannot fail is not ground truth. No r6data percentage will appear in future
entries. `eval/reference-r6data/` is retained solely as the derivation corpus
for `recparser/weapon_names.py` and `recparser/gadget_names.py`.

**A two-tier invariants eval is the new primary gate**
(`eval/run_eval_invariants.py`), scored over 44 unique match names (21 pinned,
23 rotating). Tier 1 is five structural invariants gated at zero violations,
and the whole corpus currently passes clean:

- referential integrity: every username referenced by hits, shots, loadouts,
  or positions resolves to a roster player
- loadout cardinality: a player carries at most one loadout block per round
- death cardinality: a player is the victim of at most one kill-feed Kill
  event per round
- team consistency: exactly two teams, exactly one winner, disjoint roles, and
  the win condition sits on the winning team
- shot-kill agreement: a shot recorded as fatal has a matching kill-feed victim

Tier 2 is coverage floors, seeded at exactly the measured baseline over the
pinned subset only (the MatchReplay directory rotates, and a rotating
denominator would produce false failures): causeExtraction 100.0,
loadoutAttribution 97.77, killsAccounted 96.59, positionAttribution 91.66,
deathAlignment 76.86, causeResolution 67.27, shotAttribution 50.6. A floor may
never be lowered, and a `knownViolations` count may never be raised, to make
the gate green; both prohibitions are now hard rules in `CLAUDE.md`. Spawn
plausibility deliberately stays in `eval/run_eval_positions.py`, reported but
not gated, because it needs cross-player centroids that do not fit the
per-round numerator/denominator shape the gated metrics share.

**The r6-dissect parity eval is unchanged** at raw 95.78% / net 100.0%, with
130 classified reference divergences, 0 unexplained and 0 orphaned. It is
reframed, not rescored: every one of its 130 triage entries carries the
verdict `reference-bug` and not one is `ours-bug`, so it measures parity with
the ported subset rather than correctness. It still gates.

**The README positions figures are refreshed, and two of the three also moved
for a real reason.** The README still showed the 2026-07-20 figures
(attribution 84.39%, death alignment 78.12%, spawn coherence 93.1%), so most
of the movement is staleness. In addition, extracting the shared metrics into
`eval/metrics.py` fixed a pre-existing bug in `eval/run_eval_positions.py`: a
match carrying a nameless roster player let a targetless kill resolve to
`by_name[""]`, pseudo-matching the nameless trace and counting a meaningless
pairing as an aligned death. On the runner's current corpus that fix moved
attribution from 90.18% to 90.21% and death alignment from 76.66% to 76.64%.
Death alignment goes down because the old number counted meaningless pairings
as aligned; that is an improvement in measurement accuracy, not a parser
regression.

A second measurement correction in the same runner:
`eval/run_eval_positions.py` deduplicated its folder set by path rather than
by name, so the 8 match names that sit under two roots (an archived copy
alongside the live game directory) were scored twice, double-weighting those
matches in every figure. Every other corpus runner already deduplicates by
name; this one now does too. The README carries the figures from the
deduplicated corpus: attribution 90.44% (up from the double-counted 90.21%),
death alignment 76.64% (unchanged), and spawn coherence 93.26% (down from the
double-counted 93.4%), dated 2026-08-24. This too is a measurement-accuracy
correction, not a parser change.

`PARSER_VERSION` is unchanged at 0.2.14: no parser output changed anywhere on
this branch. The README usage example's stale `parserVersion` 0.2.8 is
corrected to 0.2.14.

### Loadout slot order is not fixed, so blocks are bounded by signatures (2026-08-23, issue #32)

Custom-game matches (`matchType` 4) produced no loadouts at all: `loadouts` was empty
for every player in every round, so weapons, gadgets and reinforcement flags were all
missing.

The block was located by anchoring on the player's own `MeleeWeapon` slot and scanning
forward, which assumed that slot comes first. It does not. **Four slot orders occur in
the corpus**, and the melee slot is first in only two of them:

| Order | Blocks | Melee slot |
|---|---|---|
| `MEL OPG REI SEG SEC PRI` | 738 | first |
| `MEL REI SEC PRI SEG OPG` | 707 | first |
| `SEC OPG REI PRI SEG MEL` | 68 | last (custom games) |
| `SEC SEG MEL PRI OPG REI` | 11 | third |

- **Custom games decoded nothing.** With the melee slot last, scanning forward from it
  read only padding, so every field came back `None` and the block was discarded as
  uninformative. This is the reported bug.
- **Eleven matchmaking blocks decoded partially and silently**, which was not reported.
  With the melee slot third, the two slots before it were dropped - a secondary weapon
  and a secondary gadget went missing with no error.

The block is now bounded by spawn signatures instead, and slot order is not assumed at
all. The invariant that licenses this was measured across the whole corpus: **every one
of the 1524 signature-bounded spans holds exactly one of each of the six slot tags** -
never a partial set, never a doubled one. A second `MeleeWeapon` slot is therefore not
a block boundary and no longer ends the scan.

Measured effect across 178 corpus files: 17 files gain loadouts they previously lacked
entirely, 4 gain fields that were being dropped, and 157 are byte-identical. **No file
loses a field.** The differential eval is unchanged at raw 95.78% / net 100.0%, and the
r6data eval is unchanged at raw 28.17% / net 28.26%.

Verified against the two controlled recordings' written-down ground truth: all four
1v1 loadouts (Ace/AK-12, Lesion/T-5 SMG, Twitch/417, Kapkan/9x19VSN+PMM) and all six
DBNO-recording loadouts now resolve, with every operator gadget GID matching
`OPERATOR_GADGET_IDS` so attribution runs its normal GID path rather than a fallback.

A note on the earlier diagnosis: the 437-vs-117 anchor distance recorded on the issue is
real, but it is a consequence of the reordering (the melee slot sits at the end of the
block in custom games), not an independent cause. Widening the search window alone was
measured to find the blocks and still decode every field as `None`.

- `PARSER_VERSION` 0.2.13 -> 0.2.14: `loadouts[]` gains entries in custom-game rounds
  and gains previously-dropped fields in 4 matchmaking rounds, so Siege Coach must
  re-ingest.

### Non-combat HP changes are no longer hits (2026-08-23, issues #30, #31)

A second controlled recording, this one built around DBNO states (Doc revive, an
environmental fall death, and a bleed-out), found three real defects and falsified one
earlier claim. Ground truth was written down before parsing, as with the first.

- **HP increases were being reported as hits.** A Doc stim took the victim from 11.8 to
  130 HP and that increase was emitted as a hit; corpus-wide **302 of 3370 hits were
  increases** - revives, stims, Rook plates. A hit is damage, so an increase is never
  one. Dropped.
- **Doc overheal decay was being reported as hits.** After the stim the overheal decayed
  130, 129, 128 ... 122, one point per second, and every tick became a hit. That single
  round went from 13 real hits to 22. Records above the player's own base max HP that
  fall by exactly one are now dropped; real damage while overhealed is a weapon-sized
  drop and is kept. 34 such ticks corpus-wide.
  - Subtlety worth recording: the base max must be the **minimum** `maxHp` across a
    victim's records, not the maximum. An overheal record carries the raised max as its
    own `maxHp` (130 against a real 110), so taking the maximum makes the overheal its
    own baseline and nothing ever looks overhealed.
- **Environmental deaths were flagged as downs.** A player who fell to their death
  produces a `Death` feed event, not a `Kill`, and it names the victim in `username`
  rather than `target`. The DBNO check consulted only `Kill`, so a real death was
  reported as a DBNO. Both event types now count.
- **A death after a down had no hit record.** The recording has a player downed at 40s
  who bled out at 3s, 37 seconds apart. Derived fatal hits were skipped for any victim
  holding a zero-HP record anywhere in the round, so the death went unrepresented - 68
  corpus kills with it. The check is now scoped to the kill's own moment, and the state
  timestamp is only trusted when it belongs to that kill rather than to the earlier down.
- **Correction to the issue #31 claim that revives return at exactly 20.0 HP.** That
  holds for the 23 ordinary revives in the corpus but not in general: a Doc stim returns
  130. `isDBNO` never depended on it - it is derived from the kill feed - but the
  supporting evidence was overstated and is corrected here.
- Measured over the corpus: kills fully accounted **91.8% to 95.3%**, kills with no fatal
  record at all **0.9% to 0.7%**, and `kills > hits` rows **38 to 24** of 646.
- The recording now decodes exactly against its written ground truth in all three rounds,
  including the down, the stim revive, the fall death and the bleed-out.
- Evals: r6-dissect unchanged at raw 95.78% / net 100.0%, triage not regenerated. r6data
  raw agreement 28.01% -> 28.17%.
- `PARSER_VERSION` 0.2.12 -> 0.2.13: `hits[]` loses non-combat records and gains derived
  deaths after downs, so Siege Coach must re-ingest.

### Shot counting: a decrease of N rounds is N shots (2026-08-23)

- First ground truth this project has had for shot counts. A controlled 1v1 custom game
  was recorded to order (Border, two rounds), with both players emptying counted
  magazines into a wall and every engagement written down beforehand.
- **Hits validated exactly.** 5 hits in round 1 and 3 in round 2, matching the recorded
  breakdown on victim, ordering and timing to within a second of a stopwatch, including
  the round-2 headshot kill and its attribution. Kill counts matched too (0 and 1).
- **Shots were undercounting, from two separate causes.** The magazine counter does not
  always step by one - the recorded 9x19VSN ran `29,28,27,26,24,...` and
  `10,9,8,7,6,4,...` - and each skipped value is a real round that left the magazine.
  Crediting one shot per decrease cost 14 of that entity's 62 known shots. A decrease of
  N now yields N shots, sharing the timestamp of the reading that revealed them, as
  distinct objects so the closest-ms-wins cross-link still keys on `id()` correctly.
- Measured against the recording: round totals go from 122 to 125 of a true 130, and
  from 91 to 102 of a true 108. Error improves from -6.2% and -15.7% to -3.8% and -5.6%.
- **Known residual, deliberately not corrected.** The remaining ~4% is one untracked
  shot per magazine: the counter excludes the chambered round. Adding one per magazine
  start lands within 1 of truth on all five known entities but overshoots on two, which
  is a guess about weapon mechanics rather than a measurement, so it is documented in
  `_extract_shot_events` instead of applied.
- **Format finding.** The recording's reload targets are 30, 20 and 8, while the corpus
  shows 31 and 21 for the same weapons. That is Siege's tactical-versus-dry reload:
  reloading with a round chambered refills to magazine+1, reloading from empty refills
  to magazine only. The recorded sizes (30+1, 20+1, 8+1) confirm it, and it explains why
  every corpus-derived capacity came out one above the real magazine.
- Two real-data test counts move as a result, both describing the same entities as
  before: Calypso R01 ItzzSpencee 40 -> 57, Border R01 BallCradler 106 -> 135. The old
  figures counted decrements, not rounds. The superseded test asserting a decrease of 10
  is a single shot is retired - its premise is falsified by the recording.
- Evals: r6-dissect unchanged at raw 95.78% / net 100.0%, triage not regenerated. r6data
  raw agreement 27.72% -> 28.01%.
- `PARSER_VERSION` 0.2.11 -> 0.2.12: `shots[]` counts change, so Siege Coach must
  re-ingest.

### hpAfter == 0 means downed-or-dead: new isDBNO flag (2026-08-23, issue #31)

- `hpAfter == 0` was treated throughout as "died". It is not: it covers DBNO downs too,
  and a down is revivable. Proven from the corpus - 23 zero-HP records are followed by
  the same victim's HP going positive again, at **exactly 20.0 every time**, which is
  Siege's revive value. A further 4 apparent revivals return 37/66/85/92 and do have a
  feed kill at the zero; those are tracker-handle reuse after death, the same recycling
  `_build_identity_chain` already guards against, and not revivals. The split between
  the two is completely clean.
- New `isDBNO` field on every hit, true when the kill feed does not corroborate a death
  for that victim at that moment. Corpus-wide: 1090 zero-HP records, 983 deaths, 107
  downs.
- `DBNO_KILL_TOLERANCE_S = 3.0` is budgeted rather than fitted: `KILL_BRIDGE_MAX_LAG_MS`
  already establishes that a kill-confirm trails its terminal hit by up to 2s, and the
  kill feed truncates its time to whole seconds, adding up to 1s more. An initial 1.5s
  value fitted to the raw gap histogram was wrong and is recorded as such in the code -
  it split 36 real deaths whose records sit 1.7-2.2s from the feed entry.
- Fixed a latent correctness bug this exposed: `is_kill` matched `(shooter, victim)`
  anywhere in the round with **no time scoping**, so a down whose victim was finished
  much later by the same shooter was reported as the kill itself. A record that the feed
  does not corroborate as a death at that moment is now never `isKill`. Contradictory
  records (both `isDBNO` and `isKill`) go from 36 to **0**, and an integration test pins
  the invariant.
- The `e788f6a5` state property was investigated as a possible DBNO marker and
  deliberately **not** used. It does not discriminate: value 4 accompanies death in 215
  of 289 cases but also appears on revivals and on players never killed, and value 3
  appears in both populations. Corpus distribution `{0: 38, 2: 73, 3: 138, 4: 926}`,
  meanings still unknown.
- The r6-dissect differential eval is unchanged at raw 95.78% / net 100.0%; the triage
  file was not regenerated. The r6data eval is unchanged at 27.72%, as expected - that
  reference's own `isDBNO` is documented as fabricated, so it carries no signal here.
- Note on corpus measurements: Siege rotates its `MatchReplay` folder at 30 entries, and
  a new recording landed mid-session, so raw corpus totals taken hours apart differ by a
  round or two. The differential evals read a committed fixed reference set and are
  unaffected.
- `PARSER_VERSION` 0.2.10 -> 0.2.11: `hits[]` gains `isDBNO` and some `isKill` values
  change, so Siege Coach must re-ingest.

### Derived fatal hits for kills the stream never records (2026-08-23, issues #30, #7)

- About a fifth of kills carried no `hpAfter == 0` record at all: 202 of 1055 across the
  local corpus. Diagnosed as a gap in the source, not the decoder. Corpus-wide **every one
  of 3576 in-region `252676c9` occurrences is 23-form / type `0x04` and already decoded**,
  with no form or type-byte variant anywhere, so nothing was being skipped. The victim's HP
  trace runs right up to the kill - 186 of 193 such victims have their last hit within 5s of
  the kill-feed death - and simply stops at a nonzero value, anywhere from 1-9 up to 70-79.
- Three other candidate causes were measured and ruled out before concluding that. The
  killstats bridge resolves 1022 of 1022 kill anchors, so it drops nothing. Replication
  relevance does not explain it: fatal-record presence is 82.6% for kills involving the
  recording player, 80.3% for their team and 100% for neither, which is no difference.
  Gadget, melee and ability kills do not explain it either: affected rows are 64.4%
  gun-caused against 62.9% for normal rows.
- Fix: one fatal `Hit` is now derived per kill whose victim never got a zero-HP record. This
  is not guessing at whether the blow landed - the kill feed independently establishes the
  death and the killer - it only fills in a record the stream withheld. The parts that are
  genuinely not measured stay absent: `damage` is `null`, because the missing span can cover
  several bullets, and `hpBefore` carries the last HP actually observed. Every such hit is
  flagged with a new `derived` field so consumers can exclude them; decoded hits report
  `derived: false`.
- A new `STATE_PROP` (`e788f6a5`), a per-player state transition, supplies a precise death
  timestamp where present, in place of the kill feed's whole-second rounding. It fires within
  0-1s of the death in 189 of the 202 affected kills. It is deliberately NOT used as a death
  marker on its own: it also fires on 280 of 385 kills that do record zero HP, and on 12
  players never killed at all. A derived hit is only ever emitted for a kill the feed reports.
- Shooter resolution for derived hits still prefers the killstats bridge over the feed's
  displayed name, matching `attribute_kill_shooter`'s existing policy on DBNO kills, where
  the bridge credits the downer.
- Measured effect over 181 rounds: kills fully accounted **73.6% to 91.8%**, kills with no
  fatal record at all **202 to 9** (0.9%, all victims whose tracker never resolved), and
  `kills > hits` rows **75 to 39** of 675 - below the 64 that predated the issue #28 work.
  The r6-dissect differential eval is unchanged at raw 95.78% / net 100.0%; the triage file
  was not regenerated.
- The r6data differential eval moved 27.82% to 27.72% raw. That reference is documented as
  incomplete on `hits[]` (it missed 6 of 9 kills in the ground-truth set), so adding
  genuinely-correct fatal hits that r6data itself lacks reduces agreement with it. Recorded
  rather than smoothed over, but not treated as a regression.
- Both footage-verified cases this was documented against now resolve: Border R01
  GreasyJam -> wiseIdea and Calypso R01 ItzzSpencee -> Konqcr, both headshots. Issue #7,
  open since phase 2 as a known limitation, is closed by this.
- Not addressed, split out as issue #31: there are 955 zero-HP records but only 853 kills
  matched to one, and 34 lost to unresolved trackers. The surplus is likely DBNO downs that
  were later revived, which would mean `hpAfter == 0` does not strictly mean "died".
- `PARSER_VERSION` 0.2.9 -> 0.2.10: `hits[]` gains entries and a new `derived` field, so
  Siege Coach must re-ingest.

### Weapon-to-shooter attribution rebuilt (2026-08-23, issue #28)

- Issue #28 was filed as "hit events are undercounted against shot events". That
  premise does not hold, and the investigation is recorded in the 2026-08-23 spec.
  Hit decoding is complete: every in-region `252676c9` occurrence decodes and
  resolves to a rostered player, nothing is dropped by any filter. Hit records are
  one bullet each - exact damages (from `hpBefore`, no chaining) span 12 to 49, no
  non-fatal HP drop anywhere exceeds 70, and total HP damage per round tracks the
  kill count. The externally-cited match cross-checks clean: r6.tracker.network
  reports 2 kills at 100% headshots, and the parser records 2 kills, 2 headshots
  and 2 hits, exactly the minimum those kills require. The "1 hit" row that
  prompted the issue came from an older parser version.
- The real defect was `build_weapon_shooter_map`. It walked the kill anchors and
  gave each one every still-unassigned weapon entity whose burst merely BRACKETED
  the anchor's ms. Bracketing tolerates `BURST_GAP_MS` between readings, so a
  victim still firing as they died sat inside their killer's window and had their
  entire round of gunfire credited to the killer. Measured over the 181-round
  local corpus: 74% of entity pairs sharing a shooter were firing simultaneously,
  which one player cannot do, and only 3.1 of 10 players per round got any weapon.
- Nothing in the packet stream names a weapon's owner. Seven structural avenues
  were ruled out and are listed in the spec so they are not re-derived: no property
  carries a weapon handle as its value, weapon entities carry only four properties
  and none is an owner, there are no `[u64 id][flags][handle]` binding records for
  weapons (unlike pawns), handle ranges are disjoint from pawn handles, no fixed
  relative byte offset holds, no `1b`-form relation touches a weapon, and the
  loadout block carries GIDs rather than handles.
- Two physical constraints replace the bracketing rule. A kill is caused by a
  bullet fired at essentially the same moment, so the killer's weapon must have a
  real trigger pull within `KILL_MS_TOLERANCE` of the anchor. The window is
  symmetric: both timestamps come off the same 70-140ms round clock, and
  quantization routinely puts the shot on the tick after the anchor. Measured over
  161 rounds, a one-sided window leaves 25.8% of anchors with no candidate at all
  against 8.9% symmetric, and symmetric isolates a single weapon more often (58.9%
  vs 46.4%). Second, one player cannot fire two weapons at once, so an assignment
  overlapping an entity that shooter already holds is refused.
- Neither constraint names an owner alone, since a firefight has several guns
  going off within 100ms of any kill. Confident anchors are resolved first: an
  anchor with exactly one candidate names that candidate's owner, and each entity
  so named then explains away its coincidental appearances at other anchors,
  iterated to a fixpoint. An entity that is the sole remaining explanation for two
  different shooters' kills is contradictory evidence and is claimed by neither.
  Border R01 is the worked example: BallCradler's total drops from a contaminated
  186 to 106, which is his own gun as identified by direct entity inspection, and
  the 80-shot entity that was his victim's no longer lands on him.
- Measured effect over 181 rounds: simultaneous-fire violations 394 to 0, and
  `kills > shots` rows 1 to 0. Independent corroboration from the r6data
  differential eval, which compares per-player counts against a separate source:
  raw agreement 25.0% to 27.82%, with 3462 fewer unexplained mismatches. The
  r6-dissect differential eval is unchanged at raw 95.78% / net 100.0%; the triage
  file was not regenerated.
- Honest cost, recorded rather than hidden: entity coverage falls from 47.3% to
  25.3% and players credited a weapon from 3.13 to 2.72 of 10, because the old
  coverage was substantially wrong rather than merely generous. `kills > hits`
  rows also rise from 64 to 75 of 675, since non-fatal hits that used to borrow a
  leaked weapon mapping now resolve to an honest unknown. That residue is a
  different mechanism - fatal-hit attribution runs through the killstats bridge,
  which drops anchors it cannot resolve - and is not addressed here. It is not
  explained by gadget, melee or ability kills: those rows are 64.4% gun-caused
  against 62.9% for normal rows, so the two populations are indistinguishable.
- `PARSER_VERSION` 0.2.8 -> 0.2.9: per-player `shots[]` and `hits[]` attribution
  changes, so Siege Coach must re-ingest.

### Packaging version derived from PARSER_VERSION (2026-08-23)

- `pyproject.toml` carried `version = "0.1.0"`, untouched since Phase 0, while
  `recparser.PARSER_VERSION` had moved on to `0.2.8`. The two had drifted by seven
  releases. Harmless so far only because Siege Coach installs this package editable
  and reads the constant directly (`current_parser_version()` imports
  `recparser.PARSER_VERSION`), so re-ingestion gating never consulted the packaging
  metadata. A built wheel, or anyone pinning a version, would have shipped `0.1.0`.
- The static version is gone. `pyproject.toml` now declares `dynamic = ["version"]`
  with `[tool.setuptools.dynamic] version = {attr = "recparser.PARSER_VERSION"}`, so
  the packaging version is derived rather than duplicated and the two cannot diverge.
  setuptools reads the attribute statically (AST, no import), so the build does not
  need the package importable.
- `tests/test_packaging.py` guards it: one test asserts no static `version` key and
  that `version` is declared dynamic, the other resolves the attr path named in
  `pyproject.toml` and asserts it equals `PARSER_VERSION`. The second catches the
  constant being renamed or moved, not just a hardcoded number reappearing.
- Siege Coach's venv had stale `r6-rec-parser-0.1.0` metadata; reinstalled editable,
  now reports `0.2.8`. Future `PARSER_VERSION` bumps leave that metadata stale until
  the next `pip install -e`, which is cosmetic because the re-ingest gate reads
  the constant, not the distribution version.
- No `PARSER_VERSION` bump: no parser output changes.

### Defuser plant attribution and win-condition placement (2026-08-22, issues #24, #25)

- Every `DefuserPlantComplete` named a defender, and the attacker win condition
  `DefusedBomb` was stamped on the defending team. Root cause: `read_defuser_timer`
  read a player id at a fixed `skip(34)` and matched it against each player's
  `dissect_id`. Across the 201-round local corpus that lookup resolved **0 of
  11,652** times, so no Start event was ever emitted and `lastDefuserPlayerIndex`
  never moved off its zero value - every plant and every disable was attributed to
  `Players[0]`, a defender in all 113 reference rounds.
- The id sits two bytes later than Go reads it and is the player's `handle`, not
  `dissect_id` - the same field confusion `read_atk_op_swap` already had to
  correct. That alone is not enough: the completion record carries no handle, so
  the acting player is now resolved through the defuser entity itself. The
  countdown property is not defuser-exclusive (a round can carry a second entity
  counting down an interrupted disable), so the owning entity is recovered from
  its `23`-form header, then matched against the held-item property `27c08dca` to
  find who was carrying it.
- Corpus result: **26 of 26** plants now resolve to an attacker and **3 of 3**
  observed disables to a defender, from 0 of 26 and 0 of 4.
- A third fault: one round retransmits its final `"0.002"` tick 18KB later, and
  the sticky `planted` flag turned that duplicate into a phantom
  `DefuserDisableComplete`. Completions are now deduplicated per entity.
- `winCondition` is no longer taken from the defuser event's player. A completed
  plant is decided by whether it was disabled, and the scores already record that,
  so the condition follows the score-derived winner's role. This also ends the
  double-winner rounds: Go set `won = true` on top of the score-derived winner,
  leaving BOTH teams won in 18 of the 113 reference rounds. Corpus now reports
  **0** double-winner rounds across 201, with `DefusedBomb` on Attack (22) and
  `DisabledDefuser` on Defense (4). The rule is also more robust than event
  detection: one round's disable is interrupted 0.025s from completion with the
  final tick never recorded, and the score still names the defenders correctly.
- `Defuser*Start` events are still not emitted. They would belong on a channel's
  first tick, but `st.time` is stale at those records often enough that 14 of 29
  would date a start after its own completion. That staleness also affects the
  existing completion timestamps and matches the reference exactly, so it is
  filed separately rather than papered over here.
- Unresolved ids no longer serialize as a literal `Operator(<id>)` / `Map(<id>)`
  string. A consumer cannot tell that apart from a real name, so a table that had
  not caught up with a new season was undetectable downstream, and one such
  placeholder reached a player as an operator name. The `{name, id}` pair now
  carries `"name": null` plus `"unresolved": true`, matching the shape `cause`
  already used. **Breaking for consumers that read `.name` as a string.** The
  reported id `444310693746` (Solid Snake) has resolved since v0.2.4; the corpus
  emits zero placeholders today, so this closes the class, not an instance.
- `eval/compare.py` now compares `winCondition`, which was uncovered - which is
  how an attacker win condition sat on the defending team in every plant round
  without the gate noticing. 33 new reviewed `reference-bug` triage entries, each
  verified against its own round's rosters and scores before being written.
- Eval: raw 95.78% (denominator grew with `winCondition`), **net 100.0%**,
  unexplained 0, orphaned 0, coverage 14/14 against the floor.
- `PARSER_VERSION` 0.2.7 -> 0.2.8: output changes.


### Differential eval restored as a regression gate (2026-08-12, issue #21)

- `eval/run_eval.py` reported 96.71% while the roadmap claimed 100.0%, and had
  silently stopped gating the two fields where this parser deliberately diverges
  from the frozen r6-dissect reference: a genuine regression in `map.name` or
  operator attribution was indistinguishable from the known divergence.
- New `eval/dissect-triage.json` classifies all 97 divergences (30 `map.name`,
  67 `player.operator`) as `reference-bug`, keyed on their exact observed detail.
  Raw stays 96.71% (2849/2946); net reads 100.0%; unexplained is 0. Because the
  key includes the observed value, a real regression produces a different key and
  resurfaces as unexplained. Field exclusion was rejected - it would have restored
  a clean 100% while permanently blinding the eval to those fields.
- `compare_round` now returns `(field, detail)` pairs so mismatches can be keyed;
  `apply_triage` moved to a shared `eval/triage.py`. `eval/run_eval_r6data.py` is
  behaviourally unchanged, verified by an A/B control: the eval was run with the
  change in place and again with the `eval/compare_r6data.py` edit stashed, and
  the two runs reported identical figures. A committed baseline was NOT used -
  the newest committed result predates five parser versions, and because triage
  entries key on exact detail strings, parser changes necessarily shift which
  entries match, so no run on today's parser can reproduce it.
- The runner also dropped the 15 reference-less matches without a word. It now
  reports coverage (14/29 present), names every skipped reference, and fails
  against a committed floor in `eval/reference-floor.json` if coverage drops
  further. The 15 lost their `.rec` to MatchReplay rotation and can never be
  scored again.
- `run_eval.py` now exits non-zero on unexplained mismatches or lost coverage,
  which is what makes it a gate rather than a report.
- Two options considered and closed: preserving the surviving samples was already
  done (all 14 are outside the rotating directory), and regenerating the reference
  JSONs is a proven no-op - re-running the patched exe reproduced a committed
  reference exactly, because the divergence is between our parser and dissect, not
  between old and new dissect output.
- No `PARSER_VERSION` bump: no parser output changes.

## v0.2.7 - kill cause: which weapon, gadget, or ability caused each kill (2026-08-12)

- `matchFeedback` Kill entries now carry `cause: {name, id}`. The id is the
  `f86cdd65` prop in the kill record's tail, past where the decoder previously
  stopped reading (the headshot byte); r6-dissect has no counterpart field.
  Decoded by a content-anchored TLV walk - every prop validated by its `0x22`
  tag, with a 20-prop ceiling - never by offset arithmetic, which is the
  failure mode v0.2.5 had to fix in `read_loadout_spawn`.
- Cause is strictly additive: the walk is exception-wrapped so a truncated or
  malformed tail yields no cause while the kill event is still recorded.
  Differential eval re-measured at 96.71% (2849/2946, 14 matches), unchanged by
  this work. See the eval-baseline note below.
- New `recparser/cause_names.py` resolves cause ids to names. Entries are
  admitted only by ground truth (a 12-round controlled match with causes
  written down before parsing) or by intersecting killers' resolved loadout
  items across every appearance of an id down to a singleton. Plurality voting
  was rejected: it produces known-wrong names. An id absent from the table
  resolves to `null`, never a guess.
- `70077334926` deliberately ships unnamed. It is ground-truth-confirmed for a
  Fuze cluster-charge kill, but 8 organic kills by operators who cannot use
  cluster charges carry the same id. Distinguishing the two contexts needs a
  DBNO-bleedout recording, which requires a third player and is not
  collectable in a two-player custom game. Tracked in issue #20.
- Eval (`eval/run_eval_cause.py`, 44 unique match folders, 1055 kills):
  cause-id extraction 100.0% (1055/1055), name resolution 65.78% (694/1055),
  controlled-match ground truth 12/12 rounds. The name table covers 37 ids
  (7 from ground truth, 30 derived from the corpus); 59 distinct cause ids
  remain unnamed.
- Eval-baseline note: 96.71% is the current measured differential baseline,
  not a regression from the 100.0% recorded on 2026-07-13. That older figure
  is no longer reproducible - only 14 of the 29 reference matches still exist
  locally, and all 97 mismatches are deliberate, documented divergences from
  the frozen reference (map-ID fix, `atk_op_swap` handling). Tracked in
  issue #21.
- `PARSER_VERSION` bumped 0.2.6 -> 0.2.7 to force re-ingestion.

## v0.2.6 — OPERATOR_GADGET_IDS coverage: final 6 operators (2026-08-05)

- Filled the last 6 gaps in `recparser/operator_gadget_ids.py`'s
  `OPERATOR_GADGET_IDS` (Iana, Oryx, Pulse, Sens, Skopos, Tachanka), closing
  the gap this session started with. Derived via a third method: controlled,
  single-round custom games (one operator picked immediately, no mid-round
  swap) where `derive_loadout_attribution`'s own single-leftover elimination
  paired the one real player against the one real loadout block - safe by
  construction, not a statistical vote, the same mechanism already trusted
  elsewhere in this table. Only possible after the two prerequisite bugs
  fixed earlier the same session (v0.2.4's operator-swap misattribution and
  v0.2.5's loadout-block detection gaps) - both blocked this data from being
  collectable at all before now.
- Skopos's GID (408633399920) resolves to an already-known name in
  `gadget_names.py`, PANTHEON SHELLS. The other five don't have a resolved
  name there yet (insufficient corpus samples under the existing name-
  correlation method) but are verified by raw GID, matching this session's
  earlier independent real-corpus candidates for each.
- `PARSER_VERSION` bumped 0.2.5 -> 0.2.6 to force re-ingestion.

## v0.2.5 — loadout-block detection is now content-anchored, not a fixed offset/counter (2026-08-05)

- Fixed `recparser/combat.py`'s `read_loadout_spawn`: gadget/weapon data was
  silently missing for controlled custom-game recordings even for a single,
  never-swapped operator pick - traced to two stacked, previously-unknown
  bugs, both now root-caused with real corpus evidence:
  - `LOADOUT_BLOCK_OFFSET` (a fixed 105-byte distance from the spawn-event
    anchor to the block's first byte) only held for real matchmaking.
    Bot-filled custom games consistently needed 185 bytes instead - a
    stable +80 byte shift, confirmed across every local custom-game round.
  - `SPAWN_COUNTER_LOADOUT` (required to equal exactly 494) isn't a fixed
    protocol constant - it's a running count of some preceding event type
    that drifts with unrelated prep-phase activity. A real recording needed
    498 for an otherwise perfectly normal block. This wasn't operator-
    specific: any player's block could silently vanish this way, including
    in the real corpus (not just customs) - likely the true explanation for
    every previously-unexplained "loadout block missing entirely" case.
  - Fix: anchor block detection on this player's own MeleeWeapon tag
    (confirmed always the block's first slot) found via a bounded content
    search from the spawn event, instead of trusting either magic number.
- Two more bugs surfaced once decoding actually worked on custom-game data:
  a genuine verbatim retransmission of the same loadout event at a far-away
  stream offset (byte-for-byte duplicate content, not just a nearby
  collision) now gets deduped by content instead of position; and a
  coincidental AUX-tag match inside zero-padding (gid exactly 0, never a
  real GameID in this format) is treated as absent, not a fake real value.
- `recparser/round.py`'s `derive_loadout_attribution`: a genuinely
  decoded-but-uninformative loadout block (nothing resolved) is now
  excluded from the "exactly one leftover" elimination count - it can never
  legitimately match a specific player, but was blocking otherwise-
  resolvable single-player rounds.
- Net effect, verified against 8 controlled custom-game recordings covering
  Oryx, Pulse, Tachanka, Skopos, Iana, and Sens (the six operators still
  missing from `OPERATOR_GADGET_IDS` as of v0.2.3): all 8 rounds now
  attribute cleanly with zero errors, each yielding a single, elimination-
  verified candidate gadget GID - unblocking that table (tracked
  separately, not filled in this change).
- `PARSER_VERSION` bumped 0.2.4 -> 0.2.5 to force re-ingestion.

## v0.2.4 — atk_op_swap now matches the correct player (2026-08-05)

- Fixed `recparser/events.py`'s `read_atk_op_swap`: mid-round operator swaps
  (a player changing pick during the attacker prep phase) were being matched
  to the wrong player, or silently dropped entirely, because the matching
  key (`ui_id`) is frequently identical across every player in a round - a
  shared placeholder, not a real per-player value. This is a faithful port
  of upstream r6-dissect's own logic, which the Go source itself flags as an
  incomplete "quick fix" (`player.go:96-97`). Found via controlled custom-
  game recordings with a known swap sequence (Twitch -> Buck -> Nokk): the
  final decoded operator stayed stuck on the very first pick.
- Root cause + fix: reverse-engineered a second, previously-unread 4-byte
  "handle" field that both the player record and the swap event carry for
  the same player - unlike `ui_id`, verified unique with zero collisions
  across all 104 local replay rounds / 968 real swap events. `HeaderPlayer`
  now carries this `handle`; `_read_player_inner` reads it the same way it
  already reads `dissect_id`; `read_atk_op_swap` matches on it instead of
  `ui_id`. Deviation from upstream Go, documented at the site per project
  convention (CLAUDE.md's "demonstrably buggy" clause).
- This directly affects correctness of the operator (and therefore loadout
  attribution) reported for any player who swaps operators during prep -
  real product impact, since this is what Siege Coach ingests.
- `PARSER_VERSION` bumped 0.2.3 -> 0.2.4 to force re-ingestion.

## v0.2.3 — OPERATOR_GADGET_IDS coverage: 13 more operators (2026-08-05)

- Root-caused the "some matches aren't fully extracting weapons" report: for
  most affected players, `recparser/combat.py`'s raw loadout-spawn scan was
  finding the block correctly the whole time - the drop happened downstream
  in `derive_loadout_attribution` (`recparser/round.py`), which can only
  place a loadout when the player's declared operator has an entry in
  `OPERATOR_GADGET_IDS`. 23 of 78 known operators had no entry at all, so
  any player using one of them was unconditionally dropped from output
  every time, regardless of whether the byte data was fine.
- Filled 13 of those 23 (Amaru, Capitao, Clash, Frost, Hibana, IQ, Jackal,
  Maestro, Maverick, Mira, Nokk, Rook, Sledge) using a ground-truth
  operator->gadget-name mapping the project owner supplied (Postgres
  export, `resources/operator_abilities.csv`, not committed), cross-checked
  against `recparser/gadget_names.py`'s already corpus-derived GID->name
  table - every GID was already independently decoded from real match data
  under an unambiguous name, this just linked it to its operator. See
  `recparser/operator_gadget_ids.py`'s module docstring for the full method
  and `tests/test_operator_gadget_ids.py::test_newly_filled_operators_resolve_to_known_gadgets`.
- Corpus-wide impact (49 local matches, `tools/research/
  scratch_second_placeholder_scan.py`): unresolved loadout-attribution
  rounds dropped from 128 to 99 (128 = every round with an unmatched player
  after excluding the two already-handled special cases, Solid Snake
  placeholder and Sentry/Striker). The remaining 99 are a mix of: 6 more
  operators (Iana, Oryx, Pulse, Sens, Skopos, Tachanka) whose gadget GID
  isn't decoded anywhere yet (needs real byte research, not just a lookup),
  and a small number of **confirmed genuine header-corruption cases** -
  same defect class as the already-documented Solid Snake placeholder
  (`SOLID_SNAKE_PLACEHOLDER_ID`), but with a *different* operator id
  written into the header instead of the player's real pick. Directly
  verified one instance byte-for-byte: in match `1359d5b2` round 1, player
  `CoachOwnage` is declared operator "Gridlock" in the header, but their
  loadout block's exclusive gadget is unambiguously Montagne's
  (`EXTENDABLE SHIELD`); the same round's `Scopez.qt` is declared "Deimos"
  but carries Buck's `SKELETON KEY` (confirmed against the project owner's
  ground-truth mapping too). This second corruption pattern is NOT yet
  fixed - it needs its own design decision (how to safely generalize the
  Solid-Snake gadget-cross-check correction pass without risking silently
  masking unrelated decode bugs) and is being tracked as a follow-up rather
  than rushed in this session.
- Also confirmed real-game behavior worth a future fix: shield operators
  (Clash, Montagne, Blitz) and Blackbeard currently show their one weapon
  in the `secondaryWeapon` field with `primaryWeapon` blank, matching how
  the `.rec` file itself encodes it - but per the project owner, this
  should be presented as the primary slot to match how the game actually
  behaves. Not changed this session (deviating from the raw byte encoding
  is a deliberate design call, not a bug fix).

## v0.2.2 — Solid Snake secondary weapon name (2026-08-04)

- `recparser/weapon_names.py`: added GameID `0x68a6f1853b` -> `TACIT .45`,
  the Solid Snake placeholder's secondary weapon (see `recparser/
  operator_gadget_ids.py`'s `SOLID_SNAKE_PLACEHOLDER_ID`). Confirmed by the
  project owner directly (same source as the operator name/primary-weapon
  confirmation shipped in `v0.2.1`) - r6data's own reference never resolves
  this GameID either (it falls back to the raw hex string), so this couldn't
  be derived by the usual r6data-name-correlation method.
- Resolves 25 of the 59 `loadouts` triage entries tagged "weapon GameID not
  yet in `recparser/weapon_names.py`'s static table" (`eval/mismatch-
  triage.json`) - all 25 were this one GameID, all Solid Snake placeholder
  instances (confirmed by their shared `F2` primary + unresolved-secondary
  signature). The remaining 34 (3 more real, non-placeholder GameIDs plus a
  separate `ref=''` gap class) are still open - candidate names were
  supplied by the project owner (Sledge secondary: `P226 MK 25` or `Reaper
  MK2`; Rauora primary: `417` or `M249`; Fuze primary: `AK-12`, `6P41`, or
  `BALLISTIC SHIELD`) but a magazine-size correlation attempt to disambiguate
  them produced inconsistent, unreliable readings (same weapon name showing
  wildly different `magazineSize`/`weaponCategory` across corpus samples -
  a data-alignment artifact, not a usable fingerprint) and was abandoned
  rather than guess.

## v0.2.1 — accumulated Phase 2/3 fixes since v0.2.0, incl. Solid Snake operator id (2026-08-04)

`PARSER_VERSION` bump: everything below had already merged to master under
the `0.2.0` stamp without a version bump (issues #6, #9, #11-16, #18, #157,
and the map-ID/killstats/loadout-attribution/positions hardening work), so
consumers gating re-ingest on `parser_version` (e.g. Siege Coach's
`plan_ingestion()`) never re-pulled any of it. This bump surfaces all of it
at once - re-ingesting existing matches after this version will change more
than just operator names (map IDs, kill attribution, loadout attribution are
all affected by fixes bundled in here too).

### Solid Snake operator id resolved + game-side placeholder self-correction (2026-08-04)

- `OPERATORS` (`recparser/ids.py`) previously fell back to
  `Operator(444310693746)` for this id. Root-caused via direct `.rec`
  byte-tracing (not a decode bug: the "player" record's structure and
  offsets are identical to normal, correctly-resolved records) - the
  `.rec` header itself writes this constant into some Attack-side players'
  operator field instead of their real pick (confirmed 100% Attack-side,
  0/16 Defense, across 49 local matches). 12/16 sentinel instances share
  one stable exclusive-gadget signature (`F2` primary + `SOLITON RADAR
  MK III`, GameID `433965828034`) - confirmed by the project owner as the
  real operator Solid Snake, now added via `MANUAL_OPERATOR_SUPPLEMENT` /
  `MANUAL_ROLE_SUPPLEMENT` in `tools/gen_ids.py` (Attack role). The other
  4/16 are misfiled real operators (Zofia, Finka, an Osa skin-variant
  gadget id) - `recparser/round.py`'s `derive_loadout_attribution` now
  cross-checks a sentinel-flagged leftover loadout's own exclusive-gadget
  *name* (skin-variant-proof, unlike raw GameID) against every other
  operator's known gadget name before trusting the sentinel, correcting
  both the loadout and the header player's operator field when a match is
  found. `eval/reference-r6data`: 17 of 23 previously-mismatched
  `operator id 444310693746` entries now match exactly; the remaining 6
  are a pure naming-format delta (`SolidSnake` vs r6data's spaced `Solid
  Snake` string) re-triaged as `r6data-bug` in `eval/mismatch-triage.json`.
  See `recparser/operator_gadget_ids.py`'s `SOLID_SNAKE_PLACEHOLDER_ID`
  docstring for the full evidence trail.

### Cross-firefight shooter-attribution fix (issue #6, 2026-07-30)

- Fatal-hit (`hp_after == 0`) shooter attribution in `recparser/hits.py`
  no longer leaks the wrong shooter's name across simultaneous, separate
  firefights. Previously the only signal was millisecond-proximity between
  a weapon's ammo-fire events and a kill anchor, which could pick an
  unrelated bystander's weapon over the true killer's. Now resolved via a
  real entity relation (`eb219b38`) bridging a kill-confirm record's owner
  entity to the shooter's identity-resolved player state - independent of
  weapon-fire timing entirely. Corpus-validated (183 rounds, 988 hp0 hits):
  the bridge covers 89.7% of the hits the old code could attribute (810/903)
  plus 48 the old code returned `None` for - ~86.8% of all 988 hp0 hits
  corpus-wide - and bridge answers agree with the kill-feed's own recorded
  shooter name 97.2% of the time on checkable anchors, 0 kill-stats
  entities ever claimed by two different real shooters. Both
  footage-verified known-bad cases fixed: Border R01 now resolves correctly
  to `Yuusha_440`; Calypso R01 now honestly returns `no_kill_anchor` instead
  of a confidently-wrong name. No fallback to the old timing map for fatal
  hits - the old map is measurably wrong ~15% of the time on the cases
  where it's checkable against this bridge, so trusting it silently on the
  unbridgeable ~10% wasn't justified. Non-fatal (chip-damage) hits and
  `shots[]`'s own separate `build_weapon_shooter_map` usage are unchanged -
  out of scope for this fix (`shots[]`'s manifestation of this bug, e.g.
  `tests/test_shots.py::test_border_r01_cross_firefight_leak_inflates_shooter_total`,
  remains open).
- Design: `docs/specs/2026-07-30-issue-6-shooter-attribution-fix-design.md`.
  Four prior candidate fixes (timing thresholds, position-distance gate,
  two other entity-relation leads) were corpus-tested and rejected before
  this lead was found - see GitHub issue #6 comment history.

### 8 missing map IDs added: FortressY10, PresidentialPlaneY10, CoastlineY10, OregonY10, CalypsoCasino, ThemeParkY10, EmeraldPlainsY10, VillaY10 (Siege-Coach issue #157, 2026-07-30)

- `MAPS` (`recparser/ids.py`) previously fell back to raw `Map(<id>)`
  placeholders for 8 distinct map IDs seen in real replay data - r6-dissect,
  our pinned mirror source, has had zero commits since 2025-09-16 and never
  documented these post-2025 map reworks/additions.
- Hand-identified from real match round data pulled from Siege-Coach's DB
  (site names, spawn callouts) cross-referenced against public map-callout
  sources, since no ground-truth source exists for them otherwise. Added as
  `MANUAL_MAP_SUPPLEMENT` in `tools/gen_ids.py` (with per-entry evidence
  comments) rather than hand-edited into the generated `ids.py`, so a future
  r6-dissect re-pin won't silently drop them.

### Loadout attribution fix (issue #18, 2026-07-23)

- `derive_loadout_attribution` no longer pairs loadout blocks to usernames
  by stream position (`zip(combat.loadouts, header.players)`) - that
  assumed both lists shared one ordering, which they don't (confirmed
  scrambled on the majority of the local corpus, and shared with r6data's
  own reference data - see `docs/research/phase-2-findings.md` session 12).
  Now matches each block's operator-exclusive `operator_gadget` GameID
  against a corpus-derived table (`recparser/operator_gadget_ids.py`, 55
  operators). Sentry/Striker (no unique gadget) resolved via generic-gadget
  + team-role signal. Anything that doesn't cleanly resolve is an honest
  per-player error, never a silent guess.
- Design: `docs/specs/2026-07-23-issue-18-loadout-attribution-fix-design.md`.

### positions: recover yaw during sprint via b803's tail quaternion (2026-07-22)

`b802` (the yaw-only quaternion record) is silent for the entire duration
of a sprint regardless of camera input (findings s9) - not a decode bug,
a genuine gap in the format. Research (findings s10, two controlled
recordings) found that `b803` carries an equivalent quaternion in its own
last 16 bytes, populated specifically when the camera moves during a
sprint; confirmed against `b802`'s own ground truth (179/180 samples within
a few degrees, mean error 0.49 deg) and against two independent
zero-camera-input sprint recordings (zero `b803` records either time, so
nothing is fabricated when there's genuinely nothing to report).
`extract_traces` (`recparser/positions.py`) now merges both sources into one
yaw series, filtered on a unit-norm check (`b001`/`b801` don't populate this
slot reliably and must never be misread). Measured impact on two real
recordings: +409 yaw samples (180 -> 589) on the controlled sprint+camera
recording, and +952 (212 -> 1164) on the original session-8 recording,
fully filling what was previously a silent ~4.1s gap during a real turn.

### shots[] cross-link fix: issue #9 (2026-07-20)

- `read_shots` (`recparser/shots.py`) previously cross-linked a shot to a
  hit via first-match with no consumption tracking: any shot within
  `KILL_MS_TOLERANCE` of a hit's timestamp linked to it, so multiple shots
  could all claim the same hit (confirmed in real data - Calypso R01's
  ItzzSpencee fired 3 shots within 150ms of one real hit; all 3 linked to
  it). Replaced with `_resolve_cross_links`: each hit is matched against
  every candidate shot event by the same shooter (across all their weapon
  entities) within tolerance, closest-ms-wins, and a claimed shot is removed
  from the pool so it can't also be claimed by a different hit - mirroring
  `proplog.attribute_shooter`'s own closest-candidate ranking. Two new
  synthetic regression tests plus a tightened real-data assertion (the
  Calypso case above now asserts exactly 1 cross-link, was `>=1`).

### Phase-3 review cleanup batch: issues #13-16 (2026-07-20)

Four small, well-scoped items flagged during the phase-3 final review, no
behavior change except #13 (a real correctness fix):

- #13: `build_bridge` (`recparser/positions.py`) scanned for the first
  clock-carrying frame starting 17 bytes before `region_start`, but
  `region_start` sits >=26 bytes into that frame (17-byte packet header +
  >=9-byte record preamble) - the scan silently missed the frame entirely.
  Harmless today only because `TimeBridge` clamps outside its table; fixed
  to scan from `region_start - 26`, docstring reworded to match, and a new
  test (`test_build_bridge_includes_first_clock_frame`) pins the first
  frame's pair lands in the table (it raises `StreamError` pre-fix).
- #14: `attribute_pawns`'s `BINDING_MAX_GAP` gap check is provably dead
  while `BINDING_WINDOW=16` (rejection happens via window truncation, not
  the gap check) - documented in place instead of left implicit; corrected
  a test comment that described the never-executed mechanism.
- #15: moved the synthetic byte-stream builders shared across
  `test_positions.py`/`test_round.py`/`test_match.py` into
  `tests/_stream_builders.py` instead of one test module importing another's
  underscore-private internals (an `importmode=importlib` landmine); hoisted
  mid-file imports in `test_round.py`/`test_positions.py` to the top; shrank
  `test_round.py`'s `_positions_stub` clock table from ~260 frames to the 2
  `build_bridge` actually needs.
- #16: `iter_packet_frames` (`recparser/proplog.py`) now clamps `end` to
  `len(stream)` (previously only `start` was clamped to 0) - an inflated
  `end` could otherwise pass the bounds check and yield a frame whose
  payload silently runs past real data; added a regression test and an
  `Iterator[PacketFrame]` return annotation. Also: removed an unused
  `import pytest` in `tests/test_proplog_frames.py`, and
  `eval/run_eval_positions.py` now writes its results JSON with a trailing
  newline.

### Positions attribution hardening: issues #11/#12 (2026-07-20)

- `attribute_pawns` gained a round-end-proximity plausibility gate on
  death-time edges (#11): an edge is now also rejected when the candidate
  pawn's trace-end is near round end while the target player's own death is
  not - closing the single-leftover false-positive window where bidirectional
  uniqueness alone could accept a confident but wrong match. Validated
  against the full local corpus: 0/496 currently-accepted death-time edges
  were affected.
- Two new binding-needle sources (#12.1, #12.2): the recording player's own
  id (`header.recording_player_id`, matched via `profile_id`) and the union
  of roster ids a player carries across every round of the same match
  (rosters rotate which id they list per round - findings s4/s6). Diagnostic
  sweep (49 local matches): +1 and +53 additional clean bindings
  respectively.
- Eval (eval/run_eval_positions.py): attribution 89.1% (1667/1871, up from
  84.39% at 1579/1871 — +88 attributed, exceeding the diagnostic's predicted
  +54 direct bindings, consistent with new bindings also unlocking
  downstream elimination/death-time attributions); death alignment 77.46%
  (959/1238; was 78.12% at 925/1184 — aligned count rose +34, but the
  newly-attributed pawns enlarge the checkable denominator by +54); spawn
  coherence 93.04% (1350/1451; was 93.1% at 1269/1363 — flat, denominator
  likewise grew).
- Design: `docs/specs/2026-07-20-issue-11-12-positions-hardening-design.md`.
  Diagnostic: `tools/research/scratch_issue11_12_diag.py`.

### Phase 3 shipped: player position traces, yaw, and death positions (2026-07-20)

- `recparser` now emits `positions` per round: per-player world-position
  traces (raw keyframes or `--sample-hz` resampled), sparse turn-only yaw,
  and derived death positions - attributed via binding records with an
  elimination fallback. Novel decode: r6-dissect has no positions and
  r6data's are 4-12 m wrong; ours validated to centimeter level on four
  pre-registered controlled recordings (docs/research/phase-3-findings.md).
- Real-sample testing surfaced anonymized duplicate roster ids (placeholder
  `0x5859B422...` shared by multiple players in a round's roster), which
  break unique binding-based attribution; the decoder shipped with a
  phantom-pawn filter and a death-time attribution fallback (label
  `"death-time"` alongside `"binding"`/`"elimination"`) — e.g. Border R01
  attributes 10/10 via 5 binding + 4 death-time + 1 elimination
  (findings session 6).
- Eval (eval/run_eval_positions.py, all local matches): attribution 84.39%
  (1579/1871; an 8-match sampled characterization attributes the gap
  entirely — 48/48 unattributed players — to rounds whose roster carries
  the anonymized duplicate-id pattern), death alignment (+/-1 s) 78.12%
  (925/1184; sampled misses split roughly evenly between traces ending
  >1 s before vs >1 s after the whole-second kill-feed time — 18 vs 21 of
  40 — with only 1/40 the known t<=0 clock-reset artifact; findings
  session 6), spawn coherence 93.1% (1269/1363); ground-truth integration
  fixtures 3/3 passing.
- Time bridge interpolates through the property-frame (seq, ms) table
  (variable ranked fps; a linear fit drifts up to 33 s - findings s5).
- Deferred (research done, not shipped): movement states (crouch/lean-right
  markers still unsolved), continuous facing-while-moving, rappel/stair
  classification.
- PARSER_VERSION 0.2.0.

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
- Real-data integration testing (Border R01) confirmed issue #6's
  cross-firefight leak has a materially bigger practical impact on shots
  than on hits: `build_weapon_shooter_map` mapped two weapon entities to a
  single kill-anchored shooter, sweeping a victim's entire round of gunfire
  (~80 shots, likely Xquiset's) into BallCradler's 186-shot total — for
  hits, the same root cause only misattributes one event. Asserted
  explicitly in
  `tests/test_shots.py::test_border_r01_cross_firefight_leak_inflates_shooter_total`
  rather than hidden, same pattern as issues #6/#7's existing hits tests.

### Shots/hits milestone closed: HP-tracking decoder with shooter attribution (2026-07-17)

- `recparser` now emits real per-hit data via a newly-discovered
  packet-framed property-update stream: victim, damage, millisecond timing,
  headshot (kill-only — non-kill hits can't be headshots in Siege), and
  kill-anchored shooter attribution, replacing the buggy `hit_number` field
  (GitHub issue #3 — it counted kill-feed re-broadcasts, not real bullets).
- New `recparser/proplog.py` (reusable packet-property-stream primitive,
  hardened through 3 review rounds for truncation/bounds safety) and
  `recparser/hits.py` (the decoder itself) — a different grammar from
  `combat.py`'s existing loadout TLV chain.
- Verified via footage (not r6data-scored — r6data structurally can't
  validate this field, see project memory `r6data-hits-incomplete`):
  synthetic unit tests plus integration tests against 3 real matches,
  cross-referenced against both prior session-10 research and the project
  owner directly re-watching replay footage during this milestone.
- Footage reconciliation surfaced and fixed two real bugs beyond the
  original design: (1) a shooter self-attribution bug when two players
  traded shots near-simultaneously (a kill's weapon could wrongly map to
  both combatants); (2) an identity-chain bug where a player's tracking slot
  gets recycled mid-round for an unrelated entity after death, fabricating
  impossible events (e.g. a player "dying twice" — Siege has no mid-round
  respawn).
- Two known, honestly-surfaced limitations remain, tracked rather than
  hidden: shooter attribution can still misattribute a nearby, unrelated
  weapon across two simultaneous firefights when no safe timing-only
  threshold exists to disambiguate them (GitHub issue #6 — two fix attempts
  were corpus-swept across 194 real matches and both rejected on evidence of
  broad, unverified collateral reattribution); and a small number of real
  kills have no `hp_after=0` signal anywhere in the property-log stream at
  all, not a decode bug but an apparent gap in what the game engine writes
  for some kills — both confirmed instances so far are headshots (GitHub
  issue #7).
- Shooter attribution is kill-anchored: a shooter with zero kills that match
  can't be attributed yet (`shooterUnknownReason: "no_kill_anchor"`); a hit
  with no correlated gunfire nearby also surfaces honestly
  (`"no_gunfire_correlated"`) rather than guessed. Raising this ceiling is
  GitHub issue #4, a documented fast-follow, not part of this milestone.
- Closes the shots-productionization milestone opened by the 2026-07-14
  phase-2-hits-shots-weapons design spec (GitHub issue #5).

### Weapons/loadouts milestone closed: gadgets decoder (2026-07-16)

- `recparser` now emits `gadgets` per loadout (operator gadget, secondary
  gadget, `"REINFORCEMENT"` when present) via an independently-derived
  197-entry `GameID -> name` table (`recparser/gadget_names.py`), zero
  runtime r6data dependency — same SPAWN-anchor decode used for
  primary/secondary weapons.
- Melee weapon intentionally not decoded: found to be a cosmetic,
  player-chosen skin slot (not operator-determined as originally assumed)
  during this session's research — descoped permanently, not deferred.
- r6data-scored eval: raw=8.48%/net=8.49%, `loadouts` field fully explained
  (0 unexplained) after fixing `compare_loadouts()`'s gadgets check to
  ignore r6data's own raw-hex leak for the (never-mirrored) melee slot.
- Closes the weapons/loadouts milestone opened by the 2026-07-14
  phase-2-hits-shots-weapons design spec.

### Phase 2: infrastructure + scored baseline (2026-07-14)

- Landed phase-2 infrastructure on branch `phase-2`: r6data ground-truth
  references (14 matches / 69 rounds) + alignment manifest
  (`eval/reference-r6data/`, `eval/extract_r6data_reference.py`).
- Research tooling: record dumper, signature miner, per-round count
  correlator, field-layout matcher (`tools/research/`).
- Explained-parity eval scaffold: comparators + runner + mismatch-triage
  file (`eval/compare_r6data.py`, `eval/run_eval_r6data.py`,
  `eval/mismatch-triage.json`).
- First scored pre-decoder baseline against r6data ground truth: raw=0.05%,
  net=0.05%, unexplained=26053 (2026-07-14). Phase-1 differential eval
  unchanged at 100.0%.

## v0.1.0 — Phase 0–1: container + known format (2026-07-13)

- Pure-Python .rec parser: container (dissect magic + chunked zstd), header
  properties, event signature scan, decoders for players / kill feed /
  op swaps / defuser / site / clock, Y9S4+ round outcomes, census of
  signature hits. Zero runtime deps (py3.14 stdlib zstd).
- Differential eval vs patched r6-dissect (e6c2ca8): **100.0% aggregate
  field parity across 29 matches / 113 rounds** (29 matches at 100%).
  No residual mismatches.
- Decoder fix found by the eval: defuser fallback player index now mirrors
  Go's `lastDefuserPlayerIndex` zero-value (0, not -1). When no defuser-start
  event resolves a player id, a "0.00" complete event falls back to
  `Players[0]`; a -1 default indexed `Players[-1]` in Python and flipped the
  round-winner (`won`) flag on 22 rounds. This was the sole mismatch class in
  the first scored run (99.54% → 100.0%).
- Known gaps vs r6-dissect: scoreboard-derived stats/assists not ported
  (excluded from eval; follow-up), pre-Y9S4 versions unsupported by design.
- Ground truth: tools/build_dissect.ps1 (2-line panic patch), references
  committed under eval/reference/.
