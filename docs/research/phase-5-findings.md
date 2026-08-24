# Phase 5 Research Findings, Recoil and Bullet Direction

Running log of phase-5 recoil/spread research. Protocol:
`docs/specs/2026-08-24-phase-5-recoil-research-kickoff.md`. Same
correlate-and-falsify discipline as `phase-3-findings.md`. Instruments:
`tools/research/recoil_gt.py`, `recoil_census.py`, `recoil_triple_scan.py`,
`recoil_correlate.py` (all tested; the gate rule lives in code so it cannot
be softened after results arrive).

## Session 1 (2026-08-24): per-shot aim ray FOUND, gate passed

**Outcome: a candidate passed the correlation gate.** A per-shot record in
the movement section carries the shot's world origin point, a unit aim
direction, and two distance fields (measured as distances; interpreted
below, with the evidence, as raycast hit distances). It fires exactly once per trigger
pull, including the first-of-magazine shot that the shipped ammo-decrement
mechanism cannot emit. Seven candidates were run through the gate; five
failed, two readings of this record passed.

### Ground truth and recording

Controlled recording, facts written down before parsing:
`tools/research/ground_truth/recoil/2026-08-24-oregon-recoil.json`, match
`63c7aaf3-8cb6-4071-b922-4c873183635f` (Oregon, recorder `GreasyJam`).
R01 is the discovery round (Ash, R4-C, 14 single taps: up-clamps and
down-clamps at the vertical clamp, and level shots at four headings about
90 degrees apart, from two fixed spots). R02/R03 are validation rounds
(magazine dumps) and were not used this session beyond the anomaly check
at the end, per the plan.

### Anchor alignment (verbatim, `recoil_gt.py` on parsed R01)

```
  GT   1792  up-clamp               -> MISSING
  GT   1780  down-clamp             ->  1780.631 (dt +0.63s)
  GT   1769  level target1          ->  1769.982 (dt +0.98s)
  GT   1764  level target2          ->  1765.402 (dt +1.40s)
  GT   1760  level target3          ->  1760.718 (dt +0.72s)
  GT   1755  level target4          ->  1756.243 (dt +1.24s)
  GT   1739  up-clamp               ->  1739.661 (dt +0.66s)
  GT   1732  down-clamp             ->  1732.618 (dt +0.62s)
  GT   1725  level target1          ->  1726.268 (dt +1.27s)
  GT   1720  level target2          ->  1720.714 (dt +0.71s)
  GT   1715  level target3          ->  1715.432 (dt +0.43s)
  GT   1709  level target4          ->  1710.065 (dt +1.07s)
  GT   1691  up-clamp               ->  1691.143 (dt +0.14s)
  GT   1682  level target1          ->  1683.086 (dt +1.09s)
file shots matching no ground-truth shot: 0
```

13 of 14 aligned; the miss is the first shot of the magazine (the known
`shots.py` chambered-round undercount). Stream: 5,996,822 bytes decompressed,
live property region starting at offset 5,723,778.

### Lens A (shot-anchored signature census): nothing new in the live region

`recoil_census.py` at window 500 ms ranked 8,552 candidate 4-gram signatures
(count band 8..60) against the 13 shot times; re-run at 150 ms and 1000 ms.
Baseline coverage 0.007 / 0.002 / 0.014. Every top-40 signature at every
window resolved, by hex dump at its offsets, into one of three families of
the already-known ammo tick packet:

1. **Byte patterns of the down-counting millisecond clock value**
   (`561a0000`, `2b1a0000`, `cf190000`, ...): each is a 256 ms clock range
   traversed once per round in about 7 ticks, so all 7 to 9 occurrences sit
   in one 0.26 s span, and any such span within a window of a shot scores
   frac 1.000. Self-anchoring coincidence, not a record.
2. **The ammo record's own bytes**: property `77ca96de` (magazine, 14
   occurrences, 13 in window), property `400ac829` (pool), and weapon
   entity handle `77e102f0` (15 occurrences, 13 in window at 150 ms).
   This is the anchor mechanism itself.
3. **Frame-counter byte patterns** (`11000034` etc. at window 1000): the
   monotonic tick counter's low bytes plus the 0x34 packet length byte,
   traversing any 256-count range in about 1.8 s, wholly inside a 2 s
   window. Same coincidence class as family 1.

Ranked tables, top 40 by enrichment at each window (verbatim
`recoil_census.py` output, preserved here because the scratch copies are
ephemeral; the three-family classification above can be re-checked against
these lines):

Window 150 ms:

```
shots: 13 | candidate signatures in count band: 8552
  1a002377  total=   9  in_window=   9  frac=1.000  baseline=0.002  enrich=461.53
  12000000  total=   1  in_window=   1  frac=1.000  baseline=0.002  enrich=461.53
  00001f33  total=   1  in_window=   1  frac=1.000  baseline=0.002  enrich=461.53
  dd3d0000  total=   1  in_window=   1  frac=1.000  baseline=0.002  enrich=461.53
  d33d0000  total=   1  in_window=   1  frac=1.000  baseline=0.002  enrich=461.53
  e23d0000  total=   1  in_window=   1  frac=1.000  baseline=0.002  enrich=461.53
  00ce3d00  total=   1  in_window=   1  frac=1.000  baseline=0.002  enrich=461.53
  0000c216  total=   1  in_window=   1  frac=1.000  baseline=0.002  enrich=461.53
  000077ca  total=  14  in_window=  13  frac=0.929  baseline=0.002  enrich=428.57
  00002240  total=  14  in_window=  13  frac=0.929  baseline=0.002  enrich=428.57
  0022400a  total=  14  in_window=  13  frac=0.929  baseline=0.002  enrich=428.57
  22400ac8  total=  14  in_window=  13  frac=0.929  baseline=0.002  enrich=428.57
  400ac829  total=  14  in_window=  13  frac=0.929  baseline=0.002  enrich=428.57
  0ac82904  total=  14  in_window=  13  frac=0.929  baseline=0.002  enrich=428.57
  0077ca96  total=  14  in_window=  13  frac=0.929  baseline=0.002  enrich=428.57
  77ca96de  total=  14  in_window=  13  frac=0.929  baseline=0.002  enrich=428.57
  ca96de04  total=  14  in_window=  13  frac=0.929  baseline=0.002  enrich=428.57
  002377e1  total=  14  in_window=  13  frac=0.929  baseline=0.002  enrich=428.57
  77e102f0  total=  15  in_window=  13  frac=0.867  baseline=0.002  enrich=400.00
  2377e102  total=  15  in_window=  13  frac=0.867  baseline=0.002  enrich=400.00
  411a0000  total=   7  in_window=   6  frac=0.857  baseline=0.002  enrich=395.60
  6f1a0000  total=   7  in_window=   4  frac=0.571  baseline=0.002  enrich=263.73
  f01a0000  total=   7  in_window=   4  frac=0.571  baseline=0.002  enrich=263.73
  00005000  total=  22  in_window=  12  frac=0.545  baseline=0.002  enrich=251.75
  00500000  total=  22  in_window=  12  frac=0.545  baseline=0.002  enrich=251.75
  0000043f  total=  24  in_window=  12  frac=0.500  baseline=0.002  enrich=230.77
  00043f00  total=  24  in_window=  12  frac=0.500  baseline=0.002  enrich=230.77
  ef1a0000  total=   8  in_window=   4  frac=0.500  baseline=0.002  enrich=230.77
  ce190000  total=   8  in_window=   4  frac=0.500  baseline=0.002  enrich=230.77
  c93d0000  total=   2  in_window=   1  frac=0.500  baseline=0.002  enrich=230.77
  13000000  total=   2  in_window=   1  frac=0.500  baseline=0.002  enrich=230.77
  8a000000  total=   2  in_window=   1  frac=0.500  baseline=0.002  enrich=230.77
  84e40903  total=  26  in_window=  12  frac=0.462  baseline=0.002  enrich=213.02
  e4090300  total=  26  in_window=  12  frac=0.462  baseline=0.002  enrich=213.02
  043f0000  total=  27  in_window=  12  frac=0.444  baseline=0.002  enrich=205.13
  09030000  total=  27  in_window=  12  frac=0.444  baseline=0.002  enrich=205.13
  2d1a0000  total=   9  in_window=   4  frac=0.444  baseline=0.002  enrich=205.13
  50000000  total=  29  in_window=  12  frac=0.414  baseline=0.002  enrich=190.98
  561a0000  total=   8  in_window=   3  frac=0.375  baseline=0.002  enrich=173.07
  0e000000  total=   3  in_window=   1  frac=0.333  baseline=0.002  enrich=153.84
```

Window 500 ms:

```
shots: 13 | candidate signatures in count band: 8552
  1a002377  total=   9  in_window=   9  frac=1.000  baseline=0.007  enrich=138.46
  561a0000  total=   8  in_window=   8  frac=1.000  baseline=0.007  enrich=138.46
  f11a0000  total=   8  in_window=   8  frac=1.000  baseline=0.007  enrich=138.46
  ef1a0000  total=   8  in_window=   8  frac=1.000  baseline=0.007  enrich=138.46
  581a0000  total=   8  in_window=   8  frac=1.000  baseline=0.007  enrich=138.46
  401a0000  total=   8  in_window=   8  frac=1.000  baseline=0.007  enrich=138.46
  2b1a0000  total=   8  in_window=   8  frac=1.000  baseline=0.007  enrich=138.46
  161a0000  total=   8  in_window=   8  frac=1.000  baseline=0.007  enrich=138.46
  cf190000  total=   7  in_window=   7  frac=1.000  baseline=0.007  enrich=138.46
  421a0000  total=   7  in_window=   7  frac=1.000  baseline=0.007  enrich=138.46
  6f1a0000  total=   7  in_window=   7  frac=1.000  baseline=0.007  enrich=138.46
  001b0000  total=   7  in_window=   7  frac=1.000  baseline=0.007  enrich=138.46
  12000000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  00001f33  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  8d3d0000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  f63d0000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  0a3e0000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  dd3d0000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  d33d0000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  e23d0000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  00ce3d00  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  fb3d0000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  00002e42  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  053e0000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  f13d0000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  bd060000  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  0000c216  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  00002d00  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  00008616  total=   1  in_window=   1  frac=1.000  baseline=0.007  enrich=138.46
  000077ca  total=  14  in_window=  13  frac=0.929  baseline=0.007  enrich=128.57
  00002240  total=  14  in_window=  13  frac=0.929  baseline=0.007  enrich=128.57
  0022400a  total=  14  in_window=  13  frac=0.929  baseline=0.007  enrich=128.57
  22400ac8  total=  14  in_window=  13  frac=0.929  baseline=0.007  enrich=128.57
  400ac829  total=  14  in_window=  13  frac=0.929  baseline=0.007  enrich=128.57
  0ac82904  total=  14  in_window=  13  frac=0.929  baseline=0.007  enrich=128.57
  0077ca96  total=  14  in_window=  13  frac=0.929  baseline=0.007  enrich=128.57
  77ca96de  total=  14  in_window=  13  frac=0.929  baseline=0.007  enrich=128.57
  ca96de04  total=  14  in_window=  13  frac=0.929  baseline=0.007  enrich=128.57
  002377e1  total=  14  in_window=  13  frac=0.929  baseline=0.007  enrich=128.57
  2d1a0000  total=   9  in_window=   8  frac=0.889  baseline=0.007  enrich=123.08
```

Window 1000 ms:

```
shots: 13 | candidate signatures in count band: 8552
  11000034  total=  50  in_window=  50  frac=1.000  baseline=0.014  enrich= 69.23
  0b000034  total=  49  in_window=  49  frac=1.000  baseline=0.014  enrich= 69.23
  22000034  total=  48  in_window=  48  frac=1.000  baseline=0.014  enrich= 69.23
  26000034  total=  48  in_window=  48  frac=1.000  baseline=0.014  enrich= 69.23
  b0190000  total=   9  in_window=   9  frac=1.000  baseline=0.014  enrich= 69.23
  1a002377  total=   9  in_window=   9  frac=1.000  baseline=0.014  enrich= 69.23
  ab190000  total=   9  in_window=   9  frac=1.000  baseline=0.014  enrich= 69.23
  561a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  881a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  8d1a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  f11a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  2e1b0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  291b0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  ef1a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  df1a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  da1a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  cf1a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  ca1a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  581a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  431a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  401a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  3e1a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  2b1a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  161a0000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  cb190000  total=   8  in_window=   8  frac=1.000  baseline=0.014  enrich= 69.23
  1a1a0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  ac190000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  b1190000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  cf190000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  151a0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  291a0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  2e1a0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  421a0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  6f1a0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  c91a0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  ce1a0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  001b0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  281b0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  2d1b0000  total=   7  in_window=   7  frac=1.000  baseline=0.014  enrich= 69.23
  12000000  total=   1  in_window=   1  frac=1.000  baseline=0.014  enrich= 69.23
```

The full shot tick packet was then accounted for byte by byte across all 14
occurrences: `18 <handle> 1837466c 04 <clock ms u32>`, then
`23 77e102f0 00000000 77ca96de 04 <magazine u32> 22 400ac829 04 <pool u32>`,
then 12 bytes verified ALL-ZERO in every record, then a
`<frame counter u32> 50|34` tick tail, then `18 f16303f0 ... 1784e409
<u32>`. Magazine ran 25 down to 12 and pool 150 down to 137, one per shot.
Prop `1784e409` reads 3 on every shot tick (1 otherwise), a transient state
flag with no payload. **No f32 triple exists anywhere in the live-region
shot packets.** Note the magazine record at ms 1792725 (mag 25) exists for
the GT 1792 shot the parser reports as missing: the timestamp of the
first-of-magazine shot is present at the record level, and only the
decrement derivation loses it.

Gate results for the Lens A fields (all FAIL, verbatim `AxisReport`). The
first pass read the pool with its type byte included and the counter four
bytes early (A2/A3 below); the corrected extraction was then re-gated and
its actual output follows (A1c/A2c/A3c). Every variant fails.

```
A1 ammo magazine u32   AxisReport(up_mean=16.0, down_mean=21.0, level_mean=17.77777777777778, level_spread=11.0, separation=5.0, ordered=False, passes=False, n_up=2, n_down=2, n_level=9)
A2 ammo pool u32       AxisReport(up_mean=36100.0, down_mean=37380.0, level_mean=36555.11111111111, level_spread=2816.0, separation=1280.0, ordered=False, passes=False, n_up=2, n_down=2, n_level=9)
A3 frame counter u32   AxisReport(up_mean=872415279.5, down_mean=872415256.5, level_mean=872415269.3333334, level_spread=49.0, separation=23.0, ordered=True, passes=False, n_up=2, n_down=2, n_level=9)
A4 prop 1784e409 value AxisReport(up_mean=3.0, down_mean=3.0, level_mean=3.0, level_spread=0.0, separation=0.0, ordered=False, passes=False, n_up=2, n_down=2, n_level=9)
```

Corrected extraction (magazine at sig+5, pool value at sig+15, frame
counter at sig+31, verbatim):

```
A1c ammo magazine u32  AxisReport(up_mean=16.0, down_mean=21.0, level_mean=17.77777777777778, level_spread=11.0, separation=5.0, ordered=False, passes=False, n_up=2, n_down=2, n_level=9)
A2c ammo pool u32      AxisReport(up_mean=141.0, down_mean=146.0, level_mean=142.77777777777777, level_spread=11.0, separation=5.0, ordered=False, passes=False, n_up=2, n_down=2, n_level=9)
A3c frame counter u32  AxisReport(up_mean=12331.5, down_mean=6395.5, level_mean=9623.111111111111, level_spread=12511.0, separation=5936.0, ordered=True, passes=False, n_up=2, n_down=2, n_level=9)
```

### Lens B, unit-direction reading: empty in the live region

`recoil_triple_scan.py` (norm within 0.01 of 1.0, live region): 18 unit
triples total. One cluster at ms 1688123 is a scaled identity matrix
(rows (0,0,1.0078), (0,1.0078,0), (1.0078,0,0)), 3.0 s from the nearest
shot; the rest sit at ms 0 after the round-end clock reset. Grouped by
nearest shot: **0 of 13 shots have any unit triple within 150, 500, or
1000 ms.** Gate verbatim:

```
B1 unit-triple z       AxisReport(up_mean=0.0, down_mean=0.0, level_mean=0.0, level_spread=0.0, separation=0.0, ordered=False, passes=False, n_up=0, n_down=0, n_level=0)
```

### Lens B, impact-point reading (the ruling that found it)

The plan's step 4 as written only ran the unit-direction CLI; a
pre-execution ruling required also exercising `near_point_triples` with the
center taken from the R01 position trace at each shot's time (a per-shot
record might store where the bullet landed rather than which way it
pointed). Player position at all P1 shots: (14.16, -74.80, 0.20); at the
two P2 shots: (16.86, -62.45, 0.23).

**Live region:** 32 to 34 triples within 50 m of the shooter in the whole
region, only 2 of 13 shot windows contain one, and both are degenerate
axis-aligned patterns ((0.0, -32.0, 0.0), (0.0, -33.11, 0.0)) from counter
bytes misread as floats. Empty result.

**Movement section:** each shot's tick group was located exactly via the
frame counter embedded in its own ammo record (counters advance +5 per
tick; the anchor is an occurrence of ctr-4..ctr+4 with a -5 predecessor and
+5 successor nearby). A 6 KB window around each anchor was swept with
`near_point_triples`. Every window contained a family of 50-byte entries at
the player's x/y whose z varied with the labeled vertical aim, plus known
static map points.

### The record: origin point, unit aim direction, two distance fields

Entry layout (50-byte stride within a burst):

```
+0   f32 x3   world origin point (at the player, weapon height)
+12  f32      1.0
+16  f32 x3   unit aim direction (norm 1.0)
+28  f32      0.0
+32  f32      distance (interpretation: raycast hit distance; 500.20
              appears to be a no-hit sentinel, see open question 3)
+36  f32      second distance, always the first minus 0.66 (same
              interpretation caveat)
+40  u32      1  (histogram over all entries: {1: 108, 0: 1})
+44  bytes    03 10 00 …  separator to the next entry
```

Extraction filter used (movement section, offsets 0..5723778): f32 triple
at +0 with |x|,|y| < 500, |z| < 100 and not all zero, 1.0 at +12, unit-norm
triple at +16, 0.0 at +28. Result: **109 entries in 15 bursts.** Burst 0 is
a single zero-pitch entry at offset 35,385 (spawn-time init). **Bursts 1
to 14 map one-to-one onto the 14 ammo-decrement records**, each burst
starting 170 to 205 bytes after its shot's tick anchor, 5 to 11 entries per
burst. The direction is byte-identical across every entry within a burst
(the origin point shows only idle sway), so the burst is a repeated sample
of one shot ray, not a trajectory. Burst-to-shot mapping, verbatim:

```
burst  1 off=[  338608,  341556] n=10 shot ms=1792725 delta=+205 pitch +75.00
burst  2 off=[  782112,  785002] n= 8 shot ms=1780631 delta=+179 pitch -75.00
burst  3 off=[ 1173213, 1174683] n= 5 shot ms=1769982 delta=+176 pitch  +1.95
burst  4 off=[ 1342947, 1344517] n= 7 shot ms=1765402 delta=+173 pitch  -2.14
burst  5 off=[ 1516599, 1518169] n= 7 shot ms=1760718 delta=+176 pitch  -3.39
burst  6 off=[ 1683239, 1684809] n= 7 shot ms=1756243 delta=+170 pitch  -7.86
burst  7 off=[ 2287525, 2288974] n= 5 shot ms=1739661 delta=+182 pitch +75.00
burst  8 off=[ 2547884, 2550874] n=10 shot ms=1732618 delta=+176 pitch -75.00
burst  9 off=[ 2782984, 2784554] n= 7 shot ms=1726268 delta=+179 pitch  +1.99
burst 10 off=[ 2988321, 2991361] n=11 shot ms=1720714 delta=+179 pitch  -2.12
burst 11 off=[ 3183458, 3184978] n= 6 shot ms=1715432 delta=+176 pitch  -2.73
burst 12 off=[ 3381534, 3383204] n= 9 shot ms=1710065 delta=+170 pitch  -7.92
burst 13 off=[ 4077235, 4078905] n= 9 shot ms=1691143 delta=+170 pitch +75.00
burst 14 off=[ 4375259, 4376829] n= 7 shot ms=1683086 delta=+170 pitch  +5.32
```

Burst 1 is the GT 1792 shot the shipped parser cannot emit: **the record
covers all 14 trigger pulls, not just the 13 decrement-derived ones.**

Both clamp labels decode to exactly +-75.00 degrees of pitch
(asin of the direction z), which is Siege's actual vertical look clamp;
the ground truth deliberately asserted only clamp identity and ordering,
and the decoded plateau values landed on the engine limit on their own.

### Gate results (verbatim `AxisReport`, both PASS)

Sampled at each of the 13 aligned shots as the entry nearest the shot's
tick anchor:

```
C1 direction z         AxisReport(up_mean=0.9659258425235748, down_mean=-0.9659259021282196, level_mean=-0.03270059037539694, level_spread=0.23058975487947464, separation=1.9318517446517944, ordered=True, passes=True, n_up=2, n_down=2, n_level=9)
C2 origin-point z      AxisReport(up_mean=2.115169048309326, down_mean=1.2035733461380005, level_mean=1.58141909705268, level_spread=0.134374737739563, separation=0.9115957021713257, ordered=True, passes=True, n_up=2, n_down=2, n_level=9)
```

C1: separation 1.932 against a level spread of 0.231, ordered, at the
gate's default `min_separation=0.5` and untouched `--tol`. C2 shows the
origin point itself rises and falls with pitch (muzzle height 1.204 m
above root at down-clamp, about 1.55 to 1.66 m level, 2.10 to 2.13 m at
up-clamp), consistent with a muzzle rotating about the shoulder.

### Yaw cross-check on the nine level shots

Reference yaw built per the pre-execution ruling: the most recent decoded
`positions[].yaw` sample at or before each shot (clock counts down, so the
sample with the smallest time value that is still >= the shot's). Candidate
heading is atan2(dir_y, dir_x) in degrees. Verbatim:

```
  GT 1769 head=   58.14 yaw=  -32.10 diff= +90.24
  GT 1764 head=  -14.87 yaw= -104.60 diff= +89.73
  GT 1760 head=  -96.18 yaw=  173.90 diff= +89.92
  GT 1755 head=  164.02 yaw=   74.10 diff= +89.92
  GT 1725 head=   58.20 yaw=  -31.90 diff= +90.10
  GT 1720 head=  -15.09 yaw= -105.10 diff= +90.01
  GT 1715 head=  -95.93 yaw=  174.10 diff= +89.97
  GT 1709 head=  163.79 yaw=   73.80 diff= +89.99
  GT 1682 head=    3.36 yaw=  -86.80 diff= +90.16
```

`yaw_agreement` (tol 20 degrees) is 0.000 raw and 1.000 after removing the
single fixed 90.01-degree rotation. The 90 degrees is the axis convention
difference between atan2-from-x and the shipped `b802` yaw convention (the
same class of fixed offset phase 3's visual overlay needed); it is one
constant for all shots, not a fitted per-shot parameter, and the residual
spread across all nine level shots is 0.51 degrees (89.73 to 90.24).

The two hit-distance floats corroborate independently: 1.72 m at both
down-clamps (floor below the muzzle), 500.20 at both P1 up-clamps (open
sky above the exterior spot, sentinel for no hit), 1.86 m at the P2
up-clamp (ceiling), and 5.43 to 20.14 m on level shots (walls at the four
headings, identical per repeated heading across blocks 1 and 2: 15.12 twice
at target 1, 20.05/20.14 at target 2). The second float is the first minus
0.66 in all 13 samples, reading as the same ray measured from two origins
0.66 m apart.

### Candidates tested through the gate, summary

| Candidate | Source | Result |
|---|---|---|
| A1 ammo magazine u32 | Lens A | FAIL (not ordered, spread 11.0 > sep 5.0) |
| A2 ammo pool u32 | Lens A | FAIL (not ordered, spread > sep) |
| A3 frame counter u32 | Lens A | FAIL (sep < spread in both extractions: 23.0 < 49.0 and 5936.0 < 12511.0) |
| A4 prop `1784e409` value | Lens A | FAIL (constant 3, separation 0) |
| B1 unit-triple z, live region | Lens B unit | FAIL (zero samples in any window) |
| C1 aim-ray direction z | Lens B impact-point | **PASS** (sep 1.932, spread 0.231) |
| C2 aim-ray origin z | Lens B impact-point | **PASS** (sep 0.912, spread 0.134) |

### The two `shots.py` anomalies from the spec, re-measured

1. **R03's six shots sharing timestamp 1770.734** reproduce exactly in this
   session's parse: 99 shots, `Counter` shows {1770.734: 6}, clusters of 50
   (1785.337 to 1781.688) and 49 (1776.051 to 1770.734). Consistent with a
   decrease-of-N expansion artifact at the reload. Not investigated further
   here; it belongs to `shots.py`, not to this research.
2. **R02's magazine dumps recorded 24 and 25 shots** (clusters 1752.702 to
   1751.105 n=24 and 1744.331 to 1742.664 n=25, plus the single hip-fire
   level tap at 1783.031; the hip-fire up-clamp at GT 1788 is missing,
   first-of-magazine again). How many rounds were actually fired was not
   written down, so no defect is asserted. The new aim-ray record offers a
   future cross-check: count its bursts in R02.

Both stay recorded, not smoothed over, and neither blocks this session's
result. The first-of-magazine evidence above (the mag=25 record and burst 1
both exist at ms 1792725) is new input for the undercount issue.

### What this session deliberately did not do

- **No validation against R02/R03.** The plan reserves the magazine-dump
  rounds for a separate validation task; nothing from them fed the gate.
- **No productionization.** The outer framing of the burst record (its
  containing record signature and entity handle, and whether the marker
  `d39b6809` seen near burst headers is related, it occurs 3,765 times in
  the movement section so it is not by itself the discriminator) is not yet
  decoded. The extraction here anchors on the entry layout filter plus the
  per-shot frame counter, which was sufficient for the gate but is not a
  parser.
- **No multiplayer attribution.** R01 is solo; whether each player's shots
  produce their own bursts, and how bursts key to a pawn or weapon entity,
  is untested.

### Open questions for the next sessions

1. Validate the ray against R02/R03's magazine dumps: 24 to 50 bursts per
   dump expected if the record is truly per trigger pull at automatic fire,
   and the burst directions should trace the written recoil patterns
   (a separate task, not run here by design).
2. The burst's repeated-entry structure: why 5 to 11 byte-identical
   direction samples per shot, and what distinguishes the 0x34/0x50-style
   framing around them.
3. The two hit distances and the 0.66 m origin offset: which is muzzle and
   which is camera, and whether 500.20 is a range sentinel or a real trace
   length.
4. Multiplayer: burst ownership in a round with more than one shooter.
5. This record carries true pitch at shot times, which phase 3's session 11
   could not find anywhere per-tick. Whether the same payload appears
   outside shots (aim-punch, gadget aim) is unexplored; burst 0 at spawn
   suggests at least one non-shot emission exists.
