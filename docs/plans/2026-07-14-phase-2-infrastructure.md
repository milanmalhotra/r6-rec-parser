# Phase 2 Infrastructure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the ground-truth pipeline, research tooling, and r6data eval scaffold that phase 2's interactive reverse-engineering sessions depend on (spec: `docs/specs/2026-07-14-phase-2-hits-shots-weapons-design.md`).

**Architecture:** Three independent legs, all dev-side: (1) an extraction script that turns the Siege Coach DB's 14 stored r6data responses into slim per-round reference JSONs + an alignment manifest; (2) three research instruments under `tools/research/` (record dumper, signature miner, count correlator, field matcher) that reuse `recparser` as a library; (3) a second differential-eval pair (`compare_r6data.py` / `run_eval_r6data.py`) implementing explained-parity scoring with a committed triage file. **This plan contains no combat decoders** — decoder productionization plans are written per record type after each research session cracks a layout (spec, "Testing & workflow").

**Tech Stack:** Python 3.14 stdlib only (pytest dev-only). The DB extraction step runs under the Siege Coach venv (`C:\Users\mnm04\Desktop\Siege Coach\venv\Scripts\python.exe`, also 3.14.6) to borrow its psycopg2; everything else runs under this repo's `venv\Scripts\python`.

## Global Constraints

- Run Python via `venv\Scripts\python` (this repo's venv); bare `python` is a broken 3.8.
- Zero runtime deps in `recparser/`. psycopg2 is never imported at module top level of any file our test suite imports.
- NEVER commit `.rec` files or decompressed streams. Committed reference JSONs (usernames included) follow the established `eval/reference/` policy.
- Work on branch `phase-2`; commits during subagent execution are covered by the standing exception.
- Test command: `venv\Scripts\python -m pytest tests\<file> -v` from the repo root.
- Strict/lenient error contract: research tools are read-only instruments and may print anything, but shipped code never guesses silently.
- The phase-1 eval (`eval/run_eval.py`) must stay at 100.0% — run it before the final commit of this plan.

## Reference: shapes the tasks below consume

r6data reference data (from `replay_matches.raw_response`, verified against the live fixture 2026-07-14). Each response is `{"matchID": "<uuid>", "rounds": [...]}`; each round:

```json
{
  "header": {"matchID": "<uuid>", "map": {"name": "Theme Park"}, "roundNumber": 0, "...": "..."},
  "analysis": {
    "hits":   [{"shooterIndex": 6, "victimIndex": 3, "shotTimeSecs": 39.68, "hitTimeSecs": 39.40,
                "damage": 100, "hpAfter": 0, "isKill": true, "isDBNO": false, "headshot": true,
                "shotX": 14.7, "shotY": -22.3, "shotZ": 3.5}],
    "shots":  [{"playerIndex": 2, "x": 13.3, "y": -0.02, "z": 4.4, "yaw": 146.09, "pitch": -59.79,
                "timeInSeconds": 173.22, "seq": 55028929}],
    "shotDamages": [{"shooterIndex": 6, "victimIndex": 3, "shotTimeSecs": 39.68, "damage": 100, "isKill": true}],
    "weapons":  [{"playerIndex": 0, "primary": {"weaponCategory": "AR/SMG", "isPrimary": true,
                  "initialAmmo": 176, "magazineSize": 26}, "secondary": {"...": "..."}, "allWeapons": ["..."]}],
    "loadouts": [{"playerIndex": 0, "operatorName": "Aruni", "primaryWeapon": "Mk 14 EBR",
                  "secondaryWeapon": "PRB92", "gadgets": ["SURYA GATE", "..."]}],
    "equipmentSwitches": [{"playerIndex": 0, "weaponEid": 4030569099, "timeSecs": 135.99}],
    "players": [{"playerIndex": 0, "username": "name", "operator": "Aruni", "teamIndex": 1,
                 "isAttacker": false, "entityId": 1065353216, "frames": ["<HUGE - drop these>"]}]
  }
}
```

Key facts: r6data references players by `playerIndex` (map through `analysis.players` to usernames); `header.matchID` equals the `.rec` header's matchID (our `parse_round` output `matchID` field) — that is the folder↔UUID alignment; `header.roundNumber` is 0-based and matches sorted `.rec` file order; `analysis.players[].frames` is enormous movement data and must be dropped at extraction.

Our parser's API (already shipped): `recparser.match.parse_match(folder, strict=False) -> {"parserVersion", "matchID", "rounds": [round_dict]}`; round dicts carry `matchID`, `players` (with `username`), `matchFeedback`, `_census`, `_errors`. Header-only parse for alignment: `read_header_magic(ByteReader(data))` then `read_header(r)` returns a `Header` with `.match_id` (`recparser/container.py`, `recparser/header.py`). Event-stream access: `decompress_stream(data, r.offset) -> (stream_bytes, section_count)` after the header read; `recparser.scan.scan(stream, [sig_bytes]) -> [Hit(offset, pattern_index)]` where `Hit.offset` is the index AFTER the signature's last byte. Known signatures (`recparser/round.py` PATTERNS): player `2207949bdc`, atk_op_swap `22a9260be4`, spawn `af9899ca`, time `1f07efc9`, match_feedback `5934e58b04`, defuser_timer `22a9c858d9`.

The 14 ground-truth matches live in `C:\Users\mnm04\Desktop\Saved GT Matches` (14 `Match-*` folders, 2026-07-11/12).

---

### Task 1: r6data reference extraction (`eval/extract_r6data_reference.py`)

**Files:**
- Create: `eval/extract_r6data_reference.py`
- Create: `tests/test_extract_r6data.py`
- Modify: `eval/roots.local.json` (gitignored — add the Saved GT Matches root)
- Create (generated + committed): `eval/reference-r6data/manifest.json`, `eval/reference-r6data/<uuid>/round-NN.json` × 69

**Interfaces:**
- Consumes: `recparser` header parse (see Reference section above); Siege Coach DB via `DATABASE_URL` in `C:\Users\mnm04\Desktop\Siege Coach\.env`.
- Produces: `slim_round(round_obj: dict) -> dict` and `read_database_url(env_path: Path) -> str` (unit-tested); on-disk reference layout `eval/reference-r6data/<match-uuid>/round-{NN}.json` (NN = 2-digit 0-based round number) and `eval/reference-r6data/manifest.json` with shape `{"knownBadFields": ["shotX", "shotY", "shotZ", "x", "y", "z"], "matches": {"<uuid>": "<folder-name>"}}`. Tasks 4 and 7 read both.

- [ ] **Step 0: Create the branch and register the eval root**

```powershell
git checkout -b phase-2
```

Edit `eval/roots.local.json` (NOT committed — file is gitignored) to add the backup root:

```json
{
  "roots": [
    "C:\\Program Files (x86)\\Steam\\steamapps\\common\\Tom Clancy's Rainbow Six Siege\\MatchReplay",
    "C:\\Users\\mnm04\\Desktop\\Siege Coach\\Saved Border Match",
    "C:\\Users\\mnm04\\Desktop\\Saved GT Matches"
  ]
}
```

- [ ] **Step 1: Write the failing tests**

Create `tests/test_extract_r6data.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from extract_r6data_reference import read_database_url, slim_round  # noqa: E402


def _r6data_round():
    return {
        "header": {"matchID": "u-1", "map": {"name": "Border"}, "roundNumber": 2,
                   "teams": [{"name": "YOUR TEAM"}]},
        "analysis": {
            "hits": [{"shooterIndex": 1, "victimIndex": 2, "damage": 40}],
            "shots": [{"playerIndex": 1, "seq": 7}],
            "shotDamages": [{"shooterIndex": 1, "damage": 40}],
            "weapons": [{"playerIndex": 0, "primary": {"weaponCategory": "AR/SMG"}}],
            "loadouts": [{"playerIndex": 0, "primaryWeapon": "R4-C", "gadgets": []}],
            "equipmentSwitches": [{"playerIndex": 0, "weaponEid": 1, "timeSecs": 5.0}],
            "players": [{"playerIndex": 0, "username": "a", "operator": "Ash",
                         "teamIndex": 0, "isAttacker": True, "entityId": 99,
                         "frames": [{"x": 1.0}] * 500}],
        },
        "locationUpdates": [{"big": "data"}],
        "positions": [{"big": "data"}],
    }


def test_slim_round_keeps_scored_arrays_and_alignment_header():
    slim = slim_round(_r6data_round())
    assert slim["hits"] == [{"shooterIndex": 1, "victimIndex": 2, "damage": 40}]
    assert slim["shots"] and slim["shotDamages"] and slim["weapons"]
    assert slim["loadouts"] and slim["equipmentSwitches"]
    assert slim["header"] == {"matchID": "u-1", "map": "Border", "roundNumber": 2}


def test_slim_round_drops_positions_and_player_frames():
    slim = slim_round(_r6data_round())
    assert "locationUpdates" not in slim and "positions" not in slim
    assert slim["players"] == [{"playerIndex": 0, "username": "a", "operator": "Ash",
                                "teamIndex": 0, "isAttacker": True}]


def test_slim_round_missing_arrays_become_empty():
    slim = slim_round({"header": {}, "analysis": {}})
    assert slim["hits"] == [] and slim["players"] == []


def test_read_database_url(tmp_path):
    env = tmp_path / ".env"
    env.write_text('FOO=1\nDATABASE_URL="postgresql://localhost/x"\n', encoding="utf-8")
    assert read_database_url(env) == "postgresql://localhost/x"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests\test_extract_r6data.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'extract_r6data_reference'`

- [ ] **Step 3: Write the script**

Create `eval/extract_r6data_reference.py`:

```python
"""One-shot extraction of r6data ground truth for phase 2.

Reads the 14 replay_matches.raw_response rows from the Siege Coach Postgres DB
(read-only), slims each round to the fields phase 2 scores against, aligns
DB match UUIDs to local .rec folders via the .rec header's own matchID, and
writes eval/reference-r6data/<uuid>/round-NN.json + manifest.json (committed).

MUST run under the Siege Coach venv (it has psycopg2; also Python 3.14):
  & "C:\\Users\\mnm04\\Desktop\\Siege Coach\\venv\\Scripts\\python.exe" eval\\extract_r6data_reference.py
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from recparser.container import read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402

SIEGE_COACH_ENV = Path(r"C:\Users\mnm04\Desktop\Siege Coach\.env")
KEEP_ANALYSIS = ("hits", "shots", "shotDamages", "weapons", "loadouts",
                 "equipmentSwitches", "players")
PLAYER_IDENTITY_FIELDS = ("playerIndex", "username", "operator", "teamIndex", "isAttacker")
KNOWN_BAD_FIELDS = ["shotX", "shotY", "shotZ", "x", "y", "z"]


def slim_round(round_obj: dict) -> dict:
    """Scored arrays + alignment header only; drops positions and player frames."""
    analysis = round_obj.get("analysis") or {}
    slim = {k: (analysis.get(k) or []) for k in KEEP_ANALYSIS}
    slim["players"] = [{f: p.get(f) for f in PLAYER_IDENTITY_FIELDS}
                       for p in slim["players"]]
    header = round_obj.get("header") or {}
    slim["header"] = {
        "matchID": header.get("matchID"),
        "map": (header.get("map") or {}).get("name"),
        "roundNumber": header.get("roundNumber"),
    }
    return slim


def read_database_url(env_path: Path) -> str:
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise KeyError(f"DATABASE_URL not found in {env_path}")


def folder_match_id(folder: Path) -> str:
    """Header-only parse of the first .rec — no zstd walk, so it's fast."""
    data = sorted(folder.glob("*.rec"))[0].read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    return read_header(r).match_id


def main() -> int:
    import psycopg2  # deliberately inside main: tests import this module without it

    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    uuid_to_folder: dict[str, str] = {}
    for root in roots:
        for f in sorted(Path(root).glob("Match-*")):
            if f.is_dir() and list(f.glob("*.rec")):
                uuid_to_folder[folder_match_id(f)] = f.name

    conn = psycopg2.connect(read_database_url(SIEGE_COACH_ENV))
    cur = conn.cursor()
    cur.execute("SELECT match_id, raw_response FROM replay_matches "
                "WHERE raw_response IS NOT NULL ORDER BY match_id")
    rows = cur.fetchall()
    conn.close()

    out_dir = REPO / "eval" / "reference-r6data"
    manifest: dict = {"knownBadFields": KNOWN_BAD_FIELDS, "matches": {}}
    written = 0
    for match_id, response in rows:
        if isinstance(response, str):
            response = json.loads(response)
        if match_id not in uuid_to_folder:
            print(f"WARN: no local folder for {match_id} — skipped")
            continue
        rounds = response.get("rounds", [])
        rec_count = len(list((_find_root(roots, uuid_to_folder[match_id])).glob("*.rec")))
        if rec_count != len(rounds):
            print(f"WARN: {match_id}: {rec_count} .rec files vs "
                  f"{len(rounds)} r6data rounds — check alignment")
        match_dir = out_dir / match_id
        match_dir.mkdir(parents=True, exist_ok=True)
        for i, round_obj in enumerate(rounds):
            n = round_obj.get("header", {}).get("roundNumber", i)
            (match_dir / f"round-{n:02d}.json").write_text(
                json.dumps(slim_round(round_obj), indent=1), encoding="utf-8")
            written += 1
        manifest["matches"][match_id] = uuid_to_folder[match_id]
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"{len(manifest['matches'])} matches, {written} rounds -> {out_dir}")
    return 0


def _find_root(roots: list[str], folder_name: str) -> Path:
    for root in roots:
        p = Path(root) / folder_name
        if p.is_dir():
            return p
    raise FileNotFoundError(folder_name)


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests\test_extract_r6data.py -v`
Expected: 4 passed

- [ ] **Step 5: Run the extraction for real**

Run from repo root:
`& "C:\Users\mnm04\Desktop\Siege Coach\venv\Scripts\python.exe" eval\extract_r6data_reference.py`
Expected output: `14 matches, 69 rounds -> ...eval\reference-r6data` with no WARN lines (a WARN is a stop-and-investigate signal, not a soft pass). Spot-check one file: `venv\Scripts\python -c "import json; d = json.load(open(sorted(__import__('pathlib').Path('eval/reference-r6data').glob('*/round-00.json'))[0])); print(sorted(d)); print(len(json.dumps(d)))"` — keys should be the 7 KEEP_ANALYSIS entries + header, and the file should be KBs, not MBs (frames dropped).

- [ ] **Step 6: Commit**

```powershell
git add eval/extract_r6data_reference.py tests/test_extract_r6data.py eval/reference-r6data
git commit -m "feat: r6data ground-truth extraction (14 matches / 69 rounds + manifest)"
```

---

### Task 2: Record dumper (`tools/research/dump_records.py`) + findings log scaffold

**Files:**
- Create: `tools/research/dump_records.py`
- Create: `tools/research/__init__.py` (empty — makes the interpret helpers importable by Task 5 and tests)
- Create: `tests/test_dump_records.py`
- Create: `docs/research/phase-2-findings.md`

**Interfaces:**
- Consumes: `recparser` container/scan (see Reference section).
- Produces: `interpret_windows(payload: bytes, step: int = 1, word: int = 4) -> list[dict]` (each: `offset`, `hex`, `u32`, `i32`, `f32`) and `format_record(sig_hex: str, stream_offset: int, payload: bytes) -> str`; CLI `dump_records.py <rec-file> --sig <hex> [--len 64] [--limit 20]`; `load_stream(rec_path: Path) -> bytes` (imported by Tasks 3 and 4).

- [ ] **Step 1: Write the failing tests**

Create `tests/test_dump_records.py`:

```python
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.dump_records import format_record, interpret_windows  # noqa: E402


def test_interpret_windows_decodes_known_float_and_ints():
    payload = struct.pack("<f", 1.5) + bytes([7, 0, 0, 0])
    ws = interpret_windows(payload)
    assert ws[0]["f32"] == 1.5
    assert ws[4]["u32"] == 7
    assert ws[0]["hex"] == "0000c03f"


def test_interpret_windows_slides_by_one_byte():
    ws = interpret_windows(bytes(6))
    assert [w["offset"] for w in ws] == [0, 1, 2]


def test_interpret_windows_signed():
    ws = interpret_windows((-2).to_bytes(4, "little", signed=True))
    assert ws[0]["i32"] == -2
    assert ws[0]["u32"] == 4294967294


def test_format_record_headers_and_rows():
    out = format_record("22d9133cba", 4096, struct.pack("<f", 134.2))
    assert "sig=22d9133cba" in out and "offset=4096" in out
    assert "134.2" in out
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests\test_dump_records.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'tools.research'`

- [ ] **Step 3: Write the tool**

Create empty `tools/research/__init__.py` (and ensure `tools/__init__.py` exists — create empty if absent). Create `tools/research/dump_records.py`:

```python
"""Dump raw records for a signature from a .rec event stream, with each
sliding 4-byte window interpreted as u32/i32/f32 LE — the primary instrument
for phase-2 interactive research (spec: research tooling section).

Usage (repo root):
  venv\\Scripts\\python tools\\research\\dump_records.py <file.rec> --sig 22d9133cba [--len 64] [--limit 20]
"""
import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.scan import scan  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402


def interpret_windows(payload: bytes, step: int = 1, word: int = 4) -> list[dict]:
    out = []
    for o in range(0, len(payload) - word + 1, step):
        w = payload[o:o + word]
        out.append({
            "offset": o,
            "hex": w.hex(),
            "u32": int.from_bytes(w, "little"),
            "i32": int.from_bytes(w, "little", signed=True),
            "f32": struct.unpack("<f", w)[0],
        })
    return out


def format_record(sig_hex: str, stream_offset: int, payload: bytes) -> str:
    lines = [f"sig={sig_hex} offset={stream_offset} len={len(payload)}"]
    for w in interpret_windows(payload):
        f32 = f"{w['f32']:.6g}"
        lines.append(f"  +{w['offset']:03d} {w['hex']}  u32={w['u32']:<12} "
                     f"i32={w['i32']:<12} f32={f32}")
    return "\n".join(lines)


def load_stream(rec_path: Path) -> bytes:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rec", type=Path)
    ap.add_argument("--sig", required=True, help="signature hex, e.g. 22d9133cba")
    ap.add_argument("--len", dest="length", type=int, default=64,
                    help="payload bytes to dump after the signature")
    ap.add_argument("--limit", type=int, default=20, help="max records (0 = all)")
    args = ap.parse_args()

    stream = load_stream(args.rec)
    sig = bytes.fromhex(args.sig)
    hits = scan(stream, [sig])
    print(f"{len(hits)} hits for {args.sig} in {args.rec.name}")
    shown = hits if args.limit == 0 else hits[:args.limit]
    for h in shown:
        print(format_record(args.sig, h.offset, stream[h.offset:h.offset + args.length]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests\test_dump_records.py -v`
Expected: 4 passed

- [ ] **Step 5: Smoke-test against a real round**

Run: `venv\Scripts\python tools\research\dump_records.py "C:\Users\mnm04\Desktop\Saved GT Matches\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec" --sig 22d9133cba --limit 2`
Expected: `N hits for 22d9133cba ...` (N > 0 — this is the kill-feed indicator) and two formatted record dumps.

- [ ] **Step 6: Create the findings log scaffold**

Create `docs/research/phase-2-findings.md`:

```markdown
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
```

- [ ] **Step 7: Commit**

```powershell
git add tools/__init__.py tools/research/__init__.py tools/research/dump_records.py tests/test_dump_records.py docs/research/phase-2-findings.md
git commit -m "feat: record dumper research tool + findings log scaffold"
```

---

### Task 3: Signature miner (`tools/research/mine_signatures.py`)

**Files:**
- Create: `tools/research/mine_signatures.py`
- Create: `tests/test_mine_signatures.py`

**Interfaces:**
- Consumes: `load_stream` from `tools.research.dump_records` (Task 2).
- Produces: `mine_ngrams(stream: bytes, n: int = 4, known: tuple[bytes, ...] = ()) -> collections.Counter` (keys: n-byte `bytes`; excludes any n-gram that is a substring of a known signature and any n-gram whose bytes are all identical); CLI `mine_signatures.py <rec-file> [--n 4] [--top 40] [--min-count 10]`. Task 4's workflow feeds its output (candidate sig hex list) to `correlate_counts.py`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_mine_signatures.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.mine_signatures import mine_ngrams  # noqa: E402


def test_mine_counts_repeated_ngrams():
    stream = b"\x01\x02\x03\x04" * 3 + b"\xaa\xbb"
    counts = mine_ngrams(stream)
    assert counts[b"\x01\x02\x03\x04"] == 3


def test_mine_excludes_substrings_of_known_signatures():
    known = (bytes.fromhex("2207949bdc"),)
    stream = bytes.fromhex("2207949bdc") * 5
    counts = mine_ngrams(stream, known=known)
    assert bytes.fromhex("2207949b") not in counts
    assert bytes.fromhex("07949bdc") not in counts


def test_mine_skips_constant_ngrams():
    counts = mine_ngrams(bytes(100))
    assert b"\x00\x00\x00\x00" not in counts
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests\test_mine_signatures.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'tools.research.mine_signatures'`

- [ ] **Step 3: Write the tool**

Create `tools/research/mine_signatures.py`:

```python
"""Mine candidate record signatures: frequent byte n-grams in the event
stream that are NOT part of the six known signatures. Bridges "we know six
signatures" and "which unknown one fires 362x in a 362-shot round" (spec:
research tooling). Feed the winners to correlate_counts.py.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\mine_signatures.py <file.rec> [--n 4] [--top 40] [--min-count 10]
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.research.dump_records import load_stream  # noqa: E402

KNOWN_SIGNATURES = tuple(bytes.fromhex(s) for s in (
    "2207949bdc", "22a9260be4", "af9899ca", "1f07efc9", "5934e58b04", "22a9c858d9",
))


def mine_ngrams(stream: bytes, n: int = 4, known: tuple[bytes, ...] = ()) -> Counter:
    excluded = set()
    for sig in known:
        for i in range(len(sig) - n + 1):
            excluded.add(sig[i:i + n])
    counts: Counter = Counter()
    for i in range(len(stream) - n + 1):
        g = stream[i:i + n]
        if g in excluded or g.count(g[0]) == n:
            continue
        counts[g] += 1
    return counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("rec", type=Path)
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--min-count", type=int, default=10)
    args = ap.parse_args()

    counts = mine_ngrams(load_stream(args.rec), n=args.n, known=KNOWN_SIGNATURES)
    for gram, c in counts.most_common(args.top):
        if c < args.min_count:
            break
        print(f"{gram.hex()}  {c}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests\test_mine_signatures.py -v`
Expected: 3 passed

- [ ] **Step 5: Smoke-test against a real round**

Run: `venv\Scripts\python tools\research\mine_signatures.py "C:\Users\mnm04\Desktop\Saved GT Matches\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec" --top 10`
Expected: ten `hexgram  count` lines, counts descending (takes seconds — pure-Python pass over ~MBs is fine for research use).

- [ ] **Step 6: Commit**

```powershell
git add tools/research/mine_signatures.py tests/test_mine_signatures.py
git commit -m "feat: signature miner research tool"
```

---

### Task 4: Count correlator (`tools/research/correlate_counts.py`)

**Files:**
- Create: `tools/research/correlate_counts.py`
- Create: `tests/test_correlate_counts.py`

**Interfaces:**
- Consumes: `load_stream` (Task 2); `eval/reference-r6data/` refs + manifest (Task 1).
- Produces: `rank_correlations(sig_counts: dict[str, list[float]], gt_counts: dict[str, list[float]], min_r: float = 0.8) -> list[tuple[str, str, float]]` sorted by descending r; `gt_quantities(ref_round: dict) -> dict[str, int]` with keys `hits`, `shots`, `kills`, `equipmentSwitches`, `loadouts`; CLI `correlate_counts.py --sigs <file-with-hex-per-line> [--min-r 0.8]` that walks every manifest match/round.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_correlate_counts.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.correlate_counts import gt_quantities, rank_correlations  # noqa: E402


def test_perfect_correlation_ranks_first():
    sig_counts = {"aa": [1, 2, 3, 4], "bb": [4, 1, 1, 9]}
    gt_counts = {"shots": [10, 20, 30, 40]}
    ranked = rank_correlations(sig_counts, gt_counts)
    assert ranked[0][0] == "aa" and ranked[0][1] == "shots"
    assert ranked[0][2] > 0.999


def test_constant_series_skipped_not_crashing():
    ranked = rank_correlations({"aa": [2, 2, 2]}, {"hits": [1, 2, 3]})
    assert ranked == []


def test_below_min_r_excluded():
    ranked = rank_correlations({"aa": [1, 9, 2, 8]}, {"hits": [5, 5, 6, 4]}, min_r=0.99)
    assert ranked == []


def test_gt_quantities_counts_arrays_and_kills():
    ref = {"hits": [{}, {}], "shots": [{}] * 5, "loadouts": [{}] * 9,
           "equipmentSwitches": [{}],
           "shotDamages": [{"isKill": True}, {"isKill": False}, {"isKill": True}]}
    q = gt_quantities(ref)
    assert q == {"hits": 2, "shots": 5, "kills": 2, "equipmentSwitches": 1, "loadouts": 9}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests\test_correlate_counts.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write the tool**

Create `tools/research/correlate_counts.py`:

```python
"""Rank candidate signatures by how their per-round firing counts correlate
with per-round ground-truth quantities across all 69 GT rounds (spec:
anchor-and-correlate lever 1). Candidates come from mine_signatures.py.

Usage (repo root):
  venv\\Scripts\\python tools\\research\\correlate_counts.py --sigs candidates.txt [--min-r 0.8]
"""
import argparse
import json
import sys
from pathlib import Path
from statistics import correlation

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from tools.research.dump_records import load_stream  # noqa: E402

REF_DIR = REPO / "eval" / "reference-r6data"


def gt_quantities(ref_round: dict) -> dict[str, int]:
    return {
        "hits": len(ref_round.get("hits") or []),
        "shots": len(ref_round.get("shots") or []),
        "kills": sum(1 for s in (ref_round.get("shotDamages") or []) if s.get("isKill")),
        "equipmentSwitches": len(ref_round.get("equipmentSwitches") or []),
        "loadouts": len(ref_round.get("loadouts") or []),
    }


def rank_correlations(sig_counts: dict[str, list[float]],
                      gt_counts: dict[str, list[float]],
                      min_r: float = 0.8) -> list[tuple[str, str, float]]:
    out = []
    for sig, xs in sig_counts.items():
        if len(set(xs)) < 2:
            continue
        for name, ys in gt_counts.items():
            if len(xs) != len(ys) or len(set(ys)) < 2:
                continue
            r = correlation(xs, ys)
            if r >= min_r:
                out.append((sig, name, r))
    return sorted(out, key=lambda t: -t[2])


def _round_files_for(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.rec"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sigs", required=True, type=Path,
                    help="file with one candidate signature hex per line")
    ap.add_argument("--min-r", type=float, default=0.8)
    args = ap.parse_args()

    sigs = [line.strip() for line in args.sigs.read_text().splitlines() if line.strip()]
    manifest = json.loads((REF_DIR / "manifest.json").read_text())
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]

    sig_counts: dict[str, list[float]] = {s: [] for s in sigs}
    gt_counts: dict[str, list[float]] = {}
    for uuid, folder_name in sorted(manifest["matches"].items()):
        folder = next(Path(r) / folder_name for r in roots
                      if (Path(r) / folder_name).is_dir())
        ref_files = sorted((REF_DIR / uuid).glob("round-*.json"))
        rec_files = _round_files_for(folder)
        for ref_file, rec_file in zip(ref_files, rec_files):
            stream = load_stream(rec_file)
            for s in sigs:
                sig_counts[s].append(float(stream.count(bytes.fromhex(s))))
            for name, v in gt_quantities(json.loads(ref_file.read_text())).items():
                gt_counts.setdefault(name, []).append(float(v))

    for sig, name, r in rank_correlations(sig_counts, gt_counts, args.min_r):
        print(f"{sig}  ~  {name}   r={r:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests\test_correlate_counts.py -v`
Expected: 4 passed

- [ ] **Step 5: Commit**

```powershell
git add tools/research/correlate_counts.py tests/test_correlate_counts.py
git commit -m "feat: per-round count correlator research tool"
```

(No real-data smoke step: it needs a candidates file, which is a research-session product. The first session exercises it end-to-end.)

---

### Task 5: Field matcher (`tools/research/match_fields.py`)

**Files:**
- Create: `tools/research/match_fields.py`
- Create: `tests/test_match_fields.py`

**Interfaces:**
- Consumes: nothing beyond stdlib (`struct`).
- Produces: `value_at(payload: bytes, offset: int, kind: str) -> int | float | None` (kinds `u8`, `u16`, `u32`, `f32`, all LE; `None` when the payload is too short) and `field_scores(records: list[bytes], expected: list[float | int], kind: str, tol: float = 0.0) -> dict[int, float]` mapping byte offset → fraction of records whose decoded value matches its expected value within `tol`. Used interactively during research sessions (import from a REPL or ad-hoc scripts).

- [ ] **Step 1: Write the failing tests**

Create `tests/test_match_fields.py`:

```python
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.match_fields import field_scores, value_at  # noqa: E402


def _record(damage: int, time: float) -> bytes:
    # 5 junk bytes, u8 damage at +5, 3 junk, f32 time at +9
    return b"\x51\x52\x53\x54\x55" + bytes([damage]) + b"\x61\x62\x63" + struct.pack("<f", time)


def test_value_at_kinds():
    payload = struct.pack("<f", 2.5)
    assert value_at(payload, 0, "f32") == 2.5
    assert value_at(b"\x07", 0, "u8") == 7
    assert value_at(b"\x01\x02", 0, "u16") == 513
    assert value_at(b"\x01", 0, "u32") is None


def test_field_scores_finds_planted_fields():
    records = [_record(38, 134.2), _record(100, 12.5), _record(1, 99.0)]
    damage_scores = field_scores(records, [38, 100, 1], "u8")
    assert damage_scores[5] == 1.0
    time_scores = field_scores(records, [134.2, 12.5, 99.0], "f32", tol=0.001)
    assert time_scores[9] == 1.0


def test_field_scores_no_false_full_match_on_junk_offsets():
    records = [_record(38, 134.2), _record(100, 12.5), _record(1, 99.0)]
    scores = field_scores(records, [38, 100, 1], "u8")
    full = [o for o, s in scores.items() if s == 1.0]
    assert full == [5]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests\test_match_fields.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write the tool**

Create `tools/research/match_fields.py`:

```python
"""Field-layout scoring: given N record payloads and the N ground-truth
values expected inside them (aligned by order), report which byte offset +
interpretation reproduces the expected value in every record (spec:
anchor-and-correlate lever 2). Import from a REPL during research sessions:

  from tools.research.match_fields import field_scores
  field_scores(records, [h["damage"] for h in gt_hits], "u8")
"""
import struct

_SIZES = {"u8": 1, "u16": 2, "u32": 4, "f32": 4}


def value_at(payload: bytes, offset: int, kind: str) -> int | float | None:
    size = _SIZES[kind]
    if offset + size > len(payload):
        return None
    w = payload[offset:offset + size]
    if kind == "f32":
        return struct.unpack("<f", w)[0]
    return int.from_bytes(w, "little")


def field_scores(records: list[bytes], expected: list[float | int],
                 kind: str, tol: float = 0.0) -> dict[int, float]:
    if len(records) != len(expected):
        raise ValueError(f"{len(records)} records vs {len(expected)} expected values")
    max_len = max((len(r) for r in records), default=0)
    scores: dict[int, float] = {}
    for offset in range(max_len - _SIZES[kind] + 1):
        hits = total = 0
        for rec, want in zip(records, expected):
            got = value_at(rec, offset, kind)
            if got is None:
                continue
            total += 1
            if abs(got - want) <= tol:
                hits += 1
        if total:
            scores[offset] = hits / total
    return scores
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests\test_match_fields.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```powershell
git add tools/research/match_fields.py tests/test_match_fields.py
git commit -m "feat: field-layout matcher research tool"
```

---

### Task 6: Explained-parity comparators (`eval/compare_r6data.py`)

**Files:**
- Create: `eval/compare_r6data.py`
- Create: `tests/test_compare_r6data.py`

**Interfaces:**
- Consumes: our round dicts (future keys `hits`, `shots`, `loadouts` — may be absent, treat as `[]`) and slim reference rounds (Task 1 shapes).
- Produces (all consumed by Task 7):
  - `index_to_name(ref_round: dict) -> dict[int, str]`
  - `compare_hits(ours: list[dict], ref: list[dict], idx2name: dict[int, str], time_tol: float = 0.5) -> tuple[float, float, list[str]]`
  - `compare_shots(ours, ref, idx2name, time_tol=0.5) -> tuple[float, float, list[str]]`
  - `compare_loadouts(ours, ref, idx2name) -> tuple[float, float, list[str]]`
  - `apply_triage(mismatches: list[dict], triage_entries: list[dict]) -> dict` returning `{"r6dataBug": int, "oursBug": int, "unexplained": [mismatch dicts]}`.
  - **Scoring invariant: one mismatch string == exactly one lost point** (this is what makes per-entry triage arithmetic sound).
  - Mismatch dicts (built by Task 7 around the strings): `{"matchId", "round", "field", "detail"}`; triage entries in `eval/mismatch-triage.json` are the same four keys + `"verdict"` (`ours-bug` | `r6data-bug` | `unexplained`) + `"evidence"`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_compare_r6data.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from compare_r6data import (  # noqa: E402
    apply_triage, compare_hits, compare_loadouts, compare_shots, index_to_name,
)

IDX = {0: "alice", 1: "bob", 2: "carol"}


def _ref_hit(**kw):
    d = {"shooterIndex": 0, "victimIndex": 1, "damage": 40, "isKill": False,
         "isDBNO": False, "headshot": False, "hitTimeSecs": 30.0}
    d.update(kw)
    return d


def _our_hit(**kw):
    d = {"shooter": "alice", "victim": "bob", "damage": 40, "isKill": False,
         "isDBNO": False, "headshot": False, "hitTimeSecs": 30.2}
    d.update(kw)
    return d


def test_index_to_name():
    ref = {"players": [{"playerIndex": 0, "username": "alice"},
                       {"playerIndex": 1, "username": "bob"}]}
    assert index_to_name(ref) == {0: "alice", 1: "bob"}


def test_identical_hits_full_score_no_mismatches():
    p, q, mm = compare_hits([_our_hit()], [_ref_hit()], IDX)
    assert p == q and mm == []


def test_missing_hit_costs_one_point_one_line():
    p, q, mm = compare_hits([], [_ref_hit()], IDX)
    assert q - p == len(mm) == 1


def test_hit_time_out_of_tolerance_costs_one_point():
    p, q, mm = compare_hits([_our_hit(hitTimeSecs=31.0)], [_ref_hit()], IDX, time_tol=0.5)
    assert q - p == len(mm) == 1
    assert "time" in mm[0]


def test_empty_both_sides_scores_one_free_point():
    p, q, mm = compare_hits([], [], IDX)
    assert (p, q, mm) == (1.0, 1.0, [])


def test_shots_per_player_counts_and_seq_alignment():
    ref = [{"playerIndex": 0, "seq": 1, "timeInSeconds": 10.0, "yaw": 90.0, "pitch": -5.0},
           {"playerIndex": 0, "seq": 2, "timeInSeconds": 11.0, "yaw": 91.0, "pitch": -5.0}]
    ours = [{"shooter": "alice", "seq": 1, "timeSecs": 10.1, "yaw": 90.0, "pitch": -5.0},
            {"shooter": "alice", "seq": 2, "timeSecs": 11.1, "yaw": 91.0, "pitch": -5.0}]
    p, q, mm = compare_shots(ours, ref, IDX)
    assert p == q and mm == []


def test_shot_count_mismatch_costs():
    ref = [{"playerIndex": 0, "seq": 1, "timeInSeconds": 10.0, "yaw": 0.0, "pitch": 0.0}]
    p, q, mm = compare_shots([], ref, IDX)
    assert p < q and mm


def test_loadout_field_mismatch_one_line_per_field():
    ref = [{"playerIndex": 0, "operatorName": "Ash", "primaryWeapon": "R4-C",
            "secondaryWeapon": "5.7 USG", "gadgets": ["BREACH CHARGE"]}]
    ours = [{"username": "alice", "operator": "Ash", "primaryWeapon": "G36C",
             "secondaryWeapon": "5.7 USG", "gadgets": ["BREACH CHARGE"]}]
    p, q, mm = compare_loadouts(ours, ref, IDX)
    assert q - p == len(mm) == 1
    assert "primaryWeapon" in mm[0]


def test_apply_triage_r6data_bug_removed_ours_bug_kept():
    mm = [{"matchId": "u", "round": 0, "field": "hits", "detail": "d1"},
          {"matchId": "u", "round": 0, "field": "hits", "detail": "d2"},
          {"matchId": "u", "round": 0, "field": "hits", "detail": "d3"}]
    triage = [{"matchId": "u", "round": 0, "field": "hits", "detail": "d1",
               "verdict": "r6data-bug", "evidence": "their gadget table is lossy"},
              {"matchId": "u", "round": 0, "field": "hits", "detail": "d2",
               "verdict": "ours-bug", "evidence": "we drop late hits"}]
    out = apply_triage(mm, triage)
    assert out["r6dataBug"] == 1 and out["oursBug"] == 1
    assert [m["detail"] for m in out["unexplained"]] == ["d3"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests\test_compare_r6data.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write the comparators**

Create `eval/compare_r6data.py`:

```python
"""Explained-parity comparators: our combat output vs r6data slim references.

Scoring invariant: ONE mismatch string == ONE lost point, so triage entries
(eval/mismatch-triage.json) can adjust scores per-entry. r6data references
players by playerIndex; map through the ref round's players before comparing.
Position fields (manifest knownBadFields) are never compared here by
construction — comparators only read the fields listed in the keys below.
"""
from collections import Counter


def index_to_name(ref_round: dict) -> dict[int, str]:
    return {p["playerIndex"]: p["username"] for p in ref_round.get("players") or []}


def _hit_key(shooter: str, victim: str, h: dict) -> tuple:
    return (shooter, victim, h.get("damage"), bool(h.get("isKill")),
            bool(h.get("isDBNO")), bool(h.get("headshot")))


def compare_hits(ours: list[dict], ref: list[dict], idx2name: dict[int, str],
                 time_tol: float = 0.5) -> tuple[float, float, list[str]]:
    points = possible = 0.0
    mismatches: list[str] = []
    our_groups: dict[tuple, list[dict]] = {}
    for h in ours:
        our_groups.setdefault(_hit_key(h.get("shooter", ""), h.get("victim", ""), h), []).append(h)
    ref_groups: dict[tuple, list[dict]] = {}
    for h in ref:
        key = _hit_key(idx2name.get(h.get("shooterIndex"), "?"),
                       idx2name.get(h.get("victimIndex"), "?"), h)
        ref_groups.setdefault(key, []).append(h)
    if not ours and not ref:
        return 1.0, 1.0, []
    for key in set(our_groups) | set(ref_groups):
        og = sorted(our_groups.get(key, []), key=lambda h: h.get("hitTimeSecs", 0.0))
        rg = sorted(ref_groups.get(key, []), key=lambda h: h.get("hitTimeSecs", 0.0))
        for our_h, ref_h in zip(og, rg):
            possible += 2  # identity + time
            points += 1
            dt = abs(our_h.get("hitTimeSecs", 0.0) - ref_h.get("hitTimeSecs", 0.0))
            if dt <= time_tol:
                points += 1
            else:
                mismatches.append(f"hit {key}: time off by {dt:.2f}s")
        for extra in og[len(rg):]:
            possible += 1
            mismatches.append(f"hit extra (ours only): {key} t={extra.get('hitTimeSecs')}")
        for missing in rg[len(og):]:
            possible += 1
            mismatches.append(f"hit missing (ref only): {key} t={missing.get('hitTimeSecs')}")
    return points, possible, mismatches


def compare_shots(ours: list[dict], ref: list[dict], idx2name: dict[int, str],
                  time_tol: float = 0.5) -> tuple[float, float, list[str]]:
    points = possible = 0.0
    mismatches: list[str] = []
    our_counts = Counter(s.get("shooter", "") for s in ours)
    ref_counts = Counter(idx2name.get(s.get("playerIndex"), "?") for s in ref)
    if not ours and not ref:
        return 1.0, 1.0, []
    for name in set(our_counts) | set(ref_counts):
        a, b = our_counts[name], ref_counts[name]
        possible += max(a, b)
        points += min(a, b)
        if a != b:
            mismatches.extend([f"shots count {name}: ours={a} ref={b}"] * abs(a - b))
    our_by_seq = {s.get("seq"): s for s in ours if s.get("seq") is not None}
    for r in ref:
        s = our_by_seq.get(r.get("seq"))
        if s is None:
            continue
        possible += 1
        dt = abs(s.get("timeSecs", 0.0) - r.get("timeInSeconds", 0.0))
        aim_ok = (abs(s.get("yaw", 0.0) - r.get("yaw", 0.0)) <= 0.01
                  and abs(s.get("pitch", 0.0) - r.get("pitch", 0.0)) <= 0.01)
        if dt <= time_tol and aim_ok:
            points += 1
        else:
            mismatches.append(f"shot seq={r.get('seq')}: dt={dt:.2f}s aim_ok={aim_ok}")
    return points, possible, mismatches


_LOADOUT_FIELDS = ("operator", "primaryWeapon", "secondaryWeapon")
_REF_LOADOUT_FIELDS = {"operator": "operatorName", "primaryWeapon": "primaryWeapon",
                       "secondaryWeapon": "secondaryWeapon"}


def compare_loadouts(ours: list[dict], ref: list[dict],
                     idx2name: dict[int, str]) -> tuple[float, float, list[str]]:
    points = possible = 0.0
    mismatches: list[str] = []
    our_by_name = {lo.get("username", ""): lo for lo in ours}
    ref_by_name = {idx2name.get(lo.get("playerIndex"), "?"): lo for lo in ref}
    if not ours and not ref:
        return 1.0, 1.0, []
    for name in set(our_by_name) | set(ref_by_name):
        o, r = our_by_name.get(name), ref_by_name.get(name)
        if o is None or r is None:
            possible += 1
            side = "ref only" if o is None else "ours only"
            mismatches.append(f"loadout {name}: {side}")
            continue
        for f in _LOADOUT_FIELDS:
            possible += 1
            a, b = o.get(f), r.get(_REF_LOADOUT_FIELDS[f])
            if a == b:
                points += 1
            else:
                mismatches.append(f"loadout {name} {f}: ours={a!r} ref={b!r}")
        possible += 1
        if sorted(o.get("gadgets") or []) == sorted(r.get("gadgets") or []):
            points += 1
        else:
            mismatches.append(f"loadout {name} gadgets: ours={sorted(o.get('gadgets') or [])} "
                              f"ref={sorted(r.get('gadgets') or [])}")
    return points, possible, mismatches


def apply_triage(mismatches: list[dict], triage_entries: list[dict]) -> dict:
    def key(e: dict) -> tuple:
        return (e.get("matchId"), e.get("round"), e.get("field"), e.get("detail"))

    verdicts = {key(t): t.get("verdict") for t in triage_entries}
    out = {"r6dataBug": 0, "oursBug": 0, "unexplained": []}
    for m in mismatches:
        v = verdicts.get(key(m))
        if v == "r6data-bug":
            out["r6dataBug"] += 1
        elif v == "ours-bug":
            out["oursBug"] += 1
        else:
            out["unexplained"].append(m)
    return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests\test_compare_r6data.py -v`
Expected: 9 passed

- [ ] **Step 5: Commit**

```powershell
git add eval/compare_r6data.py tests/test_compare_r6data.py
git commit -m "feat: explained-parity comparators for r6data ground truth"
```

---

### Task 7: r6data eval runner (`eval/run_eval_r6data.py`) + triage file + baseline run

**Files:**
- Create: `eval/run_eval_r6data.py`
- Create: `eval/mismatch-triage.json`
- Create: `tests/test_run_eval_r6data.py`

**Interfaces:**
- Consumes: Task 6 comparators; Task 1 manifest/refs; `recparser.match.parse_match`; `eval/mismatch-triage.json` `{"entries": [...]}` (entry shape in Task 6).
- Produces: `score_round(our_round: dict, ref_round: dict, match_id: str, round_no: int) -> tuple[float, float, list[dict]]` (mismatch dicts, one lost point each); CLI writes `eval/results/r6data-<utc>.json` and prints per-match table + `TOTAL raw=X% net=Y% unexplained=N`.

- [ ] **Step 1: Write the failing test**

Create `tests/test_run_eval_r6data.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from run_eval_r6data import score_round  # noqa: E402

REF = {
    "players": [{"playerIndex": 0, "username": "alice"},
                {"playerIndex": 1, "username": "bob"}],
    "hits": [{"shooterIndex": 0, "victimIndex": 1, "damage": 100, "isKill": True,
              "isDBNO": False, "headshot": True, "hitTimeSecs": 39.4}],
    "shots": [],
    "loadouts": [],
}


def test_score_round_missing_hits_produces_structured_mismatch():
    p, q, mm = score_round({}, REF, "uuid-1", 0)
    assert p < q
    hit_mm = [m for m in mm if m["field"] == "hits"]
    assert hit_mm and hit_mm[0]["matchId"] == "uuid-1" and hit_mm[0]["round"] == 0
    assert all(set(m) == {"matchId", "round", "field", "detail"} for m in mm)


def test_score_round_perfect_when_ours_matches():
    ours = {"hits": [{"shooter": "alice", "victim": "bob", "damage": 100, "isKill": True,
                      "isDBNO": False, "headshot": True, "hitTimeSecs": 39.5}],
            "shots": [], "loadouts": []}
    p, q, mm = score_round(ours, REF, "uuid-1", 0)
    assert p == q and mm == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests\test_run_eval_r6data.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write the runner and the empty triage file**

Create `eval/mismatch-triage.json`:

```json
{
  "entries": []
}
```

Create `eval/run_eval_r6data.py`:

```python
"""Phase-2 differential eval: recparser combat output vs r6data references.

Usage: venv\\Scripts\\python eval\\run_eval_r6data.py
Reads eval/reference-r6data/ (Task 1) and eval/mismatch-triage.json; prints
raw agreement, net agreement (excluding triaged r6data bugs), and the count
of unexplained mismatches. Done gate (spec): net >= 95% AND unexplained == 0.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare_r6data import (  # noqa: E402
    apply_triage, compare_hits, compare_loadouts, compare_shots, index_to_name,
)
from recparser.match import parse_match  # noqa: E402

REF_DIR = REPO / "eval" / "reference-r6data"


def score_round(our_round: dict, ref_round: dict, match_id: str,
                round_no: int) -> tuple[float, float, list[dict]]:
    idx2name = index_to_name(ref_round)
    points = possible = 0.0
    mismatches: list[dict] = []
    sections = (
        ("hits", compare_hits(our_round.get("hits") or [],
                              ref_round.get("hits") or [], idx2name)),
        ("shots", compare_shots(our_round.get("shots") or [],
                                ref_round.get("shots") or [], idx2name)),
        ("loadouts", compare_loadouts(our_round.get("loadouts") or [],
                                      ref_round.get("loadouts") or [], idx2name)),
    )
    for field, (p, q, mm) in sections:
        points += p
        possible += q
        mismatches += [{"matchId": match_id, "round": round_no, "field": field,
                        "detail": d} for d in mm]
    return points, possible, mismatches


def main() -> int:
    manifest = json.loads((REF_DIR / "manifest.json").read_text())
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    triage = json.loads((REPO / "eval" / "mismatch-triage.json").read_text())["entries"]

    total_points = total_possible = 0.0
    all_mismatches: list[dict] = []
    per_match = []
    for uuid, folder_name in sorted(manifest["matches"].items()):
        folder = next((Path(r) / folder_name for r in roots
                       if (Path(r) / folder_name).is_dir()), None)
        if folder is None:
            print(f"WARN: folder {folder_name} not under any eval root — skipped")
            continue
        ours = parse_match(folder, strict=False)
        points = possible = 0.0
        for ref_file in sorted((REF_DIR / uuid).glob("round-*.json")):
            n = int(ref_file.stem.split("-")[1])
            ref_round = json.loads(ref_file.read_text(encoding="utf-8"))
            our_round = ours["rounds"][n] if n < len(ours["rounds"]) else {}
            p, q, mm = score_round(our_round, ref_round, uuid, n)
            points += p
            possible += q
            all_mismatches += mm
        total_points += points
        total_possible += possible
        pct = round(100 * points / possible, 2) if possible else 0.0
        per_match.append({"match": uuid, "folder": folder_name, "points": points,
                          "possible": possible, "pct": pct})
        print(f"{folder_name}: {points:.0f}/{possible:.0f} ({pct}%)")

    t = apply_triage(all_mismatches, triage)
    raw = round(100 * total_points / total_possible, 2) if total_possible else 0.0
    net_possible = total_possible - t["r6dataBug"]
    net = round(100 * total_points / net_possible, 2) if net_possible else 0.0
    print(f"\nTOTAL raw={raw}% net={net}% "
          f"(r6data-bug excluded: {t['r6dataBug']}, ours-bug: {t['oursBug']}, "
          f"unexplained: {len(t['unexplained'])})")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    out = REPO / "eval" / "results" / f"r6data-{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(
        {"timestamp": stamp, "rawPct": raw, "netPct": net,
         "r6dataBugCount": t["r6dataBug"], "oursBugCount": t["oursBug"],
         "unexplainedCount": len(t["unexplained"]),
         "unexplained": t["unexplained"][:200], "matches": per_match}, indent=2),
        encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests\test_run_eval_r6data.py -v`
Expected: 2 passed

- [ ] **Step 5: Baseline run against real data**

Run: `venv\Scripts\python eval\run_eval_r6data.py`
Expected: 14 per-match lines; TOTAL raw well under 5% (we emit no combat data yet — the only points are the empty-vs-empty freebies in rounds with no hits/shots, if any); a large unexplained count; a results file written. This is the documented phase-2 starting baseline, not a failure.

- [ ] **Step 6: Regression-check the phase-1 eval and full suite**

Run: `venv\Scripts\python -m pytest tests -v` — expected: all pass (66 existing + 29 new).
Run: `venv\Scripts\python eval\run_eval.py` — expected: `TOTAL ... = 100.0%` unchanged.

- [ ] **Step 7: Commit**

```powershell
git add eval/run_eval_r6data.py eval/mismatch-triage.json tests/test_run_eval_r6data.py eval/results
git commit -m "feat: r6data explained-parity eval runner + baseline run"
```

---

## After this plan

Infrastructure complete → first **interactive research session** (with the user, in-session, per spec): literature check, then signature mining + count correlation targeting the loadout/weapons records. Each cracked layout goes into `docs/research/phase-2-findings.md` and gets its own short productionization plan (decoder in `recparser/combat.py` + serializer keys + eval wiring), executed subagent-style like this one.
