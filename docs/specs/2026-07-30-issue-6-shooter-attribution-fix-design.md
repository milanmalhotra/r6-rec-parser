# Shooter-attribution cross-firefight fix (issue #6) — design

Date: 2026-07-30
Branch: `issue-6-killstats-bridge`
Status: implemented (all 7 tasks complete, final review passed 2026-07-30)

## Scope

Fixes fatal-hit (`hp_after == 0`) shooter attribution in `recparser/hits.py`
(`read_hits`) / `recparser/proplog.py` (`attribute_shooter`,
`build_weapon_shooter_map`). The current code's only signal is
millisecond-proximity between a weapon's ammo-fire events and a kill anchor,
which can leak: when two different weapons both fire close in time to the
same kill anchor (one legitimately, one coincidentally from an unrelated
simultaneous firefight elsewhere on the map), the wrong one can win and
produce a *confidently wrong* shooter name — not an honest unknown.
Footage-confirmed real cases: Calypso R01 (`alvaggs.` wrongly credited for
`KuuipolaniK`'s kill of `YoJansen`) and Border R01 (`BallCradler` wrongly
credited for `Yuusha_440`'s kill of `xXnice_NinjaXx`).

Out of scope: non-fatal (chip-damage) hits, which have no kill record to
anchor from and stay on the existing timing-based path unchanged. Also out
of scope: issue #4 (players who never get a kill anchor at all — this fix
doesn't create new anchors, it makes existing anchors trustworthy) and issue
#7 (kills with no `hp_after=0` record in the stream at all).

## Prior investigation (do not re-derive)

Four independent signals were already corpus-tested (194 local files) and
rejected before this design — each looked fine on the two known-bad cases in
isolation, then caused uncontrolled churn (attribution changing in 50-55% of
files, including a "single player absorbs 7 unrelated victims" pathology) at
corpus scale: winner-take-all timing, margin-based timing threshold,
position-distance plausibility gate (Phase 3 data — both known-bad cases sit
at the 86th-92nd percentile of the real shooter-victim distance distribution,
not as outliers), and a `1b <handle> 00000000 a57aaa29 <handle>` entity
relation (real, but links some other entity class entirely — zero overlap
with any pawn or weapon handle). See issues #4/#6 GitHub comments
(2026-07-20/21) for full detail.

## The key insight

A `KILL_PROP` record (`1cd2b19d`, full-form entity record) already exists in
the stream per kill, and `extract_kill_anchors` already scans a
`KILL_NAME_WINDOW` around each occurrence for shooter/victim name strings —
but the current attribution path (`build_weapon_shooter_map` /
`attribute_shooter`) never checks the anchor's own `victim` field against the
hit being attributed, and derives the shooter purely from weapon-timing
instead of trusting the anchor's own recorded identity. Separately, each
per-player state entity (the same entities `_build_identity_chain` already
resolves to real usernames) carries a `1b`-form relation record —
`1b <state-handle> 00000000 eb219b38 <killstats-handle> 00000000` — bridging
to a per-shooter "kill-stats" entity. That kill-stats entity is the owner of
the player's `KILL_PROP` records, and its value is the shooter's cumulative
in-match kill count (increments 1, 2, 3... across kills, continuing across
rounds of the same match).

This gives an **independent, structural** shooter signal for a fatal hit: find
the `KILL_PROP` whose victim name matches the hit and whose timing is
plausible, take its owner handle, walk `eb219b38` backward to the
identity-resolved state entity, and that player is the real shooter — no
weapon-fire timing correlation involved at all.

## Corpus validation (183 real rounds, 988 hp0 hits — before committing to this design)

- **Coverage**: 810/903 (89.7%) of hits the current code already attributes a
  shooter for also resolve via the bridge — plus 48 hits the current code
  silently returns `None` for.
- **Accuracy**: bridge answers agree with the kill-feed's own recorded
  shooter name 97.2% of the time (1,094/1,126) on anchors where both exist —
  a second, independent signal corroborating the first, not just a
  threshold that happens to fit.
- **Current code's real error rate**: of 810 both-resolve hits, the existing
  timing code disagrees with the bridge on 128 (15.8%) — and 122 of those
  128 are independently confirmed wrong by the kill-feed's own name string.
  This is a measurement of the *existing bug*, not bridge noise.
- **Stability**: 0 kill-stats entities ever claimed by two different real
  shooters, corpus-wide.
- **Blast radius**: 128 changed attributions across 81/183 rounds, max 3
  changes credited to any one shooter in any one file, no "single player
  absorbs many victims" pathology (unlike all 4 rejected leads) — the
  pathology that exists lives in the *old* code, and the bridge disperses it.
- **Team-filtering** (considered as a candidate constraint, both known-bad
  cases involved a same-team wrong shooter): tested standalone and rejected
  — reproduces the same 50%+ uncontrolled-churn signature as the 4 prior
  rejected leads when used as a filter on the old timing code. The bridge
  alone subsumes it; team filtering doesn't belong in the fix.
- Both known-bad cases confirmed: Border R01 resolves correctly to
  `Yuusha_440`; Calypso R01 honestly resolves to nothing (that specific DBNO
  down never got a `KILL_PROP` at all — the victim was later revived, so
  there's genuinely no kill to anchor from, matching issue #4's existing
  honest-unknown behavior).

Diagnostic scripts from this validation were scratch-only (not committed) —
the implementation plan should promote a corpus regression check (not
necessarily a permanent `eval/` suite) as a merge gate, since this is exactly
the kind of change that looked fine on a handful of cases for 4 prior rejected
attempts before failing at scale.

## Algorithm

### New: `build_killstats_bridge(stream) -> dict[bytes, str]`

Lives in `recparser/proplog.py`, next to `extract_kill_anchors`. Same
structural shape as `hits.py`'s `_build_identity_chain` (find records, join
by owner handle, skip anything malformed rather than raise — the same
"skipping a non-match is fine, silently fabricating data is not" contract).
Walks the `eb219b38` relation records, joins each kill-stats handle to the
identity-resolved username of its owning state entity (reusing
`_build_identity_chain`'s existing `tracker_to_username`-shaped output as an
input, not re-deriving identity resolution from scratch).

### New: `resolve_kill_shooters(stream, clock, killstats_bridge) -> list[dict]`

For each `KILL_PROP` occurrence: get its owner handle, look up
`killstats_bridge.get(owner)`. Combine with the existing victim-name
detection already in `extract_kill_anchors` (reused, not duplicated) to
produce anchors shaped like `{"ms": ..., "victim": ..., "shooter": ...}`,
except `shooter` now comes from the bridge instead of the
`KILL_NAME_WINDOW` shooter-name scan.

**Duplicate-`KILL_PROP` tie-break**: reuse the existing `shooter == victim`
exclusion already in `attribute_shooter` (this resolved the single observed
bridge-vs-victim-duplicate-record collision in corpus validation). If more
than one candidate anchor still remains for the same hit, closest-ms wins
(mirrors `_closest_event_ms_distance`'s existing tie-break style).

**DBNO downer-vs-finisher**: footage-confirmed (Calypso R02, ms=18229,
`ItzzSpencee` finishes a down whose kill-counter belongs to `GodIyWrx`) —
the kill-stats bridge credits the **downer**, matching the deliberate
scoreboard-counter semantics observed (the counter increments on the down,
not the finish). This is the shipped rule, not a placeholder — it differs
from the kill-feed's own displayed name in exactly this DBNO case (~6 of
810 corpus hits), which is expected and correct per this rule, not a bug.

### Integration in `read_hits`

For `hp_after == 0` hits only: attribution tries the bridge first, using a
directional join window `[-100ms, +2000ms]` (anchor ms trails hit ms — a
kill-confirm record trails the terminal hit by 0-2s; longer DBNO bleedouts
exist but are out of window and abstain, same as today's `NO_KILL_ANCHOR`
behavior). On success, `shooter` = bridge result, `shooter_unknown_reason =
None`. On failure, `shooter = None, reason = NO_KILL_ANCHOR` — **no fallback
to the old timing map for fatal hits.** This trades away the ~93 hits
(903 - 810) the old code currently attributes but the bridge can't reach for
honesty: the corpus data shows the old timing map is wrong ~15% of the time
on the cases where it's checkable, so silently trusting it on the unchecked
~10% isn't justified. Non-fatal hits (`hp_after > 0`) are completely
unchanged — still served by the existing `attribute_shooter`/timing-map
path, since there's no kill record to bridge from for chip damage.

`build_weapon_shooter_map`/`attribute_shooter` stay in the codebase
unmodified for the non-fatal path; `read_hits` calls the bridge path
first for `hp_after == 0` and only falls through to the old path for
`hp_after > 0`.

## Testing

- `tests/test_hits.py`: the two footage-verified integration tests
  currently asserting the *buggy* behavior (per issue #6's own body — "Both
  are asserted explicitly... so any future change... is forced to
  consciously address them") flip to asserting the correct behavior
  (Border R01 → `Yuusha_440`; Calypso R01 → `shooter: None, reason:
  no_kill_anchor`).
- New synthetic tests for `build_killstats_bridge`/`resolve_kill_shooters`
  mirroring `_build_identity_chain`'s existing synthetic-stream test style:
  clean single-relation case, duplicate `KILL_PROP` at the same ms
  (shooter==victim exclusion), the DBNO downer-vs-finisher case, and a hit
  outside the join window falling through to `NO_KILL_ANCHOR`.
- `tests/test_proplog_frames.py` or equivalent: unit coverage for the new
  `proplog.py` functions directly, same pattern as existing
  `extract_kill_anchors`/`build_weapon_shooter_map` tests.
- Corpus regression check (promoted diagnostic script, run manually before
  merge, not necessarily committed as a permanent eval suite): re-confirm
  the coverage/agreement/stability numbers above against the current local
  corpus don't regress from this design's validation run.

## Error-handling contract

Strictly additive to the "never guess silently" rule. A fatal hit's shooter
is now either (a) independently bridge-resolved via a real entity relation
plus victim-name-matched anchor (not a magnitude threshold, not weapon-
timing inference), or (b) an honest `NO_KILL_ANCHOR`. No fatal hit will ever
again get a name from the old timing-only path, which corpus data shows is
wrong on this specific failure mode ~15% of the time where checkable. Some
previously-attributed fatal hits will now show as unresolved instead of
confidently wrong — an explicit, deliberate trade in favor of honesty,
consistent with how issue #18's loadout fix and issue #4's existing scope
both already resolved the same tension.
