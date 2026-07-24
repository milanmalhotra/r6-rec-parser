# Loadout attribution fix (issue #18) — design

Date: 2026-07-23
Branch: `issue-18-loadout-attribution`
Status: approved, pending implementation plan

## Scope

Fixes `derive_loadout_attribution()` in `recparser/round.py:67-77`, which
currently pairs `st.combat.loadouts` (stream-chronological order of
`counter==494` loadout-spawn records) with `st.header.players` via a plain
positional `zip()`. That assumes both lists share one ordering; they don't
(`docs/research/phase-2-findings.md`, session 12) — `st.header.players` is
two different sources concatenated (header-block pre-population + live
stream-scan appends), while `st.combat.loadouts` is purely spawn-event
chronological order. Confirmed to scramble attribution across the majority
of the local corpus (58/69 rounds showed at least one contradiction in a
prior spot-check), and confirmed to be a bug shared with r6data's own
reference data (so the existing loadout eval never caught it).

Out of scope: re-deriving weapon/gadget *name* resolution (already correct
and unaffected — this bug is purely about which *username* a correctly-
decoded weapon/gadget block gets attached to).

## The key insight

Each raw loadout block already carries its own `operator_gadget` field
(AUX `0x1DA32C08` in `combat.py`) — structurally distinct from
`secondary_gadget` (AUX `0xAFB455D8`, the shared/common pool: Bulletproof
Camera, Frag Grenade, Barbed Wire, etc.). By Siege's own game design, each
operator's `operator_gadget` slot is unique to them — no two operators
share one. So instead of trusting stream position, each block can identify
*which operator it actually belongs to* directly, then get paired with
whichever `header.players[i]` was declared that operator (header-level
operator assignment is phase-1 code, already validated, untouched by this
bug).

## Deriving the operator→gadget table

No hand-typed domain knowledge (proven unreliable — an earlier hand-built
~50-operator table produced false positives from misremembered gadget name
strings). Instead, derived purely from cross-round data:

- Parsed every `.rec` file across all three `eval/roots.local.json` roots
  (183 files, 135 usable rounds with exactly 10 players and 10 decoded
  gadget blocks).
- For each operator, tallied how often each `operator_gadget` GameID
  co-occurs in a round they're declared to play (`header.players[i].operator`
  — untouched by this bug).
- Kept `operator → gid` only where one candidate dominates: `frac ≥ 0.7`
  (present in ≥70% of that operator's rounds) **and** `margin ≥ 2` (beats
  the next-most-common candidate by at least 2 occurrences).
- Result: **56 operator ids clear the bar, zero GID collisions** (no two
  confirmed entries ever share a gadget id) — a strong internal-consistency
  proof. One of the 56, operator id `444310693746`, is r6data's known
  anonymized "Solid Snake" placeholder (already a documented table gap in
  `recparser/ids.py`'s `OPERATORS`, unrelated to this fix) — not a stable
  single real operator across matches, so it's excluded from the *shipped*
  table even though it happened to clear the statistical bar. **Shipped
  table: 55 real, named operators.**

A more aggressive variant (propagating via per-round elimination — "if 9 of
10 operators are already known, the 10th's gadget is whatever's left over")
pushed coverage to 69 but **introduced a real collision** (Hibana and Kali
both converged to the same GID) and several confirmed-wrong entries for
operators with no unique gadget at all (Sentry, Striker — see below) that
the propagation incorrectly treated as resolvable. Rejected: the extra
coverage isn't worth trusting an unvalidated cascade. Ship the
directly-voted table only (minus the anonymized-placeholder id, see above).

**Real per-round noise exists and won't fully go away with more data:**
even restricted to rounds where every player's operator clears the
direct-vote bar (all 56, including the placeholder id, for this specific
check — it doesn't affect the count since the noise measurement is about
the derivation's reliability, not the shipped table's composition), 19/56
checkable rounds (34%) show at least one block that doesn't match its
expected GID (occasional bad block decode, edge cases — not one dominant
bad table entry; spread thin across many different operators). This means
the runtime algorithm must tolerate **partial** resolution per round —
never force a full match, never guess when a block doesn't cleanly resolve.

**Sentry/Striker (defense/offense split of the old Recruit) have no unique
gadget** — confirmed by the derivation (both show flat, near-random vote
distributions, exactly as expected for a flexible-loadout operator) and by
the project owner directly. Per the owner's guidance: when exactly these
two operators are the only ones left unresolved in a round, disambiguate by
generic secondary-gadget content — if a leftover block's `secondary_gadget`
is one of `{BARBED WIRE, BULLETPROOF CAMERA, DEPLOYABLE SHIELD,
OBSERVATION BLOCKER, IMPACT GRENADE, NITRO CELL, PROXIMITY ALARM}` (defender
generic pool), it's Sentry's; assign the other block to Striker. Cross-check
against `header.teams[header.players[i].team_index].role` (Sentry's team
must be Defense, Striker's Attack) — if the generic-gadget signal and the
team-role signal disagree, don't guess; fail loud instead.

## Algorithm (`derive_loadout_attribution`, rewritten)

```python
def derive_loadout_attribution(st: RoundState) -> None:
    loadouts = st.combat.loadouts        # already has .operator_gadget_gid decoded
    players = st.header.players
    unmatched_loadouts = list(loadouts)
    unmatched_players = list(range(len(players)))
    errors = []

    # Pass 1: exact GID match against the static table
    for i in list(unmatched_players):
        expected_gid = OPERATOR_GADGET_IDS.get(players[i].operator)
        if expected_gid is None:
            continue
        matches = [lo for lo in unmatched_loadouts
                   if lo.operator_gadget_gid == expected_gid]
        if len(matches) == 1:
            matches[0].username = players[i].username
            matches[0].operator = players[i].operator
            unmatched_loadouts.remove(matches[0])
            unmatched_players.remove(i)
        # 0 or >1 matches: leave both unmatched, do not guess

    # Pass 2: single-leftover elimination (safe - only one option remains)
    if len(unmatched_players) == 1 and len(unmatched_loadouts) == 1:
        i = unmatched_players[0]
        lo = unmatched_loadouts[0]
        lo.username, lo.operator = players[i].username, players[i].operator
        unmatched_players.clear(); unmatched_loadouts.clear()

    # Pass 3: Sentry/Striker generic-gadget + team-role heuristic
    elif len(unmatched_players) == 2 and len(unmatched_loadouts) == 2:
        _try_resolve_sentry_striker(players, unmatched_players,
                                    unmatched_loadouts, errors)

    # Anything left: honest per-player error, never a silent guess
    for i in unmatched_players:
        errors.append({"listener": "loadout_attribution", "offset": None,
                       "error": f"could not attribute loadout for "
                                f"{players[i].username!r}"})
    st.combat.loadouts = [lo for lo in loadouts if lo.username]
```

(Names/exact signatures to be finalized in the implementation plan — this
is the algorithm shape, not final code.)

### Requires: `operator_gadget` GID exposed on `Loadout`

`combat.py`'s `read_loadout_spawn` currently discards the raw GameID once
it resolves a name (`lo.operator_gadget = GAMEID_TO_GADGET_NAME.get(gid)`).
`Loadout` needs a new field, `operator_gadget_gid: int | None`, set
alongside the existing name resolution, so the attribution pass can match
on the numeric id (names alone are ambiguous/lossy for this purpose — see
the `(DENARI)` disambiguation suffix already in `gadget_names.py`, a sign
names collide across unrelated GameIDs sometimes).

### New static data file: `recparser/operator_gadget_ids.py`

Same pattern as `recparser/ids.py`'s `OPERATORS` table — `operator_id ->
gadget GameID`, 55 entries, with a name comment per line (from `ids.py`'s
own `OPERATORS` table) for readability. Docstring cites this design doc and
notes the derivation method (cross-round majority vote, not literature/
memory) so a future session knows how to extend it safely.

### Not covered by the static table

21 operator ids seen in the local corpus aren't in the shipped table: 20
that don't have enough data (or, for Sentry/Striker, never will via this
signal) to reach the confidence bar, plus the excluded anonymized-placeholder
id. These fall through to the existing single-leftover elimination / honest
per-player error path — the table is expected to grow incrementally over
time (same pattern as `weapon_names.py`/`gadget_names.py`'s known-gap
tables), not to be complete at ship time.

## Testing

- `tests/test_combat.py`: `read_loadout_spawn` sets
  `Loadout.operator_gadget_gid` from the raw bytes (not just the resolved
  name).
- `tests/test_round.py`: synthetic multi-player fixtures for
  `derive_loadout_attribution` covering: (a) clean table-match case — all
  players resolve correctly even when `st.combat.loadouts`' stream order
  doesn't match `st.header.players`' order (the actual bug shape); (b) an
  unknown-operator player falls through to single-leftover elimination when
  they're the only unresolved one; (c) two leftover players with the
  Sentry/Striker generic-gadget signal resolve correctly; (d) two leftover
  players where the gadget signal and team-role signal disagree produce a
  per-player error, not a guess; (e) 3+ unresolved leftovers all produce
  individual errors and are excluded from `loadouts[]`, not force-matched.
- Full eval re-run (`eval/run_eval_r6data.py`, loadouts section) after
  implementation — note the eval's own reference data shares this bug for
  some rounds (session 12 finding), so a genuinely-fixed round may show as
  a *new* "unexplained" mismatch against r6data's still-wrong reference;
  triage those explicitly as `r6data-bug` in `eval/mismatch-triage.json`
  rather than treating them as regressions.

## Error-handling contract

Strictly additive to the "never guess silently" rule. Every pairing this
algorithm makes is either (a) an exact, unambiguous GID match against
real vote-derived data, (b) a true last-one-left elimination (mathematically
forced, not a guess), or (c) the explicitly-scoped Sentry/Striker signal —
and anything that doesn't cleanly resolve produces a per-player `_errors`
entry and is dropped from `loadouts[]`, exactly matching how `hits`/`shots`/
`positions` already degrade in lenient mode. This is a strict improvement
over the current behavior (which silently mis-attributes 100% of a round
when the header-block/live-append split doesn't match spawn order) even
though some players in some rounds will now show as honestly unresolved
instead of confidently wrong.
