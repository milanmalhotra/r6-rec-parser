# Phase 2 design — shots decoder: bullet-fired count/timing, shooter attribution (2026-07-17)

Productionizes the session-7 research finding (`docs/research/phase-2-findings.md`,
"session 7: shots literature check" through "session 7 continued") into
`recparser`. Closes GitHub issue #8 (shots-productionization tracking issue)
and, with it, the last open thread of the phase-2 roadmap item ("shots
(bullet-fired events) still open" in `CLAUDE.md`). Related but not blocking:
issue #4 (weapon→player direct bridge) stays open as a documented fast-follow
for both hits and shots; issue #2 (friendly-fire stat) is a future feature
this decoder's shooter/victim data would enable but does not itself
implement.

## What "shots" means here, and what it doesn't

A shot is one real trigger pull — every entry in the ammo-decrement stream
that isn't a reload, whether or not it happens to land. This is deliberately
a superset of `hits[]` in granularity (misses included) and a subset in
richness (no weapon identity, no aim). Two things explicitly out of scope,
both per session 7's own conclusion and reconfirmed this session:

- **Aim (yaw/pitch)**: not a field on any shot-adjacent record — literature
  and this project's own research agree it requires bone-quaternion
  reconstruction (head+chest, composed via `head_world = body_quat ×
  head_local_quat`), the same difficulty class as phase-3 position work, not
  a phase-2 TLV crack. Deferred to phase 3, unchanged from the original
  session-7 decision.
- **Weapon identity** (e.g. "M4", primary vs. secondary): a shot only
  identifies its shooter, not which of their weapons fired. Resolving that
  needs the same unsolved weapon-entity→loadout-slot bridge as issue #4 —
  pulling it in now would re-open that research thread rather than ship on
  what's already validated.

## Why this is mostly reuse, not new research

Session 7 already validated the core mechanism — the `77ca96de` ammo-TLV
"current magazine ammo" field decrements once per real trigger pull, 77.3%
exact / 80.2% within ±2 against r6data across 172 uniquely-attributable
player-rounds — but stalled on weapon-entity→player attribution, where the
only bridge available (magazine-size uniqueness) covered just ~25% of
player-rounds.

That blocker is now substantially solved as a side effect of the hits
milestone (session 10, shipped 2026-07-17): `recparser/hits.py` already
builds a kill-anchored weapon-entity→player map from the *same* `77ca96de`
signal, now read at millisecond precision through `proplog.py`'s packet-level
grammar instead of session 7's ~1-second precision. `hits.py`'s
`_extract_ammo_bursts` already groups `77ca96de` readings into per-weapon
bursts with real timestamps — it just currently only uses them for
*bracketing* (correlating a hit/kill to a burst), never for counting
individual decrements within a burst. Building shots is therefore: extract
individual shot events out of the burst data already being computed, reuse
the same shooter-attribution logic verbatim, and cross-link to `hits.py`'s
already-computed `hits[]` output.

## Module layout

- **`recparser/proplog.py`** gains four functions promoted, unchanged, from
  `hits.py`'s current private helpers: `extract_kill_anchors`,
  `extract_ammo_bursts`, `build_weapon_shooter_map`, `attribute_shooter`
  (plus their private support helpers `_burst_brackets`/
  `_closest_event_ms_distance`, which move too). This is a pure move/rename,
  no behavior change — these are general gunfire-correlation primitives, not
  hit-specific, matching `proplog.py`'s own stated purpose ("if phase 3
  positions turn out to live in this same packet family, this module is
  where that support would go"). `hits.py` switches its internal calls to
  the now-public versions; its own tests should need no changes beyond
  import paths.
- **`recparser/shots.py`** (new): the shot-count decoder. Takes the stream
  plus the already-computed `hits: list[hits.Hit]` (round.py calls
  `read_hits` first) so it never redoes hit extraction. Owns only the
  reload-jump filter and the hit-cross-link step; everything else is calls
  into the promoted `proplog.py` functions.

`round.py::parse_round` gains a second direct call (same non-`PATTERNS`
integration style as `read_hits`), placed immediately after it:

```python
st.combat.hits = read_hits(stream, st.match_feedback, strict, errors)
st.combat.shots = read_shots(stream, st.combat.hits, strict, errors)
```

## Data model (`recparser/shots.py`)

```python
@dataclass
class ShotHit:
    victim: str
    damage: float | None
    is_kill: bool

@dataclass
class Shot:
    shooter: str | None
    shooter_unknown_reason: str | None  # only ever "no_kill_anchor" - see below
    time: str
    time_in_seconds: float
    hit: ShotHit | None  # None if this shot missed or didn't correlate to a hit
```

One entry per real trigger pull across the whole round (session 7's filter:
keep single-unit ammo decreases, ignore increases and jumps >10 — both
reload signatures). `hit` is `None` when the shot didn't correlate to any
`hits[]` entry (a miss, or a hit whose own attribution failed independently).

`shooter_unknown_reason` only ever takes the value `"no_kill_anchor"` for
shots — unlike `Hit.shooter_unknown_reason`, `"no_gunfire_correlated"` can
never apply here, because a shot *is* itself a gunfire event by
construction. (Documented explicitly in the module docstring so a future
reader isn't left wondering why the second reason never appears.)

## Algorithm

1. **Ammo bursts**: `proplog.extract_ammo_bursts(stream, clock, strict,
   errors)` — same call `hits.py` already makes, now via the shared
   function.
2. **Kill anchors + weapon→shooter map**: same reuse —
   `proplog.extract_kill_anchors` then `proplog.build_weapon_shooter_map`.
3. **Shot extraction (new logic, per weapon-entity burst)**: walk each
   burst's `mag` value sequence in order. A step from one reading to the
   next is a real shot iff it's a decrease of exactly 1 to 10 (session 7's
   validated filter, applied as-is — not retuned or re-derived this slice).
   Increases and larger decreases are reload transitions, dropped. Each kept
   step becomes one shot event at the *later* reading's `ms`.
4. **Shooter attribution**: a direct `weapon_to_shooter.get(entity)` lookup
   on the same weapon entity whose burst produced this shot — not a call to
   `proplog.attribute_shooter`. Unlike a hit (where *which* weapon caused it
   is the unknown, requiring bracketing + closest-distance ranking across
   every entity), a shot's own firing weapon is never ambiguous; only
   whether that weapon has a known owner is. This is mathematically
   equivalent to calling `attribute_shooter(ms, None, ...)` here (the shot's
   own entity always brackets its own timestamp at distance 0, so it always
   wins that function's ranking anyway) but simpler and more directly
   auditable, so the plan implements the direct lookup instead.
5. **Cross-link to hits**: for each shot with a resolved shooter, look for a
   `hits.Hit` whose `shooter` matches and whose `time_in_seconds` is within
   `KILL_MS_TOLERANCE` (100ms — the same constant `hits.py` already uses for
   burst bracketing, reused rather than inventing a second tolerance
   constant). First match wins; if none, `hit=None` (a miss, or a hit that
   itself failed to attribute — not distinguished further, since nothing in
   this decoder can tell the two apart).

## Known, accepted limitations (documented, not hidden)

- **Shooter coverage ceiling**: identical to hits — a player with zero kills
  in the match has no anchor, so their shots stay `shooter=None,
  reason="no_kill_anchor"`. Same fast-follow (issue #4), not part of this
  slice.
- **Cross-firefight attribution leak**: identical failure mode to issue #6 —
  inherited directly since this reuses the same `weapon_to_shooter` map and
  `attribute_shooter` logic verbatim. Not a new bug, not re-investigated
  here.
- **Per-weapon-category overcount**: session 7 found one player's shot count
  ran consistently high (+23/+18/+9 across 3 rounds), suggesting some
  weapon/fire-mode logs more than one decrement per real trigger pull.
  Root cause never identified. Shipped as a known, tracked limitation rather
  than blocking on investigation — asserted explicitly in tests (see
  Testing below) so it can't silently drift further.
- **r6data completeness gaps**: r6data's own `shots[]` sometimes has zero
  entries for a player-round where real firing is detected (same failure
  mode already established for `hits[]`, see `r6data-hits-incomplete`
  memory) — expected, not treated as this decoder being wrong.

## Error handling

Same lenient/strict contract as the rest of `recparser`, applied per-shot:
a malformed ammo reading while walking a burst (truncated `read_typed_value`)
is skipped in lenient mode with a `{"listener": "shots", "offset": ...,
"error": ...}` entry appended, or raises `StreamError` in strict mode — no
new error classes, this reuses `proplog.py`'s existing bounds-checked
primitives as-is. A shot event whose `ms` doesn't resolve gets
`time_in_seconds=0.0` (via the same `None`-safe fallback `hits.py` already
uses, not a fabricated real value) rather than a crash — in practice this
path is structurally unreachable, since ammo events are only scanned from
`clock.region_start` onward and every offset at or past `region_start`
resolves to a real clock entry; the fallback exists only as the same
defensive `None`-handling shape used throughout this codebase, not because
a real unresolvable case has ever been observed.

The reload-vs-real-shot boundary (the ≤10 filter) is **not** treated as an
error case to special-case further — an ambiguous jump near the threshold
is exactly the accepted overcount limitation above, not a new signal to
guess at.

## Output schema

`round_to_dict` (`serialize.py`) gains a `"shots"` key (additive-only,
phase-1 comparator unaffected):

```json
"shots": [
  {"shooter": "ItzzSpencee", "timeSecs": 77.967, "shooterUnknownReason": null,
   "hit": {"victim": "alvaggs.", "damage": 24.0, "isKill": false}},
  {"shooter": "ItzzSpencee", "timeSecs": 78.210, "shooterUnknownReason": null,
   "hit": null},
  {"shooter": null, "timeSecs": 95.09, "shooterUnknownReason": "no_kill_anchor",
   "hit": null}
]
```

## Testing

- **Unit tests** (synthetic streams, same style as `hits.py`'s existing
  tests): reload-jump filter correctness (single decrements kept, increases
  dropped, >10 jumps dropped, boundary at exactly 10 vs. 11), shot→hit
  cross-linking (match found within tolerance / no match found / hit itself
  has no shooter), `shooter_unknown_reason` is only ever `"no_kill_anchor"`
  or `None` (never `"no_gunfire_correlated"`), strict/lenient error behavior
  on truncated ammo records.
- **Integration tests**: reuse the existing footage-verified fixtures for
  Border R01, Calypso R01, Tower R01 (no new real-sample acquisition).
  Assert the two already-validated per-player shot counts from session 7 as
  regression checks (Xquiset primary: 80 vs. r6data's 81, expected off-by-one
  boundary effect; xXnice_NinjaXx primary: exact 24-vs-24 match), and that
  at least one already-footage-verified hit (ItzzSpencee's hit on alvaggs.,
  Calypso R01) correctly cross-links to its corresponding shot. Explicitly
  assert the known overcount limitation is present and unchanged for the
  affected player/round (documents it, prevents silent regression or silent
  "fix" without a conscious decision) — same pattern as hits' issues #6/#7
  tests.
- **`eval/compare_r6data.py`'s existing `compare_shots()` gets rewritten**,
  not reused as-is. It currently was written speculatively during the
  2026-07-14 phase-2 infrastructure work, before this research existed, and
  scores per-shot `seq`/`yaw`/`pitch` matches against r6data — none of which
  this decoder emits (no `seq` concept; aim is explicitly out of scope, and
  session 7 separately found 87% of r6data's own yaw/pitch values are zeroed
  garbage anyway). Trim it to the per-player shot-*count* comparison only
  (`Counter`-based aggregate, the top half of the existing function);
  delete the per-shot seq/aim matching half rather than leave it dead in the
  file. Reported for context via the eval runner, **not** a done-gate — same
  "footage-primary, r6data as loose sanity check" treatment as hits, per the
  phase-2 design doc's data-reliability split (r6data structurally can't
  fully validate this data either, per the same completeness-gap finding
  noted above).

## Out of scope (this slice)

- Aim (yaw/pitch) — phase 3, unchanged from session 7's decision.
- Weapon identity per shot — needs issue #4's still-open bridge.
- Issue #4 itself (raising shooter coverage above the kill-anchored ceiling)
  and issue #6 (cross-firefight leak) — both inherited, neither
  re-investigated in this slice.
- The per-weapon-category overcount root cause — documented limitation, not
  chased this slice.
- Friendly-fire stat (issue #2) — this decoder's shooter data is a
  prerequisite, not itself an implementation of that feature.

## Workflow

Brainstorm (this doc) → plan → subagent-driven TDD on branch
`phase-2-shots-decoder` (already created off `master`). Implementation
subagents use the Fable model (`model: fable`), not the default — user
preference for this project's execution phase, distinct from the
sonnet-floor rule for other subagent work. No `.rec` bytes or decompressed
streams committed, per standing project rule. Update `CHANGELOG.md` and the
roadmap status column when this ships, per `CLAUDE.md` — this closes the
last open item of the phase-2 roadmap row.
