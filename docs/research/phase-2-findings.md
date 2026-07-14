# Phase 2 research findings — hits/shots/weapons

Authoritative format documentation for research-derived decoders
(`recparser/combat.py` cites this file). Every interactive session appends:
hypotheses, evidence (tool output), and verdicts. Cracked layouts get a
byte-table in the style of r6-dissect's record docs.

Ground truth: `eval/reference-r6data/` (14 matches / 69 rounds, see manifest).
Known signatures already decoded (phase 0-1): player 2207949bdc,
atk_op_swap 22a9260be4, spawn af9899ca, time 1f07efc9,
match_feedback 5934e58b04, defuser_timer 22a9c858d9.

## Cracked layouts

(none yet)

## Session log

### 2026-07-14 — scaffold

Tooling landed; no research sessions yet. First session: literature check
(r6-dissect issues/forks for prior hit/shot attempts), then signature mining
+ count correlation for the weapons/loadout records.
