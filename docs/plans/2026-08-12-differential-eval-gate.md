# Differential Eval Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `eval/run_eval.py` a real regression gate again — it currently reports 96.71% while silently excusing 97 deliberate divergences and silently dropping 15 of 29 reference matches.

**Architecture:** `compare_round` starts returning `(field, detail)` pairs so mismatches can be keyed. A committed triage file classifies each known divergence, and the runner reports raw and net scores with an unexplained count — the same mechanism `eval/run_eval_r6data.py` already uses. A committed coverage floor turns further corpus decay into a failure. The runner exits non-zero when anything is unexplained or coverage drops.

**Tech Stack:** Python 3.14 stdlib only. pytest (dev-only). No new runtime dependencies.

**Spec:** `docs/specs/2026-08-12-differential-eval-gate-design.md`
**Issue:** #21
**Branch:** `eval/restore-differential-gate` (already checked out; do not branch again, do not touch `master`)

## Global Constraints

- Run Python only via `venv\Scripts\python` (a bare `python` on this machine is a broken 3.8). Tests: `venv/Scripts/python -m pytest`.
- Zero runtime dependencies. pytest is dev-only. Do not add packages.
- NEVER commit `.rec` files or decompressed streams.
- **`PARSER_VERSION` must NOT be bumped.** This work changes no parser output. A bump would falsely tell the downstream consumer that replays need re-ingesting.
- Do not commit anything under `eval/results/` — those are untracked run artifacts.
- No emoji in code, docs, or commit messages. Plain text only.
- Commit after each task on this feature branch (standing exception for plan execution). Never commit to `master`.
- The measured baseline is raw **96.71% (2849/2946 across 14 matches)**. Raw must not move. Do not write 100.0% anywhere as the raw figure.

---

## File Structure

| File | Responsibility |
|---|---|
| `eval/compare.py` (modify) | `compare_round` returns `(field, detail)` pairs instead of formatted strings |
| `eval/triage.py` (create) | Generic verdict-counting triage applier, vocabulary- and key-agnostic |
| `eval/compare_r6data.py` (modify) | `apply_triage` becomes a thin adapter over `eval/triage.py`, preserving its exact current contract |
| `eval/dissect-triage.json` (create) | Committed classifications for the 97 known divergences |
| `eval/generate_dissect_triage.py` (create) | Generates that file, auto-classifying ONLY the two known-divergent fields |
| `eval/reference-floor.json` (create) | Committed coverage floor (expected match count) |
| `eval/run_eval.py` (modify) | Structured mismatches, coverage reporting, raw/net/unexplained, exit-code gate |
| `tests/test_compare.py` (modify) | Assertions updated for the new return shape |
| `tests/test_triage.py` (create) | `apply_triage` contract tests |
| `tests/test_dissect_triage_generator.py` (create) | `classify()` discrimination tests - proves a real map-name bug is NOT auto-excused |
| `tests/test_run_eval_gate.py` (create) | Coverage-floor and gate logic tests |

---

## Task 1: Structured mismatches

**Files:**
- Modify: `eval/compare.py` (`compare_round` and its helpers)
- Modify: `eval/run_eval.py` (wrap and format)
- Test: `tests/test_compare.py`

**Interfaces:**
- Produces: `compare_round(ours: dict, ref: dict) -> tuple[float, float, list[tuple[str, str]]]`. Each mismatch is `(field, detail)`. Field names produced: `matchID`, `map.name`, `gamemode.name`, `matchType.name`, `roundNumber`, `roundsPerMatch`, `timestamp`, `teams[0].score` (and the other team/key combinations), `players`, `player.operator`, `player.teamIndex`, `feedback`.
- Produces: `run_eval.py` mismatch dicts shaped `{"match": str, "round": int, "field": str, "detail": str}` with `round` **1-based**.

**Context you need:** `eval/compare.py` currently appends preformatted strings like `f"{name}: ours={a!r} ref={b!r}"`. Every append site changes to a tuple. The detail keeps the `ours=... ref=...` half; the field becomes the first element. For per-player mismatches the username moves OUT of the field and INTO the detail, so all operator mismatches share one field name.

- [ ] **Step 1: Update the existing test assertions**

In `tests/test_compare.py`, the two tests that do substring checks over the mismatch list must check the field element instead. Replace the body assertion in `test_kill_mismatch_costs_points`:

```python
    assert any(f == "feedback" for f, _ in mism)
```

and in `test_operator_mismatch_reported`:

```python
    assert any(f == "player.operator" for f, _ in mism)
```

Leave `test_identical_rounds_score_full`'s `assert mism == []` exactly as it is — it is type-agnostic.

- [ ] **Step 2: Add a test pinning the field/detail split**

Append to `tests/test_compare.py`:

```python
def test_operator_mismatch_puts_username_in_detail_not_field():
    # All operator mismatches must share one field name so triage can group
    # them; the username belongs in the detail.
    ours = _round(username_ops=(("a", "Ash", 0), ("b", "Thermite", 1)))
    _, _, mism = compare_round(ours, _round())
    fields = [f for f, _ in mism]
    assert fields == ["player.operator"]
    (_, detail), = [m for m in mism if m[0] == "player.operator"]
    assert "b" in detail and "Thermite" in detail and "Jager" in detail


def test_scalar_mismatch_field_is_bare_name():
    ours = _round()
    ours["map"] = {"name": "OregonY10"}
    _, _, mism = compare_round(ours, _round())
    assert ("map.name", "ours='OregonY10' ref='BorderY10'") in mism
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `venv/Scripts/python -m pytest tests/test_compare.py -q`
Expected: FAIL — the current code yields strings, so tuple unpacking in `for f, _ in mism` raises `ValueError: too many values to unpack`.

- [ ] **Step 4: Convert the scalar and team checks**

In `eval/compare.py`'s `compare_round`, change the mismatch type and the scalar/team appends:

```python
def compare_round(ours: dict, ref: dict) -> tuple[float, float, list[tuple[str, str]]]:
    points = 0.0
    possible = 0.0
    # (field, detail) rather than a preformatted line: eval/run_eval.py needs the
    # field to key triage entries on. See docs/specs/2026-08-12-differential-eval-gate-design.md.
    mismatches: list[tuple[str, str]] = []

    for name, a, b in _scalar_checks(ours, ref):
        possible += 1
        if a == b:
            points += 1
        else:
            mismatches.append((name, f"ours={a!r} ref={b!r}"))

    for i in range(2):
        ot = (ours.get("teams") or [{}, {}])[i]
        rt = (ref.get("teams") or [{}, {}])[i]
        for key in ("score", "startingScore", "won", "role"):
            possible += 1
            if ot.get(key) == rt.get(key):
                points += 1
            else:
                mismatches.append((f"teams[{i}].{key}",
                                   f"ours={ot.get(key)!r} ref={rt.get(key)!r}"))
```

- [ ] **Step 5: Convert the player and feedback checks**

Continuing in the same function, replace the player-set, per-player, and feedback appends:

```python
    op = {p["username"]: p for p in ours.get("players", [])}
    rp = {p["username"]: p for p in ref.get("players", [])}
    possible += 1
    if set(op) == set(rp):
        points += 1
    else:
        mismatches.append(("players",
                           f"ours-only={sorted(set(op) - set(rp))} "
                           f"ref-only={sorted(set(rp) - set(op))}"))
    for name in sorted(set(op) & set(rp)):
        for field, getter in (("operator", lambda p: p.get("operator", {}).get("name")),
                              ("teamIndex", lambda p: p.get("teamIndex"))):
            possible += 1
            if getter(op[name]) == getter(rp[name]):
                points += 1
            else:
                # Username goes in the detail, not the field: all operator
                # mismatches must share one field name so triage can group them.
                mismatches.append((f"player.{field}",
                                   f"player={name!r} ours={getter(op[name])!r} "
                                   f"ref={getter(rp[name])!r}"))
```

And the feedback append near the end of the function:

```python
            mismatches.append(("feedback",
                               f"missing={sorted(missing)} extra={sorted(extra)}"))
```

- [ ] **Step 6: Run the compare tests**

Run: `venv/Scripts/python -m pytest tests/test_compare.py -q`
Expected: PASS.

- [ ] **Step 7: Update run_eval.py to wrap and format**

In `eval/run_eval.py`, replace the per-round mismatch accumulation. The current line is `mismatches += [f"R{i + 1} {m}" for m in mm]`. Change the accumulator's type and both the wrap and the display:

```python
        points = possible = 0.0
        mismatches: list[dict] = []
        ref_rounds = ref.get("rounds", [])
        for i, ref_round in enumerate(ref_rounds):
            our_round = ours["rounds"][i] if i < len(ours["rounds"]) else {}
            p, q, mm = compare_round(our_round, ref_round)
            points += p
            possible += q
            # round is 1-based to match the R1/R2 labels printed below and the
            # keys in eval/dissect-triage.json.
            mismatches += [{"match": name, "round": i + 1, "field": f, "detail": d}
                           for f, d in mm]
```

The parse-failure branch also stores a mismatch; make it the same shape:

```python
        except Exception as e:
            per_match.append({"match": name, "points": 0, "possible": 1, "pct": 0.0,
                              "mismatches": [{"match": name, "round": 0,
                                              "field": "parse",
                                              "detail": f"parse failed: {e}"}]})
```

- [ ] **Step 8: Run the eval and confirm the raw figure has not moved**

Run: `venv/Scripts/python eval/run_eval.py`
Expected: `TOTAL: 2849/2946 = 96.71% across 14 matches`. The per-match mismatch counts must be unchanged. If the total moved even slightly, a field name or detail string was dropped — stop and fix before committing.

Note the printed mismatch lines are not yet reformatted, so they may render as dicts. That is fine; Task 4 owns the display.

- [ ] **Step 9: Run the full suite**

Run: `venv/Scripts/python -m pytest -q`
Expected: PASS with no regressions.

- [ ] **Step 10: Commit**

```bash
git add eval/compare.py eval/run_eval.py tests/test_compare.py
git commit -F - <<'MSGEOF'
refactor: compare_round returns (field, detail) pairs

Mismatches were preformatted strings, so there was nothing to key triage
entries on. compare_round now returns (field, detail) and run_eval.py wraps
each into {match, round, field, detail} with a 1-based round, mirroring how
run_eval_r6data.py already builds its structured mismatches.

Player mismatches move the username out of the field and into the detail, so
all 67 operator divergences group under one field name (player.operator)
instead of 67 distinct ones.

Raw differential figure unchanged at 96.71% (2849/2946, 14 matches).
MSGEOF
```

---

## Task 2: Extract the triage applier

**Files:**
- Create: `eval/triage.py`
- Modify: `eval/compare_r6data.py` (`apply_triage` becomes an adapter)
- Test: `tests/test_triage.py`

**Interfaces:**
- Produces: `apply_triage(mismatches: list[dict], triage_entries: list[dict], key_fields: tuple[str, ...]) -> dict` returning `{"counts": dict[str, int], "unexplained": list[dict]}`. `counts` maps verdict string to how many mismatches carried it.
- Preserves: `eval/compare_r6data.py`'s existing `apply_triage(mismatches, triage_entries) -> {"r6dataBug": int, "oursBug": int, "unexplained": list}` contract, unchanged.

**Context you need:** `eval/compare_r6data.py:124-138` already implements this for the r6data eval, keyed on `("matchId", "round", "field", "detail")` with the verdict vocabulary `r6data-bug` / `ours-bug`. The dissect eval needs the same logic with a different key field (`match`, not `matchId`) and a different vocabulary (`reference-bug` / `ours-bug`).

**Deliberate refinement over the spec:** the spec said both runners import the shared helper. Instead, `compare_r6data.apply_triage` keeps its exact signature and return shape and delegates internally. That way `eval/run_eval_r6data.py` needs **no changes at all** — strictly less risk than editing a working eval.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_triage.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from triage import apply_triage  # noqa: E402

KEYS = ("match", "round", "field", "detail")
VERDICTS = ("reference-bug", "ours-bug")


def _mm(field="map.name", detail="ours='A' ref='B'", match="M1", round_=1):
    return {"match": match, "round": round_, "field": field, "detail": detail}


def _entry(verdict, **over):
    e = {"match": "M1", "round": 1, "field": "map.name",
         "detail": "ours='A' ref='B'", "verdict": verdict}
    e.update(over)
    return e


def test_counts_by_verdict():
    out = apply_triage([_mm()], [_entry("reference-bug")], KEYS, VERDICTS)
    assert out["counts"] == {"reference-bug": 1}
    assert out["unexplained"] == []


def test_distinguishes_verdicts():
    mms = [_mm(), _mm(field="feedback", detail="missing=[] extra=[1]")]
    entries = [_entry("reference-bug"),
               _entry("ours-bug", field="feedback", detail="missing=[] extra=[1]")]
    out = apply_triage(mms, entries, KEYS, VERDICTS)
    assert out["counts"] == {"reference-bug": 1, "ours-bug": 1}
    assert out["unexplained"] == []


def test_unmatched_mismatch_is_unexplained():
    out = apply_triage([_mm(detail="ours='X' ref='B'")], [_entry("reference-bug")], KEYS, VERDICTS)
    assert out["counts"] == {}
    assert out["unexplained"] == [_mm(detail="ours='X' ref='B'")]


def test_detail_change_breaks_the_key():
    # The protection against a real regression hiding behind a stale entry: any
    # change to the observed value yields a different key.
    out = apply_triage([_mm(detail="ours='REGRESSED' ref='B'")],
                       [_entry("reference-bug")], KEYS, VERDICTS)
    assert out["unexplained"]


def test_unrecognised_verdict_is_unexplained_not_excused():
    out = apply_triage([_mm()], [_entry("probably-fine")], KEYS, VERDICTS)
    assert out["counts"] == {}
    assert out["unexplained"] == [_mm()]


def test_r6data_adapter_preserves_its_contract():
    from compare_r6data import apply_triage as r6

    # Asymmetric counts on purpose: with 1 and 1 a swapped mapping would still
    # pass. 2 vs 1 makes the test discriminating.
    mms = [{"matchId": "u1", "round": 0, "field": "hits", "detail": "d"},
           {"matchId": "u1", "round": 0, "field": "hits", "detail": "d2"},
           {"matchId": "u1", "round": 0, "field": "shots", "detail": "e"},
           {"matchId": "u1", "round": 0, "field": "loadouts", "detail": "f"}]
    entries = [{"matchId": "u1", "round": 0, "field": "hits", "detail": "d",
                "verdict": "r6data-bug"},
               {"matchId": "u1", "round": 0, "field": "hits", "detail": "d2",
                "verdict": "r6data-bug"},
               {"matchId": "u1", "round": 0, "field": "shots", "detail": "e",
                "verdict": "ours-bug"}]
    out = r6(mms, entries)
    assert out["r6dataBug"] == 2
    assert out["oursBug"] == 1
    assert out["unexplained"] == [mms[3]]


def test_cross_vocabulary_verdict_does_not_vanish():
    # A dissect-vocabulary verdict sitting in the r6data triage file must fall to
    # unexplained, not disappear from every bucket. Every mismatch lands in
    # exactly one bucket.
    from compare_r6data import apply_triage as r6

    mms = [{"matchId": "u1", "round": 0, "field": "hits", "detail": "d"}]
    entries = [{"matchId": "u1", "round": 0, "field": "hits", "detail": "d",
                "verdict": "reference-bug"}]
    out = r6(mms, entries)
    assert out["r6dataBug"] == 0 and out["oursBug"] == 0
    assert out["unexplained"] == mms


def test_absent_or_empty_verdict_is_unexplained():
    for verdict in (None, ""):
        entry = {"match": "M1", "round": 1, "field": "map.name",
                 "detail": "ours='A' ref='B'"}
        if verdict is not None:
            entry["verdict"] = verdict
        out = apply_triage([_mm()], [entry], KEYS, VERDICTS)
        assert out["counts"] == {}
        assert out["unexplained"] == [_mm()]
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python -m pytest tests/test_triage.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'triage'`.

- [ ] **Step 3: Create the shared module**

Create `eval/triage.py`:

```python
def apply_triage(mismatches: list[dict], triage_entries: list[dict],
                 key_fields: tuple[str, ...],
                 known_verdicts: tuple[str, ...]) -> dict:
    """Split mismatches into per-verdict counts and an unexplained list.

    A mismatch is explained only when a triage entry matches it on every key
    field AND carries a verdict in `known_verdicts`. A verdict outside that set -
    a typo, or a vocabulary someone invented - is treated as unexplained rather
    than as an excuse, so a malformed entry cannot silently absolve a mismatch.

    `known_verdicts` is REQUIRED and has no default on purpose. Each caller owns
    a different vocabulary, and a default spanning both would let one eval's
    verdict be recognised here while its caller drops it when mapping counts -
    the mismatch would then appear in no bucket at all and escape an
    `unexplained == 0` gate. Every mismatch must land in exactly one bucket.
    """
    def key(e: dict) -> tuple:
        return tuple(e.get(f) for f in key_fields)

    verdicts = {key(t): t.get("verdict") for t in triage_entries}
    counts: dict[str, int] = {}
    unexplained: list[dict] = []
    for m in mismatches:
        v = verdicts.get(key(m))
        if v in known_verdicts:
            counts[v] = counts.get(v, 0) + 1
        else:
            unexplained.append(m)
    return {"counts": counts, "unexplained": unexplained}
```


- [ ] **Step 4: Convert compare_r6data.apply_triage into an adapter**

In `eval/compare_r6data.py`, replace the body of `apply_triage` (currently lines 124-138) with a delegation that preserves its exact contract:

```python
def apply_triage(mismatches: list[dict], triage_entries: list[dict]) -> dict:
    """Preserved contract for eval/run_eval_r6data.py: counts under the keys it
    already reads. The logic itself lives in eval/triage.py, shared with the
    r6-dissect eval."""
    out = _apply_triage(mismatches, triage_entries,
                        ("matchId", "round", "field", "detail"),
                        ("r6data-bug", "ours-bug"))
    return {"r6dataBug": out["counts"].get("r6data-bug", 0),
            "oursBug": out["counts"].get("ours-bug", 0),
            "unexplained": out["unexplained"]}
```

Add the import at the top of `eval/compare_r6data.py`, alongside its existing imports:

```python
from triage import apply_triage as _apply_triage
```

- [ ] **Step 5: Run the triage tests**

Run: `venv/Scripts/python -m pytest tests/test_triage.py -q`
Expected: PASS, 8 passed.

- [ ] **Step 6: Verify the r6data eval is behaviourally unchanged (A/B control)**

This is the whole safety case for touching a working eval. Prove neutrality by comparing the eval against ITSELF on the same tree with and without your change - NOT against a committed baseline file.

Do not compare against `eval/results/r6data-*.json` committed baselines. Those are stale by construction: five parser versions (v0.2.3 through v0.2.7) have landed since the newest committed one, and because triage entries key on exact detail strings, changing parser output necessarily shifts which entries match. The drift predates this branch - the untracked `r6data-2026-08-04_023447.json` already disagrees with the committed `r6data-2026-07-24_005031.json`. A gate against those files can never pass and would tell you nothing about your change.

```bash
# with your change in place
venv/Scripts/python eval/run_eval_r6data.py 2>&1 | tail -3
# stash ONLY the compare_r6data.py edit and re-run on the pristine file
git stash push -- eval/compare_r6data.py
venv/Scripts/python eval/run_eval_r6data.py 2>&1 | tail -3
git stash pop
```

Expected: the two runs report an identical `TOTAL raw=... net=...` line and identical r6data-bug, ours-bug, and unexplained counts. Identical figures prove the extraction is behaviourally neutral, which is the only claim this step needs to establish.

If the two runs DIFFER, stop and return BLOCKED with both sets of figures - that would mean the extraction changed behaviour.

Note for context, not as a gate: this eval currently reports a low raw score with a large unexplained count. That is a pre-existing property of the r6data comparison (most of its mismatches stem from r6data's own known-wrong fields and were never triaged individually), unrelated to this task. Do not attempt to improve it here.

- [ ] **Step 7: Run the full suite**

Run: `venv/Scripts/python -m pytest -q`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add eval/triage.py eval/compare_r6data.py tests/test_triage.py
git commit -F - <<'MSGEOF'
refactor: extract the triage applier into eval/triage.py

The r6data eval's apply_triage is the mechanism the r6-dissect eval now needs
too, with a different key field and verdict vocabulary. Extracted to a shared,
vocabulary-agnostic helper rather than duplicated.

compare_r6data.apply_triage keeps its exact signature and return keys and
delegates internally, so eval/run_eval_r6data.py needs no changes. Verified by
re-running it and comparing raw, net, and all three counts against the last
committed result.

Verdicts outside the known set are treated as unexplained rather than as an
excuse, so a typo in a triage entry cannot silently absolve a mismatch.
MSGEOF
```

---

## Task 3: Triage file and generator

**Files:**
- Create: `eval/generate_dissect_triage.py`
- Create: `eval/dissect-triage.json` (generated, then committed)
- Test: `tests/test_dissect_triage_generator.py`

**Interfaces:**
- Consumes: `compare_round` returning `(field, detail)` pairs (Task 1).
- Produces: `eval/dissect-triage.json` with `{"entries": [...]}`, each entry `{match, round, field, detail, verdict, note}`.

**Context you need:** follow `eval/generate_gadget_triage.py`'s shape — `REPO`/`sys.path` bootstrap, `main() -> int`, reads roots from `eval/roots.local.json`. The hazard to avoid is a generator that blanket-classifies whatever is broken today; the three constraints below are the design's core, not polish.

- [ ] **Step 1: Write the generator**

Create `eval/generate_dissect_triage.py`:

```python
"""Generates eval/dissect-triage.json: the classifications for mismatches where
this parser deliberately diverges from the frozen r6-dissect reference.

Usage: venv\\Scripts\\python eval\\generate_dissect_triage.py [--force]

Deliberately NOT a blanket classifier. A generator that excused every current
mismatch would turn the triage file into a place to hide real bugs, blessing
whatever happens to be broken the day it runs. Three constraints:

  1. Only map.name and player.operator are auto-classified. A mismatch in any
     other field is left unclassified so it surfaces as unexplained and fails
     the gate.
  2. map.name additionally requires the reference value to be a raw
     Map(<digits>) placeholder. A reference carrying a real map name that
     disagrees with ours is a genuine bug, not a divergence.
  3. Refuses to overwrite an existing triage file without --force, and reports
     how many entries the existing file holds.

Dev-only, never imported by shipped code - same category as
eval/generate_gadget_triage.py.
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare import compare_round  # noqa: E402
from recparser.match import parse_match  # noqa: E402

TRIAGE_PATH = REPO / "eval" / "dissect-triage.json"

# The reference emits this when its map table has no entry for the id.
MAP_PLACEHOLDER_RE = re.compile(r"ref='Map\(\d+\)'\Z")

MAP_NOTE = ("our map-ID fix resolves the real name; the frozen reference emits a "
            "raw Map(<id>) placeholder. See issue #157.")
OP_NOTE = ("our atk_op_swap handle matching (recparser/events.py, documented at "
           "the site) replaces Go's own admittedly-incomplete uiID quick fix.")


def classify(field: str, detail: str) -> tuple[str, str] | None:
    """Return (verdict, note) for an auto-classifiable divergence, else None."""
    if field == "map.name" and MAP_PLACEHOLDER_RE.search(detail):
        return ("reference-bug", MAP_NOTE)
    if field == "player.operator":
        return ("reference-bug", OP_NOTE)
    return None


def main() -> int:
    force = "--force" in sys.argv[1:]
    if TRIAGE_PATH.exists() and not force:
        existing = json.loads(TRIAGE_PATH.read_text())["entries"]
        print(f"{TRIAGE_PATH} already exists with {len(existing)} entries.")
        print("Refusing to overwrite. Re-run with --force if that is what you want.")
        print("Rationale: regenerating after a real regression would silently "
              "excuse it.")
        return 1

    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    ref_dir = REPO / "eval" / "reference"
    folders = {
        f.name: f
        for root in roots
        for f in Path(root).glob("Match-*")
        if f.is_dir() and (ref_dir / (f.name + ".json")).exists()
    }
    if not folders:
        print("no matches with references found")
        return 1

    entries = []
    skipped: list[dict] = []
    for name, folder in sorted(folders.items()):
        ref = json.loads((ref_dir / (name + ".json")).read_text(encoding="utf-8"))
        ours = parse_match(folder, strict=False)
        for i, ref_round in enumerate(ref.get("rounds", [])):
            our_round = ours["rounds"][i] if i < len(ours["rounds"]) else {}
            _, _, mm = compare_round(our_round, ref_round)
            for field, detail in mm:
                verdict = classify(field, detail)
                row = {"match": name, "round": i + 1, "field": field,
                       "detail": detail}
                if verdict is None:
                    skipped.append(row)
                    continue
                entries.append({**row, "verdict": verdict[0], "note": verdict[1]})

    by_field: dict[str, int] = {}
    for e in entries:
        by_field[e["field"]] = by_field.get(e["field"], 0) + 1
    print(f"auto-classified {len(entries)} mismatch(es):")
    for f, n in sorted(by_field.items()):
        print(f"    {f}: {n}")
    print(f"left unclassified {len(skipped)} mismatch(es) - these will surface "
          f"as unexplained and fail the gate:")
    for row in skipped[:50]:
        print(f"    {row['match']} R{row['round']} {row['field']}: {row['detail']}")

    TRIAGE_PATH.write_text(json.dumps({"entries": entries}, indent=2) + "\n",
                           encoding="utf-8")
    print(f"wrote {TRIAGE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Write the discrimination tests**

`classify` is the safety mechanism of this whole task, so it gets tested directly rather than only exercised through a full generator run. Create `tests/test_dissect_triage_generator.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from generate_dissect_triage import classify  # noqa: E402


def test_map_placeholder_is_a_known_divergence():
    v = classify("map.name", "ours='OregonY10' ref='Map(434715462383)'")
    assert v is not None and v[0] == "reference-bug"


def test_map_real_name_disagreement_is_not_excused():
    # THE discriminator that matters. If the reference carries an actual map name
    # and it disagrees with ours, that is a genuine bug, not a divergence, and it
    # must stay unexplained so the gate catches it.
    assert classify("map.name", "ours='OregonY10' ref='BorderY10'") is None


def test_operator_is_a_known_divergence():
    v = classify("player.operator", "player='b' ours='Ash' ref='Thermite'")
    assert v is not None and v[0] == "reference-bug"


def test_other_fields_are_never_auto_classified():
    # Anything outside the two known-divergent fields must surface, not be blessed.
    assert classify("feedback", "missing=[] extra=[1]") is None
    assert classify("teams[0].score", "ours=1 ref=2") is None
    assert classify("players", "ours-only=['x'] ref-only=[]") is None
    assert classify("timestamp", "ours='a' ref='b'") is None
```

- [ ] **Step 3: Run the discrimination tests**

Run: `venv/Scripts/python -m pytest tests/test_dissect_triage_generator.py -q`
Expected: PASS, 4 passed. If `test_map_real_name_disagreement_is_not_excused` fails, the placeholder regex is too loose and the generator would excuse real map bugs - fix the regex, do not relax the test.

- [ ] **Step 4: Run it**

Run: `venv/Scripts/python eval/generate_dissect_triage.py`

Expected, and these are gates:
- auto-classified **97** mismatches, split **30** `map.name` and **67** `player.operator`
- left unclassified **0**
- exit 0

If anything is left unclassified, STOP and report it — that is either a genuine bug this work has just surfaced, or a field that needs a deliberate decision. Do NOT widen `classify` to make the number zero.

If the counts differ from 30/67/97, report the actual numbers.

- [ ] **Step 5: Verify the overwrite guard**

Run the generator a second time: `venv/Scripts/python eval/generate_dissect_triage.py`
Expected: refuses to overwrite, prints the existing entry count, exits 1.

- [ ] **Step 6: Spot-check the generated file**

```bash
venv/Scripts/python -c "
import json, collections
d = json.load(open('eval/dissect-triage.json'))['entries']
print('entries:', len(d))
print('verdicts:', collections.Counter(e['verdict'] for e in d))
print('fields:', collections.Counter(e['field'] for e in d))
print('rounds are 1-based:', min(e['round'] for e in d) >= 1)
print('sample:', json.dumps(d[0], indent=1))
"
```
Expected: 97 entries, all `reference-bug`, 30 `map.name` + 67 `player.operator`, minimum round 1.

- [ ] **Step 7: Commit**

```bash
git add eval/generate_dissect_triage.py eval/dissect-triage.json tests/test_dissect_triage_generator.py
git commit -F - <<'MSGEOF'
feat: classify the 97 known r6-dissect divergences

New eval/generate_dissect_triage.py and the eval/dissect-triage.json it
produces: 30 map.name and 67 player.operator mismatches, all reference-bug,
each keyed on its exact observed detail.

The generator auto-classifies only those two fields, and map.name only when the
reference value is a raw Map(<id>) placeholder - a reference carrying a real map
name that disagrees with ours is a genuine bug, not a divergence. Everything
else is deliberately left unclassified so it surfaces as unexplained. It also
refuses to overwrite an existing triage file without --force, so re-running it
after a regression cannot silently excuse one.
MSGEOF
```

---

## Task 4: Coverage reporting and net scoring

**Files:**
- Create: `eval/reference-floor.json`
- Modify: `eval/run_eval.py`

**Interfaces:**
- Consumes: `apply_triage` from `eval/triage.py` (Task 2); `eval/dissect-triage.json` (Task 3).
- Produces: printed coverage block, raw/net figures, unexplained count; result JSON gains `rawPct`, `netPct`, `referenceBugCount`, `oursBugCount`, `unexplainedCount`, `unexplained`, `coverage`.

- [ ] **Step 1: Create the floor file**

Create `eval/reference-floor.json`:

```json
{
  "expectedMatches": 14,
  "recordedOn": "2026-08-12",
  "note": "29 reference JSONs exist; 15 lost their .rec to MatchReplay rotation and can never be scored again. This floor is a minimum, not an equality - recovering a sample raises the found count and still passes. It guards against further silent decay. See issue #21."
}
```

- [ ] **Step 2: Add coverage detection and the triage/net reporting**

In `eval/run_eval.py`, after the `folders` dict is built and the empty check passes, add coverage detection. Replace the existing empty-folders guard block with:

```python
    if not folders:
        print("no matches with references found; run tools/generate_references.ps1")
        return 1

    all_refs = sorted(p.stem for p in ref_dir.glob("*.json"))
    missing = [r for r in all_refs if r not in folders]
    floor_path = REPO / "eval" / "reference-floor.json"
    if not floor_path.exists():
        print(f"FAIL: {floor_path} is missing. A silently absent coverage floor "
              f"is the exact decay this guards against - restore it.")
        return 1
    floor = json.loads(floor_path.read_text())["expectedMatches"]

    print(f"reference coverage: {len(folders)}/{len(all_refs)} replays present")
    if missing:
        print(f"  {len(missing)} reference(s) have no local replay:")
        for r in missing:
            print(f"    {r}")
    print(f"floor: {floor} expected, {len(folders)} found")
```

- [ ] **Step 3: Load the triage file and apply it**

Still in `eval/run_eval.py`, add the import near the existing `from compare import compare_round`:

```python
from triage import apply_triage  # noqa: E402
```

Then after the per-match loop finishes and before the totals are printed, apply triage across every mismatch:

```python
    triage_path = REPO / "eval" / "dissect-triage.json"
    if not triage_path.exists():
        print(f"FAIL: {triage_path} is missing. Treating it as empty would report "
              f"every known divergence as unexplained - restore it.")
        return 1
    triage_entries = json.loads(triage_path.read_text())["entries"]
    all_mismatches = [m for pm in per_match for m in pm["mismatches"]]
    t = apply_triage(all_mismatches, triage_entries,
                     ("match", "round", "field", "detail"),
                     ("reference-bug", "ours-bug"))
    reference_bug = t["counts"].get("reference-bug", 0)
    ours_bug = t["counts"].get("ours-bug", 0)
```

- [ ] **Step 4: Print raw and net, and format mismatch lines**

Replace the existing display and TOTAL block:

```python
    raw = round(100 * total_points / total_possible, 2) if total_possible else 0.0
    net_possible = total_possible - reference_bug
    net = round(100 * total_points / net_possible, 2) if net_possible else 0.0
    for m in per_match:
        flag = "" if m["pct"] == 100 else f"  <-- {len(m['mismatches'])} mismatches"
        print(f"{m['match']}: {m['points']:.0f}/{m['possible']:.0f} ({m['pct']}%){flag}")
    print(f"\nTOTAL raw={raw}% net={net}% across {len(per_match)} matches "
          f"({total_points:.0f}/{total_possible:.0f})")
    print(f"  reference-bug excluded: {reference_bug}, ours-bug: {ours_bug}, "
          f"unexplained: {len(t['unexplained'])}")
    for m in t["unexplained"][:50]:
        print(f"    UNEXPLAINED {m['match']} R{m['round']} {m['field']}: {m['detail']}")
```

- [ ] **Step 5: Record the new fields in the result JSON**

Replace the `out.write_text(...)` payload. Note this intentionally drops the `totalPct` key in favour of `rawPct`/`netPct` - a single percentage is now ambiguous. Nothing reads `totalPct` (verified: its only occurrence in the repo is the line being replaced), so no consumer breaks; older committed result files keep their old shape, which is fine for archived artifacts.

```python
    out.write_text(json.dumps(
        {"timestamp": stamp, "rawPct": raw, "netPct": net,
         "totalPoints": total_points, "totalPossible": total_possible,
         "referenceBugCount": reference_bug, "oursBugCount": ours_bug,
         "unexplainedCount": len(t["unexplained"]),
         "unexplained": t["unexplained"][:200],
         "coverage": {"present": len(folders), "referencesTotal": len(all_refs),
                      "floor": floor, "missing": missing},
         "matches": per_match}, indent=2),
        encoding="utf-8")
```

- [ ] **Step 6: Run the eval**

Run: `venv/Scripts/python eval/run_eval.py`

Expected, all four:
- `reference coverage: 14/29 replays present`, with the 15 missing named
- `floor: 14 expected, 14 found`
- `TOTAL raw=96.71% net=100.0% across 14 matches (2849/2946)`
- `reference-bug excluded: 97, ours-bug: 0, unexplained: 0`

If unexplained is not 0, print those lines and STOP — do not add triage entries by hand to force it to zero.

Net arithmetic to sanity-check yourself: `2849 / (2946 - 97) = 2849/2849 = 100.0%`.

- [ ] **Step 7: Run the full suite**

Run: `venv/Scripts/python -m pytest -q`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add eval/reference-floor.json eval/run_eval.py
git commit -F - <<'MSGEOF'
feat: report coverage and net score in the differential eval

The runner dropped the 15 reference-less matches without a word, so coverage
falling from 29 matches to 14 was invisible. It now prints coverage, names every
skipped reference, and compares the found count against a committed floor in
eval/reference-floor.json.

It also applies eval/dissect-triage.json and reports raw alongside net, with the
unexplained count and each unexplained line. raw 96.71% (2849/2946) is unchanged
and still reported; net reads 100.0% because all 97 mismatches are classified
divergences where this parser is the correct side.

A missing triage file or floor file is a hard failure rather than a silent
empty, since treating either as absent produces confidently wrong output.
MSGEOF
```

---

## Task 5: The gate

**Files:**
- Modify: `eval/run_eval.py`
- Test: `tests/test_run_eval_gate.py`

**Interfaces:**
- Produces: `gate_failures(unexplained_count: int, found: int, floor: int) -> list[str]` in `eval/run_eval.py` — returns a list of human-readable failure reasons, empty when the gate passes.

**Context you need:** the runner currently always returns 0 (except when no matches are found), so any caller sees success regardless. The gate logic goes in a small pure function so it can be tested without running the eval over real replays.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_run_eval_gate.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from run_eval import gate_failures  # noqa: E402


def test_clean_run_has_no_failures():
    assert gate_failures(unexplained_count=0, found=14, floor=14) == []


def test_coverage_above_floor_passes():
    # The floor is a minimum, not an equality: recovering a lost sample must not
    # fail the run.
    assert gate_failures(unexplained_count=0, found=15, floor=14) == []


def test_unexplained_mismatch_fails():
    reasons = gate_failures(unexplained_count=3, found=14, floor=14)
    assert len(reasons) == 1
    assert "3" in reasons[0] and "unexplained" in reasons[0]


def test_coverage_below_floor_fails():
    reasons = gate_failures(unexplained_count=0, found=13, floor=14)
    assert len(reasons) == 1
    assert "13" in reasons[0] and "14" in reasons[0]


def test_both_conditions_report_both():
    reasons = gate_failures(unexplained_count=2, found=12, floor=14)
    assert len(reasons) == 2
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python -m pytest tests/test_run_eval_gate.py -q`
Expected: FAIL — `ImportError: cannot import name 'gate_failures'`.

- [ ] **Step 3: Implement the gate function**

In `eval/run_eval.py`, add above `main()`:

```python
def gate_failures(unexplained_count: int, found: int, floor: int) -> list[str]:
    """Reasons this run should fail, empty when it passes.

    Pure and separate from main() so the gate is testable without parsing real
    replays. The floor is a MINIMUM: recovering a lost sample raises `found` and
    must not fail the run.
    """
    reasons = []
    if unexplained_count:
        reasons.append(
            f"{unexplained_count} unexplained mismatch(es) - either a real "
            f"regression, or a new divergence that needs a deliberate triage "
            f"entry")
    if found < floor:
        reasons.append(
            f"reference coverage {found} is below the recorded floor {floor} - "
            f"a replay sample was lost; see eval/reference-floor.json")
    return reasons
```

- [ ] **Step 4: Wire it into main()**

At the end of `main()`, replace the final `return 0` with:

```python
    failures = gate_failures(len(t["unexplained"]), len(folders), floor)
    for reason in failures:
        print(f"FAIL: {reason}")
    return 1 if failures else 0
```

- [ ] **Step 5: Run the tests**

Run: `venv/Scripts/python -m pytest tests/test_run_eval_gate.py -q`
Expected: PASS, 5 passed.

- [ ] **Step 6: Confirm the real run passes the gate**

```bash
venv/Scripts/python eval/run_eval.py; echo "exit=$?"
```
Expected: the same output as Task 4 Step 6, no `FAIL:` lines, and `exit=0`.

- [ ] **Step 7: Prove the gate actually bites**

A gate never observed failing is not known to work. Temporarily remove one triage entry, confirm the run fails, then restore it:

```bash
venv/Scripts/python -c "
import json
p = 'eval/dissect-triage.json'
d = json.load(open(p))
d['entries'] = d['entries'][1:]
json.dump(d, open(p, 'w'), indent=2)
print('removed one entry, now', len(d['entries']))
"
venv/Scripts/python eval/run_eval.py; echo "exit=$?"
git checkout -- eval/dissect-triage.json
venv/Scripts/python -c "
import json
print('restored:', len(json.load(open('eval/dissect-triage.json'))['entries']), 'entries')
"
```
Expected: the middle run prints one `UNEXPLAINED ...` line, `unexplained: 1`, a `FAIL:` line, and `exit=1`. Then the file is restored to 97 entries. Record this output in your report — it is the evidence the gate works.

- [ ] **Step 8: Run the full suite**

Run: `venv/Scripts/python -m pytest -q`
Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add eval/run_eval.py tests/test_run_eval_gate.py
git commit -F - <<'MSGEOF'
feat: make the differential eval fail on unexplained mismatches or lost coverage

run_eval.py always exited 0, so any caller saw success no matter what it
measured - which is why the eval could stop gating two fields without anyone
noticing. It now exits 1 when a mismatch is unexplained or when reference
coverage drops below the committed floor, printing the reason.

Gate logic lives in a pure gate_failures() so it is testable without parsing
replays. Verified to bite by removing a triage entry: 1 unexplained, FAIL,
exit 1, then restored.
MSGEOF
```

---

## Task 6: Docs and close the issue

**Files:**
- Modify: `CHANGELOG.md`
- Modify: `CLAUDE.md`

**Interfaces:**
- Consumes: the measured figures from Tasks 4 and 5.

- [ ] **Step 1: Add the CHANGELOG entry**

Under `## Unreleased` in `CHANGELOG.md` — NOT under a new version heading, since no `PARSER_VERSION` change accompanies this:

```markdown
### Differential eval restored as a regression gate (2026-08-12, issue #21)

- `eval/run_eval.py` reported 96.71% while the roadmap claimed 100.0%, and had
  silently stopped gating the two fields where this parser deliberately diverges
  from the frozen r6-dissect reference: a genuine regression in `map.name` or
  operator attribution was indistinguishable from the known divergence.
- New `eval/dissect-triage.json` classifies all 97 divergences (30 `map.name`,
  67 `player.operator`) as `reference-bug`, keyed on their exact observed detail.
  Raw stays 96.71% (2849/2946); net reads 100.0%; unexplained is 0. Because the
  key includes the observed value, a real regression produces a different key and
  resurfaces as unexplained. Field exclusion was rejected - it would have restored
  a clean 100% while permanently blinding the eval to those fields.
- `compare_round` now returns `(field, detail)` pairs so mismatches can be keyed;
  `apply_triage` moved to a shared `eval/triage.py`. `eval/run_eval_r6data.py` is
  behaviourally unchanged, verified by an A/B control (run with the change,
  run again with the compare_r6data.py edit stashed, identical figures) - NOT
  against a committed baseline, which is stale by construction (see Task 2
  Step 6).
- The runner also dropped the 15 reference-less matches without a word. It now
  reports coverage (14/29 present), names every skipped reference, and fails
  against a committed floor in `eval/reference-floor.json` if coverage drops
  further. The 15 lost their `.rec` to MatchReplay rotation and can never be
  scored again.
- `run_eval.py` now exits non-zero on unexplained mismatches or lost coverage,
  which is what makes it a gate rather than a report.
- Two options considered and closed: preserving the surviving samples was already
  done (all 14 are outside the rotating directory), and regenerating the reference
  JSONs is a proven no-op - re-running the patched exe reproduced a committed
  reference exactly, because the divergence is between our parser and dissect, not
  between old and new dissect output.
- No `PARSER_VERSION` bump: no parser output changes.
```

- [ ] **Step 2: Update the roadmap line**

In `CLAUDE.md`, the phase-1 row currently carries a parenthetical about the 96.71% baseline added during the kill-cause work. Replace that parenthetical with the post-gate description, keeping the rest of the row intact:

```
(differential eval: raw 96.71%, net 100.0% with 97 classified reference divergences, coverage 14/29 with a floor of 14 - see issue #21)
```

- [ ] **Step 3: Verify no stale figure survives**

```bash
grep -n "100.0%, 29 matches" CLAUDE.md; grep -rn "still 100.0%" docs/specs/ eval/
```
Expected: no output. If either matches, a stale claim survived — fix it.

- [ ] **Step 4: Final verification**

```bash
venv/Scripts/python -m pytest -q
venv/Scripts/python eval/run_eval.py; echo "exit=$?"
```
Expected: suite passes; `run_eval.py` prints raw 96.71% / net 100.0% / unexplained 0 / coverage 14 vs floor 14 and `exit=0`. The r6data eval needs no re-run here: its neutrality was established by the Task 2 Step 6 A/B control (identical figures with and without the `compare_r6data.py` edit), not against a committed baseline - committed baselines are stale by construction and can never match today's parser.

- [ ] **Step 5: Commit**

```bash
git add CHANGELOG.md CLAUDE.md
git commit -F - <<'MSGEOF'
docs: record the restored differential eval gate (#21)

CHANGELOG entry under Unreleased (no PARSER_VERSION change accompanies this -
no parser output changed) and the phase-1 roadmap line updated to the measured
raw/net figures and coverage.
MSGEOF
```

- [ ] **Step 6: Close the issue**

```bash
gh issue close 21 --repo milanmalhotra/r6-rec-parser --comment "Fixed on branch eval/restore-differential-gate.

Measured before: raw 96.71% (2849/2946 across 14 matches), 97 mismatches indistinguishable from real regressions, 15 reference-less matches dropped silently, exit code always 0.

Measured after: raw 96.71% (unchanged - the divergence is real and still reported), net 100.0%, reference-bug excluded 97, ours-bug 0, unexplained 0. Coverage reported as 14/29 with the 15 missing named, checked against a committed floor of 14. Exit code is now non-zero on any unexplained mismatch or coverage loss, verified by removing a triage entry and observing the failure.

Approach: a triage file keyed on (match, round, field, detail) mirroring the r6data eval, NOT field exclusion - excluding map.name and player.operator would have restored a clean 100% while permanently blinding the eval to exactly the two fields at issue. Because the key includes the observed value, a real regression produces a different key and resurfaces as unexplained.

Two of the three options in this issue are closed as investigated rather than implemented:
- Preserving the surviving .rec samples was already done - all 14 matches that still have replays live outside the rotating game directory.
- Regenerating the reference JSONs is a no-op. Re-running tools/r6-dissect-patched.exe on Match-2026-07-12_16-56-02-21844 reproduced the committed reference exactly. The divergence is between our parser and dissect, not between old and new dissect output, so refreshing the reference cannot close it.

The 15 lost matches are unrecoverable: their .rec files rotated out of MatchReplay and are never committed. Their reference JSONs stay as history but can never be scored again.

Spec: docs/specs/2026-08-12-differential-eval-gate-design.md
Plan: docs/plans/2026-08-12-differential-eval-gate.md"
```

---

## Done When

- `venv/Scripts/python -m pytest -q` passes.
- `venv/Scripts/python eval/run_eval.py` prints raw 96.71%, net 100.0%, unexplained 0, coverage 14/29 against a floor of 14, and exits 0.
- Removing a triage entry makes it exit 1 with an `UNEXPLAINED` line (demonstrated in Task 5).
- `venv/Scripts/python eval/run_eval_r6data.py` is behaviourally unchanged, proven by the Task 2 Step 6 A/B control: identical figures with the change in place and with the `eval/compare_r6data.py` edit stashed. NOT judged against a committed baseline - the newest committed result predates five parser versions and triage entries key on exact detail strings, so no run on today's parser can reproduce it.
- `eval/dissect-triage.json` holds 97 entries, all `reference-bug`, 30 `map.name` + 67 `player.operator`.
- `PARSER_VERSION` is still `0.2.7`, unbumped.
- Issue #21 is closed with the measured before and after.

## Notes on deviations from the spec

One refinement decided while planning, recorded rather than applied silently:

**The spec said both runners import the shared `apply_triage`.** Instead, `eval/compare_r6data.py` keeps its existing `apply_triage` signature and return keys and delegates internally to `eval/triage.py`. That leaves `eval/run_eval_r6data.py` completely untouched, which is strictly less risk than editing a working eval to change an import. The verification step the spec attached (re-run that eval, compare raw and net) still applies and is Task 2 Step 7.
