# r6-rec-parser Phase 0–1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A pure-Python parser that opens `.rec` Rainbow Six Siege replays and emits r6-dissect-parity JSON (header, players, kill feed, round outcomes) plus an unknown-signature census, scored by a differential eval against a patched r6-dissect build — the quota-independence milestone.

**Architecture:** Port r6-dissect's format knowledge (container = "dissect" magic + uncompressed property header + concatenated zstd frames; events = byte-signature pattern scan over the decompressed stream, one listener per known signature). Every module mirrors the Go behavior bit-for-bit, including its quirks, so the differential eval measures parity, not style. Deviations from Go are allowed only where the Go is demonstrably buggy AND the deviation is commented at the site.

**Tech Stack:** Python 3.14 (stdlib `compression.zstd`, PEP 784 — zero runtime dependencies), pytest (dev), Go toolchain (one-time, ground-truth generator only), PowerShell scripts for tooling.

## Global Constraints

- Repo root: `C:\Users\mnm04\Desktop\r6-rec-parser`. All paths below are relative to it. Work on branch `phase-0-1` (create from master in Task 1).
- Python: `py -3.14` (3.14.6 installed). Venv at `venv/`; ALWAYS run python/pytest via `venv\Scripts\python` / `venv\Scripts\python -m pytest`. (Bare `python` on this machine is a broken 3.8.)
- Runtime dependencies: **none** (stdlib only). `compression.zstd` import must have a `pyzstd` fallback shim (identical API) in case of stdlib surprise; do not install pyzstd unless the stdlib import actually fails.
- Supported replay versions: `codeVersion >= 8673114` (Y9S4) only. Older versions raise `UnsupportedVersion`. All version-branch code from Go for older seasons is deliberately NOT ported (YAGNI — no test data exists for them).
- JSON field names must match r6-dissect's exactly (they are compared by the eval): `gameVersion`, `codeVersion`, `timestamp`, `matchType`, `map`, `site`, `recordingPlayerID`, `recordingProfileID`, `additionalTags`, `gamemode`, `roundsPerMatch`, `roundsPerMatchOvertime`, `roundNumber`, `overtimeRoundNumber`, `teams`, `players`, `gmSettings`, `playlistCategory`, `matchID`, `matchFeedback`. Enum-ish values serialize as `{"name": <stringer name>, "id": <int>}`; unknown ids get stringer-style names like `Operator(12345)`.
- NEVER commit `.rec` files or decompressed streams. Test fixtures are synthetic byte strings built in test code; integration tests read the real file at a default path and `skipif` when absent.
- `parserVersion` for this phase: `"0.1.0"`.
- Reference Go source for porting: a clone of `https://github.com/redraskal/r6-dissect` pinned to commit `e6c2ca80f7f895e320ca0f8ded0f30136888ffac`. When a task says "mirrors reader.go:298" it refers to that commit.
- Commit at the end of every task (this repo is new; the feature-branch commit exception applies). Commit messages end with `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.
- Real sample round file for integration tests (validated by hand on 2026-07-13; header property format, values below are known-correct):
  `C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec`
  Known facts about it: magic `dissect`; props include `version=Y11S2_Alpha04`, `code=9769907`, `datetime=2026-07-11-19-41-15`, `matchtype=1`, `worldid=407987100456` (BorderY10), `gamemodeid=400168582901` (QuickMatchBomb), `id=a3e58861-8764-4cd9-a9e3-5740ebe2ac1c`, `teamscore0=1`, `teamscore1=1`, `roundnumber=1`, `recordingprofileid` present; header property section ends at byte offset 2974; first real zstd frame at byte offset 370848.

## Format cheat-sheet (port targets, from the pinned commit)

- **Container** (`dissect/reader.go`, `dissect/header.go`): file starts with `dissect` (7 bytes ASCII). Then an unknown versioning blob — skip until the END of the SECOND run of seven consecutive `0x00` bytes (`readHeaderMagic`, header.go:307). Then the property header, UNCOMPRESSED. After the properties, scan forward for zstd magic `28 B5 2F FD`; each occurrence starts a zstd frame; decompress all frames and concatenate → the **event stream**. (Pre-Y8S4 files are one whole-file zstd stream — out of scope, raise `UnsupportedVersion` when the first 4 bytes are the zstd magic.)
- **Header string** (header.go:575): 1 length byte, then EXACTLY seven `0x00` bytes, then `length` bytes of UTF-8.
- **Header properties** (header.go:341): repeated (key,value) header-strings until key `teamscore1` has landed in the props map. Player blocks: a `playerid` key opens a new player; a `playlistcategory` or `id` key closes it. Inside a player block, known keys (`playerid,playername,team,heroname,alliance,roleimage,rolename,roleportrait`) go to the player; **unknown keys fall through to the global props map** (this is what terminates the loop when `teamscore0/1` arrive mid-player-block — verified on the real file; missing this deadlocks the loop). A player block closed by end-of-loop (rather than a closing key) is DROPPED — mirror this; the event stream's player records are the authoritative player source.
- **Stream primitives** (reader.go:298–345): `Bytes(n)` = advance n, return the n bytes just passed; error if offset lands at/after end. `Int` = 1 byte. `String` = 1 length byte + that many bytes. `Uint32`/`Uint64` = skip 1 size byte, then 4/8 bytes little-endian. `Seek(pattern)` = advance byte-by-byte until pattern matched (naive matcher that resets on mismatch without re-testing the current byte — mirror it).
- **Event signatures** (reader.go:60–72), listener starts reading at the byte AFTER the last signature byte:
  | name | signature (hex) | listener |
  |---|---|---|
  | player | `22 07 94 9B DC` | readPlayer (player.go:10) |
  | atk_op_swap | `22 A9 26 0B E4` | readAtkOpSwap (player.go:173) |
  | spawn | `AF 98 99 CA` | readSpawn (site.go:12) |
  | time | `1F 07 EF C9` | readTime (time.go:11) — Y8S1+ path only |
  | match_feedback | `59 34 E5 8B 04` | readMatchFeedback (feedback.go:60) — Y9S1Update3+ path only |
  | defuser_timer | `22 A9 C8 58 D9` | readDefuserTimer (defuse.go:9) |
- **Scoreboard signatures** (`EC DA 4F 80`, `4D 73 7F 9E`, `1C D2 B1 9D`) are NOT ported in this phase. Consequence check done: the killer-username-fix that depends on scoreboard data (time.go:71-73) is a no-op in Go anyway (it mutates a range-loop copy), so skipping scoreboard costs zero kill-feed parity. Assists/score stats are the only loss; they're excluded from the eval field list and noted in the CHANGELOG as a follow-up.
- **Round outcome** (time.go:46 `roundEnd`, Y9S4+ path only): team won = `startingScore < score` per team; then feedback overrides: `DefuserDisableComplete` → that player's team won, winCondition `DisabledDefuser`, stop; else a `DefuserPlantComplete` planter → planter's team won, winCondition `DefusedBomb`, stop. No other winCondition is set on Y9S4+ (Go returns early) — mirror, don't "improve".

---

### Task 1: Repo scaffold

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `LICENSE`, `README.md`, `CHANGELOG.md`, `recparser/__init__.py`, `recparser/errors.py`, `tests/test_scaffold.py`

**Interfaces:**
- Produces: package `recparser` importable; exception hierarchy `RecParserError` > (`InvalidRecFile`, `UnsupportedVersion`, `StreamError` > `EndOfStream`). `StreamError(message, offset=None)` carries `.offset`.

- [ ] **Step 1: Branch and venv**

```powershell
cd C:\Users\mnm04\Desktop\r6-rec-parser
git checkout -b phase-0-1
py -3.14 -m venv venv
venv\Scripts\python -m pip install pytest
venv\Scripts\python -c "from compression.zstd import ZstdDecompressor; print('stdlib zstd ok')"
```
Expected: `stdlib zstd ok`. (If ImportError: `venv\Scripts\python -m pip install pyzstd` and note it — the container module's import shim covers both.)

- [ ] **Step 2: Write the project files**

`pyproject.toml`:
```toml
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "r6-rec-parser"
version = "0.1.0"
description = "Reverse-engineered parser for Rainbow Six Siege .rec match replays"
requires-python = ">=3.14"

[tool.setuptools]
packages = ["recparser"]

[tool.pytest.ini_options]
testpaths = ["tests"]
```

`.gitignore`:
```
venv/
__pycache__/
.pytest_cache/
*.rec
*.egg-info/
tools/r6-dissect-src/
tools/*.exe
eval/roots.local.json
```

`LICENSE`: MIT license text, `Copyright (c) 2026 Milan Malhotra`.

`README.md`:
```markdown
# r6-rec-parser

Reverse-engineered parser for Rainbow Six Siege `.rec` match replay files.
Pure Python, zero runtime dependencies, versioned JSON output.

Status: phase 0–1 (container + known event format). See `docs/specs/` for the
design and roadmap (shots/hits and player positions are later phases).

## Attribution

The container format and known event signatures were ported from
[r6-dissect](https://github.com/redraskal/r6-dissect) (MIT, © redraskal),
which this project uses as its ground-truth reference implementation.
```

`CHANGELOG.md`:
```markdown
# Changelog

(unreleased — phase 0–1 in progress)
```

`recparser/__init__.py`:
```python
PARSER_VERSION = "0.1.0"
```

`recparser/errors.py`:
```python
class RecParserError(Exception):
    """Base for all r6-rec-parser errors."""


class InvalidRecFile(RecParserError):
    """Not a dissect-format replay file."""


class UnsupportedVersion(RecParserError):
    """Replay is from a game version older than we support (< Y9S4)."""


class StreamError(RecParserError):
    """Decoding failed at a byte offset."""

    def __init__(self, message: str, offset: int | None = None):
        super().__init__(f"{message} (offset={offset})" if offset is not None else message)
        self.offset = offset


class EndOfStream(StreamError):
    """Ran past the end of the data (mirrors Go io.EOF; usually benign near stream end)."""
```

`tests/test_scaffold.py`:
```python
from recparser import PARSER_VERSION
from recparser.errors import EndOfStream, StreamError, RecParserError


def test_version_string():
    assert PARSER_VERSION == "0.1.0"


def test_exception_hierarchy():
    assert issubclass(EndOfStream, StreamError)
    assert issubclass(StreamError, RecParserError)
    e = StreamError("boom", offset=42)
    assert e.offset == 42 and "42" in str(e)
```

- [ ] **Step 3: Run tests**

Run: `venv\Scripts\python -m pytest -v`
Expected: 2 passed.

- [ ] **Step 4: Commit**

```powershell
git add -A
git commit -m "chore: scaffold recparser package (py3.14, zero-dep, pytest)"
```

---

### Task 2: ByteReader stream primitives

**Files:**
- Create: `recparser/stream.py`, `tests/test_stream.py`

**Interfaces:**
- Produces: `ByteReader(data: bytes, offset: int = 0)` with attributes `.data`, `.offset` and methods `.skip(n) -> None`, `.bytes(n) -> bytes`, `.uint8() -> int`, `.string() -> str`, `.uint32() -> int`, `.uint64() -> int`, `.seek(pattern: bytes) -> None`. All raise `EndOfStream` past the end. Mirrors reader.go:290–345 exactly, including that consuming the final byte raises (Go's `offset >= len` check).

- [ ] **Step 1: Write the failing tests**

`tests/test_stream.py`:
```python
import pytest
from recparser.stream import ByteReader
from recparser.errors import EndOfStream


def test_bytes_and_offset():
    r = ByteReader(b"abcdef")
    assert r.bytes(2) == b"ab"
    assert r.offset == 2
    assert r.bytes(3) == b"cde"


def test_reading_final_byte_raises_like_go():
    # Go's Skip errors when offset >= len(b): consuming the last byte is EOF.
    r = ByteReader(b"ab")
    assert r.bytes(1) == b"a"
    with pytest.raises(EndOfStream):
        r.bytes(1)


def test_uint8_string():
    r = ByteReader(b"\x03abcX")
    assert r.string() == "abc"
    assert r.offset == 4


def test_uint32_uint64_skip_size_byte_little_endian():
    r = ByteReader(b"\xff\x01\x00\x00\x00" + b"\xff" + (2**40).to_bytes(8, "little") + b"pad")
    assert r.uint32() == 1
    assert r.uint64() == 2**40


def test_seek_positions_after_pattern():
    r = ByteReader(b"xxNEEDLEyy")
    r.seek(b"NEEDLE")
    assert r.bytes(1) == b"y"


def test_seek_mirrors_go_naive_restart():
    # Go's Seek resets its index on mismatch WITHOUT re-testing the current
    # byte as a new pattern start, so "aab" is NOT found in "aaab".
    r = ByteReader(b"aaab....")
    with pytest.raises(EndOfStream):
        r.seek(b"aab")


def test_seek_raises_end_of_stream_when_absent():
    r = ByteReader(b"hay")
    with pytest.raises(EndOfStream):
        r.seek(b"needle")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_stream.py -v`
Expected: FAIL — `ModuleNotFoundError: recparser.stream`.

- [ ] **Step 3: Implement**

`recparser/stream.py`:
```python
"""Byte-stream primitives mirroring r6-dissect's Reader (reader.go:290-345).

Faithful-port notes:
- skip/bytes raise EndOfStream when the offset lands at or past the end,
  which means consuming the final byte raises — exactly like Go's
  `offset >= len(b)` check. Listeners rely on this behaving identically.
- uint32/uint64 skip one leading size byte (the format always writes it).
- seek uses the same naive matcher as Go: on mismatch the pattern index
  resets to 0 without re-testing the current byte as a new start.
"""
from .errors import EndOfStream


class ByteReader:
    def __init__(self, data: bytes, offset: int = 0):
        self.data = data
        self.offset = offset

    def skip(self, n: int) -> None:
        self.offset += n
        if self.offset >= len(self.data):
            raise EndOfStream("end of stream", self.offset)

    def bytes(self, n: int) -> bytes:
        self.skip(n)
        return self.data[self.offset - n : self.offset]

    def uint8(self) -> int:
        return self.bytes(1)[0]

    def string(self) -> str:
        size = self.uint8()
        return self.bytes(size).decode("utf-8", errors="replace")

    def uint32(self) -> int:
        self.skip(1)
        return int.from_bytes(self.bytes(4), "little")

    def uint64(self) -> int:
        self.skip(1)
        return int.from_bytes(self.bytes(8), "little")

    def seek(self, pattern: bytes) -> None:
        i = 0
        while True:
            b = self.bytes(1)[0]
            if b != pattern[i]:
                i = 0
                continue
            i += 1
            if i == len(pattern):
                return
```

- [ ] **Step 4: Run tests**

Run: `venv\Scripts\python -m pytest tests/test_stream.py -v`
Expected: 7 passed.

- [ ] **Step 5: Commit**

```powershell
git add recparser/stream.py tests/test_stream.py
git commit -m "feat: ByteReader stream primitives (faithful reader.go port)"
```

---

### Task 3: Container — magic, header skip, zstd stream decompression

**Files:**
- Create: `recparser/container.py`, `tests/test_container.py`

**Interfaces:**
- Consumes: `ByteReader`, `errors`.
- Produces: `read_header_magic(r: ByteReader) -> None` (validates `dissect`, leaves `r.offset` at the first header property); `decompress_stream(data: bytes, start: int) -> tuple[bytes, int]` returning (concatenated decompressed event stream, zstd section count); module constants `ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"`, `DISSECT_MAGIC = b"dissect"`. Raises `InvalidRecFile` on bad magic; raises `UnsupportedVersion` if the file starts with the zstd magic (pre-Y8S4 whole-file compression).

- [ ] **Step 1: Write the failing tests**

`tests/test_container.py`:
```python
import os
from pathlib import Path

import pytest

from recparser.container import DISSECT_MAGIC, ZSTD_MAGIC, decompress_stream, read_header_magic
from recparser.errors import InvalidRecFile, UnsupportedVersion
from recparser.stream import ByteReader

SAMPLE = Path(os.environ.get(
    "REC_SAMPLE",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"
    r"\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec",
))


def _compress(payload: bytes) -> bytes:
    try:
        from compression.zstd import compress
    except ImportError:
        from pyzstd import compress
    return compress(payload)


def _magic_blob() -> bytes:
    # "dissect" + junk + two runs of seven 0x00 (the unknown version scheme),
    # mirroring what readHeaderMagic skips.
    return DISSECT_MAGIC + b"\x01\x02" + b"\x00" * 7 + b"\x05" + b"\x00" * 7


def test_read_header_magic_positions_after_second_zero_run():
    blob = _magic_blob() + b"PROPS"
    r = ByteReader(blob)
    read_header_magic(r)
    assert r.bytes(5) == b"PROPS"


def test_read_header_magic_rejects_garbage():
    with pytest.raises(InvalidRecFile):
        read_header_magic(ByteReader(b"notdissect" + b"\x00" * 20))


def test_whole_file_zstd_is_unsupported_version():
    with pytest.raises(UnsupportedVersion):
        read_header_magic(ByteReader(ZSTD_MAGIC + b"\x00" * 20))


def test_decompress_stream_concatenates_frames():
    a, b = _compress(b"A" * 100), _compress(b"B" * 50)
    data = b"header-junk" + a + b"gap-bytes" + b
    stream, sections = decompress_stream(data, 0)
    assert stream == b"A" * 100 + b"B" * 50
    assert sections == 2


def test_decompress_stream_skips_false_magic():
    # A stray zstd magic in the uncompressed prefix must not abort the scan.
    data = ZSTD_MAGIC + b"\x99\x99" + _compress(b"REAL")
    stream, sections = decompress_stream(data, 0)
    assert stream == b"REAL"
    assert sections == 1


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_real_file_decompresses():
    data = SAMPLE.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    stream, sections = decompress_stream(data, r.offset)
    assert sections >= 1
    assert len(stream) > 1_000_000  # event streams are tens of MB
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_container.py -v`
Expected: FAIL — `ModuleNotFoundError: recparser.container`.

- [ ] **Step 3: Implement**

`recparser/container.py`:
```python
"""Container handling: dissect magic, header skip, zstd event-stream extraction.

Mirrors reader.go readChunkedData/readHeaderMagic and header.go
testFileCompression at pinned commit e6c2ca8. Deviation from Go (commented
below): on a zstd magic that fails to decompress with zero output (a false
positive inside uncompressed data), we advance the search past it instead of
failing the whole file — Go would error here; robustness win, parity-neutral.
"""
try:
    from compression.zstd import ZstdDecompressor, ZstdError
except ImportError:  # pragma: no cover - stdlib module expected on 3.14
    from pyzstd import ZstdDecompressor, ZstdError

from .errors import InvalidRecFile, UnsupportedVersion
from .stream import ByteReader

DISSECT_MAGIC = b"dissect"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def read_header_magic(r: ByteReader) -> None:
    head = r.bytes(7)
    if head[:4] == ZSTD_MAGIC:
        raise UnsupportedVersion("whole-file zstd (< Y8S4) is not supported")
    if head != DISSECT_MAGIC:
        raise InvalidRecFile("missing 'dissect' magic")
    # Skip the unknown versioning scheme: advance to the end of the SECOND
    # run of seven consecutive 0x00 bytes (readHeaderMagic, header.go:307).
    n = 0
    t = 0
    while t != 2:
        b = r.uint8()
        if b == 0:
            if n != 6:
                n += 1
            else:
                n = 0
                t += 1
        elif n > 0:
            n = 0


def decompress_stream(data: bytes, start: int) -> tuple[bytes, int]:
    """Concatenate every zstd frame found from `start` onward.

    Frame boundaries are discovered exactly like Go: find the magic, hand the
    remainder to the decompressor, then resume searching after the bytes the
    frame actually consumed (so magic-like bytes INSIDE a frame are skipped).
    """
    out = bytearray()
    sections = 0
    pos = data.find(ZSTD_MAGIC, start)
    while pos != -1:
        d = ZstdDecompressor()
        try:
            chunk = d.decompress(data[pos:])
        except ZstdError:
            # False-positive magic in uncompressed bytes; Go errors, we skip.
            pos = data.find(ZSTD_MAGIC, pos + 1)
            continue
        out += chunk
        sections += 1
        consumed = (len(data) - pos) - len(d.unused_data)
        pos = data.find(ZSTD_MAGIC, pos + max(consumed, 1))
    return bytes(out), sections
```

- [ ] **Step 4: Run tests**

Run: `venv\Scripts\python -m pytest tests/test_container.py -v`
Expected: 6 passed (or 5 passed + 1 skipped if the sample file is missing).

- [ ] **Step 5: Commit**

```powershell
git add recparser/container.py tests/test_container.py
git commit -m "feat: container magic + chunked zstd event-stream extraction"
```

---

### Task 4: ID tables (operators, maps, gamemodes, roles) generated from Go source

**Files:**
- Create: `tools/gen_ids.py`, `recparser/ids.py` (generated then committed), `tests/test_ids.py`

**Interfaces:**
- Consumes: a local clone of r6-dissect at the pinned commit (path passed as argv).
- Produces: `recparser/ids.py` with dicts `OPERATORS: dict[int, str]`, `MAPS: dict[int, str]`, `GAME_MODES: dict[int, str]`, `MATCH_TYPES: dict[int, str]`, `OPERATOR_ROLES: dict[int, str]` ('Attack'/'Defense'); constants `RECRUIT = 359656345734`, `MIN_SUPPORTED_CODE = 8673114`, `Y9S1U3 = 8211379`, `Y9S3 = 8506016`, `Y9S4 = 8673114`; functions `operator_name(op_id) -> str`, `map_name(map_id) -> str`, `gamemode_name(gid) -> str`, `matchtype_name(mid) -> str` (each falls back to stringer style, e.g. `Operator(12345)`), and `role_of(op_id) -> str | None` (None for unknown — our equivalent of patching r6-dissect's panic).

- [ ] **Step 1: Clone the pinned source (build tooling input, gitignored)**

```powershell
cd C:\Users\mnm04\Desktop\r6-rec-parser
git clone https://github.com/redraskal/r6-dissect tools/r6-dissect-src
git -C tools/r6-dissect-src checkout e6c2ca80f7f895e320ca0f8ded0f30136888ffac
```

- [ ] **Step 2: Write the generator**

`tools/gen_ids.py`:
```python
"""One-time generator: parse r6-dissect Go source into recparser/ids.py.

Usage: venv\\Scripts\\python tools\\gen_ids.py tools\\r6-dissect-src
Re-run (and re-commit ids.py) only when bumping the pinned r6-dissect commit.
"""
import re
import sys
from pathlib import Path

PINNED = "e6c2ca80f7f895e320ca0f8ded0f30136888ffac"

src = Path(sys.argv[1])
header_go = (src / "dissect" / "header.go").read_text(encoding="utf-8")
roles_go = (src / "dissect" / "operator_roles.go").read_text(encoding="utf-8")

tables = {"MatchType": {}, "GameMode": {}, "Map": {}, "Operator": {}}
for name, typ, val in re.findall(
    r"^\s*(\w+)\s+(MatchType|GameMode|Map|Operator)\s*=\s*(\d+)", header_go, re.M
):
    tables[typ][int(val)] = name

roles = {
    int(op_id): role
    for op_id, role in re.findall(r"^\s*(\d+):\s*(Attack|Defense),", roles_go, re.M)
}

assert len(tables["Operator"]) > 70, "operator table looks incomplete"
assert len(tables["Map"]) > 30, "map table looks incomplete"
assert len(roles) > 70, "role table looks incomplete"


def fmt(d):
    return "{\n" + "".join(f"    {k}: {v!r},\n" for k, v in sorted(d.items())) + "}"


out = f'''"""ID -> name tables. GENERATED by tools/gen_ids.py from r6-dissect
commit {PINNED} — do not edit by hand; re-run the generator instead."""

MATCH_TYPES: dict[int, str] = {fmt(tables["MatchType"])}

GAME_MODES: dict[int, str] = {fmt(tables["GameMode"])}

MAPS: dict[int, str] = {fmt(tables["Map"])}

OPERATORS: dict[int, str] = {fmt(tables["Operator"])}

OPERATOR_ROLES: dict[int, str] = {fmt(roles)}

RECRUIT = 359656345734

# dissect/version.go
Y9S1U3 = 8211379
Y9S3 = 8506016
Y9S4 = 8673114
MIN_SUPPORTED_CODE = Y9S4


def _stringer(table: dict[int, str], type_name: str, value: int) -> str:
    return table.get(value, f"{{type_name}}({{value}})")


def operator_name(op_id: int) -> str:
    return _stringer(OPERATORS, "Operator", op_id)


def map_name(map_id: int) -> str:
    return _stringer(MAPS, "Map", map_id)


def gamemode_name(gid: int) -> str:
    return _stringer(GAME_MODES, "GameMode", gid)


def matchtype_name(mid: int) -> str:
    return _stringer(MATCH_TYPES, "MatchType", mid)


def role_of(op_id: int) -> str | None:
    """Unknown operators return None instead of panicking (r6-dissect's
    stale-table panic is the #1 breakage on new seasons)."""
    return OPERATOR_ROLES.get(op_id)
'''
Path("recparser/ids.py").write_text(out, encoding="utf-8")
print(
    f"wrote recparser/ids.py: {len(tables['Operator'])} operators, "
    f"{len(tables['Map'])} maps, {len(roles)} roles"
)
```

- [ ] **Step 3: Run the generator**

Run: `venv\Scripts\python tools\gen_ids.py tools\r6-dissect-src`
Expected: `wrote recparser/ids.py: 7x operators, 3x maps, 7x roles` (counts above the asserts).

- [ ] **Step 4: Write tests**

`tests/test_ids.py`:
```python
from recparser.ids import (
    MIN_SUPPORTED_CODE, RECRUIT, gamemode_name, map_name, matchtype_name,
    operator_name, role_of,
)


def test_known_values_from_real_border_match():
    assert map_name(407987100456) == "BorderY10"
    assert gamemode_name(400168582901) == "QuickMatchBomb"
    assert matchtype_name(1) == "QuickMatch"
    assert operator_name(92270642604) == "Jager"


def test_roles():
    assert role_of(92270642604) == "Defense"   # Jager
    assert role_of(92270642656) == "Attack"    # Ash
    assert role_of(999) is None                # unknown: no panic, ever
    assert role_of(RECRUIT) is None


def test_stringer_fallback_for_unknown_ids():
    assert operator_name(12345) == "Operator(12345)"
    assert map_name(7) == "Map(7)"


def test_version_floor():
    assert MIN_SUPPORTED_CODE == 8673114
```

- [ ] **Step 5: Run tests**

Run: `venv\Scripts\python -m pytest tests/test_ids.py -v`
Expected: 4 passed.

- [ ] **Step 6: Commit (generated file included deliberately)**

```powershell
git add tools/gen_ids.py recparser/ids.py tests/test_ids.py
git commit -m "feat: generated id/name/role tables from pinned r6-dissect source"
```

---

### Task 5: Header decode

**Files:**
- Create: `recparser/header.py`, `tests/test_header.py`

**Interfaces:**
- Consumes: `ByteReader`, `errors`, `ids.MIN_SUPPORTED_CODE`.
- Produces:
  ```python
  @dataclass
  class Team:  name: str = ""; starting_score: int = 0; score: int = 0; won: bool = False; win_condition: str = ""; role: str = ""

  @dataclass
  class HeaderPlayer:
      id: int = 0; profile_id: str = ""; username: str = ""; team_index: int = 0
      operator: int = 0; hero_name: int = 0; alliance: int = 0; role_image: int = 0
      role_name: str = ""; role_portrait: int = 0; spawn: str = ""
      dissect_id: bytes = b""; ui_id: int = 0

  @dataclass
  class Header:
      game_version: str; code_version: int; timestamp: datetime; match_type: int
      map_id: int; site: str = ""; recording_player_id: int = 0
      recording_profile_id: str = ""; additional_tags: str = ""; game_mode: int = 0
      rounds_per_match: int = 0; rounds_per_match_overtime: int = 0
      round_number: int = 0; overtime_round_number: int = 0
      teams: list[Team] = ...; players: list[HeaderPlayer] = ...
      gm_settings: list[int] = ...; playlist_category: int = 0; match_id: str = ""
  ```
  `read_header_string(r) -> str`; `read_header(r) -> Header` (raises `UnsupportedVersion` if `code_version < MIN_SUPPORTED_CODE`); helper `player_index_by_username(header, username) -> int` and `player_index_by_dissect_id(header, dissect_id: bytes) -> int` (both -1 when absent).

- [ ] **Step 1: Write the failing tests**

`tests/test_header.py`:
```python
import os
from pathlib import Path

import pytest

from recparser.container import decompress_stream, read_header_magic
from recparser.errors import InvalidRecFile, UnsupportedVersion
from recparser.header import Header, read_header, read_header_string
from recparser.stream import ByteReader

SAMPLE = Path(os.environ.get(
    "REC_SAMPLE",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"
    r"\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec",
))

SEP = b"\x00" * 7


def hstr(s: str) -> bytes:
    b = s.encode()
    return bytes([len(b)]) + SEP + b


def props(*pairs: tuple[str, str]) -> bytes:
    return b"".join(hstr(k) + hstr(v) for k, v in pairs)


BASE = [
    ("version", "Y11S2_Alpha04"), ("code", "9769907"),
    ("datetime", "2026-07-11-19-41-15"), ("matchtype", "1"),
    ("worldid", "407987100456"), ("recordingplayerid", "42"),
    ("recordingprofileid", "prof-uuid"), ("additionaltags", ""),
    ("gamemodeid", "400168582901"), ("roundspermatch", "4"),
    ("roundspermatchovertime", "3"), ("roundnumber", "1"),
    ("overtimeroundnumber", "0"), ("teamname0", "YOUR TEAM"),
    ("teamname1", "ENEMY TEAM"), ("gmsetting", "180"),
    ("id", "match-uuid"), ("playlistcategory", "22"),
]


def test_read_header_string():
    r = ByteReader(hstr("hello") + b"tail")
    assert read_header_string(r) == "hello"


def test_read_header_string_rejects_bad_separator():
    r = ByteReader(b"\x03\x01\x00\x00\x00\x00\x00\x00abc")
    with pytest.raises(InvalidRecFile):
        read_header_string(r)


def _full(player_keys=(), tail=(("startingteamscore0", "0"), ("startingteamscore1", "1"),
                              ("teamscore0", "1"), ("teamscore1", "1"))):
    # NOTE: startingteamscore MUST precede teamscore1 — the header loop
    # terminates the moment teamscore1 lands in props (real files order it so).
    return props(*BASE, *player_keys, *tail) + b"\xff"  # trailing byte so EOS isn't hit


def test_header_scalars():
    h = read_header(ByteReader(_full()))
    assert h.code_version == 9769907
    assert h.map_id == 407987100456
    assert h.match_id == "match-uuid"
    assert h.playlist_category == 22
    assert h.timestamp.strftime("%Y-%m-%dT%H:%M:%SZ") == "2026-07-11T19:41:15Z"
    assert [t.score for t in h.teams] == [1, 1]
    assert [t.starting_score for t in h.teams] == [0, 1]
    assert h.gm_settings == [180]


def test_player_block_and_props_fallthrough():
    # teamscore arrives while a player block is open: unknown player keys must
    # fall through to global props (this terminates the loop) and the open
    # player block is dropped — both mirror header.go:341.
    player = [("playerid", "111"), ("playername", "alice"), ("team", "1"),
              ("heroname", "5"), ("alliance", "3"), ("roleimage", "9"),
              ("rolename", "ACE"), ("roleportrait", "7")]
    h = read_header(ByteReader(props(*BASE, *player,
                                     ("startingteamscore0", "1"),
                                     ("startingteamscore1", "0"),
                                     ("teamscore0", "2"), ("teamscore1", "0")) + b"\xff"))
    assert h.players == []          # open block dropped, like Go
    assert h.teams[0].score == 2    # fallthrough landed in props


def test_closed_player_block_is_kept():
    # A second 'playerid' closes the previous player.
    two = [("playerid", "111"), ("playername", "alice"), ("team", "0"),
           ("playerid", "222"), ("playername", "bob"), ("team", "1")]
    h = read_header(ByteReader(_full(player_keys=two)))
    # 'id' (matchID, in BASE tail order after players)... see note below.
    assert [p.username for p in h.players] == ["alice"]
    assert h.players[0].id == 111 and h.players[0].team_index == 0


def test_old_version_rejected():
    old = [(k, v) if k != "code" else ("code", "8111697") for k, v in BASE]
    with pytest.raises(UnsupportedVersion):
        read_header(ByteReader(props(*old, ("startingteamscore0", "0"),
                                     ("startingteamscore1", "0"),
                                     ("teamscore0", "0"), ("teamscore1", "0")) + b"\xff"))


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_real_file_header():
    data = SAMPLE.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    h = read_header(r)
    assert h.code_version == 9769907
    assert h.game_version == "Y11S2_Alpha04"
    assert h.match_id == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
    assert h.map_id == 407987100456
    assert h.game_mode == 400168582901
    assert h.match_type == 1
    assert (h.teams[0].score, h.teams[1].score) == (1, 1)
    assert r.offset == 2974  # validated by hand 2026-07-13
```

Note on `test_closed_player_block_is_kept`: with `BASE` ordered as defined, the `id` key appears BEFORE the player block, so bob's block stays open and is dropped at loop end while alice's was closed by bob's `playerid`. That asymmetry is Go-faithful.

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_header.py -v`
Expected: FAIL — `ModuleNotFoundError: recparser.header`.

- [ ] **Step 3: Implement**

`recparser/header.py`:
```python
"""Header property decode. Faithful port of header.go readHeader/readHeaderString.

Two load-bearing quirks verified against a real Y11S2 file:
- Unknown keys inside an open player block fall through to the GLOBAL props
  map. teamscore0/1 can arrive mid-player-block; without the fallthrough the
  loop never sees 'teamscore1' and runs off the end of the header.
- A player block still open when the loop ends is DROPPED. The event stream's
  player records (events.read_player) are the authoritative player list.
"""
from dataclasses import dataclass, field
from datetime import datetime

from .errors import InvalidRecFile, UnsupportedVersion
from .ids import MIN_SUPPORTED_CODE
from .stream import ByteReader

_SEP = b"\x00" * 7
_PLAYER_KEYS = {
    "playerid", "playername", "team", "heroname", "alliance",
    "roleimage", "rolename", "roleportrait",
}


@dataclass
class Team:
    name: str = ""
    starting_score: int = 0
    score: int = 0
    won: bool = False
    win_condition: str = ""
    role: str = ""


@dataclass
class HeaderPlayer:
    id: int = 0
    profile_id: str = ""
    username: str = ""
    team_index: int = 0
    operator: int = 0
    hero_name: int = 0
    alliance: int = 0
    role_image: int = 0
    role_name: str = ""
    role_portrait: int = 0
    spawn: str = ""
    dissect_id: bytes = b""
    ui_id: int = 0


@dataclass
class Header:
    game_version: str = ""
    code_version: int = 0
    timestamp: datetime | None = None
    match_type: int = 0
    map_id: int = 0
    site: str = ""
    recording_player_id: int = 0
    recording_profile_id: str = ""
    additional_tags: str = ""
    game_mode: int = 0
    rounds_per_match: int = 0
    rounds_per_match_overtime: int = 0
    round_number: int = 0
    overtime_round_number: int = 0
    teams: list[Team] = field(default_factory=lambda: [Team(), Team()])
    players: list[HeaderPlayer] = field(default_factory=list)
    gm_settings: list[int] = field(default_factory=list)
    playlist_category: int = 0
    match_id: str = ""


def read_header_string(r: ByteReader) -> str:
    size = r.uint8()
    if r.bytes(7) != _SEP:
        raise InvalidRecFile(f"invalid header string separator at offset {r.offset}")
    return r.bytes(size).decode("utf-8", errors="replace")


_PLAYER_INT_FIELDS = {
    "playerid": "id", "team": "team_index", "heroname": "hero_name",
    "alliance": "alliance", "roleimage": "role_image", "roleportrait": "role_portrait",
}


def read_header(r: ByteReader) -> Header:
    props: dict[str, str] = {}
    gm_settings: list[int] = []
    players: list[HeaderPlayer] = []
    current: HeaderPlayer | None = None

    while "teamscore1" not in props:
        k = read_header_string(r)
        v = read_header_string(r)
        if k == "playerid":
            if current is not None:
                players.append(current)
            current = HeaderPlayer()
        if k in ("playlistcategory", "id") and current is not None:
            players.append(current)
            current = None
        if current is None:
            if k == "gmsetting":
                gm_settings.append(int(v))
            else:
                props[k] = v
        else:
            if k in _PLAYER_INT_FIELDS:
                setattr(current, _PLAYER_INT_FIELDS[k], int(v))
            elif k == "playername":
                current.username = v
            elif k == "rolename":
                current.role_name = v
            else:
                props[k] = v  # fallthrough — terminates the loop (see docstring)

    h = Header(players=players, gm_settings=gm_settings)
    h.game_version = props["version"]
    h.code_version = int(props["code"])
    if h.code_version < MIN_SUPPORTED_CODE:
        raise UnsupportedVersion(
            f"codeVersion {h.code_version} < {MIN_SUPPORTED_CODE} (Y9S4); not supported"
        )
    h.timestamp = datetime.strptime(props["datetime"], "%Y-%m-%d-%H-%M-%S")
    h.match_type = int(props["matchtype"])
    h.map_id = int(props["worldid"])
    h.recording_player_id = int(props["recordingplayerid"])
    h.recording_profile_id = props.get("recordingprofileid", "")
    h.additional_tags = props.get("additionaltags", "")
    h.game_mode = int(props["gamemodeid"])
    h.rounds_per_match = int(props["roundspermatch"])
    h.rounds_per_match_overtime = int(props["roundspermatchovertime"])
    h.round_number = int(props["roundnumber"])
    h.overtime_round_number = int(props["overtimeroundnumber"])
    h.teams[0].name = props.get("teamname0", "")
    h.teams[1].name = props.get("teamname1", "")
    if props.get("playlistcategory"):
        try:
            h.playlist_category = int(props["playlistcategory"])
        except ValueError:
            pass  # Go logs and omits; mirror
    h.match_id = props.get("id", "")
    h.teams[0].score = int(props["teamscore0"])
    h.teams[1].score = int(props["teamscore1"])
    # Y9S4+ always (we don't support older):
    h.teams[0].starting_score = int(props["startingteamscore0"])
    h.teams[1].starting_score = int(props["startingteamscore1"])
    return h


def player_index_by_username(h: Header, username: str) -> int:
    for i, p in enumerate(h.players):
        if p.username == username:
            return i
    return -1


def player_index_by_dissect_id(h: Header, dissect_id: bytes) -> int:
    for i, p in enumerate(h.players):
        if p.dissect_id and p.dissect_id == dissect_id:
            return i
    return -1
```

(Remove the stray non-ASCII character if any slipped into the docstring; keep source ASCII-clean.)

- [ ] **Step 4: Run tests**

Run: `venv\Scripts\python -m pytest tests/test_header.py -v`
Expected: 7 passed (6 + real-file, or skipped).

- [ ] **Step 5: Commit**

```powershell
git add recparser/header.py tests/test_header.py
git commit -m "feat: header property decode with Go-faithful player-block quirks"
```

---

### Task 6: Signature scanner + census

**Files:**
- Create: `recparser/scan.py`, `tests/test_scan.py`

**Interfaces:**
- Produces: `Hit` dataclass (`offset: int` — index of the first byte AFTER the signature; `pattern_index: int`); `scan(data: bytes, patterns: list[bytes]) -> list[Hit]` sorted by offset; `census(hits, names, stream_len, zstd_sections) -> dict` returning `{"streamBytes": int, "zstdSections": int, "signatureHits": {name: count}}`.

- [ ] **Step 1: Write the failing tests**

`tests/test_scan.py`:
```python
from recparser.scan import Hit, census, scan

# The six real signatures we register. None may be self-overlapping
# (a proper prefix equal to a suffix), because our find()-based scanner and
# r6-dissect's state-machine scanner only provably agree on such patterns.
REAL_PATTERNS = [
    bytes.fromhex("2207949bdc"), bytes.fromhex("22a9260be4"),
    bytes.fromhex("af9899ca"), bytes.fromhex("1f07efc9"),
    bytes.fromhex("5934e58b04"), bytes.fromhex("22a9c858d9"),
]


def _self_overlapping(p: bytes) -> bool:
    return any(p[:k] == p[-k:] for k in range(1, len(p)))


def test_real_patterns_are_not_self_overlapping():
    for p in REAL_PATTERNS:
        assert not _self_overlapping(p), p.hex()


def test_scan_finds_hits_positioned_after_pattern():
    data = b"..ABC...ABC.XY."
    hits = scan(data, [b"ABC", b"XY"])
    assert [(h.offset, h.pattern_index) for h in hits] == [(5, 0), (11, 0), (14, 1)]


def test_scan_result_sorted_across_patterns():
    data = b"XY..ABC"
    hits = scan(data, [b"ABC", b"XY"])
    assert [h.pattern_index for h in hits] == [1, 0]


def test_census_counts():
    data = b"ABC..ABC..XY"
    hits = scan(data, [b"ABC", b"XY"])
    c = census(hits, ["alpha", "xray"], len(data), zstd_sections=3)
    assert c == {
        "streamBytes": 12,
        "zstdSections": 3,
        "signatureHits": {"alpha": 2, "xray": 1},
    }
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_scan.py -v`
Expected: FAIL — `ModuleNotFoundError: recparser.scan`.

- [ ] **Step 3: Implement**

`recparser/scan.py`:
```python
"""Multi-signature scan over the decompressed event stream.

r6-dissect scans with per-pattern state machines split across goroutine
blocks (reader.go:164-233). We use bytes.find per pattern (C speed) and merge.
The two approaches are equivalent for non-self-overlapping patterns — which
all registered signatures are (asserted in tests) — and find() additionally
cannot miss matches at block boundaries, a real bug class in the Go scanner.
Hit.offset is the index AFTER the last signature byte, mirroring Go's
`r.offset = entry.offset + 1` before invoking each listener.
"""
from dataclasses import dataclass


@dataclass
class Hit:
    offset: int
    pattern_index: int


def scan(data: bytes, patterns: list[bytes]) -> list[Hit]:
    hits: list[Hit] = []
    for j, p in enumerate(patterns):
        start = 0
        while (i := data.find(p, start)) != -1:
            hits.append(Hit(i + len(p), j))
            start = i + 1
    hits.sort(key=lambda h: h.offset)
    return hits


def census(hits: list[Hit], names: list[str], stream_len: int, zstd_sections: int) -> dict:
    counts = {n: 0 for n in names}
    for h in hits:
        counts[names[h.pattern_index]] += 1
    return {
        "streamBytes": stream_len,
        "zstdSections": zstd_sections,
        "signatureHits": counts,
    }
```

- [ ] **Step 4: Run tests**

Run: `venv\Scripts\python -m pytest tests/test_scan.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```powershell
git add recparser/scan.py tests/test_scan.py
git commit -m "feat: signature scanner + census (find-based, Go-equivalent)"
```

---

### Task 7: Event decoders I — round state, time, defuser timer, spawn/site

**Files:**
- Create: `recparser/events.py`, `tests/test_events_basic.py`

**Interfaces:**
- Consumes: `ByteReader`, `Header`/`HeaderPlayer`/`player_index_by_dissect_id`, `ids.role_of`, `ids.RECRUIT`.
- Produces (this task):
  ```python
  @dataclass
  class MatchUpdate:
      type: str            # "Kill" | "Death" | "DefuserPlantStart" | ... | "OperatorSwap"
      username: str = ""
      target: str = ""
      headshot: bool | None = None
      time: str = ""
      time_in_seconds: float = 0.0
      operator: int = 0

  @dataclass
  class RoundState:
      header: Header
      time: float = 0.0
      time_raw: str = ""
      planted: bool = False
      last_defuser_player_index: int = -1
      players_read: int = 0
      match_feedback: list[MatchUpdate] = field(default_factory=list)
  ```
  Listener signature (all tasks): `fn(r: ByteReader, st: RoundState) -> None`. This task ships `read_time`, `read_defuser_timer`, `read_spawn`.

- [ ] **Step 1: Write the failing tests**

`tests/test_events_basic.py`:
```python
from recparser.events import MatchUpdate, RoundState, read_defuser_timer, read_spawn, read_time
from recparser.header import Header, HeaderPlayer, Team
from recparser.stream import ByteReader


def _state(**kw):
    h = Header(teams=[Team(role="Attack"), Team(role="Defense")])
    return RoundState(header=h, **kw)


def u32(v):  # size byte + LE uint32
    return b"\xff" + v.to_bytes(4, "little")


def s(txt):  # length-prefixed string
    b = txt.encode()
    return bytes([len(b)]) + b


def test_read_time_formats_countdown():
    st = _state()
    read_time(ByteReader(u32(97) + b"pad"), st)
    assert st.time == 97.0
    assert st.time_raw == "1:37"


def test_defuser_plant_start_and_complete():
    st = _state()
    st.header.players = [HeaderPlayer(username="alice", team_index=0, dissect_id=b"\x01\x02\x03\x04")]
    # start: timer "44.00", skip 34, 4-byte dissect id
    read_defuser_timer(ByteReader(s("44.00") + b"\x00" * 34 + b"\x01\x02\x03\x04" + b"pad"), st)
    assert [x.type for x in st.match_feedback] == ["DefuserPlantStart"]
    # complete: timer "0.00"
    read_defuser_timer(ByteReader(s("0.00") + b"\x00" * 34 + b"\x01\x02\x03\x04" + b"pad"), st)
    assert [x.type for x in st.match_feedback] == [
        "DefuserPlantStart", "DefuserPlantStart", "DefuserPlantComplete",
    ]
    assert st.planted is True
    assert st.match_feedback[-1].username == "alice"


def test_read_spawn_sets_site_and_defender_spawns():
    st = _state()
    st.header.players = [
        HeaderPlayer(username="atk", team_index=0),
        HeaderPlayer(username="def", team_index=1),
    ]
    loc = "2F Armory<br/>1F Kitchen"
    read_spawn(ByteReader(s(loc) + b"\x00" * 150 + b"\xfc\xc6\xa8\x60\x01" + b"pad"), st)
    assert st.header.site == "2F Armory, 1F Kitchen"
    assert st.header.players[1].spawn == "2F Armory, 1F Kitchen"
    assert st.header.players[0].spawn == ""


def test_read_spawn_ignores_non_site_strings():
    st = _state()
    read_spawn(ByteReader(s("Attacker Spawn East") + b"\x00" * 150 + b"\x00" * 5 + b"pad"), st)
    assert st.header.site == ""
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_events_basic.py -v`
Expected: FAIL — `ModuleNotFoundError: recparser.events`.

- [ ] **Step 3: Implement (start of events.py; later tasks append)**

`recparser/events.py`:
```python
"""Event-stream listeners. Faithful ports of the r6-dissect decoders at the
pinned commit; only the >= Y9S4 code paths exist here (see version floor)."""
from dataclasses import dataclass, field

from .header import Header, player_index_by_dissect_id
from .ids import RECRUIT, role_of
from .stream import ByteReader

CURRENT_SITE_PATTERN = bytes.fromhex("fcc6a86001")


@dataclass
class MatchUpdate:
    type: str
    username: str = ""
    target: str = ""
    headshot: bool | None = None
    time: str = ""
    time_in_seconds: float = 0.0
    operator: int = 0


@dataclass
class RoundState:
    header: Header
    time: float = 0.0
    time_raw: str = ""
    planted: bool = False
    last_defuser_player_index: int = -1
    players_read: int = 0
    match_feedback: list[MatchUpdate] = field(default_factory=list)


def read_time(r: ByteReader, st: RoundState) -> None:
    # time.go:11 (Y8S1+): countdown clock as uint32 seconds.
    t = r.uint32()
    st.time = float(t)
    st.time_raw = f"{t // 60}:{t % 60:02d}"


def read_defuser_timer(r: ByteReader, st: RoundState) -> None:
    # defuse.go:9
    timer = r.string()
    r.skip(34)
    dissect_id = r.bytes(4)
    i = player_index_by_dissect_id(st.header, dissect_id)
    action = "DefuserDisableStart" if st.planted else "DefuserPlantStart"
    if i > -1:
        st.match_feedback.append(MatchUpdate(
            type=action, username=st.header.players[i].username,
            time=st.time_raw, time_in_seconds=st.time,
        ))
        st.last_defuser_player_index = i
    if not timer.startswith("0.00"):
        return
    if st.planted:
        action = "DefuserDisableComplete"
    else:
        action = "DefuserPlantComplete"
        st.planted = True
    st.match_feedback.append(MatchUpdate(
        type=action,
        username=st.header.players[st.last_defuser_player_index].username,
        time=st.time_raw, time_in_seconds=st.time,
    ))


def read_spawn(r: ByteReader, st: RoundState) -> None:
    # site.go:12
    location = r.string()
    r.skip(150)
    pattern = r.bytes(5)
    if "<br/>" not in location:
        return
    if st.header.site == "" or pattern == CURRENT_SITE_PATTERN:
        formatted = location.replace("<br/>", ", ", 1)
        for p in st.header.players:
            defense_team = st.header.teams[p.team_index].role == "Defense"
            defense_role = (
                p.operator not in (0, RECRUIT) and role_of(p.operator) == "Defense"
            )
            if defense_team or defense_role:
                p.spawn = formatted
        st.header.site = formatted
```

- [ ] **Step 4: Run tests**

Run: `venv\Scripts\python -m pytest tests/test_events_basic.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```powershell
git add recparser/events.py tests/test_events_basic.py
git commit -m "feat: round state + time/defuser/spawn event decoders"
```

---

### Task 8: Event decoders II — the kill feed

**Files:**
- Modify: `recparser/events.py` (append)
- Create: `tests/test_events_killfeed.py`

**Interfaces:**
- Produces: `read_match_feedback(r, st)` — the Y9S1Update3+ path of feedback.go:60. Emits `MatchUpdate(type="Kill", username, target, headshot: bool, time, time_in_seconds)` or `MatchUpdate(type="Death", username=<victim>)`, with Go's exact dedup rule (same killer+target Kill already recorded → drop).

- [ ] **Step 1: Write the failing tests**

`tests/test_events_killfeed.py`:
```python
from recparser.events import RoundState, read_match_feedback
from recparser.header import Header
from recparser.stream import ByteReader

KILL_INDICATOR = bytes.fromhex("22d9133cba")


def s(txt):
    b = txt.encode()
    return bytes([len(b)]) + b


def kill_bytes(killer, victim, headshot):
    return (b"\x00" * 38            # Y9S1Update3+ leading skip
            + b"\x00"               # size == 0 -> kill branch
            + KILL_INDICATOR
            + s(killer)
            + b"\x00" * 15          # unknown block
            + s(victim)
            + b"\x00" * 56          # unknown block
            + (b"\x01" if headshot else b"\x00")
            + b"pad")


def _state():
    return RoundState(header=Header(), time=143.0, time_raw="2:23")


def test_kill_with_headshot():
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", True)), st)
    (u,) = st.match_feedback
    assert (u.type, u.username, u.target, u.headshot) == ("Kill", "alice", "bob", True)
    assert (u.time, u.time_in_seconds) == ("2:23", 143.0)


def test_kill_without_headshot():
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False)), st)
    assert st.match_feedback[0].headshot is False


def test_duplicate_kills_dropped():
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", False)), st)
    read_match_feedback(ByteReader(kill_bytes("alice", "bob", True)), st)
    assert len(st.match_feedback) == 1


def test_empty_killer_with_target_is_death():
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("", "bob", False)), st)
    (u,) = st.match_feedback
    assert (u.type, u.username, u.target) == ("Death", "bob", "")


def test_empty_killer_and_target_ignored():
    st = _state()
    read_match_feedback(ByteReader(kill_bytes("", "", False)), st)
    assert st.match_feedback == []


def test_wrong_kill_indicator_ignored():
    st = _state()
    data = b"\x00" * 38 + b"\x00" + b"\xde\xad\xbe\xef\x00" + s("x") + b"pad" * 40
    read_match_feedback(ByteReader(data), st)
    assert st.match_feedback == []


def test_nonzero_size_ignored_on_modern_versions():
    st = _state()
    data = b"\x00" * 38 + b"\x0a" + b"whatever--" + b"pad"
    read_match_feedback(ByteReader(data), st)
    assert st.match_feedback == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_events_killfeed.py -v`
Expected: FAIL — `ImportError: cannot import name 'read_match_feedback'`.

- [ ] **Step 3: Implement (append to events.py)**

```python
KILL_INDICATOR = bytes.fromhex("22d9133cba")


def read_match_feedback(r: ByteReader, st: RoundState) -> None:
    # feedback.go:60, Y9S1Update3+ path only (older paths not ported).
    r.skip(38)
    size = r.uint8()
    if size != 0:
        # Y9S1+ dropped textual feedback (objective locate, BattlEye, leave);
        # Go returns nil here for modern versions — mirror.
        return
    if r.bytes(5) != KILL_INDICATOR:
        return
    username = r.string()
    r.skip(15)  # unknown (kill type?)
    target = r.string()
    if not username and target:
        st.match_feedback.append(MatchUpdate(
            type="Death", username=target, time=st.time_raw, time_in_seconds=st.time,
        ))
        return
    if not username:
        return
    u = MatchUpdate(
        type="Kill", username=username, target=target,
        time=st.time_raw, time_in_seconds=st.time,
    )
    r.skip(56)  # unknown
    u.headshot = r.uint8() == 1
    for v in st.match_feedback:
        if v.type == "Kill" and v.username == u.username and v.target == u.target:
            return  # Go dedup rule
    st.match_feedback.append(u)
```

- [ ] **Step 4: Run tests**

Run: `venv\Scripts\python -m pytest tests/test_events_killfeed.py -v`
Expected: 7 passed.

- [ ] **Step 5: Commit**

```powershell
git add recparser/events.py tests/test_events_killfeed.py
git commit -m "feat: kill-feed decoder (Y9S1U3+ path, Go dedup semantics)"
```

---

### Task 9: Event decoders III — players, operator swaps, team roles

**Files:**
- Modify: `recparser/events.py` (append)
- Create: `tests/test_events_player.py`

**Interfaces:**
- Produces: `read_player(r, st)`, `read_atk_op_swap(r, st)`, `derive_team_roles(header)` — ports of player.go:10/173 (>= Y9S4 branch set: the `40 F2 15 04` swap check, Y9S3+ uiID, profileID read) and header.go:539. `derive_team_roles` removes operator-0 players and infers Attack/Defense from the first player whose `role_of()` is known — unknown roles are SKIPPED, not panicked (our fork-fix behavior).

- [ ] **Step 1: Write the failing tests**

`tests/test_events_player.py`:
```python
from recparser.events import RoundState, derive_team_roles, read_atk_op_swap, read_player
from recparser.header import Header, HeaderPlayer, Team
from recparser.stream import ByteReader

JAGER = 92270642604   # Defense
ASH = 92270642656     # Attack


def s(txt):
    b = txt.encode()
    return bytes([len(b)]) + b


def u64(v):
    return b"\xff" + v.to_bytes(8, "little")


def player_bytes(username, op, dissect_id=b"\xaa\xbb\xcc\xdd", spawn="Spawn A",
                 ui_id=777, profile="prof-1"):
    return (s(username)
            + b"\x40\xf2\x15\x04" + b"\x00" * 8 + b"\x00"   # swap indicator + skip8 + not-0x9D
            + u64(op)
            + b"\x22"                                        # valid-player byte
            + b"\x33\xd8\x3d\x4f\x23" + dissect_id           # id indicator + 4-byte id
            + b"\xaf\x98\x99\xca" + s(spawn)                 # spawn indicator + spawn
            + b"\x38\xdf\xee\x88" + b"\x00" * 13 + u64(ui_id)  # Y9S3+ uiID
            + b"\x8a\x50\x9b\xd0" + s(profile)               # profile id indicator
            + b"\x00" * 5 + u64(4242)                        # unknown id
            + b"pad")


def _state():
    h = Header(recording_profile_id="rec-prof", teams=[Team(), Team()])
    return RoundState(header=h)


def test_read_player_appends_new_player():
    st = _state()
    read_player(ByteReader(player_bytes("alice", ASH)), st)
    (p,) = st.header.players
    assert (p.username, p.operator, p.dissect_id, p.ui_id, p.profile_id, p.id) == (
        "alice", ASH, b"\xaa\xbb\xcc\xdd", 777, "prof-1", 4242)
    assert p.team_index == 0
    assert st.players_read == 1


def test_read_player_team_index_after_five():
    st = _state()
    for i in range(6):
        read_player(ByteReader(player_bytes(f"p{i}", ASH, dissect_id=bytes([i] * 4))), st)
    assert st.header.players[5].team_index == 1


def test_read_player_merges_into_header_player_by_username():
    st = _state()
    st.header.players.append(HeaderPlayer(username="alice", team_index=1, role_name="ASH"))
    read_player(ByteReader(player_bytes("alice", ASH)), st)
    (p,) = st.header.players
    assert p.operator == ASH and p.role_name == "ASH" and p.team_index == 1


def test_defender_spawn_overwritten_with_site():
    st = _state()
    st.header.site = "2F Armory, 1F Kitchen"
    read_player(ByteReader(player_bytes("jag", JAGER)), st)
    assert st.header.players[0].spawn == "2F Armory, 1F Kitchen"


def test_tenth_player_triggers_role_derivation():
    st = _state()
    for i in range(9):
        read_player(ByteReader(player_bytes(f"a{i}", ASH, dissect_id=bytes([i] * 4))), st)
    assert st.header.teams[0].role == ""
    read_player(ByteReader(player_bytes("j", JAGER, dissect_id=b"\x09\x09\x09\x09")), st)
    assert st.header.teams[0].role == "Attack"
    assert st.header.teams[1].role == "Defense"


def test_derive_team_roles_skips_unknown_operators():
    h = Header(teams=[Team(), Team()])
    h.players = [
        HeaderPlayer(username="mystery", team_index=0, operator=999999,
                     dissect_id=b"\x01\x01\x01\x01"),
        HeaderPlayer(username="jag", team_index=1, operator=JAGER,
                     dissect_id=b"\x02\x02\x02\x02"),
    ]
    derive_team_roles(h)  # must not raise (r6-dissect panics here)
    assert h.teams[1].role == "Defense"
    assert h.teams[0].role == "Attack"


def test_derive_team_roles_drops_operator_zero_players():
    h = Header(teams=[Team(), Team()])
    h.players = [
        HeaderPlayer(username="ghost", operator=0),
        HeaderPlayer(username="jag", operator=JAGER, dissect_id=b"\x01\x01\x01\x01"),
    ]
    derive_team_roles(h)
    assert [p.username for p in h.players] == ["jag"]


def test_atk_op_swap_by_ui_id():
    st = _state()
    st.header.players.append(HeaderPlayer(username="alice", operator=ASH, ui_id=777))
    data = u64(JAGER) + b"\x00" * 402 + u64(777) + b"pad"
    read_atk_op_swap(ByteReader(data), st)
    assert st.header.players[0].operator == JAGER
    (u,) = st.match_feedback
    assert (u.type, u.username, u.operator) == ("OperatorSwap", "alice", JAGER)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_events_player.py -v`
Expected: FAIL — `ImportError: cannot import name 'read_player'`.

- [ ] **Step 3: Implement (append to events.py)**

```python
ID_INDICATOR = bytes.fromhex("33d83d4f23")
SPAWN_INDICATOR = bytes.fromhex("af9899ca")
PROFILE_ID_INDICATOR = bytes.fromhex("8a509bd0")
UI_ID_INDICATOR = bytes.fromhex("38dfee88")
PLAYER_SWAP_INDICATOR = bytes.fromhex("40f21504")


def derive_team_roles(header: Header) -> None:
    # header.go:539. Deviation (commented): unknown operator roles are skipped
    # instead of panicking — this is the fork-fix that makes new-season
    # operators non-fatal; role inference just moves to the next player.
    header.players = [p for p in header.players if p.operator != 0]
    for p in header.players:
        if p.operator == RECRUIT:
            continue
        role = role_of(p.operator)
        if role is None:
            continue
        opposite = p.team_index ^ 1
        if role == "Attack":
            header.teams[p.team_index].role = "Attack"
            header.teams[opposite].role = "Defense"
        else:
            header.teams[p.team_index].role = "Defense"
            header.teams[opposite].role = "Attack"
        break


def read_player(r: ByteReader, st: RoundState) -> None:
    # player.go:10 (>= Y9S4 branch set only).
    st.players_read += 1
    try:
        _read_player_inner(r, st)
    finally:
        # Go registers a defer after the increment; it runs on every exit.
        if st.players_read == 10:
            derive_team_roles(st.header)


def _read_player_inner(r: ByteReader, st: RoundState) -> None:
    username = r.string()
    r.seek(PLAYER_SWAP_INDICATOR)
    r.skip(8)
    if r.bytes(1)[0] == 0x9D:  # duplicate packet marker
        return
    op = r.uint64()
    if op == 0:  # empty player slot
        return
    if r.bytes(1)[0] != 0x22:
        return  # "strange invalid player"
    r.seek(ID_INDICATOR)
    dissect_id = r.bytes(4)
    r.seek(SPAWN_INDICATOR)
    spawn = r.string()
    if spawn == "":
        r.skip(10)
        if r.bytes(1) != b"\x1b":
            return
    team_index = 1 if st.players_read > 5 else 0
    r.seek(UI_ID_INDICATOR)
    r.skip(13)
    ui_id = r.uint64()
    profile_id = ""
    unknown_id = 0
    if st.header.recording_profile_id:
        r.seek(PROFILE_ID_INDICATOR)
        profile_id = r.string()
        r.skip(5)
        unknown_id = r.uint64()
    p = HeaderPlayer(
        id=unknown_id, profile_id=profile_id, username=username,
        team_index=team_index, operator=op, spawn=spawn,
        dissect_id=dissect_id, ui_id=ui_id,
    )
    if p.operator != RECRUIT and role_of(p.operator) == "Defense":
        p.spawn = st.header.site  # defender spawn is the site
    for existing in st.header.players:
        if existing.username == p.username or (
            existing.dissect_id and existing.dissect_id == p.dissect_id
        ):
            existing.profile_id = p.profile_id
            existing.username = p.username
            existing.operator = p.operator
            existing.spawn = p.spawn
            existing.dissect_id = p.dissect_id
            existing.ui_id = p.ui_id
            return
    if username:
        st.header.players.append(p)


def read_atk_op_swap(r: ByteReader, st: RoundState) -> None:
    # player.go:173, Y9S3+ path.
    op = r.uint64()
    r.skip(402)
    ui_id = r.uint64()
    for p in st.header.players:
        if p.ui_id == ui_id:
            p.operator = op
            st.match_feedback.append(MatchUpdate(
                type="OperatorSwap", username=p.username,
                time=st.time_raw, time_in_seconds=st.time, operator=op,
            ))
            break
```

(This task also changes events.py's top import line to `from .header import Header, HeaderPlayer, player_index_by_dissect_id` — no cycle exists, header.py never imports events.)

- [ ] **Step 4: Run tests**

Run: `venv\Scripts\python -m pytest tests/test_events_player.py -v`
Expected: 8 passed.

- [ ] **Step 5: Commit**

```powershell
git add recparser/events.py tests/test_events_player.py
git commit -m "feat: player/op-swap decoders + panic-free team role derivation"
```

---

### Task 10: Round outcome + parse_round orchestration + serialization

**Files:**
- Create: `recparser/round.py`, `recparser/serialize.py`, `tests/test_round.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `serialize.round_to_dict(st: RoundState, census_d: dict, errors: list[dict]) -> dict` — r6-dissect-parity JSON dict (field names per Global Constraints; enum values as `{"name","id"}`; omit-empty mirrors the Go struct tags; extra keys `_census` and `_errors`).
  - `round.derive_round_outcome(st: RoundState) -> None` (Y9S4+ `roundEnd` port).
  - `round.parse_round(path: str | Path, strict: bool = True) -> dict`. Lenient mode: a `StreamError` in one listener is recorded in `_errors` and parsing continues; `EndOfStream` stops listener processing but is benign (mirrors Go `Ok()`); container/header errors always raise.
  - `round.PATTERNS: list[tuple[str, bytes, callable]]` — the registered (name, signature, listener) table in this exact order: player, atk_op_swap, spawn, time, match_feedback, defuser_timer.

- [ ] **Step 1: Write the failing tests**

`tests/test_round.py`:
```python
import os
from pathlib import Path

import pytest

from recparser.events import MatchUpdate, RoundState
from recparser.header import Header, HeaderPlayer, Team
from recparser.round import derive_round_outcome, parse_round
from recparser.serialize import round_to_dict

SAMPLE = Path(os.environ.get(
    "REC_SAMPLE",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"
    r"\Match-2026-07-11_19-40-20-14148\Match-2026-07-11_19-40-20-14148-R01.rec",
))


def _state(score0=1, start0=0, score1=1, start1=1):
    h = Header(teams=[Team(score=score0, starting_score=start0),
                      Team(score=score1, starting_score=start1)])
    return RoundState(header=h)


def test_outcome_from_starting_scores():
    st = _state(score0=2, start0=1, score1=1, start1=1)
    derive_round_outcome(st)
    assert st.header.teams[0].won is True
    assert st.header.teams[1].won is False
    assert st.header.teams[0].win_condition == ""  # Y9S4+: no condition unless defuser


def test_outcome_defuser_disabled_overrides():
    st = _state()
    st.header.players = [HeaderPlayer(username="d", team_index=1)]
    st.match_feedback.append(MatchUpdate(type="DefuserDisableComplete", username="d"))
    derive_round_outcome(st)
    assert st.header.teams[1].won is True
    assert st.header.teams[1].win_condition == "DisabledDefuser"


def test_outcome_planted_and_exploded():
    st = _state()
    st.header.players = [HeaderPlayer(username="a", team_index=0)]
    st.match_feedback.append(MatchUpdate(type="DefuserPlantComplete", username="a"))
    derive_round_outcome(st)
    assert st.header.teams[0].won is True
    assert st.header.teams[0].win_condition == "DefusedBomb"


def test_round_to_dict_shape():
    st = _state()
    st.header.game_version = "Y11S2_Alpha04"
    st.header.code_version = 9769907
    st.header.match_type = 1
    st.header.map_id = 407987100456
    st.header.game_mode = 400168582901
    st.header.match_id = "m-1"
    st.header.players = [HeaderPlayer(username="alice", team_index=0,
                                      operator=92270642656, alliance=3)]
    st.match_feedback = [MatchUpdate(type="Kill", username="alice", target="bob",
                                     headshot=True, time="2:23", time_in_seconds=143.0)]
    d = round_to_dict(st, {"streamBytes": 1}, [])
    assert d["map"] == {"name": "BorderY10", "id": 407987100456}
    assert d["gamemode"] == {"name": "QuickMatchBomb", "id": 400168582901}
    assert d["matchType"] == {"name": "QuickMatch", "id": 1}
    assert d["matchID"] == "m-1"
    p = d["players"][0]
    assert p["username"] == "alice"
    assert p["operator"] == {"name": "Ash", "id": 92270642656}
    assert "spawn" not in p            # omitempty mirror
    f = d["matchFeedback"][0]
    assert f["type"] == {"name": "Kill", "id": 0}
    assert f["headshot"] is True and f["timeInSeconds"] == 143.0
    assert "_census" in d and "_errors" in d


@pytest.mark.skipif(not SAMPLE.exists(), reason="real sample replay not present")
def test_parse_round_real_file():
    d = parse_round(SAMPLE)
    assert d["matchID"] == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
    assert d["map"]["name"] == "BorderY10"
    assert len(d["players"]) == 10
    kills = [f for f in d["matchFeedback"] if f["type"]["name"] == "Kill"]
    assert kills, "expected at least one kill in round 1"
    assert all(isinstance(k["headshot"], bool) for k in kills)
    assert d["_census"]["signatureHits"]["player"] >= 10
    assert d["_errors"] == []
    assert d["teams"][0]["won"] != d["teams"][1]["won"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v`
Expected: FAIL — `ModuleNotFoundError: recparser.round`.

- [ ] **Step 3: Implement**

`recparser/serialize.py`:
```python
"""RoundState -> r6-dissect-parity JSON dict. Field names and omit-empty
behavior mirror the Go struct tags exactly (the differential eval depends on
byte-identical key names)."""
from .events import MatchUpdate, RoundState
from .header import HeaderPlayer
from .ids import gamemode_name, map_name, matchtype_name, operator_name

MATCH_UPDATE_TYPE_IDS = {
    "Kill": 0, "Death": 1, "DefuserPlantStart": 2, "DefuserPlantComplete": 3,
    "DefuserDisableStart": 4, "DefuserDisableComplete": 5, "LocateObjective": 6,
    "OperatorSwap": 7, "Battleye": 8, "PlayerLeave": 9, "Other": 10,
}


def _player_to_dict(p: HeaderPlayer) -> dict:
    d: dict = {}
    if p.id:
        d["id"] = p.id
    if p.profile_id:
        d["profileID"] = p.profile_id
    d["username"] = p.username
    d["teamIndex"] = p.team_index
    d["operator"] = {"name": operator_name(p.operator), "id": p.operator}
    if p.hero_name:
        d["heroName"] = p.hero_name
    d["alliance"] = p.alliance
    if p.role_image:
        d["roleImage"] = p.role_image
    if p.role_name:
        d["roleName"] = p.role_name
    if p.role_portrait:
        d["rolePortrait"] = p.role_portrait
    if p.spawn:
        d["spawn"] = p.spawn
    return d


def _update_to_dict(u: MatchUpdate) -> dict:
    d: dict = {"type": {"name": u.type, "id": MATCH_UPDATE_TYPE_IDS[u.type]}}
    if u.username:
        d["username"] = u.username
    if u.target:
        d["target"] = u.target
    if u.headshot is not None:
        d["headshot"] = u.headshot
    d["time"] = u.time
    d["timeInSeconds"] = u.time_in_seconds
    if u.operator:
        d["operator"] = {"name": operator_name(u.operator), "id": u.operator}
    return d


def round_to_dict(st: RoundState, census_d: dict, errors: list[dict]) -> dict:
    h = st.header
    teams = []
    for t in h.teams:
        td: dict = {"name": t.name, "startingScore": t.starting_score,
                    "score": t.score, "won": t.won}
        if t.win_condition:
            td["winCondition"] = t.win_condition
        if t.role:
            td["role"] = t.role
        teams.append(td)
    d: dict = {
        "gameVersion": h.game_version,
        "codeVersion": h.code_version,
        "timestamp": h.timestamp.strftime("%Y-%m-%dT%H:%M:%SZ") if h.timestamp else "",
        "matchType": {"name": matchtype_name(h.match_type), "id": h.match_type},
        "map": {"name": map_name(h.map_id), "id": h.map_id},
    }
    if h.site:
        d["site"] = h.site
    d["recordingPlayerID"] = h.recording_player_id
    if h.recording_profile_id:
        d["recordingProfileID"] = h.recording_profile_id
    d["additionalTags"] = h.additional_tags
    d["gamemode"] = {"name": gamemode_name(h.game_mode), "id": h.game_mode}
    d["roundsPerMatch"] = h.rounds_per_match
    d["roundsPerMatchOvertime"] = h.rounds_per_match_overtime
    d["roundNumber"] = h.round_number
    d["overtimeRoundNumber"] = h.overtime_round_number
    d["teams"] = teams
    d["players"] = [_player_to_dict(p) for p in h.players]
    d["gmSettings"] = h.gm_settings
    if h.playlist_category:
        d["playlistCategory"] = h.playlist_category
    d["matchID"] = h.match_id
    d["matchFeedback"] = [_update_to_dict(u) for u in st.match_feedback]
    d["_census"] = census_d
    d["_errors"] = errors
    return d
```

`recparser/round.py`:
```python
"""Single-round orchestration: container -> header -> scan -> listeners -> outcome."""
from pathlib import Path

from .container import decompress_stream, read_header_magic
from .errors import EndOfStream, StreamError
from .events import (
    RoundState, read_atk_op_swap, read_defuser_timer, read_match_feedback,
    read_player, read_spawn, read_time,
)
from .header import player_index_by_username, read_header
from .scan import census, scan
from .serialize import round_to_dict
from .stream import ByteReader

PATTERNS = [
    ("player", bytes.fromhex("2207949bdc"), read_player),
    ("atk_op_swap", bytes.fromhex("22a9260be4"), read_atk_op_swap),
    ("spawn", bytes.fromhex("af9899ca"), read_spawn),
    ("time", bytes.fromhex("1f07efc9"), read_time),
    ("match_feedback", bytes.fromhex("5934e58b04"), read_match_feedback),
    ("defuser_timer", bytes.fromhex("22a9c858d9"), read_defuser_timer),
]


def derive_round_outcome(st: RoundState) -> None:
    # time.go:46 roundEnd, Y9S4+ path only. Won comes from starting scores;
    # winCondition is only ever set by defuser events on these versions.
    t0, t1 = st.header.teams
    team0_won = t0.starting_score < t0.score
    t0.won = team0_won
    t1.won = not team0_won
    planter = -1
    for u in st.match_feedback:
        if u.type == "DefuserPlantComplete":
            planter = player_index_by_username(st.header, u.username)
        elif u.type == "DefuserDisableComplete":
            i = player_index_by_username(st.header, u.username)
            if i > -1:
                ti = st.header.players[i].team_index
                st.header.teams[ti].won = True
                st.header.teams[ti].win_condition = "DisabledDefuser"
            return
    if planter > -1:
        ti = st.header.players[planter].team_index
        st.header.teams[ti].won = True
        st.header.teams[ti].win_condition = "DefusedBomb"


def parse_round(path: str | Path, strict: bool = True) -> dict:
    data = Path(path).read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, sections = decompress_stream(data, r.offset)
    hits = scan(stream, [sig for _, sig, _ in PATTERNS])
    st = RoundState(header=header)
    errors: list[dict] = []
    for h in hits:
        name, _, listener = PATTERNS[h.pattern_index]
        try:
            listener(ByteReader(stream, h.offset), st)
        except EndOfStream:
            break  # benign near stream end; mirrors Go's Ok(io.EOF)
        except StreamError as e:
            if strict:
                raise
            errors.append({"listener": name, "offset": h.offset, "error": str(e)})
    derive_round_outcome(st)
    names = [n for n, _, _ in PATTERNS]
    return round_to_dict(st, census(hits, names, len(stream), sections), errors)
```

- [ ] **Step 4: Run tests**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v`
Expected: 5 passed (4 + real-file, or skipped). If `test_parse_round_real_file` fails, debug BEFORE moving on — diff against the reference by eye with `tools/r6-dissect-src` behavior in mind; this test is the phase-1 keystone.

- [ ] **Step 5: Run the whole suite and commit**

Run: `venv\Scripts\python -m pytest -v`
Expected: all green.

```powershell
git add recparser/round.py recparser/serialize.py tests/test_round.py
git commit -m "feat: round outcome + parse_round orchestration + parity JSON"
```

---

### Task 11: Match assembly + CLI

**Files:**
- Create: `recparser/match.py`, `recparser/cli.py`, `recparser/__main__.py`, `tests/test_match.py`

**Interfaces:**
- Produces: `match.parse_match(folder: str | Path, strict: bool = True) -> dict` returning `{"parserVersion": "0.1.0", "matchID": <from first round>, "rounds": [<round dicts>]}` — rounds are the folder's `*.rec` files sorted by filename (Go sorts the same way). In lenient mode a round that raises lands as `{"error": str, "file": name}` in `rounds` instead of aborting the match. CLI: `python -m recparser <file-or-folder> [-o OUT] [--lenient]`; single file → the round dict, folder → the match dict; output JSON (indent=2) to stdout or OUT.

- [ ] **Step 1: Write the failing tests**

`tests/test_match.py`:
```python
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from recparser.match import parse_match

FOLDER = Path(os.environ.get(
    "REC_SAMPLE_DIR",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match\Match-2026-07-11_19-40-20-14148",
))


def test_missing_folder_raises():
    with pytest.raises(FileNotFoundError):
        parse_match(r"C:\nope\definitely-not-here")


def test_empty_folder_raises(tmp_path):
    with pytest.raises(ValueError, match="no .rec files"):
        parse_match(tmp_path)


@pytest.mark.skipif(not FOLDER.exists(), reason="real sample match not present")
def test_parse_match_real_folder():
    d = parse_match(FOLDER)
    assert d["parserVersion"] == "0.1.0"
    assert d["matchID"] == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
    assert len(d["rounds"]) == 3
    assert [r["roundNumber"] for r in d["rounds"]] == sorted(
        r["roundNumber"] for r in d["rounds"])


@pytest.mark.skipif(not FOLDER.exists(), reason="real sample match not present")
def test_cli_round_trip(tmp_path):
    out = tmp_path / "match.json"
    res = subprocess.run(
        [sys.executable, "-m", "recparser", str(FOLDER), "-o", str(out)],
        capture_output=True, text=True,
    )
    assert res.returncode == 0, res.stderr
    d = json.loads(out.read_text(encoding="utf-8"))
    assert d["matchID"] == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_match.py -v`
Expected: FAIL — `ModuleNotFoundError: recparser.match`.

- [ ] **Step 3: Implement**

`recparser/match.py`:
```python
from pathlib import Path

from . import PARSER_VERSION
from .round import parse_round


def parse_match(folder: str | Path, strict: bool = True) -> dict:
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"not a match folder: {folder}")
    rec_files = sorted(folder.glob("*.rec"))
    if not rec_files:
        raise ValueError(f"no .rec files in {folder}")
    rounds: list[dict] = []
    for f in rec_files:
        try:
            rounds.append(parse_round(f, strict=strict))
        except Exception as e:
            if strict:
                raise
            rounds.append({"error": str(e), "file": f.name})
    match_id = next((r.get("matchID") for r in rounds if "matchID" in r), "")
    return {"parserVersion": PARSER_VERSION, "matchID": match_id, "rounds": rounds}
```

`recparser/cli.py`:
```python
import argparse
import json
import sys
from pathlib import Path

from .match import parse_match
from .round import parse_round


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="recparser",
                                 description="Parse R6 Siege .rec replays to JSON")
    ap.add_argument("path", help=".rec file or Match-* folder")
    ap.add_argument("-o", "--output", help="output JSON path (default: stdout)")
    ap.add_argument("--lenient", action="store_true",
                    help="record per-record errors instead of failing")
    args = ap.parse_args(argv)

    p = Path(args.path)
    strict = not args.lenient
    result = parse_match(p, strict=strict) if p.is_dir() else parse_round(p, strict=strict)
    text = json.dumps(result, indent=2)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text + "\n")
    return 0
```

`recparser/__main__.py`:
```python
import sys

from .cli import main

sys.exit(main())
```

- [ ] **Step 4: Run tests**

Run: `venv\Scripts\python -m pytest tests/test_match.py -v`
Expected: 4 passed (2 + 2 real-file, or skipped).

- [ ] **Step 5: Commit**

```powershell
git add recparser/match.py recparser/cli.py recparser/__main__.py tests/test_match.py
git commit -m "feat: match assembly + recparser CLI"
```

---

### Task 12: Ground truth — patched r6-dissect build + reference JSONs

**Files:**
- Create: `tools/build_dissect.ps1`, `tools/generate_references.ps1`, `eval/roots.example.json`, `eval/roots.local.json` (gitignored), `eval/reference/*.json` (committed)

**Interfaces:**
- Consumes: the gitignored clone at `tools/r6-dissect-src` (from Task 4).
- Produces: `tools/r6-dissect-patched.exe` (gitignored); one `eval/reference/<match-folder-name>.json` per parseable local match (r6-dissect match JSON: `{"rounds": [...], "stats": [...]}`). `eval/roots.local.json` format: `{"roots": ["<abs path>", ...]}`.

- [ ] **Step 1: Install Go and write the build script**

`tools/build_dissect.ps1`:
```powershell
# Builds the patched r6-dissect ground-truth generator.
# Patch (2 edits): unknown operator Role() returns "" instead of panicking;
# deriveTeamRoles skips empty roles. Upstream panics on every new-season
# operator (24/30 of our matches on stock v0.24.0).
$ErrorActionPreference = "Stop"
$src = Join-Path $PSScriptRoot "r6-dissect-src"
$pinned = "e6c2ca80f7f895e320ca0f8ded0f30136888ffac"

if (-not (Test-Path $src)) {
    git clone https://github.com/redraskal/r6-dissect $src
}
git -C $src checkout $pinned

# Patch 1: operator_roles.go — panic -> empty sentinel
$roles = Join-Path $src "dissect\operator_roles.go"
(Get-Content $roles -Raw) -replace
  'panic\(fmt\.Sprintf\("role unknown for operator ID %d", i\)\)',
  'return TeamRole("")' | Set-Content $roles -Encoding utf8
# drop the now-unused fmt import if the compiler complains (see step notes)

# Patch 2: header.go deriveTeamRoles — skip unknown roles
$header = Join-Path $src "dissect\header.go"
(Get-Content $header -Raw) -replace
  'role := p\.Operator\.Role\(\)',
  "role := p.Operator.Role()`n`t`tif role == `"`" {`n`t`t`tcontinue`n`t`t}" |
  Set-Content $header -Encoding utf8

Push-Location $src
go build -o (Join-Path $PSScriptRoot "r6-dissect-patched.exe") .
Pop-Location
Write-Host "built tools/r6-dissect-patched.exe from $pinned (patched)"
```

Install Go, then build:
```powershell
winget install GoLang.Go
# open a NEW shell so go.exe is on PATH, then:
powershell -ExecutionPolicy Bypass -File tools\build_dissect.ps1
```
Expected: `built tools/r6-dissect-patched.exe ...`. If `go build` fails with `fmt imported and not used` in operator_roles.go, delete the `"fmt"` import line from that file and re-run. Verify the patch took:
```powershell
tools\r6-dissect-patched.exe "C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match\Match-2026-07-11_19-40-20-14148" -f json -o eval\smoke.json
```
Expected: exit 0, `eval\smoke.json` contains `"rounds"`. Delete smoke.json after.

- [ ] **Step 2: Roots config**

`eval/roots.example.json`:
```json
{
  "roots": [
    "C:\\path\\to\\game\\MatchReplay",
    "C:\\path\\to\\extra\\saved\\matches"
  ]
}
```

`eval/roots.local.json` (gitignored — real local paths):
```json
{
  "roots": [
    "C:\\Program Files (x86)\\Steam\\steamapps\\common\\Tom Clancy's Rainbow Six Siege\\MatchReplay",
    "C:\\Users\\mnm04\\Desktop\\Siege Coach\\Saved Border Match"
  ]
}
```

- [ ] **Step 3: Reference generation script**

`tools/generate_references.ps1`:
```powershell
# Regenerates eval/reference/<match-folder>.json for every Match-* folder
# under the roots in eval/roots.local.json. Folders the patched exe still
# cannot parse are reported and skipped (expected: ~1 deep parse failure).
$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
$exe = Join-Path $PSScriptRoot "r6-dissect-patched.exe"
$refDir = Join-Path $repo "eval\reference"
New-Item -ItemType Directory -Force $refDir | Out-Null
$roots = (Get-Content (Join-Path $repo "eval\roots.local.json") -Raw | ConvertFrom-Json).roots
$ok = 0; $failed = @()
foreach ($root in $roots) {
    foreach ($m in Get-ChildItem $root -Directory -Filter "Match-*") {
        $out = Join-Path $refDir ($m.Name + ".json")
        & $exe $m.FullName -f json -o $out
        if ($LASTEXITCODE -eq 0) { $ok++ }
        else { $failed += $m.Name; if (Test-Path $out) { Remove-Item $out } }
    }
}
Write-Host "references written: $ok"
if ($failed.Count -gt 0) { Write-Host "FAILED ($($failed.Count)): $($failed -join ', ')" }
```

Run: `powershell -ExecutionPolicy Bypass -File tools\generate_references.ps1`
Expected: `references written: 30` give or take (31 folders exist; ~1 known deep-parse failure is acceptable — record the exact number).

- [ ] **Step 4: Commit**

```powershell
git add tools/build_dissect.ps1 tools/generate_references.ps1 eval/roots.example.json eval/reference
git commit -m "feat: patched r6-dissect ground-truth build + reference JSONs"
```

---

### Task 13: Differential eval harness + scored run + docs

**Files:**
- Create: `eval/compare.py`, `eval/run_eval.py`, `tests/test_compare.py`, `eval/results/` (first result file)
- Modify: `README.md`, `CHANGELOG.md`

**Interfaces:**
- Produces: `compare.compare_round(ours: dict, ref: dict) -> tuple[float, float, list[str]]` returning (points, possible, mismatch descriptions); `run_eval.py` CLI that parses every referenced match with `parse_match(..., strict=False)`, scores it, prints a table, and writes `eval/results/<UTC timestamp>.json`.
- Scoring, per round — each bullet is worth the stated points:
  - 1 pt each (exact equality): `matchID`, `map.name`, `gamemode.name`, `matchType.name`, `roundNumber`, `roundsPerMatch`, `timestamp` (7 pts)
  - per team (×2): `score`, `startingScore`, `won`, `role` at 1 pt each (8 pts)
  - players: 1 pt for username-set equality; per common username 1 pt `operator.name` + 1 pt `teamIndex`
  - kill feed: `points += |multiset ∩|`, `possible += max(|ref|, |ours|)` over tuples `(type.name, username, target, headshot)` restricted to Kill/Death entries; if both are empty, 1 pt / 1 pt.

- [ ] **Step 1: Write the failing tests**

`tests/test_compare.py`:
```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from compare import compare_round  # noqa: E402


def _round(kills=(("Kill", "a", "b", False),), username_ops=(("a", "Ash", 0), ("b", "Jager", 1))):
    return {
        "matchID": "m", "map": {"name": "BorderY10"}, "gamemode": {"name": "QuickMatchBomb"},
        "matchType": {"name": "QuickMatch"}, "roundNumber": 0, "roundsPerMatch": 4,
        "timestamp": "2026-07-11T19:41:15Z",
        "teams": [
            {"score": 1, "startingScore": 0, "won": True, "role": "Attack"},
            {"score": 0, "startingScore": 0, "won": False, "role": "Defense"},
        ],
        "players": [{"username": u, "operator": {"name": o}, "teamIndex": t}
                    for u, o, t in username_ops],
        "matchFeedback": [
            {"type": {"name": ty}, "username": u, "target": t, "headshot": h,
             "time": "1:00", "timeInSeconds": 60.0}
            for ty, u, t, h in kills
        ],
    }


def test_identical_rounds_score_full():
    points, possible, mism = compare_round(_round(), _round())
    assert points == possible
    assert mism == []


def test_kill_mismatch_costs_points():
    ours = _round(kills=(("Kill", "a", "b", False),))
    ref = _round(kills=(("Kill", "a", "b", False), ("Kill", "b", "a", True)))
    points, possible, mism = compare_round(ours, ref)
    assert points < possible
    assert any("feedback" in m for m in mism)


def test_operator_mismatch_reported():
    ours = _round(username_ops=(("a", "Ash", 0), ("b", "Thermite", 1)))
    points, possible, mism = compare_round(ours, _round())
    assert any("operator" in m for m in mism)
    assert points == possible - 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_compare.py -v`
Expected: FAIL — `ModuleNotFoundError: compare`.

- [ ] **Step 3: Implement**

`eval/compare.py`:
```python
"""Field-by-field diff of a recparser round against an r6-dissect reference round."""
from collections import Counter


def _scalar_checks(ours: dict, ref: dict) -> list[tuple[str, object, object]]:
    return [
        ("matchID", ours.get("matchID"), ref.get("matchID")),
        ("map.name", ours.get("map", {}).get("name"), ref.get("map", {}).get("name")),
        ("gamemode.name", ours.get("gamemode", {}).get("name"),
         ref.get("gamemode", {}).get("name")),
        ("matchType.name", ours.get("matchType", {}).get("name"),
         ref.get("matchType", {}).get("name")),
        ("roundNumber", ours.get("roundNumber"), ref.get("roundNumber")),
        ("roundsPerMatch", ours.get("roundsPerMatch"), ref.get("roundsPerMatch")),
        ("timestamp", ours.get("timestamp"), ref.get("timestamp")),
    ]


def _feed_multiset(round_d: dict) -> Counter:
    out = Counter()
    for f in round_d.get("matchFeedback", []):
        name = f.get("type", {}).get("name")
        if name in ("Kill", "Death"):
            out[(name, f.get("username", ""), f.get("target", ""),
                 f.get("headshot"))] += 1
    return out


def compare_round(ours: dict, ref: dict) -> tuple[float, float, list[str]]:
    points = 0.0
    possible = 0.0
    mismatches: list[str] = []

    for name, a, b in _scalar_checks(ours, ref):
        possible += 1
        if a == b:
            points += 1
        else:
            mismatches.append(f"{name}: ours={a!r} ref={b!r}")

    for i in range(2):
        ot = (ours.get("teams") or [{}, {}])[i]
        rt = (ref.get("teams") or [{}, {}])[i]
        for key in ("score", "startingScore", "won", "role"):
            possible += 1
            if ot.get(key) == rt.get(key):
                points += 1
            else:
                mismatches.append(f"teams[{i}].{key}: ours={ot.get(key)!r} ref={rt.get(key)!r}")

    op = {p["username"]: p for p in ours.get("players", [])}
    rp = {p["username"]: p for p in ref.get("players", [])}
    possible += 1
    if set(op) == set(rp):
        points += 1
    else:
        mismatches.append(f"players: ours-only={sorted(set(op) - set(rp))} "
                          f"ref-only={sorted(set(rp) - set(op))}")
    for name in sorted(set(op) & set(rp)):
        for field, getter in (("operator", lambda p: p.get("operator", {}).get("name")),
                              ("teamIndex", lambda p: p.get("teamIndex"))):
            possible += 1
            if getter(op[name]) == getter(rp[name]):
                points += 1
            else:
                mismatches.append(f"player {name} {field}: "
                                  f"ours={getter(op[name])!r} ref={getter(rp[name])!r}")

    ours_feed, ref_feed = _feed_multiset(ours), _feed_multiset(ref)
    if not ours_feed and not ref_feed:
        possible += 1
        points += 1
    else:
        inter = sum((ours_feed & ref_feed).values())
        top = max(sum(ours_feed.values()), sum(ref_feed.values()))
        possible += top
        points += inter
        if inter != top:
            missing = ref_feed - ours_feed
            extra = ours_feed - ref_feed
            mismatches.append(f"feedback: missing={sorted(missing)} extra={sorted(extra)}")

    return points, possible, mismatches
```

`eval/run_eval.py`:
```python
"""Differential eval: recparser vs patched r6-dissect reference JSONs.

Usage: venv\\Scripts\\python eval\\run_eval.py
Reads eval/roots.local.json for match roots; scores only folders that have a
reference JSON; writes eval/results/<utc>.json and prints a table.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from compare import compare_round  # noqa: E402
from recparser.match import parse_match  # noqa: E402


def main() -> int:
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    ref_dir = REPO / "eval" / "reference"
    folders = {
        f.name: f
        for root in roots
        for f in Path(root).glob("Match-*")
        if f.is_dir() and (ref_dir / (f.name + ".json")).exists()
    }
    if not folders:
        print("no matches with references found; run tools/generate_references.ps1")
        return 1

    total_points = total_possible = 0.0
    per_match = []
    for name, folder in sorted(folders.items()):
        ref = json.loads((ref_dir / (name + ".json")).read_text(encoding="utf-8"))
        try:
            ours = parse_match(folder, strict=False)
        except Exception as e:
            per_match.append({"match": name, "points": 0, "possible": 1,
                              "pct": 0.0, "mismatches": [f"parse failed: {e}"]})
            total_possible += 1
            continue
        points = possible = 0.0
        mismatches: list[str] = []
        ref_rounds = ref.get("rounds", [])
        for i, ref_round in enumerate(ref_rounds):
            our_round = ours["rounds"][i] if i < len(ours["rounds"]) else {}
            p, q, mm = compare_round(our_round, ref_round)
            points += p
            possible += q
            mismatches += [f"R{i + 1} {m}" for m in mm]
        total_points += points
        total_possible += possible
        per_match.append({"match": name, "points": points, "possible": possible,
                          "pct": round(100 * points / possible, 2) if possible else 0,
                          "mismatches": mismatches})

    pct = round(100 * total_points / total_possible, 2) if total_possible else 0.0
    for m in per_match:
        flag = "" if m["pct"] == 100 else f"  <-- {len(m['mismatches'])} mismatches"
        print(f"{m['match']}: {m['points']:.0f}/{m['possible']:.0f} ({m['pct']}%){flag}")
    print(f"\nTOTAL: {total_points:.0f}/{total_possible:.0f} = {pct}% "
          f"across {len(per_match)} matches")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    out = REPO / "eval" / "results" / f"{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(
        {"timestamp": stamp, "totalPct": pct, "totalPoints": total_points,
         "totalPossible": total_possible, "matches": per_match}, indent=2),
        encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run unit tests, then the eval**

Run: `venv\Scripts\python -m pytest tests/test_compare.py -v` → 3 passed.
Run: `venv\Scripts\python eval\run_eval.py`
Expected: a per-match table and a TOTAL percentage. **Do not chase 100% silently** — investigate the top mismatch classes; fix decoder bugs found (each fix = its own commit with a test); re-run. Record the final number honestly. Anything ≥ 95% aggregate with understood residuals is a strong phase-1 result; kill-feed disagreements on DBNO/disconnect edge cases are known-possible and should be documented, not hidden.

- [ ] **Step 5: Update docs with the score**

Append to `CHANGELOG.md` (replace bracketed values with real ones):
```markdown
## v0.1.0 — Phase 0–1: container + known format (2026-07-XX)

- Pure-Python .rec parser: container (dissect magic + chunked zstd), header
  properties, event signature scan, decoders for players / kill feed /
  op swaps / defuser / site / clock, Y9S4+ round outcomes, census of
  signature hits. Zero runtime deps (py3.14 stdlib zstd).
- Differential eval vs patched r6-dissect (e6c2ca8): **[SCORE]% aggregate
  field parity across [N] matches / [M] rounds** ([X] matches at 100%).
  Residual mismatches: [honest one-line summary].
- Known gaps vs r6-dissect: scoreboard-derived stats/assists not ported
  (excluded from eval; follow-up), pre-Y9S4 versions unsupported by design.
- Ground truth: tools/build_dissect.ps1 (2-line panic patch), references
  committed under eval/reference/.
```

Update `README.md`: add a Usage section (`python -m recparser <folder> -o out.json`), the eval score line, and the roadmap pointer.

- [ ] **Step 6: Final commit**

```powershell
venv\Scripts\python -m pytest -v   # everything green
git add -A
git commit -m "feat: differential eval harness + first scored run (phase 0-1 complete)"
```

---

## Self-review checklist (done at plan-writing time)

- **Spec coverage:** phase 0 (container walk + census) = Tasks 3+6+10's census output; phase 1 (known format + eval + quota-independence milestone) = Tasks 4–13. Strict/lenient error contract = Tasks 10–11. Ground-truth generator + committed references = Task 12. CHANGELOG-scored run = Task 13. Not in this plan (deliberately): phases 2–4, scoreboard stats (documented exclusion).
- **Type consistency:** listener signature `(ByteReader, RoundState) -> None` used in Tasks 7/8/9/10; `Hit.offset` end-exclusive convention consumed by Task 10's `ByteReader(stream, h.offset)`; `compare_round` tuple shape matches run_eval usage.
- **Verified facts:** header property format, fallthrough quirk, sample-file values (offsets 2974/370848, code 9769907) were validated by hand against the real Border file on 2026-07-13 before writing this plan.
