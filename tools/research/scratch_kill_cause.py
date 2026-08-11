"""Scratch: kill-cause research (phase A - passive corpus evidence).

Replicates events.py read_match_feedback's byte walk over every kill/death
record in the corpus, but CAPTURES the two undecoded regions instead of
skipping them:
  R1 = 15 bytes between username and target (events.py:111, upstream's
       own "unknown (kill type?)" comment)
  R2 = 56 bytes between target and the headshot byte (events.py:124)

Analyses:
  1. Per-byte variance across all kill records (constant bytes = structure,
     varying bytes = candidate signal).
  2. All-alignment uint64 scan of R1+R2 against the known weapon/gadget
     GameID tables (weapon_names.py / gadget_names.py).
  3. Value clustering: distinct-value counts per varying byte span.

Usage: scratch_kill_cause.py [--dump] [root ...]
  Roots default to eval/roots.local.json. --dump prints per-record hex.
Not committed as product code - throwaway research instrument.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.errors import EndOfStream, StreamError
from recparser.gadget_names import GAMEID_TO_GADGET_NAME
from recparser.header import read_header
from recparser.stream import ByteReader
from recparser.weapon_names import GAMEID_TO_WEAPON_NAME

FEEDBACK_SIG = bytes.fromhex("5934e58b04")
KILL_INDICATOR = bytes.fromhex("22d9133cba")

R1_LEN = 15
R2_LEN = 56


def load_stream(rec_path: Path) -> bytes:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def walk_feedback_records(stream: bytes):
    """Yield dicts for each kill/death record, mirroring read_match_feedback's
    exact walk (skip 38, size==0, kill indicator, username, R1, target,
    [R2, headshot])."""
    start = 0
    while (i := stream.find(FEEDBACK_SIG, start)) != -1:
        start = i + 1
        r = ByteReader(stream, i + len(FEEDBACK_SIG))
        try:
            r.skip(38)
            if r.uint8() != 0:
                continue
            if r.bytes(5) != KILL_INDICATOR:
                continue
            username = r.string()
            r1 = r.bytes(R1_LEN)
            target = r.string()
            rec = {"offset": i, "username": username, "target": target, "r1": r1}
            if not username:
                rec["kind"] = "death" if target else "invalid"
                yield rec
                continue
            rec["r2"] = r.bytes(R2_LEN)
            rec["headshot"] = r.uint8()
            rec["kind"] = "kill"
            yield rec
        except (EndOfStream, StreamError):
            continue


def per_byte_variance(records, key, length):
    counters = [Counter() for _ in range(length)]
    for rec in records:
        for pos, b in enumerate(rec[key]):
            counters[pos][b] += 1
    return counters


def print_variance(label, counters):
    print(f"\n--- per-byte variance: {label} ({len(counters)} bytes) ---")
    print("pos  distinct  top values (value:count)")
    for pos, c in enumerate(counters):
        top = ", ".join(f"{v:02x}:{n}" for v, n in c.most_common(4))
        more = " ..." if len(c) > 4 else ""
        print(f"{pos:>3}  {len(c):>8}  {top}{more}")


def gameid_scan(records):
    """All-alignment little-endian uint64 scan of R1+R2 against known tables."""
    hits = Counter()
    examples = {}
    for rec in records:
        combined = rec["r1"] + rec.get("r2", b"")
        for off in range(len(combined) - 7):
            v = int.from_bytes(combined[off:off + 8], "little")
            name = GAMEID_TO_WEAPON_NAME.get(v) or GAMEID_TO_GADGET_NAME.get(v)
            if name:
                key = (off, v, name)
                hits[key] += 1
                examples.setdefault(key, (rec["username"], rec["target"]))
    return hits, examples


def main():
    args = [a for a in sys.argv[1:] if a != "--dump"]
    dump = "--dump" in sys.argv[1:]
    if args:
        roots = [Path(a) for a in args]
    else:
        cfg = json.loads(
            (Path(__file__).resolve().parents[2] / "eval" / "roots.local.json")
            .read_text())
        roots = [Path(r) for r in cfg["roots"]]

    rec_files = []
    for root in roots:
        if root.is_dir():
            rec_files.extend(sorted(root.rglob("*.rec")))
    print(f"{len(rec_files)} .rec files under {len(roots)} roots")

    kills, deaths = [], []
    by_file = defaultdict(int)
    for f in rec_files:
        try:
            stream = load_stream(f)
        except Exception as e:
            print(f"  SKIP {f.name}: {type(e).__name__}: {e}")
            continue
        for rec in walk_feedback_records(stream):
            rec["file"] = f
            if rec["kind"] == "kill":
                kills.append(rec)
                by_file[f] += 1
            elif rec["kind"] == "death":
                deaths.append(rec)

    print(f"\ntotal: {len(kills)} kill records, {len(deaths)} death records "
          f"across {len(by_file)} files with kills")

    if dump:
        for rec in kills:
            print(f"\n{rec['file'].name} @{rec['offset']} "
                  f"{rec['username']} -> {rec['target']} hs={rec['headshot']}")
            print(f"  R1: {rec['r1'].hex(' ')}")
            print(f"  R2: {rec['r2'].hex(' ')}")

    if not kills:
        return 1

    print_variance("R1 (kill records)", per_byte_variance(kills, "r1", R1_LEN))
    print_variance("R2 (kill records)", per_byte_variance(kills, "r2", R2_LEN))
    if deaths:
        print_variance("R1 (death records)", per_byte_variance(deaths, "r1", R1_LEN))

    hits, examples = gameid_scan(kills)
    print(f"\n--- game-id scan (all alignments, R1+R2 concatenated) ---")
    if not hits:
        print("no known weapon/gadget GameIDs found at any alignment")
    for (off, v, name), n in hits.most_common():
        u, t = examples[(off, v, name)]
        print(f"offset {off:>2}: {name!r} (gid {v}) x{n}  e.g. {u} -> {t}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
