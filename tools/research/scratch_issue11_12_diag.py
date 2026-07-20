"""Diagnostic for issues #11 (death-time plausibility gate) and #12
(recording_player_id needle + union-of-roster-ids), run against the full
local corpus via monkeypatched hooks into positions.py. Read-only; does not
modify attribute_pawns. Prints counts, does not write files.

Usage: venv\\Scripts\\python tools\\research\\scratch_issue11_12_diag.py
"""
import json
import struct
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import recparser.positions as positions_mod  # noqa: E402
from recparser.match import parse_match  # noqa: E402

_bridge_end_ms = {}  # id(stream) -> last ms in the bridge table, per round call
_orig_build_bridge = positions_mod.build_bridge


def _wrapped_build_bridge(stream, clock):
    bridge = _orig_build_bridge(stream, clock)
    _bridge_end_ms["last"] = bridge._ms[-1] if bridge._ms else None
    return bridge


positions_mod.build_bridge = _wrapped_build_bridge

_orig_attribute = positions_mod.attribute_pawns
calls = []  # per-round captured context


def _wrapped_attribute(stream, header, pawns, strict, errors, *,
                       death_s_by_player=None, trace_end_s=None):
    result = _orig_attribute(stream, header, pawns, strict, errors,
                             death_s_by_player=death_s_by_player,
                             trace_end_s=trace_end_s)
    calls.append({
        "stream": stream,
        "header": header,
        "pawns": list(pawns),
        "death_s_by_player": dict(death_s_by_player or {}),
        "trace_end_s": dict(trace_end_s or {}),
        "result": dict(result),
        "bridge_end_ms": _bridge_end_ms.get("last"),
    })
    return result


positions_mod.attribute_pawns = _wrapped_attribute

BINDING_WINDOW = positions_mod.BINDING_WINDOW
BINDING_MAX_GAP = positions_mod.BINDING_MAX_GAP
BINDING_SCAN_END = positions_mod.BINDING_SCAN_END
DEATH_TOLERANCE_S = positions_mod.DEATH_TOLERANCE_S


def needle_binds_pawn(stream: bytes, needle: bytes, pawn: bytes) -> bool:
    i = stream.find(pawn, 0, BINDING_SCAN_END)
    while i != -1:
        window = stream[max(0, i - BINDING_WINDOW):i]
        j = window.find(needle)
        if j != -1 and (len(window) - j - 8) <= BINDING_MAX_GAP:
            return True
        i = stream.find(pawn, i + 1, BINDING_SCAN_END)
    return False


def main() -> int:
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    folders = sorted(
        {f for root in roots for f in Path(root).glob("Match-*") if f.is_dir()},
        key=lambda f: f.name)
    print(f"{len(folders)} match folders")

    for folder in folders:
        try:
            parse_match(folder, strict=False)
        except Exception as e:
            print(f"  {folder.name}: match parse failed: {e}")

    print(f"\n{len(calls)} rounds captured with position attribution\n")

    # --- #12.1: recording_player_id as extra binding needle ---
    rec_id_candidates = 0
    rec_id_already_bound = 0
    rec_id_no_profile_match = 0
    rec_id_would_bind = 0
    rec_id_conflicts = 0
    for c in calls:
        header = c["header"]
        rec_pid = header.recording_profile_id
        if not rec_pid or not header.recording_player_id:
            continue
        rec_idx = next((i for i, p in enumerate(header.players)
                        if p.profile_id == rec_pid), None)
        if rec_idx is None:
            rec_id_no_profile_match += 1
            continue
        rec_id_candidates += 1
        cur = next(((idx, how) for h, (idx, how) in c["result"].items()
                   if idx == rec_idx), None)
        if cur is not None and cur[1] == "binding":
            rec_id_already_bound += 1
            continue
        needle = struct.pack("<Q", header.recording_player_id)
        stream = c["stream"]
        hits = [h for h in c["pawns"] if needle_binds_pawn(stream, needle, h)]
        already_taken = {h for h, (idx, _) in c["result"].items()}
        fresh_hits = [h for h in hits if h not in already_taken]
        if len(fresh_hits) == 1:
            rec_id_would_bind += 1
        elif len(hits) > 1:
            rec_id_conflicts += 1

    print("=== #12.1 recording_player_id needle ===")
    print(f"rounds with recording_profile_id set: "
         f"{rec_id_candidates + rec_id_no_profile_match}")
    print(f"  no header.players match for recording_profile_id: "
         f"{rec_id_no_profile_match}")
    print(f"  recording player already bound: {rec_id_already_bound}")
    print(f"  recording player NOT bound, candidate rounds: "
         f"{rec_id_candidates - rec_id_already_bound}")
    print(f"  of those, needle would cleanly bind exactly 1 fresh pawn: "
         f"{rec_id_would_bind}")
    print(f"  of those, needle hits >1 pawn (ambiguous/skip): "
         f"{rec_id_conflicts}")

    # --- #12.2: union of roster ids across the match ---
    # Group calls by match (folder), keyed by matchID isn't tracked here, so
    # group by header identity chain: use the ordered list of calls per
    # folder walk above. Re-derive folder grouping by re-running per-folder.
    print("\n=== #12.2 union-of-roster-ids across match ===")
    idx = 0
    total_extra_bindable = 0
    total_matches_with_rotation = 0
    for folder in folders:
        try:
            match = parse_match(folder, strict=False)
        except Exception:
            continue
        n_rounds = len([r for r in match["rounds"] if "error" not in r])
        round_calls = calls[idx:idx + n_rounds]
        idx += n_rounds
        if len(round_calls) < 2:
            continue
        # username -> set of ids seen across rounds in this match
        ids_by_username: dict[str, set] = {}
        for c in round_calls:
            for p in c["header"].players:
                if p.id:
                    ids_by_username.setdefault(p.username, set()).add(p.id)
        rotators = {u: ids for u, ids in ids_by_username.items() if len(ids) > 1}
        if not rotators:
            continue
        total_matches_with_rotation += 1
        for c in round_calls:
            header = c["header"]
            stream = c["stream"]
            taken = {h for h, (i, _) in c["result"].items()}
            for i, p in enumerate(header.players):
                if p.username not in rotators:
                    continue
                cur = c["result"].get(
                    next((h for h, (idx2, _) in c["result"].items()
                         if idx2 == i), b""))
                already_bound = any(idx2 == i and how == "binding"
                                    for _, (idx2, how) in c["result"].items())
                if already_bound:
                    continue
                alt_ids = rotators[p.username] - {p.id}
                for alt_id in alt_ids:
                    needle = struct.pack("<Q", alt_id)
                    hits = [h for h in c["pawns"]
                           if h not in taken
                           and needle_binds_pawn(stream, needle, h)]
                    if len(hits) == 1:
                        total_extra_bindable += 1
                        break

    print(f"matches with >=1 rounds captured: {sum(1 for _ in folders)}")
    print(f"matches with id-rotating players: {total_matches_with_rotation}")
    print(f"player-rounds where an alt-round id would cleanly bind "
         f"a fresh, currently-unbound pawn: {total_extra_bindable}")

    # --- #11.1 death-time plausibility gate: regression check ---
    print("\n=== #11.1 death-time round-end proximity gate (regression check) ===")
    dt_edges = 0
    dt_would_reject = 0
    for c in calls:
        death_s = c["death_s_by_player"]
        if not death_s:
            continue
        round_end_candidates = [t for t in death_s.values()]
        if c["bridge_end_ms"] is not None:
            round_end_candidates.append(c["bridge_end_ms"] / 1000.0)
        round_end_s = max(round_end_candidates)
        for h, (i, how) in c["result"].items():
            if how != "death-time":
                continue
            dt_edges += 1
            trace_end = c["trace_end_s"].get(h)
            target_death = death_s.get(i)
            if trace_end is None or target_death is None:
                continue
            near_round_end = abs(trace_end - round_end_s) <= DEATH_TOLERANCE_S
            death_is_round_end = abs(target_death - round_end_s) <= DEATH_TOLERANCE_S
            if near_round_end and not death_is_round_end:
                dt_would_reject += 1

    print(f"total accepted death-time edges: {dt_edges}")
    print(f"would be rejected by round-end-proximity gate: {dt_would_reject}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
