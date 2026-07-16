# Phase 2 design — gadgets decoder (2026-07-16)

Closes the last open slice of the `loadouts` schema sketched in
`docs/specs/2026-07-14-phase-2-hits-shots-weapons-design.md` and explicitly
deferred by `docs/specs/2026-07-15-phase-2-weapon-name-decoder-design.md`:
resolve the `SecondaryGadget`/`OperatorGadget`/`Reinforcement`/`MeleeWeapon`
loadout slots and emit a `gadgets` field. Once this lands, the
weapons/loadouts milestone is fully closed (no more deferred sub-fields).

## Why this slice, not more

The weapon-name decoder shipped `operator`/`primaryWeapon`/`secondaryWeapon`
and explicitly left `gadgets` as future work — the `SecondaryGadget`/
`OperatorGadget` auxHash slots were structurally characterized (session 1 of
`docs/research/phase-2-findings.md`) but their GameID→name correlation was
never derived. This slice does exactly that, plus two related slots that
were previously ignored entirely:

- **`MeleeWeapon`** (auxHash `0x651A966E`) — already read structurally as
  the *block-boundary sentinel* (a second sighting at `off > 0` means
  scanning has bled into the next player's block), but the current
  player's own melee slot at `off == 0` was never captured or resolved.
- **`Reinforcement`** (auxHash `0x9B559835`) — presence-only signal, not a
  real gadget name. r6data's own `loadouts[].gadgets` array emits the
  literal string `"REINFORCEMENT"` when this slot is present (defenders
  who place a reinforcement) and omits it entirely when absent (most
  attackers) — confirmed by scanning the full 657-loadout r6data GT corpus:
  list lengths vary 4/5/6 depending on which optional slots fired, and
  `"REINFORCEMENT"` is one of a small set of fixed literal tokens mixed in
  among real gadget/weapon names.

## r6data's `gadgets` field shape (ground truth for what we're matching)

r6data's `loadouts[].gadgets` is not a clean gadget list — it's the full
non-`operator` slot set, flattened: `[OperatorGadget name, SecondaryGadget
name, "REINFORCEMENT" (if present), MeleeWeapon (as **raw unresolved hex**,
e.g. `"0x38C8D6553F"` — r6data can never name this slot), SecondaryWeapon
name, PrimaryWeapon name]`. Example (Smoke, `02e2899b.../round-00`):

```json
"gadgets": ["DISABLING GAS CHARGE", "BARBED WIRE", "REINFORCEMENT",
            "0x38C8D6553F", "SMG-11", "M590A1"]
```

Two facts about the existing (already-scaffolded, currently unused)
`compare_r6data.py::compare_loadouts()` gadgets check matter for this
design:

1. It does `sorted(ours) == sorted(ref)` — **element order never matters**,
   only the set/multiset of names.
2. A handful of gadget names carry an operator-specific suffix in r6data's
   strings (`"NITRO CELL (BANDIT)"` vs plain `"NITRO CELL"` vs `"NITRO CELL
   (MIRA)"`, similarly for some EMP Impact variants). Table-building must
   confirm whether these are genuinely distinct GameIDs or the same GameID
   needing operator-context disambiguation — open question, resolved during
   the research session, not here.

## Decision: mirror r6data's blob shape, but improve on melee

Per user direction: r6data is a baseline to improve on, not a ceiling. So:

- `OperatorGadget`, `SecondaryGadget`, `Reinforcement`-presence: mirrored
  exactly as r6data emits them (this is genuinely all the information
  available/needed for these slots).
- `MeleeWeapon`: **resolved to a real name**, not left as raw hex, even
  though this means our value will never literally equal r6data's for that
  slot. Melee weapon is a fixed 1:1 operator assignment (public game
  knowledge — no player choice, no research needed to know which name goes
  with which operator); leaving it unresolved just because r6data can't
  resolve it would be worse data for no reason.

This means `compare_loadouts()`'s gadgets check needs one small addition
(see Verification) so this intentional, permanent divergence doesn't read
as an eval failure.

## Module & data model

Extends `recparser/combat.py`'s existing `Loadout` dataclass (from the
weapon-name decoder) with granular per-slot fields — not a flat list —
keeping decode/test logic testable per-slot; the flat list is assembled
only at serialize time:

```python
@dataclass
class Loadout:
    username: str = ""
    operator: int = 0
    primary_weapon: str | None = None
    secondary_weapon: str | None = None
    operator_gadget: str | None = None
    secondary_gadget: str | None = None
    has_reinforcement: bool = False
    melee_weapon: str | None = None
```

Two new static data modules, same provenance convention as
`weapon_names.py` (independently derived, external tables used for
confirmation only, module docstring records derivation method):

- `recparser/gadget_names.py` — `GAMEID_TO_GADGET_NAME: dict[int, str]`,
  built by correlating our decoded `OperatorGadget`/`SecondaryGadget`
  GameIDs against r6data's leaked gadget-name strings across the 69-round
  GT corpus.
- `recparser/melee_names.py` — `GAMEID_TO_MELEE_NAME: dict[int, str]`,
  built by correlating our decoded `MeleeWeapon` GameIDs against known
  operator→melee-weapon facts (r6data is not usable as an anchor here,
  since it never resolves this slot — the operator identity from
  `st.header.players`, already resolved with zero r6data dependency, is
  the correlation key instead).

## Decoding approach

Extends the existing `read_loadout_spawn` listener in `combat.py` — same
counter=494 SPAWN anchor, same 16-byte slot scan, same `off == 0` /
`off > 0` block-boundary convention already in place for `PrimaryWeapon`/
`SecondaryWeapon`. No new listener, no new signature registration.

- The current player's own `MeleeWeapon` slot sits at `off == 0` (the
  existing boundary check only fires on a *second* sighting at `off > 0`,
  meaning the `off == 0` occurrence is never read today). Add a branch that
  captures this player's own `MeleeWeapon` GameID at `off == 0` and
  resolves it via `melee_names.GAMEID_TO_MELEE_NAME`, leaving the `off > 0`
  boundary-break check untouched.
- Add three more slot checks alongside the existing `PRIMARY_WEAPON_AUX`/
  `SECONDARY_WEAPON_AUX` branches: `OPERATOR_GADGET_AUX` (`0x1DA32C08`) and
  `SECONDARY_GADGET_AUX` (`0xAFB455D8`) each capture + resolve a GameID via
  `gadget_names.GAMEID_TO_GADGET_NAME`; `REINFORCEMENT_AUX` (`0x9B559835`)
  sets `has_reinforcement = True` on sight — no GameID resolution, it's a
  presence flag.
- Unresolved GameIDs (any of the three tables) resolve to `None`, never a
  guess — same contract as the weapon-name decoder.

Player-identity pairing (post-parse zip against `st.header.players`) is
unchanged from the weapon-name decoder — this slice only adds fields to
the same `Loadout` records, it doesn't change how they're identified.

## Output schema

`round_to_dict`'s existing `loadouts` entries gain one new key, composed
from the granular fields in slot-presence order (order doesn't matter to
the comparator, but matching r6data's own order keeps diffs readable):

```json
"loadouts": [
  {"username": "Xquiset", "operator": "Ash",
   "primaryWeapon": "FMG-9", "secondaryWeapon": "Glaive-12",
   "gadgets": ["OperatorGadgetName", "SecondaryGadgetName", "REINFORCEMENT",
               "MeleeWeaponName", "Glaive-12", "FMG-9"]}
]
```

`gadgets` omits `"REINFORCEMENT"` when `has_reinforcement` is `False`, and
omits any slot whose GameID didn't resolve (`None`) — same additive,
never-guess contract as every other field in this decoder.

## Error handling

Unchanged from the weapon-name decoder's contract, extended to the three
new slots:

- **Unresolved GameID** (gadget, operator gadget, or melee weapon): `None`
  for that field, omitted from the assembled `gadgets` list — expected,
  normal case (not every item in every season is in these tables yet).
- **Count mismatch** (SPAWN records vs `st.header.players`): unchanged,
  still empties `loadouts` entirely in lenient mode / raises in strict
  mode — this slice doesn't touch that logic.
- **Malformed slot record**: unchanged, existing `StreamError`/`_errors`
  convention.

## Verification

Same r6data-scored gate as the weapon-name decoder (nothing suggests
r6data's gadget/loadout data is unreliable the way hits/positions are):
≥95% net agreement, zero unexplained, via
`eval/compare_r6data.py::compare_loadouts()` /
`eval/run_eval_r6data.py`.

**Comparator change required**: `compare_loadouts()`'s gadgets check
(currently `sorted(ours) == sorted(ref)`) needs a normalization step for
the melee slot before comparing — convert our resolved melee weapon name
back to r6data's raw-hex format (we already have the GameID that produced
it in hand) and substitute that string into a comparison copy of our list.
This means: a *correct* melee resolution still compares equal (same hex
either way), but a *wrong* resolution produces the wrong hex substitute and
still surfaces as a real mismatch — the check keeps its teeth. Everything
else in the gadgets check is untouched.

- **Unit tests**: synthetic byte fixtures extending the existing
  counter=494 SPAWN-block fixtures — `OperatorGadget`/`SecondaryGadget`/
  `Reinforcement`/`MeleeWeapon` slots present and resolved; `Reinforcement`
  absent (attacker-shaped fixture, field stays `False`, omitted from
  output); unresolved gadget/melee GameID → `None`, omitted; the `off == 0`
  melee capture doesn't get confused with the `off > 0` boundary-break
  check (a regression here would silently drop melee resolution again).
- **Integration test**: against the real Border match sample (`skipif`
  absent), assert real gadget/melee names for players already identified
  in the weapon-name decoder's integration test.
- **r6data-scored eval run**: full corpus, done-gate ≥95% net / zero
  unexplained. Expected residual gaps (triaged, not chased): the operator-
  suffix disambiguation question above if it turns out to need per-operator
  variants we haven't distinguished yet, and any gadget GameIDs added in
  seasons after this table is built (same shape as the 5 unresolved
  weapon GameIDs already triaged).

## Testing & workflow

Same as prior phase-2 slices: TDD, subagent-driven, feature branch
(`phase-2-gadgets`), standing commit exception during plan execution, no
`.rec` bytes or decompressed streams committed.

## Out of scope (this slice)

- `equipmentSwitches` (mid-round loadout changes) — not researched, not
  part of this schema slice.
- Resolving the operator-suffix gadget-name variants beyond what the
  research session's correlation naturally reveals — if it turns out to
  need genuinely new disambiguation logic (not just a table entry), that's
  a fast-follow, not a blocker for this slice's done-gate.
- Root-causing the 9-vs-10 counter=494 count mismatch in
  `Match-2026-07-12_19-21-59-21844` (pre-existing, out of scope here too).
- Weapon-EID→player attribution for `shots` — unrelated problem, still
  open from prior sessions.
