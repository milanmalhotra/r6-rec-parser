"""Scratch: kill-cause research phase A, step 2.

Step 1 (scratch_kill_cause.py) established the kill record's R1/R2 skips are
TLV prop chains with only 4 varying fields, each valued 1 or 2 (~50/50) - no
GameIDs. This step:
  1. Decodes the varying props and correlates them with killer team /
     victim team / headshot (from the pre-stream header + record itself).
  2. Parses CONTINUATION props after the headshot value (where events.py
     stops reading) - census of prop hashes + type bytes found there, and
     a raw hex dump of the tail for eyeballing.
Usage: scratch_kill_cause2.py [--dump N] [root ...]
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

# prop hashes inside the kill record (little-endian byte order as they
# appear in the stream), from step 1's variance map:
P_AFTER_USER = bytes.fromhex("c198de70")   # R1, varies 1/2 (0 on deaths)
P_TARGET = bytes.fromhex("ac190f70")       # target username string
P_R2_A = bytes.fromhex("782e7b50")         # varies 1/2
P_R2_B = bytes.fromhex("8da83dd1")         # varies 1/2
P_R2_C = bytes.fromhex("53b88731")         # varies 1/2
P_R2_D = bytes.fromhex("a5ad640b")         # constant 0
P_HEADSHOT = bytes.fromhex("903ebf37")     # constant 1 -> actually type-04 field?
P_LAST = bytes.fromhex("c35ba44e")         # type 01, value = headshot bool

TAIL_LEN = 160


def load_stream_and_header(rec_path: Path):
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream, header


def parse_kill_record(stream: bytes, i: int):
    r = ByteReader(stream, i + len(FEEDBACK_SIG))
    try:
        r.skip(38)
        if r.uint8() != 0:
            return None
        if r.bytes(5) != KILL_INDICATOR:
            return None
        username = r.string()
        r1 = r.bytes(15)
        target = r.string()
        if not username:
            return {"kind": "death" if target else "invalid",
                    "target": target, "r1": r1, "offset": i}
        r2 = r.bytes(56)
        headshot = r.uint8()
        tail_start = r.offset
        tail = stream[tail_start:tail_start + TAIL_LEN]
        return {
            "kind": "kill", "offset": i, "username": username, "target": target,
            "headshot": headshot,
            "f_user": int.from_bytes(r1[6:10], "little"),
            "f_a": int.from_bytes(r2[6:10], "little"),
            "f_b": int.from_bytes(r2[16:20], "little"),
            "f_c": int.from_bytes(r2[26:30], "little"),
            "f_d": int.from_bytes(r2[36:40], "little"),
            "f_e": int.from_bytes(r2[46:50], "little"),
            "tail_start": tail_start, "tail": tail,
        }
    except (EndOfStream, StreamError):
        return None


def parse_tail_props(tail: bytes):
    """Walk `22 <hash4> <type> <value>` continuations; stop on anything that
    doesn't parse. Returns list of (hash_hex, type, value_int_or_len)."""
    props = []
    p = 0
    while p + 6 <= len(tail) and tail[p] == 0x22:
        h = tail[p + 1:p + 5]
        t = tail[p + 5]
        if t == 0x01:
            width = 1
        elif t == 0x04:
            width = 4
        elif t == 0x08:
            width = 8
        else:
            props.append((h.hex(), f"?{t:02x}", None))
            break
        if p + 6 + width > len(tail):
            break
        v = int.from_bytes(tail[p + 6:p + 6 + width], "little")
        props.append((h.hex(), f"{t:02x}", v))
        p += 6 + width
    return props, p


def main():
    args = sys.argv[1:]
    dump_n = 0
    if "--dump" in args:
        k = args.index("--dump")
        dump_n = int(args[k + 1])
        args = args[:k] + args[k + 2:]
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

    kills = []
    for f in rec_files:
        try:
            stream, header = load_stream_and_header(f)
        except Exception as e:
            print(f"  SKIP {f.name}: {type(e).__name__}: {e}")
            continue
        team_of = {p.username: p.team_index for p in header.players}
        start = 0
        while (i := stream.find(FEEDBACK_SIG, start)) != -1:
            start = i + 1
            rec = parse_kill_record(stream, i)
            if rec and rec["kind"] == "kill":
                rec["file"] = f
                rec["killer_team"] = team_of.get(rec["username"])
                rec["victim_team"] = team_of.get(rec["target"])
                kills.append(rec)

    print(f"{len(kills)} kill records")

    # --- correlation of the four varying enum fields ---
    def crosstab(label, getter):
        c = Counter()
        for rec in kills:
            c[(getter(rec), rec["f_user"], rec["f_a"], rec["f_b"], rec["f_c"])] += 1
        print(f"\n--- {label} vs (f_user, f_a, f_b, f_c) ---")
        for k, n in sorted(c.items(), key=lambda kv: -kv[1])[:12]:
            print(f"  {k}: {n}")

    crosstab("killer_team", lambda r: ("K", r["killer_team"]))
    crosstab("victim_team", lambda r: ("V", r["victim_team"]))
    crosstab("headshot", lambda r: ("HS", r["headshot"]))

    # direct hypothesis checks
    n_match_kt = sum(1 for r in kills if r["killer_team"] is not None
                     and r["f_user"] == r["killer_team"] + 1)
    n_kt = sum(1 for r in kills if r["killer_team"] is not None)
    print(f"\nf_user == killer_team+1: {n_match_kt}/{n_kt}")
    for fld in ("f_a", "f_b", "f_c"):
        for teamfld, off in (("killer_team", 1), ("victim_team", 1)):
            n_m = sum(1 for r in kills if r[teamfld] is not None
                      and r[fld] == r[teamfld] + off)
            print(f"{fld} == {teamfld}+1: {n_m}/{n_kt}")

    # --- tail prop census ---
    census = Counter()
    chain_len = Counter()
    for rec in kills:
        props, consumed = parse_tail_props(rec["tail"])
        rec["tail_props"] = props
        chain_len[len(props)] += 1
        for h, t, v in props:
            census[(h, t)] += 1
    print("\n--- tail continuation-prop census (hash, type) -> count ---")
    for (h, t), n in census.most_common(30):
        print(f"  {h} type {t}: {n}")
    print(f"chain lengths: {dict(sorted(chain_len.items()))}")

    # distinct values per tail prop hash
    vals = defaultdict(Counter)
    for rec in kills:
        for h, t, v in rec["tail_props"]:
            if v is not None:
                vals[h][v] += 1
    print("\n--- tail prop value distributions ---")
    for h, c in vals.items():
        top = ", ".join(f"{v}:{n}" for v, n in c.most_common(6))
        more = " ..." if len(c) > 6 else ""
        print(f"  {h}: {len(c)} distinct - {top}{more}")

    # gameid check on tail values
    print("\n--- tail values matching known GameIDs ---")
    found = Counter()
    for rec in kills:
        for h, t, v in rec["tail_props"]:
            if v is None:
                continue
            name = GAMEID_TO_WEAPON_NAME.get(v) or GAMEID_TO_GADGET_NAME.get(v)
            if name:
                found[(h, name)] += 1
    if not found:
        print("  none")
    for (h, name), n in found.most_common():
        print(f"  {h}: {name!r} x{n}")

    if dump_n:
        print("\n--- raw tail dumps ---")
        for rec in kills[:dump_n]:
            print(f"\n{rec['file'].name} @{rec['offset']} "
                  f"{rec['username']} -> {rec['target']} hs={rec['headshot']} "
                  f"fields=({rec['f_user']},{rec['f_a']},{rec['f_b']},{rec['f_c']})")
            print(f"  tail: {rec['tail'][:96].hex(' ')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
