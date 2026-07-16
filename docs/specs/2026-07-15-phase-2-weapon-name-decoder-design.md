# Phase 2 design — weapon-name decoder (2026-07-15)

Scoped slice of the approved `docs/specs/2026-07-14-phase-2-hits-shots-weapons-design.md`:
productionize the weapon-name resolution and loadout-block attribution findings
from research session 7 (`docs/research/phase-2-findings.md`) into an actual
`recparser` decoder. Narrower than that spec's full `loadouts` schema —
primary/secondary weapon names only; `gadgets` remain future work.

## Why this slice, not the full spec schema

The 2026-07-14 spec sketches a `loadouts` array with `operator`,
`primaryWeapon`, `secondaryWeapon`, `gadgets`. Of those:

- **`operator`** is already decoded (phase 0/1, `ids.py::operator_name`) —
  reused here, not new work.
- **`primaryWeapon`/`secondaryWeapon`** are what session 7 cracked: a
  204-entry `GameID → name` table, independently derived by correlating our
  own file-decoded loadout-block GameIDs against r6data's own weapon-name
  strings across the full 69-round corpus (not copied from any external
  project — see findings doc for the full derivation and the two bugs found
  and fixed while building it). Covers 97/97 distinct weapon names seen in
  the corpus.
- **`gadgets`** (operator-specific gadgets, grenades, breach charges,
  claymores, etc.) are NOT part of this slice. Session 7 didn't research
  gadget-name resolution — the `SecondaryGadget`/`OperatorGadget` auxHash
  slots are structurally characterized (session 1) but their GameID→name
  correlation hasn't been derived. Explicitly future work, not abandoned
  (confirmed with the user as still-documented scope in the parent spec).

## Player attribution — the other half of this slice

Resolving a name from a GameID is useless without knowing whose loadout
block it came from. Session 7's other half: the counter=494 SPAWN record
(archetype `61 73 85 FE`, counter field at bytes `-4..-1` before the
archetype start) sits at an **exact, universal 109-byte offset** before its
player's loadout block — validated with zero exceptions across every
player checked. Player *order* comes for free from `st.header.players`
(phase 0/1, zero r6data) — the Nth counter=494 record (by stream order)
pairs with the Nth entry in that list. This chain has no runtime r6data
dependency anywhere.

**Validated end-to-end (session 7):** 252/252 correct (100.0%) weapon names
across the reachable rounds of the 14-match corpus, scored against r6data
after resolving with this method — r6data used only to score, never at
resolution time.

**One known, unresolved edge case:** one match
(`Match-2026-07-12_19-21-59-21844`) has 9 counter=494 records instead of
10 for its 10 players — root cause not yet found. See Error handling below
for how this decoder must behave when the count doesn't match.

## Module & data model

`recparser/combat.py` (existing module from the hit-sequence decoder) gains
a second decoder, following the same provenance-split convention.

```python
@dataclass
class Loadout:
    username: str
    operator: str | None = None
    primary_weapon: str | None = None
    secondary_weapon: str | None = None

@dataclass
class CombatState:
    hits: list[Hit] = field(default_factory=list)
    loadouts: list[Loadout] = field(default_factory=list)
```

New static data module `recparser/weapon_names.py`: a single
`GAMEID_TO_WEAPON_NAME: dict[int, str]` constant (204 entries), ported from
`tools/research/derived_weapon_names.json`. Module docstring documents
provenance precisely: independently derived by this project via GT
correlation (session 7, `docs/research/phase-2-findings.md`), not copied
from any external table — cross-checked against `wnc-replay/replay-tool`'s
table for confirmation only, with zero mismatches.

## Decoding approach

New listener `read_loadout_spawn`, registered in `round.py`'s `PATTERNS` on
signature `617385fe` (the SPAWN archetype `61 73 85 FE`). Per the existing
`scan()`/`Hit.offset` convention, the `ByteReader` is constructed at the
offset *after* the 4-byte archetype, so:

- counter field: `r.data[r.offset-8:r.offset-4]` (the "-4..-1 relative to
  pattern start" bytes) — if this isn't `494` (LE u32), return immediately;
  this signature fires for many other counter values (98, 122, 146, ...)
  that aren't player-entity spawns and must be ignored, not treated as
  errors.
- On a real counter=494 hit: read the loadout block starting at
  `r.offset + 105` (109 bytes from the *pattern start*, i.e. `r.offset - 4
  + 109 = r.offset + 105`, since `r.offset` is already 4 bytes past the
  pattern start). Scan slot records (`[GameID u64][auxHash
  u32][category u32]`, 16 bytes each) forward until a *second*
  `MeleeWeapon` auxHash (`0x651A966E`) is seen (the next player's block
  boundary) — this bound is required; without it the scan bleeds into the
  adjacent player's slots (the exact bug found and fixed in session 7's
  scratch tooling).
- Extract `PrimaryWeapon` (auxHash `0xC2CFDC64`) and `SecondaryWeapon`
  (`0x70D8A5B4`) slot GameIDs. Resolve each via
  `weapon_names.GAMEID_TO_WEAPON_NAME.get(gameid)` — a GameID absent from
  the table (e.g. a weapon added in a season after this table was built)
  resolves to `None`, never a guessed name.
- Append a `Loadout` with `username=""` (player identity isn't known
  per-record here — see below) and the resolved weapon names; `operator`
  filled in during the post-parse pairing step.

**Post-parse pairing** (new step in `round.py`, same shape as the existing
`derive_round_outcome`/`derive_kill_flags`): after the full stream walk,
if `len(st.combat.loadouts) == len(st.header.players)`, zip them in order
and fill in `username`/`operator` from `st.header.players[i]`. This is
where player identity actually attaches — the per-record listener above
only knows "the Nth counter=494 spawn I've seen," not who that is.

## Error handling

- **Count mismatch** (`len(st.combat.loadouts) != len(st.header.players)`):
  per this project's error contract, this is a structural expectation
  violated, not a silent-guess situation. Strict mode raises `StreamError`
  with a message naming both counts; lenient mode records one `_errors`
  entry and leaves `st.combat.loadouts` empty (never partially/ambiguously
  zipped — with one missing record, every subsequent pairing could be
  offset by one, so a partial zip risks silently mis-attributing every
  player after the gap). This is the behavior that covers the one known
  9-vs-10 edge case until its root cause is found.
- **Unresolved GameID**: `None` for that weapon field, never a guess or a
  raised error (this is an expected, normal case — not every weapon in
  every future season will be in the 204-entry table).
- **Malformed slot record** (TLV-shaped read runs past the stream end):
  raise `StreamError`/record to `_errors` per the existing convention
  (`EndOfStream` handling already exists in `round.py`'s dispatch loop).

## Output schema

`round_to_dict` gains one new top-level key, additive only:

```json
"loadouts": [
  {"username": "Xquiset", "operator": "Ash",
   "primaryWeapon": "FMG-9", "secondaryWeapon": "Glaive-12"}
]
```

Omitted entirely (empty list) for a round where the count-mismatch error
fired.

## Verification

**This is the one phase-2 sub-goal that keeps the original r6data-scored
gate** (per the revised Success Criterion in the 2026-07-14 spec) — nothing
found in this project's research suggests r6data's weapon/loadout fields
are unreliable the way hits/positions are.

- **Unit tests**: synthetic byte fixtures for the counter=494
  SPAWN-then-block grammar — happy path (2-3 players), non-494 counter
  values correctly ignored, the `MeleeWeapon`-boundary stop (a block
  missing this bound would bleed into a synthetic "next player" fixture),
  unresolved GameID → `None`, count mismatch → strict raise / lenient
  error entry.
- **Integration test**: against the real Border match sample (`skipif`
  absent), assert the exact primary/secondary weapon names already
  confirmed in session 7 for all 10 players (e.g. `marshmei` → T-5 SMG /
  Q-929, `Xquiset` → FMG-9 / Glaive-12, ... — full list in the findings
  doc).
- **r6data-scored eval run**: wire into the existing (already-scaffolded)
  `eval/compare_r6data.py::compare_loadouts()` via `run_eval_r6data.py`.
  **Known, expected gap**: `compare_loadouts()` also scores a `gadgets`
  field this decoder doesn't emit (out of scope, see above) — every
  round will show a `gadgets` mismatch until that's built. Same handling
  as the hits decoder's `compare_hits()` gap: this is a documented,
  triaged gap (`eval/mismatch-triage.json`), not a regression to chase
  down — the done-gate for *this slice* is `operator`/`primaryWeapon`/
  `secondaryWeapon` fields at ≥95% net agreement, zero unexplained;
  `gadgets` mismatches get triaged as `ours-bug` (not yet implemented)
  until the gadget-name milestone lands.
- **Done-gate for the 9-vs-10 edge case**: the affected match's round(s)
  are expected to show up as a triaged `ours-bug` (count-mismatch error,
  empty loadouts) — not chased to root cause in this slice, per the
  session 7 finding that it's a real but rare (1/14 matches) anomaly.

## Testing & workflow

Same as the parent 2026-07-14 spec and the hit-sequence-decoder slice: TDD,
subagent-driven, `phase-2` branch (standing commit exception during plan
execution), no `.rec` bytes or decompressed streams committed. This slice
does not end phase 2 on its own — weapons/loadouts' own scored-run gate
(≥95% net agreement on the fields this slice emits, zero unexplained) is
what closes out when this lands; gadgets remain open within the same
milestone.

## Out of scope (this slice)

- `gadgets` field — GameID→name correlation not yet derived for gadget
  slots (`SecondaryGadget`, `OperatorGadget`, `Reinforcement`).
  `equipmentSwitches` (mid-round loadout changes) — not researched this
  session either.
- Root-causing the 9-vs-10 counter=494 count mismatch in
  `Match-2026-07-12_19-21-59-21844` — characterized, not solved; the error
  contract above makes it safe to ship without solving it now.
- Weapon-EID→player attribution for `shots` — a related but distinct
  problem (SPAWN counter=494 is the *loadout* entity, not the *ammo-event*
  weapon entity); still open, not addressed by this slice.
- Ammo/magazine counts, mid-round equipment switches — the 2026-07-14
  spec's "if cheaply reachable" stretch goals; not attempted here.
