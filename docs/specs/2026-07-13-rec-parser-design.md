# r6-rec-parser — Design

**Date:** 2026-07-13
**Status:** Approved (design), not yet planned/implemented

## Problem

All of Siege Coach's replay-derived data (kill feed, shot accuracy, engagements,
coaching signals) comes from the r6data match-replay upload endpoint, which has a
**lifetime cap of ~50 match uploads**. Beyond the quota, two data-quality problems
were verified empirically:

- **Positions are wrong.** Every event position from r6data's `parser-v1.0.0` is
  4–12 meters off (verified 2026-07-12 against a calibrated Border blueprint
  overlay; Siege Coach issue #55). Their position decoding is demonstrably broken.
- **Data is incomplete.** Fields arrive empty or unpopulated in places, and the
  parser is proprietary — no way to inspect, fix, or extend it.

This project reverse-engineers the `.rec` replay format directly so match data
comes from local files: no quota, inspectable, fixable.

**This is a standalone project.** Siege Coach is its first consumer (via a later
integration phase) but this repo has zero dependencies on Siege Coach code.

## Prior art (what's known about the format)

- **[r6-dissect](https://github.com/redraskal/r6-dissect)** (MIT, Go) is the only
  mature open-source `.rec` parser. It decodes the container (magic header +
  zstd-compressed record stream) and the known event types: match/round header,
  players + operators + teams, kill feed (killer, victim, headshot, time), round
  outcomes. It does **not** decode shots/hits or player positions. Its source is
  this project's format documentation; it gets MIT attribution in the README.
  Siege Coach's 2026-07-04 spike: stock v0.24.0 panics on 24/30 current-season
  matches (stale operator table); a one-line patch (unknown operator → sentinel
  instead of panic) fixes ~29/30.
- **r6data's proprietary parser** proves shot-level data exists in the file: its
  `analysis.hits` array carries per-shot timestamps, damage, hp-after, DBNO/kill
  flags, shooter/victim indices, and (broken) positions. Nobody has published how
  to decode these records.
- **Player positions/movement** have not been correctly decoded by anyone.

Difficulty tiers follow directly: **tier 1** (header/kill feed) is a port of known
work; **tier 2** (shots/hits) is reverse engineering with an answer key; **tier 3**
(positions) is novel research even r6data hasn't gotten right.

## Goals

1. Parse `.rec` files locally into versioned JSON, phased: known format first,
   then shots/hits, then positions.
2. Every phase ends with a **measured accuracy score** against ground truth
   (eval-first, tracked in CHANGELOG per version — same discipline as Siege Coach).
3. Phase 1 alone achieves quota independence for Siege Coach.
4. Correct positions (tier 3) unblock Siege Coach's engagement-map feature (#55).

## Non-goals

- No support for historical game versions; current-season files only, with drift
  detection (see Error handling) rather than backward compatibility.
- No live/streaming parsing; files on disk only.
- No Siege Coach code changes until phase 4 (which gets its own spec in that repo).
- Supersedes Siege Coach's approved-but-unbuilt `hybrid-replay-ingestion` design
  (the patched-r6-dissect-exe integration); that design will not be built.

## Project shape

- **Repo:** `r6-rec-parser`, standalone, public on GitHub (`milanmalhotra`).
- **Language:** Python. Rationale: tiers 2–3 are iterative binary exploration where
  Python's iteration speed wins; it's the author's stack; Siege Coach imports it
  directly. Cost accepted: tier 1 is slower than forking r6-dissect's Go.
- **Library:** `parse_match(folder: Path, strict: bool = True) -> dict`.
- **CLI:** `python -m recparser "Match-.../" -o match.json` — same dict as JSON.
- **Output:** versioned JSON (`parserVersion`), schema starts at the r6-dissect
  shape (header, players, kill feed, outcomes) and grows toward
  `_replay_response.json` parity as phases land.

## Architecture

The `.rec` format (per r6-dissect): a plaintext magic header, then a
zstd-compressed stream of variable-length binary records. Most record types are
unknown; the architecture makes the unknown visible instead of skipping it silently.

```
.rec file
  → container.py     magic/header check, zstd decompression, version fields
  → stream.py        byte-reader primitives (ints, floats, strings, the
                     property/string-table system r6-dissect documents)
  → records.py       walks the stream, splits it into records, dispatches
      → decoders/    one module per known record type (killfeed, players,
                     round outcome, match header, ...)
      → census.py    every record NOT decoded: type signature, count, size,
                     file offsets — the treasure map for phases 2–3
  → model.py         assembles decoded events into one normalized match dict
  → cli.py           JSON out
```

`tools/` holds the reverse-engineering workbench (hexdump differs, census
reports, controlled-experiment analysis scripts) — messy by nature, explicitly
not part of the shipped package.

## Phased roadmap

| Phase | Deliverable | Success criterion |
|---|---|---|
| **0 — Open the container** | Header parse + zstd stream walk + census report over all ~31 local matches (30 match folders + the saved Border match) | Walks every round of every match without crashing; census lists all record types with counts/sizes |
| **1 — Port the known format** | JSON output: header, players, operators, teams, kill feed (+headshot, time), outcomes. Differential eval harness | Scored field-by-field parity vs patched r6-dissect reference JSONs across all local matches. **Quota-independence milestone** |
| **2 — Crack shots/hits** | `hits`-equivalent output (timestamp, damage, shooter, victim, DBNO/kill flags) + per-player weapon per round | Scored vs r6data's stored `hits` arrays for uploaded matches (positions excluded — theirs are wrong); weapons vs r6data `weapons`/`loadouts` |
| **3 — Positions** | Kill/death (and ideally movement) positions | Within ~1 m of known locations, validated via controlled recordings + the calibrated Border blueprint overlay (vs r6data's 4–12 m errors) |
| **4 — Siege Coach integration** | Siege Coach consumes the parser; `hybrid-replay-ingestion` formally superseded; #55 unblocked | Own brainstorm/spec in the Siege Coach repo |

Phase 3 is genuine research and can fail or land partially (e.g. positions only at
kill events, not continuous movement). The phasing means phases 0–2 pay off
regardless.

## Data-point backlog (triaged 2026-07-13, post-phase-1)

Full inventory of what is provably in the `.rec` stream, cross-referenced from
r6-dissect's decoders and r6data's stored `analysis` response (the Siege Coach
fixture `_replay_response.json`) after phase 1 shipped at 100% parity. Each
phase's brainstorm scopes from this menu; anything extracted must join the
scored eval like everything else.

**Shipped (phases 0–1):** header/match context, teams + outcomes, players
(operator, spawn, profile), kill feed (killer/victim/headshot/clock time),
defuser events, operator swaps, signature census.

**Claimed — phase 1 follow-up (port, not research; scoreboard signatures
`EC DA 4F 80`, `4D 73 7F 9E`, `1C D2 B1 9D` already documented by r6-dissect):**
per-player per-round score, kills, died, **assists** (nowhere else available),
headshot count/%, 1vX clutch flag; match-level rollups.

**Claimed — phase 2 (research vs r6data `hits`/`shots` ground truth):**
- hits: shooter, victim, shot time + hit time, damage, HP-after, isKill,
  **isDBNO**, headshot
- shots: every trigger pull (shooter, time, seq, aim yaw/pitch) — misses
  included (fixture: 362 shots vs 6 hits in one round)
- **weapons: what weapon each player used per round** (r6data surfaces
  `weapons`/`loadouts`/`equipmentSwitches`; needed for weapon-level coaching
  stats and to attribute shots/hits to a gun)

**Claimed — phase 3:** kill/death positions → movement traces (x/y/z), aim
direction; ~1 m accuracy via controlled recordings.

**Unclaimed — confirmed present in the stream, no phase owns them yet
(triage into phase 2/3 brainstorms as they come up):**
- Revive events / DBNO pickups (pairs with phase 2's isDBNO)
- Trades (derivable from kill feed timestamps — analysis-side, no new decoding)
- Health updates over time (damage timelines)
- Reinforcements + destruction events (wall/hatch play)
- Drone events (intel play)
- Timer phases (prep vs action; we already decode 215 clock ticks/round)
- Room-level location strings — the spawn signature (`AF 98 99 CA`) fires
  ~739×/round in the census, almost certainly the "2F Yellow Corridor"-style
  location updates r6data surfaces; a candidate room-level position system
  and phase-3 stepping stone that needs no float-coordinate cracking
- Death timings, score updates, spectator periods, camera frames (low value,
  confirmed present)

## Ground truth & eval harness

Three sources, one per tier:

1. **Patched r6-dissect binary (phases 0–1).** Built once from source with the
   one-line panic fix (Go toolchain installed only for this; it is a ground-truth
   *generator*, never a runtime dependency). Reference JSONs for all local matches
   are committed (they're small). `eval/compare.py` scores our output against them
   field-by-field; score tracked in CHANGELOG per version.
2. **r6data stored responses (phase 2).** The Siege Coach fixture
   (`_replay_response.json`), the Border match's response, and any other full
   responses retrievable for previously uploaded matches — the only source
   anywhere for shot-level expectations. Position fields are excluded from
   scoring (known-wrong).
3. **Controlled recordings (phase 3).** Scripted custom games where the answer is
   known before the file is opened (e.g. "stood at the armory doorway for 30 s,
   fired exactly 10 shots"). Each experiment gets a written protocol, and its
   expected facts are recorded **before** parsing.

## Error handling

A parser's cardinal sin is silently guessing — plausible-looking garbage is
exactly r6data's positions bug. Rules:

- **Strict by default (dev):** a decoder hitting bytes it doesn't understand
  raises with the file offset.
- **Lenient mode (consumers):** `strict=False` isolates failures per-round and
  per-record-type; partial output carries an explicit `"errors"` list, never a
  crash. This is what Siege Coach will call (matching its never-raise contract).
- **Unknown ≠ error:** unknown record types are normal (most of the file) and go
  to the census, not the error list.
- **Drift detection:** the header's game-version field is always read; a new
  season's census shifting dramatically is the early warning that Ubisoft changed
  the format.

## Testing

- **Unit tests (pytest)** for stream primitives and each decoder, using small
  byte slices cut from real files, committed as fixtures (a few KB each). Full
  `.rec` files stay out of git — 7 MB each and they contain other players'
  usernames.
- **The differential eval is the integration test:** scored runs over all local
  matches against the committed r6-dissect reference JSONs.
- **Property checks** on output invariants: kills per round ≤ 10, timestamps
  within round duration, every kill-feed name appears in the player list.

## Siege Coach boundary

Until phase 4, Siege Coach is untouched: it keeps its current r6data pipeline and
remaining quota. Housekeeping in the Siege Coach repo now: a GitHub issue linking
this project as the successor to `hybrid-replay-ingestion`, and an annotation on
that design doc marking it superseded.

## Risks

- **Phase 3 may fail or land partially.** Accepted; phased structure preserves
  earlier value.
- **Format changes each season.** Census-based drift detection warns early;
  current-season-only support is an explicit non-goal trade-off.
- **Kill-feed semantics at the margins** (DBNO handling, disconnects) may differ
  between our decoding, r6-dissect, and r6data — differential eval surfaces these
  as scored disagreements to investigate rather than silent divergence.

## Attribution

r6-dissect (redraskal, MIT) is credited in the README as the foundation for the
container format and tier-1 event knowledge.
