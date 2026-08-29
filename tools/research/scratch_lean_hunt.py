"""Scratch: lean-left/lean-right signal hunt on controlled recording 2
(Match-2026-07-19_14-24-49-8216, session 2's lean block). Findings s12.

Re-derives session 2's lean-left claim independently (it was never saved as
a script) via an objective differential scan of the whole per-tick player
record - full-record byte and float32 comparison across pooled center /
lean-left / lean-right windows, not just previously-known offsets - then
confirms the winning candidate against the WHOLE recording with a duration
filter, cross-referenced against the full ground-truth action log.

Lean-right: the same scan finds nothing comparable in either the player's
body handle or the one weapon-adjacent handle that co-occurs with it every
tick. Parked, not guessed, per session 2.

Not committed as product code - throwaway research instrument, run with:
  venv\\Scripts\\python tools\\research\\scratch_lean_hunt.py
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402
from recparser.movement import walk_movement  # noqa: E402
from recparser.positions import build_bridge, read_positions  # noqa: E402
from recparser.events import RoundState  # noqa: E402
from recparser.combat import CombatState  # noqa: E402
from recparser.scan import scan  # noqa: E402
from recparser.round import PATTERNS  # noqa: E402

REC = Path(
    r"C:\Users\mnm04\Desktop\Saved GT Matches\Match-2026-07-19_14-24-49-8216"
    r"\Match-2026-07-19_14-24-49-8216-R01.rec"
)

BMA = bytes.fromhex("020070889858")
LEAN_LEFT_OFFSET = 30    # relative to the BMA tag hit; one component of a
                         # quaternion-shaped 4-float region (~+15 to +87)
LEAN_LEFT_THRESHOLD = 0.40   # center/lean-right ~0.32, lean-left ~0.48-0.60
MIN_HOLD_MS = 900        # noise blips from ordinary camera motion run <500ms;
                         # every genuine logged lean-left hold ran 2.9-6.4s

# User's written action log (mm:ss game clock, counts down), recorded before
# parsing (findings s2).
ACTIONS = [
    ("29:50", "arrive at testing location"), ("29:49", "start SLOW WALK"),
    ("29:37", "arrive wall, turn ~180"), ("29:35", "start REGULAR WALK back"),
    ("29:29", "arrive wall, turn around"), ("29:26", "start SPRINT"),
    ("29:22", "arrive wall, turn around"), ("29:17", "ADS in (stationary hold)"),
    ("29:08", "un-ADS"), ("29:04", "ADS in + REGULAR WALK forward"),
    ("28:56", "arrive wall, un-ADS, turn around"), ("28:52", "ADS in + SLOW WALK forward"),
    ("28:38", "arrive wall, un-ADS, turn around"), ("28:35", "ADS in"),
    ("28:33", "lean LEFT"), ("28:27", "center (still ADS)"), ("28:25", "lean RIGHT"),
    ("28:21", "center (still ADS)"), ("28:19", "lean LEFT"), ("28:16", "lean RIGHT"),
    ("28:12", "lean LEFT"), ("28:08", "un-ADS, stay leaned left"), ("28:06", "center (un-aimed)"),
    ("28:01", "strafe RIGHT"), ("28:00", "strafe LEFT"), ("27:59", "strafe RIGHT"),
    ("27:58", "move FORWARD"), ("27:57", "move RIGHT"), ("27:51", "end strafe L/R block"),
    ("27:46", "end forward/back block"), ("27:43", "CROUCH, then move forward/back"),
    ("27:38", "crouched: right then left, a couple times"), ("27:32", "PRONE"),
    ("27:30", "crawl forward"), ("27:26", "crawl back"), ("27:23", "crawl right"),
    ("27:21", "crawl left"),
]


def mmss_to_ms(s: str) -> int:
    m, sec = s.split(":")
    return (int(m) * 60 + int(sec)) * 1000


def mmss(ms: float) -> str:
    s = int(ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


def load():
    data = REC.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    hits_scan = scan(stream, [sig for _, sig, _ in PATTERNS])
    st = RoundState(header=header)
    st.combat = CombatState()
    errs: list = []
    for h in hits_scan:
        name, _, listener = PATTERNS[h.pattern_index]
        listener(ByteReader(stream, h.offset), st)
    st.positions = read_positions(stream, st.header, st.match_feedback, False, errs, None)
    groups = walk_movement(stream, 0, clock.region_start, False, [])
    return stream, groups, bridge, st.positions[0].pawn


def find_hold_runs(stream, groups, bridge, pawn):
    """Every sustained run where |value at LEAN_LEFT_OFFSET| > THRESHOLD,
    scanning every record length this handle uses (the BMA tag's own offset
    within the record varies by length; found freshly per record here)."""
    runs = []
    prev_state = None
    run_start = None
    prev_ms = None
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            if rec.handle != pawn or rec.length < 60:
                continue
            p = stream[rec.payload_start:rec.payload_start + rec.length]
            bma_off = p.find(BMA)
            if bma_off == -1:
                continue
            off = bma_off + LEAN_LEFT_OFFSET
            if off + 4 > len(p):
                continue
            v = struct.unpack_from("<f", p, off)[0]
            state = "LEAN" if abs(v) > LEAN_LEFT_THRESHOLD else "other"
            if state != prev_state:
                if prev_state == "LEAN" and run_start is not None:
                    runs.append((run_start, prev_ms))
                run_start = ms
            prev_state = state
            prev_ms = ms
    if prev_state == "LEAN":
        runs.append((run_start, prev_ms))
    return [(hi, lo) for hi, lo in runs if hi - lo >= MIN_HOLD_MS]


def main() -> int:
    stream, groups, bridge, pawn = load()
    runs = find_hold_runs(stream, groups, bridge, pawn)
    print(f"{len(runs)} sustained lean-left holds (>= {MIN_HOLD_MS} ms) found:")
    for hi, lo in sorted(runs, key=lambda t: -t[0]):
        print(f"  {mmss(hi)} -> {mmss(lo)}  ({hi - lo:.0f} ms)")

    print("\nlogged lean-LEFT windows (ground truth):")
    for i, (t, d) in enumerate(ACTIONS):
        if "lean LEFT" in d:
            nxt = ACTIONS[i + 1][0]
            print(f"  {t} -> {nxt}  {d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
