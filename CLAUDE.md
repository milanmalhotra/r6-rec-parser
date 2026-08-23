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
| 2 | Crack shot/hit records (RE vs r6data's stored `hits`) | done — weapons/loadouts (incl. gadgets, 2026-07-16), hits (footage-validated, 2026-07-17), and shots (bullet-fired count/timing, 2026-07-17) all shipped; loadout attribution fixed 2026-07-23 (issue #18 — corpus-derived operator↔gadget-GID matching replaces positional zip); known limitations tracked as issues #4/#6/#7; kill cause (which weapon/gadget/ability caused each kill) shipped 2026-08-12 |
| 3 | Player positions (controlled recordings; novel research — nobody has this right) | done — traces/yaw/deaths shipped (eval: attribution 89.1%, death alignment 77.5%, 2026-07-20, after issue #11/#12 hardening); movement states deferred |
| 4 | Siege Coach integration (tracked in Siege-Coach issue #66) | done — shipped v3.31 (2026-07-22, Siege-Coach PR #67): match/round/kill/weapon/loadout ingestion now sources from r6-rec-parser, replacing r6data's replay-upload endpoint entirely (quota-independent). Positions data (Phase 3) is not yet ingested — feeds a separate future spec for Siege-Coach issue #55's engagement map |

Update the roadmap status column and `CHANGELOG.md` whenever a phase or scored eval
run completes. Every version ends with a measured eval score — no exceptions.

## Hard rules

- **Python:** run everything via `venv\Scripts\python` (create venv with `py -3.14`).
  Bare `python` on this machine is a broken 3.8. Requires 3.14+ (stdlib
  `compression.zstd`).
- **Zero runtime deps.** pytest is dev-only. Don't add packages without asking.
- **NEVER commit `.rec` files** or decompressed streams (large + contain other
  players' usernames). Test fixtures are synthetic bytes built in test code;
  integration tests `skipif` when the real sample is absent.
- **Mirror r6-dissect faithfully** (pinned commit
  `e6c2ca80f7f895e320ca0f8ded0f30136888ffac`), quirks included — the differential
  eval measures parity. Deviate only where the Go is demonstrably buggy, with a
  comment at the site.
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

- Phases 0–1: patched r6-dissect build (`tools/build_dissect.ps1` — 2-line
  panic fix) → reference JSONs in `eval/reference/` (committed).
- Phase 2: r6data stored responses (Siege Coach repo,
  `tests/fixtures/_replay_response.json` + DB `raw_response` rows). Their position
  fields are known-wrong — never use as position ground truth.
- Phase 3: controlled recordings with facts written down before parsing.

## Attribution

r6-dissect (redraskal, MIT) is the format documentation for the known parts —
credit stays in README.
