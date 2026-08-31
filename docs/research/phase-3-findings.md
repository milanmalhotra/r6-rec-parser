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

## Session 3 (2026-07-19) — movement section fully framed; entity handles + frame-counter time bridge (solo recording 3)

Third controlled solo recording:
`MatchReplay\Match-2026-07-19_15-20-16-8216\` (match `7c6c40b7-…-7010b10218a3`,
Border, **Zofia** — attacker, so rappel is testable; backed up to
`Saved GT Matches`). Script: sprint from EXT Valley spawn, melee a
barricade, stairs down/up (floor transition), fall off a 2F ledge,
launcher shot (breaks a barricade), hard-breach placement, a full rappel
sequence (down/up, lateral, corner swing, rappel-sprint, swing-in), then
stationary ADS shooting (uncontrolled + controlled spray), leans, reloads.
Ground truth: written game-clock action log + the phase-2 ammo events
(73 exact-ms bullet/launcher records — first time phase-2 decoding served
as intra-file ground truth for phase 3).

### The headline: the movement section is a walkable record chain

Signature-scanning is over. The movement section is a flat sequence of

    [entity handle, 4B, pattern xxxx00f0][00 00 00 00][u32 payload len][payload]

records (`tools/research/scratch_rec3_walker2.py` walks the whole section;
byte-exact on a hand-decoded stretch, 82% of section bytes in records, the
rest is small inter-record tails). Payloads are the familiar FC-UPDATE
(`60 73 85 fe` + subtype tag) bodies. Census (this recording):

| handle | n | payload |
|---|---|---|
| `127000f0` | 4,201 | **player pawn per-tick record** — position tags `b0xx`/`30xx`, BMA bone composite |
| `f97f00f0` | 3,194 | `3001`/`3801` per-tick container (session 1's "3001") |
| `fc7000f0` | 1,322 | `4004` |
| `3d7e00f0` | 557 | `400a` — six xyz tuples/record (rappel-rope / anchor geometry?) |
| `317e00f0` | 406 | `8002/8003/8001` |
| `0a7e00f0` | 78 | `2004` — the hard-breach charge entity (39 of its records sit exactly in the breach window) |

**Multi-player attribution now has a concrete mechanism candidate**: the
per-tick movement records are keyed by entity handle in the same
`xxxx00f0` handle-space phase 2 already uses for weapon entities
(`847c00f0` = this recording's M762, `8e7c00f0` = the KS79). Expectation
for a 2-player recording: a second pawn handle alongside `127000f0`.

### The frame counter — exact time bridge, BMA heuristic retired

Every non-stub player record is followed by a 14-byte tail whose first u32
is a **frame counter incrementing by 5 per tick** (measured delta
distribution: 5 ×3,257; 0 ×68 — same-tick duplicate records; rare 1–16
hiccups). ~144 Hz simulation (regression: 6.9548 ms/unit), every 5th
frame recorded → the known ~34.7 ms tick. Crucially the counter shares
sequence-space with the live-region packet frames (`[seq][len][00×4 04]
[innerlen]`, movement counters 16..16431 vs property seqs 152..16429), and
those frames carry the exact property clock — so a linear regression of
property (seq, ms) pairs gives slope AND intercept with **no anchor
assumptions**. Session-2's BMA-dedupe bridge is retired (in this
recording it silently over-counted by 295 and drifted up to ~3 s;
falsified by the ammo-event ground truth).

Validation of the counter bridge (all held-out): stairs-down z-departure
decoded 29:32.18 (logged 29:32); fall landing 29:14.66 (logged 29:14);
rappel attach 28:53.4 (logged 28:53); both reload animation clusters at
28:26 and 28:16 (logged 28:26/28:16); the standing turn at the stair
bottom shows 0.28 m of drift (logged as a stationary turn).

### Floor transitions & falling

- **Stairs** — clean linear z ramp 4.20 → −0.20 (2F → 1F Border heights),
  ~0.06 z per tick at walk speed, x/y advancing along the stair line.
  Same shape both directions.
- **Fall** — ballistic: z drops 1.0 → −0.25 in ~4 ticks (accelerating),
  overshoots to −0.25 on landing, settles at −0.20. Trivially separable
  from stair ramps by slope.

### Rappel

Position keyframes continue normally on rappel (exterior wall plane):
attach reads as z rising *above* interior floor height at frozen x/y
(over-the-wall mount, 4.19 → 5.47 while climbing), lateral movement is
xy translation along the wall line, rappel-sprint is the same but faster.
Structurally distinct player-record profile per mode (record len / dominant
position tag): walk `1158/b001`, sprint `1158+1208/b001+b803` (the +50B is
the 7th bone sub-record), rappel-vertical `1081-1098/b001+3006`,
rappel-lateral `1132/b801+b803`, stationary-ADS-shooting `3806/3008/3006`
family with zero position keyframes.

### The "animation overlay" sub-record (and what it is not)

Ticks whose player record contains a **second** BMA bone composite
(+~80-100B) mark upper-body animation overlays: weapon raise at spawn
(29:58), launcher equip/fire/stow (29:07–29:03), hard-breach placement
(29:00–28:57), and both reloads (28:26–23, 28:16–14) — every cluster
matches the log. It is **not** per-shot (the 73 exact-ms ammo events sit
between/before these clusters; reloads happen between bursts), and melee
swings produce none. During the hard-breach interaction the player record
switches to a zeroed/stub payload form for ~48 ticks (this is what looked
like a "50 KB BMA hole" under signature scanning — ticks continued
throughout).

### Falsified / retired this session

1. **BMA-dedupe heartbeat bridge (session 2)** — over-counts when any
   second skeletal composite appears in a tick; retired for the frame
   counter.
2. **"Extras = shots" working hypothesis** — extras are animation
   overlays; shot timing comes from the phase-2 ammo events instead
   (which cross-validated the bridge to <0.5 s everywhere).
3. **Melee has a movement-record signature** — none found; the barricade
   melee window shows plain locomotion records only.

### Instruments

`scratch_rec3_analysis.py` (windows/z-profiles/extras vs ammo, counter
bridge), `scratch_rec3_walker2.py` (record walker + census),
`scratch_rec3_bridge_diag.py` / `_diag2.py` (how the BMA bridge was
falsified), `scratch_rec3_tails.py` (tail layouts), `scratch_rec3_frames.py`
(movement section is NOT live-region-framed), `scratch_rec3_bma_dump.py`,
`scratch_rec3_hexat.py` (hex instruments).

### Updated open questions (supersedes the session-2 list)

1. **Multi-player attribution** — still the gating item, but now sharp:
   record a 2-player round and confirm a second pawn handle; then find the
   handle → player-identity linkage (likely in the property log or spawn
   records, same as phase-2 weapon-entity attribution).
2. The 42-byte tail on stub (len-4) player records — layout unknown
   (14-byte tail: `[frame ctr u32][10 more bytes]`, also not fully mapped).
3. Rappel state marker: mode is currently inferred from record-len/tag
   profile; is there an explicit state flag (like ADS `3801/3806`)?
4. Lean-right (still unexplained), crouch marker, `3001`-skip condition.
5. What `3d7e00f0`'s six-xyz `400a` payloads describe (rope segments?).
6. The `62 73 85 fe` FC-UPDATE variant and prep-phase `c01f` static-entity
   position records spotted in slack samples — uncatalogued.

## Session 4 (2026-07-19) — 2-player attribution CRACKED (first multiplayer recording)

First non-solo recording: `MatchReplay\Match-2026-07-19_17-09-26-5760\`
(match `95cdc894-…`, Border, 1v1 PC+Xbox cross-play custom, 2 rounds,
backed up). R01: Xbox=Thermite (attack), PC recorder=Lesion (defense).
R02: roles swapped, PC=Osa (attack), Xbox=Mira (defense). Scripted
asymmetric-movement protocol (only one player moves at a time, both
directions, plus simultaneous-movement, proximity-cross, alternating
reload/fire, gadgets, and a round-ending kill). Ground truth: written
action log + phase-1 kill feed + phase-2 hit/ammo events.

### Attribution result

Both rounds resolve cleanly. Each player has a **pawn movement handle +
container handle pair**; asymmetric windows assign them unambiguously in
both directions (e.g. R01 "only Thermite moves" 29:35: pawn A 0 m /
pawn B 4.5 m; "only Lesion moves" 29:54: 5.1 m / 0 m), and the spatial
envelopes corroborate (defender confined to the site box, attacker roams
from spawn). Cross-validated against exact-ms property events:
the Gu-mine damage tick (28:29.916, hpAfter 107) matches the logged
mine step-on at 28:29, and the round-ending kill (27:42.797) lands 0.2 s
after the victim pawn's **last position keyframe** (27:42.571 — movement
records stop at death; both pawns' streams tear down ~3 s later at round
end).

### Multiplayer structure deltas vs solo

- **Handles are dynamic per round** — even round 1 vs round 2 of the same
  match differ; solo's `127000f0` was never a fixed id. Handle third byte
  also varies (`xx xx 06 f0` here vs `xx xx 00 f0` solo) — the walker
  header check is now `[3] == 0xF0` only.
- **One tick tail per tick group, not per pawn record.** Group layout:
  two 21-byte `4004` aux records, both pawns' `3001` containers, both
  pawns' movement records, then the single 14-byte tail with the frame
  counter (+5/tick as before). The solo-era per-record tail read only
  worked because one pawn was always last. Recorder's pawn is *usually*
  (92%) last in the group but not always — ordering is not an identifier.
- **Clock-reset hazard**: after the round-deciding kill the clock
  property resets to 0; those pairs must be excluded from the seq→ms
  regression (they silently skewed the slope to a bogus 94 Hz before
  filtering; with the filter the slope is 143.98/143.99 Hz — the same
  sequence space as rec3 after all).

### Handle → identity linkage (SOLVED, both players)

Binding records near the stream start hold
`[u64 player-id][few flag bytes][pawn handle]` for **every** player:

- recorder, R01: `…1269…483… 39 04 00 01 01 bc4a06f0` (@112)
- recorder, R02: `…1269…483… 01 04 a3d206f0` (@34198)
- remote, R01: `…1013…543… 21 04 ff 824406f0` (@35510)
- remote, R02: `…1013…543… 39 04 04 00 ff e8d806f0` (@32768)

The catch that hid this for a while: **players have multiple u64 ids and
the parsed roster rotates which one it lists per round.** The remote
player's binding id `10138221201673936543` (`9f de 1b e4 77 32 b2 8c`
LE) is not R01's roster id for them (`6366…496`) — but it IS their
roster id in R02. (It was briefly dismissed as a "common constant"
because it also appears near the recorder's binding — the binding
records sit adjacent in one region.) A parser must therefore match
binding ids against the union of each player's ids across the match —
or fall back to spawn-position matching (per-player `spawn` field from
phase 1). Related r6-dissect-style quirk to watch: R02's roster listed
`recordingPlayerID` = an id that matches *no* roster player that round.

### Instruments

`tools/research/scratch_2p_handles.py` (per-round: handle census,
tick-group counter bridge, per-pawn windows vs the action log) and
`tools/research/scratch_viz_2p.py` (two-player blueprint trace viz —
position dot + gaze cone + trail per player; gaze = held b802 samples;
a movement-heading fallback was tried and rejected because gaze and
heading are weakly coupled while strafing/backpedaling).

### Open questions after session 4

1. Scale test: a real 10-player match — 10 pawn pairs + 10 binding
   records expected; verify the walker, tick-group model, and id-union
   matching hold at that record volume.
2. Continuous facing-while-moving (b802 only fires while turning,
   mostly stationary; per-tick orientation likely lives in the unmapped
   bone composite).
3. The tick tail's second u32 (decreases irregularly mid-round — remote
   latency/interp related?), the 42-byte stub-tail layout, and the
   session-3 leftovers (rappel flag, lean-right, crouch, `3001`-skip,
   `62 73 85 fe` variant).

## Session 5 (2026-07-19) — 10-player ranked scale test PASSED

Real ranked round, no controlled protocol:
`MatchReplay\Match-2026-07-18_17-08-15-30520\…-R01.rec` (ConsulateY10,
Ranked, 10 players, 47 MB decompressed stream — ~9× the 2-player
recording). Ground truth: phase-1 kill feed (7 kills) + roster spawns.

### Results

- **Walker + tick-group model hold at scale**: 10 pawn handles + their
  containers identified generically (pawn = high record count with
  `b0xx`-family payload tags; container = `30xx`-family), tick counters
  still advance +5.
- **Attribution: 10/10.** Nine via binding records (id-gap between the
  u64 id and the pawn handle is 2–5 bytes; an early 14-byte "match" was
  a false positive — the scan now requires ≤8). The tenth player's
  binding id was not any id in that round's roster (the session-4
  multi-id quirk, now seen in the wild) — resolved by elimination.
- **Kill-feed validation: 7/7 victims' position keyframes stop within
  ±0.6 s of their (whole-second-quantized) death times** — deltas
  −0.10/+0.56/+0.06/−0.27/+0.02/+0.53/+0.34 s. Spawn clusters match the
  roster's per-player spawn fields (5 defenders at site, attackers at
  their chosen zones).

### The important fix: interpolate the bridge, never regress

Ranked frame rate varies through the round (~126 Hz average here); the
linear seq→ms fit drifted up to **33 s** by round end. The property
frames are a dense (seq, ms) table in the same sequence space as the
movement tick counters — **piecewise-linear interpolation through that
table** is the correct bridge and absorbs any fps variation. (Solo/2P
recordings only worked linearly because the client was locked at 144.)
This is the bridge design `recparser/positions.py` must use.

### Instrument

`tools/research/scratch_10p_scale.py` (generic pawn detection, binding
scan with elimination fallback, interpolated bridge, kill-feed
validation).

### Where phase-3 research stands

Every gating question is answered on real ranked data: record framing,
time bridge, per-player attribution, death semantics. Remaining open
items (facing-while-moving, state-marker leftovers, tail layouts) are
enhancements, not blockers. Next: brainstorm → spec → plan →
subagent-TDD productionization of `recparser/positions.py`.

## Session 6 (2026-07-20) — production-execution discoveries: anonymized ids, phantom pawns, death-time attribution

Not a recording session: these facts surfaced when the productionized
decoder (`recparser/positions.py`, branch `phase-3-positions`) first ran
against the full local corpus during plan execution, and were validated
with controller diagnostics before the decoder was extended. They refine
the session-4/5 attribution model.

### Anonymized roster ids (breaks the unique-id binding assumption)

Real rosters can list a **placeholder u64 id shared by several players**:
`0x5859B42200000000` (decimal `6366317606386794496`), low 32 bits zeroed,
with a rare `+0x0E` variant. Observed: Border R01 (2026-07-11 saved match)
— 4 of the 5 enemy players share the base value, the 5th has the `+0x0E`
variant, all `alliance 0`; Calypso R01 — one player ('Konqcr'). Binding
attribution is impossible for such players even though their pawn traces
decode fully. This is the same value session 4 already saw as "not R01's
roster id" (`6366…496`) — it is not a per-player id at all.

### Multi-id rotation confirmed at product scale

The session-4 rotation quirk holds beyond the controlled recordings:
players anonymized in one round can carry their real id in the next
(Border R01 enemies vs R02; S4 2-player R01 lists the placeholder, R02
lists the real binding id). Candidate follow-up: match binding needles
against the union of roster ids across the whole match.

### Phantom pawns (classification refinement)

Per round, 2–4 handles pass the b-family pawn classification (>=500
records, >50 family hits) yet contain **zero valid xyz keyframes**
(Border R01: 4 of 14; Calypso R01: 2 of 12). They are non-player
trackables. Product rule: a handle with no position keyframes is dropped
before attribution (census territory, silent) — this also unblocks the
single-remainder elimination fallback (Calypso: 12→10 pawns makes
'Konqcr' resolvable).

### Death-time attribution (new fallback, validated)

For pawns/players binding cannot resolve, the victim's **trace-end time
matches the kill feed**. Validation, Border R01 (5 anon enemies):
trace-ends 12.31/47.08/94.49/134.16 s vs kill times 12/47/94/134 s — four
bidirectionally-unique matches within the 2 s death tolerance; the fifth
(trace-end 66.73 s vs kill 70.0 s — victim stood still before dying;
keyframes are silent while stationary, session 1) correctly does NOT
match and resolves by elimination → 5/5. Cross-validation, Calypso:
'Konqcr' (attributed by elimination alone) died at 157.0 s; his pawn's
trace ends 157.01 s. Product rule (`attribute_pawns`): iterate
bidirectionally-unique matches to fixpoint after duplicate invalidation,
label `"death-time"`, then single-remainder elimination — never a
best-effort pick.

Known limit: multiple *surviving* anonymized players are indistinguishable
(Border R03: two survivor pawns / two anon survivors → honest per-pawn
errors, 8/10 attributed). Candidate follow-up: `recording_player_id` as
an extra binding needle; spawn-side/team inference.

## Session 7 (2026-07-20) — issue #11/#12 hardening shipped

Implemented from the session-6 findings' own "Known limit" and fix-direction
notes: a round-end-proximity plausibility gate on death-time edges (#11),
plus `recording_player_id` and cross-round roster-id-union binding needles
(#12.1/#12.2). All three validated pre-implementation against the full
local corpus via `tools/research/scratch_issue11_12_diag.py` (0/496 gate
regressions, +1 and +53 recovered bindings respectively) before being
coded — see `docs/specs/2026-07-20-issue-11-12-positions-hardening-design.md`
for the full design and evidence.

Remaining open from #11/#12, not attempted this session: #11's 20-50s
trace-overrun-after-kill / DBNO semantics question (needs footage or a new
controlled recording), and #12's survivor-ambiguity case (needs a new
spawn-side/team-inference signal).

## Session 8 (2026-07-22) — yaw signal has silent gaps during confirmed real turns, not just held facing

Not a recording session: surfaced while iterating on the 10-player Consulate
downstream viz (`tools/research/scratch_viz_10p.py` → `viz10_R01.html`,
session 5's recording, `Match-2026-07-18_17-08-15-30520-R01.rec`). The user
was scrubbing playback and noticed GreasyJam's gaze cone held one direction
from ~2:54 to ~2:48, though they recalled turning (north-ish → south-ish →
northwest-ish) around 2:52 while watching their own footage back.

### Confirmed: a real ~4.1 s gap with zero `b802` records, not a filter artifact

Re-scanned the raw decompressed stream directly for GreasyJam's pawn handle
(`0abd18f0`) in the bracketing clock window, bypassing the POC script's
"pure yaw" quaternion filter (`abs(qx)<0.05, abs(qy)<0.05, |qz²+qw²-1|<0.05`)
entirely. Result: 66 `b802` records in `[166000, 176000]` ms, **all 66 pass
the filter cleanly (0 rejected)**, and there is a genuine, complete absence
of any record between ms 169071 (yaw ≈ +49.1°) and ms 173156 (yaw ≈ −13.7°)
— exactly the window the user says they turned. The gap is in the source
`.rec` bytes themselves, confirmed at decode time, not introduced by
extraction-side filtering.

### This is a sharper case than session 4's open question 2

Session 4 already noted "`b802` only fires while turning, mostly stationary"
and session 2 confirmed it stays silent when facing is *held* fixed during
movement. This is different: the user asserts facing genuinely changed
(a real turn-and-partial-return) and the record family still produced
nothing for ~4 s, versus firing every ~35 ms during the windows immediately
before/after. Whatever gates `b802` emission on the game/replay-engine side,
it is not simply "silent only while facing is constant."

### Confirmed at the production-parser level too

`recparser/positions.py::extract_traces` reads the same `YAW_TAG = b"\xb8\x02"`
with an even weaker filter (only checks `qz`/`qw` are finite and non-zero —
no `qx`/`qy` purity check at all) and already documents the field as
`yaw: list # [(t, deg)] sparse - fires only while turning`. So this is not
a POC-only limitation: any consumer built on `recparser/positions.py`
output (including a downstream React viewer) inherits the identical gap.
Frontend interpolation (tested: removing the POC's 300 ms max-gap cutoff in
`sampleSeries` so it always interpolates) only draws a plausible-looking
path between the two real endpoints either side of the gap — it cannot
recover the true mid-gap direction, since that direction was never
recorded. There is no richer signal to extract differently; this is a
data-availability ceiling, not a rendering or parsing bug.

### Open question for next session

Why would a confirmed real turn-and-return produce zero `b802` events for
~4 s when adjacent windows emit one roughly every tick (~35 ms)? Not
investigated yet: whether the player was leaning/vaulting/ADS during this
specific window (a state that might suppress the yaw event independently of
position, the way `3801`/ADS and lean already gate other record families),
or whether this is engine-side event coalescing that can drop an entire
turn if it starts and reverses within one internal check interval. Needs a
dedicated controlled recording (scripted quick turn-and-return, various
stances) to reproduce and isolate.

## Session 9 (2026-07-22) — ROOT CAUSE CONFIRMED: `b802` is silent for the entire duration of a sprint, regardless of camera input

Two-stage investigation. First, re-examined the session-8 gap itself against
the production decoder (`recparser/movement.py`/`positions.py`, not the POC's
ad hoc walker): the gap's 117 silent tick groups have a position-only tag mix
(`b001`/`b801`/`b803`, occasionally `b003`) and a speed profile that ramps
0 -> 4.5 m/s -> 0 across the window — a textbook sprint accel/decel curve,
not a stationary turn. Whole-round census for the same pawn: only 2 of 26
`b003`-tagged ticks have any `b802` within 100 ms anywhere in the round
(both single-tick sprint-boundary artifacts). Cross-checked against the
other 9 pawns in that ranked round: the pattern doesn't hold uniformly (two
pawns show heavy overlap), so this alone was correlational, not proof -
see `tools/research/scratch_yaw_gap_diag.py` /
`scratch_yaw_gap_sprint_check.py`.

### The controlled recording that settles it

Second recording, same protocol discipline as sessions 1-3: solo custom
game, Border, GreasyJam, Vigil (defense). Ground truth: the user's written
game-clock action log, six back-to-back cases isolating sprint state from
camera-yaw change from movement-heading change:

1. Sprint straight, camera still (baseline).
2. Sprint straight, deliberate camera sweep (look left/right/left/center,
   snap right, back to center) mid-sprint.
3. Sprint into a curved/strafed path, camera held still.
4. Sprint, then stop, then four stationary ~90 deg turns.
5. Regular walk/strafe with camera movement ("i think i'm strafing here" -
   the user's own lower-confidence note).
6. Sprint with two deliberate camera snap-turn-and-return events.

Decoded with `recparser`'s production pipeline directly (`tools/research/
scratch_sprint_yaw_controlled.py`): per-tick tag + speed dump for every
window.

**Result, case 2** (the sharpest test - camera moved six separate times
while sprinting in a straight line, so movement heading never changes):
130 consecutive ticks at a rock-steady 4.5-4.9 m/s, tags rotating purely
through the position family (`b001`/`b801`/`b803`/`b003`) - **zero** `b802`
for the entire ~4.5 s of sprint, despite six distinct look changes. The
instant the player hits the wall and stops (speed drops to 0.92 then
0.0 m/s), tags switch to the idle family (`3006`/`3007`/`3806`) and the
*only* `b802` in the whole window fires seconds later, while stationary.

**Result, case 6** (reproduces the original session-8 scenario directly):
two described camera snap-and-return events, visible in the *speed* trace
as two dips (4.8 -> 3.8 -> 4.6 m/s, then 4.6 -> 3.2 -> 4.5 m/s - the snap
input perturbs stride speed) while the tag stream stays pure `b001`/`b803`
throughout. Zero `b802` anywhere in the window.

**Control, case 4**: sprint -> stop -> four stationary turns. 51 `b802`
records, all clustered after the stop, none during the initial sprint leg -
confirms the decoder and the stationary-turn behavior (session 1) both
still work correctly on this same recording; the silence is specific to
the sprinting portion, not a decode failure.

**Case 5 - inconclusive, flagged not fixed.** Walking speed here (~3.1 m/s,
session 2's "regular jog" band) is below the sprint threshold, so it should
have been a clean camera-movement-while-not-sprinting test. But the only
two `b802` records in the window land on a fully stationary idle stretch
(surrounded by `3006` idle ticks, zero position keyframes) rather than
during the walking segment itself - the walking segment produced zero
`b802` too. Given the user's own "(i think i'm strafing here)" caveat on
this case, the simplest reading is the camera wasn't actually swept much
during the sampled sub-window; it is also possible the gating threshold is
lower than full sprint and extends into jog speeds. Not resolved - a future
session should test jog-with-deliberate-turn in isolation, with a sharper
ground-truth callout of exactly when the camera moves.

### Retired this session

**`b003` as a sprint marker (session 2/6).** Case 1 (unambiguous ~4.3-5.4
m/s sprint, zero camera input) produced **zero** `b003` records over ~2.5 s
of continuous sprint. `b003` clearly correlates with sprint but is not a
reliable per-tick sprint flag; speed itself (>~4 m/s here) is the robust
discriminator, not any tag.

### Conclusion

The session-8 gap was never a coalescing bug or a lean/vault/ADS
interaction. `b802` (the per-tick yaw-only quaternion) is not emitted at
all while the player is at sprint speed, independent of how much or how
sharply the camera moves during that sprint - and resumes emitting on the
very next tick after sprint ends. This is a genuine data-availability
ceiling for phase-3 yaw during sprint, the same category as the
already-documented "silent while stationary" gap for position, and should
be called out explicitly wherever `PlayerPositions.yaw` is consumed
downstream (currently documented only as "sparse - fires only while
turning" in `recparser/positions.py`, which is technically true but hides
the sprint case).

### Instruments

`tools/research/scratch_yaw_gap_diag.py` (per-tick tag/length/bone-count
dump around the original gap), `scratch_yaw_gap_sprint_check.py` (whole-round
b003/b802 co-occurrence census, cross-pawn), `scratch_sprint_yaw_controlled.py`
(session-9 controlled-recording six-case breakdown).

### Open questions after session 9

1. Case 5's jog-speed ambiguity (above) - needs a cleaner isolated test.
2. Whether the sprint gate is a hard speed threshold or a discrete
   sprint-state flag (indistinguishable with this data - speed and sprint
   state move together in every case tested).
3. Whether any other record family carries a usable orientation signal
   during sprint (the unmapped bone composite remains the candidate,
   per session 4's open question 2 - not attempted this session).

## Session 10 (2026-07-22) — bone-composite decode attempt: found a second unit quaternion, but it looks like gait, not look-direction

Goal (per issue #17's fast-follow note): find a per-tick signal in the
unmapped bone composite that survives sprint, to replace `b802` as a
yaw source during the gap. Used the same session-9 recording - no new
capture needed for this first pass.

### False start: naive byte-diffing is dominated by the position/time confound

First attempt diffed full payload bytes between "look left" and "look
right" ticks (per the user's game-clock log) during case 2 (sprint
straight). The strongest-scoring offset (byte 8) turned out to be nothing
more exotic than byte index 2 of the position-x float itself - during one
continuous straight sprint, x drifts smoothly and monotonically with time,
so it "correlates with window" exactly like a real signal would, for a
reason that has nothing to do with orientation. Confirmed by printing
offset-8's raw value alongside decoded x across the whole window - lockstep
match. Every other top-scoring offset from that pass was in the same
positional or tail-counter (near record end, also drifts with time) family.
**Lesson: any statistical diff across temporally-ordered windows during
continuous unidirectional motion is unreliable without an explicit
"returns to previous value" check or a known-good ground truth signal to
correlate against directly.**

### Better approach: correlate against b802's OWN ground truth, in the SAME record

`b802` records still carry the bone composite after their quaternion (every
`b802` record in this file has exactly one `020070889858` BMA marker,
consistently at relative offset 26). Correlating every byte offset after
that marker against `b802`'s own decoded angle (180 samples, full
-180..+180 range, zero position confound since this uses the SAME record's
already-trusted value) initially found nothing above noise - until the scan
was restricted to a single length-homogeneous subset (`len==1132`, 148 of
180 samples; mixing different composite shapes under one fixed byte offset
was itself another confound). On the homogeneous subset:

- Offset 1123 (relative to record start): range [-1.0, 1.0], corr with
  sin(yaw) = 0.881.
- Offset 1127: range [0.0, 1.0], corr with cos(yaw) = 0.960.
- These sit at record-end minus 9 and minus 5 bytes respectively - i.e. a
  4-float unit quaternion occupies the LAST 16 bytes of the record
  (`len-17` to `len-1`), matching `b802`'s own `(0, 0, sin θ/2, cos θ/2)`
  convention almost exactly: `ex, ey ≈ small non-zero (0.01-0.04)`,
  `ez = sin(θ/2)`, `ew = cos(θ/2)`.

**Validated tight against ground truth:** reconstructing yaw from this
end-of-record quaternion across all 180 `b802` samples gives mean absolute
error 0.49 deg (max 87 deg, a handful of outliers) against `b802`'s own
angle, with `norm(ex,ey,ez,ew) == 1.0000` almost everywhere - this is a
real, distinct, valid unit quaternion, not noise.

### First (wrong) read, then the correction: it's real yaw, not gait

Checked the same `len-17..len-1` slot on POSITION-tagged records:
`b001`/`b801` read as all-zero or a garbage non-unit norm there - not
populated the same way for those tags. `b803` (session 2/3's "extra
7th-bone, sprint-adjacent" tag) DOES populate it with a valid unit
quaternion.

Initial read of `b803`'s values during cases 2/6 (sprint + deliberate
camera moves) looked like wild, implausible swings - but that was an
analysis bug, not a property of the data: the stability check had printed
every 4th sample (`rows[::4]`), which chops a smooth trajectory into
noise-looking jumps. Re-run over every sample without the subsampling,
case 2's trajectory is a clean, continuous, physically plausible sweep:
90 -> 133 -> 18 -> 148 -> 84 -> 3 -> 100 degrees, matching the user's
logged look-left/right/left/center/snap-right/center sequence, at rates
mostly in the 50-350 deg/s band with brief ~600-1000 deg/s spikes landing
exactly on the two moments the user described as a "snap." **This is
`b803`'s embedded quaternion tracking real camera yaw during sprint.**

### Confirmed with a second controlled recording: `b803` only appears when the camera actually moves

Session-10 follow-up recording, same protocol discipline: Border,
GreasyJam, Ash, ~10s of sustained sprint (4.9-5.0 m/s) with the mouse
input **disabled entirely** - zero camera movement by construction, not
just "held still" by intent. Result: 262 `b001` + 23 `b801` records,
**zero** `b803` records over the whole window. Combined with session 9's
case 1 (sprint straight, camera held still by intent) also producing zero
`b803`, the pattern is now confirmed twice, independently: `b803` (and its
embedded yaw quaternion) is emitted specifically when the camera is being
adjusted during sprint, the same functional role `b802` plays outside of
sprint. When there's no camera input, there's nothing to record and
nothing is lost.

### Validation quality

Cross-checked the embedded quaternion against `b802`'s own decoded angle
across all 180 `b802` samples (same record, `len-17..len-1` vs the primary
`tag+6:22` quaternion): 179/180 within a few degrees, mean absolute error
0.49 deg. The single outlier (87 deg off, `len=1140`, a length variant seen
only once) is very likely a genuine mid-tick transient, not a decode bug.

### Conclusion

**The session-8/9 yaw gap is now closable.** `b803`'s trailing 16 bytes
(`payload[length-17:length-1]`, unpacked as `<ffff>`, same
`(qx≈0, qy≈0, qz=sin θ/2, qw=cos θ/2)` convention as `b802`) carries real
camera yaw during sprint, gated on whether the camera actually moved that
tick - exactly mirroring `b802`'s own "fires only while turning" behavior,
just under a different tag because sprint's record shape differs. This
isn't a full fix for every gap (a sprint with genuinely zero camera input
still has no yaw samples, correctly, since nothing changed) but it should
eliminate the specific "confirmed real turn produces silence" failure mode
that started this whole investigation.

### Next: productionize

Not yet wired into `recparser/positions.py` - `extract_traces` currently
only reads `YAW_TAG` (`b802`). Extending it to also pull this quaternion
from `b803` (with a `norm≈1` sanity filter, matching `MAX_COORD`-style
bounds already used for position) and merging both into one sorted yaw
series is a small, well-scoped change once the user wants to move from
research to implementation.

### Instruments

Ad hoc, inline (not saved as standalone scripts this session - the
homogeneous-length correlation scan, the end-of-record quaternion
extraction/validation, and the rate-of-change check are the reusable
pieces for the eventual productionization).

### Open questions after session 10

1. Whether other, still-unexamined bones in the composite carry anything
   useful (not needed now that `b803`'s slot is confirmed real, but noted
   for completeness).
2. The exact byte layout `b803` uses to reach `len-17` (relative to the
   BMA marker or a bone count, not just "record end") - the current
   extraction anchors on record length, which held across every case
   tested but hasn't been stress-tested against every possible composite
   shape (e.g. the double-BMA "animation overlay" ticks from session 3).
3. Whether `b801`/`b001` ever carry an equivalent signal under a different
   internal offset (not found this session, not exhaustively ruled out).

## Session 11 (2026-07-22) — pitch hunt: every cheap hypothesis falsified

Goal (per `docs/specs/2026-07-22-phase-3-pitch-research-kickoff.md`): find a
per-tick pitch (look up/down) signal, since `b802`/`b803` are yaw-only by
construction. New controlled recording, Border, Zofia (solo), match
`e41cee04-41c6-4de6-8e86-145857922fa2`
(`Match-2026-07-22_20-16-17-33372-R01.rec`), scripted level/up-clamp/
down-clamp windows across stationary, walking, sprinting, and ADS.

### Ground-truth correction made mid-session: ramp vs hold

The original window design (kickoff doc) conflated "start looking up" ->
"reach the top" as if it were a held state. It's the RAMP. The genuine held
state is the interval AFTER "reach the top/bottom" until the next logged
action. Re-derived clean windows before drawing any conclusion: `level`,
`ramp-up`, `HOLD-top`, `ramp-down`, `HOLD-bottom`, repeated for ADS. This
matters because a field that's flat through a mislabeled "clamp window"
that's actually a ramp looks like weak evidence either way; a field that's
flat through a genuine HOLD at two different real angles is a clean
falsification. `tools/research/scratch_pitch_hunt.py` carries the corrected
windows with this note inline.

### Falsified: `BMA` (head bone) and `BMB` (chest bone) local quaternions

The literature-claimed layout (kickoff doc: 6B/5B magic + `[xyz f32][1.0]
[quat xyzw][1.0]`, quaternion at `marker+len(magic)+16 : +32`) decodes a
genuine, valid unit quaternion (norm 1.0000 across ~1900 samples per bone) -
so the byte offset itself is right. But correlated against the corrected
hold windows, both bones are **frozen essentially identical** across
`level`, `HOLD-top`, and `HOLD-bottom` (hip-fire and ADS alike, to 3-4
decimal places) - genuinely different real look angles produce the same
quaternion. The one window that DID show large variance (`level(2)`,
29:48-29:47, the brief "look back to level" snap) suggests these bones
track something like recent-motion/animation-blend, not a continuous aim
value. Cross-validates against each other (BMA and BMB show the identical
pattern) but not against ground truth. **The literature's "aim pitch lives
in BMA/BMB via quaternion composition" claim is falsified for this byte
offset** - right about record existence and validity, wrong about field
semantics, same trap as the health-hash and `0x41B24805` dead ends.

### Falsified: blind byte scan of the full per-tick record

Scanned every 4-byte-aligned offset in the dominant common record (`3006`
idle-tick tag, 1081 bytes) across `level`/`HOLD-top`/`HOLD-bottom`, as
float32, then again as int16/int32 (in case pitch is quantized/fixed-point
rather than float). One weak candidate survived the filter (offset ~756):
separation of ~0.07 as float, or a near-saturated int16 value (~96% of
range) implying <2 deg of spread if read as an angle - not plausible as a
pitch field carrying a real clamp-to-clamp range. No other offset in
either record survived a "flat within each hold, distinct between holds,
correctly ordered" filter.

### Falsified: `b802`'s own primary quaternion has zero pitch component

Re-checked `b802`'s already-shipped quaternion (`tag+6:22`) directly against
this recording's dedicated up/down-only windows (zero body yaw the whole
time) - `qx` and `qy` are exactly `0.0000` throughout, including `HOLD-top`
and `HOLD-bottom`. Confirms the "yaw-only by construction" characterization
holds even under a test built specifically to break it (every prior
recording that established this used turning/sprint, never a dedicated
vertical-look script).

### Checked and ruled out: the post-clock property-log region

`recparser/proplog.py`'s live-tick region (post `ClockTable.region_start`)
carries no per-tick player orientation data at all. Its single dominant
handle (`302502f0`, ~1900 hits) turned out to carry only the round clock
(`1837466c`) and the already-known `time` property (`1f07efc9`, used
elsewhere for kill-feed/match-feedback timing) - nowhere near the density
needed for a continuous per-tick camera signal, consistent with the
original phase-3 kickoff doc's own finding that FC-UPDATE/BMA/BMB have zero
occurrences after `region_start`. Cheap to check, cheap to rule out.

### Parked, not falsified: composite sub-records 3-6 are a different record shape

Assumed (per the "count: 6/7 bone sub-records" characterization from
earlier sessions) that entries 3+ in the per-tick bone chain would be more
42-byte bone quaternions at a constant stride. Measured the real layout
instead: `BMA` is a 42-byte entry (6B magic + 36B payload), `BMB`
immediately follows as a 41-byte entry (5B magic + 36B payload) - so the
"magic" bytes are really `[flags][4-byte property hash]`, since `BMB`'s
5-byte magic is `00` + the same 4-byte hash pattern convention as `BMA`'s
`0200`+hash. Entry #3 breaks the fixed-stride assumption entirely: it's a
visibly different shape (`[flags][hash][4-byte entity handle][payload]
[1.0 pad] x2`), and the "hash" fields inside entries 3+ are literally the
**same** `70889858`/`2c36149b` values from `BMA`/`BMB`'s own magics,
re-appearing with a different flag-byte prefix (`0b` instead of `02 00`)
next to a repeated entity handle. Reads as a generic property-style
entity-reference record that points back at the bone hashes, not four more
independent skeletal bones - matches the open, never-resolved question from
session 3 ("what the composite's trailing property-style sub-records...
reference"). Not decoded this session - would require reverse-engineering a
new generic record grammar, a bigger task than anything else tried today.
Left open for a future session; user chose to stop here rather than commit
to it now.

### Outcome: failure, per the kickoff doc's accepted outcome

No pitch signal found. Every hypothesis cheap enough to test in one session
was tested and falsified: both named bones, a blind scan (float and
fixed-point) of the entire per-tick record, `b802`'s own quaternion, and the
post-clock property-log region. Per the kickoff doc's done-gate, this is
the accepted "failure" outcome, not a blocker for anything already shipped.
Roadmap phase 3 stays as-is. The one remaining, unexhausted lead is the
composite's sub-records 3-6 (generic property-style format, not yet
reverse-engineered) - a real option for a future session, not a dead end,
just not pursued today.

### Instruments

`tools/research/scratch_pitch_hunt.py` (committed - `BMA`/`BMB` decode and
window correlation, with the ramp-vs-hold note inline). The blind byte
scans (float/int16/int32 offset sweep) and the sub-record-3-6 layout
measurement were ad hoc, inline this session - not saved as standalone
scripts.

### Open questions after session 11

1. The composite's sub-records 3-6 generic format (`[flags][hash][entity
   handle][payload][1.0 pad] x2`) - undeciphered; unknown whether any
   instance of it carries a usable orientation value.
2. Whether pitch is simply not recorded in this replay format at all (a
   real possibility some multiplayer games don't network-replicate vertical
   aim, only replicating it client-side for local rendering) - not proven,
   but consistent with every result this session.
3. `LEVEL2`'s (29:48-29:47) large bone-quaternion variance, unexplained -
   parked as a side-observation, not investigated further.

## Session 12 (2026-08-28) — lean-left re-derived and confirmed independently; lean-right re-checked, still parked

Prompted by a Siege Coach investigation (issue #43): their first-person
replay camera showed a consistent 0.5-2.1 m horizontal offset between a
killer's trace root and the true shot origin on several real hits, pointing
at an undecoded lean/camera-lateral signal. Session 2's lean-left claim had
never been saved as a script or re-verified since, so this session
re-derives it from scratch on the same recording (session 2's "recording
2", `Match-2026-07-19_14-24-49-8216`) before trusting the prose numbers.

### False start: the first "positive control" was contaminated

An initial full-record byte/float32 differential scan (center vs pooled
lean-left vs pooled lean-right windows, following the same method as
session 11's blind scans) found exactly one candidate distinguishing center
from lean-left: a binary-looking float that was 1.0 throughout center and
lean-right, 0.86 (high variance) pooled across lean-left. Taken at face
value this looked like a clean recovery of the known signal. It was not: a
full per-tick time series (not pooled means) showed the value is a flat 1.0
constant across every logged lean-left AND lean-right window, and steps to
0.0 exactly once, at the "un-ADS, stay leaned left" log line (28:08) - an
ADS-active flag, not a lean marker. One of the three lean-left windows used
in the pooled scan (28:12-28:08) straddled that ADS/un-ADS transition, and
the resulting mix of 1.0/0.0 samples produced the spurious "signal." Lesson
for future differential scans on this recording: exclude any window that
crosses a logged state transition, and always eyeball the raw per-tick
series before trusting a pooled mean/stdev - a contaminated window looks
exactly like a real, noisy signal in aggregate.

### The real signal

With the contaminated window dropped, the same scan found nothing "tight."
Widening to full per-tick inspection (not pooled) of the whole `BMA`-tag
region (roughly +15 to +87 relative to the tag hit, the same broad region
session 2 attributed to the head/chest bones) found a 4-float,
quaternion-shaped block that:

- Sits at a stable baseline throughout every center and lean-right window
  (session 2's recording 2: roughly `-0.32, -0.52, -0.68, -0.60`).
- Ramps smoothly (~1 s) to a different, stable value throughout every
  lean-left window, then ramps back.
- Appears to sign-flip mid-hold in some windows. This is not a second
  state: all four components flip together with magnitudes unchanged - the
  quaternion double-cover property (`q` and `-q` encode the identical
  rotation), an engine/encoding artifact, not new information. Taking the
  absolute value of one component collapses this correctly.
- Matches session 2's "head and chest values essentially mirror-swap" note:
  two of the four components swap values with each other between the two
  states, consistent with a genuine bone-pair reorientation, not a single
  translated offset.

One component (`BMA` tag offset + 30) was used as the detector:
`|value| > 0.40` separates the two states (center/lean-right cluster near
0.32, lean-left near 0.48-0.60). Run across the ENTIRE recording (not just
the lean block) with no duration filter, the raw threshold crosses 85
times - but 82 of those are blips under 500 ms scattered through ordinary
walking, sprinting, strafing and crouching elsewhere in the file (ordinary
camera motion crossing the threshold momentarily). Filtering to holds of at
least 900 ms leaves exactly 3 runs, matching the three logged lean-left
windows almost exactly: `28:34->28:28` (5865 ms, logged `28:33->28:27`),
`28:19->28:17` (2878 ms, logged `28:19->28:16`), `28:13->28:06` (6418 ms,
logged `28:12->28:08` plus the "stay leaned left" tail into "center
(un-aimed)" - the player's pose genuinely held past the un-ADS log line, so
the longer run is correct, not an error). Zero false positives, zero missed
holds. Script: `tools/research/scratch_lean_hunt.py` (committed).

**What this is not, yet:** a meters value. Session 2's "~0.5 m lateral" was
evidently a geometric approximation from this quaternion, not a stored
distance; converting it to real lateral displacement would need a camera
pivot/arm-length assumption not yet derived or validated. What is decoded,
cleanly and independently confirmed, is a two-state marker: leaning left,
or not.

### Lean-right: re-checked, conclusion unchanged, reason strengthened

The same full-record scan (byte-level and float32, both the player's body
handle and the one weapon-adjacent handle that co-occurs with it every
tick) found nothing for lean-right - no offset with a low-noise, consistent
shift between center and lean-right, discrete or continuous. This is a
materially more thorough check than session 2's known-offsets-only look,
and it reinforces the same conclusion: parked, not guessed. The record-
length-agnostic BMA-relative approach that worked for lean-left ruled out
a form-shift explanation (the tag sits at a consistent relative offset
across the record shapes checked). Per CLAUDE.md's decodability rule, this
is not yet decoded, not unrecoverable - the game renders the lean-right
camera shift from the file. The next real avenue is a controlled recording
targeting lean-right specifically, or a scan of every entity handle in the
stream rather than just the two known to co-occur with the player.

### Outcome

Lean-left: re-derived independently, confirmed 3-for-3 against ground
truth with zero false positives elsewhere in the recording. Ready to
productionize as a boolean per-tick field; see
`docs/specs/2026-08-28-lean-left-offset-design.md`. Lean-right: still
parked, now with a stronger negative result and a documented next step.

### Instruments

`tools/research/scratch_lean_hunt.py` (committed - the BMA-relative
detector plus the whole-recording duration filter, cross-referenced against
the ground-truth log inline). The differential scans (pooled and per-tick,
including the contaminated first attempt) were ad hoc this session, not
saved as standalone scripts.

### Open questions after session 12

1. Whether the BMA-relative offset-30 detector and the 0.40/900 ms
   thresholds generalize to other weapons, operators, and record shapes
   beyond this one controlled recording - needed before shipping broadly,
   not yet checked against the wider corpus.
2. The precise geometric meaning of the quaternion (which two components
   mirror-swap and why) - not needed for a boolean field, but would be
   needed for any future numeric lateral-offset output.
3. Lean-right's signal, if it exists, is not in the player's body handle or
   the one weapon-adjacent handle checked. A controlled recording or a
   full-stream handle sweep are the remaining avenues.

## Session 13 (2026-08-28) — leanLeft is not shippable yet: the detector is entangled with camera orientation, not a clean lean/center binary

Session 12 shipped `positions.players[].leanLeft` (implementation plan
`docs/plans/2026-08-28-lean-left-offset.md`, branch `research/lean-left-offset`).
Its own Task 4 required a corpus-wide sanity check before shipping broadly
(see that plan's Task 4). Running it found a real, serious problem. **This
session's outcome: the feature is NOT ready to ship.** `PlayerPositions.lean_left`,
`extract_lean` and the Tier 1 check are committed on the branch (through
commit `bb209f5`), but the underlying signal is not what session 12 believed
it was, and no fix attempted this session solved it. Do not merge this
branch or trust `leanLeft` output until this is resolved.

### The corpus check's finding

Task 4's `tools/research/scratch_lean_corpus_check.py` (uncommitted, sitting
locally on the branch) measured a maximum True-tick fraction of 62.8% for
one player-round (`Match-2026-07-12_17-21-40-21844` round 3, `frfrmyg`,
2909/4635 ticks) - far past the plan's 15% stop threshold. Task 4's
implementer correctly stopped (BLOCKED status, nothing committed) rather
than push through.

### Root cause of the frfrmyg case: a frozen value, not a decode bug in the usual sense

Dumping the raw quaternion component (`BMA_TAG` offset + `LEAN_LEFT_OFFSET`)
chronologically for `frfrmyg` (pawn `aa681bf0`) showed the value **perfectly
frozen at exactly `-0.8300`** for a continuous 98-second stretch (game clock
2:41 down to 1:03 remaining), with only trivial float noise (`-0.8299`)
inside that span. This is not death: `frfrmyg`'s actual death is at 53s
remaining (confirmed via `hits[]`), roughly 10 seconds of real, changing
values *after* the frozen stretch ends. `frfrmyg` was Kapkan, a defender who
plausibly held one stationary, un-moved camera angle for that long. The
value stops updating because nothing about the pose is changing tick to
tick - consistent with how `trace`/`yaw` are already documented elsewhere
in this file as "silent while stationary." The frozen value itself,
`-0.83`, sits far outside every previously observed center (~`-0.317`) or
lean-left (~`+0.48` to `+0.60`) value.

### Cross-validation against a second controlled recording

The user recorded a fresh controlled Oregon match specifically to test this
further (`Match-2026-08-28_16-46-10-18612`, GreasyJam/Ash, matchID
`3b3630c4-e3bc-4b51-90f2-39ca6c3ee32c`, backed up to `Saved GT Matches`),
with a dense hand-written log of 17+ lean-left/lean-right transitions
including several deliberately "very quick" taps. Its player pawn does not
resolve through the normal `classify_handles` pipeline (a short custom-game
recording; found instead by taking the handle with the most `BMA_TAG`-tagged
records, `acaf02f0`).

Run-detecting the raw threshold-crossing value against this recording found
7 runs, and their timing lines up with the logged lean-LEFT events (never
lean-RIGHT, consistent with every prior session - lean-right produces no
signal in this field): every run's value stayed within `|v|` about `0.40` to
`0.48`, matching session 2's Border/Vigil range almost exactly despite a
different map, operator, and (presumably) different facing directions
during the two recordings. One genuinely quick tap (~29:13, 486 ms) fell
below `LEAN_LEFT_MIN_HOLD_MS` and was correctly filtered as noise - a real,
known precision/recall trade-off of the hold filter, not a bug.

### Attempted fix: narrow to a band. Partially worked, then failed corpus-wide

Hypothesis: real lean-left lives in a tight band (`0.40` to about `0.48-0.60`
with headroom), and `-0.83` is a different, uncharacterized state entirely.
Tested by re-running the corpus check with `0.40 < abs(v) < 0.60` instead of
the open-ended `abs(v) > 0.40`.

Result: it fixed the specific case investigated (`frfrmyg`: 67.8% -> 4.6%)
and a couple of others (`Match-2026-07-12_17-21-40-21844` round 6, one pawn:
55.7% -> 10.0%; `Match-2026-07-12_18-55-16-21844` round 4: 51.1% -> 8.7%).
**It did not fix the broader corpus.** The majority of the corpus's
high-fraction player-rounds were essentially unchanged: 58.2% -> 58.2%,
58.3% -> 56.4%, 55.3% -> 53.5%, 53.3% -> 52.3%, 51.8% -> 49.7%, 51.6% ->
49.3%, 51.3% -> 49.4%, 49.6% -> 48.3%, 48.4% -> 48.4%, 47.4% -> 45.1%, 46.8%
-> 42.8%, 46.5% -> 44.7%, across `Match-2026-07-12_17-21-40-21844` (several
different rounds and pawns), `Match-2026-07-12_15-49-41-21844`,
`Match-2026-07-12_16-56-02-21844`, `Match-2026-07-18_19-32-53-22740`,
`Match-2026-07-11_18-09-55-14148`, `Match-2026-07-11_18-26-33-14148`,
`Match-2026-07-11_18-37-35-14148`, `Match-2026-07-12_19-21-59-21844`.
786 pawn-rounds were analyzed total.

These are not `-0.83`-style outliers. Their values already sit *inside* the
`0.40`-`0.60` "real lean" band - the same band that both controlled
recordings' genuine lean-left holds occupy - yet cannot plausibly represent
real held leans for roughly half of an entire round.

### The real problem: this component is not a clean lean/center binary

Working hypothesis, not yet confirmed: the raw quaternion component is
sensitive to the player's overall camera orientation (yaw and/or pitch), not
purely to lean state. Session 2 and the new Oregon recording happening to
share the same `~-0.317` "center" baseline may be a coincidence of both
testers facing a similar relative direction when centered, not evidence of a
universal constant. A long stationary hold freezes the component at
whatever value corresponds to that moment's orientation - for `frfrmyg`
that was `-0.83` (safely outside the lean band), but for a large fraction of
real players across the corpus, their frozen "just looking somewhere,
not leaning" value apparently lands inside the `0.40`-`0.60` band by
coincidence often enough to produce these huge false-positive fractions.
If true, no fixed threshold or band on this one component - however
tightly calibrated - can separate real lean-left from "stopped moving the
camera while facing some particular direction," because both produce the
same kind of sustained-constant-value signature.

### What was NOT done this session (the real next step)

The natural test was not run: correlate this component's frozen/resting
value against the player's own decoded `yaw` at the same moments, across
several of the corpus's high-fraction cases, to see whether "centered, no
lean" value is actually `f(yaw)` rather than a constant - and if so, whether
the true lean-left signal is a *relative* deviation from that
orientation-dependent baseline, not an absolute value. This needs the
existing corpus data (no new recording required) and is the recommended
starting point for the next session.

### State of the branch and what to do with it

`research/lean-left-offset` HEAD is `bb209f5` (Tasks 1-3 of the
implementation plan: `extract_lean`, `PlayerPositions.lean_left`,
serialization, `PARSER_VERSION` 0.4.2, the Tier 1 check). **This is
committed but not validated** - Task 4 (ground truth + corpus-wide
validation) is blocked and the plan is paused there, not abandoned. Local,
uncommitted changes from the blocked Task 4 remain in the working tree:
`tests/test_positions_integration.py` (modified, adds the session-2
ground-truth integration test with a documented ramp-margin fix) and
`tools/research/scratch_lean_corpus_check.py` (new, the plan's original
corpus sanity script). `docs/plans/2026-08-28-lean-left-offset.md` is also
uncommitted. None of this should be discarded - resume from here.

`tools/research/scratch_lean_band_check.py` (committed this session) is the
corpus-wide old-threshold-vs-band-threshold comparison script whose output
is quoted above; rerun it (or extend it to correlate against yaw) rather
than rebuilding the corpus sweep from scratch.

### Outcome

Negative but load-bearing: the frfrmyg-style frozen-value failure mode is
understood and partially fixed by band-narrowing, but the band fix does not
generalize, and the deeper cause (orientation entanglement, not a threshold
calibration problem) is identified but not yet confirmed or fixed. Per
CLAUDE.md's decodability rule, this is not yet decoded, not unrecoverable -
the game renders correct lean state from the file regardless of camera
orientation, so the entanglement is a property of this one decode approach,
not a ceiling on the format. `leanLeft` stays unshipped until the
yaw-correlation check above is run and a real fix is found.

## Session 14 (2026-08-28): the BMA quaternion is a pose in the pawn's own frame, and lean-left is a fixed pose, not a threshold

Session 13 left one test recommended and not run: correlate the
`BMA` + 30 component's resting value against the player's decoded `yaw`.
This session ran it, and the answer falsified session 13's hypothesis in a
useful direction.

### Step 1: which four floats form the quaternion

Session 12 located one component at `BMA` + 30 inside a "roughly +15 to +87"
region without pinning the block. Checking unit norm over every 4-float
window containing offset 30, on the frfrmyg pawn (`aa681bf0`,
`Match-2026-07-12_17-21-40-21844`, file R04) across all 4635 of its ticks:
offsets `+22, +26, +30, +34` are unit norm on 4635/4635 ticks; every other
alignment is unit norm on 0 to 11 ticks. The component session 12 used is
the third (`z`) of a unit quaternion at `BMA` + 22.

### Step 2: the yaw correlation, and why it was misleading

Binning that component by the player's held `yaw` on frfrmyg gave a strong
dependence (mean -0.80 while facing -120 to -60 degrees, near 0 while facing
150 to 180), which at first looks like session 13's entanglement. Decomposing
the full quaternion into a rotation matrix showed otherwise. The bone's
forward axis (local z in the quaternion's frame) has the **same** heading on
both controlled recordings even though their decoded yaws differ by 125
degrees: Oregon (`acaf02f0`, yaw -36) reads heading -5.0 centered and +26.1
during every lean-left hold; Border session 2 (`7ad302f0`, yaw +88.5) reads
-4.9 centered and +26.1 during every hold. A world-frame quaternion cannot do
that. The quaternion is expressed in the pawn's own frame, so it is not
entangled with camera yaw at all. The yaw correlation on frfrmyg was the
frozen 98-second stretch (a pitched-up pose at heading +19.9, pitch +28.3)
dominating one yaw bin.

### Step 3: lean-left is a discrete pose attractor

Averaging the raw quaternion (sign-canonicalized) over the hold windows of
both recordings:

| state | Oregon | Border s2 |
|---|---|---|
| held lean-left | (+0.206, +0.675, +0.474, +0.526), sd <= 0.018 | (+0.202, +0.676, +0.477, +0.524), sd <= 0.013 |
| standing center | (+0.368, +0.601, +0.317, +0.635), sd 0.002 | (+0.367, +0.601, +0.318, +0.633), sd <= 0.035 |

Two testers, two maps, two operators, two facing directions, and the two
poses agree to the third decimal. The `z` component of the center pose is
the `0.317` baseline every earlier session saw. Lean-left is a fixed pose
about 31 degrees from standing center, and the correct detector is the
angular distance `2*acos(|q . q_lean|)` from that pose, not a threshold on
one component.

Corpus-wide (786 pawn-rounds, 2.48 million BMA ticks), the histogram of that
angle in 1-degree bins has 113k ticks under 2 degrees, then a trough (9k to
12k per bin from 2 to 8 degrees), a second attractor at 20 degrees (120k),
the standing-center attractor at 30 degrees (418k), and a broad moving-pose
mass above 40. The 20-degree attractor is the crouch idle pose (heading +5,
pitch 0; it appears exactly through the Border recording's crouch stretch at
27:43). A 10-degree cutoff sits in the trough with margin on both sides.

### Step 4: ground truth and the corpus check, re-run with the pose detector

Border session 2, pose detector plus the unchanged 900 ms hold filter: three
runs, 28:33 to 28:28, 28:19 to 28:17, 28:13 to 28:06. The hand log has lean
LEFT at 28:33 (center 28:27), 28:19 (lean right 28:16), 28:12 (un-ADS and
stay leaned 28:08, center 28:06). Exact, including the hold through the
un-ADS. Oregon: six runs, identical in count and span to the six the
one-component detector produced, which session 13 matched to the hand log.

Corpus sweep (`tools/research/scratch_lean_pose_check.py`, hold-filtered
both ways): every frozen-pose false positive is gone. frfrmyg 62.8% to 0.0%;
of the old top 15, ten now read 0.0% to 2.4%. 397/786 pawn-rounds read zero
(172 before). Corpus-wide, 3.7% of ticks are inside a lean-left hold, and only
7.7% of those ticks have a position sample within 100 ms: held leans are
stationary, as they should be.

What remains is a set of pawn-rounds at 20% to 41%, and inspection says they
are real. `1a811ef0` (`Match-2026-07-12_17-21-40-21844` R02, 35.5%) is seven
separate holds of 3.3, 12.2, 4.6, 7.5, 9.6, 6.4 and 0.9 seconds, each parked
1.7 degrees from the lean pose at heading +26.1, pitch +0.2, with 0 to 3
position samples per hold. `49f202f0` (41%) is two holds of 7.3 and 8.0
seconds in a 34-second life. That is an anchoring defender holding a
lean-left angle, not a decode artifact. The plan's "over 15% means a false
positive" rule was an assumption about how much players lean, and it was
wrong; the ground-truth recordings and the pose structure are the evidence,
not the fraction.

### Known recall limit, unchanged from before

Crouched lean-left is not the standing pose. The Border log's "crouched:
right then left, a couple times" at 27:38 produces short, noisy excursions
(heading +30 to +56, 0.5 to 1.5 s) that neither the old detector nor the
pose detector marks. It was already unmarked at session 12; it is now
documented. A controlled recording with sustained crouched and prone leans
would pin those poses the same way this session pinned the standing one.
Lean-right is still absent from this bone (no mirror attractor at heading
-36 anywhere in either controlled recording or the corpus histogram).

### Outcome

`extract_lean` now reads the unit quaternion at `BMA` + 22, rejects
non-unit reads, and marks a tick when the pose is within `LEAN_POSE_MAX_DEG`
(10) of `LEAN_LEFT_POSE`; the 900 ms hold filter is unchanged. Session 13's
blocking finding is resolved by a different decode, not by a wider threshold.
Instruments: `scratch_lean_yaw_corr.py` (block alignment plus the yaw bins),
`scratch_lean_tilt.py` (rotation-matrix decomposition), `scratch_lean_relyaw.py`
(heading and pitch per tick against held yaw, the step that exposed the
local frame), `scratch_lean_pose_check.py` (the corpus sweep quoted above).

## Session 15 (2026-08-28): lean-right found, and it is the same field as lean-left: a signed per-tick lean direction

Session 14 ended with lean-left decoded from a bone pose and lean-right
absent from that bone. This session started the lean-right hunt with the
full-quaternion method and ended somewhere better: a single float that
carries both sides, with no ramp and no hold filter.

### Step 1: no bone in the pawn record moves for lean-right

Enumerating every unit-quaternion block in the standing pawn record
(`607385fe3006`, 1081 bytes) on Border session 2's pawn: two vary, the
session 14 bone at record offset 31 (`BMA` + 22) and its partner at 72
(`BMA` + 63, heading -26 centered, +4 leaned left). During the hand log's
two lean-right windows both sit exactly at their center pose. Every other
unit block in the record is static. The other record shapes (`b001`,
`b802`, ...) have no ticks inside the lean windows at all, since the tester
was stationary. An all-handle event-clustering search around the eight
logged transitions found nothing above the baseline rate either.

### Step 2: a byte-level differential with a positive control

A robust per-offset separation score (10th and 90th percentiles, center
windows against lean windows) on the two handles that emit per-tick
records while standing: lean-left lights up the two quaternion blocks as
expected, and one more thing, a float at record offset 548 reading 0.0
centered and -90.0 leaned left. Read across the whole recording it takes
exactly three values, and its runs are the hand log verbatim:

| run | value | log |
|---|---|---|
| 28:34.1 to 28:28.3 | -90 | lean LEFT 28:33, center 28:27 |
| 28:25.7 to 28:21.7 | +90 | lean RIGHT 28:25, center 28:21 |
| 28:20.0 to 28:17.2 | -90 | lean LEFT 28:19 |
| 28:17.1 to 28:13.3 | +90 | lean RIGHT 28:16 |
| 28:13.3 to 28:06.9 | -90 | lean LEFT 28:12, un-ADS 28:08, center 28:06 |

Oregon (`acaf02f0`) reads 21 runs alternating -90 and +90, including the
486 ms tap at 29:13.6 that the 900 ms hold filter had to discard, and
one-tick transients where the tester switched directly from one side to
the other. Transitions land on the logged second with no ramp: this is the
applied lean direction, not an animation result.

### Step 3: anchoring it

The float's record offset varies by shape (548 in `3006`/`3806`, 565 in
`b002`/`b802`) and some same-prefix records use a different layout, so a
fixed offset reads garbage exactly the way the BMA lesson predicted. The
12 bytes `b7f1e0ca 00000000 24eac4db` sit 12 bytes after the float in every
pawn checked (the word after them varies per match: `00000000`,
`009e3517`, `00e6c55d`, which is why a longer signature matched only
Border). Anchored on those 12 bytes, a corpus sample of 1.7 million pawn
ticks reads only 0.0, +90.0 and -90.0, with zero garbage values, zero
records carrying the anchor twice, and 98 to 100% coverage on every body
record shape (`3006`, `3806`, `b001`, `b801`, `b802`, `b803`, `3004` to
`3008`, `9801`, `b003`). The `3001`/`3801`/`1004` shapes on the same handles
(0 to 19%) are not body records.

Convention: -90 is lean-left, +90 is lean-right, both hand logs agree.

### Step 4: what it looks like in ranked play, and the sprint check

Corpus sample (333 pawn-rounds): 42% of ticks are non-zero, which at first
looks impossible. Run structure says otherwise: median run 0.9 s, p90 6.6 s,
about 9 runs per minute per player, with occasional long anchored holds
(one player from 1:51 to 0:41). That is peek spam plus angle holding. The
decisive check is pawn speed from the trace at every tick: non-zero ticks
sit at a median 1.36 m/s with 3.7% above 4 m/s; zero ticks at a median 3.52
m/s with 41.7% above 4 m/s. Leaning while walking or ADS-walking is allowed
in Siege and sprinting cancels it, which is exactly this split. The `b803`
shape carries lean on 48% of its ticks, so it is not a sprint-only record;
session 10 named it for its yaw source, not for a movement state.

Cross-check against the session 14 pose detector on standing ticks: when
the pose says lean-left the field reads -90 on 95.4% of ticks; the pose in
turn sees only 66% of -90 ticks (it misses ramps, crouched leans, and every
lean while moving). The field supersedes the pose as the product decode.
The bone pose remains a validated fact about the skeleton, and a second,
independent confirmation of the -90 side.

### Two more things the differential turned up

- A second ±90 field, two copies 272 bytes apart (`433`/`705` in `b001`,
  `356`/`628` in `3005`, `416`/`688` in `3006` on a few ticks), lights up
  while the tester strafes and while walking. Not decoded, not lean; a
  lead for the deferred movement-state work (strafe direction).
- The Border log's "27:38 crouched: right then left" produces no lean field
  activity, so it was crouched strafing, not crouched leaning. Crouched
  lean is still unverified by ground truth, but this field is an input
  state, not a pose, so there is no reason it would differ.

### Outcome and open decision

Lean-right is decoded, and lean-left is decoded a second way that is
strictly better (instant, both sides, moving or standing). The shipped
`leanLeft` boolean from the session 14 branch should be replaced before it
ever reaches a consumer, and its shape is a design decision: a dense
per-tick signed value, a per-tick tri-state, or run-length lean intervals.
Decided the same day: shipped as `positions.players[].lean`, dense
`[t, side]` with side -1/0/1, PARSER_VERSION 0.4.2; `leanLeft` and the pose
detector never reached a release (CHANGELOG 0.4.2, spec superseding
section). Instruments: `scratch_lean_right_quats.py` (unit-block enumeration),
`scratch_lean_right_sweep.py` (all-handle differential; its first version
missed the field through a scan bug and was superseded by the ad hoc
percentile ranking quoted above).

## Session 16 (2026-08-31): per-tick look pitch found, 16 bytes after the lean anchor; session 11 closed with a positive

Session 11 (2026-07-22) hunted per-tick pitch, falsified four hypotheses and
recorded the accepted "failure" outcome. It also left an explicit caveat: the
composite's sub-records 3-6 were parked, not falsified, and its open question
2 ("whether pitch is simply not recorded in this replay format at all") was
labeled "not proven". Two later results made a re-run worth doing:

1. Phase 5 shipped `shotRays[].pitchDeg`, derived at `rays.py:273` as
   `asin(dz)` of a stored unit direction vector. The format demonstrably
   stores full 3D look direction, so open question 2 is falsified: pitch is
   in the file, at least at trigger pull.
2. Session 15 decoded `lean` from the per-tick body record, and could only do
   it by abandoning offset-based scanning. Session 11's blind scan was a
   fixed 4-byte-aligned offset sweep of ONE record shape, which is precisely
   the method that hid lean for three sessions.

The request came from the Siege Coach side (their issue #356, a first-person
fight panel that hardcodes the horizon because no per-tick pitch existed).

### The field

A float32 in DEGREES, positive looking up, at `LEAN_ANCHOR + 16`, the same
12-byte anchor `b7f1e0ca 00000000 24eac4db` session 15 already uses for lean.
Layout around the anchor: lean at -12, the anchor, a per-match-varying word
at +12, pitch at +16. Hard-clamped by the engine to exactly +-75.00.

Located by anchor, never by offset, for the same reason lean is: the raw
offset moves with record shape (576 in the 1081-byte shape, 593 in the
1132-byte, 653 in 1158, 669 in 1208).

### Why session 11 missed it

Two independent reasons, both structural rather than bad luck. Its blind scan
covered only the 1081-byte `3006` idle-tick shape, and at any single offset
that scan mixes shapes and washes the signal out. And the `3006` idle shape
is the one frequent family that carries neither this scalar's neighbors nor
the orientation tail described below, so it was the worst possible choice of
record to scan.

### Ground truth

Session 11's own controlled recording, re-used unchanged:
`Match-2026-07-22_20-16-17-33372-R01.rec`, Border, Zofia solo, scripted
level/clamp-up/clamp-down windows across stationary, walking, sprinting and
ADS. Archived to `Saved GT Matches` this session; it was 22 folders from
rotating out of `MatchReplay`.

On that recording: present in 1923 of 1925 pawn ticks, range exactly
-75.0000 to +75.0001, 532 exact clamp reads, zero samples beyond the clamp,
level windows reading ~0.

The raw hold-window means look unimpressive (+64.4 at HOLD top, -46.9 at HOLD
bottom) because the hand-written window labels lag the action by 0.5 to 1.5 s
and bleed ramp into each hold. That is an explanation, and this project
distrusts explanations that rescue a result, so it was not relied on. The
window-independent test below is what settles it.

### Cross-validation against the ray channel (the decisive test)

Per-tick pitch was compared against `shotRays[].pitchDeg` at fire time. The
ray channel is decoded from a different record family by a different method,
so this test shares no assumption with the GT windows.

    match        rays   median |dpitch|   <=5 deg   p90    ray coverage
    Chalet R01    431       0.64 deg       99.3%   1.53         431/431
    Border R01    384       0.73 deg       99.0%   1.60         384/384
    third R01     382       0.72 deg       97.4%   2.07         382/382

Control, same harness, already-trusted channels: per-tick yaw against ray
`yawDeg` reads a median of 0.20 deg but covers only 332 of 431 rays on
Chalet, and degrades badly on the third round (p90 69 deg). Pitch is both
denser and better behaved than yaw.

### A second, redundant carrier

The unit quaternion at `payload_end - 17` also carries pitch, as
`asin(2*(qy*qz + qw*qx))`, with roll identically zero. `positions.py:279-284`
has been reading that exact quaternion for two months for sprint yaw and
extracting only `(qz, qw)`.

It agrees with the scalar to a median of 0.00 deg (p90 0.20 to 0.56), which
is the strongest evidence in this session: two carriers found by two
independent scans, agreeing to zero. It is not shipped, because it is sparser
(13,063 samples against 35,022 on Chalet; 370 rays covered against 431). It
rides any record whose FC-UPDATE tag has the 0x08 bit set, which reframes
session 10's "sprint yaw tag b803" as "position record with orientation
tail": the tail also rides b801, b802 and 3806.

### Ruled out, so nobody re-runs it

Look direction is NOT stored as a unit 3-vector anywhere in the per-tick
channel: every byte offset, aligned and unaligned, across all 34 record
shapes, at full tick coverage of the scripted minute. 35,476 unit-vector hits
at 641 distinct sites, 84 site/axis combinations with full hold coverage,
zero passing. The decisive kill: during both stationary clamp holds, no unit
vector anywhere in any pawn record had a component in [0.94, 0.995], and a
pitch-carrying unit vector must read ~+-0.966 there. The one near-miss
(len-1132 offset 10/14, reading ~0.965 during ADS) is POSITIVE in both the
up and down ADS holds, so it is a horizontal facing component, not pitch.

### Record shape census (first time written down)

Single pawn, 1925 records, 34 distinct payload lengths, every record starting
`607385fe` (FC-UPDATE) plus a 2-byte tag. Frequent shapes: `3006` idle tick
(1081, n=497), `b803` position+tail (1208, n=384), `b802` orientation (1132,
n=343), `b001` position (1158, n=200), `3806` idle+tail (1115, n=110), plus
b801 and the 3005/3805/3007/3008/3003 stance variants. The lean anchor is
present in 100% of pawn records of every frequent shape, which is why the
scalar carrier has near-total coverage while the tail quaternion does not.

### Sub-records 3-6: bounded, still open

Session 11's parked lead exists and was scanned: `[0b][hash][entity handle]
[payload][1.0 pad]` entries after BMB, reusing the BMA/BMB hashes plus
`e387a36f`, `2b1cd883`, `4df97587`, `6cf375b6`, `07605832`, referencing a
handle adjacent to the pawn in handle space, 810 occurrences per hash per
round. It contains nothing quaternion-shaped that correlates with pitch.
Pitch does not live there. What those entity references mean is still
undecoded, so the lead is narrowed, not closed.

### Control

The session 11 BMA/BMB result reproduces exactly: both bones read flat across
all five holds (within-hold sd 0.0000 to 0.0014) at genuinely different look
angles. The harness that found pitch also reproduces the old negative, which
is what makes the new positive trustworthy.

### Shipped

`positions.players[].pitch`, a dense `[[t, deg], ...]` list, one entry per
body movement record, positive up. Hold the last value across a gap, never
interpolate. Values outside the clamp are skipped, not clamped: clamping
would invent an angle the file never recorded. `PARSER_VERSION` 0.4.3, Tier 1
check `pitch.*` gated at zero violations.
