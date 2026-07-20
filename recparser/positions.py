"""Player world-position semantics: interpolated time bridge, pawn->player
attribution, position/yaw traces, death positions. Format authority:
docs/research/phase-3-findings.md sessions 1-5. Novel - no r6-dissect
equivalent; r6data's positions are the known-wrong (4-12 m) baseline this
module replaces."""
import math
import struct
from bisect import bisect_right
from dataclasses import dataclass

from .errors import StreamError
from .movement import FC_UPDATE, classify_handles, walk_movement
from .proplog import ClockTable, iter_packet_frames

CLOCK_RESET_FLOOR_MS = 1000   # clock resets to ~0 after the round-deciding kill (s4)


class TimeBridge:
    """Frame-counter -> countdown-ms via piecewise-linear interpolation
    through the property-region (seq, ms) table. NEVER a linear fit: ranked
    frame rate varies through a round and a fit drifted 33 s by round end
    (findings, session 5). Clamped (not extrapolated) beyond the table."""

    def __init__(self, pairs: list[tuple[int, int]]):
        by_seq: dict[int, int] = {}
        for s, m in pairs:  # input order: first pair wins on duplicate seqs
            by_seq.setdefault(s, m)
        if len(by_seq) < 2:
            raise StreamError("no usable (seq, ms) table for the time bridge")
        self._seqs = sorted(by_seq)
        self._ms = [by_seq[s] for s in self._seqs]

    def ms_at_frame(self, counter: int) -> float:
        i = bisect_right(self._seqs, counter)
        if i <= 0:
            return float(self._ms[0])
        if i >= len(self._seqs):
            return float(self._ms[-1])
        s0, s1 = self._seqs[i - 1], self._seqs[i]
        m0, m1 = self._ms[i - 1], self._ms[i]
        return m0 + (m1 - m0) * (counter - s0) / (s1 - s0)


def build_bridge(stream: bytes, clock: ClockTable) -> TimeBridge:
    """(seq, ms) pairs from every framed packet whose payload carries a live
    round clock. Scan starts 17 bytes before region_start (the first clock
    record sits inside its packet's payload); pairs at or below the reset
    floor are dropped - they are the post-round-kill clock reset and would
    silently skew the mapping (findings, session 4)."""
    pairs: list[tuple[int, int]] = []
    for fr in iter_packet_frames(stream, clock.region_start - 17, len(stream)):
        # Look up at the payload END: the clock record lives inside this
        # frame's payload, so a payload_start lookup would resolve to the
        # previous frame's value and skew every pair by one frame.
        ms = clock.ms_at(fr.payload_start + fr.payload_len)
        if ms is not None and ms > CLOCK_RESET_FLOOR_MS:
            pairs.append((fr.seq, ms))
    return TimeBridge(pairs)


BINDING_SCAN_END = 300_000   # binding records sit near stream start (s4/s5)
BINDING_WINDOW = 16          # bytes searched before the handle for a u64 id
BINDING_MAX_GAP = 8          # id-end..handle gap was 2-5 B; a 14 B "match"
                             # was a session-5 false positive, so cap at 8


def attribute_pawns(stream: bytes, header, pawns: list[bytes],
                    strict: bool, errors: list[dict]) -> dict[bytes, tuple[int, str]]:
    """pawn handle -> (player index, "binding" | "elimination").

    Binding records ([u64 id][flag bytes][pawn handle], findings s4) are
    matched against the u64 ids this round's roster lists. Players carry
    MULTIPLE u64 ids and rosters rotate which one they list (s4), so a
    binding id may legitimately match nobody this round - if exactly one
    pawn and one player remain, elimination resolves it (seen in the wild in
    the s5 ranked round). Anything still unresolved is an error, never a
    guess; duplicate attributions invalidate every pawn involved."""
    id_needles = {struct.pack("<Q", p.id): i
                  for i, p in enumerate(header.players) if p.id}
    result: dict[bytes, tuple[int, str]] = {}
    for h in pawns:
        found: int | None = None
        i = stream.find(h, 0, BINDING_SCAN_END)
        while i != -1 and found is None:
            window = stream[max(0, i - BINDING_WINDOW):i]
            for needle, idx in id_needles.items():
                j = window.find(needle)
                if j != -1 and (len(window) - j - 8) <= BINDING_MAX_GAP:
                    found = idx
                    break
            i = stream.find(h, i + 1, BINDING_SCAN_END)
        if found is not None:
            result[h] = (found, "binding")
    # Duplicates: two pawns can't share a player; drop every pawn involved.
    idx_counts: dict[int, int] = {}
    for idx, _ in result.values():
        idx_counts[idx] = idx_counts.get(idx, 0) + 1
    dup_idx = {idx for idx, c in idx_counts.items() if c > 1}
    for h in [h for h, (idx, _) in result.items() if idx in dup_idx]:
        del result[h]
    # Elimination: only when exactly one pawn and one player remain.
    taken = {idx for idx, _ in result.values()}
    left_pawns = [h for h in pawns if h not in result]
    left_players = [i for i in range(len(header.players)) if i not in taken]
    if len(left_pawns) == 1 and len(left_players) == 1:
        result[left_pawns[0]] = (left_players[0], "elimination")
        left_pawns = []
    for h in left_pawns:
        err = StreamError(f"pawn {h.hex()} could not be attributed to a player")
        if strict:
            raise err
        errors.append({"listener": "positions", "offset": None, "error": str(err)})
    return result
