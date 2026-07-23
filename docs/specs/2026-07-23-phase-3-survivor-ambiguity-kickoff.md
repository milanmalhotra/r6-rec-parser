# Phase 3 — Survivor Ambiguity (#12.3): Research Kickoff

**Date:** 2026-07-23
**Branch:** `phase-3-survivor-ambiguity-kickoff` (pushed to origin, not
merged, no PR open) — not on `master`.
**Status:** Byte-hunt run same day — outcome: **failure** for the
weapon-owner cross-link lead specifically (direct equality, 16-byte
proximity, and byte[1]-clustering all falsified against ground truth).
#12.3 stays open. Full writeup: `docs/research/phase-3-findings.md` session
12. Team-side needle (10/60, no new RE) remains available separately.

## What this doc is

This is a **research protocol**, not a decoder spec, following the same pattern
as the pitch kickoff (`docs/specs/2026-07-22-phase-3-pitch-research-kickoff.md`)
and the original positions kickoff. Issue #12 item 3 (survivor-ambiguity —
multiple surviving anonymized players indistinguishable in `attribute_pawns`)
was left open at the end of the #11/#12 hardening session
([[issue-11-12-hardening-shipped]]) with the note "needs a new signal
(spawn-side/team inference)". This doc scopes that follow-up, sizes it against
the local corpus before any code is written, and ends when either a usable
signal is found and validated, or the research stalls and gets written up as a
partial/failed result — same accepted-outcomes framing as prior phase-3 kickoffs.

**What happens next, depending on outcome:**
- **Signal found and validated** → triggers a fresh brainstorm → spec → plan →
  subagent-TDD cycle to productionize into `recparser/positions.py`
  (`attribute_pawns`), same as #11/#12's mechanical needles were.
- **Research stalls** → documented in `docs/research/phase-3-findings.md` as a
  new session, #12.3 stays open, nothing else blocked.

## Prior art already in hand

- **The problem, quantified.** A corpus-wide diagnostic
  (`tools/research/scratch_issue12_3_diag.py`, read-only, monkeypatches
  `attribute_pawns` across a full `parse_match` sweep of the local 49-folder
  corpus) measured the shape of the gap directly, before proposing a fix:
  - 183 rounds captured; **60 have ≥2 unbound roster entries** (the
    survivor-ambiguity condition) — group sizes: 34 rounds with exactly 2
    unbound, 16 with 3, 6 with 4, 2 with 5, 1 with 7, 1 with 8.
  - **Team-side alone (`header.players[i].team_index`, already decoded, no
    new RE needed) would fully resolve only 10 of the 60** — the other **50
    have ≥2 unbound survivors on the same team**, where knowing the side
    doesn't discriminate between them at all. Team-side is a real but minor
    win; it is not the main lever and is not this doc's focus (a cheap
    follow-up can layer it in separately, independent of this doc's outcome).
- **A second, independent identity path already exists in the shipped
  decoder, not yet connected to position attribution.**
  `recparser/proplog.py`'s `build_weapon_shooter_map` (built for `hits.py`,
  reused by `shots.py`, phase 2) resolves a **weapon entity handle → shooter
  username** for any weapon that scored at least one kill this round: it
  brackets each kill-feed anchor's timestamp (`extract_kill_anchors`) against
  ammo-burst activity per weapon entity (`extract_ammo_bursts`), keyed by the
  weapon's own entity handle — a byte-level identity completely separate from
  `recparser/movement.py`'s `classify_handles` census, which finds *pawn*
  (character) handles (the `b0xx` position-tag family) for `positions.py`'s
  attribution. **These two handle families have never been cross-linked.**
  If a per-round record exists binding a weapon entity to its owning
  pawn/character entity (e.g. an equip/holster/ownership record — not yet
  looked for), it would let a resolved weapon-shooter username bind directly
  to a movement pawn handle, independent of death-time or any binding needle
  tried so far.
- **Known scope limit of this lead, stated up front:** `weapon_to_shooter`
  only resolves shooters for weapons that **scored a kill this round**. It
  says nothing about a survivor who fired but never killed anyone. This signal
  will not close all 50 same-team collisions even if fully validated — the
  corpus sweep below (step 3) measures the realistic ceiling before any
  productionization decision is made.

## Ground-truth data available

- **The local 49-folder corpus** (`eval/roots.local.json` roots) — real
  matches, mostly anonymized rosters, already the basis for the 60-round
  ambiguity count above. Good for measuring yield at scale; anonymized
  usernames mean it can't independently confirm a weapon-owner link is
  *correct*, only that it's *consistent* (agrees with existing bindings where
  they exist).
- **`docs/border-multiplayer-match-breakdown.md`** — round-by-round ground
  truth for a real multiplayer match with two known real usernames
  (`YabaDabaDoo4663`, `GreasyJam`), operators, and timestamped in-round
  actions (weapon fire windows, gadget use). Located and confirmed against
  the doc: `MatchReplay\Match-2026-07-19_17-09-26-5760\`, both rounds present
  (`-R01.rec`, `-R02.rec`). Parsed roster matches the doc exactly — R01:
  `GreasyJam`/Lesion (team 1) vs. `YabaDabaDoo4663`/Thermite; R02:
  `YabaDabaDoo4663`/Mira vs. `GreasyJam`/Osa (team 1). **This is a 1v1 custom
  match — only 2 players in the roster, no survivor-ambiguity condition of
  its own** (both players are already known/named, nothing to disambiguate).
  It's useful for step 4 (confirming a derived weapon-owner binding is
  *correct* on a fully-known case), not for measuring ambiguity-resolution
  yield — that measurement stays scoped to the anonymized 49-folder corpus
  (step 3).

## Research methodology (order of operations)

Same correlate-and-falsify discipline as every other decoder in this project:
size the yield ceiling first, then look for the byte-level link, never
implement before both are done.

1. **Confirm or locate `border-multiplayer-match-breakdown.md`'s Round 2
   `.rec`.** If it can't be found or re-recorded quickly, proceed on R01 alone
   plus the anonymized corpus — not a blocker for steps 2–4.
2. **Look for a weapon-entity → pawn-entity ownership record.** Structural
   scan near existing loadout/equip records (`recparser/combat.py`'s loadout
   decode already resolves *which gadget/weapon a player carries*, per
   roster entry — check whether that decode path, or a neighboring record,
   already carries or sits adjacent to an entity handle that also appears in
   `movement.py`'s pawn census). Candidate techniques: co-occurrence scan
   (does a weapon entity handle appear within a short byte window of a known
   pawn handle, analogous to `positions.py`'s existing `needle_binds_pawn`
   proximity check?), or a dedicated equip/spawn record if one surfaces.
3. **If a candidate link is found, measure its yield against the 49-folder
   corpus before writing any production code:** for each of the 60
   already-identified ambiguous rounds, would a resolved
   weapon-shooter-username → pawn-handle link cleanly bind ≥1 additional
   currently-unbound survivor? Extend
   `tools/research/scratch_issue12_3_diag.py` (or a new sibling script) to
   report this count directly, same pattern as the #11/#12 diagnostic sized
   +1/+53 before implementation.
4. **Validate correctness on the named-player match** (step 1's recording):
   does the derived binding match the known `YabaDabaDoo`/`GreasyJam`
   ground truth for at least one round?
5. **If no link is found, or yield is negligible (single-digit rounds):**
   document what was tried/falsified in `docs/research/phase-3-findings.md`
   as a new session — accepted partial/failed outcome. The cheap team-side
   needle (10/60, no new RE) remains available as a separate, smaller
   follow-up regardless of this lead's outcome.

## Success criteria / done-gate

- **Success:** a weapon-entity → pawn-entity link is found, cross-links
  cleanly to at least one already-resolved `weapon_to_shooter` entry per
  round it applies to, resolves a non-trivial share of the 50 same-team
  collision rounds (measured, not guessed, per step 3), and is validated
  against the named-player ground-truth match (step 4). Triggers a fresh
  brainstorm → spec → plan → subagent-TDD cycle to productionize into
  `attribute_pawns`.
- **Partial success:** a link is found and validated but resolves only a
  small number of rounds (e.g. single digits) — still worth shipping as an
  incremental needle (same bar #12.1's +1 met), scoped down, documented
  plainly as a minor win rather than a full close of #12.3.
- **Failure:** no weapon-entity/pawn-entity link is found after a reasonable
  structural search — documented in `docs/research/phase-3-findings.md` as a
  new session, #12.3 stays open, nothing else blocked. The team-side needle
  (10/60) remains available as a separate, already-quantified fallback
  regardless.
- **This doc itself is done** now that the corpus-wide ambiguity shape is
  measured and the candidate signal is scoped. The actual byte-hunt is the
  next research session, not part of this doc's scope.
