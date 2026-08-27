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

Two structural bounds on this lens, so its negative reads no broader than
it is. First, `recoil_census.py` counts occurrences from
`clock.region_start` upward, so the census is live-region-only by
construction: its negative bounds the live property region (offsets
5,723,778 and above here) and says nothing about the movement section below
it, which is where the aim-ray record was later found. Second, the count
band filters on whole-stream occurrence counts while the census counts
in-region occurrences, so signatures with a single in-region occurrence tie
at frac 1.000 and dilute the top-40 (the `total=1` rows in the tables
below). The instrument stays as committed; these ranked tables are its
verbatim output and stay valid against it.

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
+32  f32      distance to the level surface along the shot (see session 3:
              it traces world geometry and passes THROUGH players, so it is
              not the distance to what the bullet damaged; 500.20 appears to
              be a no-hit sentinel on Oregon, 150.00 on Chalet)
+36  f32      second distance, always the first minus 0.66 (same
              interpretation caveat)
+40  u32      1  (histogram over all entries: {1: 108, 0: 1})
+44  bytes    03 10 00 ...  separator to the next entry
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

One limitation stands: the 90.01-degree constant was fitted post hoc on the
same nine shots it was then scored against, so this session's 1.000 is not
an independent check. An independent check was run afterward on session 2's
R02 data: the R01-fitted constant applied unchanged to all 51 real R02
bursts against decoded `b802` yaw gives 49 of 51 within the same untouched
20-degree tolerance, passing residuals -6.88 to +0.47 degrees (the negative
tail is the uncompensated dump's rightward recoil drift away from the
unmoved camera). The two failures are the two hip-fire taps, whose
ammo-anchor interpolation clamps their timestamps to the first anchor about
30 s late, so their yaw reference is sampled at the wrong moment; a timing
artifact of the ad hoc anchoring, not a convention failure. This is
corroborating evidence, not the gate; the primary candidate passed the gate
at its untouched default threshold.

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

## Session 2 (2026-08-24): validated on R02/R03, confirmed in ranked, origin resolves the shooter

**Outcome: the aim-ray record tracks recoil.** All three required
separations hold with wide numeric margins, the per-dump burst counts equal
the rounds actually fired to the round (which the ammo magazine property
independently confirms), the record exists with the same layout in a real
ranked round at 10-player scale where its bursts align to parsed shot
times, and its origin point identifies the shooter unambiguously for 86.9%
of ranked bursts. A correction landed mid-session: the R4-C magazine holds
25 + 1 chambered and the PDW9 holds 50 + 1, not the 30/50 the task brief
first stated. All arithmetic below uses the corrected capacities.

### Method

Extraction is the session 1 filter unchanged, over stream offsets 0 to
`ClockTable(stream).region_start`. A burst is a run of entries with
byte-identical direction bytes (grouping keyed by the direction bytes with
a 20 KB locality window; on R03 this reproduces the simpler adjacency
grouping exactly, 96 bursts both ways). Burst times for R02/R03 come from
interpolating each ammo-decrement record's frame counter anchored into the
movement section (the session 1 anchor method). For the ranked round that
ad hoc anchoring mis-locked (only 120 of 500 magazine records carry the
verified `04 mag 22 400ac829 04 pool 00x12 ctr` layout, and the first
counter matched a coincidental offset 50 MB in, clamping every estimate to
one value), so ranked burst times instead go through the production
machinery: `recparser.movement.walk_movement` tick groups plus
`recparser.positions.build_bridge`, bisecting each burst's offset into its
tick group. Scratch scripts `t6_extract.py`, `t6_extract_mm.py`,
`t6_extract_mm2.py`, `t6_separations.py`, `t6_issue28.py` (ephemeral, in
the phase5-scratch directory). The extraction filter, burst grouping, and
per-burst pitch/heading derivation those scripts shared are consolidated in
committed form as `tools/research/scratch_phase5_rays.py`, the reproduction
path for the burst tables in both sessions (burst-to-clock anchoring
excluded; that goes through the timing paths described above).

Lens C of the spec (the weapon-entity-anchored sweep) was not run: the gate
had already passed through Lens B, and running a fallback lens to re-answer
an answered question is busywork. Recorded so the skip is deliberate, not
silent.

### Burst counts equal rounds fired (measured)

Magazine-property value sequences, verbatim (`77ca96de` records in stream
order; refill values in brackets are reload records, not shots):

```
R02 (R4-C): 25, 24, 23..0, [25], 24..0, [25]
R03 (PDW9): 50, 49..0, [50], 49..7, [1, 51]
```

R02 spawns with 25 in the magazine plus one chambered. The two hip-fire
taps come out of that first magazine (26 minus 2 leaves 24), so the
uncompensated dump is 24 rounds, the dry reload refills to 25 with no
chambered round, and the compensated dump is 25. R03's first dump is the
full 50 + 1 = 51, the dry reload refills to 50, and the second dump fires
43, leaving the 7 the ground truth wrote down. The final `[1, 51]` is the
end-of-round tactical reload with 7 remaining: the magazine property lands
on 51, directly showing this property includes the chambered round after a
tactical reload (which is the corpus mag+1 already recorded in the 1v1
ground-truth session).

Burst counts against those rounds-fired figures:

| dump | rounds fired | aim-ray bursts | shipped shots.py |
|---|---|---|---|
| R02 hip-fire taps | 2 | 2 | 1 (round-start shot missing) |
| R02 uncompensated | 24 | **24** | 24 |
| R02 compensated | 25 | **25** | 25 |
| R03 uncompensated | 51 | **51** | 50 (round-start shot missing) |
| R03 compensated | 43 | **43** | 43 real + 6 reload-artifact |

Every count matches exactly. Two findings fall out. First, the earlier
"5 to 6 rounds lost per dump" reading of shots.py was an artifact of the
wrong 30-round capacity; against the true capacities the ammo-decrement
proxy loses exactly one round per round of play (the round-start chambered
shot, whose magazine record exists but has no prior value to diff), and
nothing else. Second, R03's six shots sharing timestamp 1770.734 (the
session 1 anomaly) have no aim-ray bursts at all and coincide with the
`[1, 51]` reload records: they are a decrement-expansion artifact of the
reload, not shots. The aim-ray record covers all 51 + 43 + 2 + 24 + 25
real trigger pulls across both rounds, including both round-start shots.

R03 also produced two single-entry filter false positives (offsets 815121
and 1175001, direction (1.0, denormal, denormal), garbage distance
1.37e11): degenerate bytes that pass the unit-norm test because the x
component is exactly 1.0. Real bursts have 5 to 12 entries; a minimum
burst size of 2 removes both.

### The four dump patterns (measured)

Per-shot pitch and unwrapped heading in firing order, first entry per
burst, verbatim:

```
R02 uncompensated R4-C (24 shots, clock 1752.698 -> 1751.096):
  pitch:   -1.6 +0.7 +2.1 +3.3 +5.1 +6.7 +8.2 +9.5 +10.7 +12.6 +14.3 +15.9 +17.4 +18.7 +20.6 +22.3 +23.9 +25.3 +27.3 +28.4 +28.4 +28.4 +28.4 +28.4
  heading: +91.8 +91.5 +91.5 +91.4 +91.3 +90.5 +90.0 +89.8 +89.6 +89.7 +88.7 +88.5 +88.3 +88.2 +88.3 +87.3 +86.9 +86.8 +86.6 +86.9 +85.8 +85.2 +85.1 +84.8
R02 compensated R4-C (25 shots, clock 1744.327 -> 1742.664):
  pitch:   -1.2 +0.7 +1.0 +1.2 +1.3 +1.0 +1.0 +1.1 +0.9 +0.6 +0.8 +0.5 -0.1 -0.4 -0.9 -0.6 -0.5 -0.4 -0.4 -0.6 -0.5 -0.4 -0.3 -0.0 -0.3
  heading: +90.7 +90.4 +90.3 +89.8 +88.4 +87.8 +88.0 +88.4 +89.1 +89.4 +90.0 +90.2 +90.4 +90.4 +90.2 +90.1 +90.6 +90.4 +90.6 +90.3 +90.2 +90.4 +90.1 +90.2 +90.3
R03 uncompensated PDW9 (51 shots, clock 1785.436 -> 1781.678):
  pitch:   -2.4 -0.7 +0.4 +1.4 +2.4 +3.7 +4.9 +6.0 +7.0 +8.0 +9.4 +10.8 +12.0 +13.1 +14.1 +15.5 +16.8 +18.0 +19.1 +20.1 +21.5 +22.8 +23.9 +25.0 +26.5 then +27.6 for all 26 remaining shots
  heading: -176.5 falling monotonically with small wiggles to -183.8
R03 compensated PDW9 (43 shots, clock 1776.047 -> 1772.890):
  pitch:   all 43 shots within -2.9 to -0.6
  heading: oscillates between -181.0 and -177.9 around -179
```

(The two abbreviated R03 lines are compressions of the full sequences in
the task 6 report; nothing in them deviates from the summary.)

Summary statistics, verbatim from `t6_separations.py`:

```
R02 uncompensated (R4-C): n=24 spanMs=1602 interval=69.65ms rpm=861
  pitch: first=-1.60 max=+28.41 rise=30.01 plateauOnsetShot=19/24 riseRate=1.579 deg/shot range=30.01
  heading: net=-6.94 (neg deltas 20/23) signChanges=6 maxAbsDelta=1.10
R02 compensated   (R4-C): n=25 spanMs=1663 interval=69.29ms rpm=866
  pitch: first=-1.20 max=+1.32 rise=2.52 plateauOnsetShot=4/25 riseRate=0.630 deg/shot range=2.52
  heading: net=-0.41 (neg deltas 11/24) signChanges=9 maxAbsDelta=1.44
R03 uncompensated (PDW9): n=51 spanMs=3758 interval=75.16ms rpm=798
  pitch: first=-2.41 max=+27.61 rise=30.02 plateauOnsetShot=25/51 riseRate=1.201 deg/shot range=30.02
  heading: net=-7.27 (neg deltas 31/50) signChanges=32 maxAbsDelta=1.29
R03 compensated   (PDW9): n=43 spanMs=3157 interval=75.17ms rpm=798
  pitch: first=-2.44 max=-0.61 rise=1.83 plateauOnsetShot=28/43 riseRate=0.065 deg/shot range=2.24
  heading: net=+1.19 (neg deltas 18/42) signChanges=23 maxAbsDelta=1.14
```

The R01-derived heading convention (rightward drift means decreasing
heading) turns the ground-truth wall patterns into these predictions, and
all four match: both uncompensated dumps climb and drift right; both
compensated dumps stay flat.

### The three required separations, all PASS

**(a) R02 uncompensated vs compensated (same weapon):** pitch rise 30.01
degrees vs total pitch range 2.52 degrees, a 12x separation. Uncompensated
heading falls monotonically (20 of 23 deltas negative, net -6.94 degrees,
rightward); compensated heading nets -0.41 degrees with 9 sign changes.
The transcribed pattern maps point for point: "stops going up and just
goes right" is the measured hard plateau (+28.40 to +28.41, spread 0.01
degrees, for the last 5 shots) while heading kept falling 86.9 to 84.8;
"levels off but going right/left, then down a little" is the measured peak
of +1.32 by shot 4, drift down to -0.9, and the 87.8-to-90.7 heading
wobble.

**(b) R03 uncompensated vs compensated (same weapon):** pitch rise 30.02
degrees vs range 2.24 degrees, a 13x separation. Uncompensated nets -7.27
degrees of rightward heading; compensated nets +1.19 degrees with 23 sign
changes in 42 deltas, which is the transcribed "little zig zags back and
forth" as a number. One honest divergence from the transcription: the
ground truth reads as the climb stopping "with maybe 3 or so shots left",
but the measured plateau starts at shot 25 of 51 and holds for 26 shots.
Plateau existence and ordering match the wall pattern; the shooter's
recalled count of the plateau leg does not. The transcription was written
from memory of a wall of bullet holes, and a 26-shot row at constant
height reads the same as a 3-shot one once the holes overlap; recorded as
a divergence, not smoothed over (interpretation).

**(c) R4-C vs PDW9, uncompensated (different weapons):** climb rate 1.579
vs 1.201 degrees per shot; plateau onset at shot 19 vs shot 25; plateau
value +28.41 vs +27.61 (0.80 degrees apart against within-plateau spreads
of 0.01 and 0.02 degrees, so the weapons separate at roughly 40x the
noise); inter-shot interval 69.65 vs 75.16 ms, which is 861 vs 798 rounds
per minute against the two weapons' known 860 and 800 RPM fire rates
(interpretation of the cadence; the intervals themselves are measured).

### Ranked confirmation at 10-player scale (structural)

Round: `Match-2026-07-18_19-32-53-22740-R01.rec` from the MatchReplay
corpus, Ranked on ChaletY10, 10 players, 533 parsed shots, stream
57,124,993 bytes with the live region at 56,472,320. Measured:

- The filter finds 6,103 entries; the dominant consecutive-entry stride is
  50 bytes (3,137 of the sub-200-byte gaps), the same layout. Max
  unit-norm deviation over all entries is 0.008.
- 504 real bursts (minimum size 2, non-denormal direction), median 10
  byte-identical entries per burst, the same 5-to-12 repetition seen solo.
- Burst-to-shot alignment through the tick-group bridge: 93.1% of bursts
  are within 100 ms of a parsed shot (median distance 28 ms); 88.0% of
  parsed shots have a burst within 100 ms.
- Non-shot emissions exist and are identifiable: 181 single-entry bursts
  and 15 denormal-direction bursts (the R03 false-positive class), plus
  three degenerate large bursts (two of 130 entries at exact pitch 45,
  heading 90, distance NaN at the round-start boundary, one of 328 entries
  at the zero origin). None survive the minimum-size-2 plus
  finite-distance screen.

What this cannot establish without hand-written ground truth: that every
burst is a trigger pull and every trigger pull a burst (no true per-player
round counts exist for a ranked match). The structural read is consistent
with exactly that, and the 533-vs-504 gap is not evidence against it,
because shots.py both misses round-start shots and expands reloads (both
mechanisms measured above). One layout note: the first distance field
never shows Oregon's 500.20 no-hit value here; its maximum is exactly
150.00, so the sentinel (or trace cap) appears to be map- or
context-dependent (open question).

### Issue #28, tenth avenue: the firing origin as a shooter signal

Measurement only, on the ranked round's 504 real bursts against the
parsed per-player position traces (`t6_issue28.py`; trace position at the
burst's bridged time, holding the last keyframe through stationary
silences; players referred to by index only):

- 88.7% of bursts have a player trace within 1.5 m of the firing origin
  (median nearest distance 0.46 m, p90 0.67 m).
- **86.9% of all bursts resolve to a single player unambiguously** (98.0%
  of the matched ones), at a runner-up margin of at least 2 m; the median
  runner-up margin is 5.65 m, p10 2.70 m.
- Attributed bursts span 8 of the 10 player indices (counts 107, 100, 64,
  60, 38, 34, 28, 7), so the record carries every player's fire, not just
  the recording player's.
- The origin sits a median 1.18 m above the matched trace root (p10 0.86,
  p90 1.40), the same weapon-height geometry the solo round showed.

These are geometric uniqueness numbers, not verified-correct attributions.
There is no hand-written ground truth in this ranked round, so "resolves to
a single player unambiguously" means the nearest trace was unique at the
stated margin, not that it was the right player. The obvious next
measurement is a kill-event cross-check: the burst nearest each kill event
should attribute to the parsed killer.

The 11.3% with no trace within 1.5 m are unexplained in detail
(candidates: trace attribution gaps, which phase 3 measured at 89.1%, and
bridge-time jitter on moving shooters); they are recorded, not excused.
This is the strongest ownership signal issue #28 has produced: nine
avenues gave nothing, and the tenth gives a unique candidate shooter for
86.9% of shots with no decoding of the weapon-entity link at all. Not a
fix, and not shipped; the number is the point.

### Open questions added this session

1. The no-hit or trace-cap value of the two distance fields differs by
   context (500.20 on Oregon, maximum exactly 150.00 on Chalet ranked);
   which values the cap can take, and what selects it, is undecoded.
2. The non-shot emission families now have three observed shapes
   (single denormal entries, the paired 130-entry pitch-45 rays at round
   start, the 328-entry zero-origin burst). What emits them is unknown;
   all are trivially screened out.
3. The R03 plateau-length divergence between transcription and
   measurement stands as written; a future controlled recording could
   count plateau shots deliberately.
4. Productionization (the burst record's outer framing) remains undone
   from session 1, and the ranked timing path adds a dependency worth
   noting: burst timestamps at scale should come from the tick-group
   bridge, not from ammo-anchor interpolation.

## Session 3 (2026-08-24) - the distance field traces level geometry, not players

Ground truth from the recording player watching the in-game replay of match
`0c3c0235-3ddf-44a7-b6ab-2a6b7975da58` (Chalet ranked, round 1), the same match
used for the sealed play-by-play kill-feed check. Two events, both stated before
any test was rerun:

1. **Round clock 1:57.8, a wall, not a person.** The player fired a burst that
   broke a wall and hit nobody.
2. **Round clock 1:47.6, a confirmed headshot kill.** GreasyJam killed Mnks. with
   the L85A2. The parser records it independently: `matchFeedback` carries
   `Kill GreasyJam -> Mnks., headshot true, cause L85A2, 1:47`.

### Falsified: treating the endpoint as a point on the victim

An on-player test of "the shot's endpoint lies within 1.2 m of a player's body
centre" was checked against both events and fails both ways.

| | bullet stopped at | body was at, along the ray | miss from the ray | verdict |
|---|---|---|---|---|
| 1:57.8, the wall | 10.05 m | 10.97 m | 0.37 to 0.58 m | stopped 0.97 m SHORT |
| 1:47.6, the kill | 12.75 m | 11.87 m | 0.20 to 0.24 m | stopped 0.88 m PAST |

The sphere test called the wall a hit, because a 1.2 m radius extends backwards
along the flight path and a round stopping a metre in front of somebody lands
inside it. The failure is structural, not a threshold that needs nudging.

### The correction: the range is a trace against the level, and it passes through players

On the confirmed kill the recorded range is **0.88 m beyond** the victim, with a
sideways miss of 0.20 m, so the ray was through the body and the range still
reported the surface behind it. The field is a world-geometry trace, most
plausibly the one that places the bullet decal. Players do not terminate it.

This supersedes session 1's reading of `+32`/`+36` as "raycast hit distance" in
the sense of what the bullet struck. It is the distance to the level surface
along the shot, whether or not a player was in the way.

**It also explains session 2's body-part failure.** Impact heights clustered near
1.0 m above the trace root for shots the game recorded as headshots, overlapping
ordinary body shots, and the conclusion drawn was that precision was insufficient.
The real reason is that the impact point was never on the body: it is the surface
behind. Body-part decoding is not blocked by noise, it is asking the wrong field.

### The test that survives both ground-truth events

Decompose against the ray rather than around the body:

- perpendicular miss from the ray to the body centre <= 0.40 m, and
- the terminating surface is at or beyond the player, `along <= range + 0.30 m`.

The second clause is the occlusion test: a surface in front of the target means
the shot was blocked.

### Result: 8 of 8 kills attributed by geometry alone

Run over round 1 with no reference to `hits[]`, then compared against it:

| test | pairs | agree | disagree | parser blank | no hit record |
|---|---|---|---|---|---|
| sphere, 1.2 m | 19 | 9 | 1 | 1 | 8 |
| ray plus occlusion | 15 | 9 | 2 | 1 | 3 |

Every kill in the round that geometry reports is correct on both shooter and
victim, 8 for 8, including three headshots. Both ground-truth events come out
right: the wall is rejected, the kill is kept.

The two disagreements are both **non-fatal** hits where geometry names JustCxrPs
and the parser names c0xbr0..TTV. That is the parser's known-defective path:
`attribute_shooter` ranks by which identified weapon fired nearest in time, and
credits a bystander when the real shooter's weapon is unmapped. Which side is
wrong is not settled here.

### Why this matters for issue #28

Weapon-entity-to-player ownership has nine ruled-out avenues. This is a tenth
that works on the round tested: firing origin identifies the shooter, and the
ray plus occlusion test identifies the victim, with every kill correct. It is
measured on one round of one match and is not a shipped attribution path.

### Open after session 3

1. The two non-fatal disagreements at round clock 2:45 and 1:08 to 1:13. Watching
   them in the replay would settle whether the geometry or the parser is wrong,
   and a parser error there is a concrete issue #28 defect with a reproduction.
2. Body-part decoding is reopened, not closed. The impact point is the wrong
   field for it; per-limb positions would need the `BMA`/`BMB` bone records
   composed into world space.
3. Thresholds 0.40 m and 0.30 m are fitted to two events on one round. They need
   a wider ground-truth set before any of this ships.
4. Position traces come from keyframes, so a fast-moving target carries error
   between samples, unquantified here.

## Session 4 (2026-08-25): the record framing, decoded

Run before the shot-rays spec (`docs/specs/2026-08-25-shot-rays-design.md`),
to answer the one question session 1 left for productionization: what
contains the ray entries. Reproduction: `tools/research/scratch_rays_framing.py`
on Oregon R01 to R03 (`Match-2026-08-24_17-44-55-48452`) and the ranked Chalet
round `Match-2026-07-18_19-32-53-22740-R01`.

### The container is a walked movement record with a fixed tag

Every byte-shape entry from session 1 sits inside a record that
`recparser.movement.walk_movement` already frames, under the 8-byte payload
tag `607385fe 38010100`. Verbatim, entries by enclosing tag:

```
Oregon R01: entries=109  607385fe38010100: 108, 607385fefc1f4694: 1 (the spawn entry)
Oregon R02: entries=515  607385fe38010100: 515
Oregon R03: entries=1014 607385fe38010100: 1012, 38080000: 1, 38060000: 1
Ranked R01: entries=6103 607385fe38010100: 3650, b8080006: 424, 38040500: 239,
            b8080016: 232, b808000e: 196, 30060000: 193, ...
```

No entry falls outside a walked record. The 2,453 ranked entries under other
tags are the non-shot emissions sessions 1 and 2 had to filter by shape; the
tag test excludes them by construction.

The tagged record is a periodic weapon-state channel, one handle per weapon
entity (1 handle in each solo round; 13 handles for 10 players in ranked),
emitting a 130 to 155 byte idle form most of the time: 2,680 records in
Oregon R01 for 108 ray items.

### Layout and item grammar

Payload: 122-byte header, then a count byte, then items of a kind byte, two
more bytes, and a kind-sized payload. Sizes: `02` is 2 x its third byte,
`03` is 0, `04` is 4, `06` (the ray) is 44, `0a` is 12. Coverage, verbatim:

```
Oregon R01: tagged=2680 clean=2680 remainder=0
Oregon R02: tagged=191  clean=189  remainder=2  ('0000803f00000000', 2)
Oregon R03: tagged=283  clean=281  remainder=2  ('0000803f00000000', 2)
Ranked R01: tagged=11530 clean=11490 remainder=40 ('0000803f00000000', 39), ('0000803f6666263f', 1)
```

Every remainder is a single-item record whose `0a 05 00` item is followed by
8 unconsumed bytes, and none of those records carries a ray. Unknown item
kinds: none in any round.

The 50-byte stride of session 1 was the 44-byte `06` payload plus the
`03 10 00` empty slot and the next item's 3-byte head. The `d39b6809` value
session 1 called a marker is the header u32 at +106: identical on both R4-C
rounds, `16ded0f7` on the PDW9 round, and 13 distinct values for the 13
ranked handles. That is a weapon-type id candidate, unread here.

### Bullets: consecutive identical direction per handle

Within one handle, consecutive ray items with byte-identical direction are
samples of one bullet. Verbatim bullet counts against the written ground truth:

```
Oregon R01: ray items=108  bullets=14   (GT: 14 trigger pulls)
Oregon R02: ray items=515  bullets=51   (GT: 24 + 25 dump rounds; the 2 extra are
            single shots at clock 1789.100 and 1782.989, before both dumps)
Oregon R03: ray items=1012 bullets=94   (GT: 51 + 43 dump rounds)
Ranked R01: ray items=3649 bullets=431 over 13 handles
            (93, 89, 73, 60, 34, 31, 27, 12, 7, 2, 1, 1, 1)
```

Samples per bullet run 5 to 11 solo and 1 to 15 ranked. Session 2's grouping
(direction key with a 20 KB offset window, no handle key) gives 488 on the
same ranked ray items, because handles interleave inside the window and split
bullets. Issue #39's concern that a moving shooter fragments a trigger pull is
answered: a bullet's direction is frozen at fire, and the next bullet differs
by recoil, so identical direction is the bullet, not the pull.

### Timing

Each tagged record's tick-group frame goes through
`recparser.positions.build_bridge`, the production path. Every ray in all
four rounds received a clock time (none missing).

### The sentinel is not bit-exact

Oregon's no-hit value occurs as both 500.2000732421875 and 500.1999206542969
(R01: 10 and 12 items; R02 max 500.1999207). Chalet's is exactly 150.0, and
the shipped decoder later found it arriving one or two float32 ulps below
150.0 as well. The spec therefore nulls `rangeM` for any value that rounds to
150.00 rather than by a value table.

### Other measurements

- `+32 minus +36`: 0.65 m on the R4-C rounds, 0.58 m on the PDW9 round, 0.78
  to 0.86 m in ranked. Per weapon, so a muzzle or camera offset candidate.
- Entry `+40 u32`: always 1 in the solo rounds; {1: 1641, 2: 1302, 4: 688,
  3: 12, 255: 6} in ranked. Undecoded.
- Header `+17` carries a second handle that is not a pawn handle. Searching
  tag handles inside pawn record payloads found only incidental hits (at
  most 22, on the handle's own records), so the weapon-to-pawn ownership link
  is still not found. That link stays the next avenue for issue #28.
- Five lone zero-direction ray samples exist in the corpus (found by the
  shipped gate); they sit between bullets with range 0.0 and are not bullets.

### Open after session 4

1. The `+106` weapon-type candidate against `loadouts`.
2. The `+17` handle and the ownership link.
3. The `0a` and `02` item payloads, and the 8-byte remainder after a lone
   `0a 05 00` item.
4. The entry `+40` values 2, 3, 4 and 255 seen only in ranked.
5. What the zero-direction samples are.

## Session 5 (2026-08-25): the weapon-to-pawn ownership link, and two closed leads

Three spikes after shotRays shipped (0.3.0), toward issue #28 (shooter ownership)
and issue #39 Part 2 (firing origin as the attribution path). Reproduction scripts
ran against the Border custom sample, the Saved GT Matches corpus and the live
MatchReplay 5v5 rounds. No replay watching was involved.

### Spike 1: the ownership link is in the file (FOUND)

The +17 handle lead from session 4 is falsified as the pawn link. Each ray
channel's +17 handle is a distinct per-weapon partner entity (ray 59e502f0 ->
44e202f0) with its own `617385fe` creation record; it never appears inside a pawn
record.

The link lives in a different record: a `607385fe f014` ownership record, part of a
sub-tag family (`f0140101`, `f0140001`, `f0140102` observed), owned by each ray-item
channel. The record's own movement handle equals the handle the bullets are keyed by,
so the map keys by it. The pawn handle appears twice in the payload (at +12 and +50 in
the 146 and 175 byte forms, at +16 and +54 in the 196 byte form), and the decode takes
the pawn as the handle that repeats at least twice, which is offset-independent and
covers every sub-tag form. Extracting (ray, pawn) pairs from these records gives a
unique map: on the ranked round, 13 ray handles onto 10 pawns, every pawn covered, a
player's primary and secondary sharing that player's pawn (4f0600f0 and 6a0600f0 both
onto d60b00f0).

The initial fixed `+20` / single-`f0140101` reading was falsified on the Oregon solo
round: its bullets are keyed by channel 59e502f0, whose own ownership record uses
sub-tag `f0140001`, while the `f0140101` record there names the secondary weapon
entity. That is why the shipped decode keys by the record's own handle over the whole
`f014` family, and takes the twice-repeated pawn, rather than reading a fixed offset in
a single sub-tag.

Confirmed across 14 matches (Border sample, GT corpus, two MatchReplay setups):
every ray handle received a pawn in all 14; all 10 pawns were covered in 13 of 14
(the one 9-of-10 is a player who fired no ray-emitting weapon that round); the
record-own-handle key with the twice-repeated pawn resolved a single pawn per ray
handle in every match. Internal
consistency: where two confident-geometry handles share a linked pawn, they agree
on the geometric shooter in every case tested (for example 8 of 8, 7 of 7 per
round).

Validation against the shipped geometric attribution (ranked R01): the link and
geometry give the same shooter on all 9 ray handles where geometry is confident
(5 or more bullets). The four apparent disagreements are never contradictions: two
are a pawn (51e80ff0) that `positions` left unnamed while geometry and the link
agree it fired, and two are handles with 1 to 2 bullets where geometry is
indeterminate and the link names the same pawn its confident sibling resolved.

Consequence for issue #28: the file carries ray-entity to pawn ownership directly,
exactly, with no geometry. Combined with the existing pawn to player step this is a
shooter attribution that needs no origin heuristic and covers pawns geometry and
`positions` leave blank. The remaining weak link is pawn to player naming (issue
#37), not ray to pawn.

Undecoded in the `f014` ownership record: the sub-tag's meaning, the two f32 pairs
near +28 and +36, and the fields after the second pawn copy.

### Spike 2: +106 is a per-instance id, not a weapon-type id (NEGATIVE)

Joining each ray channel's +106 value to its attributed shooter's loadout across
Oregon and the ranked round: every weapon that recurs carries a different +106 each
time (MP7 three values; 9x19VSN, AK-12, K1A, M590A1, MP5K and Mk 14 EBR two each).
The low 16 bits also collide across weapons. So +106 is a per-weapon-instance id,
unique per entity per round. The session-4 observation that it matched (d39b6809)
on both Oregon R4-C rounds was a within-session coincidence. The lead is moot in
any case: the weapon per ray already follows from the ownership link
(ray to pawn to player to `loadouts`), so +106 adds no decoding value.

### Spike 3: Part 2 kill cross-check is bottlenecked by issue #37 (INCONCLUSIVE)

For each Kill event (killer, victim, time) on the ranked round, take the
link-attributed ray nearest the kill whose shooter is the killer, and test whether
its direction from the firing origin passes within 1.5 m of the victim's traced
position. Of 22 kills: 6 the ray points at the victim, 2 the ray misses, 10 blocked
before the ray step because `positions` never named the killer's or victim's pawn
(issue #37; R03 alone is 5 of 6 killers unnamed), 1 a genuine non-bullet kill
(Nitro Cell) with correctly no ray, and about 3 named gun killers with no ray inside
the 2 s window. So roughly half the kills cannot be evaluated at all for lack of a
pawn name; where the chain runs, the ray points at the victim about 6 of 11 times.
With only the server kill feed as truth (no hand-written ground truth on that
round) this is suggestive, not validation.

### Cross-spike conclusion

The ray decode and the ownership link are solid and stable across the corpus. The
limiting factor for a named-shooter attribution, and the reason Part 2 stalls, is
the same: pawn to player naming (issue #37). +106 is a dead end. The productionizable
result is the ownership link as the issue #28 attribution path; the geometric-origin
path of Part 2 is weaker and need not be productionized on its own.

## Session 6 (2026-08-27): bullets linked to hits by geometry, and the target block

Spec `docs/specs/2026-08-27-shot-rays-hit-link-design.md`, issue #40. Every
number here was measured on 2026-08-27 before the spec was written.

### Names are unreliable on both sides of the link

On the Chalet ranked match (5 rounds, 116 hits, 1491 rays) a ray of some shooter
sits within 150 ms of 107 of 116 hits, but 41 of those windows hold rays from
more than one named shooter, and the nearest-in-time ray points at the victim
within 10 degrees only 44 of 82 times. Among the 69 hits where geometry picks a
ray with names on both sides, `hits[].shooter` and the ray's shooter disagree 16
times, 8 on fatal hits. Fatal-hit shooters are kill-feed verified, so in those 8
the ray's pawn name is wrong (issue #37); the pairs are systematic
(`c0xbr0..TTV` against `JustCxrPs`). The non-fatal disagreements are issue #28.
The shipped rule therefore uses no names.

### The rule, and what chose the constants

Victim as a 1.8 m vertical body segment above the trace root; candidate rays
within 0.5 s; the smallest angle from the aim direction to the segment wins
within 10 degrees; each hit and each ray claimed once. A single feet-level point
put the 1v1's two downward leg shots (3.3 m, pitch -12.6) at 10.1 and 10.4
degrees; the segment puts them at 4.8 and 6.2. On Chalet the segment rule links
81 of 93 traced hits (median 0.6 degrees, p75 2.2), identical at 5 or 10
degrees and at 1.6, 1.8 or 2.0 m.

Occlusion (victim no farther than `rangeM` + 0.3 m) removes 3 of the links and
a third of all targets, because `rangeM` stops at penetrable cover. Not applied.

### Ground truth

Controlled 1v1 Border `Match-2026-08-23_18-32-46-18252`, 8 hits written down:
every hit that has a ray links, 4 of 4, largest angle 6.2 degrees. The other 4
hits have no ray of any shooter within 0.5 s and coincide exactly with the 4
`shots[]` entries with no ray within 0.3 s: round 1 at clock 1725.7 and 1726.8,
round 2 at 1721.5 (the Kapkan headshot kill) and 1727.5. Rounds hold 122 and 98
rays against 130 and 108 counted shots.

**The ray channel misses bullets that the ammo decrement records.** Part 1
validated bullet counts only on the Oregon solo rounds, one weapon dumping
magazines at a wall. Which records carry the missing engagement bullets is open
and is the ceiling on `hitLink`. It is a decode gap, not a format limit.

Oregon solo `Match-2026-08-24_17-44-55-48452`: no links, no targets.

### Three defects the implementation surfaced

The target block excludes the shooter's own trace, and the first version did it
by dropping every trace within 1.5 m of the firing origin. That radius is wider
than a point-blank engagement: on the 1v1 a victim standing 1.49 m away was
dropped along with the shooter and the bullet got no target. Only the single
nearest trace is dropped now, so anyone else in the room stays a candidate.

Deaths are recorded at whole seconds, which makes a victim look dead before the
bullet that killed them. A killing shot fired at 112.961 saw its victim already
dead at 113.0 on the countdown clock, so the living-players filter removed the
one player the bullet was pointed at. A ray that carries a geometric hit link
now takes the linked victim as its target by construction, ahead of the filter.
Separately, unattributed traces are never candidates: before that rule one
ranked match produced targets with empty player names.

Dropping the nearest trace is still not enough to keep a shooter out of their own
sights: a moving shooter's interpolated root can sit more than 1.5 m from the
muzzle, and on Chalet 20 of 1491 rays then targeted the player who fired them,
every one of them attributed by the ownership handle. A ray with a known shooter
now excludes that name too. Chalet targets fall from 1019 to 1007; 20 rays that
targeted their own shooter lost their target and 8 moved to a different player.
The corpus `rayTarget` floor moves from 75.56 to 75.12 (14828 of 19739 rays),
re-seeded on the same unreleased branch that seeded it. The target of a linked
ray is true by construction, so the divergence is now counted instead:
`linkedVictimNotClosest`
is 3 of the 81 geometric links on Chalet.

### Open after session 6

- The missing-bullet records above (issue to be filed against Part 1).
- The 8 fatal-hit pawn-name conflicts as a lead on issue #37.
- Occlusion as an optional flag on `target`.
