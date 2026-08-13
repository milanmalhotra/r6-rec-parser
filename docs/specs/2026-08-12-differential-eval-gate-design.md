# Restoring the differential eval as a regression gate

Status: approved 2026-08-12. Branch `eval/restore-differential-gate`.
Issue: #21. Related: #20 (kill-cause residue, unrelated to this work).

## Problem

`eval/run_eval.py` reports 96.71% (2849/2946 fields across 14 matches). CLAUDE.md
and the roadmap claim 100.0% over 29 matches / 113 rounds, measured 2026-07-13.
That figure is stale and cannot be reproduced. Two independent causes, both
measured:

1. **Corpus decay.** Only 14 of the 29 committed reference JSONs still have a
   local `.rec` to re-parse. The other 15 (all from 2026-07-05 through 07-08)
   were rotated out of the game's MatchReplay directory, and `.rec` files are
   never committed by policy. `run_eval.py` builds its folder list by keeping
   only folders that have a reference JSON, so those 15 are dropped **silently** -
   nothing in the output says coverage fell from 29 to 14.
2. **Deliberate divergence.** All 97 mismatch points are fields where this parser
   intentionally and correctly disagrees with the frozen reference:
   - 30x `map.name` - our map-ID fix resolves the real name where the reference
     emits a raw `Map(434715462383)` placeholder.
   - 67x player operator - our `atk_op_swap` handle matching
     (`recparser/events.py:231-242`, documented at the site) replaces Go's own
     admittedly-incomplete uiID quick fix.

The consequence is the actual bug: the eval has silently stopped gating those two
fields. A genuine regression in `map.name` or operator attribution would be
indistinguishable from the known divergence. It still guards every other field.

r6-dissect upstream has been dead since 2025-09-16, so the reference will never
catch up on its own.

## What this is not

Two of the three options in issue #21 were investigated and are closed:

- **Preserving the surviving `.rec` samples: already done.** All 14 matches that
  still have replays live in `C:\Users\mnm04\Desktop\Saved GT Matches`. Zero are
  reachable only from the rotating game directory. Verified 2026-08-12.
- **Regenerating the reference JSONs: a proven no-op.** `tools/r6-dissect-patched.exe`
  and `tools/generate_references.ps1` both still exist, so regeneration is
  available - it just accomplishes nothing. Re-running the patched exe on
  `Match-2026-07-12_16-56-02-21844` produced output identical to the committed
  reference. The divergence is between OUR parser and dissect, not between old
  and new dissect output, so refreshing the reference cannot close it.

Also out of scope:

- Recovering the 15 lost matches. Their `.rec` files are gone and were never
  committed. The reference JSONs stay as history but can never be scored again.
- "Fixing" the two diverged fields. We are the correct side in both cases.
- Retrofitting `eval/run_eval_r6data.py`'s documented done-gate into its exit
  code. That runner is touched here only by an import change (see Architecture 2).
- CI. This is a local-only project; the gate exists for humans and hooks.

## Decisions

| Question | Decision |
|---|---|
| Diverged-field handling | Triage file keyed on `(match, round, field, detail)`, mirroring `eval/mismatch-triage.json`. NOT field exclusion. |
| Corpus decay | Keep all 29 references; report coverage; commit a floor that fails the run if coverage drops further. |
| Exit code | Exit 1 on any unexplained mismatch, or coverage below the floor. |
| `PARSER_VERSION` | Does NOT bump. No parser output changes. |

Field exclusion was rejected explicitly: dropping `map.name` and operator from
the comparison would restore a clean 100% while permanently blinding the eval to
those fields. Triage keys on the exact detail string, so a real regression
produces a different detail, lands as unexplained, and fails the gate.

## Architecture

### 1. Structured mismatches

`eval/compare.py`'s `compare_round` returns flat strings today
(`"map.name: ours='OregonY10' ref='Map(434715462383)'"`), so there is nothing to
key triage on. It changes to return `(field, detail)` pairs. `run_eval.py` wraps
each into `{match, round, field, detail}` and formats them for display.

This mirrors the r6data path rather than inventing a shape: its comparators also
return plain strings, and `eval/run_eval_r6data.py:38-40` is where the runner
attaches `matchId`/`round`/`field`. Same division of labour - the comparator
knows the field, the runner knows the match and round.

One change beyond mechanical restructuring: player-operator mismatches currently
format as `"player {name} operator: ..."`, embedding the username in what should
be the field name. They split into field `player.operator` with the username in
the detail, so all 67 group under one field. Per-field triage coverage is
illegible otherwise.

### 2. Triage file and shared helper

New committed `eval/dissect-triage.json`, the same shape as the existing
`eval/mismatch-triage.json`:

```json
{"entries": [
  {"match": "Match-2026-07-11_18-09-55-14148", "round": 1,
   "field": "map.name",
   "detail": "ours='OregonY10' ref='Map(434715462383)'",
   "verdict": "reference-bug",
   "note": "our map-ID fix resolves the name; the frozen reference emits a raw placeholder"}
]}
```

Two key-field conventions, stated because they differ from the r6data triage file
and getting either wrong silently produces all-unexplained runs:

- `match` is the **match folder name** (`Match-2026-07-11_18-09-55-14148`), not a
  UUID. The dissect eval has no UUID to key on; `eval/mismatch-triage.json` uses
  `matchId` because r6data supplies one.
- `round` is **1-based**, matching the `R1`, `R2` labels `run_eval.py` already
  prints. (`eval/mismatch-triage.json` uses 0-based `roundNumber` values because
  r6data indexes from 0.)

Verdict vocabulary:

- `reference-bug` - the frozen reference is wrong, or we deliberately diverge and
  are the correct side. Excluded from the net denominator.
- `ours-bug` - a known defect on our side, not yet fixed. Counted AGAINST us.

That asymmetry is deliberate and copied from the r6data runner, which computes
`net_possible = total_possible - r6dataBug`. An `ours-bug` entry documents a
problem without excusing it.

`apply_triage` already exists at `eval/compare_r6data.py:124-138`. It moves to a
new `eval/triage.py`, generalised over the verdict vocabulary, imported by both
runners. This avoids duplicating fifteen lines, but it touches a working eval, so
it carries a verification step: re-run `eval/run_eval_r6data.py` and confirm its
raw and net figures are unchanged. The move is import-only - no behavioural change
to that runner.

### 3. Coverage reporting and floor

New committed `eval/reference-floor.json`:

```json
{"expectedMatches": 14,
 "recordedOn": "2026-08-12",
 "note": "29 reference JSONs exist; 15 lost their .rec to MatchReplay rotation and can never be scored again. This floor guards against further silent decay - see issue #21."}
```

It must be a committed file: `eval/roots.local.json` is gitignored, so a floor
cannot live there.

`run_eval.py` prints coverage, names every skipped reference, and compares the
found count against the floor:

```
reference coverage: 14/29 replays present
  15 reference(s) have no local replay:
    Match-2026-07-05_16-41-00-39924
    ...
floor: 14 expected, 14 found
```

### 4. The gate

`run_eval.py` exits 1, with the reason printed, when either:

- any mismatch is unexplained (not present in the triage file), or
- found coverage is below `expectedMatches`.

Exit 0 otherwise. The interactive table is unchanged.

### 5. Triage generator

New `eval/generate_dissect_triage.py`, following `eval/generate_gadget_triage.py`
and `generate_loadout_triage.py`.

The hazard this must avoid: a generator that blanket-classifies every current
mismatch as `reference-bug` turns the triage file into a place to sweep real bugs
under, blessing whatever happens to be broken the day it runs. Three constraints:

1. **Only `map.name` and `player.operator` are auto-classified.** A mismatch in
   any other field is deliberately left unclassified so it surfaces as unexplained
   and fails the gate.
2. **`map.name` additionally requires the reference value to match the placeholder
   shape `Map(<digits>)`.** This is the real discriminator: a reference carrying an
   actual map name that disagrees with ours is a genuine bug, not a divergence,
   and must not be excused.
3. **It refuses to overwrite an existing triage file** without an explicit flag,
   and reports how many entries the existing file holds. Re-running it after a
   genuine regression cannot silently absolve it.

For `player.operator` no structural discriminator exists - Go's uiID
mis-assignment looks like any other wrong operator. The protection there is the
snapshot itself: all 67 entries are keyed on their exact detail string, so any
change to a detail produces an unexplained entry.

## Error handling

- A reference JSON with no local replay is a reported skip, not an error. It
  counts toward the coverage line, never toward the score.
- A match that fails to parse keeps its existing behaviour: scored 0/1 with the
  exception recorded as its mismatch.
- A missing `eval/dissect-triage.json` is a hard failure with a clear curated
  message; a malformed one fails loudly via an unhandled error (a traceback, not
  curated prose). Neither is ever treated as an empty file - treating an
  unreadable triage file as empty would report every known divergence as
  unexplained and fail confusingly.
- A missing `eval/reference-floor.json` likewise fails with a clear message, and
  a malformed one via an unhandled error - a silently absent floor is the exact
  class of invisible decay this work exists to end.

## Testing

Unit tests, no `.rec` files:

1. `apply_triage`: counts `reference-bug` and `ours-bug` separately; passes
   unknown keys through as unexplained; an unrecognised verdict string is
   unexplained rather than silently excused.
2. `compare_round`: returns `(field, detail)` pairs; `player.operator` is the field
   for an operator mismatch, with the username in the detail. In
   `tests/test_compare.py`, the two assertions doing substring checks over the
   mismatch list (`any("feedback" in m ...)` in `test_kill_mismatch_costs_points`
   and `any("operator" in m ...)` in `test_operator_mismatch_reported`) update to
   check the field element explicitly. The `assert mism == []` in
   `test_identical_rounds_score_full` is type-agnostic and stands unchanged.
3. Coverage floor: found equal to the floor exits 0; found below it exits 1.
4. Gate: a single unexplained mismatch exits 1.
5. Generator discrimination: a `map.name` mismatch whose reference value is a real
   map name is NOT classified; one whose reference value matches `Map(<digits>)`
   is. A mismatch in a third field is never classified.

## Measured outcome

Expected after implementation, to be confirmed by measurement, not assumed:

- raw 96.71% (2849/2946), unchanged - the divergence is real and still reported
- net 100.00%, unexplained 0
- coverage 14/29 present, 14 found against a floor of 14
- exit 0
- `run_eval_r6data.py` raw and net unchanged by the `triage.py` extraction

## Versioning and docs

- **No `PARSER_VERSION` bump.** No parser output changes. Stating this explicitly
  because the project has been burned by missed bumps, and the reflex to bump
  anyway would falsely tell Siege Coach that replays need re-ingesting.
- `CHANGELOG.md`: an entry under `## Unreleased`, since there is no version to
  name it after.
- `CLAUDE.md`: the phase-1 roadmap line gets the net figure and the coverage
  caveat, replacing the current annotation.
- Issue #21 closes with the measured before and after.

## Risks

| Risk | Mitigation |
|---|---|
| Triage file becomes a dumping ground for real bugs | Generator auto-classifies only two fields; `map.name` needs the placeholder shape; overwrite requires an explicit flag; unexplained entries fail the gate |
| Extracting `apply_triage` breaks the r6data eval | Import-only move, verified by re-running that runner and comparing raw and net |
| A real regression hides behind an existing triage entry | Entries key on the exact detail string; any change in the value produces a different key and lands as unexplained |
| Coverage floor becomes stale in the other direction (samples recovered) | Floor is a minimum, not an equality; recovering a match raises found above the floor and passes. Update the floor deliberately when that happens |
