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
