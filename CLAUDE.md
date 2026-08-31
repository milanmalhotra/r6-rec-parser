# r6-rec-parser — Project Context for Claude

## What this project is

Reverse-engineering Rainbow Six Siege `.rec` match replay files into versioned JSON —
a standalone, public, portfolio project. Pure Python, zero runtime dependencies.

Why it exists: the r6data replay-upload endpoint (used by the sibling **Siege Coach**
project) has a ~50-upload lifetime quota, returns demonstrably wrong positions
(4–12 m off), and its parser is proprietary. This project replaces it with a local
parser we can inspect, fix, and extend.

**Read these before doing anything substantial:**
- `docs/specs/2026-07-13-rec-parser-design.md` — the approved design (architecture,
  phased roadmap, ground-truth strategy, error-handling contract).
- `docs/plans/2026-07-13-phase-0-1-known-format.md` — the current implementation
  plan (13 TDD tasks). Execute via subagent-driven development; work on branch
  `phase-0-1`.

## Roadmap & status

| Phase | What | Status |
|---|---|---|
| 0 | Container (dissect magic + chunked zstd) + signature census | done |
| 1 | Known-format port (header, players, kill feed, outcomes) + differential eval — **quota-independence milestone** | done (differential eval: raw 95.78%, net 100.0% with 130 classified reference divergences, coverage 14/29 with a floor of 14 - see issue #21) |
| 2 | Crack shot/hit records (original reverse engineering; validated against recorded footage and controlled recordings) | done — weapons/loadouts (incl. gadgets, 2026-07-16), hits (footage-validated, 2026-07-17), and shots (bullet-fired count/timing, 2026-07-17) all shipped; loadout attribution fixed 2026-07-23 (issue #18 — corpus-derived operator↔gadget-GID matching replaces positional zip); known limitations tracked as issues #4/#6/#7; kill cause (which weapon/gadget/ability caused each kill) shipped 2026-08-12 |
| 3 | Player positions (controlled recordings; novel research — nobody has this right) | done — traces/yaw/deaths shipped (eval: attribution 89.1%, death alignment 77.5%, 2026-07-20, after issue #11/#12 hardening); lean direction (both sides, per tick) shipped 2026-08-28 as 0.4.2 (findings s12 to s15); per-tick look pitch shipped 2026-08-31 as 0.4.3 (findings s16), closing the session 11 pitch hunt with a positive on session 11's own recording, cross-validated against the phase 5 ray channel at a 0.64 to 0.73 degree median over 1,197 shots; a second, sparser carrier in the end-17 orientation quaternion agrees to 0.00 and is not shipped; other movement states deferred |
| 4 | Siege Coach integration (tracked in Siege-Coach issue #66) | done — shipped v3.31 (2026-07-22, Siege-Coach PR #67): match/round/kill/weapon/loadout ingestion now sources from r6-rec-parser, replacing r6data's replay-upload endpoint entirely (quota-independent). Positions data (Phase 3) is not yet ingested — feeds a separate future spec for Siege-Coach issue #55's engagement map |
| 5 | Per-shot aim ray: recoil control and bullet spread (original reverse engineering; nobody has this) | research done 2026-08-24 (issue #38) — a 50-byte movement-section record carries firing origin, unit aim direction and two distance fields, one burst per trigger pull. Validated on a controlled recording (clamps decode to exactly ±75.00°, the engine limit), separates compensated from uncompensated fire and one weapon from another, and confirmed structurally in a ranked 10-player round. `shotRays` shipped 2026-08-25 as 0.3.0 (issue #39 Part 1; spec `docs/specs/2026-08-25-shot-rays-design.md`): framing decoded, bullets exact against written ground truth, geometric attribution at the measured floor. Issue #28 shooter ownership decoded 2026-08-25 (0.3.1): the ray channel's `f014` ownership record links each weapon entity to its owner pawn, so `shotRays[].shooter` is a file-exact decode with geometric fallback; pawn to player naming (issue #37) is the remaining limit. Carries pitch, which Phase 3 session 11 could not find. Firing origin resolves a unique candidate shooter for 86.9% of ranked bursts — geometric uniqueness, not verified correctness — the first working signal for issue #28. Part 2 shipped 2026-08-27 as 0.4.0 (issue #40): hitIndex/hitLink/target by geometry, 4/4 ground-truth hits with a ray linked; the ray channel misses some engagement bullets (findings session 6), the open ceiling. Issue #41 filed 2026-08-27 for that gap. Issue #42 filed 2026-08-28: a player's whole-round `shotRays` silence, distinct from #41's per-bullet loss. Investigating it found `build_ownership_map` only matched the literal `f014` sub-tag when a wider owner-record family (shared low byte, variable high byte per slot) carries the same signal; shipped 2026-08-28 as 0.4.1, `rayHandleShare` 88.8% to 99.8%. Issue #42's two content-level mysteries (a Glaz OTs-03 weapon whose ray records have a shifted layout, a Tachanka DP27 weapon whose owned entities never emit a ray record at all) remain open research. |

Update the roadmap status column and `CHANGELOG.md` whenever a phase or scored eval
run completes. Every version ends with a measured run of both gates, the
parity harness (`eval/run_eval.py`) and the invariants eval
(`eval/run_eval_invariants.py`). No exceptions.

## Hard rules

- **Python:** run everything via `venv\Scripts\python` (create venv with `py -3.14`).
  Bare `python` on this machine is a broken 3.8. Requires 3.14+ (stdlib
  `compression.zstd`).
- **Zero runtime deps.** pytest is dev-only. Don't add packages without asking.
- **NEVER commit `.rec` files** or decompressed streams (large + contain other
  players' usernames). Test fixtures are synthetic bytes built in test code;
  integration tests `skipif` when the real sample is absent.
- **The r6-dissect ports are frozen; research supersedes them.** The ported code
  (pinned commit `e6c2ca80f7f895e320ca0f8ded0f30136888ffac`, which still
  identifies the revision ported) is a starting point, not an authority. Where
  this project's own research contradicts the Go, the research wins. Every
  divergence gets a reviewed entry in `eval/dissect-triage.json`; all 130
  current entries are classified `reference-bug`.
- **Parsers must not guess silently.** Strict mode raises with a byte offset;
  lenient mode records per-record errors. Unknown record types are census entries,
  not errors.
- **Never commit directly to `master`.** Always create a branch off `master`
  first, even for docs-only or research-findings-only changes — no exceptions
  for "it's just docs." Merge/PR back when the change is ready.
- **Never commit without asking**, except on feature branches during
  subagent-driven plan execution (standing exception carried over from Siege Coach).
- **Never run `eval/generate_dissect_triage.py --force` to make the eval green.**
  Regenerating the triage file blesses whatever is currently broken. A new
  unexplained mismatch means either a real regression or a new divergence that
  needs a deliberately reviewed triage entry — never a regeneration.
- **Never lower a Tier 2 floor, and never raise a `knownViolations` count, to
  make the invariants eval green.** A metric that fell means a regression; a
  violation count that rose means a new defect. Fix the parser, not the gate.
- Subagent model floor: sonnet — never haiku, even for mechanical tasks.
- **Confirm issue ownership before starting.** Issues span this repo and the sibling
  `Siege-Coach` repo. If an issue belongs to the other repo, say so and stop instead
  of investigating in the wrong tree.

## How the user wants to work

Same working style as Siege Coach: **explain before doing, one step at a time,
learning-first** (the user wants to understand binary reverse engineering, not just
have it done). Brainstorm → spec → plan → subagent-driven execution for any new
feature. Keep `CHANGELOG.md` as the source of truth for what's shipped.

## Key local paths (not in this repo)

- Real sample match (3 rounds, Border, validated in the plan):
  `C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match\Match-2026-07-11_19-40-20-14148\`
- Live game replays (30 folders): `C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege\MatchReplay`
- Eval roots config: `eval/roots.local.json` (gitignored; see `eval/roots.example.json`)

## Ground truth

- Correctness comes from controlled recordings with the facts written down
  before parsing. That is the only accepted ground truth about match events.
- `eval/run_eval_invariants.py` is the primary gate: Tier 1 structural
  invariants gated at zero violations, plus Tier 2 coverage floors seeded from
  measured baselines (`eval/invariant-floors.json`).
- `eval/run_eval.py` is a port-parity regression harness for the ported subset,
  not a correctness reference. All 130 of its triage entries are classified
  `reference-bug`; not one is `ours-bug`.
- `eval/reference-r6data/` is retained only as the derivation corpus for the
  name tables in `recparser/weapon_names.py` and `recparser/gadget_names.py`,
  never as ground truth about match events.

## Static game facts: look them up, do not assume them

The sibling Siege Coach project keeps a Postgres catalog of operators, weapons,
maps, gadgets, abilities, seasons and ranks, scraped from Ubisoft's public pages
and r6data's catalog endpoints. `tools/research/catalog.py` queries it read-only.

**Do not assume a game fact this catalog can answer.** Magazine capacity, whether
a name is a real operator, which operators carry a weapon or gadget, whether a map
exists. Look it up first.

This rule was earned. A phase 5 research plan assumed the R4-C holds 30 rounds. It
holds 25 plus 1 chambered. The wrong constant reached a spec, an implementation
plan and a dispatched agent's instructions before anyone checked it, and it made
`shots.py` look like it was undercounting 5 to 6 rounds per magazine when the real
behavior was one unobserved chambered round per magazine load. Commit `bfe81c4`
withdrew the resulting false anomaly. One query would have prevented all of it.

    "C:/Users/mnm04/Desktop/Siege Coach/venv/Scripts/python" tools/research/catalog.py weapon R4-C

Subcommands are `weapon`, `operator`, `gadget`, `map` and `sql`. Names match
loosely and case-insensitively. The script runs under Siege Coach's interpreter
because psycopg2 lives only in that venv, which keeps this repo's zero-dependency
rule intact. It needs Siege Coach's Postgres running, and it fails loudly rather
than falling back to anything when the server is down.

Two limits that keep this from becoming the next bad gate:

- **The catalog is a reference for static facts, never ground truth about match
  events.** That stays with controlled recordings. A catalog value that disagrees
  with parser output opens an investigation; it does not decide one. Do not gate
  the eval on it and do not "correct" parser output to match it.
- **An empty result means absent from the catalog, not absent from the game.**
  r6data lags a new season by months. Solid Snake currently returns zero rows from
  `operator_weapons` because Siege Coach's `PENDING_OPERATOR_WEAPONS` override
  covers Noor and not him. Treating "(none)" as proof would just swap one
  assumption for another.

## Decodability: everything client-side is in the file

By the end of this project we should be able to decode everything accurately.
Siege itself consumes the `.rec` to re-render an entire match in its own engine
(every player, position, animation, weapon and shot), so all client-side data is
provably present in the file. Only server-side data is genuinely out of reach.

**"Not recoverable from this format" is not a valid conclusion about client-side
data.** The honest phrasing is "not yet decoded". A measured ceiling bounds the
current approach, not the format.

This matters because the repo's recurring failure is the one-directional gate:
blessing whatever is currently broken so it stops being visible. Declaring
something unrecoverable is the same failure in a different costume. It turns an
unsolved decode problem into a permanent product limitation and stops anyone
looking again. When a measurement produces a ceiling, record the ceiling and the
approach it bounds, and keep the question open. Do not tell a downstream consumer
to permanently drop a feature because of a decode gap.

Known instance to revisit: issue #28 records that per-player bullet accuracy
"should be treated as not recoverable from this format", on a measured ceiling
plus nine ruled-out avenues for the weapon-entity-to-player ownership link. The
game renders each player holding and firing their own weapon, so that link exists
in the file. Nine ruled-out avenues means it has not been found.

## Attribution

r6-dissect (redraskal, MIT) is the format documentation for the known parts —
credit stays in README.
