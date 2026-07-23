"""Phase-3 #12.3 survivor-ambiguity byte-hunt, step 2 of
docs/specs/2026-07-23-phase-3-survivor-ambiguity-kickoff.md: does any
already-decoded entity-handle family cross-link to positions.py's movement
pawn handles (the F0-tagged family classify_handles finds)?

Three candidate handle families exist in the shipped decoder, all currently
treated as unrelated:
  1. movement pawn handles (movement.py classify_handles) - F0-tagged,
     what positions.py's attribute_pawns binds to a roster index.
  2. weapon entity handles (proplog.py extract_ammo_bursts) - resolved to a
     shooter USERNAME via build_weapon_shooter_map, but only for weapons
     that scored a kill this round.
  3. hit-tracker entity handles (hits.py _build_identity_chain) - resolved
     to a VICTIM username via a uuid/tracker-pointer chain anchored near
     each player's own PLAYER_SIG record. This already covers every player
     who registers a hit, not just kills - if it (or the "owner" handle one
     step up that chain) equals a movement pawn handle, positions.py could
     bind straight to a username with no death-time/needle machinery at all.

This script checks both candidate links directly, on the small known 1v1
match first (fast ground truth), then sizes real yield across the local
corpus. Read-only, does not modify any decoder. Prints findings, writes no
files.

Usage: venv\\Scripts\\python tools\\research\\scratch_weapon_owner_hunt.py
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.proplog import (  # noqa: E402
    ClockTable, build_weapon_shooter_map, extract_ammo_bursts, extract_kill_anchors,
)
from recparser.hits import _build_identity_chain  # noqa: E402
from recparser.movement import classify_handles, walk_movement  # noqa: E402
from recparser.positions import attribute_pawns, build_bridge, extract_traces  # noqa: E402

KNOWN_MATCH = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_17-09-26-5760")


def load_stream(rec_path: Path) -> bytes:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    return stream


def check_round(rec_path: Path, label: str, verbose: bool = True) -> dict:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)

    clock = ClockTable(stream)
    tracker_to_username = _build_identity_chain(stream)
    kill_anchors = extract_kill_anchors(stream, clock)
    errors: list[dict] = []
    bursts_by_entity = extract_ammo_bursts(stream, clock, False, errors, "hunt")
    weapon_to_shooter = build_weapon_shooter_map(kill_anchors, bursts_by_entity)

    bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, False, errors)
    census = classify_handles(stream, groups)
    pos, yaw = extract_traces(stream, groups, census.pawns, bridge)
    real_pawns = [h for h in census.pawns if pos[h]]

    death_s_by_player: dict[int, float] = {}
    trace_end_s = {h: pos[h][-1][0] / 1000.0 for h in real_pawns}
    attribution = attribute_pawns(
        stream, header, real_pawns, False, errors,
        death_s_by_player=death_s_by_player, trace_end_s=trace_end_s,
        bridge_end_s=bridge.end_ms / 1000.0, extra_ids_by_idx={})
    pawn_username = {h: header.players[idx].username for h, (idx, _how) in attribution.items()}

    pawn_set = set(real_pawns)
    tracker_direct_hits = {h: u for h, u in tracker_to_username.items() if h in pawn_set}
    weapon_direct_hits = {h: u for h, u in weapon_to_shooter.items() if h in pawn_set}

    # Cross-check: for players attribute_pawns could NOT bind, does the
    # tracker or weapon chain resolve a username the pawn census is missing?
    bound_usernames = set(pawn_username.values())
    unbound = [p.username for p in header.players if p.username not in bound_usernames]
    tracker_covers_unbound = set(tracker_to_username.values()) & set(unbound)
    weapon_covers_unbound = set(weapon_to_shooter.values()) & set(unbound)

    if verbose:
        print(f"\n--- {label} ({rec_path.name}) ---")
        print(f"roster: {[p.username for p in header.players]}")
        print(f"real pawns (movement census): {len(real_pawns)}")
        print(f"already attributed via attribute_pawns: {len(attribution)} "
              f"-> {sorted(pawn_username.values())}")
        print(f"tracker_to_username entries: {len(tracker_to_username)} "
              f"-> {sorted(set(tracker_to_username.values()))}")
        print(f"weapon_to_shooter entries: {len(weapon_to_shooter)} "
              f"-> {sorted(set(weapon_to_shooter.values()))}")
        print(f"tracker handles that are ALSO a movement pawn handle (direct hit): "
              f"{len(tracker_direct_hits)} {tracker_direct_hits}")
        print(f"weapon handles that are ALSO a movement pawn handle (direct hit): "
              f"{len(weapon_direct_hits)} {weapon_direct_hits}")
        print(f"roster players attribute_pawns left unbound: {unbound}")
        print(f"  of those, tracker chain names a username for: {tracker_covers_unbound}")
        print(f"  of those, weapon_to_shooter names a username for: {weapon_covers_unbound}")

    return {
        "tracker_direct": len(tracker_direct_hits),
        "weapon_direct": len(weapon_direct_hits),
        "unbound": len(unbound),
        "tracker_covers_unbound": len(tracker_covers_unbound),
        "weapon_covers_unbound": len(weapon_covers_unbound),
    }


def main() -> int:
    print("=== Phase 1: known 1v1 match (ground truth) ===")
    for f in sorted(KNOWN_MATCH.glob("*.rec")):
        check_round(f, "known match")

    print("\n\n=== Phase 2: corpus-wide sizing ===")
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    folders = sorted(
        {f for root in roots for f in Path(root).glob("Match-*") if f.is_dir()},
        key=lambda f: f.name)
    totals = {"tracker_direct": 0, "weapon_direct": 0, "unbound": 0,
              "tracker_covers_unbound": 0, "weapon_covers_unbound": 0}
    rounds_seen = 0
    for folder in folders:
        for f in sorted(folder.glob("*.rec")):
            try:
                r = check_round(f, folder.name, verbose=False)
            except Exception as e:
                print(f"  {f.name}: failed: {e}")
                continue
            rounds_seen += 1
            for k in totals:
                totals[k] += r[k]

    print(f"\n=== corpus totals over {rounds_seen} rounds ===")
    for k, v in totals.items():
        print(f"  {k}: {v}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
