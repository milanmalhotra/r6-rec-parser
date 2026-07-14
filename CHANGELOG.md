# Changelog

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
