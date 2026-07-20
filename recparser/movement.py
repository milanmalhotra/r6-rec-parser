"""Movement-section format layer: the walkable record chain that makes up
~89% of the event stream. Format authority: docs/research/phase-3-findings.md
sessions 3-5 (novel research - no r6-dissect equivalent exists).

Record: [entity handle:4, handle[3] == 0xF0][00 00 00 00][len u32][payload].
Handles are DYNAMIC per round (session 4) - only the 0xF0 byte is structural.
Records tile into tick groups closed by a 14-byte tail whose first u32 is a
frame counter advancing +5 per ~35 ms tick (~144 Hz simulation, session 3);
one tail per GROUP, not per record (session 4). Between records the format
carries small unmapped tails/stubs - skipped as slack, never errors."""
from collections import Counter
from dataclasses import dataclass, field

from .errors import StreamError

FC_UPDATE = bytes.fromhex("607385fe")

MIN_RECORD_LEN = 4
MAX_RECORD_LEN = 100_000
TAIL_MIN = 12
TAIL_MAX = 50            # tick-tail slack size band (sessions 4-5 instruments)
MAX_FRAME_COUNTER = 200_000
MAX_COUNTER_JUMP = 20_000
MIN_COVERAGE = 0.5       # sanity gate: below this the "section" isn't the format we know


@dataclass
class MovementRecord:
    handle: bytes
    offset: int
    length: int
    payload_start: int


@dataclass
class TickGroup:
    frame: int
    records: list[MovementRecord] = field(default_factory=list)


def _header_len(stream: bytes, o: int, end: int) -> int | None:
    """Payload length if a plausible record header starts at `o`, else None."""
    if o + 12 > end:
        return None
    if stream[o + 3] != 0xF0:
        return None
    if stream[o + 4:o + 8] != b"\x00\x00\x00\x00":
        return None
    ln = int.from_bytes(stream[o + 8:o + 12], "little")
    if not (MIN_RECORD_LEN <= ln < MAX_RECORD_LEN) or o + 12 + ln > end:
        return None
    return ln


def _next_header(stream: bytes, start: int, end: int) -> int:
    """First offset >= start with a plausible header, or `end`. Scans via
    find() on the 0xF0 handle byte (at header offset + 3): a per-byte Python
    loop over the multi-KB slack stretches of a 47 MB ranked stream is
    prohibitively slow."""
    i = start
    while True:
        k = stream.find(b"\xf0", i + 3, end)
        if k == -1:
            return end
        if _header_len(stream, k - 3, end) is not None:
            return k - 3
        i = k - 2


def walk_movement(stream: bytes, start: int, end: int,
                  strict: bool, errors: list[dict]) -> list[TickGroup]:
    groups: list[TickGroup] = []
    pending: list[MovementRecord] = []
    record_bytes = 0
    last_ctr: int | None = None
    o = start
    while o < end:
        ln = _header_len(stream, o, end)
        if ln is not None:
            pending.append(MovementRecord(
                handle=stream[o:o + 4], offset=o, length=ln, payload_start=o + 12))
            record_bytes += 12 + ln
            o += 12 + ln
            continue
        n = _next_header(stream, o, end)
        size = n - o
        # A slack blob is a tick tail only if it is tail-sized, its counter is
        # plausible and monotonic, AND records are pending - a tail closes a
        # group, so junk slack before any record (e.g. the binding region at
        # stream start) can never poison the monotonic gate.
        if pending and TAIL_MIN <= size <= TAIL_MAX:
            c = int.from_bytes(stream[o:o + 4], "little")
            if c < MAX_FRAME_COUNTER and (
                    last_ctr is None or 0 <= c - last_ctr <= MAX_COUNTER_JUMP):
                groups.append(TickGroup(frame=c, records=pending))
                pending = []
                last_ctr = c
        o = n
    # Trailing pending records have no tail counter -> no timestamp; dropped.
    if end > start:
        coverage = record_bytes / (end - start)
        if coverage < MIN_COVERAGE:
            err = StreamError(
                f"movement section record coverage {coverage:.0%} below "
                f"{MIN_COVERAGE:.0%} - not the known record-chain format",
                offset=start)
            if strict:
                raise err
            errors.append({"listener": "positions", "offset": start,
                           "error": str(err)})
    return groups


MIN_CLASSIFY_RECORDS = 500   # below this a handle is a prop/gadget, not a pawn
MIN_FAMILY_HITS = 50         # FC-UPDATE tag-family evidence threshold (session 5)


@dataclass
class HandleCensus:
    """pawns: player movement handles (b0xx position-tag family), sorted by
    record count descending. containers: the per-pawn 30xx tick containers.
    Classification is generic by tag family - validated unchanged from solo
    through 10-player ranked scale (findings, session 5)."""
    pawns: list[bytes]
    containers: list[bytes]
    counts: dict[bytes, int]


def classify_handles(stream: bytes, groups: list[TickGroup]) -> HandleCensus:
    counts: Counter = Counter()
    fam_b: Counter = Counter()
    fam_3: Counter = Counter()
    for g in groups:
        for rec in g.records:
            counts[rec.handle] += 1
            if rec.length >= 6 and \
                    stream[rec.payload_start:rec.payload_start + 4] == FC_UPDATE:
                hi = stream[rec.payload_start + 4] >> 4
                if hi == 0xB:
                    fam_b[rec.handle] += 1
                elif hi == 0x3:
                    fam_3[rec.handle] += 1
    pawns = [h for h, c in counts.items()
             if c >= MIN_CLASSIFY_RECORDS and fam_b[h] > MIN_FAMILY_HITS]
    containers = [h for h, c in counts.items()
                  if c >= MIN_CLASSIFY_RECORDS and h not in pawns
                  and fam_3[h] > MIN_FAMILY_HITS]
    pawns.sort(key=lambda h: -counts[h])
    containers.sort(key=lambda h: -counts[h])
    return HandleCensus(pawns=pawns, containers=containers, counts=dict(counts))
