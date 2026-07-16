# Changelog

## Unreleased

### Weapons/loadouts milestone closed: gadgets decoder (2026-07-16)

- `recparser` now emits `gadgets` per loadout (operator gadget, secondary
  gadget, `"REINFORCEMENT"` when present) via an independently-derived
  197-entry `GameID -> name` table (`recparser/gadget_names.py`), zero
  runtime r6data dependency — same SPAWN-anchor decode used for
  primary/secondary weapons.
- Melee weapon intentionally not decoded: found to be a cosmetic,
  player-chosen skin slot (not operator-determined as originally assumed)
  during this session's research — descoped permanently, not deferred.
- r6data-scored eval: raw=8.48%/net=8.49%, `loadouts` field fully explained
  (0 unexplained) after fixing `compare_loadouts()`'s gadgets check to
  ignore r6data's own raw-hex leak for the (never-mirrored) melee slot.
- Closes the weapons/loadouts milestone opened by the 2026-07-14
  phase-2-hits-shots-weapons design spec.

### Phase 2: infrastructure + scored baseline (2026-07-14)

- Landed phase-2 infrastructure on branch `phase-2`: r6data ground-truth
  references (14 matches / 69 rounds) + alignment manifest
  (`eval/reference-r6data/`, `eval/extract_r6data_reference.py`).
- Research tooling: record dumper, signature miner, per-round count
  correlator, field-layout matcher (`tools/research/`).
- Explained-parity eval scaffold: comparators + runner + mismatch-triage
  file (`eval/compare_r6data.py`, `eval/run_eval_r6data.py`,
  `eval/mismatch-triage.json`).
- First scored pre-decoder baseline against r6data ground truth: raw=0.05%,
  net=0.05%, unexplained=26053 (2026-07-14). Phase-1 differential eval
  unchanged at 100.0%.

## v0.1.0 — Phase 0–1: container + known format (2026-07-13)

- Pure-Python .rec parser: container (dissect magic + chunked zstd), header
  properties, event signature scan, decoders for players / kill feed /
  op swaps / defuser / site / clock, Y9S4+ round outcomes, census of
  signature hits. Zero runtime deps (py3.14 stdlib zstd).
- Differential eval vs patched r6-dissect (e6c2ca8): **100.0% aggregate
  field parity across 29 matches / 113 rounds** (29 matches at 100%).
  No residual mismatches.
- Decoder fix found by the eval: defuser fallback player index now mirrors
  Go's `lastDefuserPlayerIndex` zero-value (0, not -1). When no defuser-start
  event resolves a player id, a "0.00" complete event falls back to
  `Players[0]`; a -1 default indexed `Players[-1]` in Python and flipped the
  round-winner (`won`) flag on 22 rounds. This was the sole mismatch class in
  the first scored run (99.54% → 100.0%).
- Known gaps vs r6-dissect: scoreboard-derived stats/assists not ported
  (excluded from eval; follow-up), pre-Y9S4 versions unsupported by design.
- Ground truth: tools/build_dissect.ps1 (2-line panic patch), references
  committed under eval/reference/.
