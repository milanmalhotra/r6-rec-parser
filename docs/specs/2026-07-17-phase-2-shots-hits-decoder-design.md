# Phase 2 design — hits decoder v2: victim, damage, ms timing, shooter attribution (2026-07-17)

Productionizes the session-10 research finding (`docs/research/phase-2-findings.md`,
"session 10") into `recparser`. Closes GitHub issue #5 (productionization),
supersedes and closes issue #3 (the shipped `hit_number` field is superseded,
not patched). Issue #4 (weapon→player direct bridge for no-kill shooters) is
explicitly a documented fast-follow, not part of this slice.

## Why this replaces the existing hits decoder, not just extends it

The 2026-07-15 hit-sequence decoder (`recparser/combat.py::read_hits`,
`Hit.hit_number`) was built on a TLV field (`0x41B24805`) that session 10
found is most likely counting kill-feed re-broadcasts, not real bullets (see
issue #3 and the findings doc's regression flag). The new property-log
channel (`252676c9` victim-HP-after-hit signal) is a different, independently
verified signal that supersedes it entirely: real per-hit HP tracking,
millisecond timing, and — for the first time — shooter attribution. There is
no reason to keep both; `Hit`/`read_hits`/`hit_number` are deleted, not
deprecated alongside the new field.

## A genuinely different grammar, not more TLV parsing

Everything `combat.py` parses today (loadout slots, the old hit TLV chain) is
signature-anchored: `scan()` finds a fixed byte pattern, a listener parses
forward from that offset, dispatch is per-record. The session-10 channel is
different in kind — a **packet-framed property-update stream** covering the
entire event region (one packet every ~35ms: `[seq u32][len u32][00 00 00 00
04][innerlen u32][payload]`, payload = a sequence of `23`/`22`/`26`/`1e`-form
property updates, all little-endian). Hit/kill/ammo events are just specific
property hashes inside this general stream, not distinct record types. This
needs a full-stream walk (build a clock table, an identity chain, then
correlate three different property streams by millisecond timestamp) rather
than a per-signature listener callback — architecturally a new kind of
decoder for this project, not a bigger version of the old one.

## Module layout

Two new modules:

- **`recparser/proplog.py`** — the reusable, hit-independent primitive. Walks
  the event region's packet framing and yields property-update records
  (`23`-form full/new-entity, `22`-form continuation-on-current-entity,
  `26`-form indexed, `1e`-form handle-array) as a stream of
  `(offset, form, handle, prop_hash, type_byte, value)` tuples. Also owns the
  round-clock lookup (`1837466c`): builds an offset→ms table once, exposes
  binary-search `ms_at(offset)`. No combat-specific knowledge — if phase 3
  positions turn out to live in this same packet family, this module is where
  that support would go.
- **`recparser/hits.py`** — the hits/kills/attribution decoder built on
  `proplog.py`. Owns the identity chain, hit/kill/ammo extraction, and
  shooter attribution. Fully separate from `recparser/combat.py`, which keeps
  only the (unrelated, TLV-based) loadout decoder.

`recparser/combat.py` loses `Hit`, `HIT_NUMBER_HASH`, `KILL_INDICATOR`,
`read_hits`; keeps `Loadout`, `CombatState`, `read_loadout_spawn`, and the TLV
helper. `CombatState.hits: list[Hit]` now holds `hits.Hit` instances instead
of `combat.Hit`.

## Data model (`recparser/hits.py`)

```python
@dataclass
class Hit:
    victim: str
    time: str
    time_in_seconds: float
    hp_before: float | None
    hp_after: float
    max_hp: float | None
    damage: float | None
    headshot: bool
    is_kill: bool
    shooter: str | None
    shooter_unknown_reason: str | None  # set iff shooter is None
```

One entry per real hit (not per kill-feed rebroadcast) — includes kills
(`is_kill=True`), so this is a strict superset of the existing kill-feed
output, now with real per-bullet granularity for non-lethal hits.
`hp_before`/`max_hp`/`damage` are `None` only for the rare terminal-event
case the findings doc notes (0-HP event where the fraction alone can't
recover them). `shooter_unknown_reason` is one of two literal strings,
covering the two known gap shapes from session 10 (not a guess-avoidance
catch-all — any other unresolvable case is a bug to raise on, not silently
label):

- `"no_gunfire_correlated"` — no weapon's ammo-decrement burst brackets the
  hit's timestamp at all.
- `"no_kill_anchor"` — a weapon's burst does bracket the hit, but that
  weapon never appears in a kill anchor this round, so its owner is unknown.

No DBNO/life-state field this round — `e788f6a5`'s `2`-vs-`4` split on real
deaths is genuinely unresolved (only `3`=DBNO is solid), and emitting a
half-understood field risks exactly the silent-guess problem this project's
error contract exists to prevent. Fast-follow once decoded, same treatment
`gadgets` got relative to `loadouts`.

**Headshot correction (caught during plan-writing, not part of the original
session-10 research).** The new HP-tracking channel has no confirmed
headshot signal of its own — session 10 only decoded headshot as part of the
*existing*, kill-feed-only record. The channel's undecoded `99fc61d9`
auxiliary byte was never confirmed to mean headshot and is not used for
this. `headshot` stays a plain (non-nullable) `bool`, resolved two ways: for
`is_kill=True` hits, from the existing kill-feed flag at that kill's
anchor; for every non-kill hit, `False` — not a guess, but a real fact of
Siege's game design (a headshot is always lethal, so a hit that didn't
result in a kill cannot have been a headshot).

## Algorithm

All of the following operates on the full decompressed `stream`, not a
per-signature scan hit — a new call site in `round.py::parse_round`, not a
`PATTERNS` entry.

1. **Clock table** (`proplog.py`): scan `1837466c` (`23`-form anchors +
   `22`-form continuations), build offset→ms lookup, same binary-search shape
   as the research scratch tools.
2. **Identity chain** (`hits.py`): walk player records (`2207949bdc`,
   already known) → profile-UUID record (`8a509bd0`, owned by the
   *preceding* player record in stream order) → tracker handle (`4154dcc4`
   pointer target). Produces `tracker_handle → username`.
3. **Hit events**: scan `252676c9` (`23`-form only), walk following `22`-form
   continuations for `08bf9dfb`/`dd7b52c9` (HP fractions) to recover
   `max_hp`/`hp_before`/`damage`. Resolve `victim` via step 2's map.
4. **Kill anchors**: scan `1cd2b19d`, pull shooter/victim name strings from
   the same packet's co-located string properties (`d9133cba`/`ac190f70`).
   These anchors exist **only** to give the weapon→shooter map (step 6)
   millisecond precision — `is_kill`/`headshot` themselves come from step 8
   below, not from this property.
5. **Ammo bursts**: scan `77ca96de` (`23`-form), group by weapon-entity
   handle; split into bursts on any gap > 2500ms (matches the research
   scratch tool's heuristic — same magazine-refill/re-engagement gap size
   used there).
6. **Weapon→shooter map**: for each kill anchor, find the weapon-entity burst
   that brackets the kill's ms (±100ms tolerance, per session 10's validated
   tolerance) → map that weapon entity to the kill's shooter.
7. **Shooter attribution**: for every hit, find the weapon-entity burst
   bracketing the hit's ms. No bracketing weapon → `no_gunfire_correlated`.
   Bracketing weapon not in the map from step 6 → `no_kill_anchor`. Otherwise
   → the mapped shooter.
8. **`is_kill`/`headshot` (not from the new channel at all)**: the existing,
   already-reliable `match_feedback` list (built by `events.py`'s
   `read_match_feedback`, deduped to exactly one entry per real kill) is the
   source of truth for both. `is_kill = hp_after == 0 AND (shooter, victim)
   matches a `type=="Kill"` entry in `match_feedback``; `headshot` is that
   matched entry's own `headshot` flag when `is_kill`, else `False` (see the
   headshot-correction note above). This is simpler and more reliable than
   inventing a new byte-level guess for either field, and Siege has no
   in-round respawns, so a `(shooter, victim)` pair is safe to treat as
   unique — **known narrow exception**: if the *same* shooter both DBNOs and
   later personally finishes the *same* victim in one round, both `hp_after
   == 0` events share that pair and both would currently read `is_kill=True`;
   not found in any of the 3 validated matches, treated as an accepted
   limitation rather than engineered around blind.

## Integration point

`round.py::parse_round` gains a direct call (not a `PATTERNS` entry, since
this isn't signature-scan dispatch), placed after the existing
`scan()`/listener loop — needs `st.match_feedback` already populated (for
step 8's `is_kill`/`headshot` correlation) — and before `derive_round_outcome`:

```python
st.combat.hits = read_hits(stream, st.match_feedback, strict, errors)
```

`derive_kill_flags` (round.py:55, currently groups by `(shooter, victim)` and
marks the max-`hit_number` entry) is deleted — `is_kill` is now set directly
during decoding (algorithm step 8), not derived afterward.

**Note:** `hp_after == 0` alone is NOT sufficient for `is_kill` — Calypso R03
(session 10) shows a real DBNO-then-revive where the tracker hits 0 and later
recovers to 20, without a kill happening. Per step 8, `is_kill` requires BOTH
`hp_after == 0` AND the resolved `(shooter, victim)` pair matching a real
`Kill` entry in `match_feedback` — a DBNO-only zero-out has no corresponding
`match_feedback` entry and stays `is_kill=False`.

## Output schema

`round_to_dict` (`serialize.py`) — `"hits"` key stays, shape changes
(additive-only relative to phase-1 keys; phase-1 comparator reads specific
keys, so this can't regress that eval):

```json
"hits": [
  {"shooter": "ItzzSpencee", "victim": "alvaggs.", "timeSecs": 77.967,
   "hpBefore": 100.0, "hpAfter": 76.0, "maxHp": 100.0, "damage": 24.0,
   "headshot": false, "isKill": false, "shooterUnknownReason": null},
  {"shooter": null, "victim": "Xquiset", "timeSecs": 97.08,
   "hpBefore": null, "hpAfter": null, "maxHp": null, "damage": 23.0,
   "headshot": false, "isKill": false, "shooterUnknownReason": "no_gunfire_correlated"}
]
```

## Error handling

Same lenient/strict contract as the rest of the project, applied per-hit
(finer-grained than `derive_loadout_attribution`'s whole-list contract,
since hits are independent events rather than a fixed 1:1 correspondence): a
hit whose victim tracker handle doesn't resolve to any known player (an
unexpected condition — everything validated so far is a real player hit)
raises `StreamError` with that hit's byte offset in strict mode; in lenient
mode it's recorded as a `{"listener": "hits", ...}` entry in the round's
`_errors` and that one hit is excluded, while every other hit in the round is
still returned. `ClockTable` construction failing entirely (no clock signal
found at all) is an unconditional hard failure — there's nothing decodable
without it, not a per-item case.

Unresolved *shooter* attribution is **not** an error — it's the scoped,
documented `shooter_unknown_reason` output, per the two known gap shapes
from session 10. A third, *unexpected* shape of gap (something that isn't
either known reason) is still just `shooter=None` with the closest-fitting
reason; nothing here needs a third label invented ad hoc.

## Testing

- **Unit tests**: synthetic packet-stream bytes for `proplog.py` (framing,
  each property form, truncated-packet edge cases) and for `hits.py`'s logic
  in isolation — clock lookup, identity-chain resolution (including the
  "owned by preceding player record" ordering rule), burst grouping and the
  2500ms split, bracketing tolerance edge cases (exactly at ±100ms, just
  outside), both `shooter_unknown_reason` shapes, the terminal-event
  `max_hp`-unrecoverable case, and a DBNO-then-revive `hp_after == 0` event
  with no matching kill anchor staying `is_kill=False`.
- **Integration tests**: replay the 3 real matches from session 10's research
  (Calypso R01, Tower R01, Border R01 — `skipif` absent, matching existing
  convention). Assert exact HP sequences, damage, timing, and shooter
  attribution for every hit/kill in each round, including the two known real
  gaps (Tower's ungunfired 23-dmg hit on Xquiset, and the unattributed kill
  on `ELiTENINJA00989`) surfacing with the correct reason codes rather than a
  guess.
- **Before locking exact assertion values**: re-watch the relevant footage to
  reconfirm the specific numbers going into the integration test, rather than
  transcribing them from the research doc's session-10 write-up as-is — that
  write-up is a research summary, not a verified test fixture. This is the
  actual ground-truth step for this plan, same standing practice as sessions
  2 and 5.
- **`compare_hits()` in `eval/compare_r6data.py`**: stays un-wired (already
  noted as meaningless per `r6data-hits-incomplete` — r6data fabricates
  damage/isDBNO and misses most real kills). No change needed here beyond
  what the 2026-07-15 spec already flagged.

## Out of scope (this slice)

- Issue #4 (weapon→player direct bridge, raising shooter coverage above the
  kill-anchored ceiling) — documented fast-follow, tracked separately.
- `e788f6a5` DBNO/life-state field — unresolved 2-vs-4 split, descoped.
- Shots (bullet-fired events distinct from hits) — separate, still-open
  research thread from session 7, not part of this slice.
- Phase 3 positions, even though `proplog.py`'s packet-framing walker may end
  up being reusable there — no position-specific code goes in this slice.

## Workflow

Brainstorm (this doc) → plan → subagent-driven TDD on branch `phase-2-shots`
(already created). No `.rec` bytes or decompressed streams committed, per
standing project rule. This closes the shots-productionization milestone
(issue #5) and issue #3; update `CHANGELOG.md` and the roadmap status column
when it ships, per `CLAUDE.md`.
