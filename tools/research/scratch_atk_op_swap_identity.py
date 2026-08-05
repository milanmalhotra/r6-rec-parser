"""Scratch: hunt for a per-player identity field inside atk_op_swap events.

The Y9S3+ atk_op_swap layout (player.go:173) reads op (uint64), skips 402
bytes, then reads a "uiID" uint64 that is supposed to match a header player's
uiID. Ground-truth recordings prove that matching is broken: header players
carry a shared placeholder ui_id (370549116822) and the swap-event value is
shared across DIFFERENT players in the same match, so it cannot be a player
identity at all.

This script hex-dumps the 6 ground-truth swap events (2 in a solo match, 4 in
a 2-player match) and:
  1. searches each event window for the known players' 4-byte dissect_id
     (and the 33d83d4f23 ID_INDICATOR marker used by player records);
  2. runs a byte-position differential over the 4 Match B events, looking for
     positions where the two GreasyJam events agree, the two YabaDabaDoo4663
     events agree, and the two players differ - identity-shaped bytes;
  3. cross-checks candidate positions against Match A's two events (same
     single player, so they should agree with each other there).

Not committed as product code.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader

WINDOW = 500  # bytes from event start (where op uint64 begins)

OPS = {
    92270644111: "Twitch",
    92270642474: "Buck",
    104189663024: "Nokk",
    92270642136: "Blackbeard",
    161289666248: "Nomad",
    104189663920: "Kali",
}

ID_INDICATOR = bytes.fromhex("33d83d4f23")

MATCH_A = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common"
    r"\Tom Clancy's Rainbow Six Siege\MatchReplay"
    r"\Match-2026-08-05_18-40-02-4280\Match-2026-08-05_18-40-02-4280-R07.rec"
)
MATCH_B = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common"
    r"\Tom Clancy's Rainbow Six Siege\MatchReplay"
    r"\Match-2026-08-05_19-03-23-4280\Match-2026-08-05_19-03-23-4280-R01.rec"
)

# Ground truth verified by the human recorder (dissect_ids from header parse).
EVENTS = [
    # (label, match_path, stream_offset, expected_op_name, player, dissect_id)
    ("A1", MATCH_A, 1441180, "Buck", "GreasyJam", bytes.fromhex("1a600bf0")),
    ("A2", MATCH_A, 1454232, "Nokk", "GreasyJam", bytes.fromhex("1a600bf0")),
    ("B1", MATCH_B, 4928985, "Twitch", "GreasyJam", bytes.fromhex("ddff13f0")),
    ("B2", MATCH_B, 4934853, "Blackbeard", "YabaDabaDoo4663", bytes.fromhex("eeff13f0")),
    ("B3", MATCH_B, 4947338, "Nomad", "GreasyJam", bytes.fromhex("ddff13f0")),
    ("B4", MATCH_B, 4956568, "Kali", "YabaDabaDoo4663", bytes.fromhex("eeff13f0")),
]


def load_stream(path: Path) -> bytes:
    data = path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def hexdump(buf: bytes, base: int = 0, width: int = 16) -> str:
    lines = []
    for i in range(0, len(buf), width):
        chunk = buf[i : i + width]
        hexpart = " ".join(f"{b:02x}" for b in chunk)
        asciipart = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"  +{base + i:04d}  {hexpart:<47}  {asciipart}")
    return "\n".join(lines)


def main() -> None:
    streams = {p: load_stream(p) for p in {MATCH_A, MATCH_B}}
    windows: dict[str, bytes] = {}

    all_dissect_ids = {
        MATCH_A: {"GreasyJam": bytes.fromhex("1a600bf0")},
        MATCH_B: {
            "GreasyJam": bytes.fromhex("ddff13f0"),
            "YabaDabaDoo4663": bytes.fromhex("eeff13f0"),
        },
    }

    for label, path, off, exp_op, player, did in EVENTS:
        stream = streams[path]
        win = stream[off : off + WINDOW]
        windows[label] = win
        op = int.from_bytes(win[0:8], "little")
        ui = int.from_bytes(win[410:418], "little")
        print(f"=== {label}: {path.name} off={off} "
              f"expected={exp_op} by {player} (dissect_id={did.hex()})")
        print(f"    op={op} ({OPS.get(op, 'UNKNOWN')})  "
              f"go_uiID_field(+410)={ui}")
        # 1. direct searches
        for name, cand in all_dissect_ids[path].items():
            for pat_label, pat in (
                (f"dissect_id[{name}]", cand),
                (f"dissect_id[{name}] reversed", cand[::-1]),
            ):
                pos = 0
                found = []
                while (idx := win.find(pat, pos)) != -1:
                    found.append(idx)
                    pos = idx + 1
                if found:
                    print(f"    HIT {pat_label} ({pat.hex()}) at rel offsets {found}")
        idx = win.find(ID_INDICATOR)
        if idx != -1:
            print(f"    HIT ID_INDICATOR 33d83d4f23 at rel offset {idx}, "
                  f"next 4 bytes: {win[idx+5:idx+9].hex()}")
        print(hexdump(win))
        print()

    # 2. differential over Match B
    b_g = [windows["B1"], windows["B3"]]  # GreasyJam
    b_y = [windows["B2"], windows["B4"]]  # YabaDabaDoo4663
    a_g = [windows["A1"], windows["A2"]]  # Match A GreasyJam

    print("=== Differential (Match B): positions where G==G, Y==Y, G!=Y ===")
    diff_positions = []
    for i in range(WINDOW):
        g0, g1 = b_g[0][i], b_g[1][i]
        y0, y1 = b_y[0][i], b_y[1][i]
        if g0 == g1 and y0 == y1 and g0 != y0:
            diff_positions.append(i)
    runs = []
    for i in diff_positions:
        if runs and i == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], i)
        else:
            runs.append((i, i))
    for start, end in runs:
        w = end - start + 1
        print(f"  run +{start}..+{end} (width {w}): "
              f"G={b_g[0][start:end+1].hex()} Y={b_y[0][start:end+1].hex()} "
              f"| MatchA self-consistent: "
              f"{a_g[0][start:end+1] == a_g[1][start:end+1]} "
              f"(A value: {a_g[0][start:end+1].hex()})")

    print()
    print("=== Positions identical across ALL 6 events (structure bytes) ===")
    same = [
        i for i in range(WINDOW)
        if len({windows[l][i] for l in windows}) == 1
    ]
    runs = []
    for i in same:
        if runs and i == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], i)
        else:
            runs.append((i, i))
    big = [(s, e) for s, e in runs if e - s + 1 >= 4]
    print(f"  {len(big)} constant runs of >=4 bytes: "
          + ", ".join(f"+{s}..+{e}" for s, e in big))


if __name__ == "__main__":
    main()
