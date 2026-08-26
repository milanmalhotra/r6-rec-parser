# r6-rec-parser

Reverse-engineered parser for Rainbow Six Siege `.rec` match replay files.
Pure Python, zero runtime dependencies, versioned JSON output.

Status: phases 0–4 complete — container + known event format, weapons/loadouts,
hits/shots, player position traces, and Siege Coach integration (match/round/kill
ingestion; position-data ingestion still open, Siege-Coach issue #55). See
`docs/specs/` for the design and roadmap.

## Usage

Requires Python 3.14+ (stdlib `compression.zstd`). No runtime dependencies.

```
python -m recparser <Match-* folder or .rec file> -o out.json
```

Pass `--lenient` to record per-record errors instead of failing on the first
malformed record. Output is versioned JSON (`parserVersion` `0.2.14`).

## Accuracy

The primary correctness gate is the invariants eval
(`eval/run_eval_invariants.py`): five structural invariants gated at zero
violations across every local replay, plus per-metric coverage floors seeded
from measured baselines over a pinned corpus. Correctness itself is established
by controlled recordings with the facts written down before parsing.

Port parity is tracked separately against a patched
[r6-dissect](https://github.com/redraskal/r6-dissect) build (pinned commit
`e6c2ca8`): **raw 95.78% field parity (2954/3084), net 100.0%** across the 14
reference matches that still have local replays (header, teams,
players/operators, win conditions, and Kill/Death kill-feed fields). This
measures agreement with the ported subset, not correctness. The 130 raw
mismatches are classified divergences where this parser is deliberately the
correct side (reference map-name placeholders, the `atk_op_swap` operator fix,
and the defuser attribution and win-condition placement fixes); net excludes
them. 15 of the original 29 reference matches lost their `.rec`
replays to the game's rotating MatchReplay directory and can no longer be
scored. `eval/run_eval.py` is a regression gate: it exits non-zero on any
unexplained mismatch, orphaned triage entry, or lost coverage. Running it
requires local replay files plus a gitignored `eval/roots.local.json` (see
`eval/roots.example.json`), so it will not run on a fresh clone alone.
Scoreboard-derived stats/assists are a documented follow-up and are excluded
from the eval field set.

- **Player positions (novel)**: per-player world-position traces, yaw, and
  death positions per round - decoded from the movement section nobody had
  documented. Validated against pre-registered controlled recordings
  (centimeter-level) and real ranked rounds (10/10 attribution, kill-feed
  death alignment within +/-1 s). r6data's equivalent output is 4-12 m wrong.
  Fleet self-consistency eval (`eval/run_eval_positions.py`, all local
  matches): attribution 90.44%, death alignment (±1 s) 76.64%, spawn
  coherence 93.26% (2026-08-24).

- **Shot rays (novel)**: one entry per bullet fired by any player, with firing
  origin, unit direction, yaw and pitch, the ray's distance to level geometry
  (never a body hit), a shooter attribution and a link into `shots[]`. The
  shooter comes from the file's own weapon-to-pawn ownership link where it names
  the pawn, and falls back to geometric attribution otherwise. Decoded from the
  weapon-state channel of the movement section.
  Bullet counts are exact against a controlled recording with the counts
  written down first (14, 51 and 94 bullets over three rounds).

## Attribution

The container format and known event signatures were ported from
[r6-dissect](https://github.com/redraskal/r6-dissect) (MIT, © redraskal),
which serves as the format documentation for the ported parts.
