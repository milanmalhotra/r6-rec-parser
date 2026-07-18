# Phase 3 — Positions: Research Kickoff

**Date:** 2026-07-18
**Status:** Approved (research protocol), not yet executed

## What this doc is

This is a **research protocol**, not a decoder spec. Phase 3 (player positions) is
genuine research — no known literature or prior art has correctly decoded Siege
replay positions, r6data included (its positions are 4–12 m off, per the original
design doc and Siege Coach issue #55). Unlike phases 0–2, the byte layout of a
world-space position field hasn't been located by anyone, so there is nothing to
write an implementation plan against yet.

This doc defines: what to record, how to derive numeric ground truth from it, and
the order of operations for hunting the world-position field inside FC-UPDATE
movement packets (signature `60 73 85 FE`, already confirmed present — see
`docs/research/phase-2-findings.md` session 7). It ends when either a position
field is found and validated, or the research stalls and gets written up as a
partial/failed result — both are accepted outcomes per the original design doc's
risk section ("Phase 3 may fail or land partially").

**What happens next, depending on outcome:**
- **Field found and validated** → triggers a fresh brainstorm → spec → plan →
  subagent-TDD cycle to productionize into `recparser/positions.py`, exactly like
  every phase-2 decoder (hits, shots, weapon names) followed its own research
  session(s).
- **Research stalls** → documented in `docs/research/phase-3-findings.md` (new
  file, mirroring the phase-2 findings doc), roadmap phase 3 stays "future",
  nothing else blocked.

The actual controlled recording and byte-hunt is a **separate follow-up research
session** — this doc is the plan for that session, not the session itself.

## Prior art already in hand

- **FC-UPDATE movement packets** (signature `60 73 85 FE`) are already confirmed
  present in the stream (found incidentally during phase-2 loadout-block
  research, `docs/research/phase-2-findings.md` session 7).
- **Bone-quaternion records exist inside FC-UPDATE**: head (`BMA`, magic
  `02 00 70 88 98 58`) and chest (`BMB`, magic `00 2C 36 14 9B`), each a 36-byte
  `[xyz offset][1.0][quaternion xyzw][1.0]` payload. These are *local* offsets
  (used for aim reconstruction via `head_world = body_quat × head_local_quat`)
  — no world-space root/pelvis position has been located yet. This is the
  concrete lead this research pulls on.
- **Literature caveat:** `wnc-replay/replay-tool`'s `analysis/bone.go` is the
  source for the BMA/BMB finding above. This project's track record shows
  literature can be right about record *existence* but wrong about field
  *semantics* (the health-hash dead end, the `0x41B24805`/`0x8F0292B5` mislabels
  in phase 2) — treat any literature claim about a root-position field as a
  hypothesis to correlate against real data, never as ground truth on its own.

## Ground-truth pipeline

1. **Import the existing Border blueprint calibration into this repo.** A prior
   Siege Coach session (2026-07-12) fitted a pixel↔world-meters transform for
   Border's 1F by aligning r6data's own reinforcement/death coordinates against
   wall pixels on the map blueprint — the same method used to originally measure
   r6data's 4–12 m position error (Siege Coach issue #55). The fitted
   transform, reference points (`points.js`), and blueprint image(s) currently
   live only in that other session's **temp scratchpad directory**
   (`...\Temp\claude\...Siege-Coach...\scratchpad\`), which is not durable
   storage. Before recording anything new, pull the useful parts into this
   repo under `tools/research/ground-truth/border/` (committed) so the
   calibration survives independent of any other session.
2. **What the transform gives us.** A way to convert "stood at blueprint pixel
   (x, y)" into an expected world (x, y) to compare a decoded candidate field
   against. The transform is anchored on wall *geometry* (blueprint pixels),
   which is ground truth independent of r6data's position accuracy — so the
   fact that it was originally fit using r6data's (wrong) coordinates as anchor
   points doesn't undermine the transform itself, only its original purpose.
3. **Known gaps, not solved here:** the transform is 1F-only (a multi-floor
   recording would need a per-floor calibration, or an assumption that floors
   share x/y with a z offset — deferred until it comes up); it hasn't been
   re-validated since the original Siege Coach session.

## Controlled recording protocol

A single scripted custom game on Border (matches the existing calibration), one
player, recorded with a written, timestamped script — same "facts written down
before parsing" discipline as the rest of phase 3.

| Time | Action | Why it isolates something |
|---|---|---|
| T+0:00–0:30 | Stand still at a blueprint-identifiable point (e.g. a reinforceable wall corner) | Static reference — a real position field should be ~constant; noise floor check |
| T+0:30–1:00 | Walk in a straight line to a second blueprint-identifiable point, at a steady pace, timed | Distance ÷ time = expected speed; a real field should move linearly and match known Siege walk speed |
| T+1:00–1:15 | Turn in place, no movement | Isolates rotation/aim fields (should change) from position fields (should stay flat) |
| T+1:15–1:30 | Crouch, then prone, standing still | Tests whether z (height) is a separate/independent field |
| T+1:30–2:00 | Walk a second, differently-oriented straight line to a third point | Rules out a candidate that only correlates on one axis/direction |

Each leg's start/end blueprint pixel is converted to an expected world (x, y) via
the imported calibration transform before parsing begins (facts recorded before
the file is opened, per the project's ground-truth discipline). The recording
itself is also kept so the user can re-watch specific moments against the
decoded trace as a final sanity check (same pattern as the hits milestone's
footage validation).

## Research methodology (order of operations)

Same pattern that worked for hits/shots/weapon-names: cheap check first, then
correlate-and-falsify against real data, never guess-and-ship.

1. **Literature re-check, narrowly scoped.** Check whether `wnc-replay/replay-tool`
   (or another source) documents a root/pelvis/world-position record co-located
   with the already-confirmed BMA/BMB records in FC-UPDATE. Hypothesis only, not
   a source of truth.
2. **Anchor-and-correlate against the controlled recording.** Use the
   already-confirmed FC-UPDATE/BMA/BMB parsing as a landing point; scan nearby
   fields (offset-anchored, not fixed-stride — per this project's established
   lesson from the loadout-block and weapon-name dead ends) for an f32-triple
   or similar that is ~constant during the stand-still windows and changes
   linearly during the walk windows.
3. **Cross-check candidate against the blueprint transform.** Convert the
   candidate's stand-still value and walk-segment endpoints through the
   calibration transform and compare to the known blueprint-derived world
   coordinates — target ~1 m.
4. **Footage re-watch as final sanity check.** The user re-watches the
   recording alongside the decoded trace to confirm it visually tracks (e.g.
   "yes, I was walking toward the kitchen at that timestamp").
5. **If steps 1–4 stall:** document what was tried/falsified in
   `docs/research/phase-3-findings.md` (matching every other research write-up
   in this project) and treat as a partial/failed result per the original
   design doc's accepted risk — not a blocker for anything already shipped.

## Success criteria / done-gate

- **Success:** a candidate world-position field identified, confirmed ~constant
  during stand-still, linear during walking at a plausible Siege walk speed,
  within ~1 m of the blueprint-calibrated expected coordinates for at least 2
  independent walk legs, and passes the footage re-watch sanity check. Triggers
  a fresh brainstorm → spec → plan → subagent-TDD cycle producing a real
  `docs/specs/...-phase-3-positions-decoder-design.md` to productionize into
  `recparser/positions.py`.
- **Partial success:** kill/death-only positions decode cleanly but continuous
  movement doesn't (e.g. too noisy/interpolated) — still triggers
  productionization, scoped down, per the original design doc's accepted "may
  land partially" risk.
- **Failure:** no candidate field survives correlation — documented in
  `docs/research/phase-3-findings.md` with what was tried and ruled out;
  roadmap phase 3 stays "future"; nothing else blocked.
- **This doc itself is done** once: the recording protocol is written (above),
  the blueprint calibration is imported/committed, and the actual controlled
  recording + byte-hunt is scheduled as the next research session — not part
  of this doc's own scope.
