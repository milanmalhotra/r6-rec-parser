# Phase 5 Recoil and Bullet Spread Research Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Find, in the `.rec` stream, a per-shot record carrying bullet direction or impact, so bullet spread and recoil compensation become measurable.

**Architecture:** Four committed research instruments, each independently tested against synthetic byte streams, then a research execution pass that runs them against a controlled recording whose ground truth is already fixed in writing. Three independent lenses (shot-anchored tag census, blind f32 triple scan, weapon-entity sweep) feed one shared correlation gate that decides whether a candidate survives.

**Tech Stack:** Python 3.14+, stdlib only (`struct`, `json`, `pathlib`, `collections`). pytest for tests, dev-only. No numpy, no PIL, in anything this plan creates.

**Spec:** `docs/specs/2026-08-24-phase-5-recoil-research-kickoff.md`

## Global Constraints

- Run everything via `venv\Scripts\python`. Bare `python` on this machine is a broken 3.8.
- Zero runtime dependencies. pytest is dev-only. Do not add packages. Do not import numpy or PIL in any file this plan creates, even though `tools/research/border_calibration.py` does.
- **Never commit `.rec` files or decompressed streams.** Test fixtures are synthetic bytes built in test code. Integration tests `skipif` when the real sample is absent.
- Work on branch `research/phase-5-recoil-kickoff`. Never commit to `master`.
- Ground truth file, already committed: `tools/research/ground_truth/recoil/2026-08-24-oregon-recoil.json`. It is the authority on what was fired and when. Do not edit it to make a correlation work.
- Controlled recording: match `63c7aaf3-8cb6-4071-b922-4c873183635f`, folder `Match-2026-08-24_17-44-55-48452` under `C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege\MatchReplay`. R01 is discovery, R02 and R03 are validation.
- Round clock counts **down**. `Shot.time_in_seconds` is `ev.ms / 1000` where `ms` is round-clock milliseconds remaining, so **larger means earlier**. Sorting shots ascending sorts them backwards in time.
- Style: American English. No emoji. No em dash, en dash, or spaced hyphen as sentence punctuation, in code, comments, docs, or commit messages.
- Code comments: short, about the code, never about how you arrived at it. Never reference a GitHub issue or PR number in a code comment. One-line comments are `# comment`, never a one-line docstring standing in for one.
- Research instruments live in `tools/research/` and get a `tests/test_*.py` with synthetic-byte tests, matching `tools/research/mine_signatures.py` and `tests/test_mine_signatures.py`.
- Findings go in `docs/research/phase-5-findings.md`. Negative results are recorded as "not yet decoded", never "not recoverable".

---

## File Structure

| File | Responsibility |
|---|---|
| `tools/research/recoil_gt.py` | Load the ground-truth JSON, expose labeled shots, align them to parsed shot times. Pure data, no stream access. |
| `tools/research/recoil_census.py` | Lens A. Rank candidate byte signatures by how strongly they cluster around known shot times. |
| `tools/research/recoil_triple_scan.py` | Lens B. Sweep the stream for f32 triples, read as unit directions and as world points. |
| `tools/research/recoil_correlate.py` | The shared falsification gate. Given per-shot triples plus labels, decide whether the vertical axis separates up-clamp from down-clamp and whether the horizontal agrees with decoded yaw. |
| `tests/test_recoil_gt.py` | Synthetic tests for the loader and aligner. |
| `tests/test_recoil_census.py` | Synthetic tests for the census, including a planted signature. |
| `tests/test_recoil_triple_scan.py` | Synthetic tests for both readings of the triple scan. |
| `tests/test_recoil_correlate.py` | Synthetic tests for the gate, including the case it must reject. |
| `docs/research/phase-5-findings.md` | Session record. Created in Task 5. |

Tasks 1 through 4 build instruments and are fully deterministic. Tasks 5 through 7 are research execution: their deliverable is a recorded finding, and **their outcome is genuinely unknown at planning time**. Task 5 ends at a decision point that routes to Task 6 or Task 7. This is stated plainly rather than dressed up as prespecified work.

---

### Task 1: Ground-truth loader and anchor alignment

Turns the notes into a reusable instrument and locks in the alignment that every later task depends on.

**Files:**
- Create: `tools/research/recoil_gt.py`
- Test: `tests/test_recoil_gt.py`

**Interfaces:**
- Consumes: `tools/research/ground_truth/recoil/2026-08-24-oregon-recoil.json` (already committed).
- Produces:
  - `LabeledShot` dataclass with fields `clock_secs: int`, `aim: str`, `target: int | None`, `ads: bool`, `spot: str | None`, `block`, and `matched_secs: float | None`.
  - `load_ground_truth(path: Path) -> dict`
  - `labeled_shots(gt: dict, round_key: str) -> list[LabeledShot]`
  - `align_shots(labeled: list[LabeledShot], shot_secs: list[float], tol: float = 3.0) -> tuple[list[LabeledShot], list[float]]` returning labeled shots with `matched_secs` populated, plus the file shot times that matched nothing.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_recoil_gt.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.recoil_gt import (  # noqa: E402
    LabeledShot, align_shots, labeled_shots, load_ground_truth,
)

GT_PATH = (Path(__file__).resolve().parents[1]
           / "tools" / "research" / "ground_truth" / "recoil"
           / "2026-08-24-oregon-recoil.json")


def test_labeled_shots_picks_only_shot_events():
    gt = load_ground_truth(GT_PATH)
    shots = labeled_shots(gt, "R01")
    assert len(shots) == 14
    assert shots[0].aim == "up-clamp"
    assert shots[0].clock_secs == 1792
    assert shots[2].aim == "level" and shots[2].target == 1


def test_align_matches_nearest_within_tolerance():
    labeled = [LabeledShot(clock_secs=100, aim="up-clamp", target=None,
                           ads=True, spot="P1", block=1),
               LabeledShot(clock_secs=90, aim="down-clamp", target=None,
                           ads=True, spot="P1", block=1)]
    matched, unmatched = align_shots(labeled, [100.6, 90.4])
    assert matched[0].matched_secs == 100.6
    assert matched[1].matched_secs == 90.4
    assert unmatched == []


def test_align_reports_missing_and_extra():
    labeled = [LabeledShot(clock_secs=100, aim="up-clamp", target=None,
                           ads=True, spot="P1", block=1)]
    matched, unmatched = align_shots(labeled, [80.0])
    assert matched[0].matched_secs is None
    assert unmatched == [80.0]


def test_align_does_not_reuse_one_file_shot_twice():
    labeled = [LabeledShot(clock_secs=100, aim="a", target=None, ads=True,
                           spot=None, block=1),
               LabeledShot(clock_secs=101, aim="b", target=None, ads=True,
                           spot=None, block=1)]
    matched, unmatched = align_shots(labeled, [100.5])
    assigned = [m.matched_secs for m in matched if m.matched_secs is not None]
    assert len(assigned) == 1
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_recoil_gt.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.research.recoil_gt'`

- [ ] **Step 3: Write the implementation**

```python
# tools/research/recoil_gt.py
"""Controlled recoil-recording ground truth: loads the hand-written notes and
aligns them to parsed shot times. The round clock counts DOWN, so a larger
clock value is earlier in real time.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\recoil_gt.py <parsed-round.json> --round R01
"""
import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HERE = Path(__file__).resolve().parent
DEFAULT_GT = HERE / "ground_truth" / "recoil" / "2026-08-24-oregon-recoil.json"


@dataclass
class LabeledShot:
    clock_secs: int
    aim: str
    target: int | None
    ads: bool
    spot: str | None
    block: object
    matched_secs: float | None = field(default=None)


def load_ground_truth(path: Path = DEFAULT_GT) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def labeled_shots(gt: dict, round_key: str) -> list[LabeledShot]:
    out = []
    for e in gt["rounds"][round_key]["events"]:
        if e.get("kind") != "shot":
            continue
        out.append(LabeledShot(clock_secs=e["clockSecs"], aim=e["aim"],
                               target=e.get("target"), ads=bool(e.get("ads")),
                               spot=e.get("spot"), block=e.get("block")))
    return out


def align_shots(labeled: list[LabeledShot], shot_secs: list[float],
                tol: float = 3.0) -> tuple[list[LabeledShot], list[float]]:
    """Greedy nearest match, closest pair first, each file shot used once.
    Greedy-by-distance rather than in order: a missing shot in the middle
    would otherwise cascade every later pairing off by one."""
    pairs = sorted(
        ((abs(s - lab.clock_secs), li, si)
         for li, lab in enumerate(labeled)
         for si, s in enumerate(shot_secs)
         if abs(s - lab.clock_secs) <= tol))
    used_lab: set[int] = set()
    used_shot: set[int] = set()
    for _, li, si in pairs:
        if li in used_lab or si in used_shot:
            continue
        used_lab.add(li)
        used_shot.add(si)
        labeled[li].matched_secs = shot_secs[si]
    unmatched = [s for si, s in enumerate(shot_secs) if si not in used_shot]
    return labeled, unmatched


def main() -> int:
    ap = argparse.ArgumentParser(description="align ground truth to parsed shots")
    ap.add_argument("parsed", type=Path, help="parsed round JSON from recparser")
    ap.add_argument("--round", dest="round_key", required=True)
    ap.add_argument("--gt", type=Path, default=DEFAULT_GT)
    ap.add_argument("--tol", type=float, default=3.0)
    args = ap.parse_args()

    d = json.loads(args.parsed.read_text(encoding="utf-8"))
    shot_secs = sorted((s["timeSecs"] for s in d["shots"]), reverse=True)
    labeled = labeled_shots(load_ground_truth(args.gt), args.round_key)
    matched, unmatched = align_shots(labeled, shot_secs, args.tol)
    for lab in matched:
        got = ("%9.3f (dt %+.2fs)" % (lab.matched_secs, lab.matched_secs - lab.clock_secs)
               if lab.matched_secs is not None else "MISSING")
        label = lab.aim + ("" if lab.target is None else " target%d" % lab.target)
        print("  GT %6d  %-22s -> %s" % (lab.clock_secs, label, got))
    print("file shots matching no ground-truth shot: %d" % len(unmatched))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `venv\Scripts\python -m pytest tests/test_recoil_gt.py -v`
Expected: PASS, 4 tests.

- [ ] **Step 5: Verify against the real recording**

Parse R01 to a scratch file, then run the CLI. Write the parsed JSON outside the repo so no decompressed match data can be committed:

```bash
venv/Scripts/python -m recparser --lenient \
  "C:/Program Files (x86)/Steam/steamapps/common/Tom Clancy's Rainbow Six Siege/MatchReplay/Match-2026-08-24_17-44-55-48452/Match-2026-08-24_17-44-55-48452-R01.rec" \
  -o "$TMPDIR/R01.json"
venv/Scripts/python tools/research/recoil_gt.py "$TMPDIR/R01.json" --round R01
```

Expected: 13 of 14 matched, every `dt` between +0.1s and +1.5s, the single MISSING being the 1792 up-clamp, and 0 file shots matching nothing. If anything else comes out, stop and report rather than adjusting the tolerance.

- [ ] **Step 6: Commit**

```bash
git add tools/research/recoil_gt.py tests/test_recoil_gt.py
git commit -m "research: add recoil ground-truth loader and shot aligner"
```

---

### Task 2: Lens A, shot-anchored differential census

Ranks candidate byte signatures by how strongly they cluster around known trigger pulls. The sharp prior: a record firing once per shot appears about 14 times in R01, so the count filter alone eliminates almost everything.

**Files:**
- Create: `tools/research/recoil_census.py`
- Test: `tests/test_recoil_census.py`

**Interfaces:**
- Consumes: `recparser.proplog.ClockTable` and `find_all`; `tools.research.dump_records.load_stream`; `tools.research.mine_signatures.mine_ngrams`.
- Produces:
  - `Candidate` dataclass: `sig: bytes`, `total: int`, `in_window: int`, `frac: float`, `baseline: float`, `enrichment: float`.
  - `window_coverage(shot_ms: list[int], window_ms: int, span: tuple[int, int]) -> float`
  - `census(stream: bytes, clock, shot_ms: list[int], sigs: list[bytes], window_ms: int = 500) -> list[Candidate]` sorted by enrichment descending.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_recoil_census.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recparser.proplog import ClockTable  # noqa: E402
from tests._stream_builders import _clock_record  # noqa: E402
from tools.research.recoil_census import census, window_coverage  # noqa: E402

PLANT = bytes.fromhex("deadbeef")
NOISE = bytes.fromhex("01020304")


def test_window_coverage_merges_overlapping_windows():
    # Two shots 100ms apart with 500ms windows cover one merged 1100ms span.
    assert window_coverage([2000, 1900], 500, (1000, 3000)) == 1100 / 2000


def test_window_coverage_clamps_to_span():
    assert window_coverage([1000], 500, (900, 1100)) == 1.0


def _stream_with(plant_at_ms, noise_at_ms, tick_ms):
    """Clock records every tick_ms, counting down, with PLANT or NOISE
    inserted immediately after the clock record for the listed ms values."""
    out = b""
    for ms in tick_ms:
        out += _clock_record(ms)
        if ms in plant_at_ms:
            out += PLANT
        if ms in noise_at_ms:
            out += NOISE
    return out


def test_census_ranks_shot_clustered_signature_first():
    ticks = list(range(3000, 0, -100))
    shots = [2000, 1500, 1000]
    stream = _stream_with(set(shots), set(ticks[::4]), ticks)
    clock = ClockTable(stream)
    out = census(stream, clock, shots, [PLANT, NOISE], window_ms=200)
    assert out[0].sig == PLANT
    assert out[0].in_window == 3
    assert out[0].frac == 1.0
    assert out[0].enrichment > out[1].enrichment


def test_census_reports_zero_enrichment_for_absent_signature():
    ticks = list(range(3000, 0, -100))
    stream = _stream_with(set(), set(), ticks)
    clock = ClockTable(stream)
    out = census(stream, clock, [2000], [PLANT], window_ms=200)
    assert out[0].total == 0
    assert out[0].enrichment == 0.0
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_recoil_census.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.research.recoil_census'`

- [ ] **Step 3: Write the implementation**

```python
# tools/research/recoil_census.py
"""Lens A: rank candidate byte signatures by how strongly they cluster around
known trigger pulls. A record that fires once per shot appears about as many
times as there were shots, so --min-count/--max-count does most of the
filtering before enrichment is even computed.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\recoil_census.py <file.rec> --shots <parsed.json> [--window-ms 500]
"""
import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.proplog import ClockTable, find_all  # noqa: E402
from tools.research.dump_records import load_stream  # noqa: E402
from tools.research.mine_signatures import KNOWN_SIGNATURES, mine_ngrams  # noqa: E402


@dataclass
class Candidate:
    sig: bytes
    total: int
    in_window: int
    frac: float
    baseline: float
    enrichment: float


def window_coverage(shot_ms: list[int], window_ms: int,
                    span: tuple[int, int]) -> float:
    """Fraction of the round covered by the union of the shot windows. This is
    the null hypothesis a signature's in-window fraction is scored against."""
    lo, hi = span
    if hi <= lo:
        return 0.0
    spans = sorted((max(lo, m - window_ms), min(hi, m + window_ms))
                   for m in shot_ms)
    covered, cur_lo, cur_hi = 0, None, None
    for a, b in spans:
        if b <= a:
            continue
        if cur_hi is None or a > cur_hi:
            if cur_hi is not None:
                covered += cur_hi - cur_lo
            cur_lo, cur_hi = a, b
        else:
            cur_hi = max(cur_hi, b)
    if cur_hi is not None:
        covered += cur_hi - cur_lo
    return covered / (hi - lo)


def census(stream: bytes, clock: ClockTable, shot_ms: list[int],
           sigs: list[bytes], window_ms: int = 500) -> list[Candidate]:
    table_ms = [ms for _, ms in clock._table]
    span = (min(table_ms), max(table_ms))
    baseline = window_coverage(shot_ms, window_ms, span)
    out = []
    for sig in sigs:
        offsets = list(find_all(stream, sig, start=clock.region_start))
        stamps = [clock.ms_at(o) for o in offsets]
        stamps = [m for m in stamps if m is not None]
        hits = sum(1 for m in stamps
                   if any(abs(m - s) <= window_ms for s in shot_ms))
        total = len(stamps)
        frac = (hits / total) if total else 0.0
        enrich = (frac / baseline) if (baseline and total) else 0.0
        out.append(Candidate(sig, total, hits, frac, baseline, enrich))
    out.sort(key=lambda c: (c.enrichment, c.in_window), reverse=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rec", type=Path)
    ap.add_argument("--shots", type=Path, required=True,
                    help="parsed round JSON, for its shots[].timeSecs")
    ap.add_argument("--window-ms", type=int, default=500)
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--min-count", type=int, default=8)
    ap.add_argument("--max-count", type=int, default=60)
    ap.add_argument("--top", type=int, default=40)
    args = ap.parse_args()

    stream = load_stream(args.rec)
    clock = ClockTable(stream)
    parsed = json.loads(args.shots.read_text(encoding="utf-8"))
    shot_ms = [int(round(s["timeSecs"] * 1000)) for s in parsed["shots"]]

    counts = mine_ngrams(stream, n=args.n, known=KNOWN_SIGNATURES)
    sigs = [g for g, c in counts.items()
            if args.min_count <= c <= args.max_count]
    print("shots: %d | candidate signatures in count band: %d"
          % (len(shot_ms), len(sigs)))
    for c in census(stream, clock, shot_ms, sigs, args.window_ms)[:args.top]:
        print("  %s  total=%4d  in_window=%4d  frac=%.3f  baseline=%.3f  enrich=%6.2f"
              % (c.sig.hex(), c.total, c.in_window, c.frac, c.baseline, c.enrichment))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `venv\Scripts\python -m pytest tests/test_recoil_census.py -v`
Expected: PASS, 4 tests.

- [ ] **Step 5: Commit**

```bash
git add tools/research/recoil_census.py tests/test_recoil_census.py
git commit -m "research: add shot-anchored signature census"
```

---

### Task 3: Lens B, blind f32 triple scan

Independent of tags entirely, so it still finds the record if its signature also fires at non-shot moments. Reads each triple two ways, because the file may store a direction or an impact point and we do not yet know which.

**Files:**
- Create: `tools/research/recoil_triple_scan.py`
- Test: `tests/test_recoil_triple_scan.py`

**Interfaces:**
- Consumes: `recparser.proplog.ClockTable`; `tools.research.dump_records.load_stream`.
- Produces:
  - `Triple` dataclass: `offset: int`, `ms: int | None`, `x: float`, `y: float`, `z: float`, `norm: float`.
  - `iter_triples(stream: bytes, start: int = 0) -> Iterator[Triple]` covering all four byte alignments.
  - `unit_triples(stream: bytes, start: int = 0, tol: float = 0.01) -> list[Triple]`
  - `near_point_triples(stream, start, center, max_dist, min_dist=0.5) -> list[Triple]`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_recoil_triple_scan.py
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.recoil_triple_scan import (  # noqa: E402
    iter_triples, near_point_triples, unit_triples,
)


def test_unit_triples_finds_planted_direction_at_any_alignment():
    for pad in range(4):
        stream = b"\x00" * pad + struct.pack("<fff", 0.0, 0.0, 1.0) + b"\xff" * 8
        found = unit_triples(stream)
        assert any(abs(t.z - 1.0) < 1e-6 and abs(t.x) < 1e-6 for t in found), pad


def test_unit_triples_rejects_non_unit_vectors():
    stream = struct.pack("<fff", 3.0, 4.0, 5.0)
    assert unit_triples(stream) == []


def test_unit_triples_rejects_all_zero_triple():
    assert unit_triples(b"\x00" * 12) == []


def test_iter_triples_skips_non_finite_values():
    stream = (struct.pack("<fff", float("nan"), 0.0, 1.0)
              + struct.pack("<fff", 0.0, 0.0, 1.0))
    found = list(iter_triples(stream))
    assert found, "the trailing finite triple must still be yielded"
    assert all(t.norm == t.norm for t in found)
    assert all(math.isfinite(t.x) for t in found)


def test_near_point_triples_filters_by_distance():
    stream = (struct.pack("<fff", 10.0, 10.0, 0.0)
              + struct.pack("<fff", 500.0, 500.0, 0.0))
    found = near_point_triples(stream, 0, (12.0, 10.0, 0.0), max_dist=10.0)
    assert len(found) == 1
    assert abs(found[0].x - 10.0) < 1e-6
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_recoil_triple_scan.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.research.recoil_triple_scan'`

- [ ] **Step 3: Write the implementation**

```python
# tools/research/recoil_triple_scan.py
"""Lens B: sweep the stream for consecutive f32 triples, read either as a unit
direction or as a world point near a known position. Every byte offset is
tried, not every fourth: records are not guaranteed aligned to the stream
start, and a 4-aligned sweep would miss three quarters of them.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\recoil_triple_scan.py <file.rec> [--mode unit] [--tol 0.01]
"""
import argparse
import math
import struct
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.proplog import ClockTable  # noqa: E402
from tools.research.dump_records import load_stream  # noqa: E402

_F3 = struct.Struct("<fff")


@dataclass
class Triple:
    offset: int
    ms: int | None
    x: float
    y: float
    z: float
    norm: float


def iter_triples(stream: bytes, start: int = 0) -> Iterator[Triple]:
    end = len(stream) - 12
    for off in range(start, end + 1):
        x, y, z = _F3.unpack_from(stream, off)
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            continue
        yield Triple(off, None, x, y, z, math.sqrt(x * x + y * y + z * z))


def unit_triples(stream: bytes, start: int = 0, tol: float = 0.01) -> list[Triple]:
    return [t for t in iter_triples(stream, start)
            if abs(t.norm - 1.0) <= tol and t.norm > 0.0]


def near_point_triples(stream: bytes, start: int, center: tuple[float, float, float],
                       max_dist: float, min_dist: float = 0.5) -> list[Triple]:
    cx, cy, cz = center
    out = []
    for t in iter_triples(stream, start):
        d = math.sqrt((t.x - cx) ** 2 + (t.y - cy) ** 2 + (t.z - cz) ** 2)
        if min_dist <= d <= max_dist:
            out.append(t)
    return out


def stamp(triples: list[Triple], clock: ClockTable) -> list[Triple]:
    for t in triples:
        t.ms = clock.ms_at(t.offset)
    return triples


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rec", type=Path)
    ap.add_argument("--mode", choices=("unit",), default="unit")
    ap.add_argument("--tol", type=float, default=0.01)
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()

    stream = load_stream(args.rec)
    clock = ClockTable(stream)
    found = stamp(unit_triples(stream, clock.region_start, args.tol), clock)
    print("unit triples in live region: %d" % len(found))
    for t in found[:args.limit]:
        print("  off=%8d ms=%-9s (%8.4f,%8.4f,%8.4f) |v|=%.5f"
              % (t.offset, t.ms, t.x, t.y, t.z, t.norm))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

Note on runtime: `iter_triples` walks every byte offset, so a multi-megabyte stream takes tens of seconds. That is acceptable for a research instrument. Do not optimize it before it has found something.

- [ ] **Step 4: Run the test to verify it passes**

Run: `venv\Scripts\python -m pytest tests/test_recoil_triple_scan.py -v`
Expected: PASS, 5 tests.

- [ ] **Step 5: Commit**

```bash
git add tools/research/recoil_triple_scan.py tests/test_recoil_triple_scan.py
git commit -m "research: add blind f32 triple scan"
```

---

### Task 4: The correlation gate

Both lenses funnel into one place that decides whether a candidate survives. Written as an instrument with its own tests so the pass/fail rule cannot drift once results start arriving.

**Files:**
- Create: `tools/research/recoil_correlate.py`
- Test: `tests/test_recoil_correlate.py`

**Interfaces:**
- Consumes: `LabeledShot` from `tools.research.recoil_gt`.
- Produces:
  - `AxisReport` dataclass: `up_mean: float`, `down_mean: float`, `level_mean: float`, `level_spread: float`, `separation: float`, `ordered: bool`, `passes: bool`.
  - `vertical_report(samples: list[tuple[LabeledShot, float]], min_separation: float = 0.5) -> AxisReport`
  - `yaw_agreement(samples: list[tuple[LabeledShot, float]], yaw_at: dict[int, float], tol_deg: float = 20.0) -> float` returning the fraction of level shots whose horizontal angle agrees with decoded yaw.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_recoil_correlate.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.recoil_gt import LabeledShot  # noqa: E402
from tools.research.recoil_correlate import (  # noqa: E402
    vertical_report, yaw_agreement,
)


def _lab(aim, clock, target=None):
    return LabeledShot(clock_secs=clock, aim=aim, target=target, ads=True,
                       spot="P1", block=1)


def test_vertical_report_passes_on_clean_separation():
    samples = [(_lab("up-clamp", 100), 0.95), (_lab("up-clamp", 90), 0.93),
               (_lab("down-clamp", 80), -0.94), (_lab("down-clamp", 70), -0.96),
               (_lab("level", 60, 1), 0.01), (_lab("level", 50, 2), -0.02)]
    r = vertical_report(samples)
    assert r.ordered is True
    assert r.passes is True
    assert r.separation > 1.8


def test_vertical_report_fails_a_frozen_field():
    # The exact shape session 11's bone quaternions produced: identical values
    # across genuinely different look angles.
    samples = [(_lab("up-clamp", 100), 0.5001), (_lab("down-clamp", 90), 0.4999),
               (_lab("level", 80, 1), 0.5000)]
    r = vertical_report(samples)
    assert r.passes is False


def test_vertical_report_fails_when_ordering_is_inverted():
    samples = [(_lab("up-clamp", 100), -0.9), (_lab("down-clamp", 90), 0.9),
               (_lab("level", 80, 1), 0.0)]
    r = vertical_report(samples)
    assert r.ordered is False
    assert r.passes is False


def test_yaw_agreement_counts_only_level_shots():
    samples = [(_lab("level", 100, 1), 10.0), (_lab("level", 90, 2), 100.0),
               (_lab("up-clamp", 80), 999.0)]
    assert yaw_agreement(samples, {100: 12.0, 90: 98.0, 80: 0.0}) == 1.0


def test_yaw_agreement_wraps_around_360():
    samples = [(_lab("level", 100, 1), 359.0)]
    assert yaw_agreement(samples, {100: 1.0}) == 1.0
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_recoil_correlate.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'tools.research.recoil_correlate'`

- [ ] **Step 3: Write the implementation**

```python
# tools/research/recoil_correlate.py
"""The falsification gate for a candidate per-shot field. A candidate survives
only if its vertical component separates up-clamp from down-clamp, in the right
order, by more than the spread seen within the level shots.

The rule lives here, tested, so it cannot be softened after results arrive."""
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.recoil_gt import LabeledShot  # noqa: E402


@dataclass
class AxisReport:
    up_mean: float
    down_mean: float
    level_mean: float
    level_spread: float
    separation: float
    ordered: bool
    passes: bool


def _mean(vals: list[float]) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def vertical_report(samples: list[tuple[LabeledShot, float]],
                    min_separation: float = 0.5) -> AxisReport:
    up = [v for lab, v in samples if lab.aim == "up-clamp"]
    down = [v for lab, v in samples if lab.aim == "down-clamp"]
    level = [v for lab, v in samples if lab.aim == "level"]
    up_m, down_m, lvl_m = _mean(up), _mean(down), _mean(level)
    spread = (max(level) - min(level)) if len(level) > 1 else 0.0
    sep = abs(up_m - down_m)
    ordered = bool(up and down) and up_m > down_m
    passes = ordered and sep >= min_separation and sep > spread
    return AxisReport(up_m, down_m, lvl_m, spread, sep, ordered, passes)


def yaw_agreement(samples: list[tuple[LabeledShot, float]],
                  yaw_at: dict[int, float], tol_deg: float = 20.0) -> float:
    """Fraction of level shots whose candidate heading matches decoded yaw.
    Level shots only: the clamp shots have no meaningful heading to compare."""
    level = [(lab, v) for lab, v in samples if lab.aim == "level"]
    if not level:
        return 0.0
    ok = 0
    for lab, v in level:
        ref = yaw_at.get(lab.clock_secs)
        if ref is None:
            continue
        d = abs((v - ref + 180.0) % 360.0 - 180.0)
        if d <= tol_deg:
            ok += 1
    return ok / len(level)
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `venv\Scripts\python -m pytest tests/test_recoil_correlate.py -v`
Expected: PASS, 5 tests.

- [ ] **Step 5: Run the whole suite for regressions**

Run: `venv\Scripts\python -m pytest -q`
Expected: no new failures against the pre-task baseline.

- [ ] **Step 6: Commit**

```bash
git add tools/research/recoil_correlate.py tests/test_recoil_correlate.py
git commit -m "research: add candidate correlation gate"
```

---

### Task 5: Run the primary pass, record the outcome

**This is research execution. The outcome is unknown at planning time, and no step here may be marked done by producing a plausible-sounding narrative instead of a measured result.**

**Files:**
- Create: `docs/research/phase-5-findings.md`

- [ ] **Step 1: Parse all three rounds to a scratch directory outside the repo**

Never write parsed output into the working tree: it contains decompressed match data.

```bash
SCRATCH="$TMPDIR/phase5"           # any directory outside the repo
MATCH="C:/Program Files (x86)/Steam/steamapps/common/Tom Clancy's Rainbow Six Siege/MatchReplay/Match-2026-08-24_17-44-55-48452"
mkdir -p "$SCRATCH"
for r in R01 R02 R03; do
  venv/Scripts/python -m recparser --lenient \
    "$MATCH/Match-2026-08-24_17-44-55-48452-$r.rec" -o "$SCRATCH/$r.json"
done
```

Note that Git Bash `/c/...` paths are not translated for the Windows Python interpreter. Use `C:/...` form as above, or the parse fails with `FileNotFoundError`.

Every `$SCRATCH` and `<...>` reference in the steps below means this directory and these files.

- [ ] **Step 2: Re-run the anchor alignment on R01 and paste the literal output into the findings doc**

Run: `venv\Scripts\python tools\research\recoil_gt.py <scratch>\R01.json --round R01`

- [ ] **Step 3: Run Lens A on R01**

Run: `venv\Scripts\python tools\research\recoil_census.py <R01.rec> --shots <scratch>\R01.json --window-ms 500`

Record the top 40 by enrichment. A record firing once per trigger pull should show `total` near 13 to 20 and `frac` near 1.0. Also run with `--window-ms 150` and `--window-ms 1000`; a real per-shot record stays top-ranked across all three, a coincidence usually does not.

- [ ] **Step 4: Run Lens B on R01**

Run: `venv\Scripts\python tools\research\recoil_triple_scan.py <R01.rec>`

Then, for the unit triples found, group them by nearest shot ms and note whether any offset produces exactly one triple per shot. Record counts, not impressions.

- [ ] **Step 5: For every candidate from steps 3 and 4, run the correlation gate**

Extract the candidate's triple at each of the 13 aligned shots, feed `vertical_report` the vertical component and `yaw_agreement` the horizontal heading, using the decoded `positions[].yaw` from the parsed R01 JSON as the reference. Record the `AxisReport` verbatim for every candidate tested, including the ones that fail. **Failures are the primary output of this task if nothing passes.**

- [ ] **Step 6: Write up the session**

Create `docs/research/phase-5-findings.md` following the structure of `docs/research/phase-3-findings.md`: what was tried, what was falsified, with the literal numbers. Include the two `shots.py` anomalies already recorded in the spec's anchor-validation section, since this is the first session that can investigate them.

- [ ] **Step 7: Decision point**

- **A candidate passed the gate** go to Task 6.
- **A record fires once per trigger pull but no payload offset passes the gate.** This is the spec's partial-success outcome, and it is a real result: a direct shot event would replace the ammo-decrement proxy in `shots.py` and close its chambered-round undercount, which this recording has now confirmed twice. Record the record's signature, its per-shot occurrence count, and every payload offset that was tested and failed. Then stop this plan and open a separate issue for productionizing the shot event. Do not productionize it here.
- **No candidate passed, and Lens C has not been tried** go to Task 7.
- **No candidate passed and Lens C is exhausted** the research outcome is the documented failure case. Record it as "not yet decoded", name the approach the ceiling bounds, and stop. Do not proceed to Task 6.

- [ ] **Step 8: Commit**

```bash
git add docs/research/phase-5-findings.md
git commit -m "research: record phase 5 primary-pass findings"
```

---

### Task 6: Validation and confirmation (conditional on a candidate passing Task 5)

Only run this if Task 5's gate passed. A candidate that reproduces aim direction still has to prove it tracks spread.

- [ ] **Step 1: Extract the candidate field for every shot in R02 and R03**

- [ ] **Step 2: Test the three separations the spec requires**

For each of the four bursts, compute the within-burst drift of the candidate field. Assert against the transcribed patterns in the ground-truth file:
  - R02 uncompensated drifts up and right, then stops rising and continues right.
  - R02 compensated rises and drifts right, levels off, comes down a little, then stays tight.
  - R03 uncompensated rises and drifts right for all but the last few, then stops rising.
  - R03 compensated is tight at first, then rises and drifts right, then oscillates.
  Uncompensated must differ from compensated within each weapon, and the two weapons must differ from each other. Any of the three failing means the candidate is not a recoil signal, and that is a real result to record.

- [ ] **Step 3: Confirm the record exists and behaves the same in a real matchmaking replay**

Pick one from the 30-replay `MatchReplay` corpus. Customs have diverged from real matchmaking before, so a candidate that only appears in customs does not ship.

- [ ] **Step 4: Test the issue #28 secondary objective, if and only if the candidate carries an origin**

Match each shot's origin against `positions.py` per-player traces at the same millisecond. Report the fraction of shots whose nearest trace is unambiguous, and the margin to the runner-up. Record the result either way.

- [ ] **Step 5: Append the validation session to `docs/research/phase-5-findings.md` and commit**

---

### Task 7: Lens C, weapon-entity anchored sweep (conditional on Task 5 finding nothing)

Only run this if Task 5's gate passed nothing. Narrower than A and B, and it presupposes the fire record references the weapon entity.

- [ ] **Step 1: Build the weapon-entity map for R01**

Use `recparser.proplog.build_weapon_shooter_map`. Note that R01 is solo with no kills, so shooter attribution will be empty (`shooterUnknownReason` is `no_kill_anchor` on every shot). The weapon **entity handles** are still available and are what this lens needs; the player link is not required.

- [ ] **Step 2: For each weapon entity handle, find records containing it within the shot windows**

Reuse `census` from Task 2, passing the handles as `sigs` instead of mined n-grams.

- [ ] **Step 3: Run any candidate through the same Task 4 gate, unchanged**

- [ ] **Step 4: Append the session to `docs/research/phase-5-findings.md`, then return to Task 5's decision point**

If Lens C also produces nothing, the research outcome is the documented failure case. Record the ceiling against the approach, note that the next lead is pitch via the composite's sub-records 3-6, and stop.

---

## Notes for the executor

- Every task from 5 onward can legitimately end in a negative result. A negative result written down with real numbers is a completed task. A negative result dressed up as a partial success is a failed one.
- Do not widen `align_shots`'s tolerance, lower `min_separation`, or edit the ground-truth file to make a candidate pass. The gate exists because this repo's recurring failure mode is the one-directional gate that blesses whatever is currently broken.
- The `shots.py` anomaly of six phantom shots at R03 ms 1770734 is a recorded finding, not this plan's deliverable. If investigating it turns into real work, file an issue rather than expanding this plan.
- Magazine capacities, corrected after the plan was first written: the **R4-C holds 25 plus 1 chambered** and the **PDW9 holds 50 plus 1**. An earlier draft assumed a 30-round R4-C, which made R02's recorded counts of 24 and 25 look like a large undercount. They are not. Use the true capacities anywhere rounds fired are compared against rounds recorded.
