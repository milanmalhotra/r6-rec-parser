"""Player world-position semantics: interpolated time bridge, pawn->player
attribution, position/yaw traces, death positions. Format authority:
docs/research/phase-3-findings.md sessions 1-5. Novel - no r6-dissect
equivalent; r6data's positions are the known-wrong (4-12 m) baseline this
module replaces."""
import math
import struct
from bisect import bisect_right
from dataclasses import dataclass, field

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
        self.end_ms = self._ms[-1]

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
    round clock. Scan starts 26 bytes before region_start: the packet header
    is 17 bytes (payload_start = frame offset + 17) and region_start is the
    CLOCK_PROP hash offset, which sits >=9 bytes into that payload (the
    23-form record preamble) - so the frame containing the first clock
    record can start as early as region_start - 17 - 9. Pairs at or below
    the reset floor are dropped - they are the post-round-kill clock reset
    and would silently skew the mapping (findings, session 4)."""
    pairs: list[tuple[int, int]] = []
    for fr in iter_packet_frames(stream, max(clock.region_start - 26, 0), len(stream)):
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
                    strict: bool, errors: list[dict], *,
                    death_s_by_player: dict[int, float] | None = None,
                    trace_end_s: dict[bytes, float] | None = None,
                    bridge_end_s: float | None = None,
                    extra_ids_by_idx: dict[int, set[int]] | None = None,
                    ) -> dict[bytes, tuple[int, str]]:
    """pawn handle -> (player index, "binding" | "death-time" | "elimination").

    Binding records ([u64 id][flag bytes][pawn handle], findings s4) are
    matched against the u64 ids this round's roster lists. Players carry
    MULTIPLE u64 ids and rosters rotate which one they list (s4), so a
    binding id may legitimately match nobody this round. Real rosters can
    also list duplicate anonymized placeholder ids (2026-07-20 diagnostic:
    0x5859B42200000000 shared by 4 of 5 Border-R01 enemy players), which
    makes binding impossible even though those pawns' traces decode fully.
    The recording player's own id (`header.recording_player_id`) is also
    tried as a needle, bound to whichever player's `profile_id` matches
    `header.recording_profile_id` - this id lives outside the roster and
    can resolve a binding even when that player's own listed roster id is
    the anonymized placeholder (2026-07-20 diagnostic: 1 additional clean
    binding recovered across 49 candidate rounds in the local corpus).
    `extra_ids_by_idx` (issue #12.2) adds needles sourced from OTHER rounds
    of the same match - rosters rotate which u64 id they list per round
    (findings s4/s6), so a player's id from round 2 can bind their pawn in
    round 1 even though round 1's own roster declares a different (possibly
    anonymized) id for them. Both new sources use `setdefault`: a real
    roster-id needle already occupying that key always wins.

    Death-time pass (after duplicate invalidation, before elimination): a
    dead player's pawn trace ends within DEATH_TOLERANCE_S of the kill-feed
    death time. `death_s_by_player` maps player index -> countdown seconds
    of that player's latest (min-countdown) death; `trace_end_s` maps pawn
    handle -> countdown seconds of its last keyframe. Evidence (2026-07-20
    diagnostic, Border R01): 12.31s<->12.0, 47.08<->47.0, 94.49<->94.0,
    134.16<->134.0, all unique within tolerance; cross-validated on Calypso
    'Konqcr' (attributed independently by elimination) - died 157.0, trace
    ends 157.01s. An edge is accepted ONLY under bidirectional uniqueness -
    exactly one candidate player for the pawn AND exactly one candidate pawn
    for the player - iterated to fixpoint, never a guess among alternatives.
    Caveat: keyframes go silent while stationary, so a victim who stood
    still before dying can end >2 s before the kill (Border R01 5th player:
    trace ends 66.73s vs kill 70.0); such pawns are deliberately NOT matched
    and fall through to elimination or honest errors.

    Round-end-proximity gate (issue #11): bidirectional uniqueness alone only
    protects an edge when the TRUE victim's pawn is still in the leftover
    set. If it isn't (stationary-before-death or an overrun), a different
    leftover pawn whose trace naturally stops near round end can coincide
    with an unrelated, earlier death by chance and get accepted as a
    confident wrong answer. An edge is additionally rejected when the
    pawn's trace-end is near `round_end_s` (the later of every death this
    round, or `bridge_end_s` if given) while the player's own death is not -
    i.e. the pawn's trace ended because the round ended, not because this
    player died here.

    If exactly one pawn and one player then remain, elimination resolves it
    (seen in the wild in the s5 ranked round). Anything still unresolved is
    an error, never a guess; duplicate attributions invalidate every pawn
    involved."""
    id_needles = {struct.pack("<Q", p.id): i
                  for i, p in enumerate(header.players) if p.id}
    if header.recording_profile_id and header.recording_player_id:
        rec_idx = next((i for i, p in enumerate(header.players)
                        if p.profile_id == header.recording_profile_id), None)
        if rec_idx is not None:
            id_needles.setdefault(
                struct.pack("<Q", header.recording_player_id), rec_idx)
    for i, alt_ids in (extra_ids_by_idx or {}).items():
        for alt_id in alt_ids:
            id_needles.setdefault(struct.pack("<Q", alt_id), i)
    result: dict[bytes, tuple[int, str]] = {}
    for h in pawns:
        found: int | None = None
        i = stream.find(h, 0, BINDING_SCAN_END)
        while i != -1 and found is None:
            window = stream[max(0, i - BINDING_WINDOW):i]
            for needle, idx in id_needles.items():
                j = window.find(needle)
                # Redundant while BINDING_WINDOW - 8 <= BINDING_MAX_GAP: a
                # needle match requires j + 8 <= len(window) <= BINDING_WINDOW,
                # so the gap is already in [0, BINDING_WINDOW - 8] before this
                # check runs. Kept as the documented contract - only becomes
                # live if BINDING_WINDOW grows past BINDING_MAX_GAP + 8 (#14).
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
    # Death-time: leftover pawn <-> leftover player edges within tolerance,
    # accepted only when bidirectionally unique, iterated to fixpoint (an
    # accepted round can shrink another edge set to uniqueness).
    death_s_by_player = death_s_by_player or {}
    trace_end_s = trace_end_s or {}
    round_end_candidates = list(death_s_by_player.values())
    if bridge_end_s is not None:
        round_end_candidates.append(bridge_end_s)
    round_end_s = max(round_end_candidates) if round_end_candidates else None

    # Intentional recall trade-off (issue #11): a genuine death mere seconds
    # before round end can be gated out too - within tolerance the gate can't
    # tell "trace stopped because THIS death is near round end" from "trace
    # stopped because the round ended". Recall lost there is accepted; a
    # confident wrong answer is not. Not a bug to "fix".
    def _near_round_end(t: float) -> bool:
        return round_end_s is not None and abs(t - round_end_s) <= DEATH_TOLERANCE_S

    while death_s_by_player and trace_end_s:
        taken = {idx for idx, _ in result.values()}
        left_pawns = [h for h in pawns if h not in result and h in trace_end_s]
        left_players = [i for i in range(len(header.players))
                        if i not in taken and i in death_s_by_player]
        edges = {h: [i for i in left_players
                     if abs(trace_end_s[h] - death_s_by_player[i]) <= DEATH_TOLERANCE_S
                     and not (_near_round_end(trace_end_s[h])
                              and not _near_round_end(death_s_by_player[i]))]
                 for h in left_pawns}
        accepted = [(h, cand[0]) for h, cand in edges.items()
                    if len(cand) == 1
                    and sum(cand[0] in c for c in edges.values()) == 1]
        if not accepted:
            break
        for h, i in accepted:
            result[h] = (i, "death-time")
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


# Position keyframe subtype tags, all carrying <x:f32><y:f32><z:f32> right
# after the 2-byte tag (findings s1). What distinguishes them is unsolved;
# they are treated as equivalent xyz sources. b003 appears near sprint but
# is NOT a reliable per-tick sprint flag - a 2.5s unambiguous sprint window
# produced zero b003 records (findings s9); included anyway since the
# session-5 instrument validated it as a valid xyz source at ranked scale.
POSITION_TAGS = {b"\xb0\x01", b"\xb8\x01", b"\xb8\x03", b"\xbc\x01", b"\xb0\x03"}
YAW_TAG = b"\xb8\x02"        # yaw-only quaternion (0, 0, sin t/2, cos t/2) (s1).
                             # CEILING (findings s9, controlled + reproduced):
                             # silent for the ENTIRE duration of a sprint,
                             # regardless of camera input, not just "while
                             # facing is held" - resumes the tick sprint ends.
                             # Not a decode bug; SUPPLEMENTED below by b803's
                             # tail quaternion during sprint (findings s10).
SPRINT_YAW_TAG = b"\xb8\x03"  # same tag as one of POSITION_TAGS' members;
                             # ALSO carries a second (0, 0, sin t/2, cos t/2)
                             # quaternion in the record's LAST 16 bytes
                             # (payload[len-17:len-1]) - b802's sprint-time
                             # counterpart, populated only while the camera
                             # actually moves that tick (findings s10; two
                             # independent zero-camera-input recordings both
                             # produced zero b803 records at all).
MIN_SPRINT_YAW_LEN = 40     # header (FC_UPDATE+tag+xyz = 18B) + quaternion
                             # (16B) + margin, well clear of underflowing
                             # into the position header
SPRINT_YAW_NORM_TOL = 0.1   # |qx^2+qy^2+qz^2+qw^2 - 1| threshold (findings
                             # s10: real samples measured ~1.0000; b001/b801
                             # garbage reads at this same offset measured 22-24)
MAX_COORD = 2000.0           # world-meter sanity bound


def extract_traces(stream: bytes, groups, pawns: list[bytes], bridge: TimeBridge):
    """Per-pawn position and yaw streams, timestamped through the bridge.
    All records in a tick group share the group's frame counter (s4). Yaw
    zero-axis convention is provisional (open research item): relative
    sweeps are exact, the absolute offset is not pinned. Yaw merges two
    sources - b802 (non-sprint) and b803's tail quaternion (sprint, findings
    s10) - which are mutually exclusive per tick, so the merged list stays
    in the same chronological order groups are walked in."""
    pos: dict[bytes, list] = {h: [] for h in pawns}
    yaw: dict[bytes, list] = {h: [] for h in pawns}
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            h = rec.handle
            if h not in pos or rec.length < 6:
                continue
            p = rec.payload_start
            if stream[p:p + 4] != FC_UPDATE:
                continue
            tag = stream[p + 4:p + 6]
            if tag in POSITION_TAGS and rec.length >= 18:
                x, y, z = struct.unpack("<fff", stream[p + 6:p + 18])
                if all(math.isfinite(v) and abs(v) < MAX_COORD for v in (x, y, z)):
                    pos[h].append((ms, x, y, z))
            if tag == YAW_TAG and rec.length >= 22:
                qx, qy, qz, qw = struct.unpack("<ffff", stream[p + 6:p + 22])
                if math.isfinite(qz) and math.isfinite(qw) and (qz, qw) != (0.0, 0.0):
                    deg = math.degrees(2.0 * math.atan2(qz, qw))
                    deg = (deg + 180.0) % 360.0 - 180.0
                    yaw[h].append((ms, deg))
            elif tag == SPRINT_YAW_TAG and rec.length >= MIN_SPRINT_YAW_LEN:
                tail_start = p + rec.length - 17
                ex, ey, ez, ew = struct.unpack("<ffff", stream[tail_start:tail_start + 16])
                norm = ex * ex + ey * ey + ez * ez + ew * ew
                if (math.isfinite(ez) and math.isfinite(ew)
                        and abs(norm - 1.0) < SPRINT_YAW_NORM_TOL
                        and (ez, ew) != (0.0, 0.0)):
                    deg = math.degrees(2.0 * math.atan2(ez, ew))
                    deg = (deg + 180.0) % 360.0 - 180.0
                    yaw[h].append((ms, deg))
    return pos, yaw


# Lean is a signed float in every per-tick body movement record, 12 bytes
# before LEAN_ANCHOR (findings s15): 0 centered, -90 leaning left, +90
# leaning right. It is the applied input state, so it switches on the tick
# with no ramp, and it reads while walking as well as standing. Its record
# offset varies by record shape, so it is located by the anchor, never by
# offset. The word after the anchor varies per match and is not part of it.
LEAN_ANCHOR = bytes.fromhex("b7f1e0ca0000000024eac4db")
LEAN_VALUE_OFFSET = -12
LEAN_SIDES = {-90.0: -1, 0.0: 0, 90.0: 1}


def extract_lean(stream: bytes, groups, pawns: list[bytes],
                 bridge: TimeBridge) -> dict[bytes, list]:
    """Per-pawn lean stream, (ms, side) with side -1 left, 0 center, +1
    right, one entry per record carrying the anchor. A value outside the
    three known ones is skipped, not rounded."""
    out: dict[bytes, list] = {h: [] for h in pawns}
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            h = rec.handle
            if h not in out:
                continue
            p = stream[rec.payload_start:rec.payload_start + rec.length]
            i = p.find(LEAN_ANCHOR)
            if i + LEAN_VALUE_OFFSET < 0:
                continue
            v = struct.unpack_from("<f", p, i + LEAN_VALUE_OFFSET)[0]
            side = LEAN_SIDES.get(v)
            if side is not None:
                out[h].append((ms, side))
    return out


# Look pitch is a float32 in DEGREES 16 bytes after LEAN_ANCHOR (findings
# s16), positive looking up, hard-clamped by the engine to +-75.00. Located
# by the same anchor as lean and for the same reason: the record offset
# varies by shape (576 in the 1081-byte shape, 593 in the 1132-byte one), so
# a fixed-offset read silently mixes shapes. The word at anchor+12, between
# the anchor and this field, varies per match and is not part of either.
PITCH_VALUE_OFFSET = 16
PITCH_CLAMP_DEG = 75.0
PITCH_CLAMP_TOL = 0.001   # measured max is 75.0001; beyond that the site is
                          # not carrying a pitch and the read is dropped


def extract_pitch(stream: bytes, groups, pawns: list[bytes],
                  bridge: TimeBridge) -> dict[bytes, list]:
    """Per-pawn look-pitch stream, (ms, degrees) positive up, one entry per
    record carrying the anchor. A value outside the engine clamp is skipped,
    not clamped: that would invent an angle the file never recorded."""
    out: dict[bytes, list] = {h: [] for h in pawns}
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            h = rec.handle
            if h not in out:
                continue
            p = stream[rec.payload_start:rec.payload_start + rec.length]
            i = p.find(LEAN_ANCHOR)
            if i < 0 or i + PITCH_VALUE_OFFSET + 4 > len(p):
                continue
            v = struct.unpack_from("<f", p, i + PITCH_VALUE_OFFSET)[0]
            if math.isfinite(v) and abs(v) <= PITCH_CLAMP_DEG + PITCH_CLAMP_TOL:
                out[h].append((ms, v))
    return out


DEATH_TOLERANCE_S = 2.0   # research measured trace-stop-vs-kill within 0.6 s
                          # (s4/s5); 2 s is the safety margin. Beyond it the
                          # last keyframe is stale, and reporting it as the
                          # death spot would be exactly the silent-guess bug
                          # this project exists to avoid.


@dataclass
class PlayerPositions:
    username: str
    attribution: str      # "binding" | "death-time" | "elimination"
    trace: list           # [(t, x, y, z)] countdown seconds, cm-rounded
    yaw: list             # [(t, deg)] sparse - fires only while turning
                           # (b802, non-sprint) or while the camera moves
                           # during a sprint (b803's tail quaternion,
                           # findings s10) - still silent whenever facing is
                           # genuinely held, sprint or not; hold last value
                           # across a gap, never interpolate one
    death: dict | None    # {"timeSecs", "x", "y", "z"} or None
    pawn: bytes = b""     # this player's pawn movement handle (for the ownership link)
    lean: list = field(default_factory=list)
    pitch: list = field(default_factory=list)   # [(t, deg)] positive up,
                           # dense like lean (not event-driven like yaw);
                           # hold last value across a gap, never interpolate
                           # [(t, side)] dense, one entry per body record,
                           # NOT sparse like yaw; side is -1 left, 0 center,
                           # +1 right (findings s15)


def _death_for(trace_ms: list, kill_s: float, username: str,
               errors: list[dict]) -> dict | None:
    """Victim's final keyframe if it sits within tolerance of the kill time.
    An out-of-tolerance miss is recorded as an error in BOTH modes without
    raising: the absence is an honest, explicit null, not a decode failure."""
    if not trace_ms:
        return None
    last = trace_ms[-1]
    if abs(last[0] / 1000.0 - kill_s) <= DEATH_TOLERANCE_S:
        return {"timeSecs": kill_s, "x": round(last[1], 2),
                "y": round(last[2], 2), "z": round(last[3], 2)}
    errors.append({
        "listener": "positions", "offset": None,
        "error": f"death position for {username}: last keyframe "
                 f"{last[0] / 1000.0:.2f}s vs kill {kill_s:.2f}s exceeds "
                 f"{DEATH_TOLERANCE_S}s tolerance - death left null"})
    return None


def read_positions(stream: bytes, header, match_feedback,
                   strict: bool, errors: list[dict],
                   sample_hz: float | None = None,
                   extra_ids_by_username: dict[str, set[int]] | None = None,
                   ) -> list[PlayerPositions]:
    """Decode per-player positions for one round. Hard failures (raise
    regardless of `strict`, mirroring read_hits' ClockTable precedent): no
    round clock, no (seq, ms) table, or no pawn handles - nothing here is
    resolvable without them."""
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, strict, errors)
    census = classify_handles(stream, groups)
    if not census.pawns:
        raise StreamError("no pawn handles found in movement section")
    pos, yaw = extract_traces(stream, groups, census.pawns, bridge)
    lean = extract_lean(stream, groups, census.pawns, bridge)
    pitch = extract_pitch(stream, groups, census.pawns, bridge)
    # Phantom filter: a handle can carry thousands of records and pass
    # b-family classification yet yield ZERO valid xyz keyframes - a
    # non-player trackable (2026-07-20 Border/Calypso diagnostic: 2-4 per
    # round; Calypso R01 classified 12 pawns, only 10 had keyframes, and the
    # 2 phantoms emitted spurious unattributed-pawn errors and blocked the
    # elimination fallback). Census territory: dropped silently like unknown
    # record types, NOT an error.
    real_pawns = [h for h in census.pawns if pos[h]]
    if not real_pawns:
        raise StreamError(
            "no pawn handles with position data found in movement section")
    # latest (chronologically) Kill per victim = smallest countdown time
    kill_s_by_victim: dict[str, float] = {}
    for u in match_feedback:
        if u.type == "Kill" and u.target:
            prev = kill_s_by_victim.get(u.target)
            kill_s_by_victim[u.target] = (u.time_in_seconds if prev is None
                                          else min(prev, u.time_in_seconds))
    death_s_by_player = {idx: kill_s_by_victim[p.username]
                         for idx, p in enumerate(header.players)
                         if p.username in kill_s_by_victim}
    trace_end_s = {h: pos[h][-1][0] / 1000.0 for h in real_pawns}
    extra_ids_by_idx = {
        i: alt_ids for i, p in enumerate(header.players)
        if (alt_ids := (extra_ids_by_username or {}).get(p.username, set())
                        - {p.id})
    }
    attribution = attribute_pawns(stream, header, real_pawns, strict, errors,
                                  death_s_by_player=death_s_by_player,
                                  trace_end_s=trace_end_s,
                                  bridge_end_s=bridge.end_ms / 1000.0,
                                  extra_ids_by_idx=extra_ids_by_idx)
    out: list[PlayerPositions] = []
    for h in real_pawns:
        if h not in attribution:
            continue
        idx, how = attribution[h]
        player = header.players[idx]
        trace_ms = pos[h]
        death = None
        kill_s = kill_s_by_victim.get(player.username)
        if kill_s is not None:
            death = _death_for(trace_ms, kill_s, player.username, errors)
        trace = [(round(ms / 1000.0, 3), round(x, 2), round(y, 2), round(z, 2))
                 for ms, x, y, z in trace_ms]
        if sample_hz:
            trace = resample_trace(trace, sample_hz)
        yaw_s = [(round(ms / 1000.0, 3), round(d, 1)) for ms, d in yaw[h]]
        lean_s = [(round(ms / 1000.0, 3), side) for ms, side in lean[h]]
        pitch_s = [(round(ms / 1000.0, 3), round(d, 2)) for ms, d in pitch[h]]
        out.append(PlayerPositions(username=player.username, attribution=how,
                                   trace=trace, yaw=yaw_s, death=death, pawn=h,
                                   lean=lean_s, pitch=pitch_s))
    return out


GAP_HOLD_S = 0.15   # > ~4 ticks with no keyframe = the player stood still
                    # (keyframes are silent while stationary, findings s1)


def resample_trace(trace: list, sample_hz: float) -> list:
    """Fixed-rate resample of a chronological countdown trace. Linear
    interpolation WITHIN continuous movement; across a silent gap (or a
    zero/negative dt) the last position HOLDS - interpolating a gap would
    invent a glide that never happened."""
    if len(trace) < 2 or sample_hz <= 0:
        return list(trace)
    step = 1.0 / sample_hz
    t0, t_end = trace[0][0], trace[-1][0]
    out: list = []
    i = 0
    k = 0
    while True:
        t = round(t0 - k * step, 3)
        if t < t_end - 1e-9:
            break
        while i + 1 < len(trace) and trace[i + 1][0] >= t:
            i += 1
        a = trace[i]
        b = trace[i + 1] if i + 1 < len(trace) else None
        dt = (a[0] - b[0]) if b is not None else 0.0
        if b is None or dt <= 0.0 or dt > GAP_HOLD_S:
            out.append((t, a[1], a[2], a[3]))
        else:
            f = (a[0] - t) / dt
            out.append((t,
                        round(a[1] + (b[1] - a[1]) * f, 2),
                        round(a[2] + (b[2] - a[2]) * f, 2),
                        round(a[3] + (b[3] - a[3]) * f, 2)))
        k += 1
    return out
