# Phase 2 design — hits, shots, weapons (2026-07-14)

Approved scope from the data-point backlog (design spec, "Claimed — phase 2"):
crack the combat records that r6-dissect never decoded, scored against r6data's
stored responses. First true reverse-engineering phase; run learning-first —
research interactively in-session, engineering via subagent-driven TDD.

## Goal & scope

Extract from the `.rec` event stream, per round:

- **Hits** — shooter, victim, shot time + hit time, damage, HP-after, isKill,
  isDBNO, headshot.
- **Shots** — every trigger pull including misses: shooter, time, sequence
  number, aim yaw/pitch (and raw x/y/z if present — decoded but unvalidated
  until phase 3).
- **Weapons** — per-player loadout per round: primary/secondary weapon names,
  gadgets, and (if cheaply reachable) ammo/magazine numbers and mid-round
  equipment switches.

Out of scope: everything else in the backlog (revives, trades, health
timelines, reinforcements, drones, location strings, …). Position *validation*
is phase 3; if positions fall out of shot records for free we emit them
flagged as unvalidated.

## Success criterion — split by data reliability (revised 2026-07-15)

r6data is fallible ground truth (its positions are provably 4–12 m off), so
the phase-1 bar of "100% parity, quirks included" does not transfer. The
original version of this section used one blanket "explained parity" bar
(≥95% net agreement vs r6data, zero unexplained) across hits + weapons +
shots. Revised after building the hit-sequence decoder confirmed r6data's
`hits[]` is not just imprecise but structurally unreliable for exactly the
fields phase 2 needs — it's missing most real kills in the one
footage-verified round checked, and its damage/hpAfter/isDBNO fields are a
fabricated constant template, not observed telemetry (see project memory
`r6data-hits-incomplete`). Scoring against it would either wrongly fail
correct output or require triaging away almost every mismatch as
`r6data-bug`, which defeats the point of a scored gate. The done-gate is now
split by data type instead of one rule for all three:

- **Weapons/loadouts**: keep the original r6data-scored gate — **net
  agreement ≥ 95%** (after excluding mismatches triaged as r6data's bug) and
  **zero unexplained mismatches**, per the "Eval extension" mechanics below.
  Nothing found so far suggests r6data's `weapons[]`/`loadouts[]` fields are
  unreliable the way its hits data is.
- **Hits**: r6data is no longer the scoring source — it structurally cannot
  validate what this decoder emits (no hitNumber/per-bullet concept on
  r6data's side, and the fields it does carry there are fabricated). Done
  bar instead: decoder output verified against real footage for a
  representative sample of kills. The hit-sequence decoder (shipped
  2026-07-15) was verified against 4 footage-confirmed kills spanning two
  rounds of one match; damage/hpAfter/isDBNO/DBNO-state were explicitly
  descoped by the user as unneeded, so there is no gap to fill there.
- **Shots**: not yet decided. r6data's shot aim data already has an
  unconfirmed reliability flag (some ground-truth shots show yaw/pitch stuck
  at 0.0) — similar in kind to what was found for hits, though not yet
  investigated to the same depth. Assess once shot decoding starts; lean
  toward the same footage-verification bar as hits unless r6data's shots
  prove trustworthy on inspection.

Phase 2 is done when weapons/loadouts hit their r6data-scored bar, hits'
footage-verification bar is judged sufficient, and shots' bar (once decided)
is met — recorded in `CHANGELOG.md` and the roadmap.

## Ground truth

**The eval set: 14 matches / 69 rounds.** The Siege Coach Postgres DB
(`replay_matches.raw_response`) holds 14 matches with full r6data responses,
all from 2026-07-11/12, each with its `.rec` folder still on disk. Backed up
out of the rotating MatchReplay directory to `C:\Users\mnm04\Desktop\Saved GT
Matches` (453 MB, done 2026-07-14) — rotation had already destroyed the
07-03 fixture match's `.rec` files, and the upload quota means lost pairs
cannot be re-minted. `Saved GT Matches` joins `eval/roots.local.json`
(gitignored) as an eval root.

**Extraction script** `eval/extract_r6data_reference.py` (dev-only, stdlib +
psycopg2 borrowed via the Siege Coach venv — it never ships): reads the 14
rows read-only (`DATABASE_URL` from the Siege Coach `.env`), splits each
response into per-round reference JSONs under
`eval/reference-r6data/<match-uuid>/round-NN.json`, keeping only what phase 2
scores against plus alignment data:

- `analysis.hits`, `analysis.shots`, `analysis.shotDamages`
- `analysis.weapons`, `analysis.loadouts`, `analysis.equipmentSwitches`
- `analysis.players` (index→identity mapping; r6data references players by
  `playerIndex`)
- round header fields needed for alignment (map, round number, outcome)

Dropped at extraction: positions/locationUpdates/cameraFrames and the other
arrays we don't score — keeps committed files small and avoids enshrining
known-wrong data.

**Committed**, same policy as the phase-1 `eval/reference/` JSONs (same
usernames already committed there). The script stays in the repo so the
pipeline is reproducible.

**Match↔folder alignment.** Verified 2026-07-14: the `.rec` header's own
`matchID` is the same UUID r6data keys its responses by (a phase-1 reference
round carries the identical UUID as its DB row), so alignment is a direct
matchID equality — parse each folder's header, match UUIDs. Round count per
match is cross-checked at extraction time as a sanity guard.
Result lands in a committed manifest `eval/reference-r6data/manifest.json`:
UUID → folder name, plus a `known_bad_fields` list (seeded with the position
fields: `shotX/Y/Z`, shot `x/y/z`) that the eval must refuse to score.

## Approach — anchor-and-correlate

Ordering: **C briefly, then A as the core, B in reserve.**

- **C. Literature check (~1 hour, first):** scan r6-dissect issues/forks and
  sibling projects for prior hit/shot decoding attempts. Anything found feeds
  A as hypotheses; findings (including "nothing found") go in the research log.
- **A. Anchor-and-correlate (core):** we know *what happened* in 69 rounds
  from ground truth; we don't know *where it's written*. Two levers:
  1. *Count correlation* — per-round firing counts of each unknown census
     signature vs per-round ground-truth quantities (shots, hits, kills,
     equipment switches). Across 69 rounds a match like 362/208/415… cannot
     be coincidence.
  2. *Field matching* — dump candidate records' bytes and locate known values
     (damage 38, ~134.2 s, player indices) at fixed offsets across many
     instances; the layout falls out. Same method that verified the phase-1
     headshot flag.
- **B. Controlled recordings (fallback only):** custom matches with
  facts decided in advance (fire exactly N shots, known weapon). Strongest
  possible ground truth, but slow; reserve for fields A cannot disambiguate
  (e.g. a weapon nobody used in the eval set). This is also the planned
  phase-3 method, so any use here is practice.

**Recommended attack order: weapons → hits → shots.**
Loadout weapon names are strings ("Mk 14 EBR") — string hunting is the
easiest RE and calibrates the tooling; hits are the highest-value target with
the richest anchors (kill feed already decoded, `shotDamages` gives
per-event damage/times); shots last (highest volume, weakest anchors — but by
then hit records will have taught us the stream's conventions for time,
player refs, and aim floats). The plan may reorder if research findings
suggest it.

## Research tooling

Dev-side instruments under `tools/research/` — reuse the `recparser`
container/census machinery as a library, never imported by shipped code:

- **`dump_records.py`** — given a `.rec` and a signature (or "all unknown"),
  walk the decompressed stream and dump each matching record: byte offset,
  signature, hex + interpreted view (each 4-byte window as
  float32/uint32/int32 LE) so a human can spot `134.2` or a player index at a
  glance. The primary instrument for interactive sessions.
- **`correlate_counts.py`** — the count-correlation table: per-round firing
  counts of every unknown signature across all 69 rounds, side by side with
  per-round ground-truth quantities from the reference JSONs; output ranked
  by correlation.
- **`match_fields.py`** — align a candidate signature's record instances
  against ground-truth events (by order/timestamp) and report, per byte
  offset, which interpretation (u8/u16/u32/f32 LE) matches the known values
  across all instances. Turns field hunting into a scored report.
- **Findings log** `docs/research/phase-2-findings.md` — every session's
  hypotheses, evidence, and cracked byte-level layouts (r6-dissect-style
  record tables). This is the authoritative format documentation the
  production decoders are built from.

A candidate signature discovery note: the census already tracks only the six
known patterns. Step zero of the tooling is a signature *miner* mode in
`dump_records.py` (or a small sibling) that surfaces high-frequency byte
patterns in the stream that are *not* the known six — the phase-0 census
methodology, re-run with fresh eyes on combat-adjacent regions (e.g. bytes
near kill-feed offsets). This fills the gap between "we know six signatures"
and "which of the unknown ones fire 362× in a 362-shot round".

## Decoders & output schema

**Provenance split.** `recparser/events.py` stays what its docstring says —
faithful r6-dissect ports. Research-derived decoders live in a new module,
`recparser/combat.py`, whose docstring points at
`docs/research/phase-2-findings.md` as its format authority. Same listener
shape: a `(name, signature, read_fn)` entry appended to `PATTERNS` in
`round.py`, reading via `ByteReader`, mutating state.

**State.** A `CombatState` dataclass (hits/shots/loadout lists) added as a
field on `RoundState` — keeps r6-dissect-port state and research state
visibly separate while sharing the round clock and player table for
username resolution via `dissect_id`/`ui_id`.

**Output.** `round_to_dict` gains three keys, camelCase like everything else:

```json
"hits":  [{"shooter": "name", "victim": "name", "shotTimeSecs": 39.68,
            "hitTimeSecs": 39.40, "damage": 100, "hpAfter": 0,
            "isKill": true, "isDBNO": false, "headshot": true}],
"shots": [{"shooter": "name", "timeSecs": 173.22, "seq": 55028929,
            "yaw": 146.09, "pitch": -59.79,
            "position": {"x": 13.28, "y": -0.02, "z": 4.40},
            "positionValidated": false}],
"loadouts": [{"username": "name", "operator": "Aruni",
               "primaryWeapon": "Mk 14 EBR", "secondaryWeapon": "PRB92",
               "gadgets": ["SURYA GATE", "..."]}]
```

Field names track r6data's `analysis` shapes where they exist (comparability)
but reference players by **username** resolved from in-record player ids —
not by index, since index order is a parser artifact; the eval maps r6data's
`playerIndex` through its stored `analysis.players` to names before
comparing. Aim/position floats are emitted raw with `positionValidated:
false` until phase 3 says otherwise. Exact fields may shrink/grow with what
the records actually contain; the findings log is the source of truth and
this section gets amended if research contradicts it.

**Error contract unchanged.** Strict mode raises `StreamError` with byte
offset; lenient records into `_errors`. A cracked-but-odd record (e.g. a
field outside its expected domain) is a per-record error, never a silent
guess. Records whose signature we know but whose layout we haven't cracked
yet remain census entries, not errors — exactly the phase-0/1 contract.

## Eval extension — explained parity mechanics

Phase-1 eval (`run_eval.py` vs r6-dissect refs) stays untouched and must stay
at 100% — it is the regression net while combat decoding lands. Phase 2 adds
a **second scorer**, `eval/run_eval_r6data.py` + `eval/compare_r6data.py`,
same shape as the existing pair (per-match table, results JSON under
`eval/results/`) — but per the revised Success Criterion above, this scorer
now applies to **weapons/loadouts only**, not hits (and, pending
investigation, likely not shots):

- **Hits — descoped from this scorer (2026-07-15).** `compare_hits()` still
  exists in `eval/compare_r6data.py` and `run_eval_r6data.py` still calls it
  unconditionally, but its output should not be treated as meaningful: it
  keys on `damage`/`isKill`/`isDBNO`, fields r6data fabricates and this
  project's hits decoder deliberately doesn't emit, so every real hit shows
  up as a false "extra (ours only)" mismatch. Rework or remove this
  comparator before trusting any number it produces; hits are scored via
  footage verification instead (see Success Criterion).
- **Shots:** per-player counts per round, then (seq, time) alignment on the
  intersection; yaw/pitch compared under a small epsilon on aligned pairs.
  Whether this scorer is trustworthy for shots is an open question (r6data's
  own shot aim data has an unconfirmed zeroed-yaw/pitch flag) — resolve
  before relying on its number as a done-gate.
- **Loadouts/weapons:** exact string/field match per player. Only fields we
  claim to emit are scored: weapon/gadget names always; ammo/magazine counts
  join the scorer only if that optional sub-goal lands. This is the one
  section of this scorer still treated as a real done-gate.
- `known_bad_fields` from the manifest are never scored.

**Triage file** `eval/mismatch-triage.json` (committed): each persistent
mismatch gets an entry — match UUID, round, field, ours vs theirs, verdict
(`ours-bug` | `r6data-bug` | `unexplained`), and an evidence note.
The scorer reads it and reports three numbers: raw agreement %, agreement %
net of `r6data-bug` entries, and the count of `unexplained`. `ours-bug`
entries don't adjust the score — they are TODOs and keep hurting until fixed.
Done gate (weapons/loadouts only): net agreement ≥ 95% and unexplained == 0.

## Testing & workflow

- **Production code is TDD** (subagent-driven, as phase 1): synthetic byte
  fixtures built in test code for every cracked record layout — happy path,
  truncation (strict raise vs lenient record), domain-violation, unresolved
  player id. Integration tests against the real sample `skipif` it's absent.
  No `.rec` bytes or decompressed streams ever committed.
- **Research tooling gets targeted tests only** where wrong output would
  mislead research (the u8/u16/u32/f32 interpretation logic in
  `match_fields.py` / `dump_records.py`); the scripts themselves are
  instruments, not products.
- **Branch `phase-2`**; standing commit exception applies during subagent
  plan execution. Research findings-log commits ride the same branch.
- **Rhythm:** interactive research session cracks a layout into the findings
  log → subagent tasks productionize it (decoder + tests + serializer) →
  verification appropriate to that data type (r6data-scored eval run for
  weapons/loadouts; footage-verification for hits, and likely shots per the
  revised Success Criterion) → next record type. Three milestones — weapons,
  hits, shots — each ending with its own verification being recorded; the
  phase closes by updating `CHANGELOG.md`, the roadmap status column, and
  the backlog section of the 2026-07-13 design spec.
- **Version:** ships as the next minor version with the scored run recorded —
  every version ends with a measured eval score, no exceptions.

## Risks

- **A signature may not exist per event** (e.g. shots batched inside a larger
  record, or hit data spread across several record types). Mitigation: the
  correlation step is count-based, so near-miss correlations (r ≈ 0.9, counts
  offset by kills, etc.) are themselves evidence of structure; field matching
  works on any container once located.
- **r6data's own parse may be lossy** (their gadget list contains raw
  `0x4ECFE6DDD5` leftovers). That is what explained parity is for — their
  gaps become documented `r6data-bug` triage entries, not our failures.
- **69 rounds may under-sample rare fields** (unused weapons, no DBNO-revive
  in sample). Fallback B (controlled recordings) covers exactly this.
- **Eval-set erosion**: the backup removes the rotation risk; the quota means
  the set cannot grow — if phase 2 needs more variety, that's fallback B
  territory too, not more uploads.
