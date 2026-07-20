"""Scratch: 10-player scale test (session 5) - real ranked round.

Does everything from sessions 3-4 hold at 10 players?
  1. walk the movement section; expect ~10 pawn+container handle pairs
  2. tick-group frame-counter bridge (clock-reset pairs filtered)
  3. pid->pawn binding records for all players (ids matched against the
     round's roster; players may carry ids the roster doesn't list - report
     unmatched bindings rather than guessing)
  4. validation without an action log: each victim's last position keyframe
     should sit just before their kill-feed death time; survivors' streams
     run to round end. Plus spawn-position sanity per attribution.

Usage: scratch_10p_scale.py <rec-path>
"""
import math
import struct
import sys
from bisect import bisect_right
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.round import parse_round  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402
from tools.research.scratch_rec3_walker2 import walk  # noqa: E402
from tools.research.scratch_packet_frames import find_packets  # noqa: E402

POS_TAGS = {"b001", "b801", "b803", "bc01", "b003"}


def fmt(ms):
    if ms is None:
        return "?"
    return f"{int(ms)//60000}:{(int(ms)//1000)%60:02d}.{int(ms)%1000:03d}"


def main() -> int:
    rec = Path(sys.argv[1])
    data = rec.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream)
    print(f"stream {len(stream)} bytes, movement section {clock.region_start}")

    rd = parse_round(rec, strict=False)
    print(f"map={rd['map']['name']} type={rd['matchType']['name']} "
          f"players={len(rd['players'])}")
    id_to_player = {}
    for p in rd["players"]:
        id_to_player[p["id"]] = p

    # bridge
    pairs = []
    for off, seq, length, payload in find_packets(
            stream, clock.region_start - 17, len(stream)):
        ms = clock.ms_at(off + 17)
        if ms is not None and ms > 1000:
            pairs.append((seq, ms))
    # NON-linear bridge: frame rate varies during a real match, so a linear
    # seq->ms regression drifts (observed up to 33 s here). The property
    # frames ARE a dense (seq, ms) table sharing the movement counters'
    # sequence space - interpolate through it instead.
    pairs.sort()
    seqs = [s for s, _ in pairs]
    mss = [m for _, m in pairs]
    n = len(pairs)
    sx = sum(seqs); sy = sum(mss)
    sxx = sum(s * s for s in seqs); sxy = sum(s * m for s, m in pairs)
    slope = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    print(f"bridge: {n} (seq,ms) pairs, interpolated "
          f"(linear-fit reference: {slope:.4f} ms/unit ~{abs(1000/slope):.1f} Hz)")

    def ctr_to_ms(c):
        i = bisect_right(seqs, c)
        if i <= 0:
            return mss[0] + (seqs[0] - c) * (-slope)
        if i >= n:
            return mss[-1] - (c - seqs[-1]) * (-slope)
        a, bb = i - 1, i
        f = (c - seqs[a]) / (seqs[bb] - seqs[a])
        return mss[a] + (mss[bb] - mss[a]) * f

    items = list(walk(stream, 0, clock.region_start))
    recs = [it for it in items if it[0] == "rec"]

    # tick groups
    tick_offs, tick_ctrs = [], []
    group_start = 0
    for it in items:
        if it[0] == "slack" and 12 <= it[2] <= 50:
            c = int.from_bytes(stream[it[1]:it[1] + 4], "little")
            if c < 200_000 and (not tick_ctrs or 0 <= c - tick_ctrs[-1] <= 20000):
                tick_offs.append(group_start)
                tick_ctrs.append(c)
                group_start = it[1] + it[2]
    d = Counter(y - x for x, y in zip(tick_ctrs, tick_ctrs[1:]))
    print(f"tick groups: {len(tick_ctrs)}  counter {tick_ctrs[0]}..{tick_ctrs[-1]}  "
          f"deltas top3: {d.most_common(3)}")

    def ms_at(off):
        i = bisect_right(tick_offs, off) - 1
        return ctr_to_ms(tick_ctrs[max(i, 0)])

    # pawn detection: handles with many records whose payloads use the
    # b0xx/30xx player-record tag family
    hc = Counter(it[2] for it in recs)
    pawn_handles = []
    for h, cnt in hc.most_common(40):
        if cnt < 500:
            continue
        tags = Counter()
        for it in recs:
            if it[2] == h and it[3] >= 6:
                t = stream[it[4] + 4:it[4] + 6].hex()
                if stream[it[4]:it[4] + 4].hex() == "607385fe":
                    tags[t[0]] += 1
        fam = tags.get("b", 0) + tags.get("3", 0)
        kind = "PAWN" if tags.get("b", 0) > 50 else (
            "container" if fam > 50 and cnt > 500 else "other")
        if kind == "PAWN":
            pawn_handles.append(h)
        print(f"  {h}: n={cnt:5d}  tag-families={dict(tags)}  -> {kind}")
    print(f"pawn handles found: {len(pawn_handles)}")

    # per-pawn positions
    pawn_pos = {h: [] for h in pawn_handles}
    for it in recs:
        h = it[2]
        if h not in pawn_pos:
            continue
        _, off, _, ln, poff = it
        tag = stream[poff + 4:poff + 6].hex()
        if stream[poff:poff + 4].hex() == "607385fe" and tag in POS_TAGS:
            x, y, z = struct.unpack("<fff", stream[poff + 6:poff + 18])
            if all(math.isfinite(v) and abs(v) < 2000 for v in (x, y, z)):
                pawn_pos[h].append((ms_at(off), x, y, z))

    # binding records: pawn handle in the early region, any roster id in the
    # 24 bytes before it
    print("\n=== binding scan (early region, roster-id within 24B before handle) ===")
    # gap between id end and handle start was 2-5 B in every session-4
    # binding; allow up to 8 B (a 14 B "match" produced a false positive)
    id_bytes = {struct.pack("<Q", pid): pid for pid in id_to_player}
    attribution = {}
    for h in pawn_handles:
        needle = bytes.fromhex(h)
        found = None
        i = stream.find(needle, 0, 300_000)
        while i != -1 and found is None:
            window = stream[max(0, i - 16):i]
            for nb, pid in id_bytes.items():
                j = window.find(nb)
                if j != -1 and (len(window) - j - 8) <= 8:
                    found = (pid, i, len(window) - j - 8)
                    break
            i = stream.find(needle, i + 1, 300_000)
        if found:
            pid, off, gap = found
            p = id_to_player[pid]
            attribution[h] = p
            print(f"  {h} -> {p['username']:20s} ({p['operator']['name']:10s}) "
                  f"@{off} id-gap={gap}B")
        else:
            print(f"  {h} -> NO roster-id match in early region")

    # elimination for leftovers (multi-id quirk: a player's binding id may
    # not be the id this round's roster lists for them)
    taken_players = {p["username"] for p in attribution.values()}
    left_handles = [h for h in pawn_handles if h not in attribution]
    left_players = [p for p in rd["players"] if p["username"] not in taken_players]
    if left_handles and len(left_handles) == len(left_players):
        if len(left_handles) == 1:
            attribution[left_handles[0]] = left_players[0]
            print(f"  elimination: {left_handles[0]} -> "
                  f"{left_players[0]['username']} ({left_players[0]['operator']['name']})")
        else:
            print(f"  {len(left_handles)} leftovers, not 1:1-resolvable yet: "
                  f"{left_handles} vs {[p['username'] for p in left_players]}")
    dup = Counter(p["username"] for p in attribution.values())
    for u, c in dup.items():
        if c > 1:
            print(f"  WARNING: {u} attributed to {c} pawns")

    # spawn sanity + keyframe counts
    print("\n=== per-pawn summary ===")
    for h in pawn_handles:
        pos = sorted(pawn_pos[h], key=lambda e: -e[0])
        who = attribution.get(h)
        label = f"{who['username']} ({who['operator']['name']})" if who else "?"
        if pos:
            first = pos[0]
            print(f"  {h} {label:32s} kf={len(pos):5d}  "
                  f"first@{fmt(first[0])} ({first[1]:.0f},{first[2]:.0f},{first[3]:.1f})  "
                  f"spawn={who['spawn'] if who else '?'}")
        else:
            print(f"  {h} {label:32s} kf=0")

    # death validation
    print("\n=== kill feed vs movement-stream end ===")
    uname_to_handle = {}
    for h, p in attribution.items():
        uname_to_handle[p["username"]] = h
    round_end = min(m for _, m in clock._table if m > 1000)
    for ev in rd.get("matchFeedback", []):
        if ev["type"]["name"] != "Kill":
            continue
        victim = ev["target"]
        kill_ms = ev["timeInSeconds"] * 1000
        h = uname_to_handle.get(victim)
        if h is None:
            print(f"  victim {victim}: pawn unknown")
            continue
        pos = sorted(pawn_pos[h], key=lambda e: -e[0])
        last = pos[-1][0] if pos else None
        delta = (last - kill_ms) if last is not None else None
        print(f"  {victim:20s} killed @{fmt(kill_ms)}  last pos kf @{fmt(last)}  "
              f"delta={delta/1000:+.2f}s" if delta is not None else "  no kf")
    print(f"\nround clock min (>1s): {fmt(round_end)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
