# Phase 3 Research Findings — Player Positions

Running log of phase-3 position research. Protocol:
`docs/specs/2026-07-18-phase-3-positions-research-kickoff.md`. Same
correlate-and-falsify discipline as `phase-2-findings.md`.

## Session 1 (2026-07-19) — world-position field FOUND and validated

**Outcome: full success per the kickoff doc's done-gate.** Continuous player
world positions (x, y, z as little-endian f32 triples) and yaw orientation
(quaternion) decoded from a controlled recording and validated against
ground truth written down before the file was opened, plus a user-confirmed
visual overlay on the Border 2F blueprint.

### Ground truth: the controlled recording

Executed the kickoff doc's protocol. Solo custom game, Border, operator
Vigil (player `GreasyJam`), spawn 2F Archives, facing South. Replay:
`MatchReplay\Match-2026-07-19_11-01-16-5776\` (R01, 367,303 bytes — vastly
smaller than a 10-player match; solo recording was the right call for
unambiguous attribution). The user recorded a written, timestamped action
log (game clock, counting down from 30:00) before any parsing:

| Game time | Action |
|---|---|
| 29:58 | turn ~90° right, walk forward |
| 29:56 | turn ~90° left, walk toward corner 1 |
| 29:52 | arrive corner 1, turn ~180° |
| 29:39 | start turning ~90° right to face corner 2 |
| 29:31 | start walking straight to corner 2 (brushed objects on the wall — slight pushes) |
| 29:28 | arrive corner 2 |
| 29:22–29:19 | ~90° turn left |
| 29:14 | crouch |
| 29:05 | prone |
| 28:55 | back to crouch |
| 28:54 | stand |
| 28:48 | start walking toward the faced wall |

### Falsified: "FC-UPDATE lives in the live event region"

The kickoff doc's lead assumed FC-UPDATE (`60 73 85 FE`) / BMA / BMB records
would be found near the live property-update stream. Direct measurement:
**zero** occurrences of any of them after `ClockTable.region_start`. All
4,836 FC-UPDATE and 2,419 BMA/BMB hits sit *before* it. The phase-2-era
reading of that earlier region as a "state-sync dump" (session 10's health
dead end) was a mischaracterization when applied here — see next section.
Same lesson as phase 2's health-property dead end, inverted: verify which
*region* a record family lives in before assuming where it must be.

Also fully characterized the live property region while ruling it out as a
position source (packet framing parses cleanly; 2,333 packets, one per
~35 ms): its entire content in this recording is the ms clock (`1837466c`),
a per-tick motion-state u32 on an `18`-marker form (prop `1784e409`,
value 1 = stationary, 2 = moving; whether crouch/prone get distinct values
is still unchecked), and a walk-gait/cadence counter (`b6f474a3`, u32
oscillating ~31–61, firing only while walking) on the player's entity
handle. No floats, no coordinates. The property grammar's known form set
gains one member: `18 <handle:4> 00000000 <prop:4> <u32>` (no type byte).

### The reframe: the stream is two sections, movement then property log

The event stream is not "init dump + live events". It is:

1. **Movement section** — ~89% of the stream (offsets ~31K–3.02M here).
   FC-UPDATE records uniformly distributed across it, covering the *entire*
   round in parallel with the property log. BMA/BMB bone records tick at
   ~35 ms cadence throughout (2,419 ≈ one per tick over the ~81 s round).
2. **Property-log section** — the final ~11%, starting at
   `ClockTable.region_start`: the packet-framed property stream phase 2
   decoded (clock, kills, hits, ammo...).

Both sections cover the same round at the same ~35 ms tick cadence.

### FC-UPDATE structure (as far as needed today)

`60 73 85 FE` + a 2-byte subtype tag + payload. Tag census (this recording):
`3001` ×2354, `3006` ×1815, `b001` ×194, `b802` ×170, `b803` ×73, `c01f`
×65, `3008` ×43, `3007` ×30, `e01f` ×25, `b801` ×21, `3806` ×15, plus
single digits of others.

- **`3001` — per-tick container** (byte-identical every time; no counter).
  2,354 of them ≈ the property log's 2,333 packets: one per ~35 ms tick.
  **This is the time bridge**: a movement-section offset's timestamp is
  `max_clock_ms - (index of preceding 3001 record) × 34.8 ms`. Validated:
  every action in the user's log maps to within ~1 s (corner-1 arrival
  at 29:52 exact).
- **`b001` / `b801` / `b803` / `bc01` — player position keyframes.**
  Payload starts `<x:f32><y:f32><z:f32>` (little-endian) at tag+0,
  world meters, same coordinate frame as r6data's kill/death coordinates
  (`ground_truth/border/points.json`). Emitted only while the player is
  actually moving (~1 per tick during movement, ~0.11 m steps at jog
  speed); silent while stationary. What distinguishes the four tags from
  each other is not yet determined (payload beyond the triple differs).
- **`b802` — yaw-only orientation quaternion.** Payload
  `<qx><qy><qz><qw>` f32; observed always (0, 0, sin θ/2, cos θ/2) — pure
  yaw. Fires while turning (in-place turns produce clean sweeps; the
  user's scripted ~90° turn decoded as an 88° sweep). Sign/zero-axis
  convention not yet pinned (the viz needed "flip + 92°" to align).
- **`c01f` / `e01f` / `f81f`-family — non-player world objects.** Same
  xyz-at-+6 layout, but values scatter across the whole map and repeat
  as fixed constants (cameras/gadgets/props); the recording player's spawn
  also appears among them with idle-sway jitter. Not chased further.

### Validation against the pre-registered ground truth

- **Timing:** every walk-leg start/stop within ~1 s of the written log
  across all three legs (one boundary exact to the second).
- **Trajectory:** spawn (95.88, −62.24, 4.200); leg to corner 1 ≈ 10 m in
  −y; corner 1 at (91.55, −71.65); leg 2 ≈ 9.8 m in +x at 3.0 m/s
  (plausible jog) ending (101.35, −71.63); leg 3 in +y — three distinct,
  perpendicular headings matching the script.
- **Stand-still:** position keyframes stop entirely (frozen value, zero
  noise floor) during every scripted hold.
- **Turn-in-place:** position silent, `b802` sweeps 88° during the
  scripted ~90° turn.
- **Wall bumps:** the user's noted "slight pushes" on leg 2 are visible as
  three ~5 cm lateral deviations (x ≈ 93.8, 95.4, 98.4) that drift back —
  centimeter-level agreement with an incidental, unprompted detail.
- **z:** constant 4.200 through crouch and prone — z is the character
  root/floor height; stance does not move it. (Stance encoding is an open
  question — first candidate: distinct `1784e409` values.)
- **Visual confirmation (the protocol's footage re-watch):** built an
  animated blueprint-overlay viewer (`tools/research/scratch_viz_border.py`
  → self-contained HTML with adjustable world→pixel transform); the user
  aligned it on the 2F blueprint and confirmed the full animated
  path + look direction match what they did. User-validated 2F transform:
  scale 15.8 px/m, offset (−684, −776), rotation 178°, mirror on; cone
  offset 92° + flipped. (Supersedes in practice the committed 1F
  `calibration.json` grid-search fit, which was flagged low-confidence and
  whose parameters — rot 90, scale 10, no mirror — now look wrong.)

### Open questions → next session(s)

1. **Multi-player attribution** — the big one. This recording is solo; a
   real match has 10 players' movement interleaved. How positions map to
   players (per-player subtype tags? an entity handle inside the FC-UPDATE
   payload? per-player sub-streams?) is completely untested. The `4f 0f 00
   f0` bytes inside the `3001` container and the handles in `b0xx` payloads
   beyond the xyz triple are the first things to look at. A 2-player
   controlled recording would isolate this cleanly.
2. **Tag semantics** — what distinguishes `b001`/`b801`/`b803`/`bc01`
   position variants, and what the co-located BMA/BMB bone records add
   (aim pitch lives there, per the literature's quaternion-composition
   claim — untested here).
3. **Stance (crouch/prone)** — no z change; check `1784e409` values and
   the `3006`/`3007`/`3008` tags during the stance windows.
4. **Yaw convention** — pin `b802`'s zero axis and sign against a known
   facing (the user's log has "spawn facing South" plus every scripted
   turn; derivable from this same recording).
5. **Keyframe semantics** — whether position records are deltas-on-change
   only (looks like it: silent when stationary) and whether the replay
   engine interpolates between them (r6data's 4–12 m error may come from
   bad interpolation or from reading the wrong family entirely).
6. **Tick rate** — 34.8 ms was fit empirically here; derive it properly
   (2,354 ticks over the round span) and confirm stability across matches.

### Status

Kickoff-doc success gate met (all criteria; the ~1 m blueprint cross-check
ran as the user-aligned 2F overlay + points.json coordinate-frame match
rather than the low-confidence 1F transform). Per the kickoff doc, next is
a productionization cycle (brainstorm → spec → plan → subagent TDD) for
`recparser/positions.py`, scoped to what's proven: solo-validated position
+ yaw decode with the tick-index time bridge. Multi-player attribution
(open question 1) is the gating research item before positions can ship
for real matches.

## Session 2 (2026-07-19) — movement-state vocabulary (solo recording 2)

Second controlled solo recording, same map/floor/spawn as session 1 (held
constant deliberately — one variable at a time):
`MatchReplay\Match-2026-07-19_14-24-49-8216\` (match `448d…3a99`, Border,
Vigil, 2F; backed up to `Saved GT Matches`). Script: speed ladder (slow
walk / jog / sprint over the same ~16 m corridor), ADS stationary + ADS
walking + ADS slow-walking, lean left/right sequence, strafe/backwards
block with fixed facing, crouch- and prone-movement. Ground truth: the
user's written game-clock action log, recorded before parsing.

### Falsified from session 1 (both honest corrections)

1. **"One `3001` record per tick" — broken.** Recording 2 has 3,000
   `3001` records vs 4,699 property-log packets. `3001` is skippable under
   conditions not yet identified. **The BMA bone record is the real
   per-tick heartbeat** (4,749 raw, ≈1:1 with packets after deduping
   near-duplicates <64 bytes apart). The session-1 numbers agreed by
   coincidence (idle-heavy recording). Time bridge is now: dedupe BMA
   offsets, `ms = max_ms − index × (span / (n−1))`. Validated: every
   scripted window in recording 2 lands within ~1–2 s.
2. **`1784e409` is not a motion-state enum.** Session 1 saw a clean
   1=idle / 2=moving split; recording 2 shows values 1/2/3/4 mixed in
   every window regardless of state. Coincidence, deprioritized.

### Speed ladder — states separable by velocity alone

Same ~16 m corridor, every window timed by the user's log (BMA bridge):

| State | Speed |
|---|---|
| prone crawl | 0.73 m/s |
| ADS + slow walk | 1.27 m/s |
| slow walk | 1.49 m/s |
| crouch move | 1.63 m/s |
| ADS + regular walk | 2.31 m/s |
| regular jog | 3.16 m/s (matches session 1's 3.0) |
| sprint | 4.44 m/s |

z stayed 4.200 through every stance, moving or stationary — root z is
floor height, full stop.

### State encodings found

- **ADS: FC-UPDATE tag `3801`, one record per tick while aiming.** Zero
  occurrences in all of recording 1 (never aimed there); fires every tick
  through every ADS window here, including ADS-while-walking. Payload is
  constant (pure state marker).
- **Sprint: the composite's bone-sub-record count goes 6 → 7.** Position
  records (`b001` etc.) chain `[x][y][z][pad:4][count:u32][bone records…]`;
  count is 6 in every state except sprint. A `b003` tag also appears only
  around sprint. (Which extra sub-record appears is not yet identified.)
- **Prone: tags `3005`/`3805` appear exactly in the prone windows.**
- **Lean LEFT: unmistakable in the bone records.** Head bone (BMA) local
  offset y jumps +0.139 → −0.341 (~0.5 m lateral) with a completely
  different quaternion; head and chest (BMB) values essentially
  mirror-swap. Clean square wave matching every logged lean-left window,
  including "un-ADS but stay leaned" (bone holds) and each return-to-center.
- **Facing/velocity decoupling confirmed:** the entire strafe/backwards
  block (fixed facing) produced position movement with a completely silent
  `b802` yaw stream.
- Also characterized: `3006` fires once per tick while stationary (idle
  tick marker); composite structure embeds property-style sub-records with
  entity handles after the bones (byte-identical across lean states).

### Open anomaly: lean RIGHT is undetectable so far

The user confirmed on the in-game replay that both logged lean-rights
visibly happened (28:25 from center, 28:16 directly from lean-left). But
at high precision (window means, n=59+), lean-right is byte-equivalent to
center in: BMA head bone (deltas ≤0.0015 vs lean-left deltas up to 1.3),
BMB chest bone, the composite's sub-record region (byte-identical), and
the `3801` ADS payload (constant). Hypotheses for later: encoded in a
record family not yet examined; or BMA/BMB are left-side bones and
right-lean's signature lives in right-side bones we haven't identified
(the neutral ADS pose already cheek-welds toward the right, so the
left-side bones may genuinely not move much on a right lean). Parked, not
guessed.

### Crouch: no dedicated marker found yet

Crouch-movement windows show the same tag mix and sub-record count as
walking; the only crouch signature so far is the speed band (~1.6 m/s) and
animation bones. Candidate locations not yet checked: `3006`/`3008`
payload internals, the un-decoded bone sub-records 3–6.

### Updated open questions

Session-1 list still stands (multi-player attribution remains the gating
item), plus: lean-right encoding, crouch marker, sprint's 7th sub-record
identity, `3001`-skip condition, and what the composite's trailing
property-style sub-records (handles `5c d3 02 f0` etc.) reference.
