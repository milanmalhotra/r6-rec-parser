# Phase 3 — Pitch: Research Kickoff

**Date:** 2026-07-22
**Status:** Approved (research protocol), recording already captured

## What this doc is

This is a **research protocol**, not a decoder spec, following the same pattern as
the positions research kickoff (`docs/specs/2026-07-18-phase-3-positions-research-kickoff.md`).
Phase 3's shipped orientation decode (`b802`/`b803`, see
[[issue-17-sprint-yaw-shipped]] and `docs/research/phase-3-findings.md`) is
**yaw-only by construction** — every observed quaternion is `(0, 0, sin θ/2, cos θ/2)`,
which cannot represent pitch (looking up/down). This doc defines the ground
truth and correlation method for finding pitch, and ends when either a pitch
signal is found and validated, or the research stalls and gets written up as a
partial/failed result — same accepted-outcomes framing as the positions kickoff.

**What happens next, depending on outcome:**
- **Signal found and validated** → triggers a fresh brainstorm → spec → plan →
  subagent-TDD cycle to productionize into `recparser/positions.py`, exactly
  like the `b803` sprint-yaw finding did (issue #17).
- **Research stalls** → documented in `docs/research/phase-3-findings.md` as a
  new session, pitch stays an open lead, nothing else blocked.

The actual byte-hunt against the already-captured recording is a **separate
follow-up research session** — this doc is the plan for that session, not the
session itself.

## Prior art already in hand

- **`b802`/`b803` (shipped, yaw-only).** Payload `<qx><qy><qz><qw>` f32,
  always `(0, 0, sin θ/2, cos θ/2)` — pure yaw, zero pitch component by
  construction. `b802` fires while turning outside sprint; `b803`'s tail
  quaternion (`payload[len-17:len-1]`) covers the sprint gap. See
  [[issue-17-sprint-yaw-shipped]].
- **`BMA` (head bone, magic `02 00 70 88 98 58`) / `BMB` (chest bone, magic
  `00 2C 36 14 9B`) records.** Structurally decoded since the original
  positions research: 36-byte `[xyz local offset][1.0][quaternion xyzw][1.0]`
  payload, ticking at ~35 ms cadence throughout the movement section
  (`docs/research/phase-3-findings.md` sessions 1–3). These are *local*
  offsets, not yet composed into a world-space look direction.
- **Literature caveat (unchanged from the positions kickoff):**
  `wnc-replay/replay-tool`'s `analysis/bone.go` claims aim pitch is recovered
  via quaternion composition (`head_world = body_quat × head_local_quat`).
  This project's track record shows literature can be right about record
  *existence* but wrong about field *semantics* (health-hash dead end,
  `0x41B24805`/`0x8F0292B5` mislabels in phase 2) — treated as a hypothesis to
  correlate against real data, not as ground truth on its own.

## Ground-truth recording (already captured)

Match `e41cee04-41c6-4de6-8e86-145857922fa2`, Border, Zofia, single round,
file: `Match-2026-07-22_20-16-17-33372-R01.rec` under the live
`MatchReplay` folder (see CLAUDE.md for the path). Round-clock timestamps
(counting down from 30:00), facts written down before parsing:

| Window | State | Look | Time range (round clock) |
|---|---|---|---|
| A | stationary | level (baseline 1) | 29:58–29:56 |
| B | stationary | up-clamp | 29:56–29:54 |
| C | stationary | down-clamp | 29:52–29:51 |
| D | stationary | level (baseline 2) | 29:48 |
| E | walking | up/down cycles | 29:47–29:39 |
| F | sprinting | up/down cycles | 29:37–29:21 |
| G | ADS, stationary | up-clamp | 29:20–29:17 |
| H | ADS, stationary | down-clamp | 29:15–29:11 |
| I | ADS, stationary | level (baseline 3) | 29:07 |
| J | ADS, walking | up/down cycles | 29:04–28:57 |

"Up-clamp" / "down-clamp" mean looking as far up/down as the camera allows,
not a measured angle — ground truth is deliberately coarse (plateau
identity and ordering, not a target degree value), per the ground-truth
method chosen for this session.

**ADS clamp is treated as a separate reference pair from hip-fire's**, not
assumed numerically identical — ADS commonly has a different pitch range in
shooters, and this project doesn't guess field semantics from genre
convention.

## Research methodology (order of operations)

Same correlate-and-falsify discipline as every other decoder in this
project — cheap literature check first (done, above), then real-data
correlation, never guess-and-ship.

1. **Decode `BMA` (head bone) local quaternion per tick** using the
   already-known 36-byte layout.
2. **Compose with the body yaw quaternion at the same tick** (`b802` outside
   sprint, `b803`'s tail quaternion during sprint) to recover a full
   look-direction quaternion, extract the pitch component.
3. **Correlate the extracted pitch trace against windows A–J:** expect flat
   during A/D/I, a plateau during B/G (up), a plateau during C/H (down),
   correctly ordered up > level > down, oscillating during E/F/J.
4. **If steps 1–3 don't cleanly reproduce the plateaus,** fall back to a
   blind byte-correlation scan — the same method that originally found
   `b802`/`b803` — searching the tick record for any field that is flat
   during A/D/I and takes on two distinct, correctly-ordered values during
   the clamp windows.
5. **Cross-check `BMB` (chest bone)** the same way as a secondary lens, in
   case the head bone is noisy or ADS aim tracking diverges from hip-fire.
6. **If everything above stalls:** document what was tried/falsified in
   `docs/research/phase-3-findings.md` (new session) — accepted partial/
   failed outcome, roadmap phase 3 stays as-is, nothing else blocked.

## Success criteria / done-gate

- **Success:** a candidate pitch signal (from `BMA` composition, or the
  `BMB`/blind-scan fallback) produces a stable, distinct plateau during each
  clamp window (B/C/G/H), correctly ordered up > level > down, flat during
  the level baselines (A/D/I), and continues oscillating correctly through
  walking (E/J). Sprint (F) is checked separately and is not required to
  match, since yaw already has a documented, accepted gap there — a
  sprint-only gap in pitch would be a **partial success**, not a failure.
  Full success triggers a fresh brainstorm → spec → plan → subagent-TDD
  cycle to productionize into `recparser/positions.py`.
- **Partial success:** pitch decodes cleanly for stationary/walking/ADS but
  goes silent or garbage during sprint (F) — still triggers
  productionization, scoped down, with the gap documented (same pattern as
  `b802`'s sprint gap before `b803` was found).
- **Failure:** no candidate survives correlation in either bone or the
  blind scan — documented in `docs/research/phase-3-findings.md` as a new
  session, pitch stays an open lead, nothing else blocked.
- **This doc itself is done** now that the recording is captured and the
  ground-truth windows above are written down. The actual byte-hunt against
  the recording is the next research session, not part of this doc's scope.
