# Phase 2 design — gadgets decoder (2026-07-16)

> **Updated post-research (2026-07-16, same day):** the original melee-weapon
> plan below ("resolve to a real name, trivial, no research needed") was
> disproven once the actual correlation was run — see "Melee weapon: descoped
> entirely" below. This revision reflects the corrected, user-confirmed scope.
> The gadget-name table itself **was** independently derived and validated
> during this same research pass (197 GameIDs, 0 conflicts, 657 samples —
> after filtering one entry where r6data itself had leaked raw hex instead
> of a name for that slot) — see `tools/research/derived_gadget_names.json`
> and `tools/research/scratch_gadget_names_derive.py`.

Closes the last open slice of the `loadouts` schema sketched in
`docs/specs/2026-07-14-phase-2-hits-shots-weapons-design.md` and explicitly
deferred by `docs/specs/2026-07-15-phase-2-weapon-name-decoder-design.md`:
resolve the `SecondaryGadget`/`OperatorGadget`/`Reinforcement` loadout slots
and emit a `gadgets` field. Once this lands, the weapons/loadouts milestone
is fully closed (no more deferred sub-fields).

## Why this slice, not more

The weapon-name decoder shipped `operator`/`primaryWeapon`/`secondaryWeapon`
and explicitly left `gadgets` as future work — the `SecondaryGadget`/
`OperatorGadget` auxHash slots were structurally characterized (session 1 of
`docs/research/phase-2-findings.md`) but their GameID→name correlation was
never derived. This slice does exactly that, plus one related slot that was
previously ignored entirely:

- **`Reinforcement`** (auxHash `0x9B559835`) — presence-only signal, not a
  real gadget name. r6data's own `loadouts[].gadgets` array emits the
  literal string `"REINFORCEMENT"` when this slot is present (defenders
  who place a reinforcement) and omits it entirely when absent (most
  attackers) — confirmed by scanning the full 657-loadout r6data GT corpus:
  list lengths vary 4/5/6 depending on which optional slots fired, and
  `"REINFORCEMENT"` is one of a small set of fixed literal tokens mixed in
  among real gadget/weapon names.

## Melee weapon: descoped entirely (not mirrored, not resolved)

The original plan for this slot ("resolve to a real name — melee is a fixed
1:1 operator assignment, public game knowledge, no research needed") was
**wrong**, discovered while actually running the correlation: the same
`MeleeWeapon` GameID shows up under **multiple different operators** (e.g.
one specific GameID appears under Ash, Twitch, Solid Snake, Finka, *and*
Dokkaebi; Ash alone has 8 distinct melee GameIDs across her corpus
appearances). Melee weapon is a cosmetic, player-chosen skin slot, not an
operator-determined one — a materially different (and, per the user, not
interesting) problem from what the design assumed.

**Decision (user-confirmed):** don't emit melee weapon at all — not
resolved, not raw hex, not present in the `gadgets` list in any form. This
is a permanent scope decision, not a deferred gap: the user has no interest
in tracking cosmetic knife-skin choice in match analysis output. Since
r6data's own `gadgets` array *does* still leak melee as raw hex (its own
inability to resolve this slot), the eval comparator needs a small
adjustment — see Verification.

## r6data's `gadgets` field shape (ground truth for what we're matching)

r6data's `loadouts[].gadgets` is not a clean gadget list — it's the full
non-`operator` slot set, flattened: `[OperatorGadget name, SecondaryGadget
name, "REINFORCEMENT" (if present), MeleeWeapon (as raw unresolved hex,
e.g. `"0x38C8D6553F"`), SecondaryWeapon name, PrimaryWeapon name]`. Example
(Smoke, `02e2899b.../round-00`):

```json
"gadgets": ["DISABLING GAS CHARGE", "BARBED WIRE", "REINFORCEMENT",
            "0x38C8D6553F", "SMG-11", "M590A1"]
```

Three facts about the existing (already-scaffolded, currently unused)
`compare_r6data.py::compare_loadouts()` gadgets check matter for this
design:

1. It does `sorted(ours) == sorted(ref)` — **element order never matters**,
   only the set/multiset of names.
2. r6data leaks a raw hex string (`"0x..."`) for any slot it can't resolve —
   currently only ever observed for `MeleeWeapon`, which this slice
   deliberately never emits (see above).
3. A handful of gadget names carry an operator-specific suffix in r6data's
   strings (`"NITRO CELL (BANDIT)"` vs plain `"NITRO CELL"` vs `"NITRO CELL
   (MIRA)"`, similarly for some EMP Impact variants). The correlation run
   found these resolve to genuinely distinct GameIDs (not the same GameID
   needing operator-context disambiguation) — no special-casing needed,
   they're just separate entries in the table.

## Table-building (already done — see `tools/research/`)

`GAMEID_TO_GADGET_NAME` was independently derived by correlating our own
decoded `OperatorGadget`/`SecondaryGadget` GameIDs against r6data's leaked
gadget-name strings across the full 69-round/657-loadout GT corpus
(`tools/research/scratch_gadget_names_derive.py`,
`tools/research/derived_gadget_names.json`). Result: **197 distinct
GameIDs, 0 conflicts** (198 raw correlated entries minus one filtered out
where r6data itself had leaked raw hex instead of a name for that slot —
see the script's docstring) — every remaining GameID mapped to exactly one
name across every appearance in the corpus, same consistency bar as the
shipped weapon-name table.

One methodology note worth recording here (full detail in
`docs/research/phase-2-findings.md`): an initial hypothesis that
`OperatorGadget`'s auxHash slot holds a name *fixed per operator* (their
"signature ability") looked falsified during validation (e.g. Ash's
`OperatorGadget`-tagged GameID correlated with 8 different name strings).
That turned out to be a wrong *validation* expectation about game
mechanics, not a real problem with the correlation — simple positional
pairing (`OperatorGadget`-tagged GameID ↔ the array's first leftover name
after stripping known weapon names/`REINFORCEMENT`/melee hex, `Secondary
Gadget`-tagged ↔ the second) validated cleanly against the invariant that
actually matters: a given numeric GameID always means the same real item,
full stop, regardless of which slot or operator it's seen under. Since
both slots feed the *same* flat `GAMEID_TO_GADGET_NAME` dict (order doesn't
matter to the comparator), it also doesn't matter whether the "Operator
vs Secondary" semantic label is even right — only that each GameID
resolves to its correct name, which the 0-conflict result confirms.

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
```

One new static data module, same provenance convention as
`weapon_names.py` (independently derived, external tables used for
confirmation only, module docstring records derivation method):

- `recparser/gadget_names.py` — `GAMEID_TO_GADGET_NAME: dict[int, str]`
  (197 entries), ported from `tools/research/derived_gadget_names.json`,
  same generation-and-verify pattern as `weapon_names.py`'s Task 1 in the
  prior plan.

## Decoding approach

Extends the existing `read_loadout_spawn` listener in `combat.py` — same
counter=494 SPAWN anchor, same 16-byte slot scan, same `off == 0` /
`off > 0` block-boundary convention already in place for `PrimaryWeapon`/
`SecondaryWeapon`. No new listener, no new signature registration, and the
existing `MeleeWeapon` boundary-break check (`if off > 0 and aux ==
MELEE_WEAPON_AUX: break`) is **untouched** — this slice never reads the
`off == 0` melee slot at all, since melee is out of scope entirely.

Add two more slot checks alongside the existing `PRIMARY_WEAPON_AUX`/
`SECONDARY_WEAPON_AUX` branches: `OPERATOR_GADGET_AUX` (`0x1DA32C08`) and
`SECONDARY_GADGET_AUX` (`0xAFB455D8`) each capture + resolve a GameID via
`gadget_names.GAMEID_TO_GADGET_NAME`; `REINFORCEMENT_AUX` (`0x9B559835`)
sets `has_reinforcement = True` — but note this is **not** a simple
presence flag, despite an earlier assumption to the contrary: the
`REINFORCEMENT_AUX` tag is present in every player's loadout block,
defenders and attackers alike (found the hard way, via a real-sample
integration test). The actual signal is the 8-byte value preceding the
tag — non-zero for a defender who placed a reinforcement, all-zero
otherwise — read with the same `int.from_bytes(..., "little")` pattern as
every other slot in this function. Unresolved gadget GameIDs resolve to
`None`, never a guess — same contract as the weapon-name decoder.

Player-identity pairing (post-parse zip against `st.header.players`) is
unchanged from the weapon-name decoder — this slice only adds fields to
the same `Loadout` records, it doesn't change how they're identified.

## Output schema

`round_to_dict`'s existing `loadouts` entries gain one new key, composed
from the granular fields (order doesn't matter to the comparator, but
matching r6data's own relative order for the fields we do emit keeps diffs
readable):

```json
"loadouts": [
  {"username": "Xquiset", "operator": "Ash",
   "primaryWeapon": "FMG-9", "secondaryWeapon": "Glaive-12",
   "gadgets": ["OperatorGadgetName", "SecondaryGadgetName", "REINFORCEMENT",
               "Glaive-12", "FMG-9"]}
]
```

`gadgets` omits `"REINFORCEMENT"` when `has_reinforcement` is `False`, and
omits any gadget slot whose GameID didn't resolve (`None`) — same additive,
never-guess contract as every other field in this decoder. Melee is never
included, in any form.

## Error handling

Unchanged from the weapon-name decoder's contract, extended to the two new
gadget slots:

- **Unresolved GameID** (operator gadget or secondary gadget): `None` for
  that field, omitted from the assembled `gadgets` list — expected, normal
  case (not every item in every season is in this table yet).
- **Count mismatch** (SPAWN records vs `st.header.players`): unchanged,
  still empties `loadouts` entirely in lenient mode / raises in strict
  mode — this slice doesn't touch that logic.
- **Malformed slot record**: unchanged, existing `StreamError`/`_errors`
  convention.

## Verification

Same r6data-scored gate as the weapon-name decoder (nothing suggests
r6data's gadget/loadout data is unreliable the way hits/positions are):
≥95% net agreement, zero unexplained, via
`eval/compare_r6data.py::compare_loadouts()` / `eval/run_eval_r6data.py`.

**Comparator change required**: `compare_loadouts()`'s gadgets check
(currently `sorted(ours) == sorted(ref)`) must strip any raw-hex leak
(`"0x"`-prefixed string) from the **reference** side before comparing.
This is r6data's own artifact for a slot it can't resolve (currently only
ever `MeleeWeapon`) — since this project has decided never to emit or
mirror that value in any form, the fair comparison is "does our resolved
gadget/operator-gadget/reinforcement/weapon data match r6data's resolved
data," excluding the one slot neither side meaningfully expresses the same
way. This is a one-line filter, not a per-round triage entry.

- **Unit tests**: synthetic byte fixtures extending the existing
  counter=494 SPAWN-block fixtures — `OperatorGadget`/`SecondaryGadget`/
  `Reinforcement` slots present and resolved; `Reinforcement` absent
  (attacker-shaped fixture, field stays `False`, omitted from output);
  unresolved gadget GameID → `None`, omitted; a fixture with a `MeleeWeapon`
  slot present confirms it's never captured or emitted (regression guard
  for the "descoped entirely" decision, not just an oversight).
- **Integration test**: against the real Border match sample (`skipif`
  absent), assert real gadget names for players already identified in the
  weapon-name decoder's integration test.
- **r6data-scored eval run**: full corpus, done-gate ≥95% net / zero
  unexplained. Expected residual gap (triaged, not chased): any gadget
  GameIDs added in seasons after this table is built (same shape as the 5
  unresolved weapon GameIDs already triaged).

## Testing & workflow

Same as prior phase-2 slices: TDD, subagent-driven, feature branch
(`phase-2-gadgets`), standing commit exception during plan execution, no
`.rec` bytes or decompressed streams committed.

## Out of scope (this slice)

- **Melee weapon / knife skin resolution** — permanently descoped per user
  decision (2026-07-16): cosmetic, player-chosen, not operator-determined,
  no gameplay-analysis value. Not mirrored (raw hex) or resolved (real
  name) in any form.
- `equipmentSwitches` (mid-round loadout changes) — not researched, not
  part of this schema slice.
- Root-causing the 9-vs-10 counter=494 count mismatch in
  `Match-2026-07-12_19-21-59-21844` (pre-existing, out of scope here too).
- Weapon-EID→player attribution for `shots` — unrelated problem, still
  open from prior sessions.
